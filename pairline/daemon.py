"""The Pairline daemon: a local hub that keeps one session per agent.

Each agent runs its own copy of the MCP server (pairline.mcp_server), which
forwards every tool call here. You (the call agent, the web app through the
call server, or pairline.answer in a terminal) read sessions, answer
questions, steer agents and answer their calls here too.

Listens on 127.0.0.1 only: there is no login, so it must never be exposed on
the network.

Run:   uv run python -m pairline.daemon            (port 7801)
Debug: curl -s http://127.0.0.1:7801/sessions

Agent-side endpoints (called by the MCP server):
  POST /sessions/{id}/register     agent name, cwd, transcript path
  POST /sessions/{id}/status       report_status
  POST /sessions/{id}/call_human   call_human: rings your phone, waits until
                                   you answer or the call is missed
  POST /sessions/{id}/questions    ask_human: waits for the answer or timeout
Every agent-side reply carries "instructions": the human's pending
instructions for that agent, delivered once.

Human-side endpoints:
  GET  /sessions                   everything, for debugging
  GET  /sessions/{id}/diff         what the agent changed (git diff --stat)
  GET  /questions                  pending questions, all agents
  POST /questions/{id}/answer      answer one
  POST /sessions/{id}/instructions send an instruction to one agent
  POST /steering                   start a steering flow (parse + read-back)
  POST /steering/{thread}/confirm  your yes/no; delivers on yes
  GET  /steering/{thread}          a flow's state (status, outcome, waiting)

  POST /sessions/{id}/guidance     agent side: pick up new instructions
  GET  /calls                      calls from agents to you
  GET  /calls/{id}                 one call (the call agent reads its reason)
  POST /calls/{id}/answer          you picked up: the agent resumes
"""

import asyncio
import base64
import binascii
import contextlib
import logging
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from pairline import steering
from pairline.calls import Call, CallBook
from pairline.gitdiff import diff_report
from pairline.sessions import Session, SessionStore, UnknownQuestion
from pairline.transcript import follow

logger = logging.getLogger("pairline.daemon")

HOST = "127.0.0.1"
PORT = 7801
MAX_TIMEOUT_S = 600

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


def _distinct(options: list[str]) -> list[str]:
    if len(set(options)) != len(options):
        raise ValueError("options must be different from each other")
    return options


class AgentRequest(BaseModel):
    agent: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class RegisterIn(AgentRequest):
    cwd: str | None = None
    transcript_path: str | None = None


class StatusIn(AgentRequest):
    summary: Text
    step: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class CallHumanIn(AgentRequest):
    reason: Text
    urgency: Literal["low", "normal", "high"] = "normal"
    # One per request: a retry with the same key never rings twice.
    idempotency_key: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    ] = Field(default_factory=lambda: uuid.uuid4().hex)
    wait: bool = True  # hold the reply until answered or missed


class QuestionIn(AgentRequest):
    question: Text
    options: Annotated[
        list[Text], Field(min_length=2, max_length=10), AfterValidator(_distinct)
    ]
    timeout_s: int = Field(default=120, ge=1, le=MAX_TIMEOUT_S)


class AnswerIn(BaseModel):
    choice: Text


class InstructionIn(BaseModel):
    text: Text


# Actions that are Pairline's own bookkeeping, not something the agent did.
NOT_AGENT_ACTIONS = {
    "instructions_delivered",
    "instruction_queued",
    "human_answered",
    "call_answered",
    "call_missed",
}


def db_path() -> Path:
    return Path(os.getenv("PAIRLINE_DB", Path.home() / ".pairline" / "steering.sqlite"))


MAX_FRAME_BYTES = 3_000_000


