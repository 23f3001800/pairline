'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useAgent, useSessionContext, useSessionMessages } from '@livekit/components-react';
import {
  CheckCircleIcon,
  ClockIcon,
  FileCodeIcon,
  GlobeIcon,
  InfoIcon,
  MagnifyingGlassIcon,
  PhoneCallIcon,
  ShieldWarningIcon,
  TerminalIcon,
  WrenchIcon,
  XCircleIcon,
  XIcon,
} from '@phosphor-icons/react';
import { AgentChatTranscript } from '@/components/agents-ui/agent-chat-transcript';
import {
  AgentControlBar,
  type AgentControlBarControls,
} from '@/components/agents-ui/agent-control-bar';
import {
  type DiffReply,
  type FeedEvent,
  type FeedKind,
  type WaitingApproval,
  useLiveFeed,
} from '@/hooks/useLiveFeed';
import { cn } from '@/lib/shadcn/utils';

const ICONS: Record<FeedKind, typeof TerminalIcon> = {
  run: TerminalIcon,
  edit: FileCodeIcon,
  read: FileCodeIcon,
  search: MagnifyingGlassIcon,
  web: GlobeIcon,
  tool: WrenchIcon,
  status: InfoIcon,
  call: PhoneCallIcon,
  approval: ShieldWarningIcon,
  note: InfoIcon,
};

