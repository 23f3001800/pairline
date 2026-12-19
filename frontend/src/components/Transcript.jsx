import { useEffect, useRef } from "react";

const SUGGESTIONS = [
  "Where is my order? It's A1001, maya@example.com",
  "My smart speaker won't connect to Wi-Fi",
  "I'd like a refund for order A1003",
  "Can I speak to a person?",
];

export function Transcript({ segments, live }) {
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [segments]);

  return (
    <section className="panel transcript-panel" aria-labelledby="transcript-heading">
      <header className="panel-header">
        <h2 id="transcript-heading">Conversation</h2>
        {live && <span className="tag tag-live">Live captions</span>}
      </header>

      {segments.length === 0 ? (
        <div className="empty">
          <p className="empty-title">Nothing said yet</p>
          <p className="empty-text">Start a call and try saying:</p>
          <ul className="suggestions">
            {SUGGESTIONS.map((s) => (
              <li key={s}>“{s}”</li>
            ))}
          </ul>
        </div>
      ) : (
        <ol className="messages" aria-live="polite">
          {segments.map((line) =>
            line.role === "system" ? (
              <li key={line.id} className="handoff">
                <span>{line.text}</span>
              </li>
            ) : (
              <li key={line.id} className={`bubble-row from-${line.role}`}>
                <span className="who">{line.role === "agent" ? "Chime" : "You"}</span>
                <p className={`bubble ${line.final ? "" : "is-partial"}`}>{line.text}</p>
              </li>
            ),
          )}
          <li ref={endRef} aria-hidden="true" />
        </ol>
      )}
    </section>
  );
}
