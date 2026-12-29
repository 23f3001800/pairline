'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { SiteFooter, SiteHeader } from '@/components/site/site-header';
import { Button } from '@/components/ui/button';
import {
  COUNTRIES,
  type Country,
  INSTALL,
  OTHER_COUNTRY,
  PRICES_CHECKED,
  WAYS,
  type Way,
} from '@/lib/reach';

// Your choices stay in this browser (localStorage) until Pairline accounts
// exist. Nothing here is sent anywhere.
const STORE = 'pairline.setup';

type Saved = { country?: string; way?: Way; partner?: string; number?: string };

function load(): Saved {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? '{}');
  } catch {
    return {};
  }
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="border-border flex flex-col gap-3 rounded-lg border p-5" aria-label={title}>
      <h2 className="text-lg font-semibold">
        <span className="text-muted-foreground mr-2">{n}.</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="bg-muted flex items-start gap-2 rounded-md p-3">
      <code className="flex-1 font-mono text-xs break-all">{text}</code>
      <Button
        size="xs"
        variant="outline"
        onClick={() => {
          navigator.clipboard?.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }}
      >
        {done ? 'Copied' : 'Copy'}
      </Button>
    </div>
  );
}

const E164 = /^\+[1-9]\d{6,14}$/;

export function SetupView() {
  const [saved, setSaved] = useState<Saved>({});
  const [draftNumber, setDraftNumber] = useState('');

  useEffect(() => {
    const s = load();
    setSaved(s);
    setDraftNumber(s.number ?? '');
  }, []);

  const update = (patch: Saved) => {
    const next = { ...saved, ...patch };
    setSaved(next);
    localStorage.setItem(STORE, JSON.stringify(next));
  };

  const country: Country | undefined =
    saved.country === 'other' ? OTHER_COUNTRY : COUNTRIES.find((c) => c.code === saved.country);
  const way = saved.way;
  const numberOk = E164.test(draftNumber.replace(/[\s-]/g, ''));

  return (
    <>
      <SiteHeader />
      <main className="mx-auto flex max-w-2xl flex-col gap-5 px-4 py-10">
        <header className="flex flex-col gap-2">
          <h1 className="text-2xl font-bold">Set up Pairline</h1>
          <p className="text-muted-foreground text-sm">
            Pairline adds voice and video calls to your coding agent. You call it to ask what it’s
            doing or to change the plan; it calls you when it’s stuck or needs your yes.
          </p>
        </header>

        <Step n={1} title="Where are you?">
          <label className="flex flex-col gap-1 text-sm">
            Country
            <select
              className="border-input bg-background rounded-md border px-3 py-2"
              value={saved.country ?? ''}
              onChange={(e) => update({ country: e.target.value, partner: undefined })}
            >
              <option value="" disabled>
                Choose your country
              </option>
              {COUNTRIES.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name} ({c.dial})
                </option>
              ))}
              <option value="other">Another country</option>
            </select>
          </label>
        </Step>

        {country && (
          <Step n={2} title="How should your agent reach you?">
            <div className="flex flex-col gap-2" role="radiogroup" aria-label="How to reach you">
              {WAYS.map((w) => (
                <button
                  key={w.id}
                  type="button"
                  role="radio"
                  aria-checked={way === w.id}
                  onClick={() => update({ way: w.id })}
                  className={`rounded-md border p-3 text-left text-sm transition ${
                    way === w.id ? 'border-primary bg-primary/5' : 'border-border hover:bg-accent'
                  }`}
                >
                  <span className="font-medium">{w.title}</span>
                  {!w.ready && (
                    <span className="text-muted-foreground ml-2 text-xs">(being built)</span>
                  )}
                  <span className="text-muted-foreground mt-1 block">{w.detail}</span>
                </button>
              ))}
            </div>
          </Step>
        )}

        {country && way === 'phone' && (
          <Step n={3} title={`Get a number in ${country.name}`}>
            <p className="text-sm">
              Pairline doesn’t sell numbers or check IDs. Pick a partner, sign up on their site
              (they handle any KYC), buy a number, then come back and enter it below.
            </p>
            {country.kyc && <p className="text-muted-foreground text-xs">{country.kyc}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-muted-foreground text-xs">
                  <tr>
                    <th className="py-2 pr-3 font-medium">Partner</th>
                    <th className="py-2 pr-3 font-medium">Number</th>
                    <th className="py-2 pr-3 font-medium">Calls per minute</th>
                    <th className="py-2 font-medium"></th>
                  </tr>
                </thead>
                <tbody>
                  {country.partners.map((p) => (
                    <tr key={p.name} className="border-border border-t align-top">
                      <td className="py-2 pr-3">
                        <span className="font-medium">{p.name}</span>
                        {p.note && (
                          <span className="text-muted-foreground block text-xs">{p.note}</span>
                        )}
                      </td>
                      <td className="py-2 pr-3">{p.number}</td>
                      <td className="py-2 pr-3">{p.minutes}</td>
                      <td className="flex flex-col gap-1 py-2">
                        <a
                          className="text-primary text-xs underline"
                          href={p.signup}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={() => update({ partner: p.name })}
                        >
                          Sign up with {p.name}
                        </a>
                        <a
                          className="text-muted-foreground text-xs underline"
                          href={p.pricing}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          Live prices
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-muted-foreground text-xs">
              Prices as shown by each partner
              {country.partners.some((p) => p.source === 'listing') &&
                ' (or a public listing)'} on {PRICES_CHECKED}. They change; the partner’s own page
              is what you’ll pay.
            </p>
            <label className="flex flex-col gap-1 text-sm">
              Your Pairline number, in international form
              <input
                className="border-input bg-background rounded-md border px-3 py-2 font-mono"
                placeholder={`${country.dial || '+'} …`}
                value={draftNumber}
                onChange={(e) => setDraftNumber(e.target.value)}
                inputMode="tel"
              />
            </label>
            <div className="flex items-center gap-3">
              <Button
                disabled={!numberOk}
                onClick={() => update({ number: draftNumber.replace(/[\s-]/g, '') })}
              >
                Save number
              </Button>
              {saved.number && (
                <span className="text-muted-foreground text-xs">Saved: {saved.number}</span>
              )}
            </div>
            <p className="text-muted-foreground text-xs">
              Connecting the number to your agent (a SIP trunk to LiveKit) is the next part being
              built. Until then, use the app: it works today.
            </p>
          </Step>
        )}

        {country && way === 'whatsapp' && (
          <Step n={3} title="WhatsApp">
            <p className="text-sm">
              WhatsApp calling needs a WhatsApp Business account through a partner. It’s coming
              later; use the app meanwhile.
            </p>
          </Step>
        )}

        {country && way && (
          <>
            <Step n={way === 'app' ? 3 : 4} title="Install the plugin in your agent">
              <p className="text-sm">
                Clone Pairline, run <code className="font-mono">uv sync</code>, then add it to each
                agent you use:
              </p>
              {INSTALL.map((i) => (
                <div key={i.agent} className="flex flex-col gap-1">
                  <h3 className="text-sm font-medium">{i.agent}</h3>
                  <Copy text={i.line} />
                  <p className="text-muted-foreground text-xs">
                    Approvals for risky commands: {i.approvals}
                  </p>
                </div>
              ))}
            </Step>

            <Step n={way === 'app' ? 4 : 5} title="Start Pairline on your laptop">
              <Copy text="uv run python -m pairline.daemon" />
              <p className="text-muted-foreground text-xs">
                The daemon listens only on your laptop. To reach it from your phone, it dials out to
                the relay (see the README).
              </p>
            </Step>

            <Step n={way === 'app' ? 5 : 6} title="Get rung">
              <p className="text-sm">
                Open Pairline on your phone, add it to your Home Screen, enter your call key and tap{' '}
                <b>Let my agent ring this device</b>.
              </p>
              <Link className="text-primary text-sm underline" href="/call">
                Open the Pairline app
              </Link>
            </Step>
          </>
        )}
      </main>
      <SiteFooter />
    </>
  );
}
