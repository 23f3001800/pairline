import { useEffect, useState } from "react";

import { AGENT_STATE_LABELS, SPECIALISTS } from "../call/transcript.js";

function formatDuration(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const minutes = String(Math.floor(total / 60)).padStart(2, "0");
  const seconds = String(total % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function useElapsed(startedAt) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!startedAt) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [startedAt]);
  return startedAt ? now - startedAt : 0;
}

function headline(status, agentState) {
  if (status === "connecting") return "Connecting you…";
  if (status === "error") return "Call failed";
  if (status !== "live") return "Talk to Chime support";
  return AGENT_STATE_LABELS[agentState] ?? "Joining…";
}

export function CallPanel({ call }) {
  const { status, error, agentState, route, muted, startedAt, start, stop, toggleMute } = call;
  const elapsed = useElapsed(startedAt);
  const live = status === "live";
  const inCall = live || status === "connecting";
  const orbState = live ? agentState ?? "initializing" : status;

  return (
    <section className="panel call-panel" aria-labelledby="call-heading">
      <div className={`orb orb-${orbState}`} aria-hidden="true">
        <span className="orb-ring" />
        <span className="orb-ring orb-ring-2" />
        <span className="orb-core">
          <svg viewBox="0 0 24 24" width="34" height="34">
            <path
              fill="currentColor"
              d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12h-2Z"
            />
          </svg>
        </span>
      </div>

      <h2 id="call-heading" className="call-headline" aria-live="polite">
        {headline(status, agentState)}
      </h2>
      <p className="call-sub">
        {live ? (
          <>
            <span className="timer">{formatDuration(elapsed)}</span>
            {muted && <span className="tag tag-warn">Muted</span>}
          </>
        ) : (
          "Ask about an order, a refund or a device that isn't working."
        )}
      </p>

      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}

      <div className="controls">
        {!inCall ? (
          <button className="btn btn-call" onClick={start}>
            <PhoneIcon /> Call support
          </button>
        ) : (
          <>
            <button
              className={`btn btn-round ${muted ? "is-on" : ""}`}
              onClick={toggleMute}
              disabled={!live}
              aria-pressed={muted}
              title={muted ? "Unmute" : "Mute"}
            >
              {muted ? "Unmute" : "Mute"}
            </button>
            <button className="btn btn-hangup" onClick={stop}>
              <PhoneIcon /> Hang up
            </button>
          </>
        )}
      </div>

      <div className="routing" aria-label="Which specialist is handling the call">
        <p className="eyebrow">Routed by the LangGraph orchestrator</p>
        <ol className="routing-strip">
          {SPECIALISTS.map((s) => (
            <li
              key={s.id}
              className={`route ${route === s.id ? "route-active" : ""}`}
              aria-current={route === s.id ? "step" : undefined}
            >
              <span className="route-dot" />
              <span className="route-label">{s.label}</span>
              <span className="route-hint">{s.hint}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function PhoneIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path
        fill="currentColor"
        d="M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1L6.6 10.8Z"
      />
    </svg>
  );
}
