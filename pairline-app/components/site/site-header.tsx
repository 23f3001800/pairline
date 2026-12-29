import Image from 'next/image';
import Link from 'next/link';
import { ArrowRightIcon, GithubLogoIcon } from '@phosphor-icons/react/dist/ssr';

export const GITHUB = 'https://github.com/23f3001800/pairline';
export const DOCS = '/docs';

const NAV = [
  { href: '/#features', label: 'Features' },
  { href: '/#security', label: 'Security' },
  { href: '/pricing', label: 'Pricing' },
  { href: DOCS, label: 'Docs' },
  { href: '/about', label: 'About' },
];

/** Shared look for cards on the site's dark pages. */
export const CARD = 'rounded-2xl border border-white/[0.08] bg-white/[0.025]';

/** The site's pages are dark, whatever the app's theme. */
export function SiteShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="dark relative flex min-h-svh flex-col overflow-x-hidden bg-[#05080f] text-white antialiased">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[760px] bg-[radial-gradient(60%_50%_at_50%_0%,rgba(31,213,249,0.12),transparent),radial-gradient(40%_40%_at_80%_10%,rgba(59,108,255,0.14),transparent)]"
      />
      <SiteHeader />
      <main className="relative flex-1">{children}</main>
      <SiteFooter />
    </div>
  );
}

export function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-semibold" aria-label="Pairline home">
      <Image src="/icons/icon-192.png" alt="" width={26} height={26} className="rounded-md" />
      Pairline
    </Link>
  );
}

function NavLink({ href, label, className }: { href: string; label: string; className: string }) {
  return href.startsWith('http') ? (
    <a href={href} className={className}>
      {label}
    </a>
  ) : (
    <Link href={href} className={className}>
      {label}
    </Link>
  );
}

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-white/[0.06] bg-[#05080f]/70 backdrop-blur-xl">
      <nav
        className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-6"
        aria-label="Main"
      >
        <div className="flex items-center gap-10">
          <Logo />
          <ul className="hidden items-center gap-7 text-sm text-white/60 md:flex">
            {NAV.map((item) => (
              <li key={item.label}>
                <NavLink {...item} className="transition-colors hover:text-white" />
              </li>
            ))}
          </ul>
        </div>
        <div className="flex items-center gap-3">
          <a
            href={GITHUB}
            aria-label="GitHub"
            className="hidden text-white/60 transition-colors hover:text-white md:block"
          >
            <GithubLogoIcon weight="fill" className="size-5" />
          </a>
          <Link
            href="/setup"
            className="hidden rounded-lg px-3 py-1.5 text-sm text-white/80 hover:text-white md:block"
          >
            Set up
          </Link>
          <Link
            href="/call"
            className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-1.5 text-sm font-semibold text-[#05080f] transition hover:bg-white/90"
          >
            Open app <ArrowRightIcon weight="bold" className="size-3.5" />
          </Link>
          <details className="relative md:hidden">
            <summary
              className="cursor-pointer list-none rounded-lg border border-white/15 px-3 py-1.5 text-sm"
              aria-label="Menu"
            >
              Menu
            </summary>
            <ul className="absolute right-0 mt-2 flex w-48 flex-col rounded-xl border border-white/10 bg-[#0b111c] p-2 text-sm shadow-2xl">
              {[...NAV, { href: '/setup', label: 'Set up' }, { href: GITHUB, label: 'GitHub' }].map(
                (item) => (
                  <li key={item.label}>
                    <NavLink {...item} className="block rounded-lg px-3 py-2 hover:bg-white/5" />
                  </li>
                )
              )}
            </ul>
          </details>
        </div>
      </nav>
    </header>
  );
}

const FOOTER = [
  {
    title: 'Product',
    links: [
      { href: '/#features', label: 'Features' },
      { href: '/pricing', label: 'Pricing' },
      { href: '/#security', label: 'Security' },
      { href: '/call', label: 'Web app' },
      { href: '/about', label: 'About' },
    ],
  },
  {
    title: 'Developers',
    links: [
      { href: '/setup', label: 'Set up' },
      { href: DOCS, label: 'User guide' },
      { href: GITHUB, label: 'Source code' },
      { href: `${GITHUB}/issues`, label: 'Report an issue' },
    ],
  },
  {
    title: 'Phone partners',
    links: [
      { href: '/pricing#phone', label: 'Prices by country' },
      { href: 'https://vobiz.ai', label: 'Vobiz (India)' },
      { href: 'https://www.twilio.com', label: 'Twilio' },
      { href: 'https://telnyx.com', label: 'Telnyx' },
    ],
  },
];

export function SiteFooter() {
  return (
    <footer className="relative border-t border-white/[0.06]">
      <div className="mx-auto grid max-w-7xl gap-10 px-6 py-14 md:grid-cols-[1.5fr_repeat(3,1fr)]">
        <div>
          <Logo />
          <p className="mt-4 max-w-xs text-sm leading-relaxed text-white/50">
            Voice and video calls between developers and their coding agents. Open source.
          </p>
        </div>
        {FOOTER.map((col) => (
          <div key={col.title}>
            <h3 className="text-sm font-medium text-white/90">{col.title}</h3>
            <ul className="mt-4 space-y-2.5 text-sm text-white/50">
              {col.links.map((link) => (
                <li key={link.label}>
                  <NavLink {...link} className="transition-colors hover:text-white" />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="mx-auto flex max-w-7xl flex-col justify-between gap-2 border-t border-white/[0.06] px-6 py-6 text-xs text-white/40 md:flex-row">
        <p>© 2026 Pairline. Open source.</p>
        <p>Phone numbers come from partners, who handle any KYC.</p>
      </div>
    </footer>
  );
}
