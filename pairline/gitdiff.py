"""What an agent has changed: `git diff` in the folder the agent works in.

The daemon runs this on the laptop, in the cwd the agent's MCP server
reported. That folder could hold a repo whose own git config runs programs
(an external diff tool, a textconv filter, an fsmonitor hook), so those are
switched off on every command.
"""

import asyncio
from pathlib import Path

PATCH_CHARS = 6000  # enough for a short summary; keeps the model call small
GIT_TIMEOUT_S = 10

SAFE_GIT = [
    "git",
    "-c", "core.fsmonitor=false",
    "-c", "diff.external=",
    "--no-pager",
]  # fmt: skip


async def _git(cwd: str, *args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *SAFE_GIT,
        *args,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), GIT_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return 1, ""
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


async def diff_report(cwd: str | None) -> dict:
    """Uncommitted changes (staged and unstaged) plus new untracked files."""
    if not cwd or not Path(cwd).is_dir():
        return {"cwd": cwd, "is_repo": False, "stat": "", "untracked": [], "patch": ""}
    code, _ = await _git(cwd, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return {"cwd": cwd, "is_repo": False, "stat": "", "untracked": [], "patch": ""}

    no_programs = ("--no-ext-diff", "--no-textconv")
    # HEAD may not exist yet in a brand-new repo: then diff the index.
    has_head = (await _git(cwd, "rev-parse", "--verify", "-q", "HEAD"))[0] == 0
    base = ["HEAD"] if has_head else ["--cached"]
    _, stat = await _git(cwd, "diff", *no_programs, "--stat", *base)
    _, patch = await _git(cwd, "diff", *no_programs, *base)
    _, untracked = await _git(cwd, "ls-files", "--others", "--exclude-standard")
    if len(patch) > PATCH_CHARS:
        patch = patch[:PATCH_CHARS] + "\n… (diff cut short)"
    return {
        "cwd": cwd,
        "is_repo": True,
        "stat": stat.strip(),
        "untracked": untracked.split(),
        "patch": patch,
    }
