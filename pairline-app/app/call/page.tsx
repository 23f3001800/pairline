import type { Metadata } from 'next';
import { App } from '@/components/app/app';
import { ThemeToggle } from '@/components/app/theme-toggle';

export const metadata: Metadata = { title: 'Pairline: call your agent' };

// The Pairline call server's API (pairline/call_server.py), baked in at build
// time. Locally: http://127.0.0.1:7803/api.
const apiBase = (process.env.NEXT_PUBLIC_PAIRLINE_API_URL ?? 'http://127.0.0.1:7803/api').replace(
  /\/$/,
  ''
);

export default function CallPage() {
  return (
    <>
      <App apiBase={apiBase} />
      <div className="group fixed bottom-0 left-1/2 z-50 mb-2 -translate-x-1/2">
        <ThemeToggle className="translate-y-20 transition-transform delay-150 duration-300 group-hover:translate-y-0" />
      </div>
    </>
  );
}
