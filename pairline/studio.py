"""Both Pairline graphs for LangGraph Studio (`uv run langgraph dev`).

Offline stand-ins, so nothing leaves the laptop: steering uses the rule
parser and only logs what it would deliver; approval only logs the ring.
LangGraph's dev server adds its own checkpointer, so interrupt() pauses
show up in Studio and you resume them there.

Try steering with:  {"session_id": "S", "agent": "claude-code",
                     "utterance": "Tell it to use Postgres, not SQLite, in db.py"}
  then resume with "yes" (or "no"), then with what the agent did.
Try approval with:  {"session_id": "S", "agent": "claude-code",
                     "command": "git push origin main", "timeout_s": 300}
  then resume with {"reply": "yes"} or {"timeout": true}.
"""

import logging

from pairline import approval, steering

logger = logging.getLogger("pairline.studio")


def _deliver(session_id: str, thread_id: str, text: str) -> None:
    logger.info("would deliver to %s (%s): %s", session_id, thread_id, text)


async def _ring(thread_id: str, state: dict) -> str | None:
    logger.info("would ring: %s", approval.ring_reason(state["command"], state["why"]))
    return None


steering_graph = steering.build_graph(steering.rule_parser, _deliver).compile()
approval_graph = approval.build_graph(_ring).compile()