const STATE_TEXT: Record<string, string> = {
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
  'pre-connect-buffering': 'Connecting',
  initializing: 'Connecting',
  idle: 'Connecting',
};

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function useElapsed(): string {
  const [start] = useState(() => Date.now());
  const [now, setNow] = useState(start);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const s = Math.floor((now - start) / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

function Countdown({ deadline }: { deadline: number | null }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  if (!deadline) return null;
  const left = Math.max(0, Math.round(deadline - now));
  return (
    <span className="inline-flex items-center gap-1 font-mono text-xs opacity-70">
      <ClockIcon /> {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}
    </span>
  );
}

function ApprovalCard({
  approval,
  onDiff,
}: {
  approval: WaitingApproval;
  onDiff: (sessionId: string, title: string) => void;
}) {
  return (
    <div
      className="rounded-2xl border border-amber-400/40 bg-amber-400/[0.08] p-4"
      role="alert"
      aria-label="Waiting for your yes"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold text-amber-600 dark:text-amber-300">
          {approval.agent} wants your yes
        </p>
        <Countdown deadline={approval.deadline} />
      </div>
      <p className="mt-2 font-mono text-sm break-all">{approval.command}</p>
      {approval.why && <p className="text-muted-foreground mt-1 text-xs">{approval.why}</p>}
      <div className="mt-3 flex items-center justify-between gap-2">
        <p className="text-muted-foreground text-xs">
          Say <b className="text-foreground">yes</b> or <b className="text-foreground">no</b>
        </p>
        <button
          type="button"
          onClick={() => onDiff(approval.session_id, approval.command)}
          className="border-border hover:bg-accent rounded-lg border px-3 py-1 text-xs font-medium"
        >
          View diff
        </button>
      </div>
    </div>
  );
}

function EventRow({
  event,
  multiAgent,
  onDiff,
}: {
  event: FeedEvent;
  multiAgent: boolean;
  onDiff: (sessionId: string, title: string) => void;
}) {
  const Icon = ICONS[event.kind] ?? InfoIcon;
  const [open, setOpen] = useState(false);
  const firstLine = event.detail.split('\n')[0];
  const more = event.detail.includes('\n');
  return (
    <li className="flex gap-3 py-2.5">
      <span
        className={cn(
          'mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg',
          event.ok === false
            ? 'bg-red-500/10 text-red-500'
            : event.kind === 'approval'
              ? 'bg-amber-400/15 text-amber-500'
              : 'bg-[#1fd5f9]/10 text-[#0aa5c4] dark:text-[#1fd5f9]'
        )}
      >
        <Icon weight="bold" className="size-4" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm leading-snug break-words">
            {multiAgent && (
              <span className="text-muted-foreground mr-1.5 font-mono text-[11px]">
                {event.agent}
              </span>
            )}
            {event.title}
          </p>
          <span className="text-muted-foreground shrink-0 font-mono text-[10px]">
            {clock(event.time)}
          </span>
        </div>
        {firstLine && (
          <p
            className={cn(
              'mt-0.5 flex items-center gap-1 text-xs',
              event.ok === false ? 'text-red-500' : 'text-muted-foreground'
            )}
          >
            {event.ok === true && <CheckCircleIcon weight="fill" className="text-emerald-500" />}
            {event.ok === false && <XCircleIcon weight="fill" />}
            {firstLine}
          </p>
        )}
        <div className="mt-1 flex gap-3">
          {more && (
            <button
              type="button"
              onClick={() => setOpen(!open)}
              className="text-muted-foreground text-xs underline-offset-2 hover:underline"
            >
              {open ? 'Hide output' : 'Show output'}
            </button>
          )}
          {event.kind === 'edit' && (
            <button
              type="button"
              onClick={() => onDiff(event.session_id, event.title)}
              className="text-xs text-[#0aa5c4] underline-offset-2 hover:underline dark:text-[#1fd5f9]"
            >
              View diff
            </button>
          )}
        </div>
        {open && (
          <pre className="bg-muted mt-2 max-h-48 overflow-auto rounded-lg p-2 font-mono text-[11px] whitespace-pre-wrap">
            {event.detail}
          </pre>
        )}
      </div>
    </li>
  );
}

function DiffSheet({
  title,
  diff,
  onClose,
}: {
  title: string;
  diff: DiffReply | null;
  onClose: () => void;
}) {
  return (
    <div
      className="fixed inset-0 z-[60] flex items-end bg-black/50 md:items-center md:justify-center"
      role="dialog"
      aria-label="Diff"
      onClick={onClose}
    >
      <div
        className="bg-background border-border flex max-h-[85svh] w-full flex-col rounded-t-2xl border md:max-w-3xl md:rounded-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="border-border flex items-center justify-between gap-3 border-b px-4 py-3">
          <p className="truncate text-sm font-medium">{title}</p>
          <button type="button" onClick={onClose} aria-label="Close diff">
            <XIcon className="size-5" />
          </button>
        </div>
        <div className="overflow-auto p-4">
          {!diff && <p className="text-muted-foreground text-sm">Getting the diff…</p>}
          {diff?.error && <p className="text-sm text-red-500">{diff.error}</p>}
          {diff && !diff.error && !diff.is_repo && (
            <p className="text-muted-foreground text-sm">That folder isn’t a git repository.</p>
          )}
          {diff?.is_repo && (
            <>
              {diff.stat && (
                <pre className="text-muted-foreground mb-3 font-mono text-[11px] whitespace-pre-wrap">
                  {diff.stat}
                </pre>
              )}
              {!diff.patch && <p className="text-muted-foreground text-sm">No changes yet.</p>}
              <pre className="font-mono text-[11px] leading-relaxed whitespace-pre-wrap">
                {diff.patch?.split('\n').map((line, i) => (
                  <span
                    key={i}
                    className={cn(
                      'block',
                      line.startsWith('+') &&
                        !line.startsWith('+++') &&
                        'bg-emerald-500/10 text-emerald-600 dark:text-emerald-300',
                      line.startsWith('-') &&
                        !line.startsWith('---') &&
                        'bg-red-500/10 text-red-600 dark:text-red-300',
                      line.startsWith('@@') && 'text-[#0aa5c4] dark:text-[#1fd5f9]'
                    )}
                  >
                    {line || ' '}
                  </span>
                ))}
              </pre>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export function CallView({
  controls,
  className,
}: {
  controls: AgentControlBarControls;
  className?: string;
}) {
  const session = useSessionContext();
  const agent = useAgent();
  const { messages } = useSessionMessages(session);
  const { events, approvals, fetchDiff } = useLiveFeed(
    session.room,
    agent.isConnected ? agent.identity : undefined
  );
  const [tab, setTab] = useState<'live' | 'transcript'>('live');
  const [sheet, setSheet] = useState<{ title: string; diff: DiffReply | null } | null>(null);
  const elapsed = useElapsed();
  const listEnd = useRef<HTMLDivElement>(null);

  const agents = useMemo(() => [...new Set(events.map((e) => e.agent))], [events]);
  const latestStatus = useMemo(
    () => [...events].reverse().find((e) => e.kind === 'status'),
    [events]
  );

  useEffect(() => {
    if (tab === 'live') listEnd.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [events.length, tab]);

  async function openDiff(sessionId: string, title: string) {
    setSheet({ title, diff: null });
    const diff = await fetchDiff(sessionId);
    setSheet({ title, diff });
  }

  return (
    <section
      className={cn('bg-background flex h-full w-full flex-col', className)}
      aria-label="Call"
    >
      {/* Header */}
      <header className="border-border flex items-center gap-3 border-b px-4 py-3">
        <span className="relative flex size-10 items-center justify-center rounded-full bg-gradient-to-br from-[#3b6cff] to-[#1fd5f9]">
          {agent.state === 'speaking' && (
            <span className="absolute inset-0 animate-ping rounded-full bg-[#1fd5f9]/30" />
          )}
          <PhoneCallIcon weight="fill" className="relative size-5 text-white" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">Pairline</p>
          <p className="text-muted-foreground truncate text-xs">
            {STATE_TEXT[agent.state] ?? 'On call'} · {elapsed}
            {agents.length > 0 && ` · ${agents.join(', ')}`}
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
          <span className="size-1.5 animate-pulse rounded-full bg-emerald-500" /> live
        </span>
      </header>

      {/* Tabs */}
      <div className="border-border flex gap-1 border-b px-3" role="tablist">
        {(['live', 'transcript'] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={cn(
              'border-b-2 px-3 py-2.5 text-sm font-medium transition',
              tab === t
                ? 'text-foreground border-[#1fd5f9]'
                : 'text-muted-foreground border-transparent'
            )}
          >
            {t === 'live' ? 'Live activity' : 'Transcript'}
          </button>
        ))}
      </div>

      {/* Body */}
      <div className="relative min-h-0 flex-1">
        {tab === 'live' ? (
          <div className="h-full overflow-y-auto px-4 py-3">
            <div className="mx-auto max-w-2xl space-y-3">
              {approvals.map((a) => (
                <ApprovalCard key={a.id} approval={a} onDiff={openDiff} />
              ))}
              {latestStatus && (
                <div className="bg-muted/60 rounded-xl px-3 py-2 text-xs">
                  <span className="text-muted-foreground">{latestStatus.agent} · now: </span>
                  {latestStatus.detail}
                </div>
              )}
              {events.length === 0 ? (
                <div className="text-muted-foreground py-16 text-center text-sm">
                  <p>Waiting for your agents…</p>
                  <p className="mt-1 text-xs">
                    What they do shows up here as it happens. Ask Pairline anything meanwhile.
                  </p>
                </div>
              ) : (
                <ol className="divide-border divide-y" aria-label="Live activity">
                  {events.map((e) => (
                    <EventRow
                      key={e.seq}
                      event={e}
                      multiAgent={agents.length > 1}
                      onDiff={openDiff}
                    />
                  ))}
                </ol>
              )}
              <div ref={listEnd} />
            </div>
          </div>
        ) : (
          <AgentChatTranscript
            agentState={agent.state}
            messages={messages}
            className="mx-auto h-full max-w-2xl **:data-[slot=message-scroller-content]:p-4"
          />
        )}
      </div>

      {/* Controls */}
      <div className="border-border mx-auto w-full max-w-2xl border-t px-3 pt-2 pb-3">
        <AgentControlBar
          variant="livekit"
          controls={controls}
          isChatOpen={tab === 'transcript'}
          isConnected={session.isConnected}
          onDisconnect={session.end}
          onIsChatOpenChange={(open) => setTab(open ? 'transcript' : 'live')}
        />
      </div>

      {sheet && <DiffSheet title={sheet.title} diff={sheet.diff} onClose={() => setSheet(null)} />}
    </section>
  );
}
