// How your agent can reach you, by country. Pairline never does KYC or sells
// numbers: for a phone number you sign up with a partner (their site does any
// KYC), then bring the number back here. The app works everywhere, free.
//
// Prices are what each partner (or a listing) showed when checked, in their
// own currency. They change: every row links to the partner's live price page.

export const PRICES_CHECKED = '29 Dec 2026';

export type Partner = {
  name: string;
  signup: string; // their sign-up / KYC page (opens in a new tab)
  pricing: string; // their live price page
  number: string; // phone number rental
  minutes: string; // per-minute rates
  note?: string;
  source?: 'partner' | 'listing'; // where the figures came from
};

export type Country = {
  code: string; // ISO 3166-1 alpha-2
  name: string;
  dial: string;
  partners: Partner[];
  kyc?: string; // what the partner may ask for
};

const twilio = (cc: string): Partner => ({
  name: 'Twilio',
  signup: 'https://www.twilio.com/try-twilio',
  pricing: `https://www.twilio.com/en-us/sip-trunking/pricing/${cc}`,
  number: 'See price page',
  minutes: 'See price page',
  source: 'partner',
});

const telnyx = (cc: string): Partner => ({
  name: 'Telnyx',
  signup: 'https://telnyx.com/sign-up',
  pricing: `https://telnyx.com/pricing/numbers/${cc}`,
  number: 'See price page',
  minutes: 'See price page',
  source: 'partner',
});

export const COUNTRIES: Country[] = [
  {
    code: 'in',
    name: 'India',
    dial: '+91',
    kyc: 'Indian numbers need KYC with the partner (e.g. GST or company documents). Calls stay in India.',
    partners: [
      {
        name: 'Vobiz',
        signup: 'https://console.vobiz.ai/auth/signup',
        pricing: 'https://vobiz.ai',
        number: 'from about $1 / month (local)',
        minutes: 'from about $0.0055 in, $0.0115 out',
        note: 'LiveKit has a setup guide for Vobiz SIP trunks, in and out.',
        source: 'listing',
      },
      {
        name: 'Plivo',
        signup: 'https://console.plivo.com/accounts/register/',
        pricing: 'https://www.plivo.com/voice/pricing/in/',
        number: '₹250 / month (local)',
        minutes: '₹0.60 in, ₹0.60 out',
        source: 'partner',
      },
    ],
  },
  {
    code: 'us',
    name: 'United States',
    dial: '+1',
    partners: [
      {
        name: 'LiveKit Phone Numbers',
        signup: 'https://cloud.livekit.io',
        pricing: 'https://livekit.com/pricing',
        number: '1 local number free on every LiveKit Cloud plan',
        minutes: 'Inbound included on the free plan (50 min); see price page',
        note: 'Inbound only for now: you can call your agent, it can’t ring you on it yet.',
        source: 'partner',
      },
      twilio('us'),
      telnyx('us'),
    ],
  },
  { code: 'gb', name: 'United Kingdom', dial: '+44', partners: [twilio('gb'), telnyx('gb')] },
  { code: 'ca', name: 'Canada', dial: '+1', partners: [twilio('ca'), telnyx('ca')] },
  { code: 'au', name: 'Australia', dial: '+61', partners: [twilio('au'), telnyx('au')] },
  { code: 'de', name: 'Germany', dial: '+49', partners: [twilio('de'), telnyx('de')] },
  { code: 'jp', name: 'Japan', dial: '+81', partners: [twilio('jp'), telnyx('jp')] },
  { code: 'sg', name: 'Singapore', dial: '+65', partners: [twilio('sg'), telnyx('sg')] },
];

export const OTHER_COUNTRY: Country = {
  code: 'other',
  name: 'Another country',
  dial: '',
  partners: [twilio('us'), telnyx('us')].map((p) => ({
    ...p,
    pricing:
      p.name === 'Twilio'
        ? 'https://www.twilio.com/en-us/sip-trunking/pricing'
        : 'https://telnyx.com/pricing/numbers',
  })),
};

export type Way = 'app' | 'phone' | 'whatsapp';

export const WAYS: { id: Way; title: string; detail: string; badge?: string }[] = [
  {
    id: 'app',
    title: 'App only (free)',
    detail:
      'Install Pairline on your phone or use it in the browser. Your agent rings it with a notification; calls include video and screen share. No number, no partner, no KYC.',
    badge: 'recommended',
  },
  {
    id: 'phone',
    title: 'Phone call',
    detail:
      'Get a number from a partner (they handle sign-up and any KYC), then bring it here. Call your agent from any phone, and it can call you.',
    badge: 'beta',
  },
  {
    id: 'whatsapp',
    title: 'WhatsApp',
    detail: 'Through WhatsApp Business calling with a partner. Coming later.',
    badge: 'coming later',
  },
];

// One line per agent. Replace /path/to/pairline with where you cloned it.
export const INSTALL: { agent: string; line: string; approvals: string }[] = [
  {
    agent: 'Claude Code',
    line: 'claude mcp add pairline -- uv run --project /path/to/pairline python -m pairline.mcp_server',
    approvals: 'PreToolUse hook: python -m pairline.hooks.approval --agent claude',
  },
  {
    agent: 'Gemini CLI',
    line: 'gemini mcp add pairline uv run --project /path/to/pairline python -m pairline.mcp_server',
    approvals: 'BeforeTool hook: python -m pairline.hooks.approval --agent gemini',
  },
  {
    agent: 'Cursor',
    line: 'Settings → MCP → Add: command "uv", args "run --project /path/to/pairline python -m pairline.mcp_server"',
    approvals: 'beforeShellExecution hook: python -m pairline.hooks.approval --agent cursor',
  },
  {
    agent: 'GitHub Copilot CLI',
    line: '/mcp add → command: uv run --project /path/to/pairline python -m pairline.mcp_server',
    approvals: 'preToolUse hook: python -m pairline.hooks.approval --agent copilot',
  },
  {
    agent: 'Codex CLI and other MCP clients',
    line: 'codex mcp add pairline -- uv run --project /path/to/pairline python -m pairline.mcp_server',
    approvals: 'No hook: the agent uses ask_human with command set (not enforced)',
  },
];
