"""The `pairline` command: install into your agents, start and check Pairline.

  pairline install claude|gemini|cursor|copilot|codex [--dry-run]
      Adds the Pairline MCP server and its hooks (approvals before risky
      commands, live activity after each tool call) to that agent's own
      settings. Safe to run again: earlier Pairline entries are replaced,
      everything else in the file is kept.
  pairline up        start the hub (daemon) in the background
  pairline down      stop it
  pairline doctor    check the hub, the relay and which agents are set up
  pairline mcp       the MCP server (agents start this themselves)
  pairline daemon    the hub, in the foreground
  pairline hook activity|approval --agent X   (agents run these themselves)

Settings live in ~/.pairline/env (KEY=value lines), read by `up` and `daemon`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from pairline import DEFAULT_DAEMON_URL

AGENTS = ("claude", "gemini", "cursor", "copilot", "codex")
HOOK_TIMEOUT_S = 600  # approvals wait for you


def home() -> Path:
    return Path(os.environ.get("PAIRLINE_HOME_DIR") or Path.home())


def state_dir() -> Path:
    return home() / ".pairline"


def me() -> list[str]:
    """How agents should start Pairline: this Python, so it works from any folder."""
    return [sys.executable, "-m", "pairline"]


def shell(parts: list[str]) -> str:
    return " ".join(f'"{p}"' if " " in p else p for p in parts)


def is_ours(entry) -> bool:
    return "pairline" in json.dumps(entry)


@dataclass
class Change:
    path: Path
    text: str
    note: str


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text() or "{}"
    try:
        return json.loads(text)
    except ValueError as err:
        raise SystemExit(f"{path} isn't valid JSON ({err}); fix it, then run again.")


def _put(groups: list, entry: dict) -> list:
    """Replace any Pairline entry in a hook list with this one."""
    return [g for g in groups if not is_ours(g)] + [entry]


def plan(agent: str) -> list[Change]:
    """The file changes `pairline install <agent>` makes."""
    h = home()
    mcp = [*me(), "mcp"]
    approval = shell([*me(), "hook", "approval", "--agent", agent])
    activity = shell([*me(), "hook", "activity", "--agent", agent])

    if agent == "claude":
        path = h / ".claude" / "settings.json"
        data = _load(path)
        hooks = data.setdefault("hooks", {})
        hooks["PreToolUse"] = _put(
            hooks.get("PreToolUse", []),
            {
                "matcher": "Bash",
                "hooks": [
                    {"type": "command", "command": approval, "timeout": HOOK_TIMEOUT_S}
                ],
            },
        )
        hooks["PostToolUse"] = _put(
            hooks.get("PostToolUse", []),
            {
                "matcher": "*",
                "hooks": [{"type": "command", "command": activity, "timeout": 10}],
            },
        )
        mcp_path = h / ".claude.json"
        mcp_data = _load(mcp_path)
        mcp_data.setdefault("mcpServers", {})["pairline"] = {
            "type": "stdio",
            "command": mcp[0],
            "args": mcp[1:],
        }
        return [
            Change(
                path,
                json.dumps(data, indent=2) + "\n",
                "hooks: approvals, live activity",
            ),
            Change(
                mcp_path,
                json.dumps(mcp_data, indent=2) + "\n",
                "MCP server (user scope)",
            ),
        ]

    if agent == "gemini":
        path = h / ".gemini" / "settings.json"
        data = _load(path)
        data.setdefault("mcpServers", {})["pairline"] = {
            "command": mcp[0],
            "args": mcp[1:],
        }
        hooks = data.setdefault("hooks", {})
        hooks["BeforeTool"] = _put(
            hooks.get("BeforeTool", []),
            {
                "matcher": "run_shell_command",
                "hooks": [
                    {"name": "pairline-approval", "type": "command", "command": approval,
                     "timeout": HOOK_TIMEOUT_S * 1000}
                ],
            },
        )  # fmt: skip
        hooks["AfterTool"] = _put(
            hooks.get("AfterTool", []),
            {
                "matcher": "*",
                "hooks": [
                    {"name": "pairline-activity", "type": "command", "command": activity,
                     "timeout": 10_000}
                ],
            },
        )  # fmt: skip
        return [Change(path, json.dumps(data, indent=2) + "\n", "MCP server and hooks")]

    if agent == "cursor":
        mcp_path = h / ".cursor" / "mcp.json"
        mcp_data = _load(mcp_path)
        mcp_data.setdefault("mcpServers", {})["pairline"] = {
            "command": mcp[0],
            "args": mcp[1:],
        }
        hooks_path = h / ".cursor" / "hooks.json"
        data = _load(hooks_path)
        data.setdefault("version", 1)
        hooks = data.setdefault("hooks", {})
        hooks["beforeShellExecution"] = _put(
            hooks.get("beforeShellExecution", []), {"command": approval}
        )
        for event in ("afterShellExecution", "afterFileEdit"):
            hooks[event] = _put(hooks.get(event, []), {"command": activity})
        return [
            Change(mcp_path, json.dumps(mcp_data, indent=2) + "\n", "MCP server"),
            Change(hooks_path, json.dumps(data, indent=2) + "\n", "hooks"),
        ]

    if agent == "copilot":
        mcp_path = h / ".copilot" / "mcp-config.json"
        mcp_data = _load(mcp_path)
        mcp_data.setdefault("mcpServers", {})["pairline"] = {
            "type": "local",
            "command": mcp[0],
            "args": mcp[1:],
            "tools": ["*"],
        }
        hooks_path = h / ".copilot" / "hooks" / "pairline.json"
        data = {
            "version": 1,
            "hooks": {
                "preToolUse": [
                    {"type": "command", "bash": approval, "timeoutSec": HOOK_TIMEOUT_S}
                ],
                "postToolUse": [
                    {"type": "command", "bash": activity, "timeoutSec": 10}
                ],
            },
        }
        return [
            Change(mcp_path, json.dumps(mcp_data, indent=2) + "\n", "MCP server"),
            Change(
                hooks_path,
                json.dumps(data, indent=2) + "\n",
                "hooks (copy to a repo's .github/hooks/ if your Copilot CLI reads them per repo)",
            ),
        ]

    if agent == "codex":
        path = h / ".codex" / "config.toml"
        text = path.read_text() if path.exists() else ""
        # Drop an earlier [mcp_servers.pairline] table, keep everything else.
        text = re.sub(
            r"(?ms)^\[mcp_servers\.pairline\]\n.*?(?=^\[|\Z)", "", text
        ).rstrip()
        block = (
            "[mcp_servers.pairline]\n"
            f"command = {json.dumps(mcp[0])}\n"
            f"args = {json.dumps(mcp[1:])}\n"
        )
        return [
            Change(
                path,
                (text + "\n\n" if text else "") + block,
                "MCP server (Codex has no hooks: approvals go through ask_human)",
            )
        ]

    raise SystemExit(f"Unknown agent {agent!r}. Pick one of: {', '.join(AGENTS)}")


def install(agent: str, dry_run: bool = False) -> list[Change]:
    changes = plan(agent)
    for change in changes:
        if dry_run:
            print(f"--- {change.path} ({change.note})\n{change.text}")
            continue
        change.path.parent.mkdir(parents=True, exist_ok=True)
        if change.path.exists():
            backup = change.path.with_name(change.path.name + ".before-pairline")
            if not backup.exists():
                shutil.copy2(change.path, backup)
        change.path.write_text(change.text)
        print(f"✓ {change.path}: {change.note}")
    if not dry_run:
        print(f"\n{agent} is set up. Restart it, then run: pairline up")
    return changes


def load_env() -> dict[str, str]:
    """~/.pairline/env as a dict (KEY=value lines, # comments)."""
    path = state_dir() / "env"
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def daemon_url() -> str:
    return os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL)


