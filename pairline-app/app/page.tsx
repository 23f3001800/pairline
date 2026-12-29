import Link from 'next/link';
import {
  ArrowRightIcon,
  BellIcon,
  BroadcastIcon,
  CheckCircleIcon,
  ClockIcon,
  EyeIcon,
  FingerprintIcon,
  HardDrivesIcon,
  HashIcon,
  KeyIcon,
  MicrophoneIcon,
  MonitorIcon,
  PhoneIcon,
  PlugsIcon,
  RobotIcon,
  SealCheckIcon,
  VideoCameraIcon,
  XCircleIcon,
} from '@phosphor-icons/react/dist/ssr';
import { CARD, DOCS, SiteShell } from '@/components/site/site-header';

const AGENTS = [
  'Claude Code',
  'Gemini CLI',
  'Cursor',
  'GitHub Copilot CLI',
  'Codex CLI',
  'Any MCP client',
];

const FACTS = [
  ['1', 'MCP server for every agent'],
  ['0', 'lines of code leave your laptop'],
  ['1 yes', 'per risky command, never reused'],
  ['Free', 'in the app, in every country'],
];

function Eyebrow({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-xs font-semibold tracking-[0.18em] text-[#1fd5f9] uppercase">{children}</p>
  );
}

/** The hero's product shot: a call, as the web app shows it. */
function CallWindow() {
  const lines: [string, string, string][] = [
    ['agent', 'claude-code', 'I need your OK before I push. Run git push origin main?'],
    ['you', 'You', 'What changed since the last push?'],
    [
      'agent',
      'claude-code',
      'Two files: db.py moves to Postgres, and tests/test_db.py. 41 tests pass.',
    ],
    ['you', 'You', 'Yes, push it.'],
  ];
  return (
    <div className="relative mx-auto mt-16 max-w-5xl" aria-hidden="true">
      <div className="absolute -inset-x-10 -top-10 bottom-0 rounded-[3rem] bg-gradient-to-b from-[#1fd5f9]/15 to-transparent blur-2xl" />
      <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#0a0f1a] shadow-[0_40px_120px_-20px_rgba(0,0,0,0.8)]">
        <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-3">
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="size-2.5 rounded-full bg-white/15" />
          <span className="ml-3 rounded-md bg-white/5 px-3 py-0.5 font-mono text-[11px] text-white/40">
            pairline / call
          </span>
          <span className="ml-auto inline-flex items-center gap-1.5 text-[11px] text-emerald-400">
            <span className="size-1.5 rounded-full bg-emerald-400" /> 3 agents online
          </span>
        </div>
        <div className="grid md:grid-cols-[1.1fr_1fr]">
          <div className="flex flex-col items-center justify-center gap-6 border-white/[0.06] p-10 md:border-r">
            <div className="relative">
              <span className="absolute inset-0 animate-ping rounded-full bg-[#1fd5f9]/20" />
              <span className="relative flex size-24 items-center justify-center rounded-full bg-gradient-to-br from-[#3b6cff] to-[#1fd5f9]">
                <RobotIcon weight="fill" className="size-11 text-[#05080f]" />
              </span>
            </div>
            <div className="text-center">
              <p className="text-lg font-semibold">claude-code</p>
              <p className="text-sm text-white/50">On call · 01:42 · paused for approval</p>
            </div>
            <div className="w-full max-w-xs rounded-xl border border-amber-400/30 bg-amber-400/[0.06] p-4">
              <p className="text-xs font-medium text-amber-300">Waiting for your spoken yes</p>
              <p className="mt-2 font-mono text-sm">git push origin main</p>
              <p className="mt-2 flex items-center gap-1 font-mono text-[11px] text-white/40">
                <HashIcon /> sha256 3f9a…c21e · expires in 4:18
              </p>
            </div>
            <div className="flex gap-3">
              {[MicrophoneIcon, VideoCameraIcon, MonitorIcon].map((Icon, i) => (
                <span
                  key={i}
                  className="flex size-11 items-center justify-center rounded-full bg-white/[0.06]"
                >
                  <Icon weight="fill" className="size-5 text-white/80" />
                </span>
              ))}
              <span className="flex size-11 items-center justify-center rounded-full bg-red-500">
                <PhoneIcon weight="fill" className="size-5 rotate-[135deg]" />
              </span>
            </div>
          </div>
          <div className="flex flex-col gap-4 p-6 text-sm">
            <p className="text-xs font-medium tracking-wide text-white/40 uppercase">Transcript</p>
            {lines.map(([who, name, text], i) => (
              <div key={i} className={who === 'you' ? 'self-end text-right' : ''}>
                <p className="text-[11px] text-white/40">{name}</p>
                <p
                  className={`mt-1 inline-block max-w-[300px] rounded-xl px-3 py-2 text-left ${
                    who === 'you' ? 'bg-[#1fd5f9] text-[#05080f]' : 'bg-white/[0.06]'
                  }`}
                >
                  {text}
                </p>
              </div>
            ))}
            <p className="mt-auto flex items-center gap-2 rounded-lg bg-emerald-400/10 px-3 py-2 text-xs text-emerald-300">
              <CheckCircleIcon weight="fill" /> Allowed once. The hook lets this exact command run.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

function FeatureRow({
  eyebrow,
  title,
  body,
  points,
  visual,
  flip = false,
}: {
  eyebrow: string;
  title: string;
  body: string;
  points: string[];
  visual: React.ReactNode;
  flip?: boolean;
}) {
  return (
    <div className="grid items-center gap-12 md:grid-cols-2">
      <div className={flip ? 'md:order-2' : ''}>
        <Eyebrow>{eyebrow}</Eyebrow>
        <h3 className="mt-3 text-3xl font-semibold tracking-tight">{title}</h3>
        <p className="mt-4 leading-relaxed text-white/60">{body}</p>
        <ul className="mt-6 space-y-2.5 text-sm text-white/80">
          {points.map((p) => (
            <li key={p} className="flex gap-2.5">
              <CheckCircleIcon weight="fill" className="mt-0.5 size-4 shrink-0 text-[#1fd5f9]" />
              {p}
            </li>
          ))}
        </ul>
      </div>
      <div className={`${CARD} p-6 ${flip ? 'md:order-1' : ''}`} aria-hidden="true">
        {visual}
      </div>
    </div>
  );
}

function StatusVisual() {
  const rows: [string, string, string][] = [
    ['claude-code', 'Moving db.py to Postgres', 'working'],
    ['gemini-cli', 'Waiting: which test runner?', 'needs you'],
    ['cursor', 'Finished the login page', 'done'],
  ];
  const tone: Record<string, string> = {
    working: 'bg-sky-400/10 text-sky-300',
    'needs you': 'bg-amber-400/10 text-amber-300',
    done: 'bg-emerald-400/10 text-emerald-300',
  };
  return (
    <div className="space-y-3">
      <p className="rounded-xl bg-white/[0.04] px-4 py-3 text-sm">
        <span className="text-white/40">You · </span>“What’s everyone doing?”
      </p>
      {rows.map(([agent, task, state]) => (
        <div
          key={agent}
          className="flex items-center justify-between rounded-xl border border-white/[0.06] px-4 py-3"
        >
          <div>
            <p className="font-mono text-xs text-white/50">{agent}</p>
            <p className="mt-0.5 text-sm">{task}</p>
          </div>
          <span className={`rounded-full px-2.5 py-0.5 text-xs ${tone[state]}`}>{state}</span>
        </div>
      ))}
    </div>
  );
}

function ApprovalVisual() {
  return (
    <div className="space-y-3 font-mono text-[13px]">
      <p className="text-white/40"># PreToolUse hook, any agent</p>
      <div className="rounded-xl border border-white/[0.06] p-4">
        <p className="text-amber-300">risky: pushes to a remote</p>
        <p className="mt-1">$ git push origin main</p>
      </div>
      <div className="grid grid-cols-3 gap-2 text-center text-xs">
        {[
          [CheckCircleIcon, '“yes”', 'allow once', 'text-emerald-300'],
          [XCircleIcon, '“no”', 'deny', 'text-red-300'],
          [ClockIcon, 'silence', 'deny at 5:00', 'text-white/60'],
        ].map(([Icon, said, result, color]) => {
          const I = Icon as typeof CheckCircleIcon;
          return (
            <div key={said as string} className="rounded-xl bg-white/[0.04] p-3">
              <I weight="fill" className={`mx-auto size-5 ${color}`} />
              <p className="mt-2 text-white/80">{said as string}</p>
              <p className={`mt-0.5 ${color}`}>{result as string}</p>
            </div>
          );
        })}
      </div>
      <p className="text-white/40">A different command needs a new yes.</p>
    </div>
  );
}

function LiveVisual() {
  const rows: [string, string, boolean | null][] = [
    ['Edited src/db.py', '+12 −3 · View diff', true],
    ['Ran uv run pytest -q', '41 passed', true],
    ['Ran npm run build', 'running…', null],
  ];
  return (
    <div>
      <div className="mb-3 flex items-center justify-between text-xs">
        <span className="text-white/50">claude-code · Live activity</span>
        <span className="inline-flex items-center gap-1.5 text-emerald-300">
          <span className="size-1.5 animate-pulse rounded-full bg-emerald-400" /> live
        </span>
      </div>
      <ul className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06]">
        {rows.map(([title, detail, ok]) => (
          <li key={title} className="flex items-center gap-3 px-4 py-3">
            {ok === null ? (
              <span className="size-4 animate-spin rounded-full border-2 border-[#1fd5f9]/30 border-t-[#1fd5f9]" />
            ) : (
              <CheckCircleIcon weight="fill" className="size-4 text-emerald-400" />
            )}
            <div>
              <p className="text-sm">{title}</p>
              <p className="text-xs text-white/50">{detail}</p>
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-3 rounded-lg bg-white/[0.04] px-3 py-2 text-xs">
        <span className="text-white/40">You · </span>“Why is the build taking so long?”
      </p>
    </div>
  );
}

function RingVisual() {
  return (
    <div className="mx-auto max-w-sm space-y-3">
      {[
        ['now', 'claude-code is calling', 'Approve? It wants to run: npm install stripe', true],
        ['1 min', 'Ringing again', 'Still waiting for you', false],
        ['2 min', 'Missed call', 'Call back from the app any time', false],
      ].map(([time, title, body, live]) => (
        <div
          key={title as string}
          className={`flex items-start gap-3 rounded-2xl border p-4 ${
            live ? 'border-[#1fd5f9]/40 bg-[#1fd5f9]/[0.06]' : 'border-white/[0.06] opacity-60'
          }`}
        >
          <BellIcon weight="fill" className="mt-0.5 size-5 text-[#1fd5f9]" />
          <div className="flex-1">
            <p className="flex justify-between text-sm font-medium">
              {title as string}{' '}
              <span className="text-xs font-normal text-white/40">{time as string}</span>
            </p>
            <p className="mt-0.5 text-xs text-white/60">{body as string}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

const FLOW = [
  { icon: RobotIcon, title: 'Your agents', body: 'Report status, ask, call you' },
  { icon: PlugsIcon, title: 'Pairline MCP', body: 'One server, any MCP agent' },
  { icon: HardDrivesIcon, title: 'Hub on your laptop', body: 'Listens on 127.0.0.1 only' },
  { icon: BroadcastIcon, title: 'Relay', body: 'Dialled out to; holds no code' },
  { icon: PhoneIcon, title: 'Your phone', body: 'App, or a partner number' },
];

const SECURITY = [
  {
    icon: HardDrivesIcon,
    title: 'Local first',
    body: 'The hub binds to your laptop only and reaches the relay by dialling out. No open ports.',
  },
  {
    icon: SealCheckIcon,
    title: 'Approvals by exact command',
    body: 'A yes is bound to the SHA-256 of one command and used once. Timeouts deny.',
  },
  {
    icon: EyeIcon,
    title: 'Secrets never spoken',
    body: 'Keys, tokens and passwords are masked before any text reaches speech or a model.',
  },
  {
    icon: FingerprintIcon,
    title: 'Only you get through',
    body: 'Calls need your call key; a phone number admits only your own number.',
  },
  {
    icon: KeyIcon,
    title: 'Strong tokens off the laptop',
    body: 'Merge, release and deploy move behind AgentCore Gateway, with the token held in AgentCore Identity (rolling out).',
  },
  {
    icon: BroadcastIcon,
    title: 'Guarded words',
    body: 'A Bedrock guardrail holds back text in agent output that tries to give orders to an AI.',
  },
];

export default function Landing() {
  return (
    <SiteShell>
      {/* Hero */}
      <section className="mx-auto max-w-7xl px-6 pt-20 text-center md:pt-28">
        <Link
          href="/#security"
          className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] py-1 pr-3 pl-1 text-xs text-white/70 transition hover:border-white/20"
        >
          <span className="rounded-full bg-[#1fd5f9]/15 px-2 py-0.5 font-medium text-[#1fd5f9]">
            New
          </span>
          Spoken approvals for risky commands <ArrowRightIcon />
        </Link>
        <h1 className="mx-auto mt-7 max-w-4xl text-5xl font-semibold tracking-[-0.03em] text-balance md:text-7xl">
          Pair with your coding agents,{' '}
          <span className="bg-gradient-to-r from-[#1fd5f9] to-[#3b6cff] bg-clip-text text-transparent">
            out loud
          </span>
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-white/60">
          Pairline puts your agents on a call. Ask what they’re doing, change the plan, show them
          your screen and approve risky steps by voice, from anywhere. When they’re stuck, they ring
          you.
        </p>
        <div className="mt-10 flex flex-wrap justify-center gap-3">
          <Link
            href="/setup"
            className="inline-flex items-center gap-2 rounded-lg bg-[#1fd5f9] px-5 py-3 text-sm font-semibold text-[#05080f] transition hover:bg-[#5fe2fb]"
          >
            Start free <ArrowRightIcon weight="bold" />
          </Link>
          <a
            href={DOCS}
            className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-5 py-3 text-sm font-semibold transition hover:bg-white/5"
          >
            Read the docs
          </a>
        </div>
        <CallWindow />
      </section>

      {/* Agents */}
      <section className="mx-auto max-w-7xl px-6 py-20">
        <p className="text-center text-sm text-white/40">Works with the agents you already use</p>
        <ul className="mt-6 flex flex-wrap justify-center gap-x-12 gap-y-4 text-lg font-semibold text-white/50">
          {AGENTS.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
      </section>

      {/* Facts */}
      <section className="border-y border-white/[0.06] bg-white/[0.015]">
        <dl className="mx-auto grid max-w-7xl grid-cols-2 divide-white/[0.06] px-6 md:grid-cols-4 md:divide-x">
          {FACTS.map(([value, label]) => (
            <div key={label} className="px-4 py-10 text-center">
              <dt className="text-3xl font-semibold tracking-tight">{value}</dt>
              <dd className="mt-2 text-sm text-white/50">{label}</dd>
            </div>
          ))}
        </dl>
      </section>

      {/* Features */}
      <section id="features" className="mx-auto max-w-7xl scroll-mt-20 space-y-28 px-6 py-28">
        <div className="max-w-2xl">
          <Eyebrow>Features</Eyebrow>
          <h2 className="mt-3 text-4xl font-semibold tracking-tight md:text-5xl">
            Everything a pair call needs. Nothing it doesn’t.
          </h2>
        </div>
        <FeatureRow
          eyebrow="Status"
          title="Ask, without opening the laptop"
          body="Every agent reports what it’s doing through one MCP tool. On a call, Pairline answers from those reports and your git diff, and never makes anything up."
          points={[
            'Several agents at once, by name',
            'Recent actions, changed files, open questions',
            'Change the plan by voice: read back, then sent',
          ]}
          visual={<StatusVisual />}
        />
        <FeatureRow
          flip
          eyebrow="Approvals"
          title="Risky steps wait for a spoken yes"
          body="rm, git push, deploys and package installs pause in the agent’s own hook. Pairline rings you, reads the exact command, and lets it run once if you say yes."
          points={[
            'Claude Code, Gemini CLI, Cursor and Copilot CLI hooks',
            'Other agents ask through the same flow',
            'Survives a restart; a timeout always denies',
          ]}
          visual={<ApprovalVisual />}
        />
        <FeatureRow
          eyebrow="Live view"
          title="Watch it work, from your phone"
          body="On a call, your phone shows what your agents do as it happens: files edited, commands run, tests passed or failed. Tap any line for the diff or the output, and ask about what you see."
          points={[
            'Live timeline across all your agents',
            'Diffs and output on tap, with secrets masked',
            'Camera or screen share when you want to show it something',
          ]}
          visual={<LiveVisual />}
        />
        <FeatureRow
          flip
          eyebrow="Ringing"
          title="Your agent calls you"
          body="When an agent is blocked, it rings your phone with the reason. Ignore it and it rings once more, then leaves a missed call you can return."
          points={[
            'Web Push to the installed app, free',
            'Or a real phone call through a partner number',
            'One request never rings twice',
          ]}
          visual={<RingVisual />}
        />
      </section>

      {/* Architecture */}
      <section className="border-t border-white/[0.06] bg-white/[0.015]">
        <div className="mx-auto max-w-7xl px-6 py-24">
          <div className="max-w-2xl">
            <Eyebrow>How it fits</Eyebrow>
            <h2 className="mt-3 text-4xl font-semibold tracking-tight">
              Your agents keep working where they are
            </h2>
            <p className="mt-4 text-white/60">
              Pairline adds a line from your laptop to your phone. Nothing about your repo or your
              agents moves to the cloud.
            </p>
          </div>
          <ol className="mt-12 grid gap-3 md:grid-cols-5">
            {FLOW.map((step, i) => (
              <li key={step.title} className={`${CARD} relative p-5`}>
                <step.icon weight="duotone" className="size-7 text-[#1fd5f9]" />
                <p className="mt-4 font-medium">{step.title}</p>
                <p className="mt-1 text-sm text-white/50">{step.body}</p>
                {i < FLOW.length - 1 && (
                  <ArrowRightIcon className="absolute top-1/2 -right-3 z-10 hidden size-5 -translate-y-1/2 rounded-full bg-[#05080f] text-white/40 md:block" />
                )}
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Security */}
      <section id="security" className="mx-auto max-w-7xl scroll-mt-20 px-6 py-28">
        <div className="mx-auto max-w-2xl text-center">
          <Eyebrow>Security</Eyebrow>
          <h2 className="mt-3 text-4xl font-semibold tracking-tight">
            Built for agents that can run commands
          </h2>
          <p className="mt-4 text-white/60">
            A voice line into a coding agent is powerful. Pairline is designed so it can’t be turned
            against you.
          </p>
        </div>
        <div className="mt-14 grid gap-px overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.08] md:grid-cols-3">
          {SECURITY.map((s) => (
            <div key={s.title} className="bg-[#070b14] p-8">
              <s.icon weight="duotone" className="size-7 text-[#1fd5f9]" />
              <h3 className="mt-5 font-medium">{s.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-white/55">{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-7xl px-6 pb-28">
        <div className="relative overflow-hidden rounded-3xl border border-white/10 bg-[linear-gradient(120deg,#0b1b3a,#071a24)] px-8 py-16 text-center">
          <div
            aria-hidden="true"
            className="absolute -top-32 left-1/2 size-96 -translate-x-1/2 rounded-full bg-[#1fd5f9]/20 blur-3xl"
          />
          <h2 className="relative text-3xl font-semibold tracking-tight md:text-4xl">
            Give your agents a way to reach you
          </h2>
          <p className="relative mx-auto mt-4 max-w-xl text-white/60">
            Set up takes about ten minutes. The app is free; add a phone number whenever you like.
          </p>
          <div className="relative mt-8 flex flex-wrap justify-center gap-3">
            <Link
              href="/setup"
              className="inline-flex items-center gap-2 rounded-lg bg-white px-5 py-3 text-sm font-semibold text-[#05080f] hover:bg-white/90"
            >
              Start free <ArrowRightIcon weight="bold" />
            </Link>
            <Link
              href="/pricing"
              className="inline-flex items-center gap-2 rounded-lg border border-white/20 px-5 py-3 text-sm font-semibold hover:bg-white/5"
            >
              See pricing
            </Link>
          </div>
        </div>
      </section>
    </SiteShell>
  );
}
