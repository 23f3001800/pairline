'use client';

import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { useSessionContext } from '@livekit/components-react';
import { CallView } from '@/components/app/call-view';
import { WelcomeView } from '@/components/app/welcome-view';
import type { CallKey } from '@/hooks/useCallKey';
import type { IncomingCall } from '@/hooks/useIncomingCall';
import type { RingingState } from '@/hooks/useRinging';

const MotionWelcomeView = motion.create(WelcomeView);
const MotionCallView = motion.create(CallView);

const VIEW_MOTION_PROPS = {
  variants: {
    visible: {
      opacity: 1,
    },
    hidden: {
      opacity: 0,
    },
  },
  initial: 'hidden',
  animate: 'visible',
  exit: 'hidden',
  transition: {
    duration: 0.5,
    ease: 'linear',
  },
};

// Microphone problems come back as terse browser errors; say what to do.
function callError(err: unknown): string {
  if (!(err instanceof Error)) return 'The call could not start.';
  if (!window.isSecureContext || !navigator.mediaDevices) {
    return 'This browser only allows the microphone on https (or localhost). Open Pairline from its https address.';
  }
  if (err.name === 'NotAllowedError') {
    return 'Pairline needs your microphone. Allow it in the browser settings for this site, then call again.';
  }
  if (err.name === 'NotFoundError' || err.message === 'Not supported') {
    return 'No microphone was found. Connect one, or try another browser.';
  }
  return err.message;
}

interface ViewControllerProps {
  callKey: CallKey;
  incoming: { call: IncomingCall | null; clear: () => void };
  ringing: { state: RingingState; error: string | null; enable: () => void };
  onCallTapped: () => void;
}

export function ViewController({ callKey, incoming, ringing, onCallTapped }: ViewControllerProps) {
  const { isConnected, start } = useSessionContext();
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // Phones' browsers can't share the screen; show that button only where it works.
  const [canShareScreen, setCanShareScreen] = useState(false);
  useEffect(() => {
    setCanShareScreen(typeof navigator.mediaDevices?.getDisplayMedia === 'function');
  }, []);

  // start() can stay pending while the session settles; once the call screen
  // is up (or the call has ended) the button must be usable again.
  const { clear: clearIncoming } = incoming;
  useEffect(() => {
    if (isConnected) {
      setStarting(false);
      clearIncoming(); // answered: after the call, the screen is back to normal
    }
  }, [isConnected, clearIncoming]);

  async function call() {
    setError(null);
    setStarting(true);
    onCallTapped();
    try {
      await start();
    } catch (err) {
      setError(callError(err));
    } finally {
      setStarting(false);
    }
  }

  return (
    <AnimatePresence mode="wait">
      {/* Welcome view */}
      {!isConnected && (
        <MotionWelcomeView
          key="welcome"
          {...VIEW_MOTION_PROPS}
          hasCallKey={!!callKey.value}
          onSaveCallKey={callKey.save}
          onForgetCallKey={callKey.forget}
          onStartCall={call}
          incoming={incoming.call}
          onDecline={incoming.clear}
          ringing={ringing}
          starting={starting}
          error={error}
        />
      )}
      {/* Session view */}
      {isConnected && (
        <MotionCallView
          key="session-view"
          {...VIEW_MOTION_PROPS}
          controls={{
            leave: true,
            microphone: true,
            chat: true,
            camera: true,
            screenShare: canShareScreen,
          }}
          className="fixed inset-0"
        />
      )}
    </AnimatePresence>
  );
}
