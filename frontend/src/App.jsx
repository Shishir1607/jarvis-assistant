import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import Hologram from "./Hologram.jsx";
import Markdown from "./Markdown.jsx";
import Phone from "./Phone.jsx";
import { Transcript } from "./Transcript.jsx";
import { PairScreen, PairPhone } from "./Pair.jsx";
import { api, apiJson, socketUrl, getToken, onUnauthorised, unauthorised } from "./api.js";
import {
  startListening, stopListening, transcribe,
  createSpeaker,
} from "./mic.js";
import { listenForWake, wakePause, wakeSupported } from "./wake.js";
import { topicOf } from "./topics.js";
import { followUps } from "./followups.js";
import { doing, hello, isLong, STARTERS } from "./words.js";
import { MicIcon, StopIcon, SendIcon, SoundIcon, MuteIcon, FileIcon } from "./icons.jsx";
import "./App.css";

const PHONE_QUERY = "(max-width: 760px)";
function usePhone() {
  const [phone, setPhone] = useState(() => window.matchMedia(PHONE_QUERY).matches);
  useEffect(() => {
    const mq = window.matchMedia(PHONE_QUERY);
    const on = () => setPhone(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return phone;
}

function Jarvis() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [currentTool, setCurrentTool] = useState(null);
  const [step, setStep] = useState("");      // what he is doing in an app right now (tools/pilot.py)
  const [muted, setMuted] = useState(() => localStorage.getItem("jarvis_muted") === "1");
  const [wakeOn, setWakeOn] = useState(() => localStorage.getItem("jarvis_wake") === "1");
  const [listening, setListening] = useState(false);
  const [level, setLevel] = useState(0);
  const [micError, setMicError] = useState(null);
  const [speaking, setSpeaking] = useState(false);
  const [showPair, setShowPair] = useState(false);
  const [caption, setCaption] = useState("");
  const [heard, setHeard] = useState("");
  const phone = usePhone();
  const [strip, setStrip] = useState(null);         // the WLED light strip: { in_range, on }
  useEffect(() => {
    const check = () => { if (!document.hidden) apiJson("/wled").then(setStrip).catch(() => setStrip(null)); };
    check();
    const id = setInterval(check, 15000);
    return () => clearInterval(id);
  }, []);

  const [tools, setTools] = useState([]);           // what this turn has used, for the hologram
  const [view, setView] = useState(null);
  const slot = useRef(null);
  const box = useRef(null);
  useEffect(() => {                                 // grows with the text, and back again once sent
    const b = box.current;
    if (!b) return;
    b.style.height = "auto";
    if (input) b.style.height = `${Math.min(120, b.scrollHeight)}px`;
  }, [input]);

  const wsRef = useRef(null);
  const streamingRef = useRef("");
  const mutedRef = useRef(muted);
  const listeningRef = useRef(false);
  const speakerRef = useRef(null);
  if (!speakerRef.current) speakerRef.current = createSpeaker(setSpeaking);
  const ownTurnRef = useRef(false);

  useEffect(() => {
    mutedRef.current = muted;
    localStorage.setItem("jarvis_muted", muted ? "1" : "0");
    if (muted) speakerRef.current.stop();
  }, [muted]);

  const say = useCallback((text) => {
    if (mutedRef.current || !text) return;
    speakerRef.current.say(text);
  }, []);

  const attachmentsRef = useRef([]);
  const [attachments, setAttachments] = useState([]);
  const sendText = useCallback((text) => {
    if (!text || wsRef.current?.readyState !== WebSocket.OPEN) return;
    speakerRef.current.stop();
    ownTurnRef.current = true;
    if (!mutedRef.current) speakerRef.current.begin();
    const prefix = attachmentsRef.current.length
      ? attachmentsRef.current.map((a) => `[Attached ${a.name}]\n${a.text}\n`).join("\n") + "\n"
      : "";
    attachmentsRef.current = []; setAttachments([]);
    const message = prefix + text;
    setMessages((p) => [...p, { role: "user", content: text }, { role: "assistant", content: "" }]);
    setHeard(text); setCaption(""); setTools([]); setView((v) => (v === "talk" ? null : v));
    streamingRef.current = "";
    setBusy(true);
    wsRef.current.send(JSON.stringify({ message }));
  }, []);

  const addFile = useCallback(async (file) => {
    if (!file) return;
    const chip = { name: file.name || `pasted-${Date.now()}`, text: "Reading…" };
    attachmentsRef.current = [...attachmentsRef.current, chip];
    setAttachments([...attachmentsRef.current]);
    try {
      const form = new FormData(); form.append("audio", file, chip.name);
      const res = await api("/attach", { method: "POST", body: form });
      const data = await res.json();
      chip.text = (data.text || data.error || "").slice(0, 4000);
    } catch (err) {
      chip.text = `(couldn't read: ${err.message})`;
    }
    setAttachments([...attachmentsRef.current]);
  }, []);
  const removeAttachment = useCallback((i) => {
    attachmentsRef.current = attachmentsRef.current.filter((_, j) => j !== i);
    setAttachments([...attachmentsRef.current]);
  }, []);
  useEffect(() => {
    const onPaste = (e) => {
      const items = [...(e.clipboardData?.items || [])];
      for (const it of items) {
        if (it.kind === "file") { addFile(it.getAsFile()); e.preventDefault(); }
      }
    };
    const onDrop = (e) => {
      e.preventDefault();
      for (const f of e.dataTransfer?.files || []) addFile(f);
      setDraggingFile(false);
    };
    const onDrag = (e) => { if (e.dataTransfer?.types?.includes?.("Files")) { e.preventDefault(); setDraggingFile(true); } };
    const onDragLeave = (e) => { if (e.relatedTarget === null) setDraggingFile(false); };
    window.addEventListener("paste", onPaste);
    window.addEventListener("drop", onDrop);
    window.addEventListener("dragover", onDrag);
    window.addEventListener("dragleave", onDragLeave);
    return () => {
      window.removeEventListener("paste", onPaste);
      window.removeEventListener("drop", onDrop);
      window.removeEventListener("dragover", onDrag);
      window.removeEventListener("dragleave", onDragLeave);
    };
  }, [addFile]);
  const [draggingFile, setDraggingFile] = useState(false);

  const finishTurn = useCallback(async () => {
    if (!listeningRef.current) return;
    listeningRef.current = false;
    setListening(false); setLevel(0);
    try {
      const blob = await stopListening();
      if (!blob) return;
      const { text, say: about, stranger } = await transcribe(blob);
      if (stranger) setMicError("That didn't sound like you, sir. Type “forget my voice” if I am wrong.");
      else if (about) { setCaption(about); say(about); }
      else if (text) sendText(text);
      else { setMicError("I didn't catch that, sir."); say("Sorry, I didn't catch that, sir."); }
    } catch (err) {
      setMicError(String(err.message || err));
    }
  }, [sendText, say]);

  const toggleMic = useCallback(async () => {
    setMicError(null);
    if (listeningRef.current) { await finishTurn(); return; }
    try {
      await startListening({ onLevel: setLevel, onAutoStop: finishTurn });
      listeningRef.current = true; setListening(true);
    } catch (err) {
      setMicError(err?.name === "NotAllowedError"
        ? "Microphone permission refused — allow it in the address bar."
        : `Microphone unavailable: ${err.message || err}`);
    }
  }, [finishTurn]);

  const toggleMicIfIdle = useCallback(() => {
    if (listeningRef.current || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    wakePause();
    toggleMic();
  }, [toggleMic]);

  // Talking over him while "Hey Jarvis" is on: "stop" ends it, a new request replaces it.
  const doingRef = useRef({});
  doingRef.current = { busy, speaking, caption };
  const onInterrupt = useCallback((kind, words) => {
    if (listeningRef.current) return;
    speakerRef.current.stop();
    if (kind === "stop" && doingRef.current.busy && wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ cancel: true }));
    }
    if (kind === "over" && words && !doingRef.current.busy) sendText(words);
  }, [sendText]);

  useEffect(() => {
    localStorage.setItem("jarvis_wake", wakeOn ? "1" : "0");
    if (!wakeOn) return;
    const stop = listenForWake({ onWake: () => toggleMicIfIdle(), now: () => doingRef.current, onInterrupt });
    return stop;
  }, [wakeOn, toggleMicIfIdle, onInterrupt]);

  useEffect(() => {
    apiJson("/history").then(setMessages).catch(() => {});
    apiJson("/brief").then((b) => {
      if (!b?.screen) return;
      setMessages((p) => [...p, { role: "brief", content: b.screen }]);
      setCaption(b.spoken || b.screen.split("\n")[0]);
      if (b.spoken) say(b.spoken);
    }).catch(() => {});

    let ws, retry, delay = 1000, closed = false, opened = false;
    const connect = () => {
      clearTimeout(retry);
      ws = new WebSocket(socketUrl());
      wsRef.current = ws;
      ws.onopen = () => {
        setConnected(true); delay = 1000;
        if (opened) {
          apiJson("/history").then((h) => setMessages((p) => [...h, ...p.filter((m) => m.role === "brief")]))
            .catch(() => {});
        }
        opened = true;
      };
      ws.onclose = (e) => {
        setConnected(false); setBusy(false); setCurrentTool(null); setStep("");
        if (closed) return;
        if (e.code === 4401) { unauthorised(); return; }
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 10000);
      };
      ws.onmessage = onMessage;
    };
    const wake = () => {
      if (document.visibilityState !== "visible" || closed) return;
      if (ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        delay = 1000; connect();
      }
    };
    const onMessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.type === "user") {
        ownTurnRef.current = false;
        streamingRef.current = "";
        setMessages((p) => [...p, { role: "user", content: msg.text }, { role: "assistant", content: "" }]);
        setHeard(msg.text); setCaption(""); setTools([]); setBusy(true);
      }
      else if (msg.type === "cancelled") {
        // Sir stopped a slow turn from the icon: drop the half-answer and go quiet.
        setBusy(false); setCurrentTool(null);
        speakerRef.current.stop();
        setMessages((p) => {
          const n = [...p];
          if (n.length && n[n.length - 1].role === "assistant") n[n.length - 1] = { role: "assistant", content: "Stopped, sir." };
          return n;
        });
        setCaption("Stopped, sir.");
      }
      else if (msg.type === "tool") { setCurrentTool(msg.tool); setTools((t) => [...t, msg.tool]); }
      else if (msg.type === "pilot") setStep(msg.text || "");
      else if (msg.type === "card") {
        setMessages((p) => {
          const n = [...p];
          const at = Math.max(0, n.length - 1);
          n.splice(at, 0, { role: "card", card: msg.card });
          return n;
        });
      }
      else if (msg.type === "token") {
        streamingRef.current += msg.text;
        const text = streamingRef.current;
        setMessages((p) => { const n = [...p]; n[n.length - 1] = { role: "assistant", content: text }; return n; });
        setCaption(text);
        if (ownTurnRef.current && !mutedRef.current) speakerRef.current.feed(msg.text);
      } else if (msg.type === "done") {
        setBusy(false); setCurrentTool(null);
        if (ownTurnRef.current && msg.speak !== false) {
          const nextStep = msg.listen && !mutedRef.current ? () => toggleMicIfIdle() : undefined;
          speakerRef.current.end(nextStep);
        }
      } else if (msg.type === "error") {
        setMessages((p) => { const n = [...p]; n[n.length - 1] = { role: "assistant", content: msg.message }; return n; });
        setCaption(msg.message);
        setBusy(false); setCurrentTool(null);
        speakerRef.current.stop();
      } else if (msg.type === "reminder") {
        setMessages((p) => [...p, { role: "reminder", content: msg.text }]);
        setCaption(`Reminder, sir. ${msg.text}`); setHeard("");
        say(`Reminder, sir. ${msg.text}`);
      } else if (msg.type === "note") {
        setMessages((p) => [...p, { role: "assistant", content: msg.text }]);
        setCaption(msg.text);
        say(`Your research is ready, sir: ${msg.title.replace(/^Research:\s*/, "")}.`);
      }
    };
    connect();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    return () => {
      closed = true;
      clearTimeout(retry);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
      ws.close();
      if (listeningRef.current) stopListening().catch(() => {});
      speakerRef.current.stop();
    };
  }, [say, toggleMicIfIdle]);

  const stopVoice = useCallback(() => speakerRef.current.stop(), []);
  const cancelTurn = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(JSON.stringify({ cancel: true }));
  }, []);

  const clearChat = useCallback(async () => {
    speakerRef.current.stop();
    try { await api("/history/clear", { method: "POST" }); } catch { /* ignore */ }
    setMessages([]); setCaption(""); setHeard("");
  }, []);

  const send = () => { const t = input.trim(); if (t && !busy) { sendText(t); setInput(""); } };
  const onKeyDown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };

  const state = listening ? "listening" : busy ? "thinking" : speaking ? "speaking" : "idle";
  const liveState = connected ? state : "offline";
  useEffect(() => {                                 // the light strip shows what he is doing (tools/wled.py)
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(JSON.stringify({ mood: liveState }));
  }, [liveState]);

  // The light becomes what he is talking about, and himself again a few seconds after.
  const topic = useMemo(() => topicOf(heard, caption, tools), [heard, caption, tools]);
  const [shape, setShape] = useState("home");
  useEffect(() => {
    if (topic === "home") { setShape("home"); return undefined; }
    if (busy || speaking) { setShape(topic); return undefined; }
    const id = setTimeout(() => setShape("home"), 6000);
    return () => clearTimeout(id);
  }, [topic, busy, speaking]);

  // The small always-on-top Jarvis icon (Mini.jsx, opened by the server when Jarvis
  // goes to a browser or an app) mirrors this window and sends taps back to it.
  const miniRef = useRef(null);
  const actionsRef = useRef({});
  actionsRef.current = { stopVoice, cancelTurn, toggleMic };
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return undefined;
    const ch = new BroadcastChannel("jarvis-mini");
    miniRef.current = ch;
    ch.onmessage = (e) => {
      const m = e.data || {};
      if (m.type === "hello") ch.postMessage(miniRef.snapshot || { type: "state", state: "idle" });
      if (m.type !== "cmd") return;
      const a = actionsRef.current;
      if (m.cmd === "stop") a.stopVoice();
      else if (m.cmd === "cancel") a.cancelTurn();
      else if (m.cmd === "mic") a.toggleMic();
    };
    return () => { ch.close(); miniRef.current = null; };
  }, []);
  useEffect(() => {
    // A job in an app counts as busy whoever asked for it, the phone too.
    const snap = { type: "state", state: step ? "thinking" : liveState, tool: currentTool || null, step,
                   line: state === "speaking" ? caption.slice(0, 160) : "", shape };
    miniRef.snapshot = snap;
    miniRef.current?.postMessage(snap);
  }, [liveState, currentTool, caption, shape, state, step]);

  if (phone) {
    return (
      <Phone state={state} level={level} micError={micError} connected={connected}
             toggleMic={toggleMic} sendText={sendText} stopVoice={stopVoice}
             clearChat={clearChat}
             messages={messages} currentTool={currentTool} busy={busy}
             muted={muted} setMuted={setMuted} caption={caption} heard={heard} shape={shape} />
    );
  }

  const hasCard = messages[messages.length - 2]?.role === "card";
  const reading = view ? view === "read" : isLong(caption) || hasCard;
  const offers = !connected || busy || listening ? []
    : heard ? followUps(heard, caption, tools) : STARTERS;    // starters only when he has just opened
  const tap = !connected ? undefined : busy ? cancelTurn : speaking ? stopVoice : toggleMic;
  const hint = micError || (!connected ? "Reconnecting"
    : busy ? "Click him to stop" : speaking ? "Click him to interrupt"
    : listening ? "Click him when you’re done" : "Click him to talk");

  return (
    <div className="app" data-view={reading ? "read" : "talk"} data-state={liveState}>
      <Hologram slot={slot} state={liveState} level={level} shape={shape} onTap={tap} />

      <header className="top">
        <strong>Jarvis</strong>
        <span className="doing" role="status">{step || doing(liveState, currentTool)}</span>
        <nav>
          {strip && (
            <button className="quiet" disabled={!connected || busy || !strip.in_range}
                    onClick={() => sendText(strip.on ? "Turn the lights off" : "Turn the lights on")}
                    title={strip.in_range ? `Click to turn the lights ${strip.on ? "off" : "on"}`
                      : "The light strip isn’t answering on this Wi-Fi"}>
              WLED {!strip.in_range ? "not in range" : strip.on ? "on" : "off"}
            </button>
          )}
          {messages.length > 0 && (
            <button className="quiet" onClick={() => setView(reading ? "talk" : "read")}>
              {reading ? "Hide conversation" : "Conversation"}
            </button>
          )}
          {wakeSupported && (
            <button className="quiet" aria-pressed={wakeOn} onClick={() => setWakeOn((v) => !v)}
                    title={wakeOn ? "He is waiting to hear “Hey Jarvis”" : "Let “Hey Jarvis” open the microphone"}>
              “Hey Jarvis” {wakeOn ? "on" : "off"}
            </button>
          )}
          <button className="quiet" onClick={() => setShowPair(true)}>Connect phone</button>
          {reading && messages.length > 0 && !busy && (
            <button className="quiet" onClick={clearChat}
                    title="Clears this view. Your history is kept.">Clear</button>
          )}
        </nav>
      </header>

      {showPair && <PairPhone onClose={() => setShowPair(false)} />}

      <main className="middle">
        <div className="core"><div className="slot" ref={slot} /><p className="hint">{hint}</p></div>
        {reading ? (
          <section className="stream" aria-label="Conversation">
            <Transcript messages={messages} currentTool={currentTool} />
          </section>
        ) : (
          <section className="now">
            <p className="you">{heard}</p>
            <div className="say" aria-live="polite">
              {caption ? <Markdown text={caption} /> : busy ? null : heard ? null : hello()}
            </div>
          </section>
        )}
      </main>

      <footer className="ask">
        {offers.length > 0 && !input && (
          <div className="starts">
            {offers.map((q) => <button key={q} type="button" onClick={() => sendText(q)}>{q}</button>)}
          </div>
        )}
        {attachments.length > 0 && (
          <div className="files">
            {attachments.map((a, i) => (
              <span key={i} title={a.text.slice(0, 300)}>
                <FileIcon size={16} /><em>{a.name}</em>
                <button onClick={() => removeAttachment(i)} aria-label={`Remove ${a.name}`}>×</button>
              </span>
            ))}
          </div>
        )}
        <div className="row">
          <textarea
            value={input}
            ref={box}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={listening ? "Listening, sir" : connected ? "Ask Jarvis anything" : "Reconnecting"}
            aria-label="Message"
            disabled={!connected || busy || listening}
            rows={1}
          />
          <button className="ic" onClick={() => setMuted((m) => !m)} aria-pressed={muted}
                  aria-label={muted ? "Turn his voice on" : "Turn his voice off"} title={muted ? "His voice is off" : "His voice is on"}>
            {muted ? <MuteIcon /> : <SoundIcon />}
          </button>
          {input.trim() ? (
            <button className="ic go" onClick={send} disabled={!connected || busy} aria-label="Send"><SendIcon /></button>
          ) : (
            <button className="ic go" onClick={tap} disabled={!connected}
                    aria-label={busy || speaking || listening ? "Stop" : "Talk"}>
              {busy || speaking || listening ? <StopIcon /> : <MicIcon />}
            </button>
          )}
        </div>
      </footer>

      {draggingFile && <div className="drop">Drop the file and I’ll read it</div>}
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(() => Boolean(getToken()));
  useEffect(() => onUnauthorised(() => setAuthed(false)), []);
  if (!authed) return <PairScreen onPaired={() => setAuthed(true)} />;
  return <Jarvis />;
}
