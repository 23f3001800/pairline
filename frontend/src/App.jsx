import { useEffect, useState } from "react";

import { useSupportCall } from "./call/useSupportCall.js";
import { CallPanel } from "./components/CallPanel.jsx";
import { DemoGuide } from "./components/DemoGuide.jsx";
import { Transcript } from "./components/Transcript.jsx";

function useBackendHealth() {
  const [health, setHealth] = useState("checking");

  useEffect(() => {
    let cancelled = false;
    fetch("/health")
      .then((res) => (res.ok ? res.json() : Promise.reject(res.status)))
      .then((body) => !cancelled && setHealth(body.status === "ok" ? "ok" : "down"))
      .catch(() => !cancelled && setHealth("down"));
    return () => {
      cancelled = true;
    };
  }, []);

  return health;
}

const HEALTH_LABELS = { checking: "Checking service…", ok: "Service online", down: "Service offline" };

export default function App() {
  const health = useBackendHealth();
  const call = useSupportCall();

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            C
          </span>
          <div>
            <p className="brand-name">Chime Electronics</p>
            <p className="brand-sub">Voice support</p>
          </div>
        </div>
        <span className={`chip chip-${health}`}>
          <span className="chip-dot" aria-hidden="true" />
          {HEALTH_LABELS[health]}
        </span>
      </header>

      <main className="layout">
        <CallPanel call={call} />
        <Transcript segments={call.segments} live={call.status === "live"} />
        <DemoGuide />
      </main>

      <footer className="footer">
        LiveKit · Gemini speech-to-text · LangGraph · Amazon Polly (Sydney)
      </footer>
    </div>
  );
}
