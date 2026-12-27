"""Shared test setup: steering state in a temp SQLite file, offline parser."""

import pytest


@pytest.fixture(autouse=True)
def pairline_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PAIRLINE_DB", str(tmp_path / "steering.sqlite"))
    monkeypatch.setenv("PAIRLINE_STEER_PARSER", "rules")  # no model calls in tests
    # Offline: the guardrail tests use a fake Bedrock client (test_guard.py).
    monkeypatch.delenv("PAIRLINE_GUARDRAIL_ID", raising=False)
