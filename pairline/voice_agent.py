"""The Pairline call agent: you phone in and ask what your coding agents are doing.

    your mic ─► Silero VAD + turn detector ─► Gemini STT
             ─► Nova 2 Lite (Bedrock, ap-southeast-2) + tools ─► Polly ─► you

Tools (all go through the daemon; nothing is invented):
  get_status(agent)              latest reported status, by step
  get_recent_actions(n, agent)   last n actions (tool calls, questions, ...)
  get_diff_summary(agent)        git diff --stat plus a Nova 2 Lite summary
  send_instruction(text, agent)  start a steering flow, returns the read-back
  confirm_instruction(id)        your own last words (yes/no); delivers on yes

Run (livekit-server --dev and the daemon running):
    uv run --env-file .env python -m pairline.voice_agent dev
"""

import functools
import logging
import os

import httpx
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    RunContext,
    ToolError,
    cli,
    function_tool,
)
from livekit.plugins import aws, silero
from livekit.plugins.google import beta as google_beta

# Imported at load time: the turn detector registers its model runner on
# import, and it must exist in the worker's main process.
from livekit.plugins.turn_detector.english import EnglishModel

from pairline import call_tools
from pairline.sources import DaemonSource, SessionSource

logger = logging.getLogger("pairline.voice")

CALL_MODEL = os.getenv("PAIRLINE_CALL_MODEL", "global.amazon.nova-2-lite-v1:0")
REGION = os.getenv("AWS_REGION", "ap-southeast-2")
POLLY_VOICE = os.getenv("PAIRLINE_POLLY_VOICE", os.getenv("CHIME_POLLY_VOICE", "Ruth"))
GREETING = "Hi, this is Pairline. Ask me what your agent is doing."

INSTRUCTIONS = """\
You are Pairline, on a voice call with a developer about their coding agents.
You know nothing about the agents except what your tools return in this call.

Rules, in order of importance:
1. Call a tool before every answer about an agent, even when you think the tools
   can't answer: get_status for what it is doing or whether it is stuck or done,
   get_recent_actions for what it did, get_diff_summary for what it changed.
2. Say only what the tool results say. Never guess, never add examples, values,
   commands or advice of your own. If the results don't answer the question, say
   "I don't know, the agent hasn't reported that", then stop.
3. Name the step you are quoting, using the word "step": "At the done step, it
   said ...". For actions, use the step each action is labelled with.
4. If an agent asked for a human to step in, say it is blocked and needs you.
5. With more than one agent, say which agent each fact is about.
6. To change what an agent does (a new plan, pause, resume, or an answer to
   its question): call send_instruction with the user's words, read back the
   sentence it returns word for word, and wait. Only after the user replies,
   call confirm_instruction; it reads their reply from the call itself.
7. This is speech: one to three short sentences. No lists, no markdown, no
   code, no long paths or IDs.
"""


def daemon_errors(tool):
    """Turn "can't reach the data" into a plain message the model can read out."""

    @functools.wraps(tool)
    async def wrapper(*args, **kwargs):
        try:
            return await tool(*args, **kwargs)
        except httpx.HTTPError as err:
            logger.warning("tool %s failed: %s", tool.__name__, err)
            raise ToolError(
                "Couldn't reach the Pairline daemon on the laptop, so there is no data."
            ) from None

    return wrapper


