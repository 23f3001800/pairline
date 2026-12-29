import Link from 'next/link';
import { GITHUB, SiteFooter, SiteHeader } from '@/components/site/site-header';

const STEPS = [
  {
    title: 'Add the plugin to your agent',
    body: 'One MCP server works with Claude Code, Gemini CLI, Cursor, Copilot CLI, Codex and any other MCP client.',
  },
  {
    title: 'Start Pairline on your laptop',
    body: 'A small daemon keeps track of what each agent is doing. It listens only on your laptop and dials out to reach your phone.',
  },
  {
    title: 'Talk to your agent',
    body: 'Open the app on your phone to call it, or let it ring you when it needs you. A phone number from a partner is optional.',
  },
];

const FEATURES = [
  {
    title: 'Call your agent',
    body: 'Ask what it is doing, what it changed, or why it is stuck. Answers come from its real status and git diff, not guesses.',
  },
  {
    title: 'Change the plan by voice',
    body: '"Use Postgres, not SQLite, in db.py." Pairline reads it back, waits for your yes, then hands it to the agent.',
  },
  {
    title: 'It calls you',
    body: 'Stuck or waiting for approval? Your phone rings, rings again after a minute, then shows a missed call. The agent waits.',
  },
  {
    title: 'A spoken yes for risky commands',
    body: 'rm, git push, deploys and installs wait for you. A yes allows that exact command once; no answer means no.',
  },
  {
    title: 'Show it your screen or a sketch',
    body: 'Point your camera at a whiteboard or share your screen: the picture goes to the agent with your instruction.',
  },
  {
    title: 'Safe by default',
    body: 'Secrets are masked before anything is read aloud, and text that tries to give orders to an AI is withheld.',
  },
];

const AGENTS = [
  'Claude Code',
  'Gemini CLI',
  'Cursor',
  'GitHub Copilot CLI',
  'Codex CLI',
  'Any MCP client',
];

