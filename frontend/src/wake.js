// wake.js — "Hey Jarvis" on the laptop.
//
// The browser's Web Speech API listens for a short list of wake phrases while
// the Jarvis window is on screen; it is restarted after every result so it
// keeps listening quietly. On a match, `onWake` fires and the host decides
// what to do (usually: open the main microphone for a real turn).
//
// The downside is that each short burst of audio is sent to a Google service, but ONLY while sir
// has the Jarvis window open — same rule as the main mic. Available only in Chrome/Edge; the icon
// shows a dash on Firefox/Safari.

import { interruption } from "./echo.js";

const PHRASES = [
  "hey jarvis", "hi jarvis", "jarvis", "ok jarvis", "hey jervis", "jervis",
];

const SR = typeof window === "undefined" ? null
  : window.SpeechRecognition || window.webkitSpeechRecognition;

export const wakeSupported = !!SR;

/** `now()` says what he is doing; `onInterrupt("stop" | "over", words)` fires when sir talks over him. */
export function listenForWake({ onWake, onState, now, onInterrupt }) {
  if (!SR) { onState?.("unsupported"); return () => {}; }
  const rec = new SR();
  rec.continuous = true;
  rec.interimResults = true;
  rec.lang = "en-US";
  let stopped = false, pauseUntil = 0;
  let cut = -1;                                       // the phrase he was interrupted with, until it ends

  rec.onresult = (ev) => {
    const at = ev.results.length - 1, said = (ev.results[at][0].transcript || "").trim();
    if (cut === at) {                                 // the rest of what he was interrupted with
      if (ev.results[at].isFinal) { cut = -1; onInterrupt("over", said); }
      return;
    }
    const doing = now?.();
    if (doing && (doing.busy || doing.speaking)) {
      const kind = interruption(said, doing);
      if (kind === "stop") onInterrupt("stop", "");
      else if (kind === "over") {
        if (ev.results[at].isFinal) onInterrupt("over", said);
        else { cut = at; onInterrupt("hush", ""); }
      }
      if (kind) return;
    }
    if (Date.now() < pauseUntil) return;              // mic is doing a real turn
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const text = (ev.results[i][0].transcript || "").toLowerCase().trim();
      if (PHRASES.some((p) => text.endsWith(p) || text.includes(p + " "))) {
        pauseUntil = Date.now() + 10_000;             // avoid re-triggering while the mic is open
        onWake();
        return;
      }
    }
  };
  rec.onerror = (e) => { if (e.error === "not-allowed") onState?.("denied"); };
  rec.onend = () => { cut = -1; if (!stopped) try { rec.start(); } catch { /* already running */ } };

  try { rec.start(); onState?.("listening"); } catch { /* already running */ }
  return function stop() {
    stopped = true;
    try { rec.stop(); } catch { /* already stopped */ }
    onState?.("off");
  };
}


export function wakePause(ms = 10_000) {
  // state is kept inside listenForWake's closure; the simplest cross-closure
  // signal is a global that each closure can read.
  window.__jarvisWakePauseUntil = Date.now() + ms;
}