class CallAgent(Agent):
    def __init__(self, source: SessionSource, **kwargs) -> None:
        super().__init__(instructions=INSTRUCTIONS, **kwargs)
        self.source = source

    @function_tool()
    @daemon_errors
    async def get_status(self, context: RunContext, agent: str | None = None) -> str:
        """Latest status each coding agent reported (its step and summary).

        Args:
            agent: Optional agent name such as "claude" or "gemini". Leave empty for all agents.
        """
        return await call_tools.get_status(self.source, agent)

    @function_tool()
    @daemon_errors
    async def get_recent_actions(
        self, context: RunContext, n: int = 5, agent: str | None = None
    ) -> str:
        """The coding agent's last n actions: tool calls, status reports, questions.

        Args:
            n: How many recent actions, 1 to 20.
            agent: Optional agent name. Leave empty for the most recently active agent.
        """
        return await call_tools.get_recent_actions(self.source, n, agent)

    @function_tool()
    @daemon_errors
    async def get_diff_summary(
        self, context: RunContext, agent: str | None = None
    ) -> str:
        """What the coding agent has changed: git diff --stat plus a short summary.

        Args:
            agent: Optional agent name. Leave empty for the most recently active agent.
        """
        return await call_tools.get_diff_summary(self.source, agent)

    @function_tool()
    @daemon_errors
    async def send_instruction(
        self, context: RunContext, what_to_tell_it: str, agent: str | None = None
    ) -> str:
        """Prepare an instruction for a coding agent: a change of plan, pause, resume or answer.

        Returns a sentence to read back to the user. Nothing is sent until the
        user says yes and you call confirm_instruction.

        Args:
            what_to_tell_it: The user's words, e.g. "use Postgres, not SQLite, in db.py".
            agent: Optional agent name. Leave empty for the most recently active agent.
        """
        flow = await self.source.steer(what_to_tell_it, agent)
        if "error" in flow:
            return f"Couldn't prepare it: {flow['error']}"
        return (
            f"Read this back word for word, then wait for the user's answer: "
            f'"{flow["read_back"]}" (flow_id {flow["thread_id"]})'
        )

    @function_tool()
    @daemon_errors
    async def confirm_instruction(self, context: RunContext, flow_id: str) -> str:
        """Pass on the user's reply to a read-back: delivers on yes, cancels otherwise.

        Call it right after the user answers the read-back. Their exact words are
        taken from the call itself.

        Args:
            flow_id: The flow_id that send_instruction returned.
        """
        reply = last_user_words(context)
        if not reply:
            return "The user hasn't answered yet. Wait for their yes or no."
        flow = await self.source.confirm(flow_id, reply)
        if "error" in flow:
            return f"Couldn't confirm: {flow['error']}"
        if flow["status"] == "delivered":
            return "Delivered. The agent gets it at its next step."
        return f"Cancelled (the user said: {reply!r}). Nothing was sent to the agent."


def last_user_words(context: RunContext) -> str:
    """What the user actually said last, from the call transcript.

    The yes that releases an instruction must be the user's own words, never
    the model's summary of them (a model once passed "." for a spoken "Yes").
    """
    for item in reversed(context.session.history.items):
        if getattr(item, "role", None) == "user" and item.text_content:
            return item.text_content.strip()
    return ""


def call_llm():
    """Nova 2 Lite on Bedrock by default; PAIRLINE_CALL_LLM=gemini for no AWS."""
    if os.getenv("PAIRLINE_CALL_LLM") == "gemini":
        from livekit.plugins import google

        return google.LLM(
            model=os.getenv("PAIRLINE_GEMINI_MODEL", "gemini-3.5-flash-lite"),
            api_key=os.environ["GEMINI_API_KEY"],
            temperature=0,
        )
    return aws.LLM(model=CALL_MODEL, region=REGION, temperature=0)


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session()
async def pairline_call(ctx: JobContext) -> None:
    session = AgentSession(
        vad=ctx.proc.userdata["vad"],
        stt=google_beta.GeminiSTT(api_key=os.environ["GEMINI_API_KEY"]),
        llm=call_llm(),
        tts=aws.TTS(voice=POLLY_VOICE, speech_engine="neural", region=REGION),
        turn_handling={"turn_detection": EnglishModel()},
    )
    await session.start(room=ctx.room, agent=CallAgent(DaemonSource()))
    await session.say(GREETING)


if __name__ == "__main__":
    cli.run_app(server)
