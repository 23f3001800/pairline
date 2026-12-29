import Image from 'next/image';
import Link from 'next/link';

export const GITHUB = 'https://github.com/23f3001800/pairline';

const NAV = [
  { href: '/#how', label: 'How it works' },
  { href: '/#features', label: 'Features' },
  { href: '/#pricing', label: 'Pricing' },
  { href: '/#about', label: 'About' },
  { href: '/setup', label: 'Setup' },
];

function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-semibold" aria-label="Pairline home">
      <Image src="/icons/icon-192.png" alt="" width={28} height={28} className="rounded-md" />
      Pairline
    </Link>
  );
}

export function SiteHeader() {
  return (
    <header className="bg-background/85 border-border sticky top-0 z-40 border-b backdrop-blur">
      <nav
        className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-4 py-3"
        aria-label="Main"
      >
        <Logo />
        <ul className="text-muted-foreground hidden items-center gap-6 text-sm md:flex">
          {NAV.map((item) => (
            <li key={item.href}>
              <Link href={item.href} className="hover:text-foreground transition-colors">
                {item.label}
              </Link>
            </li>
          ))}
          <li>
            <a href={GITHUB} className="hover:text-foreground transition-colors">
              GitHub
            </a>
          </li>
        </ul>
        <div className="flex items-center gap-2">
          <Link
            href="/call"
            className="bg-primary text-primary-foreground hover:bg-primary/90 rounded-full px-4 py-1.5 text-sm font-medium"
          >
            Open app
          </Link>
          <details className="relative md:hidden">
            <summary
              className="border-border cursor-pointer list-none rounded-md border px-2.5 py-1 text-sm"
              aria-label="Menu"
            >
              Menu
            </summary>
            <ul className="bg-background border-border absolute right-0 mt-2 flex w-44 flex-col rounded-md border p-2 text-sm shadow-lg">
              {NAV.map((item) => (
                <li key={item.href}>
                  <Link href={item.href} className="hover:bg-accent block rounded px-2 py-1.5">
                    {item.label}
                  </Link>
                </li>
              ))}
              <li>
                <a href={GITHUB} className="hover:bg-accent block rounded px-2 py-1.5">
                  GitHub
                </a>
              </li>
            </ul>
          </details>
        </div>
      </nav>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-border text-muted-foreground border-t">
      <div className="mx-auto flex max-w-5xl flex-col gap-3 px-4 py-8 text-sm md:flex-row md:items-center md:justify-between">
        <p>Pairline: voice and video calls between you and your coding agents.</p>
        <ul className="flex gap-5">
          <li>
            <Link href="/setup" className="hover:text-foreground">
              Setup
            </Link>
          </li>
          <li>
            <Link href="/call" className="hover:text-foreground">
              App
            </Link>
          </li>
          <li>
            <a href={GITHUB} className="hover:text-foreground">
              GitHub
            </a>
          </li>
        </ul>
      </div>
    </footer>
  );
}
