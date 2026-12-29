'use client';

import { useState } from 'react';
import Link from 'next/link';
import { BellRingingIcon, PhoneCallIcon, PhoneIncomingIcon } from '@phosphor-icons/react/dist/ssr';
import { Button } from '@/components/ui/button';
import type { IncomingCall } from '@/hooks/useIncomingCall';
import type { RingingState } from '@/hooks/useRinging';

interface WelcomeViewProps {
  hasCallKey: boolean;
  onSaveCallKey: (key: string) => void;
  onForgetCallKey: () => void;
  onStartCall: () => void;
  starting: boolean;
  error: string | null;
  incoming: IncomingCall | null;
  onDecline: () => void;
  ringing: { state: RingingState; error: string | null; enable: () => void };
}

const RINGING_NOTE: Partial<Record<RingingState, string>> = {
  on: 'Your agent can ring this device.',
  blocked: 'Notifications are blocked for this site. Allow them in the browser settings.',
  'install-first':
    'To be rung on iPhone or iPad, add Pairline to your Home Screen (Share, then Add to Home Screen) and open it from there.',
  unsupported: "This browser can't be rung.",
};

function Ringing({ ringing }: { ringing: WelcomeViewProps['ringing'] }) {
  const { state, error, enable } = ringing;
  if (state === 'checking') return null;
  return (
    <div className="mt-8 flex max-w-xs flex-col items-center gap-2">
      {(state === 'off' || state === 'working') && (
        <Button variant="outline" onClick={enable} disabled={state === 'working'}>
          <BellRingingIcon weight="bold" />
          {state === 'working' ? 'Turning on…' : 'Let my agent ring this device'}
        </Button>
      )}
      {RINGING_NOTE[state] && (
        <p className="text-muted-foreground text-xs">{RINGING_NOTE[state]}</p>
      )}
      {error && <p className="text-destructive text-xs">{error}</p>}
    </div>
  );
}

export const WelcomeView = ({
  hasCallKey,
  onSaveCallKey,
  onForgetCallKey,
  onStartCall,
  starting,
  error,
  incoming,
  onDecline,
  ringing,
  ref,
}: React.ComponentProps<'div'> & WelcomeViewProps) => {
  const [draft, setDraft] = useState('');

  return (
    <div ref={ref}>
      <section className="bg-background flex flex-col items-center justify-center px-6 text-center">
        <h1 className="text-foreground text-2xl font-semibold tracking-tight">Pairline</h1>

        {incoming ? (
          <div role="status" className="mt-6 max-w-prose">
            <p className="text-foreground text-lg font-semibold">
              {incoming.missed ? 'Missed call from' : 'Call from'} {incoming.agent}
            </p>
            {incoming.reason && (
              <p className="text-muted-foreground pt-2 leading-6">{incoming.reason}</p>
            )}
            <p className="text-muted-foreground pt-2 text-xs">
              Your agent is paused until you answer.
            </p>
          </div>
        ) : (
          <p className="text-muted-foreground max-w-prose pt-2 leading-6">
            Ask what your coding agent is doing, change its plan, or show it a sketch or a bug on
            your camera or screen.
          </p>
        )}

        {hasCallKey ? (
          <>
            <Button
              size="lg"
              onClick={onStartCall}
              disabled={starting}
              aria-label={incoming ? 'Answer' : 'Call my agent'}
              className="mt-10 flex size-48 flex-col gap-3 rounded-full text-lg font-semibold shadow-lg"
            >
              {incoming ? (
                <PhoneIncomingIcon weight="fill" className="size-12" />
              ) : (
                <PhoneCallIcon weight="fill" className="size-12" />
              )}
              {starting
                ? 'Calling…'
                : incoming
                  ? incoming.missed
                    ? 'Call back'
                    : 'Answer'
                  : 'Call my agent'}
            </Button>
            {incoming ? (
              <button
                type="button"
                onClick={onDecline}
                className="text-muted-foreground mt-8 text-xs underline underline-offset-4"
              >
                Not now
              </button>
            ) : (
              <>
                <Ringing ringing={ringing} />
                <button
                  type="button"
                  onClick={onForgetCallKey}
                  className="text-muted-foreground mt-8 text-xs underline underline-offset-4"
                >
                  Use a different call key
                </button>
              </>
            )}
          </>
        ) : (
          <form
            className="mt-10 flex w-full max-w-xs flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (draft.trim()) onSaveCallKey(draft);
            }}
          >
            <label htmlFor="call-key" className="text-foreground text-sm font-medium">
              Your call key
            </label>
            <input
              id="call-key"
              type="password"
              autoComplete="current-password"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              className="border-input bg-background rounded-md border px-3 py-2 text-base"
              placeholder="From: python -m pairline.call_server key"
            />
            <Button type="submit" size="lg" className="rounded-full">
              Save on this device
            </Button>
          </form>
        )}

        {error && (
          <p role="alert" className="text-destructive mt-6 max-w-prose text-sm">
            {error}
          </p>
        )}

        <Link
          href="/setup"
          className="text-muted-foreground mt-10 text-xs underline underline-offset-4"
        >
          Set up Pairline: country, phone number or app, install
        </Link>
      </section>
    </div>
  );
};