export default function Landing() {
  return (
    <div className="flex min-h-svh flex-col">
      <SiteHeader />
      <main className="flex-1">
        <section className="mx-auto flex max-w-5xl flex-col items-center px-4 pt-20 pb-16 text-center">
          <p className="border-border text-muted-foreground mb-5 rounded-full border px-3 py-1 text-xs">
            Open source · works with any coding agent
          </p>
          <h1 className="max-w-3xl text-4xl font-bold tracking-tight text-balance md:text-6xl">
            Voice and video calls with your coding agent
          </h1>
          <p className="text-muted-foreground mt-5 max-w-2xl text-lg text-pretty">
            Call your agent from your phone to ask what it&apos;s doing, redirect it, or show it a
            sketch. It calls you when it&apos;s stuck or needs your yes.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Link
              href="/setup"
              className="bg-primary text-primary-foreground hover:bg-primary/90 rounded-full px-6 py-2.5 font-medium"
            >
              Set up Pairline
            </Link>
            <Link
              href="/call"
              className="border-border hover:bg-accent rounded-full border px-6 py-2.5 font-medium"
            >
              Open the app
            </Link>
            <a
              href={GITHUB}
              className="text-muted-foreground hover:text-foreground px-4 py-2.5 font-medium"
            >
              View on GitHub →
            </a>
          </div>
        </section>

        <section id="how" className="border-border scroll-mt-16 border-t">
          <div className="mx-auto max-w-5xl px-4 py-16">
            <h2 className="text-2xl font-semibold md:text-3xl">How it works</h2>
            <ol className="mt-8 grid gap-6 md:grid-cols-3">
              {STEPS.map((step, i) => (
                <li key={step.title} className="border-border rounded-lg border p-5">
                  <span className="text-muted-foreground font-mono text-sm">{i + 1}</span>
                  <h3 className="mt-2 font-semibold">{step.title}</h3>
                  <p className="text-muted-foreground mt-2 text-sm">{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="border-border bg-muted/30 scroll-mt-16 border-t">
          <div className="mx-auto max-w-5xl px-4 py-16">
            <h2 className="text-2xl font-semibold md:text-3xl">What you can do</h2>
            <div className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map((f) => (
                <div key={f.title} className="bg-background border-border rounded-lg border p-5">
                  <h3 className="font-semibold">{f.title}</h3>
                  <p className="text-muted-foreground mt-2 text-sm">{f.body}</p>
                </div>
              ))}
            </div>
            <h3 className="mt-12 font-semibold">Works with</h3>
            <ul className="mt-3 flex flex-wrap gap-2">
              {AGENTS.map((a) => (
                <li
                  key={a}
                  className="bg-background border-border rounded-full border px-3 py-1 text-sm"
                >
                  {a}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="pricing" className="border-border scroll-mt-16 border-t">
          <div className="mx-auto max-w-5xl px-4 py-16">
            <h2 className="text-2xl font-semibold md:text-3xl">Pricing</h2>
            <p className="text-muted-foreground mt-3 max-w-2xl">
              Pairline doesn&apos;t sell phone numbers or check IDs. Use the app for free, or bring
              a number from a partner in your country: they handle sign-up and any KYC.
            </p>
            <div className="mt-8 grid gap-6 md:grid-cols-2">
              <div className="border-primary rounded-lg border-2 p-6">
                <h3 className="text-lg font-semibold">App</h3>
                <p className="mt-1 text-3xl font-bold">Free</p>
                <ul className="text-muted-foreground mt-4 space-y-2 text-sm">
                  <li>Call your agent from any phone or browser</li>
                  <li>Your agent rings you with a notification</li>
                  <li>Video and screen share on the call</li>
                  <li>Every country, no number needed</li>
                </ul>
                <Link
                  href="/call"
                  className="bg-primary text-primary-foreground mt-6 inline-block rounded-full px-5 py-2 text-sm font-medium"
                >
                  Open the app
                </Link>
              </div>
              <div className="border-border rounded-lg border p-6">
                <h3 className="text-lg font-semibold">Phone number</h3>
                <p className="mt-1 text-3xl font-bold">Partner price</p>
                <ul className="text-muted-foreground mt-4 space-y-2 text-sm">
                  <li>Pick your country to see partners and their prices</li>
                  <li>India: Vobiz, Plivo · US: LiveKit, Twilio, Telnyx · and more</li>
                  <li>You pay the partner directly</li>
                  <li>Connecting numbers is being built; the app works today</li>
                </ul>
                <Link
                  href="/setup"
                  className="border-border hover:bg-accent mt-6 inline-block rounded-full border px-5 py-2 text-sm font-medium"
                >
                  See prices by country
                </Link>
              </div>
            </div>
          </div>
        </section>

        <section id="about" className="border-border bg-muted/30 scroll-mt-16 border-t">
          <div className="mx-auto grid max-w-5xl gap-10 px-4 py-16 md:grid-cols-2">
            <div>
              <h2 className="text-2xl font-semibold md:text-3xl">About Pairline</h2>
              <p className="text-muted-foreground mt-4">
                Coding agents work for minutes or hours on their own. Pairline lets you check in
                without sitting at your laptop: a phone call to hear what&apos;s happening, change
                course, or approve the risky step, and a ring when the agent can&apos;t go on
                without you.
              </p>
              <p className="text-muted-foreground mt-4">
                It&apos;s open source. Your agents&apos; work stays on your laptop; the hub there
                listens only locally and reaches your phone by dialling out.
              </p>
            </div>
            <div>
              <h3 className="font-semibold">Built with</h3>
              <ul className="text-muted-foreground mt-3 space-y-2 text-sm">
                <li>Model Context Protocol (MCP) to connect any agent</li>
                <li>LiveKit for realtime audio and video</li>
                <li>Amazon Bedrock (Nova 2 Lite, Guardrails) and Amazon Polly</li>
                <li>Gemini speech-to-text</li>
                <li>LangGraph for the steering and approval flows</li>
                <li>AWS: CloudFront, Lambda, DynamoDB, AgentCore</li>
              </ul>
            </div>
          </div>
        </section>
      </main>
      <SiteFooter />
    </div>
  );
}
