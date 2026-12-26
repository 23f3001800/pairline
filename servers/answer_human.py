"""Answer questions that agents ask through the pairline MCP server.

Run it in a second terminal and leave it open:

  uv run python -m servers.answer_human

It waits for questions in the inbox (.pairline/questions/, or PAIRLINE_INBOX),
shows each one with numbered options, and writes your choice back. Ctrl-C quits.
"""

import json
import time
from pathlib import Path

from servers.pairline_mcp import questions_dir, write_json_atomically


def pending_questions() -> list[Path]:
    folder = questions_dir()
    if not folder.exists():
        return []
    files = [
        p
        for p in folder.glob("*.json")
        if not p.name.endswith(".answer.json")
        # Already answered, waiting for the server to pick it up: don't re-ask.
        and not p.with_name(f"{p.stem}.answer.json").exists()
    ]
    return sorted(files, key=lambda p: p.stat().st_mtime)


def save_answer(question_path: Path, choice: str) -> None:
    question = json.loads(question_path.read_text(encoding="utf-8"))
    if choice not in question["options"]:
        raise ValueError(f"{choice!r} is not one of the options")
    answer_path = question_path.with_name(f"{question['id']}.answer.json")
    write_json_atomically(answer_path, {"choice": choice})


def ask_in_terminal(question_path: Path) -> None:
    try:
        question = json.loads(question_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return  # it timed out while we were looking
    print(f"\n[{question['id']}] {question['question']}")
    for number, option in enumerate(question["options"], start=1):
        print(f"  {number}. {option}")
    while True:
        raw = input(f"Choose 1-{len(question['options'])}: ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(question["options"]):
            break
        print("Please type one of the numbers.")
    if not question_path.exists():
        print("Too late: the agent stopped waiting for this one.")
        return
    save_answer(question_path, question["options"][int(raw) - 1])
    print("Sent.")


def main() -> None:
    print(f"Waiting for agent questions in {questions_dir()} (Ctrl-C to quit)")
    try:
        while True:
            for question_path in pending_questions():
                ask_in_terminal(question_path)
            time.sleep(0.5)
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
