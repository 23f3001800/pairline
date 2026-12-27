"""Your side of Pairline in a terminal, until the voice and video calls exist.

  uv run python -m pairline.answer                 answer questions as they come in
  uv run python -m pairline.answer --sessions      list agent sessions
  uv run python -m pairline.answer --say SESSION_ID "Use SQLite, not DynamoDB"

Needs the daemon running (uv run python -m pairline.daemon).
"""

import argparse
import os
import sys
import time

import httpx

from pairline import DEFAULT_DAEMON_URL


def client() -> httpx.Client:
    return httpx.Client(
        base_url=os.getenv("PAIRLINE_DAEMON_URL", DEFAULT_DAEMON_URL), timeout=10
    )


def show_sessions(c: httpx.Client) -> None:
    for s in c.get("/sessions").raise_for_status().json():
        status = s["status"] or {}
        print(
            f"{s['id']}  {s['agent']}  [{status.get('step', '-')}] {status.get('summary', '')}"
        )
        for action in s["actions"][-5:]:
            print(f"    {action['time']}  {action['kind']}: {action['detail']}")
        if s["pending_questions"]:
            print(f"    {len(s['pending_questions'])} question(s) waiting")


def answer_loop(c: httpx.Client) -> None:
    print("Waiting for agent questions (Ctrl-C to quit)")
    seen: set[str] = set()
    while True:
        for q in c.get("/questions").raise_for_status().json():
            if q["id"] in seen:
                continue
            seen.add(q["id"])
            print(f"\n[{q['session_id']}] {q['question']}")
            for number, option in enumerate(q["options"], start=1):
                print(f"  {number}. {option}")
            raw = ""
            while not (raw.isdigit() and 1 <= int(raw) <= len(q["options"])):
                raw = input(f"Choose 1-{len(q['options'])}: ").strip()
            reply = c.post(
                f"/questions/{q['id']}/answer",
                json={"choice": q["options"][int(raw) - 1]},
            )
            print(
                "Sent." if reply.is_success else "Too late: the agent stopped waiting."
            )
        time.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer agents and send instructions.")
    parser.add_argument(
        "--sessions", action="store_true", help="list sessions and exit"
    )
    parser.add_argument(
        "--say", nargs=2, metavar=("SESSION_ID", "TEXT"), help="send an instruction"
    )
    args = parser.parse_args()
    try:
        with client() as c:
            if args.sessions:
                show_sessions(c)
            elif args.say:
                session_id, text = args.say
                reply = c.post(
                    f"/sessions/{session_id}/instructions", json={"text": text}
                )
                if reply.status_code == 404:
                    sys.exit(f"No session {session_id!r}. List them with --sessions.")
                reply.raise_for_status()
                print("Queued: the agent gets it with its next Pairline tool call.")
            else:
                answer_loop(c)
    except httpx.TransportError:
        sys.exit(
            "The Pairline daemon isn't running. Start it: uv run python -m pairline.daemon"
        )
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
