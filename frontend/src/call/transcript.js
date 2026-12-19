// Live captions from LiveKit's "lk.transcription" text streams.
//
// Each caption segment has an id (`lk.segment_id`). The agent's speech arrives
// as one stream per segment, in pieces; the caller's speech arrives as a new
// stream per update, each carrying the latest full text. Storing "latest text
// per segment id" handles both.

export const TRANSCRIPTION_TOPIC = "lk.transcription";
export const SEGMENT_ID = "lk.segment_id";
export const FINAL = "lk.transcription_final";

/** Insert or replace one segment, keeping first-seen order. */
export function upsertSegment(segments, { id, role, text, final }) {
  const index = segments.findIndex((s) => s.id === id);
  const next = { id, role, text: text.trim(), final: Boolean(final) };
  if (index === -1) return next.text ? [...segments, next] : segments;
  const copy = segments.slice();
  copy[index] = next;
  return copy;
}

// The specialists the LangGraph router can pick (backend/app/agents/orchestrator.py).
export const SPECIALISTS = [
  { id: "front_desk", label: "Front desk", hint: "Greeting, policies, FAQs" },
  { id: "orders", label: "Orders", hint: "Status, delivery, tracking" },
  { id: "billing", label: "Billing", hint: "Refunds, returns, charges" },
  { id: "tech_support", label: "Tech support", hint: "Pairing, Wi-Fi, no signal" },
];

export const SPECIALIST_LABELS = Object.fromEntries(SPECIALISTS.map((s) => [s.id, s.label]));

export const AGENT_STATE_LABELS = {
  initializing: "Connecting…",
  listening: "Listening",
  thinking: "Thinking…",
  speaking: "Speaking",
};
