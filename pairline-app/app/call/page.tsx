import type { Metadata } from 'next';
import { App } from '@/components/app/app';

export const metadata: Metadata = { title: 'Pairline: call your agent' };

// The Pairline call server's API (pairline/call_server.py), baked in at build
// time. Locally: http://127.0.0.1:7803/api.
const apiBase = (process.env.NEXT_PUBLIC_PAIRLINE_API_URL ?? 'http://127.0.0.1:7803/api').replace(
  /\/$/,
  ''
);

export default function CallPage() {
  return <App apiBase={apiBase} />;
}
