"""End-to-end steering demo: a change of plan reaches a running coding agent.

1. Starts a daemon (port 7821, temp SQLite) with the real parser
   (ChatBedrockConverse + structured output).
2. Starts Claude Code on a multi-step task in a throwaway repo; it calls
   get_guidance between steps.
3. Once the agent reports its first step, the call agent (Nova 2 Lite, text
   in place of speech) hears "Tell it to use Postgres, not SQLite, in db.py",
   reads it back, and hears "yes".
4. Waits for the agent to finish, then reports whether db.py uses Postgres and
   what the flow logged as the agent's next action. Writes docs/steering-demo.md.

    uv run --env-file .env python -m scripts.demo_steering
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from livekit.agents import AgentSession

from pairline.sources import DaemonSource
from pairline.voice_agent import CallAgent, call_llm

ROOT = Path(__file__).resolve().parent.parent
PORT = 7821
URL = f"http://127.0.0.1:{PORT}"
REPORT = ROOT / "docs" / "steering-demo.md"

TASK = (
    "Build a tiny notes store in this folder, in three steps. "
    "Step 1: write db.py with add_note(text) and list_notes() using SQLite. "
    "Step 2: write test_db.py with a test for them. "
    "Step 3: write a short NOTES.md describing the design. "
    "Before each step and after the last one, call the pairline get_guidance tool and "
    "follow any guidance it returns (it can change the plan). Also call pairline "
    "report_status at the start of each step (steps 'step-1', 'step-2', 'step-3') and at "
    "the end ('done'). Don't run anything that needs a database server. Don't commit."
)


def log(lines: list[str], text: str) -> None:
    print(text, flush=True)
    lines.append(text)


async def call(utterances: list[str], lines: list[str]) -> list[str]:
    """The phone call, in text: each user line, the agent's tool calls and reply."""
    flow_ids: list[str] = []
    async with call_llm() as llm, AgentSession(llm=llm) as session:
        await session.start(CallAgent(DaemonSource(URL)))
        for said in utterances:
            log(lines, f"- **You:** {said}")
            result = await session.run(user_input=said)
            for e in result.events:
                kind = type(e.item).__name__
                if kind == "FunctionCall":
                    log(lines, f"  - tool `{e.item.name}` {e.item.arguments}")
                    if e.item.name == "confirm_instruction":
                        flow_ids.append(json.loads(e.item.arguments)["flow_id"])
                elif kind == "ChatMessage":
                    log(lines, f"- **Pairline:** {e.item.text_content.strip()}")
    return flow_ids


def main() -> int:
    call_model = (
        "Gemini" if os.getenv("PAIRLINE_CALL_LLM") == "gemini" else "Nova 2 Lite"
    )
    parser = (
        "offline rule parser"
        if os.getenv("PAIRLINE_STEER_PARSER") == "rules"
        else "ChatBedrockConverse"
    )
    lines = [
        "# Steering demo",
        "",
        (
            f"Run on {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}. "
            f"Call agent: {call_model}; steering parser: {parser}. "
            "The call is text in place of speech."
        ),
        "",
    ]
    tmp = Path(tempfile.mkdtemp(prefix="pairline-steer-"))
    work = tmp / "project"
    work.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CLAUDE_CODE_SESSION", "PAIRLINE"))
    }
    daemon_log = (tmp / "daemon.log").open("w")  # closed in finally
    daemon = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "pairline.daemon:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT, env={**env, "PAIRLINE_DB": str(tmp / "steering.sqlite"),
                       "PAIRLINE_STEER_PARSER": os.getenv("PAIRLINE_STEER_PARSER", "")},
        stdout=daemon_log, stderr=subprocess.STDOUT,
    )  # fmt: skip
    agent = None
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{URL}/health", timeout=0.5).is_success:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        config = tmp / "mcp.json"
        server = {
            "type": "stdio",
            "command": str(ROOT / ".venv" / "bin" / "python"),
            "args": ["-m", "pairline.mcp_server"],
            "env": {
                "PYTHONPATH": str(ROOT),
                "PAIRLINE_DAEMON_URL": URL,
                "PAIRLINE_AGENT": "claude-code",
            },
        }
        config.write_text(json.dumps({"mcpServers": {"pairline": server}}))
        tools = [
            "mcp__pairline__report_status",
            "mcp__pairline__get_guidance",
            "Read",
            "Edit",
            "Write",
            "Glob",
        ]
        agent = subprocess.Popen(
            ["claude", "-p", TASK, "--mcp-config", str(config), "--strict-mcp-config", "--allowedTools", *tools],
            cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        log(lines, "Started Claude Code on: " + TASK.split(" Before")[0])

        # Wait for the agent to start working (first status report).
        for _ in range(240):
            sessions = httpx.get(f"{URL}/sessions").json()
            if any(s["status"] for s in sessions):
                break
            time.sleep(0.5)
        log(lines, f"Agent reported: {sessions[0]['status']}")
        log(lines, "")
        log(lines, "## The call")
        said = ["Tell it to use Postgres, not SQLite, in db.py", "Yes"]
        flow_ids = asyncio.run(call(said, lines))

        agent.communicate(timeout=420)
        db = (work / "db.py").read_text() if (work / "db.py").exists() else ""
        session = httpx.get(f"{URL}/sessions").json()[0]
        flows = [
            a
            for a in session["actions"]
            if a["kind"] in ("instruction_queued", "instructions_delivered")
        ]
        log(lines, "")
        log(lines, "## What happened")
        for a in flows:
            log(lines, f"- {a['time']} {a['kind']}: {a['detail']}")
        thread = flow_ids[-1] if flow_ids else None
        if thread:
            flow = httpx.get(f"{URL}/steering/{thread}").json()
            log(
                lines,
                f"- flow {thread}: status **{flow.get('status')}**, parsed {flow.get('steer')}",
            )
            log(lines, f"- logged as the agent's next action: `{flow.get('outcome')}`")
        else:
            log(lines, "- the call agent never confirmed a steering flow")
        uses_pg = any(w in db.lower() for w in ("postgres", "psycopg"))
        still_sqlite = "sqlite3" in db
        log(
            lines,
            f"- db.py mentions Postgres: **{uses_pg}**; still imports sqlite3: **{still_sqlite}**",
        )
        log(lines, f"- agent's final status: {session['status']}")
        log(lines, "")
        log(lines, "## db.py written by the agent")
        lines += ["```python", db.strip(), "```"]
        REPORT.write_text("\n".join(lines) + "\n")
        print(f"\nReport: {REPORT.relative_to(ROOT)}")
        return 0 if uses_pg and not still_sqlite else 1
    finally:
        if agent and agent.poll() is None:
            agent.kill()
        daemon.terminate()
        daemon.wait(timeout=10)
        daemon_log.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
