'use client';

import { useState } from 'react';
import { PhoneCallIcon } from '@phosphor-icons/react/dist/ssr';
import { Button } from '@/components/ui/button';

interface WelcomeViewProps {
  hasCallKey: boolean;
  onSaveCallKey: (key: string) => void;
  onForgetCallKey: () => void;
  onStartCall: () => void;
  starting: boolean;
  error: string | null;
}

export const WelcomeView = ({
  hasCallKey,
  onSaveCallKey,
  onForgetCallKey,
  onStartCall,
  starting,
  error,
  ref,
}: React.ComponentProps<'div'> & WelcomeViewProps) => {
  const [draft, setDraft] = useState('');

  return (
    <div ref={ref}>
      <section className="bg-background flex flex-col items-center justify-center px-6 text-center">
        <h1 className="text-foreground text-2xl font-semibold tracking-tight">Pairline</h1>
        <p className="text-muted-foreground max-w-prose pt-2 leading-6">
          Ask what your coding agent is doing, change its plan, or show it a sketch or a bug on your
          camera or screen.
        </p>

        {hasCallKey ? (
          <>
            <Button
              size="lg"
              onClick={onStartCall}
              disabled={starting}
              aria-label="Call my agent"
              className="mt-10 flex size-48 flex-col gap-3 rounded-full text-lg font-semibold shadow-lg"
            >
              <PhoneCallIcon weight="fill" className="size-12" />
              {starting ? 'Calling…' : 'Call my agent'}
            </Button>
            <button
              type="button"
              onClick={onForgetCallKey}
              className="text-muted-foreground mt-8 text-xs underline underline-offset-4"
            >
              Use a different call key
            </button>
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
      </section>
    </div>
  );
};
