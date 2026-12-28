import { App } from '@/components/app/app';

// The Pairline call server's API (pairline/call_server.py), baked in at build
// time. Locally: http://127.0.0.1:7803/api.
const apiBase = (process.env.NEXT_PUBLIC_PAIRLINE_API_URL ?? 'http://127.0.0.1:7803/api').replace(
  /\/$/,
  ''
);

export default function Page() {
  return <App apiBase={apiBase} />;
}
