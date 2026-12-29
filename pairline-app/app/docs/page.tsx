import type { Metadata } from 'next';
import Link from 'next/link';
import { CARD, GITHUB, SiteShell } from '@/components/site/site-header';
import { AGENT_SETUP, CHECK, INSTALL_PACKAGE, START } from '@/lib/install';

export const metadata: Metadata = {
  title: 'User guide · Pairline',
  description:
    'Install Pairline, connect your coding agent and your phone, and take your first call.',
};

const SECTIONS = [
  ['overview', 'Overview'],
  ['install', 'Install'],
  ['phone', 'Connect your phone'],
  ['first-call', 'Your first call'],
  ['live', 'Live activity'],
  ['approvals', 'Approvals'],
  ['ringing', 'When your agent calls you'],
  ['numbers', 'Phone numbers'],
  ['security', 'Security and privacy'],
  ['commands', 'Commands'],
  ['troubleshooting', 'Troubleshooting'],
] as const;

function Code({ children }: { children: string }) {
  return (
    <pre className="my-4 overflow-x-auto rounded-xl border border-white/[0.08] bg-black/40 p-4 font-mono text-[13px] leading-relaxed text-[#9cecfd]">
      {children}
    </pre>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="scroll-mt-24 border-t border-white/[0.06] py-10 first:border-0 first:pt-0">
      <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
      <div className="mt-4 space-y-4 leading-relaxed text-white/70 [&_b]:font-semibold [&_b]:text-white [&_code]:rounded [&_code]:bg-white/[0.07] [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[13px] [&_code]:text-white [&_li]:ml-5 [&_li]:list-disc [&_ol>li]:list-decimal">
        {children}
      </div>
    </section>
  );
}

