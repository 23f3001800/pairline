// How people install Pairline on their laptop. One place, used by /setup and /docs.
// Until the package is on PyPI, uv installs it straight from GitHub (no clone).
export const INSTALL_PACKAGE = 'uv tool install git+https://github.com/23f3001800/pairline';
export const START = 'pairline up';
export const CHECK = 'pairline doctor';

export const AGENT_SETUP: { id: string; name: string; line: string; approvals: string }[] = [
  {
    id: 'claude',
    name: 'Claude Code',
    line: 'pairline install claude',
    approvals: 'Enforced (PreToolUse hook)',
  },
  {
    id: 'gemini',
    name: 'Gemini CLI',
    line: 'pairline install gemini',
    approvals: 'Enforced (BeforeTool hook)',
  },
  {
    id: 'cursor',
    name: 'Cursor',
    line: 'pairline install cursor',
    approvals: 'Enforced (beforeShellExecution hook)',
  },
  {
    id: 'copilot',
    name: 'GitHub Copilot CLI',
    line: 'pairline install copilot',
    approvals: 'Enforced (preToolUse hook)',
  },
  {
    id: 'codex',
    name: 'Codex CLI',
    line: 'pairline install codex',
    approvals: 'Asked, not enforced (no hooks: the agent uses ask_human)',
  },
];
