"""Claude Code PostToolUse hook (kept for existing settings).

Now the same as `python -m pairline.hooks.activity --agent claude`: it adds
the finished tool call to the live feed and hands the agent any new
instructions from you as additionalContext. Silent if the daemon is down.
"""

from pairline.hooks.activity import main as _main


def main() -> None:
    _main(["--agent", "claude"])


if __name__ == "__main__":
    main()