def healthy(url: str | None = None) -> bool:
    try:
        return httpx.get(f"{url or daemon_url()}/health", timeout=1).is_success
    except httpx.HTTPError:
        return False


def up() -> int:
    if healthy():
        print(f"Pairline is already running at {daemon_url()}.")
        return 0
    state_dir().mkdir(parents=True, exist_ok=True)
    log = (state_dir() / "daemon.log").open("a")
    env = {**os.environ, **load_env()}
    env.setdefault("PAIRLINE_DB", str(state_dir() / "pairline.sqlite"))
    proc = subprocess.Popen(
        [*me(), "daemon"],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=env,
        start_new_session=True,  # keeps running after this terminal closes
    )
    (state_dir() / "daemon.pid").write_text(str(proc.pid))
    for _ in range(40):
        if healthy():
            print(
                f"Pairline is running at {daemon_url()} (log: {state_dir() / 'daemon.log'})."
            )
            return 0
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    print(f"Pairline didn't start; see {state_dir() / 'daemon.log'}.")
    return 1


def down() -> int:
    pid_file = state_dir() / "daemon.pid"
    if not pid_file.exists():
        print("Pairline isn't running (no pid file).")
        return 0
    pid = int(pid_file.read_text())
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Stopped Pairline (pid {pid}).")
    except ProcessLookupError:
        print("Pairline wasn't running.")
    pid_file.unlink(missing_ok=True)
    return 0


