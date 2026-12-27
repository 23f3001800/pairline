"""Steering: turn what you say on a call into an instruction a coding agent follows.

A LangGraph graph, one thread per instruction, saved in SQLite so a flow that
is waiting for your "yes" survives a daemon restart:

    parse ─► read_back ─► confirm ──yes──► deliver ─► outcome ─► END
                            │ (interrupt:       (queue it)  (interrupt: wait for
                            │  wait for you)                 the agent's next action)
                            └──no──► END

parse      what you said -> {action: redirect|pause|resume|answer, text, files}
           with a model (ChatBedrockConverse + structured output by default) or
           the offline rule parser (PAIRLINE_STEER_PARSER=rules; used in tests).
read_back  "I'll tell it: use Postgres, not SQLite, in db.py. OK?"
confirm    interrupt() until you answer yes or no.
deliver    queue the instruction for the agent; it picks it up through the
           get_guidance MCP tool or the Claude Code hook.
outcome    interrupt() again until the agent does something after picking it
           up, then log that action.
"""

import logging
import os
import re
from collections.abc import Callable
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

logger = logging.getLogger("pairline.steering")

Action = Literal["redirect", "pause", "resume", "answer"]


class Steer(BaseModel):
    """What the developer wants the coding agent to do."""

    action: Action = Field(
        description="redirect: change what the agent does or how; pause: stop and wait; "
        "resume: carry on after a pause; answer: reply to a question the agent asked"
    )
    text: str = Field(
        description="The instruction for the agent, short and imperative, "
        "e.g. 'Use Postgres, not SQLite'. Keep the developer's meaning; add nothing."
    )
    files: list[str] = Field(
        default_factory=list,
        description="File names the developer mentioned, e.g. db.py",
    )


class SteerState(TypedDict, total=False):
    session_id: str
    agent: str
    utterance: str
    steer: dict  # Steer as a dict (checkpoints store plain data)
    read_back: str
    status: str  # awaiting_confirmation | cancelled | delivered | done
    instruction: str
    outcome: str
    # A camera or screen frame shown on the call ("make it look like this"):
    # {"path": saved JPEG, "description": what the vision model saw, "source": ...}
    attachment: dict


Parser = Callable[[str], Steer]

# ---------------------------------------------------------------- parsers

FILE_RE = re.compile(
    r"\b[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|rb|md|json|ya?ml|toml|sql|html|css|sh)\b"
)


def rule_parser(utterance: str) -> Steer:
    """Offline parser: keywords for the action, a regex for file names."""
    said = utterance.strip()
    lower = said.lower()
    files = list(dict.fromkeys(FILE_RE.findall(said)))
    if re.search(r"\b(resume|carry on|continue|go ahead|unpause)\b", lower):
        action = "resume"
    elif re.search(r"\b(pause|stop|hold on|wait)\b", lower):
        action = "pause"
    elif re.match(r"(the )?answer( is)?\b|^(yes|no)\b", lower):
        action = "answer"
    else:
        action = "redirect"
    text = re.sub(
        r"^(please\s+)?(tell (it|the agent)( to)?|ask it to)\s+",
        "",
        said,
        flags=re.IGNORECASE,
    )
    return Steer(action=action, text=text[:1].upper() + text[1:], files=files)


def bedrock_parser() -> Parser:
    """ChatBedrockConverse with structured output (Nova 2 Lite, project Region)."""
    from langchain_aws import ChatBedrockConverse

    model = ChatBedrockConverse(
        model=os.getenv("PAIRLINE_STEER_MODEL", "global.amazon.nova-2-lite-v1:0"),
        region_name=os.getenv("AWS_REGION", "ap-southeast-2"),
        temperature=0,
    ).with_structured_output(Steer)
    system = (
        "Turn what a developer said on a phone call into one instruction for their "
        "coding agent. Keep their meaning exactly; never add requirements."
    )

    def parse(utterance: str) -> Steer:
        return model.invoke([("system", system), ("human", utterance)])

    return parse


