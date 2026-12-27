// Mini.jsx: the small Jarvis icon that stays on top while Jarvis works in a browser or
// another app. It shows what Jarvis is doing and takes a tap:
//   speaking -> stop talking     thinking -> stop the slow turn     idle -> start listening
// It talks to the main window over a BroadcastChannel, so it needs no token.
import { useEffect, useRef, useState } from "react";
import Hologram from "./Hologram.jsx";
import { doing } from "./words.js";
import "./App.css";

/** The last few words he has said: one line, moving with his voice. */
const tail = (t) => {
  let out = "";
  for (const w of t.replace(/[*_`#]/g, "").trim().split(/\s+/).reverse()) {
    if (out && out.length + w.length > 25) break;      // what fits the caption without "…"
    out = out ? `${w} ${out}` : w;
  }
  return out;
};

export default function Mini() {
  const [snap, setSnap] = useState({ state: "idle", tool: null });
  const ch = useRef(null);
  const slot = useRef(null);

  useEffect(() => {
    document.title = "Jarvis Mini";
    document.documentElement.classList.add("mini-page");
    const c = new BroadcastChannel("jarvis-mini");
    ch.current = c;
    c.onmessage = (e) => {
      if (e.data?.type !== "state") return;
      window.__jarvisState = e.data.state;      // read by Jarvis.exe: show the orb only when busy
      setSnap(e.data);
    };
    c.postMessage({ type: "hello" });
    return () => c.close();
  }, []);

  const tap = () => {
    const cmd = snap.state === "speaking" ? "stop"
      : snap.state === "thinking" ? "cancel"
      : snap.state === "idle" || snap.state === "listening" ? "mic" : null;
    if (cmd) ch.current?.postMessage({ type: "cmd", cmd });
  };

  // Between two sentences he is "idle" for a moment: keep the last words, never flash "Ready".
  const last = useRef("Thinking");
  if (snap.step) last.current = snap.step;
  else if (snap.state === "speaking" && snap.line) last.current = tail(snap.line);
  else if (snap.state !== "idle") last.current = doing(snap.state, snap.tool);
  return (
    <div className="mini" title="Click to stop him. Drag to move.">
      <div className="mini-orb">
        <Hologram slot={slot} state={snap.state} level={0} shape={snap.shape} onTap={tap} />
        <div className="mini-slot" ref={slot} />
      </div>
      <p className="mini-line"><span>{last.current}</span></p>
    </div>
  );
}