def doctor() -> int:
    ok = True
    running = healthy()
    print(
        ("✓" if running else "✗")
        + f" hub at {daemon_url()}"
        + ("" if running else ": run `pairline up`")
    )
    ok &= running
    env = {**load_env(), **os.environ}
    relay = env.get("PAIRLINE_RELAY_URL")
    print(
        ("✓ relay " + relay)
        if relay
        else "· no relay set: your phone reaches Pairline only on this network"
    )
    for agent in AGENTS:
        try:
            found = any(
                c.path.exists() and "pairline" in c.path.read_text()
                for c in plan(agent)
            )
        except SystemExit:
            found = False
        print(
            ("✓ " if found else "· ")
            + agent
            + ("" if found else f": `pairline install {agent}`")
        )
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pairline", description=__doc__.split("\n\n")[0]
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_install = sub.add_parser("install", help="add Pairline to an agent")
    p_install.add_argument("agent", choices=AGENTS)
    p_install.add_argument(
        "--dry-run", action="store_true", help="show the changes only"
    )
    sub.add_parser("up", help="start the hub in the background")
    sub.add_parser("down", help="stop the hub")
    sub.add_parser("doctor", help="check the set-up")
    sub.add_parser("mcp", help="the MCP server")
    sub.add_parser("daemon", help="the hub, in the foreground")
    p_hook = sub.add_parser("hook", help="agents run these")
    p_hook.add_argument("which", choices=["activity", "approval"])
    p_hook.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    if args.cmd == "install":
        install(args.agent, args.dry_run)
        return 0
    if args.cmd == "up":
        return up()
    if args.cmd == "down":
        return down()
    if args.cmd == "doctor":
        return doctor()
    if args.cmd == "mcp":
        from pairline.mcp_server import main as mcp_main

        mcp_main()
        return 0
    if args.cmd == "daemon":
        os.environ.update({k: v for k, v in load_env().items() if k not in os.environ})
        import logging

        import uvicorn

        from pairline import daemon

        logging.basicConfig(
            level=logging.INFO, format="%(asctime)s %(name)s %(message)s"
        )
        uvicorn.run(
            daemon.create_app(),
            host=daemon.HOST,
            port=int(os.getenv("PAIRLINE_PORT", daemon.PORT)),
        )
        return 0
    if args.cmd == "hook":
        if args.which == "activity":
            from pairline.hooks.activity import main as hook_main

            hook_main(args.rest)
        else:
            from pairline.hooks import approval

            sys.argv = ["pairline-hook", *args.rest]
            approval.main()
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
