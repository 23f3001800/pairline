"""Approvals: a risky command waits for your spoken yes before it runs.

A second LangGraph graph next to steering, one thread per request, saved in
the same SQLite file, so a request that is waiting for you survives a daemon
restart:

    hold ─► hash ─► ring ─► wait ─► decide ─► END
                             (interrupt: until you answer, or the deadline)

hold     the request as the agent sent it: the exact command, tool, folder,
         and a deadline (default 5 minutes).
hash     SHA-256 of the exact command. Your yes is bound to this hash: it
         allows that command once and nothing else.
ring     call_human: your phone rings with "Approve: <command>".
wait     interrupt() until resumed with your reply, or with a timeout.
decide   allow on yes for the same hash; deny on no, on a different hash,
         or on timeout.

Who starts it:
- Claude Code: the PreToolUse hook (pairline/hooks/claude_approval.py) holds
  a risky Bash command until this graph decides. Enforced: the agent can't
  skip it.
- Agents without such a hook: the ask_human MCP tool with `command` set.
  Cooperative: it works when the agent asks.
"""

import hashlib
import re
import time
from collections.abc import Awaitable, Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from pairline.steering import is_yes

DEFAULT_TIMEOUT_S = 300
THREAD_PREFIX = "approval-"

# What counts as risky. Matched against each part of a shell command line
# (split on ; && || |), so "cd x && git push" is caught too.
RISKY = [
    (r"^(sudo\s+)?rm\s", "deletes files"),
    (r"^(sudo\s+)?(find\s.*-delete|shred\s|truncate\s)", "deletes data"),
    (r"^git\s+push\b", "pushes to a remote"),
    (r"^git\s+(reset\s+--hard|clean\s+-[a-z]*f|branch\s+-D|checkout\s+--\s|restore\s)",
     "throws away git changes"),
    (r"^(npm|pnpm|yarn|bun)\s+(i|install|add|publish)\b", "installs or publishes packages"),
    (r"^(pip3?|uv\s+pip|python3?\s+-m\s+pip)\s+install\b", "installs packages"),
    (r"^uv\s+(add|remove|publish)\b", "changes packages"),
    (r"^(apt|apt-get|brew|cargo|gem|go)\s+(install|add)\b", "installs packages"),
    ((r"^(cdk|sam|serverless|sls|terraform|pulumi|vercel|netlify|fly|wrangler)\s+"
     r"(deploy|apply|destroy|up|publish)\b"), "deploys"),
    ((r"^aws\s+(cloudformation\s+(deploy|delete-stack|create-stack|update-stack)|"
     r"s3\s+(rm|rb|sync)|lambda\s+(update|delete|create))"), "changes AWS resources"),
    (r"^(docker|kubectl|helm)\s+(push|apply|delete|rm|rmi|install|upgrade)\b", "deploys"),
    (r"(^|\s)(uv\s+run\s+)?python3?\s+\S*deploy\S*\.py\b", "deploys"),
    (r"^(curl|wget)\s.*\|\s*(sudo\s+)?(ba|z)?sh\b", "runs a downloaded script"),
]  # fmt: skip
SPLIT = re.compile(r"\s*(?:;|&&|\|\||\n)\s*")


def risk(command: str) -> str | None:
    """Why this shell command needs your yes, or None if it doesn't."""
    whole = command.strip()
    parts = [whole, *SPLIT.split(whole)]
    for part in parts:
        part = re.sub(r"^(env\s+)?([A-Z_][A-Z0-9_]*=\S*\s+)+", "", part.strip())
        for pattern, why in RISKY:
            if re.search(pattern, part):
                return why
    return None


def command_hash(command: str) -> str:
    return hashlib.sha256(command.encode()).hexdigest()


def ring_reason(command: str, why: str) -> str:
    short = command if len(command) <= 120 else command[:117] + "..."
    return f"Approve? It wants to run: {short} ({why})"


class ApprovalState(TypedDict, total=False):
    session_id: str
    agent: str
    tool: str
    command: str
    cwd: str | None
    why: str
    timeout_s: int
    deadline: float  # epoch seconds
    hash: str
    call_id: str | None
    status: str  # holding, waiting, allowed, denied
    decision: str  # allow, deny
    decided_by: str  # human, timeout
    note: str
    created: float
    reply: dict  # {"reply": "yes", "hash": ...} or {"timeout": True}


# ring(thread_id, state) -> call id. Uses the thread id as the idempotency key,
# so a graph that re-runs the node after a crash never rings twice.
Ringer = Callable[[str, ApprovalState], Awaitable[str | None]]


def build_graph(ring: Ringer) -> StateGraph:
    def hold(state: ApprovalState) -> ApprovalState:
        now = time.time()
        timeout_s = int(state.get("timeout_s") or DEFAULT_TIMEOUT_S)
        return {
            "status": "holding",
            "created": now,
            "timeout_s": timeout_s,
            "deadline": now + timeout_s,
            "why": state.get("why") or risk(state["command"]) or "needs your approval",
        }

    def hash_node(state: ApprovalState) -> ApprovalState:
        return {"hash": command_hash(state["command"])}

    async def ring_node(state: ApprovalState, config) -> ApprovalState:
        call_id = await ring(config["configurable"]["thread_id"], state)
        return {"call_id": call_id, "status": "waiting"}

    def wait(state: ApprovalState) -> ApprovalState:
        # Pauses here, saved in SQLite, until your reply or the deadline.
        reply = interrupt(
            {"approve": state["command"], "hash": state["hash"], "why": state["why"]}
        )
        return {"reply": reply}

    def decide(state: ApprovalState) -> ApprovalState:
        reply = state.get("reply") or {}
        if reply.get("timeout"):
            return {
                "status": "denied",
                "decision": "deny",
                "decided_by": "timeout",
                "note": "No answer before the deadline, so it was denied.",
            }
        if reply.get("hash") not in (None, state["hash"]):
            return {
                "status": "denied",
                "decision": "deny",
                "decided_by": "human",
                "note": "The yes was for a different command, so this one is denied.",
            }
        if is_yes(reply.get("reply")):
            return {
                "status": "allowed",
                "decision": "allow",
                "decided_by": "human",
                "note": "Your human said yes to this exact command.",
            }
        return {
            "status": "denied",
            "decision": "deny",
            "decided_by": "human",
            "note": "Your human said no.",
        }

    graph = StateGraph(ApprovalState)
    graph.add_node("hold", hold)
    graph.add_node("hash", hash_node)
    graph.add_node("ring", ring_node)
    graph.add_node("wait", wait)
    graph.add_node("decide", decide)
    graph.add_edge(START, "hold")
    graph.add_edge("hold", "hash")
    graph.add_edge("hash", "ring")
    graph.add_edge("ring", "wait")
    graph.add_edge("wait", "decide")
    graph.add_edge("decide", END)
    return graph
