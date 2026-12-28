'use client';

import { useMemo, useRef } from 'react';
import { TokenSource } from 'livekit-client';
import { useSession } from '@livekit/components-react';
import { WarningIcon } from '@phosphor-icons/react/dist/ssr';
import { AgentSessionProvider } from '@/components/agents-ui/agent-session-provider';
import { StartAudioButton } from '@/components/agents-ui/start-audio-button';
import { ViewController } from '@/components/app/view-controller';
import { Toaster } from '@/components/ui/sonner';
import { useAgentErrors } from '@/hooks/useAgentErrors';
import { useCallKey } from '@/hooks/useCallKey';
import { useDebugMode } from '@/hooks/useDebug';

const IN_DEVELOPMENT = process.env.NODE_ENV !== 'production';

function AppSetup() {
  useDebugMode({ enabled: IN_DEVELOPMENT });
  useAgentErrors();

  return null;
}

interface AppProps {
  tokenEndpoint: string;
}

export function App({ tokenEndpoint }: AppProps) {
  const callKey = useCallKey();
  const { get: getKey, forget: forgetKey } = callKey;
  // The session asks for a token as soon as the page loads (to warm up the
  // connection). Only a tap on "Call my agent" may spend one: otherwise every
  // page load uses up the call server's limits, and a stale key fails silently.
  const callTapped = useRef(false);
  const tokenSource = useMemo(
    () =>
      TokenSource.custom(async () => {
        if (!callTapped.current) throw new Error('No token before the call button is tapped.');
        callTapped.current = false;
        const key = getKey();
        if (!key) throw new Error('Enter your call key first.');
        let response: Response;
        try {
          response = await fetch(tokenEndpoint, {
            method: 'POST',
            headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
            body: '{}',
          });
        } catch {
          throw new Error("Can't reach the Pairline call server.");
        }
        if (response.status === 401) {
          forgetKey();
          throw new Error('That call key is wrong. Enter it again.');
        }
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.detail ?? `Call server error ${response.status}`);
        return { serverUrl: body.server_url, participantToken: body.participant_token };
      }),
    [tokenEndpoint, getKey, forgetKey]
  );

  const session = useSession(tokenSource);

  return (
    <AgentSessionProvider session={session}>
      <AppSetup />
      <main className="grid h-svh grid-cols-1 place-content-center">
        <ViewController
          callKey={callKey}
          onCallTapped={() => {
            callTapped.current = true;
          }}
        />
      </main>
      <StartAudioButton label="Start Audio" />
      <Toaster
        icons={{
          warning: <WarningIcon weight="bold" />,
        }}
        position="top-center"
        className="toaster group"
        style={
          {
            '--normal-bg': 'var(--popover)',
            '--normal-text': 'var(--popover-foreground)',
            '--normal-border': 'var(--border)',
          } as React.CSSProperties
        }
      />
    </AgentSessionProvider>
  );
}
