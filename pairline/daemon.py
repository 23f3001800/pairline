"""The Pairline daemon: a local hub that keeps one session per agent.

Each agent runs its own copy of the MCP server (pairline.mcp_server), which
forwards every tool call here. Humans (the terminal now; voice and video
later) read sessions, answer questions and send instructions here too.

Listens on 127.0.0.1 only: there is no login, so it must never be exposed on
the network.

Run:   uv run python -m pairline.daemon            (port 7801)
Debug: curl -s http://127.0.0.1:7801/sessions

Agent-side endpoints (called by the MCP server):
  POST /sessions/{id}/register     agent name, cwd, transcript path
  POST /sessions/{id}/status       report_status
  POST /sessions/{id}/call_human   call_human (logged only for now)
  POST /sessions/{id}/questions    ask_human: waits for the answer or timeout
Every agent-side reply carries "instructions": the human's pending
instructions for that agent, delivered once.

Human-side endpoints:
  GET  /sessions                   everything, for debugging
  GET  /sessions/{id}/diff         what the agent changed (git diff --stat)
  GET  /questions                  pending questions, all agents
  POST /questions/{id}/answer      answer one
  POST /sessions/{id}/instructions send an instruction to one agent
"""

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from pairline.gitdiff import diff_report
from pairline.sessions import SessionStore, UnknownQuestion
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


def create_app(store: SessionStore | None = None) -> FastAPI:
    store = store or SessionStore()
    tails: dict[str, asyncio.Task] = {}  # session id -> transcript follower

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        for task in tails.values():
            task.cancel()
        for task in tails.values():
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Pairline daemon", lifespan=lifespan)
    app.state.store = store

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
        store.set_status(session_id, body.agent, body.summary, body.step)
        return {"recorded": True, "instructions": store.take_instructions(session_id)}

    @app.post("/sessions/{session_id}/call_human")
    async def call_human(session_id: str, body: CallHumanIn) -> dict:
        store.log_call_for_human(session_id, body.agent, body.reason, body.urgency)
        logger.warning(
            "HUMAN NEEDED by %s (%s): %s", session_id, body.urgency, body.reason
        )
        return {
            "logged": True,
            "paged": False,
            "instructions": store.take_instructions(session_id),
        }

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
