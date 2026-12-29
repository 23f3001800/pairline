'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  ArrowSquareOutIcon,
  CheckIcon,
  CopyIcon,
} from '@phosphor-icons/react';
import { CARD, DOCS, SiteShell } from '@/components/site/site-header';
import { AGENT_SETUP, CHECK, INSTALL_PACKAGE, START } from '@/lib/install';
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

type Saved = {
  agent?: string;
  country?: string;
  way?: Way;
  partner?: string;
  number?: string;
  step?: number;
};

function load(): Saved {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? '{}');
  } catch {
    return {};
  }
}

const STEPS = [
  { title: 'Your agent', detail: 'Which coding agent you use' },
  { title: 'How you’re reached', detail: 'Country, then app or phone number' },
  { title: 'Install the plugin', detail: 'One line in your agent' },
  { title: 'Start Pairline', detail: 'The hub on your laptop' },
  { title: 'Take a call', detail: 'Open the app and get rung' },
];

const E164 = /^\+[1-9]\d{6,14}$/;

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-black/40 p-4">
      <code className="flex-1 font-mono text-[13px] leading-relaxed break-all text-[#9cecfd]">
        {text}
      </code>
      <button
        type="button"
        aria-label="Copy"
        className="shrink-0 rounded-md border border-white/10 px-2 py-1 text-xs text-white/70 hover:bg-white/5"
        onClick={() => {
          navigator.clipboard?.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }}
      >
        {done ? <CheckIcon /> : <CopyIcon />}
      </button>
    </div>
  );
}

