import { App } from '@/components/app/app';

// The Pairline call server's token endpoint (pairline/call_server.py), baked
// in at build time. Locally: http://127.0.0.1:7803/api/token.
const tokenEndpoint =
  process.env.NEXT_PUBLIC_PAIRLINE_TOKEN_URL ?? 'http://127.0.0.1:7803/api/token';

export default function Page() {
  return <App tokenEndpoint={tokenEndpoint} />;
}
