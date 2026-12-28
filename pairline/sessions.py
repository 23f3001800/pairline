"""One session per agent, held in memory by the daemon.

Each session keeps:
  - the latest status the agent reported
  - its last 20 actions (tool calls through Pairline, and for Claude Code the
    tool calls read from its transcript file)
  - questions it asked that a human hasn't answered yet
  - instructions a human sent that the agent hasn't received yet

Concurrency: the daemon runs on one asyncio event loop, and none of these
methods awaits in the middle of changing state, so no lock is needed. Only
ask() awaits, and it only waits on its own Future.
"""

import asyncio
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

MAX_ACTIONS = 20


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Question:
    id: str
    session_id: str
    question: str
    options: list[str]
    timeout_s: int
    asked_at: str = field(default_factory=now)
    # Resolved with the human's choice. Not part of the JSON view.
    answer: asyncio.Future = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )

    def view(self) -> dict:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "question": self.question,
            "options": self.options,
            "timeout_s": self.timeout_s,
            "asked_at": self.asked_at,
        }


@dataclass
class Session:
    id: str
    agent: str
    started_at: str = field(default_factory=now)
    last_seen: str = field(default_factory=now)
    cwd: str | None = None
    transcript_path: str | None = None
    status: dict | None = None
    actions: deque = field(default_factory=lambda: deque(maxlen=MAX_ACTIONS))
    questions: dict[str, Question] = field(default_factory=dict)
    instructions: list[dict] = field(default_factory=list)
    # Steering threads whose instruction the agent picked up; the next thing
    # the agent does is logged as their outcome.
    awaiting_outcome: list[str] = field(default_factory=list)
    # Set while the agent waits on a call to you (pairline.calls): ringing,
    # or missed and not called back. {"call_id", "reason", "state", "since"}
    paused: dict | None = None
    on_action: Callable[["Session", dict], None] | None = field(
        default=None, repr=False
    )

    def record_action(self, kind: str, detail: str, source: str = "pairline") -> None:
        action = {"time": now(), "kind": kind, "detail": detail, "source": source}
        self.actions.append(action)
        self.last_seen = now()
        if self.on_action:
            self.on_action(self, action)

    def view(self) -> dict:
        return {
            "id": self.id,
            "agent": self.agent,
            "started_at": self.started_at,
            "last_seen": self.last_seen,
            "cwd": self.cwd,
            "transcript_path": self.transcript_path,
            "status": self.status,
            "actions": list(self.actions),
            "pending_questions": [q.view() for q in self.questions.values()],
            "pending_instructions": list(self.instructions),
            "paused": self.paused,
        }


class UnknownQuestion(KeyError):
    pass


class SessionStore:
    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}
        self.on_action: Callable[[Session, dict], None] | None = None

    def get_or_create(self, session_id: str, agent: str) -> Session:
        session = self.sessions.get(session_id)
        if session is None:
            session = self.sessions[session_id] = Session(
                id=session_id, agent=agent, on_action=self._notify
            )
        elif session.agent == "unknown":  # created by a delivery after a restart
            session.agent = agent
        session.last_seen = now()
        return session

    def _notify(self, session: Session, action: dict) -> None:
        if self.on_action:
            self.on_action(session, action)

    def set_status(
        self, session_id: str, agent: str, summary: str, step: str
    ) -> Session:
        session = self.get_or_create(session_id, agent)
        session.status = {"time": now(), "step": step, "summary": summary}
        session.record_action("report_status", f"[{step}] {summary}")
        return session

    def log_call_for_human(
        self, session_id: str, agent: str, reason: str, urgency: str
    ) -> Session:
        session = self.get_or_create(session_id, agent)
        session.record_action("call_human", f"({urgency}) {reason}")
        return session

    async def ask(
        self,
        session_id: str,
        agent: str,
        question: str,
        options: list[str],
        timeout_s: int,
    ) -> str | None:
        """Wait for a human's choice. Returns None if nobody answers in time."""
        session = self.get_or_create(session_id, agent)
        q = Question(uuid.uuid4().hex[:8], session_id, question, options, timeout_s)
        session.questions[q.id] = q
        session.record_action("ask_human", question)
        try:
            return await asyncio.wait_for(asyncio.shield(q.answer), timeout_s)
        except TimeoutError:
            session.record_action("ask_human_timeout", question)
            return None
        finally:
            # Answered, timed out, or the agent hung up: never leave it pending.
            session.questions.pop(q.id, None)

    def pending_questions(self) -> list[Question]:
        return [q for s in self.sessions.values() for q in s.questions.values()]

    def answer(self, question_id: str, choice: str) -> Question:
        for q in self.pending_questions():
            if q.id == question_id:
                if choice not in q.options:
                    raise ValueError(f"{choice!r} is not one of {q.options}")
                if not q.answer.done():
                    q.answer.set_result(choice)
                self.sessions[q.session_id].record_action(
                    "human_answered", f"{q.question} -> {choice}", source="human"
                )
                return q
        raise UnknownQuestion(question_id)

    def add_instruction(
        self,
        session_id: str,
        text: str,
        thread_id: str | None = None,
        create: bool = False,
    ) -> dict:
        """Queue an instruction. KeyError for an unknown session unless create=True
        (a steering flow resumed after a restart, before the agent reconnects)."""
        if create:
            session = self.get_or_create(session_id, "unknown")
        else:
            session = self.sessions[session_id]
        item = {"time": now(), "text": text, "thread_id": thread_id}
        session.instructions.append(item)
        session.record_action("instruction_queued", text, source="human")
        return item

    def take_instructions(self, session_id: str) -> list[str]:
        """Hand over and clear the session's pending instructions."""
        session = self.sessions.get(session_id)
        if session is None or not session.instructions:
            return []
        texts = [i["text"] for i in session.instructions]
        session.awaiting_outcome += [
            i["thread_id"] for i in session.instructions if i.get("thread_id")
        ]
        session.instructions.clear()
        session.record_action("instructions_delivered", f"{len(texts)} instruction(s)")
        return texts