function Choice({
  active,
  onClick,
  title,
  detail,
  badge,
  role = 'radio',
}: {
  active: boolean;
  onClick: () => void;
  title: string;
  detail?: string;
  badge?: string;
  role?: string;
}) {
  return (
    <button
      type="button"
      role={role}
      aria-checked={active}
      onClick={onClick}
      className={`flex w-full items-start gap-3 rounded-xl border p-4 text-left transition ${
        active
          ? 'border-[#1fd5f9]/60 bg-[#1fd5f9]/[0.06]'
          : 'border-white/[0.08] hover:border-white/20 hover:bg-white/[0.03]'
      }`}
    >
      <span
        className={`mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border ${
          active ? 'border-[#1fd5f9] bg-[#1fd5f9] text-[#05080f]' : 'border-white/25'
        }`}
      >
        {active && <CheckIcon weight="bold" className="size-3" />}
      </span>
      <span className="flex-1">
        <span className="text-sm font-medium">{title}</span>
        {badge && (
          <span
            className={`ml-2 rounded-full px-2 py-0.5 text-[11px] ${
              badge === 'recommended'
                ? 'bg-[#1fd5f9]/15 text-[#1fd5f9]'
                : 'bg-white/[0.06] text-white/50'
            }`}
          >
            {badge}
          </span>
        )}
        {detail && <span className="mt-1 block text-sm text-white/55">{detail}</span>}
      </span>
    </button>
  );
}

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

  const step = saved.step ?? 0;
  const country: Country | undefined =
    saved.country === 'other' ? OTHER_COUNTRY : COUNTRIES.find((c) => c.code === saved.country);
  const way = saved.way;
  const numberOk = E164.test(draftNumber.replace(/[\s-]/g, ''));
  const install = INSTALL.find((i) => i.agent === saved.agent);

  const canNext = [
    Boolean(saved.agent),
    Boolean(country && way && way !== 'whatsapp'),
    true,
    true,
    false,
  ][step];

  return (
    <SiteShell>
      <div className="mx-auto max-w-6xl px-6 py-14 md:py-20">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
          <div>
            <p className="text-xs font-semibold tracking-[0.18em] text-[#1fd5f9] uppercase">
              Set up
            </p>
            <h1 className="mt-3 text-4xl font-semibold tracking-tight">Set up Pairline</h1>
            <p className="mt-2 text-white/55">
              About ten minutes. Your choices stay in this browser.
            </p>
          </div>
          <p className="text-sm text-white/50">
            Step {step + 1} of {STEPS.length}
          </p>
        </div>
        <div className="mt-6 grid grid-cols-5 gap-2" aria-hidden="true">
          {STEPS.map((s, i) => (
            <span
              key={s.title}
              className={`h-1 rounded-full ${i <= step ? 'bg-[#1fd5f9]' : 'bg-white/10'}`}
            />
          ))}
        </div>

        <div className="mt-10 grid gap-8 md:grid-cols-[260px_1fr]">
          <ol className="hidden space-y-1 md:block">
            {STEPS.map((s, i) => {
              const done = i < step;
              const current = i === step;
              return (
                <li key={s.title}>
                  <button
                    type="button"
                    disabled={i > step}
                    onClick={() => update({ step: i })}
                    className={`flex w-full items-start gap-3 rounded-xl p-3 text-left transition ${
                      current
                        ? 'bg-white/[0.05]'
                        : 'hover:bg-white/[0.03] disabled:hover:bg-transparent'
                    }`}
                  >
                    <span
                      className={`flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                        done
                          ? 'bg-[#1fd5f9] text-[#05080f]'
                          : current
                            ? 'border border-[#1fd5f9] text-[#1fd5f9]'
                            : 'border border-white/15 text-white/40'
                      }`}
                    >
                      {done ? <CheckIcon weight="bold" /> : i + 1}
                    </span>
                    <span>
                      <span
                        className={`block text-sm font-medium ${i > step ? 'text-white/40' : ''}`}
                      >
                        {s.title}
                      </span>
                      <span className="block text-xs text-white/40">{s.detail}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>

          <section
            className={`${CARD} flex min-h-[460px] flex-col p-6 md:p-8`}
            aria-label={STEPS[step].title}
          >
            <h2 className="text-xl font-semibold">{STEPS[step].title}</h2>
            <div className="mt-6 flex flex-1 flex-col gap-4">
              {step === 0 && (
                <>
                  <p className="text-sm text-white/55">
                    Pick the one you’ll start with; you can add the others later.
                  </p>
                  <div
                    className="grid gap-3 sm:grid-cols-2"
                    role="radiogroup"
                    aria-label="Your agent"
                  >
                    {INSTALL.map((i) => (
                      <Choice
                        key={i.agent}
                        active={saved.agent === i.agent}
                        onClick={() => update({ agent: i.agent })}
                        title={i.agent}
                      />
                    ))}
                  </div>
                </>
              )}

              {step === 1 && (
                <>
                  <label className="flex flex-col gap-1.5 text-sm text-white/60">
                    Country
                    <select
                      className="rounded-lg border border-white/15 bg-[#0b111c] px-3 py-2.5 text-white"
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
                  {country && (
                    <div
                      className="flex flex-col gap-3"
                      role="radiogroup"
                      aria-label="How to reach you"
                    >
                      {WAYS.map((w) => (
                        <Choice
                          key={w.id}
                          active={way === w.id}
                          onClick={() => update({ way: w.id })}
                          title={w.title}
                          detail={w.detail}
                          badge={w.badge}
                        />
                      ))}
                    </div>
                  )}
                  {country && way === 'phone' && (
                    <div className="mt-2 flex flex-col gap-3 rounded-xl border border-white/[0.08] p-4">
                      <p className="text-sm">
                        Get a number in {country.name}. Pairline doesn’t sell numbers or check IDs:
                        sign up with a partner (they handle any KYC), then enter the number here.
                      </p>
                      {country.kyc && <p className="text-xs text-white/45">{country.kyc}</p>}
                      <ul className="divide-y divide-white/[0.06]">
                        {country.partners.map((p) => (
                          <li
                            key={p.name}
                            className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center"
                          >
                            <div className="flex-1 text-sm">
                              <p className="font-medium">{p.name}</p>
                              <p className="text-xs text-white/50">
                                {p.number} · {p.minutes}
                              </p>
                            </div>
                            <div className="flex gap-3 text-xs">
                              <a
                                className="inline-flex items-center gap-1 rounded-md bg-[#1fd5f9] px-2.5 py-1.5 font-semibold text-[#05080f]"
                                href={p.signup}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={() => update({ partner: p.name })}
                              >
                                Sign up with {p.name}
                              </a>
                              <a
                                className="inline-flex items-center gap-1 py-1.5 text-white/60 hover:text-white"
                                href={p.pricing}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                Live prices <ArrowSquareOutIcon />
                              </a>
                            </div>
                          </li>
                        ))}
                      </ul>
                      <p className="text-xs text-white/40">
                        Prices as shown on {PRICES_CHECKED}; the partner’s page is what you pay.
                      </p>
                      <label className="flex flex-col gap-1.5 text-sm text-white/60">
                        Your Pairline number, in international form
                        <div className="flex gap-2">
                          <input
                            className="flex-1 rounded-lg border border-white/15 bg-[#0b111c] px-3 py-2 font-mono text-white"
                            placeholder={`${country.dial || '+'} …`}
                            value={draftNumber}
                            onChange={(e) => setDraftNumber(e.target.value)}
                            inputMode="tel"
                          />
                          <button
                            type="button"
                            disabled={!numberOk}
                            onClick={() => update({ number: draftNumber.replace(/[\s-]/g, '') })}
                            className="rounded-lg bg-white px-3 text-sm font-semibold text-[#05080f] disabled:opacity-30"
                          >
                            Save number
                          </button>
                        </div>
                      </label>
                      {saved.number && (
                        <p className="text-xs text-white/50">Saved: {saved.number}</p>
                      )}
                      <p className="text-xs text-white/45">
                        Then connect it with scripts/setup_phone.py (see the docs). Phone calls are
                        in beta; the app works today.
                      </p>
                    </div>
                  )}
                  {way === 'whatsapp' && (
                    <p className="text-sm text-white/55">
                      WhatsApp calling is coming later. Choose the app to carry on.
                    </p>
                  )}
                </>
              )}

              {step === 2 && (
                <>
                  <p className="text-sm text-white/55">
                    Install Pairline once (it needs{' '}
                    <a className="text-[#1fd5f9] hover:underline" href="https://docs.astral.sh/uv/">
                      uv
                    </a>
                    ):
                  </p>
                  <Copy text={INSTALL_PACKAGE} />
                  <p className="text-sm text-white/55">
                    Then add it to {saved.agent ?? 'your agent'}. This sets up the MCP server and
                    the hooks for approvals and live activity:
                  </p>
                  <Copy
                    text={
                      AGENT_SETUP.find(
                        (a) => a.name === saved.agent || saved.agent?.startsWith(a.name)
                      )?.line ?? 'pairline install claude'
                    }
                  />
                  {install && (
                    <p className="text-xs text-white/45">
                      Approvals:{' '}
                      {AGENT_SETUP.find((a) => saved.agent?.startsWith(a.name))?.approvals ??
                        install.approvals}
                      . Restart the agent afterwards.
                    </p>
                  )}
                </>
              )}

              {step === 3 && (
                <>
                  <p className="text-sm text-white/55">
                    Start the hub. It listens only on your laptop and dials out to reach your phone.
                  </p>
                  <Copy text={START} />
                  <p className="text-sm text-white/55">Check everything is connected:</p>
                  <Copy text={CHECK} />
                  <p className="text-sm text-white/55">
                    Make the call key you’ll enter in the app:
                  </p>
                  <Copy text="uv run python -m pairline.call_server key" />
                </>
              )}

              {step === 4 && (
                <>
                  <p className="text-sm text-white/55">
                    Open Pairline on your phone, add it to your Home Screen, enter your call key and
                    tap <b className="text-white">Let my agent ring this device</b>. Then call your
                    agent, or ask it to call you.
                  </p>
                  <Link
                    href="/call"
                    className="inline-flex w-fit items-center gap-2 rounded-lg bg-[#1fd5f9] px-5 py-3 text-sm font-semibold text-[#05080f]"
                  >
                    Open the Pairline app <ArrowRightIcon weight="bold" />
                  </Link>
                  <a href={DOCS} className="text-sm text-white/50 hover:text-white">
                    Something not working? Read the docs.
                  </a>
                </>
              )}
            </div>

            <div className="mt-8 flex items-center justify-between border-t border-white/[0.06] pt-6">
              <button
                type="button"
                disabled={step === 0}
                onClick={() => update({ step: step - 1 })}
                className="inline-flex items-center gap-2 rounded-lg border border-white/15 px-4 py-2 text-sm disabled:opacity-0"
              >
                <ArrowLeftIcon /> Back
              </button>
              {step < STEPS.length - 1 && (
                <button
                  type="button"
                  disabled={!canNext}
                  onClick={() => update({ step: step + 1 })}
                  className="inline-flex items-center gap-2 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-[#05080f] disabled:opacity-30"
                >
                  Next <ArrowRightIcon weight="bold" />
                </button>
              )}
            </div>
          </section>
        </div>
      </div>
    </SiteShell>
  );
}
