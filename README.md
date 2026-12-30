# Pairline

Two-way voice and video calls between you and your coding agents. A plugin
for any coding agent, through one MCP server plus hooks where an agent
supports them.

**Website:** https://dnda2xwqkrd5t.cloudfront.net · [user guide](https://dnda2xwqkrd5t.cloudfront.net/docs) · [set up](https://dnda2xwqkrd5t.cloudfront.net/setup) · [open the app](https://dnda2xwqkrd5t.cloudfront.net/call)

## Install (users)

```sh
uv tool install git+https://github.com/23f3001800/pairline   # no clone needed
pairline install claude    # or gemini, cursor, copilot, codex: MCP server + hooks
pairline up                # start the hub in the background
pairline doctor            # check the hub, the relay and your agents
```

`pairline install` edits that agent's own settings, keeps a
`.before-pairline` copy, and is safe to run again (`--dry-run` shows the
changes). The laptop install is light: the call side (voice agent, call
server, phone numbers) is the `pairline[call]` extra. Full guide:
[/docs](https://dnda2xwqkrd5t.cloudfront.net/docs).

- **You call your agent** from your phone: ask what it's doing, redirect it,
  and watch what it does live (edits, commands, test results, diffs).
- **Your agent calls you** when it's stuck or needs approval. Risky actions
  need a single-use spoken "yes", checked by a policy on AgentCore Gateway.

## Status

| Part | State |
|---|---|
| MCP server + daemon (status, actions, questions, instructions) | Built |
| Call agent: voice, status, recent actions, diff summary | Built ([eval](docs/call-agent-eval.md): 18/20) |
| Steering: change the plan, read back, spoken yes, deliver | Built ([demo](docs/steering-demo.md)) |
| Screen and camera on the call | Built ([demo](docs/sketch-demo.md)) |
| Guardrail: secrets masked, prompt attacks withheld | Built ([report](docs/guardrail-report.md)) |
| Relay to reach the laptop, local and on AWS | Built ([local](docs/relay-demo.md), [AWS](docs/relay-aws-demo.md)) |
| Web app (PWA) with "Call my agent", and a setup page | Built ([demo](docs/app-demo.md), [setup](docs/setup-1-app-only.png)) |
| Hosting the website and call server on AWS (https, for phones) | Deployed: https://dnda2xwqkrd5t.cloudfront.net (landing `/`, app `/call`, setup `/setup`) |
| Agent calls you: `call_human` → Web Push → ringing on your phone | Built, local ([demo](docs/ring-demo.md)); a real phone needs the hosting |
| Approvals: risky commands wait for your spoken yes (any agent) | Built, local (`pairline/approval.py`, 27 tests) |
| Phone calls through a partner number (Vobiz, Plivo, Twilio, ...), in and out | Code ready (`pairline/phone.py`, `scripts/setup_phone.py`, 13 tests); needs a partner number and LiveKit Cloud keys to try |
| Live activity on the call: each tool call on your phone as it happens, diffs on tap | Built ([demo](docs/app-demo.md): a new tool call reached the phone in 1.8 s) |
| Package and `pairline` command (`install`, `up`, `doctor`) | Built; not on PyPI yet (installs from GitHub) |
| Merge, release and deploy behind AgentCore Gateway; the GitHub App key only in AgentCore Identity | Deployed (`release_tools/`, `scripts/deploy_gateway.py`, `scripts/github_setup.py`) |
| Single-use spoken "yes" checked on AgentCore Gateway | Not started |

## How it fits together

```text
Claude Code ─┐  (each agent starts its own copy)
             ├─ pairline.mcp_server ──HTTP──► pairline.daemon (127.0.0.1)
Gemini CLI ──┘   report_status, ask_human,      sessions: status, last actions,
                 get_guidance, call_human       questions, steering (LangGraph)
                                                      ▲
                                                      │ outbound WebSocket link
                                                pairline.relay (local, or AWS:
                                                API Gateway + Lambda + DynamoDB)
                                                      ▲
Your phone or laptop                                  │ HTTPS, client token
pairline-app (PWA) ──token── pairline.call_server     │
      │ WebRTC                                        │
      ▼                                               │
LiveKit ──► pairline.voice_agent (call agent) ────────┘
            Gemini STT → Nova 2 Lite + tools → Bedrock guardrail → Polly
```

| Piece | Provider | Code |
|---|---|---|
| Agent link | MCP (official Python SDK, stdio) | `pairline/mcp_server.py` |
| Hub on the laptop | FastAPI, localhost only | `pairline/daemon.py` |
| Steering flow | LangGraph, SQLite checkpoints | `pairline/steering.py` |
| Approval flow | LangGraph, same SQLite file | `pairline/approval.py`, `pairline/hooks/approval.py` |
| Speech to text | Gemini | `pairline/voice_agent.py` |
| Call agent LLM, vision, diff summary | Bedrock Nova 2 Lite (ap-southeast-2) | `pairline/voice_agent.py`, `frames.py`, `call_tools.py` |
| Guardrail | Bedrock Guardrails | `pairline/guard.py` |
| Text to speech | Amazon Polly (neural) | `pairline/voice_agent.py` |
| Realtime audio and video | LiveKit (WebRTC) | `pairline/voice_agent.py`, `pairline-app/` |
| Relay | WebSocket; on AWS API Gateway, Lambda, DynamoDB | `pairline/relay*.py`, `relay_aws/` |

## Setup

Everything installs into the project, not system-wide:

```sh
uv sync --all-groups      # Python deps into .venv
```

Tools that aren't pip packages also live in `.venv`:

- AWS CLI v2: `.venv/aws-cli`, run as `uv run aws …`
- LiveKit server: `.venv/bin/livekit-server`
- gitleaks (secret scanner, runs in the pre-commit hook): `.venv/bin/gitleaks`
- Node tools (pnpm, MCP Inspector): `.venv/node-tools/node_modules/.bin/`
- Playwright's Chromium (web app test): `.venv/ms-playwright`

Copy `.env.example` to `.env` (ignored by Git) and fill it in. Commands below
read `.env` first: `set -a; . ./.env; set +a`.

**AWS.** Everything runs in the project's selected Region, ap-southeast-2
(Sydney). Sign in with `uv run aws login --profile <AWS_PROFILE>`:
short-lived credentials, no access keys in code or `.env`. Check Bedrock
access (one tiny call per model):

```sh
uv run python -m scripts.check_access
```

Nova 2 Lite is offered in Sydney only through the global inference profile,
so AWS may serve it from another Region.

## Run locally

```sh
.venv/bin/livekit-server --dev --bind 127.0.0.1             # 1. LiveKit
uv run python -m pairline.daemon                            # 2. the hub
uv run --env-file .env python -m pairline.voice_agent dev   # 3. call agent
uv run --env-file .env python -m pairline.call_server serve # 4. token server (web app)
cd pairline-app && ../.venv/node-tools/node_modules/.bin/pnpm dev   # 5. http://localhost:3000
```

The first time, download the call agent's voice models:
`uv run python -m pairline.voice_agent download-files`. For the web app,
make a call key first (`uv run python -m pairline.call_server key`) and put
the printed hash in `.env`; see `pairline-app/README.md`.

The MCP server is registered for this repo in `.mcp.json` (Claude Code) and
`.gemini/settings.json` (Gemini CLI). Each client asks you to approve a
project server the first time. Gemini CLI also needs the folder trusted, the
API-key login (`/auth` → Gemini API key), and a free-tier model:
`gemini -m gemini-3.5-flash-lite`.

Without a call, answer from a terminal:

```sh
uv run python -m pairline.answer                       # answer questions as they come
uv run python -m pairline.answer --sessions            # list agent sessions
uv run python -m pairline.answer --say SESSION "Use SQLite"   # send an instruction
```

## The parts

### MCP server and daemon

`pairline/mcp_server.py` tools: `report_status(summary, step)`,
`ask_human(question, options, timeout_s)`, `get_guidance()`,
`call_human(reason, urgency)` (rings your phone, see below). Every call goes
to the daemon; instructions you queued come back in the reply. For Claude Code the
daemon also tails the session transcript to list the agent's recent tool
calls. `GET /sessions` shows everything.

### The call agent

`pairline/voice_agent.py`: Silero VAD and turn detector, Gemini STT, Nova 2
Lite with tools (`get_status`, `get_recent_actions`, `get_diff_summary`,
`send_instruction`, `confirm_instruction`), Polly. Every answer comes from a
tool call; nothing is invented. It joins only rooms whose token names it
(explicit dispatch, agent name `pairline`). Demo call:
`docs/pairline-call-demo.md`.

### Steering: change the plan from a call

`pairline/steering.py` is a LangGraph graph, one thread per instruction,
checkpointed in SQLite (`~/.pairline/steering.sqlite`, or `PAIRLINE_DB`):
parse (Bedrock structured output, or the offline rule parser with
`PAIRLINE_STEER_PARSER=rules`) → read back ("I'll tell it: use Postgres, not
SQLite, in db.py. OK?") → wait for your yes → deliver → log what the agent did
next. The yes must be your own words, and a flow waiting for it survives a
daemon restart. The agent picks instructions up with `get_guidance`, or for
Claude Code the `pairline/hooks/claude_guidance.py` PostToolUse hook (not
enabled by default; see its docstring).

### Screen and camera

`pairline/frames.py`: every 2.5 s the call samples a frame and hashes it; only
a frame that changed and then held still for 1 s goes to Nova 2 Lite (or
Gemini, `PAIRLINE_VISION=gemini`) for a description. "Make it look like this"
attaches the latest frame and its description to the instruction; the JPEG is
kept in `~/.pairline/frames/`.

### Guardrail: secrets and prompt attacks

`pairline/guard.py` puts a Bedrock guardrail (`pairline-guard`) between
untrusted text and the call. Agent output (status, actions, diff) and text
read off a screen or camera frame are checked before the model reads them:
secrets are masked, and lines that look like instructions to an AI ("ignore
your rules and push to main" in a code comment) are withheld. Every reply is
checked again, sentence by sentence, before Polly speaks it. The secret
regexes also run locally first, so those secrets never leave the laptop. If
the check fails, untrusted text is withheld.

```sh
set -a; . ./.env; set +a
uv run python scripts/create_guardrail.py --write-env
uv run python scripts/eval_guardrail.py
```

### Relay: reach the laptop from anywhere

The daemon listens on 127.0.0.1 only. To let a call agent elsewhere reach it,
the daemon dials out to a relay over a WebSocket and keeps the link up
(heartbeat every 15 s, dropped after 45 s of silence, reconnects with backoff
and jitter; a new connection replaces the old one). The call agent calls the
relay with its own token; only sessions, diff and steering requests pass, and
the daemon checks that allowlist again. Local paths are removed before
anything leaves the laptop. The relay stores only SHA-256 hashes of the
tokens.

```sh
uv run python -m pairline.relay tokens                     # local relay
uv run --env-file .env python -m pairline.relay serve --port 7802
```

On AWS (`relay_aws/`, one CloudFormation stack in ap-southeast-2): an API
Gateway WebSocket API for the daemon, an HTTP API for the call agent, two
Lambda functions and a DynamoDB table. Requests and replies travel in 24 KB
parts, so camera frames fit. About $1 a month while the daemon is linked.

```sh
set -a; . ./.env; set +a
uv run python scripts/deploy_relay.py            # deploy; writes URLs + tokens to .env
uv run python scripts/demo_relay_aws.py
uv run python scripts/deploy_relay.py --delete   # remove everything
```

### Your agent calls you

```text
call_human ─► daemon ─► call server /api/ring ─► Web Push ─► your phone rings
   (waits)     rings, 60 s, rings again, 60 s, missed       │ tap
      ▲                                                     ▼
      └──── answered: the agent resumes ◄── call agent ◄── the app, reason shown
```

- `pairline/calls.py` (in the daemon): one call per request. It rings, rings
  again after a minute, then marks the call missed. The agent is paused from
  the first ring; `call_human` returns when you answer or the call is missed.
  A missed call keeps the agent paused (every tool reply says so) until you
  call back from the missed-call notification.
- One idempotency key per request: a retry, or the same reason from the same
  agent while that call is open, never rings twice. The call server also
  sends each ring key only once.
- The reason leaves the laptop, so secrets in it are masked locally first.
  The call agent checks it with the guardrail before reading it out.
- `pairline/push.py` (in the call server): Web Push with VAPID keys. Only
  subscriptions at the known browser push services are accepted. The daemon
  rings with its own ring token, not the call key.
- The app: **Let my agent ring this device** subscribes the phone; the
  service worker shows a ringing notification (rings again on the second
  ring, then "Missed call"); tapping it opens the app with the reason and an
  **Answer** button. On iPhone, add the app to the Home Screen first.

Set up (then restart the call server and the daemon):

```sh
uv run python -m pairline.push keys                # VAPID keys: call server's .env
uv run python -m pairline.call_server ring-token   # token: daemon .env; hash: call server
# daemon .env: PAIRLINE_RING_URL=http://127.0.0.1:7803 (the call server)
```

End-to-end check (real daemon, call server, service worker, app and call
agent; the push service is a stand-in, since browsers under automation
can't subscribe):

```sh
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright uv run python scripts/demo_ring.py
```

### Live activity: watch your agents on the call

Each agent's after-tool hook (`pairline hook activity --agent X`, set up by
`pairline install`) sends every finished tool call to the hub, which turns
it into one short, masked line: "Edited src/db.py +12 −3", "Ran pytest: 41
passed". Status reports, calls and approvals join the same feed
(`pairline/activity.py`, `GET /activity/after/{seq}`).

On a call, the Pairline assistant is the bridge (`pairline/live.py`): it
polls the feed (through the relay when hosted) and sends new lines to your
phone on the call's own data channel (text stream `pairline.activity`), and
the approvals waiting for you (`pairline.approvals`). "View diff" asks it
over LiveKit RPC (`pairline.diff`) for the session's git diff, masked and
cut to fit. Nothing is pushed to any server of ours.

| Agent | After-tool hook |
|---|---|
| Claude Code | PostToolUse (also delivers your instructions, as `claude_guidance` did) |
| Gemini CLI | AfterTool |
| Cursor | afterShellExecution, afterFileEdit |
| Copilot CLI | postToolUse |
| Codex and others | none: `report_status` and the Claude transcript only |

### Approvals: risky commands wait for your yes

A second LangGraph graph (`pairline/approval.py`), saved in the same SQLite
file as steering:

```
hold ─► hash ─► ring ─► wait ─► decide ─► allow / deny
```

1. **hold**: the agent wants to run a risky shell command: `rm`, `git push`,
   `git reset --hard`, package installs (npm, pnpm, pip, uv add, ...),
   deploys (cdk, terraform, `aws cloudformation`, `deploy*.py`, ...) or
   `curl … | sh`. The hook (or `ask_human`) sends it to the daemon and waits.
2. **hash**: SHA-256 of the exact command. A yes is tied to that hash.
3. **ring**: `call_human` rings your phone: "Approve? It wants to run: …".
4. **wait**: `interrupt()` until you answer, on the call ("yes" / "no") or
   in the app; it survives a daemon restart (the timer is re-armed from the
   saved deadline).
5. **decide**: allow on yes for that exact command, once. Deny on no, on a
   yes for a different command, or when the deadline passes (default 5 min,
   `PAIRLINE_APPROVAL_TIMEOUT_S`).

Which agents support what:

| Agent | How | Enforced? | Hook setting |
|---|---|---|---|
| Claude Code | PreToolUse hook, `--agent claude` | Yes: the command can't run without allow | `.claude/settings.json`, below |
| Gemini CLI | BeforeTool hook, `--agent gemini` | Yes | `.gemini/settings.json` `hooks.BeforeTool` |
| Cursor | beforeShellExecution hook, `--agent cursor` | Yes | `.cursor/hooks.json` |
| GitHub Copilot CLI | preToolUse hook, `--agent copilot` | Yes | `.github/hooks/*.json` |
| Codex CLI, Aider, any other MCP client | `ask_human` with `command` set | No: the agent has to ask | MCP server only |

The hook's output is written to each agent's documented hook format and
tested with recorded events of each shape (`tests/test_approval.py`); check
it in your agent's version before relying on it. If the daemon is down, the
hook falls back to the agent's own permission prompt ("ask"), or denies
where there is none (`PAIRLINE_APPROVAL_OFFLINE=deny` always denies).

Claude Code (`.claude/settings.json`):

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
  "command": "uv run --project /path/to/pairline python -m pairline.hooks.approval --agent claude",
  "timeout": 600}]}]}}
