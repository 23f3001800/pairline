import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowRightIcon, GithubLogoIcon } from '@phosphor-icons/react/dist/ssr';
import { CARD, GITHUB, SiteShell } from '@/components/site/site-header';

export const metadata: Metadata = {
  title: 'About · Pairline',
  description: 'Why Pairline exists, what we believe, and how it is built.',
};

const PRINCIPLES = [
  [
    'You stay in charge',
    'Agents can do more on their own when the risky steps still wait for you. Pairline makes that cheap: one spoken yes, from anywhere.',
  ],
  [
    'Your code stays yours',
    'The hub runs on your laptop. What reaches your phone is short, masked activity and, when you ask, the diff. Never the repo.',
  ],
  [
    'Any agent',
    'One MCP server and standard hooks. Pairline works with the agents you already use, and the next one.',
  ],
  [
    'No lock-in on numbers',
    'Phone numbers come from local partners, at their price, under their KYC. Pairline connects them; it doesn’t resell them.',
  ],
];

const STACK = [
  ['Agent link', 'Model Context Protocol (MCP) and agent hooks'],
  ['Calls', 'LiveKit (WebRTC, SIP)'],
  ['Voice', 'Gemini speech-to-text, Amazon Polly'],
  ['Reasoning', 'Amazon Bedrock (Nova 2 Lite)'],
  ['Safety', 'Bedrock Guardrails; AgentCore Gateway and Identity (rolling out)'],
  ['Flows', 'LangGraph: steering and approvals'],
  ['Hosting', 'AWS: CloudFront, Lambda, API Gateway, DynamoDB'],
];

export default function AboutPage() {
  return (
    <SiteShell>
      <section className="mx-auto max-w-4xl px-6 pt-20 md:pt-28">
        <p className="text-xs font-semibold tracking-[0.18em] text-[#1fd5f9] uppercase">About</p>
        <h1 className="mt-4 text-5xl font-semibold tracking-[-0.03em] md:text-6xl">
          Coding agents work alone now. They still need you.
        </h1>
        <div className="mt-8 space-y-5 text-lg leading-relaxed text-white/65">
          <p>
            Agents now spend minutes or hours on a task without you. That leaves two bad options:
            sit at the laptop watching in case they ask something, or walk away and come back to an
            agent that has waited an hour for one answer. Or worse, to one that did something you
            would have stopped.
          </p>
          <p>
            Pairline is the third option. Your agents can reach you the moment they need you, you
            can check in from anywhere, and risky steps wait for your voice. A decision that used to
            cost an hour of idle agent time takes fifteen seconds on your phone.
          </p>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-24">
        <h2 className="text-3xl font-semibold tracking-tight">What we believe</h2>
        <div className="mt-8 grid gap-4 md:grid-cols-2">
          {PRINCIPLES.map(([title, body]) => (
            <div key={title} className={`${CARD} p-7`}>
              <h3 className="text-lg font-medium">{title}</h3>
              <p className="mt-2 leading-relaxed text-white/60">{body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="border-y border-white/[0.06] bg-white/[0.015]">
        <div className="mx-auto grid max-w-7xl gap-12 px-6 py-24 md:grid-cols-2">
          <div>
            <h2 className="text-3xl font-semibold tracking-tight">Open source</h2>
            <p className="mt-4 leading-relaxed text-white/60">
              Pairline is built in the open. Read the code, run it yourself, and tell us what’s
              missing. Issues and pull requests are welcome.
            </p>
            <a
              href={GITHUB}
              className="mt-6 inline-flex items-center gap-2 rounded-lg border border-white/15 px-4 py-2.5 text-sm font-semibold hover:bg-white/5"
            >
              <GithubLogoIcon weight="fill" className="size-5" /> Pairline on GitHub
            </a>
          </div>
          <div className={`${CARD} p-6`}>
            <h3 className="font-medium">Built with</h3>
            <dl className="mt-4 divide-y divide-white/[0.06] text-sm">
              {STACK.map(([k, v]) => (
                <div key={k} className="flex justify-between gap-6 py-3">
                  <dt className="text-white/45">{k}</dt>
                  <dd className="text-right text-white/85">{v}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-24 text-center">
        <h2 className="text-3xl font-semibold tracking-tight">Try it on your own agent</h2>
        <p className="mx-auto mt-4 max-w-xl text-white/60">
          About ten minutes to set up. The app is free in every country.
        </p>
        <Link
          href="/setup"
          className="mt-8 inline-flex items-center gap-2 rounded-lg bg-[#1fd5f9] px-5 py-3 text-sm font-semibold text-[#05080f] hover:bg-[#5fe2fb]"
        >
          Start free <ArrowRightIcon weight="bold" />
        </Link>
      </section>
    </SiteShell>
  );
}
