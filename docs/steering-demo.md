# Steering demo

Run on 2026-12-27 07:56 UTC. Call agent: Nova 2 Lite; steering parser: ChatBedrockConverse. The call is text in place of speech.

Started Claude Code on: Build a tiny notes store in this folder, in three steps. Step 1: write db.py with add_note(text) and list_notes() using SQLite. Step 2: write test_db.py with a test for them. Step 3: write a short NOTES.md describing the design.
Agent reported: {'time': '2026-12-27T07:56:15+00:00', 'step': 'step-1', 'summary': 'Starting step 1: writing db.py with add_note(text) and list_notes() on SQLite. Next: test_db.py.'}

## The call
- **You:** Tell it to use Postgres, not SQLite, in db.py
  - tool `get_status` {}
  - tool `send_instruction` {"what_to_tell_it":"use Postgres, not SQLite, in db.py"}
- **Pairline:** I've prepared the instruction. Please confirm by saying "yes" to proceed with telling the agent to use Postgres instead of SQLite in db.py.
- **You:** Yes
  - tool `confirm_instruction` {"flow_id":"268e5bac5b70"}
- **Pairline:** The agent has been instructed to use Postgres instead of SQLite in db.py. It will apply this change at its next step.

## What happened
- 2026-12-27T07:56:26+00:00 instruction_queued: Change of plan from your human: Use Postgres, not SQLite, in db.py (files: db.py)
- 2026-12-27T07:56:29+00:00 instructions_delivered: 1 instruction(s)
- flow 268e5bac5b70: status **done**, parsed {'action': 'redirect', 'text': 'Use Postgres, not SQLite, in db.py', 'files': ['db.py']}
- logged as the agent's next action: `report_status: [step-3] test_db.py is written but not yet run: the test command needs permission approval. Starting step 3: NOTES.md describing the design.`
- db.py mentions Postgres: **True**; still imports sqlite3: **False**
- agent's final status: {'time': '2026-12-27T07:56:47+00:00', 'step': 'done', 'summary': 'db.py now uses Postgres (psycopg 3) per your guidance; test_db.py and NOTES.md match. Nothing has been run: the test needs a Postgres server via TEST_DATABASE_URL. Nothing committed.'}

## db.py written by the agent
```python
"""A tiny notes store backed by Postgres.

Set DATABASE_URL to a Postgres connection string. Requires psycopg 3.
"""

import os

import psycopg


def _connect():
    # Used as a context manager, the connection commits on success,
    # rolls back on error, and is closed either way.
    return psycopg.connect(os.environ["DATABASE_URL"])


def _ensure_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS notes ("
        "id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
        "text TEXT NOT NULL)"
    )


def add_note(text):
    """Store a note and return its id."""
    with _connect() as conn:
        _ensure_table(conn)
        return conn.execute(
            "INSERT INTO notes (text) VALUES (%s) RETURNING id", (text,)
        ).fetchone()[0]


def list_notes():
    """Return all notes as (id, text) tuples, oldest first."""
    with _connect() as conn:
        _ensure_table(conn)
        return conn.execute("SELECT id, text FROM notes ORDER BY id").fetchall()
```

## Reviewer notes

- Done-when met: the change of plan reached the running agent (picked up via
  `get_guidance` 3 s after the yes), and it rewrote db.py for Postgres.
- Nova paraphrased the read-back instead of saying it word for word. The yes
  that released it was still the user's own words (confirm_instruction reads
  them from the call), so nothing was sent on the model's say-so.
- An earlier run with Gemini as the call model passed "." as the reply and the
  flow was cancelled; that is why the reply is no longer a tool argument.
