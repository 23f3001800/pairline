'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowSquareOutIcon, CheckIcon, MinusIcon } from '@phosphor-icons/react';
import { CARD, GITHUB, SiteShell } from '@/components/site/site-header';
import { COUNTRIES, type Country, OTHER_COUNTRY, PRICES_CHECKED } from '@/lib/reach';

const PLANS = [
  {
    name: 'App',
    price: 'Free',
    unit: 'every country',
    blurb: 'Everything you need to talk to your agents from your phone or browser.',
    cta: { href: '/setup', label: 'Start free' },
    featured: true,
    features: [
      'Calls with every MCP agent',
      'Your agent rings you (Web Push)',
      'Spoken approvals for risky commands',
      'Camera and screen share',
      'Install as an app on iPhone and Android',
    ],
  },
  {
    name: 'Phone number',
    price: 'Partner price',
    unit: 'paid to the partner',
    blurb: 'A real number: call your agent from any phone, and it can dial you.',
    cta: { href: '#phone', label: 'See prices in your country' },
    featured: false,
    features: [
      'Everything in App',
      'Call in from any phone, no app',
      'Your agent dials your own number',
      'Only your number is let in',
      'Sign-up and any KYC on the partner’s site',
    ],
  },
  {
    name: 'Teams',
    price: 'Coming later',
    unit: '',
    blurb: 'Shared numbers, accounts and policies for a whole team.',
    cta: { href: `${GITHUB}/issues`, label: 'Tell us what you need' },
    featured: false,
    features: ['Several people per Pairline number', 'Team approval policies', 'WhatsApp calling'],
  },
];

const COMPARE: [string, boolean | string, boolean | string][] = [
  ['Call your agent', 'In the app', 'Any phone'],
  ['Your agent calls you', 'Notification', 'Phone call'],
  ['Spoken approvals', true, true],
  ['Video and screen share', true, 'In the app'],
  ['Works without mobile data', false, true],
  ['Cost', 'Free', 'Partner rates'],
];

const FAQ = [
  [
    'Why doesn’t Pairline sell phone numbers?',
    'Numbers come with rules: ID checks (KYC), local registration and calling laws. Partners in each country already handle them, so you sign up with one directly and pay them, and Pairline never holds your documents.',
  ],
  [
    'Do I need a phone number at all?',
    'No. The app does everything, including ringing you when your agent needs you. A number is for calling from any phone, or when you’d rather get a real call.',
  ],
  [
    'What do I pay for the app?',
    'Nothing. Pairline is open source. You run the hub on your laptop and use your own AWS, Gemini and LiveKit accounts for the call agent, at their rates.',
  ],
  [
    'Which partner should I pick?',
    'In India, Vobiz has a ready guide for LiveKit and low per-minute rates. In the US, LiveKit gives one number free (calls in only). Elsewhere, Twilio and Telnyx cover most countries.',
  ],
];

function Cell({ value }: { value: boolean | string }) {
  if (value === true) return <CheckIcon weight="bold" className="mx-auto text-[#1fd5f9]" />;
  if (value === false) return <MinusIcon className="mx-auto text-white/30" />;
  return <span className="text-white/70">{value}</span>;
}