export default function DocsPage() {
  return (
    <SiteShell>
      <div className="mx-auto grid max-w-7xl gap-12 px-6 py-16 md:grid-cols-[220px_1fr]">
        <nav aria-label="Guide" className="hidden md:block">
          <div className="sticky top-24">
            <p className="text-xs font-semibold tracking-[0.18em] text-[#1fd5f9] uppercase">
              User guide
            </p>
            <ul className="mt-4 space-y-1 text-sm">
              {SECTIONS.map(([id, label]) => (
                <li key={id}>
                  <a
                    href={`#${id}`}
                    className="block rounded-lg px-3 py-1.5 text-white/60 hover:bg-white/[0.04] hover:text-white"
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        </nav>

        <article className="max-w-3xl">
          <h1 className="text-4xl font-semibold tracking-tight md:text-5xl">Pairline user guide</h1>
          <p className="mt-4 text-lg text-white/60">
            From install to your first call in about ten minutes.
          </p>

          <div className="mt-12">
            <Section id="overview" title="Overview">
              <p>
                Pairline puts your coding agents on a call with you. It has three parts:
              </p>
              <ul>
                <li>
                  <b>A plugin for your agent</b>: one MCP server and a few hooks. Your agent
                  reports what it’s doing, asks you questions and calls you through them.
                </li>
                <li>
                  <b>A small hub on your laptop</b> (<code>pairline up</code>). It keeps track of
                  your agents and listens only on your laptop.
                </li>
                <li>
                  <b>The app on your phone</b>. You call your agents, watch what they do live and
                  approve risky steps by voice. Your agent rings it when it needs you.
                </li>
              </ul>
              <p>
                Your code never leaves your laptop. What reaches your phone is short, masked
                activity lines and, when you ask, the diff.
              </p>
            </Section>

            <Section id="install" title="Install">
              <p>
                You need <a className="text-[#1fd5f9] hover:underline" href="https://docs.astral.sh/uv/">uv</a>{' '}
                (Python’s package tool). Then install Pairline once:
              </p>
              <Code>{INSTALL_PACKAGE}</Code>
              <p>Add it to the agents you use. Each line sets up the MCP server and the hooks:</p>
              <div className={`${CARD} overflow-x-auto`}>
                <table className="w-full min-w-[520px] text-left text-sm">
                  <thead className="border-b border-white/[0.08] text-xs text-white/40">
                    <tr>
                      <th className="px-4 py-3 font-medium">Agent</th>
                      <th className="px-4 py-3 font-medium">Command</th>
                      <th className="px-4 py-3 font-medium">Approvals</th>
                    </tr>
                  </thead>
                  <tbody>
                    {AGENT_SETUP.map((a) => (
                      <tr key={a.id} className="border-b border-white/[0.05] last:border-0">
                        <td className="px-4 py-3 text-white">{a.name}</td>
                        <td className="px-4 py-3 font-mono text-[13px] text-[#9cecfd]">{a.line}</td>
                        <td className="px-4 py-3 text-white/60">{a.approvals}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                It edits that agent’s own settings file and keeps a copy of the old one next to it
                (<code>.before-pairline</code>). Add <code>--dry-run</code> to see the changes
                first. Restart the agent, then start the hub:
              </p>
              <Code>{`${START}\n${CHECK}    # checks the hub, the relay and your agents`}</Code>
            </Section>

            <Section id="phone" title="Connect your phone">
              <ol>
                <li>
                  Open <Link className="text-[#1fd5f9] hover:underline" href="/call">the app</Link>{' '}
                  on your phone. On iPhone, tap Share → <b>Add to Home Screen</b>; on Android, tap{' '}
                  <b>Install</b>. It then works like an app and can ring.
                </li>
                <li>
                  Enter your <b>call key</b> and tap <b>Save on this device</b>. Today the key comes
                  from whoever runs your Pairline call side (for a self-hosted set-up:{' '}
                  <code>python -m pairline.call_server key</code>).
                </li>
                <li>
                  Tap <b>Let my agent ring this device</b> and allow notifications.
                </li>
              </ol>
              <p className="rounded-xl border border-[#1fd5f9]/30 bg-[#1fd5f9]/[0.05] p-4 text-sm">
                Coming next: sign in with Google, GitHub or email, and link your laptop with{' '}
                <code>pairline login</code> and a short code. No key to copy.
              </p>
            </Section>

            <Section id="first-call" title="Your first call">
              <p>
                Tap <b>Call my agent</b>. Pairline greets you and listens. Try:
              </p>
              <ul>
                <li>“What’s my agent doing?”</li>
                <li>“What changed since the last commit?”</li>
                <li>“Tell it to use Postgres, not SQLite.” Pairline reads it back and sends it after your yes.</li>
                <li>“Pause it.” or “Carry on.”</li>
              </ul>
              <p>
                With several agents, say which one: “What’s the Gemini one doing?”
              </p>
            </Section>

            <Section id="live" title="Live activity">
              <p>
                During a call, the <b>Live activity</b> tab shows what your agents do as it happens:
                files edited (with lines added and removed), commands run (with passed or failed),
                searches, status reports and calls. Tap <b>View diff</b> to see the changes, or{' '}
                <b>Show output</b> for a command’s output.
              </p>
              <p>
                Pairline answers from the same feed, so you can ask about what you see: “Why did the
                build fail?” The <b>Transcript</b> tab shows what you and Pairline said.
              </p>
            </Section>

            <Section id="approvals" title="Approvals">
              <p>
                Risky commands wait for you: <code>rm</code>, <code>git push</code>,{' '}
                <code>git reset --hard</code>, package installs, deploys and{' '}
                <code>curl … | sh</code>. Your phone rings with the exact command, which stays
                pinned on the call with a countdown and a <b>View diff</b> button.
              </p>
              <ul>
                <li><b>“Yes”</b> lets that exact command run, once.</li>
                <li><b>“No”</b>, a different command, or no answer in 5 minutes all mean no.</li>
              </ul>
              <p>
                Claude Code, Gemini CLI, Cursor and Copilot CLI enforce this in their hooks. Codex
                and other MCP clients ask through <code>ask_human</code>, which the agent has to
                choose to use.
              </p>
            </Section>

            <Section id="ringing" title="When your agent calls you">
              <p>
                When an agent is stuck or waiting for approval, it calls you with the reason. Your
                phone rings. If you don’t answer, it rings once more after a minute, then shows a
                missed call that you can return from the app. The agent waits paused meanwhile.
              </p>
            </Section>

            <Section id="numbers" title="Phone numbers">
              <p>
                With a phone number, you can call your agent from any phone, and it can dial yours.
                Pairline doesn’t sell numbers or check IDs. You get one from a partner in your
                country, who handles any KYC. See{' '}
                <Link className="text-[#1fd5f9] hover:underline" href="/pricing#phone">
                  prices by country
                </Link>
                , then connect it with <code>scripts/setup_phone.py</code> (see the{' '}
                <a className="text-[#1fd5f9] hover:underline" href={`${GITHUB}#phone-calls-a-number-from-a-partner`}>
                  README
                </a>
                ). Only your own number is let in. Phone calls are in beta.
              </p>
            </Section>

            <Section id="security" title="Security and privacy">
              <ul>
                <li>The hub listens on <code>127.0.0.1</code> only and reaches the relay by dialling out.</li>
                <li>Secrets (keys, tokens, passwords) are masked before any text leaves the laptop or is spoken.</li>
                <li>Text in agent output that tries to give orders to an AI is held back by a Bedrock guardrail.</li>
                <li>A yes is tied to the SHA-256 of one command and used once.</li>
                <li>Calls need your call key. A phone number admits only your own number.</li>
              </ul>
            </Section>

            <Section id="commands" title="Commands">
              <Code>{`pairline install <agent> [--dry-run]   add Pairline to claude, gemini, cursor, copilot or codex
pairline up                            start the hub in the background
pairline down                          stop it
pairline doctor                        check the hub, the relay and your agents
pairline daemon                        the hub, in the foreground (for logs)`}</Code>
              <p>
                Settings go in <code>~/.pairline/env</code> as <code>KEY=value</code> lines, for
                example <code>PAIRLINE_RELAY_URL</code> to reach your phone from anywhere.
              </p>
            </Section>

            <Section id="troubleshooting" title="Troubleshooting">
              <ul>
                <li>
                  <b>The app says it can’t reach your agent.</b> Run <code>pairline doctor</code>.
                  The hub must be running, and a relay must be set to reach it away from home.
                </li>
                <li>
                  <b>No ring.</b> Check notifications are allowed for Pairline. On iPhone it must be
                  added to the Home Screen first.
                </li>
                <li>
                  <b>Live activity stays empty.</b> Restart the agent after{' '}
                  <code>pairline install</code>, so it loads the hooks.
                </li>
                <li>
                  <b>Something else.</b>{' '}
                  <a className="text-[#1fd5f9] hover:underline" href={`${GITHUB}/issues`}>
                    Open an issue
                  </a>{' '}
                  with the output of <code>pairline doctor</code>.
                </li>
              </ul>
            </Section>
          </div>
        </article>
      </div>
    </SiteShell>
  );
}