class FrameIn(BaseModel):
    """A camera or screen frame the call agent attaches to an instruction."""

    jpeg_b64: Annotated[str, StringConstraints(max_length=MAX_FRAME_BYTES * 4 // 3 + 4)]
    description: Annotated[str, StringConstraints(max_length=4000)]
    source: Literal["camera", "screen"] = "camera"


class SteerIn(BaseModel):
    utterance: Text
    session_id: str | None = None  # default: the most recently active session
    agent: str | None = None  # or pick by agent name
    frame: FrameIn | None = None


def save_frame(thread_id: str, frame: FrameIn) -> dict:
    """Keep the picture where the coding agent can open it."""
    jpeg = base64.b64decode(frame.jpeg_b64, validate=True)
    if not jpeg.startswith(b"\xff\xd8"):
        raise HTTPException(422, "frame must be a JPEG")
    folder = db_path().parent / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{thread_id}.jpg"
    path.write_bytes(jpeg)
    return {"path": str(path), "description": frame.description, "source": frame.source}


class ConfirmIn(BaseModel):
    reply: Text  # "yes", "no", "ok", ...


def start_relay_link(app: FastAPI) -> asyncio.Task | None:
    """Dial out to the relay if one is configured (pairline/relay_link.py)."""
    url, token = os.getenv("PAIRLINE_RELAY_URL"), os.getenv("PAIRLINE_RELAY_TOKEN")
    if not url or not token:
        return None
    from pairline.relay_link import RelayLink

    app.state.relay_link = RelayLink(
        app, url, token, ws_url=os.getenv("PAIRLINE_RELAY_WS_URL")
    )
    return asyncio.create_task(app.state.relay_link.run())


def create_app(
    store: SessionStore | None = None,
    parser: steering.Parser | None = None,
    calls: CallBook | None = None,
) -> FastAPI:
    store = store or SessionStore()
    if calls is None:
        from pairline.ring import ringer_from_env

        calls = CallBook(
            ringer_from_env(),
            ring_again_after_s=float(os.getenv("PAIRLINE_RING_AGAIN_S", "60")),
            give_up_after_s=float(os.getenv("PAIRLINE_RING_GIVE_UP_S", "60")),
        )

    def call_changed(call: Call) -> None:
        """The agent is paused while a call to you rings or was missed."""
        session = store.sessions.get(call.session_id)
        if session is None:
            return
        if call.state == "answered":
            if session.paused and session.paused["call_id"] == call.id:
                session.paused = None
            session.record_action("call_answered", call.reason, source="human")
            return
        since = (session.paused or {}).get("since") or call.created_at
        session.paused = {
            "call_id": call.id,
            "reason": call.reason,
            "state": call.state,
            "since": since,
        }
        if call.state == "missed":
            session.record_action("call_missed", call.reason)

    calls.on_change = call_changed
    tails: dict[str, asyncio.Task] = {}  # session id -> transcript follower
    background: set[asyncio.Task] = set()

    def deliver(session_id: str, thread_id: str, text: str) -> None:
        store.add_instruction(session_id, text, thread_id=thread_id, create=True)
        logger.info("steering %s delivered to %s: %s", thread_id, session_id, text)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        path = db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            graph = steering.build_graph(parser or steering.default_parser(), deliver)
            app.state.steering = graph.compile(checkpointer=saver)
            app.state.saver = saver
            link_task = start_relay_link(app)
            yield
            if link_task is not None:
                link_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await link_task
        await calls.close()
        for task in background:
            task.cancel()
        for task in tails.values():
            task.cancel()
        for task in tails.values():
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Pairline daemon", lifespan=lifespan)
    app.state.store = store
    app.state.calls = calls

    def thread_config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    async def flow_view(thread_id: str) -> dict | None:
        snapshot = await app.state.steering.aget_state(thread_config(thread_id))
        if not snapshot.values:
            return None
        waiting = [i.value for t in snapshot.tasks for i in t.interrupts]
        return {"thread_id": thread_id, **snapshot.values, "waiting": waiting}

    def on_agent_action(session: Session, action: dict) -> None:
        """The agent did something: log it as the outcome of picked-up steering."""
        if action["kind"] in NOT_AGENT_ACTIONS or not session.awaiting_outcome:
            return
        if action["detail"].startswith("mcp__pairline__get_guidance"):
            return  # the pickup itself, seen in the transcript: not what it did next
        threads, session.awaiting_outcome = session.awaiting_outcome, []
        detail = f"{action['kind']}: {action['detail']}"
        for thread_id in threads:
            task = asyncio.create_task(
                app.state.steering.ainvoke(
                    Command(resume=detail), thread_config(thread_id)
                )
            )
            background.add(task)
            task.add_done_callback(background.discard)

    store.on_action = on_agent_action

    def start_tail(session_id: str, path: str) -> None:
        old = tails.pop(session_id, None)
        if old:
            old.cancel()
        session = store.sessions[session_id]

        def on_action(detail: str) -> None:
            session.record_action("transcript", detail, source="transcript")

        tails[session_id] = asyncio.create_task(follow(Path(path), on_action))

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.post("/sessions/{session_id}/register")
    async def register(session_id: str, body: RegisterIn) -> dict:
        session = store.get_or_create(session_id, body.agent)
        session.cwd = body.cwd
        if body.transcript_path and body.transcript_path != session.transcript_path:
            session.transcript_path = body.transcript_path
            start_tail(session_id, body.transcript_path)
        logger.info("session %s registered (%s)", session_id, body.agent)
        return {
            "session": session.view(),
            "instructions": store.take_instructions(session_id),
        }

    @app.post("/sessions/{session_id}/status")
    async def status(session_id: str, body: StatusIn) -> dict:
        session = store.set_status(session_id, body.agent, body.summary, body.step)
        return {
            "recorded": True,
            "paused": session.paused,
            "instructions": store.take_instructions(session_id),
        }

    @app.post("/sessions/{session_id}/call_human")
    async def call_human(session_id: str, body: CallHumanIn) -> dict:
        session = store.log_call_for_human(
            session_id, body.agent, body.reason, body.urgency
        )
        call, new = calls.start(
            session_id, body.agent, body.reason, body.urgency, body.idempotency_key
        )
        if new:
            logger.warning("CALLING the human for %s: %s", session_id, call.reason)
        if body.wait:
            await calls.wait(call)
        return {
            "call": call.view(),
            "repeat": not new,
            "paused": session.paused,
            "instructions": store.take_instructions(session_id),
        }

    @app.get("/calls")
    async def list_calls() -> list[dict]:
        return [c.view() for c in calls.calls.values()]

    @app.get("/calls/{call_id}")
    async def get_call(call_id: str) -> dict:
        try:
            return calls.get(call_id).view()
        except KeyError:
            raise HTTPException(404, "No such call.") from None

    @app.post("/calls/{call_id}/answer")
    async def answer_call(call_id: str) -> dict:
        try:
            return calls.answer(call_id).view()
        except KeyError:
            raise HTTPException(404, "No such call.") from None

    @app.post("/sessions/{session_id}/questions")
    async def ask(session_id: str, body: QuestionIn) -> dict:
        choice = await store.ask(
            session_id, body.agent, body.question, body.options, body.timeout_s
        )
        return {
            "answered": choice is not None,
            "choice": choice,
            "instructions": store.take_instructions(session_id),
        }

    @app.post("/sessions/{session_id}/guidance")
    async def guidance(session_id: str, body: AgentRequest) -> dict:
        """The agent asks for new instructions (get_guidance tool or hook)."""
        session = store.get_or_create(session_id, body.agent)
        return {
            "paused": session.paused,
            "instructions": store.take_instructions(session_id),
        }

    @app.post("/steering")
    async def steer(body: SteerIn) -> dict:
        """Start a steering flow; returns the sentence to read back to you."""
        session_id = body.session_id
        if session_id is None:
            candidates = [
                s for s in store.sessions.values()
                if not body.agent or body.agent.lower() in s.agent.lower()
            ]  # fmt: skip
            if not candidates:
                raise HTTPException(404, "No agent session to steer.")
            session_id = max(candidates, key=lambda s: s.last_seen).id
        elif session_id not in store.sessions:
            raise HTTPException(404, "No such session.")
        thread_id = uuid.uuid4().hex[:12]
        flow_input = {
            "session_id": session_id,
            "agent": store.sessions[session_id].agent,
            "utterance": body.utterance,
        }
        if body.frame:
            try:
                flow_input["attachment"] = save_frame(thread_id, body.frame)
            except binascii.Error:
                raise HTTPException(422, "frame is not valid base64") from None
        await app.state.steering.ainvoke(
            flow_input,
            thread_config(thread_id),
        )
        return await flow_view(thread_id)

    @app.post("/steering/{thread_id}/confirm")
    async def confirm(thread_id: str, body: ConfirmIn) -> dict:
        """Your yes or no to the read-back. Works after a daemon restart too."""
        flow = await flow_view(thread_id)
        if flow is None:
            raise HTTPException(404, "No such steering flow.")
        if flow.get("status") != "awaiting_confirmation":
            raise HTTPException(
                409, f"This flow is {flow.get('status')}, not waiting for you."
            )
        await app.state.steering.ainvoke(
            Command(resume=body.reply), thread_config(thread_id)
        )
        return await flow_view(thread_id)

    @app.get("/steering/{thread_id}")
    async def steering_flow(thread_id: str) -> dict:
        flow = await flow_view(thread_id)
        if flow is None:
            raise HTTPException(404, "No such steering flow.")
        return flow

    @app.get("/sessions")
    async def sessions() -> list[dict]:
        return [s.view() for s in store.sessions.values()]

    @app.get("/sessions/{session_id}/diff")
    async def diff(session_id: str) -> dict:
        """git diff --stat (and a short patch) in the folder the agent works in."""
        session = store.sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "No such session.")
        return await diff_report(session.cwd)

    @app.get("/questions")
    async def questions() -> list[dict]:
        return [q.view() for q in store.pending_questions()]

    @app.post("/questions/{question_id}/answer")
    async def answer(question_id: str, body: AnswerIn) -> dict:
        try:
            q = store.answer(question_id, body.choice)
        except UnknownQuestion:
            raise HTTPException(
                404, "No such pending question (answered or timed out)."
            ) from None
        except ValueError as err:
            raise HTTPException(422, str(err)) from None
        return {"answered": q.id, "choice": body.choice}

    @app.post("/sessions/{session_id}/instructions")
    async def instruct(session_id: str, body: InstructionIn) -> dict:
        try:
            item = store.add_instruction(session_id, body.text)
        except KeyError:
            raise HTTPException(404, "No such session.") from None
        return {"queued": item}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    uvicorn.run(
        app, host=HOST, port=int(os.getenv("PAIRLINE_PORT", PORT)), log_level="info"
    )