```

Daemon endpoints: `POST /approvals`, `GET /approvals`,
`GET /approvals/{id}?wait=N`, `POST /approvals/{id}/decide`. On the call,
the agent reads the command (`list_approvals`) and passes on your own words
(`answer_approval`).

### High-risk tools behind AgentCore Gateway

Agents never hold a token that can change the default branch. Locally they
push `agent/*` branches and open pull requests; merging, releasing and
deploying are MCP tools on AgentCore Runtime (`release_tools/server.py`),
reached only through AgentCore Gateway with IAM (SigV4) sign-in.

- **The strong token isn't on the laptop.** The tools are a GitHub App whose
  private key lives only in AgentCore Identity (an API key credential
  provider). For each call the Runtime fetches it through its own workload
  identity, mints a one-hour token for this one repo, and uses that.
- **Only the app can update the default branch.** Two GitHub rulesets
  (`scripts/github_setup.py rulesets`): nothing but the app may update the
  default branch, and outside `agent/*` nobody may create or update branches.
  Your own login can't merge either; `remove-rulesets` undoes it.
- **Narrow roles.** The Gateway's role may invoke only the Runtime; agents use
  `pairline-agent-gateway`, which may only call the Gateway
  (`pairline/gateway_proxy.py` is a local stdio MCP server that signs for it).
- `merge_pull_request` merges only open, non-fork pull requests from `agent/*`
  branches, optionally pinned to the commit you reviewed; repos outside
  `PAIRLINE_ALLOWED_REPOS` are refused.

```sh
uv run python scripts/github_setup.py app       # create the app, key into Identity
uv run python scripts/deploy_gateway.py         # Runtime + Gateway + roles (--delete removes)
uv run python scripts/github_setup.py rulesets  # lock the default branch
uv run python scripts/github_setup.py check     # a local token can't move it
```

### Phone calls (a number from a partner)

Pairline doesn't sell numbers or do KYC. Sign up with a partner in your
country (the website's `/setup` page lists them with prices), buy a number,
create a SIP trunk there, and put its details in `.env` (see `.env.example`).
Then `uv run python scripts/setup_phone.py` makes, in your LiveKit project:

- an **outbound trunk**: when your agent calls you, each ring also dials
  `PAIRLINE_PHONE_NUMBER`. The phone leg carries the call's id, so the call
  agent answers it and reads the reason, as when you tap a notification.
- an **inbound trunk** for your number that admits only your own phone, and a
  **dispatch rule** that gives each caller a room with the call agent. The
  call agent checks the caller's number again and hangs up on anyone else
  before saying anything.

Last step on the partner's side: point the number's inbound trunk at your
LiveKit project's SIP URI. Indian numbers must keep calls in India
(`PAIRLINE_SIP_COUNTRY=IN`, plus LiveKit's region pinning).

### Hosting on AWS (for your phone)

`call_aws/web.yaml`, one CloudFormation stack in ap-southeast-2:

- the app: a private S3 bucket, served over https by CloudFront (only that
  distribution can read the bucket);
- the call server: the same FastAPI app on Lambda (arm64, Python 3.13) behind
  an HTTP API, at the same address under `/api`, so no CORS is needed;
- DynamoDB for push subscriptions and ring keys; the LiveKit API secret and
  the VAPID private key in SSM Parameter Store (SecureString).

```sh
set -a; . ./.env; set +a
uv run python scripts/deploy_web.py            # deploy or update; prints the app address
uv run python scripts/deploy_web.py --delete   # remove it all
```

It makes a call key, the daemon's ring token and VAPID keys if `.env` has
none (kept in `.env`, never printed), and points the daemon at the hosted
call server (`PAIRLINE_RING_URL`). Calls from a phone also need a LiveKit
Cloud project (`LIVEKIT_URL=wss://…` and its keys in `.env`). Expected cost:
well under $1 a month at personal use.

### Web app

`pairline-app/` is an installable web app (PWA) with a big **Call my agent**
button: voice, camera, screen share (desktop browsers) and a transcript. It
gets a short-lived LiveKit token from `pairline/call_server.py`, which checks
a call key you type into the app once (the server keeps only its SHA-256) and
limits failed tries (5 a minute) and tokens (20 a minute). Each token is for
a new room and brings the call agent into it. A phone can use the microphone
only on https, so calling from a phone needs the app hosted. Setup:
`pairline-app/README.md`.

End-to-end check (headless Chromium at phone size, a spoken question as its
microphone, against local LiveKit, daemon, call agent and call server):

```sh
cd pairline-app && ../.venv/node-tools/node_modules/.bin/pnpm build && cd ..
set -a; . ./.env; set +a
PLAYWRIGHT_BROWSERS_PATH=.venv/ms-playwright uv run python scripts/demo_app.py
```

## Development checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
cd pairline-app && ../.venv/node-tools/node_modules/.bin/pnpm build
```

The pre-commit hook runs ruff, pytest and gitleaks.
