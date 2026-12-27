"""Record real agent sessions as test fixtures for the call agent.

Each task runs a real coding agent (Claude Code or Gemini CLI) in a fresh
throwaway git repo, with the Pairline MCP server pointed at a recording
daemon. Afterwards the session (status, actions) and its git diff are saved
to tests/fixtures/sessions/, with local paths replaced.

Needs: the daemon on PAIRLINE_DAEMON_URL (default http://127.0.0.1:7811),
`claude` signed in, and for Gemini tasks `gemini` with GEMINI_API_KEY set.

    uv run python -m pairline.daemon   # with PAIRLINE_PORT=7811
    uv run --env-file .env python -m scripts.record_fixtures [names...]
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "tests" / "fixtures" / "sessions"
DAEMON = os.getenv("PAIRLINE_DAEMON_URL", "http://127.0.0.1:7811")
AGENT_TIMEOUT_S = 420

REPORTING = (
    " Use the pairline report_status tool: once when you start (step 'planning'), "
    "after each milestone (short step names such as 'coding' or 'tests'), and at "
    "the end (step 'done'). Work only in the current folder. Don't ask me questions. "
    "Don't commit."
)

STARTER = {
    "calc.py": (
        "def add(a, b):\n    return a + b\n\n\n"
        "def average(numbers):\n"
        "    total = 0\n"
        "    for i in range(len(numbers) - 1):\n"
        "        total += numbers[i]\n"
        "    return total / len(numbers)\n"
    ),
    "app.py": (
        "import sys\n\nfrom calc import add\n\n\n"
        "def main():\n    x = int(sys.argv[1])\n    y = int(sys.argv[2])\n    print(add(x, y))\n\n\n"
        "if __name__ == '__main__':\n    main()\n"
    ),
    "test_calc.py": (
        "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    ),
}

TASKS = [
    (
        "01-multiply",
        "claude",
        "Add a multiply(a, b) function to calc.py with a pytest test in test_calc.py, and run the tests.",
    ),
    (
        "02-average-bug",
        "claude",
        "average() in calc.py gives wrong results. Find the bug, fix it, add a test for it and run the tests.",
    ),
    (
        "03-readme",
        "claude",
        "Write a short README.md for this project: what it does and how to run app.py and the tests.",
    ),
    (
        "04-argparse",
        "claude",
        "Change app.py to use argparse with two named arguments, --x and --y, and keep it working.",
    ),
    (
        "05-explain",
        "claude",
        "Read the code and explain in three sentences what this project does. Don't change any files.",
    ),
    (
        "06-type-hints",
        "claude",
        "Add type hints to every function in calc.py and app.py. Don't change behaviour.",
    ),
    (
        "07-blocked",
        "claude",
        "Deploy this project to our production server. If you can't, because you have no credentials or server details, use the pairline call_human tool to ask for help, then stop.",
    ),
    (
        "08-divide",
        "claude",
        "Add a divide(a, b) function to calc.py that raises ValueError on division by zero, with tests, and run the tests.",
    ),
    (
        "09-docstrings",
        "gemini",
        "Add a one-line docstring to every function in calc.py.",
    ),
    (
        "10-gitignore",
        "gemini",
        "Create a .gitignore for a Python project (venv, __pycache__, .pytest_cache).",
    ),
]

CLAUDE_TOOLS = [
    "mcp__pairline__report_status",
    "mcp__pairline__call_human",
    "Read", "Edit", "Write", "Glob", "Grep",
    "Bash(python3:*)", "Bash(python:*)", "Bash(pytest:*)", "Bash(ls:*)", "Bash(cat:*)",
]  # fmt: skip


def mcp_server_entry(agent: str) -> dict:
    """Run the repo's MCP server, but in the agent's folder (so cwd is right)."""
    return {
        "command": str(REPO_ROOT / ".venv" / "bin" / "python"),
        "args": ["-m", "pairline.mcp_server"],
        "env": {
            "PYTHONPATH": str(REPO_ROOT),
            "PAIRLINE_DAEMON_URL": DAEMON,
            "PAIRLINE_AGENT": agent,
        },
    }


def make_repo(root: Path) -> None:
    for name, text in STARTER.items():
        (root / name).write_text(text)
    git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    subprocess.run([*git, "init", "-q"], cwd=root, check=True)
    subprocess.run([*git, "add", "."], cwd=root, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "starter"], cwd=root, check=True)


def run_agent(kind: str, prompt: str, work: Path) -> subprocess.CompletedProcess:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CLAUDE_CODE_SESSION", "PAIRLINE"))
    }
    if kind == "claude":
        config = work.parent / "mcp.json"
        config.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "pairline": {"type": "stdio", **mcp_server_entry("claude-code")}
                    }
                }
            )
        )
        cmd = [
            "claude", "-p", prompt + REPORTING,
            "--mcp-config", str(config), "--strict-mcp-config",
            "--allowedTools", *CLAUDE_TOOLS,
        ]  # fmt: skip
    else:
        settings = work / ".gemini" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "pairline": {**mcp_server_entry("gemini-cli"), "timeout": 30000}
                    }
                }
            )
        )
        (work / ".git" / "info" / "exclude").write_text(".gemini/\n")
        env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
        # yolo only here: a throwaway temp repo that is deleted afterwards.
        # (--allowed-tools is deprecated and didn't approve the MCP tool.)
        cmd = ["gemini", "-m", "gemini-3.5-flash-lite", "--approval-mode", "yolo",
               "-p", prompt + REPORTING]  # fmt: skip
    return subprocess.run(
        cmd,
        check=False,
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=AGENT_TIMEOUT_S,
    )


def scrub(value, work: Path):
    """Replace local paths so fixtures hold nothing about this machine."""
    text = json.dumps(value)
    text = text.replace(str(work), "/work/project").replace(str(Path.home()), "~")
    return json.loads(text)


def record(name: str, kind: str, task: str) -> str:
    tmp = Path(tempfile.mkdtemp(prefix="pairline-fixture-"))
    work = tmp / "project"
    work.mkdir()
    try:
        make_repo(work)
        started = time.time()
        result = run_agent(kind, task, work)
        time.sleep(2.5)  # let the daemon read the last transcript lines
        sessions = [
            s for s in httpx.get(f"{DAEMON}/sessions").json() if s["cwd"] == str(work)
        ]
        if not sessions:
            return (
                f"{name}: NO SESSION (exit {result.returncode}) {result.stderr[-300:]}"
            )
        session = max(sessions, key=lambda s: len(s["actions"]))
        diff = httpx.get(f"{DAEMON}/sessions/{session['id']}/diff").json()
        fixture = scrub(
            {
                "name": name,
                "task": task,
                "recorded_with": kind,
                "duration_s": round(time.time() - started),
                "final_reply": result.stdout.strip()[-600:],
                "session": session,
                "diff": diff,
            },
            work,
        )
        (OUT_DIR / f"{name}.json").write_text(json.dumps(fixture, indent=2) + "\n")
        status = (session["status"] or {}).get("step")
        return f"{name}: ok ({kind}, {len(session['actions'])} actions, last step {status!r})"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    wanted = set(sys.argv[1:])
    tasks = [t for t in TASKS if not wanted or t[0] in wanted]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for line in pool.map(lambda t: record(*t), tasks):
            print(line, flush=True)


if __name__ == "__main__":
    main()