def default_parser() -> Parser:
    return (
        rule_parser
        if os.getenv("PAIRLINE_STEER_PARSER") == "rules"
        else bedrock_parser()
    )


# ---------------------------------------------------------------- wording

PREFIX = {
    "redirect": "Change of plan from your human",
    "pause": "Pause: finish your current step, then stop and wait",
    "resume": "Resume: carry on with your task",
    "answer": "Your human's answer",
}


def _where(steer: Steer) -> str:
    """ " in db.py", unless the instruction already names its files."""
    missing = [f for f in steer.files if f not in steer.text]
    return f" in {', '.join(missing)}" if missing else ""


def read_back_text(steer: Steer, attachment: dict | None = None) -> str:
    where = _where(steer)
    if attachment:
        where += f", with the picture from your {attachment.get('source', 'camera')}"
    text = steer.text.rstrip(".")
    if steer.action == "pause":
        return f"I'll tell it to pause: {text}{where}. OK?"
    if steer.action == "resume":
        return f"I'll tell it to carry on: {text}{where}. OK?"
    if steer.action == "answer":
        return f"I'll give it your answer: {text}{where}. OK?"
    return f"I'll tell it: {text}{where}. OK?"


def instruction_text(steer: Steer, attachment: dict | None = None) -> str:
    files = f" (files: {', '.join(steer.files)})" if steer.files else ""
    text = f"{PREFIX[steer.action]}: {steer.text}{files}"
    if attachment:
        text += (
            f"\n  Reference picture from your human's {attachment.get('source', 'camera')}: "
            f"{attachment['path']} (open it and look at it before you start)."
            f"\n  What it shows: {attachment['description']}"
        )
    return text


YES = re.compile(
    r"^\s*(yes|yeah|yep|ok(ay)?|sure|correct|do it|go ahead|confirm(ed)?)\b",
    re.IGNORECASE,
)


def is_yes(reply) -> bool:
    return reply is True or (isinstance(reply, str) and bool(YES.match(reply)))


# ---------------------------------------------------------------- graph


def build_graph(parser: Parser, deliver: Callable[[str, str, str], None]) -> StateGraph:
    """deliver(session_id, thread_id, instruction) queues it for the agent."""

    def parse(state: SteerState) -> SteerState:
        return {"steer": parser(state["utterance"]).model_dump()}

    def read_back(state: SteerState) -> SteerState:
        return {
            "read_back": read_back_text(
                Steer(**state["steer"]), state.get("attachment")
            ),
            "status": "awaiting_confirmation",
        }

    def confirm(state: SteerState) -> SteerState:
        # Pauses here, saved in SQLite, until resumed with the developer's reply.
        reply = interrupt({"read_back": state["read_back"]})
        return {"status": "confirmed" if is_yes(reply) else "cancelled"}

    def deliver_node(state: SteerState, config) -> SteerState:
        text = instruction_text(Steer(**state["steer"]), state.get("attachment"))
        deliver(state["session_id"], config["configurable"]["thread_id"], text)
        return {"instruction": text, "status": "delivered"}

    def outcome(state: SteerState) -> SteerState:
        # Pauses again until the daemon sees the agent act after picking it up.
        did = interrupt({"waiting_for": "the agent's next action"})
        return {"outcome": str(did), "status": "done"}

    graph = StateGraph(SteerState)
    graph.add_node("parse", parse)
    graph.add_node("read_back", read_back)
    graph.add_node("confirm", confirm)
    graph.add_node("deliver", deliver_node)
    graph.add_node("outcome", outcome)
    graph.add_edge(START, "parse")
    graph.add_edge("parse", "read_back")
    graph.add_edge("read_back", "confirm")
    graph.add_conditional_edges(
        "confirm", lambda s: "deliver" if s["status"] == "confirmed" else END
    )
    graph.add_edge("deliver", "outcome")
    graph.add_edge("outcome", END)
    return graph
