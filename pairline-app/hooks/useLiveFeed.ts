'use client';

import { useCallback, useEffect, useState } from 'react';
import type { Room } from 'livekit-client';

// What the call agent sends (pairline/live.py): the live activity feed and
// the approvals waiting for your yes, as text streams on the call's room.
export const ACTIVITY_TOPIC = 'pairline.activity';
export const APPROVALS_TOPIC = 'pairline.approvals';
export const DIFF_METHOD = 'pairline.diff';
const MAX_EVENTS = 300;

export type FeedKind =
  | 'edit'
  | 'run'
  | 'read'
  | 'search'
  | 'web'
  | 'tool'
  | 'status'
  | 'call'
  | 'approval'
  | 'note';

export interface FeedEvent {
  seq: number;
  time: string;
  session_id: string;
  agent: string;
  kind: FeedKind;
  title: string;
  detail: string;
  ok: boolean | null;
  file?: string;
}

export interface WaitingApproval {
  id: string;
  agent: string;
  session_id: string;
  command: string;
  why: string;
  deadline: number | null; // epoch seconds
}

export interface DiffReply {
  session_id?: string;
  is_repo?: boolean;
  stat?: string;
  untracked?: string[];
  patch?: string;
  error?: string;
}

export function useLiveFeed(room: Room | undefined, agentIdentity: string | undefined) {
  const [events, setEvents] = useState<FeedEvent[]>([]);
  const [approvals, setApprovals] = useState<WaitingApproval[]>([]);

  useEffect(() => {
    if (!room) return;
    room.registerTextStreamHandler(ACTIVITY_TOPIC, async (reader) => {
      try {
        const body = JSON.parse(await reader.readAll()) as { events?: FeedEvent[] };
        const incoming = body.events ?? [];
        setEvents((old) => {
          const seen = new Set(old.map((e) => e.seq));
          const merged = [...old, ...incoming.filter((e) => !seen.has(e.seq))];
          return merged.slice(-MAX_EVENTS);
        });
      } catch {
        // a malformed message: skip it
      }
    });
    room.registerTextStreamHandler(APPROVALS_TOPIC, async (reader) => {
      try {
        const body = JSON.parse(await reader.readAll()) as { approvals?: WaitingApproval[] };
        setApprovals(body.approvals ?? []);
      } catch {}
    });
    return () => {
      room.unregisterTextStreamHandler(ACTIVITY_TOPIC);
      room.unregisterTextStreamHandler(APPROVALS_TOPIC);
    };
  }, [room]);

  const fetchDiff = useCallback(
    async (sessionId: string): Promise<DiffReply> => {
      if (!room || !agentIdentity) return { error: 'Pairline isn’t on the call yet.' };
      try {
        const reply = await room.localParticipant.performRpc({
          destinationIdentity: agentIdentity,
          method: DIFF_METHOD,
          payload: JSON.stringify({ session_id: sessionId }),
          responseTimeout: 10_000,
        });
        return JSON.parse(reply) as DiffReply;
      } catch {
        return { error: 'Couldn’t get the diff from your laptop.' };
      }
    },
    [room, agentIdentity]
  );

  return { events, approvals, fetchDiff };
}