export function PricingView() {
  const [code, setCode] = useState('in');

  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('pairline.setup') ?? '{}').country;
      if (saved) setCode(saved);
    } catch {}
  }, []);

  const country: Country =
    code === 'other' ? OTHER_COUNTRY : (COUNTRIES.find((c) => c.code === code) ?? COUNTRIES[0]);

  return (
    <SiteShell>
      <section className="mx-auto max-w-7xl px-6 pt-20 text-center md:pt-28">
        <p className="text-xs font-semibold tracking-[0.18em] text-[#1fd5f9] uppercase">Pricing</p>
        <h1 className="mx-auto mt-4 max-w-3xl text-5xl font-semibold tracking-[-0.03em] md:text-6xl">
          Free to use. Pay only for a phone number.
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-lg text-white/60">
          The app costs nothing, in every country. If you want a real number, you rent it from a
          partner in your country, at their price.
        </p>
      </section>

      <section className="mx-auto mt-16 grid max-w-7xl gap-5 px-6 md:grid-cols-3">
        {PLANS.map((plan) => (
          <div
            key={plan.name}
            className={`relative flex flex-col rounded-2xl border p-8 ${
              plan.featured
                ? 'border-[#1fd5f9]/50 bg-[linear-gradient(180deg,rgba(31,213,249,0.08),transparent_60%)]'
                : 'border-white/[0.08] bg-white/[0.025]'
            }`}
          >
            {plan.featured && (
              <span className="absolute -top-3 left-8 rounded-full bg-[#1fd5f9] px-3 py-0.5 text-xs font-semibold text-[#05080f]">
                Most people start here
              </span>
            )}
            <h2 className="font-medium">{plan.name}</h2>
            <p className="mt-4 text-4xl font-semibold tracking-tight">{plan.price}</p>
            <p className="mt-1 h-5 text-sm text-white/40">{plan.unit}</p>
            <p className="mt-4 text-sm text-white/60">{plan.blurb}</p>
            <ul className="mt-6 flex-1 space-y-3 text-sm">
              {plan.features.map((f) => (
                <li key={f} className="flex gap-2.5">
                  <CheckIcon weight="bold" className="mt-0.5 shrink-0 text-[#1fd5f9]" />
                  {f}
                </li>
              ))}
            </ul>
            {plan.cta.href.startsWith('http') ? (
              <a
                href={plan.cta.href}
                className="mt-8 rounded-lg border border-white/15 py-2.5 text-center text-sm font-semibold hover:bg-white/5"
              >
                {plan.cta.label}
              </a>
            ) : (
              <Link
                href={plan.cta.href}
                className={`mt-8 rounded-lg py-2.5 text-center text-sm font-semibold ${
                  plan.featured
                    ? 'bg-[#1fd5f9] text-[#05080f] hover:bg-[#5fe2fb]'
                    : 'border border-white/15 hover:bg-white/5'
                }`}
              >
                {plan.cta.label}
              </Link>
            )}
          </div>
        ))}
      </section>

      <section id="phone" className="mx-auto max-w-7xl scroll-mt-20 px-6 py-24">
        <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
          <div>
            <h2 className="text-3xl font-semibold tracking-tight">Phone numbers by country</h2>
            <p className="mt-3 max-w-xl text-white/60">
              What each partner charges. You sign up and pay on their site; Pairline connects the
              number to your agent.
            </p>
          </div>
          <label className="flex flex-col gap-1.5 text-sm text-white/60">
            Country
            <select
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="min-w-56 rounded-lg border border-white/15 bg-[#0b111c] px-3 py-2.5 text-white"
            >
              {COUNTRIES.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name} ({c.dial})
                </option>
              ))}
              <option value="other">Another country</option>
            </select>
          </label>
        </div>
        <div className={`${CARD} mt-8 overflow-x-auto`}>
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="border-b border-white/[0.08] text-xs text-white/40">
              <tr>
                <th className="px-6 py-4 font-medium">Partner</th>
                <th className="px-6 py-4 font-medium">Number</th>
                <th className="px-6 py-4 font-medium">Calls per minute</th>
                <th className="px-6 py-4 font-medium" />
              </tr>
            </thead>
            <tbody>
              {country.partners.map((p) => (
                <tr key={p.name} className="border-b border-white/[0.05] align-top last:border-0">
                  <td className="px-6 py-5">
                    <p className="font-medium">{p.name}</p>
                    {p.note && <p className="mt-1 max-w-xs text-xs text-white/45">{p.note}</p>}
                  </td>
                  <td className="px-6 py-5 text-white/75">{p.number}</td>
                  <td className="px-6 py-5 text-white/75">{p.minutes}</td>
                  <td className="px-6 py-5 text-right whitespace-nowrap">
                    <a
                      href={p.pricing}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-[#1fd5f9] hover:underline"
                    >
                      Live prices <ArrowSquareOutIcon />
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-4 text-xs text-white/40">
          {country.kyc && <>{country.kyc} </>}As shown by each partner
          {country.partners.some((p) => p.source === 'listing') && ' (or a public listing)'} on{' '}
          {PRICES_CHECKED}. Prices change; the partner’s page is what you pay.
        </p>
      </section>

      <section className="mx-auto max-w-4xl px-6 pb-24">
        <h2 className="text-center text-3xl font-semibold tracking-tight">Compare</h2>
        <div className={`${CARD} mt-8 overflow-hidden`}>
          <table className="w-full text-sm">
            <thead className="border-b border-white/[0.08] text-xs text-white/40">
              <tr>
                <th className="px-6 py-4 text-left font-medium" />
                <th className="px-6 py-4 font-medium">App</th>
                <th className="px-6 py-4 font-medium">Phone number</th>
              </tr>
            </thead>
            <tbody>
              {COMPARE.map(([label, app, phone]) => (
                <tr key={label} className="border-b border-white/[0.05] last:border-0">
                  <td className="px-6 py-4 text-white/80">{label}</td>
                  <td className="px-6 py-4 text-center">
                    <Cell value={app} />
                  </td>
                  <td className="px-6 py-4 text-center">
                    <Cell value={phone} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="mx-auto max-w-3xl px-6 pb-28">
        <h2 className="text-center text-3xl font-semibold tracking-tight">Questions</h2>
        <div className="mt-8 divide-y divide-white/[0.08] border-y border-white/[0.08]">
          {FAQ.map(([q, a]) => (
            <details key={q} className="group py-5">
              <summary className="flex cursor-pointer list-none justify-between gap-4 font-medium">
                {q}
                <span className="text-white/40 transition group-open:rotate-45">+</span>
              </summary>
              <p className="mt-3 text-sm leading-relaxed text-white/60">{a}</p>
            </details>
          ))}
        </div>
      </section>
    </SiteShell>
  );
}
