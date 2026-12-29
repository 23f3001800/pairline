"""`pairline install <agent>`: adds the MCP server and hooks, keeps the rest."""

import json
import sys
import tomllib

import pytest

from pairline import cli


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PAIRLINE_HOME_DIR", str(tmp_path))
    return tmp_path


def test_claude_hooks_and_mcp_keep_other_settings(home):
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(
        json.dumps(
            {
                "theme": "dark",
                "hooks": {
                    "PreToolUse": [{"matcher": "Write", "hooks": [{"command": "mine"}]}]
                },
            }
        )
    )
    cli.install("claude")
    cli.install("claude")  # twice: still one Pairline entry each
    data = json.loads(settings.read_text())
    assert data["theme"] == "dark"
    pre = data["hooks"]["PreToolUse"]
    assert [g["matcher"] for g in pre] == ["Write", "Bash"]
    assert "hook approval --agent claude" in pre[1]["hooks"][0]["command"]
    assert pre[1]["hooks"][0]["timeout"] == 600
    post = data["hooks"]["PostToolUse"]
    assert (
        len(post) == 1
        and "hook activity --agent claude" in post[0]["hooks"][0]["command"]
    )
    server = json.loads((home / ".claude.json").read_text())["mcpServers"]["pairline"]
    assert server["command"] == sys.executable and server["args"] == [
        "-m",
        "pairline",
        "mcp",
    ]
    assert (home / ".claude" / "settings.json.before-pairline").exists()  # a backup


def test_gemini_cursor_copilot(home):
    cli.install("gemini")
    g = json.loads((home / ".gemini" / "settings.json").read_text())
    assert g["mcpServers"]["pairline"]["args"][-1] == "mcp"
    assert g["hooks"]["BeforeTool"][0]["matcher"] == "run_shell_command"
    assert g["hooks"]["BeforeTool"][0]["hooks"][0]["timeout"] == 600_000  # ms
    cli.install("cursor")
    hooks = json.loads((home / ".cursor" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == {
        "beforeShellExecution",
        "afterShellExecution",
        "afterFileEdit",
    }
    assert "--agent cursor" in hooks["beforeShellExecution"][0]["command"]
    cli.install("copilot")
    c = json.loads((home / ".copilot" / "hooks" / "pairline.json").read_text())
    assert c["hooks"]["preToolUse"][0]["timeoutSec"] == 600
    assert (
        "pairline"
        in json.loads((home / ".copilot" / "mcp-config.json").read_text())["mcpServers"]
    )


def test_codex_toml_replaces_only_our_table(home):
    path = home / ".codex" / "config.toml"
    path.parent.mkdir()
    path.write_text('model = "o4"\n\n[mcp_servers.other]\ncommand = "x"\n')
    cli.install("codex")
    cli.install("codex")
    data = tomllib.loads(path.read_text())
    assert data["model"] == "o4" and data["mcp_servers"]["other"]["command"] == "x"
    assert data["mcp_servers"]["pairline"]["args"] == ["-m", "pairline", "mcp"]
    assert path.read_text().count("[mcp_servers.pairline]") == 1


def test_dry_run_writes_nothing(home, capsys):
    cli.install("claude", dry_run=True)
    assert not (home / ".claude").exists()
    assert "PostToolUse" in capsys.readouterr().out


def test_bad_json_is_reported_not_overwritten(home):
    settings = home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text("{not json")
    with pytest.raises(SystemExit, match="isn't valid JSON"):
        cli.install("claude")
    assert settings.read_text() == "{not json"


def test_env_file_and_doctor(home, monkeypatch, capsys):
    (home / ".pairline").mkdir()
    (home / ".pairline" / "env").write_text(
        '# mine\nPAIRLINE_RELAY_URL="https://relay.example"\n'
    )
    assert cli.load_env() == {"PAIRLINE_RELAY_URL": "https://relay.example"}
    monkeypatch.setenv("PAIRLINE_DAEMON_URL", "http://127.0.0.1:9")
    cli.install("gemini")
    assert cli.doctor() == 1  # the hub isn't running
    out = capsys.readouterr().out
    assert (
        "✗ hub" in out and "✓ relay https://relay.example" in out and "✓ gemini" in out
    )
    assert "· claude: `pairline install claude`" in out
