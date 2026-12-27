// Phone.jsx: Jarvis in a narrow window or a phone's browser. (The Android app has its own screens.)
import { useEffect, useRef, useState } from "react";
import Hologram from "./Hologram.jsx";
import Markdown from "./Markdown.jsx";
import { Transcript } from "./Transcript.jsx";
import { api } from "./api.js";
import { doing, hello } from "./words.js";
import { MicIcon, StopIcon, SendIcon, SoundIcon, MuteIcon, ChatIcon, KeysIcon, LaptopIcon, CloseIcon } from "./icons.jsx";

export default function Phone({
  state, level, micError, connected, toggleMic, sendText, stopVoice, clearChat, shape,
  messages, currentTool, muted, setMuted, caption, heard, busy,
}) {
  const [sheet, setSheet] = useState(false);
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const [laptop, setLaptop] = useState(null);
  const slot = useRef(null);
  const words = useRef(null);
  useEffect(() => { words.current?.scrollTo({ top: 1e6 }); }, [caption]);

  const shown = connected ? state : "offline";
  const tap = () => {
    if (!connected || busy) return;
    if (state === "speaking") { stopVoice(); return; }
    toggleMic();
  };
  const submit = (e) => {
    e.preventDefault();
    const t = text.trim();
    if (!t || busy || !connected) return;
    sendText(t); setText(""); setTyping(false);
  };
  const openLaptop = async () => {
    setLaptop("sending");
    try {
      const res = await api("/desktop/open", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      setLaptop(res.ok ? data.message || "Opened on your laptop." : data.error || "The laptop didn't answer.");
    } catch (err) { setLaptop(err.message); }
    setTimeout(() => setLaptop(null), 3500);
  };

  return (
    <div className="app small" data-state={shown}>
      <Hologram slot={slot} state={shown} level={level} shape={shape} onTap={tap} />
      <header className="top">
        <strong>Jarvis</strong>
        <span className="doing" role="status">{doing(shown, currentTool)}</span>
        <button className="ic" onClick={openLaptop} disabled={!connected || laptop === "sending"} aria-label="Open Jarvis on the laptop"><LaptopIcon /></button>
      </header>
      {laptop && laptop !== "sending" && <div className="toast" role="status">{laptop}</div>}
      <main className="middle">
        <div className="core"><div className="slot" ref={slot} /></div>
        <section className="now" ref={words}>
          <p className="you">{heard}</p>
          <div className="say">{caption ? <Markdown text={caption} /> : heard ? null : hello()}</div>
          {micError && <p className="oops">{micError}</p>}
        </section>
      </main>
      {typing ? (
        <form className="ask" onSubmit={submit}>
          <div className="row">
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Jarvis anything" aria-label="Message" enterKeyHint="send" />
            <button type="submit" className="ic go" disabled={!text.trim() || busy || !connected} aria-label="Send"><SendIcon /></button>
            <button type="button" className="ic" onClick={() => setTyping(false)} aria-label="Close the keyboard"><CloseIcon /></button>
          </div>
        </form>
      ) : (
        <nav className="dock">
          <button className="ic" onClick={() => setTyping(true)} aria-label="Type"><KeysIcon /></button>
          <button className="ic" onClick={() => setSheet(true)} aria-label="Conversation"><ChatIcon /></button>
          <button className="ic go" onClick={tap} disabled={!connected} aria-label={state === "listening" || state === "speaking" ? "Stop" : "Talk"}>
            {state === "listening" || state === "speaking" ? <StopIcon size={26} /> : <MicIcon size={26} />}</button>
          <button className="ic" aria-pressed={muted} onClick={() => setMuted((m) => !m)} aria-label={muted ? "Turn his voice on" : "Turn his voice off"}>{muted ? <MuteIcon /> : <SoundIcon />}</button>
        </nav>
      )}
      {sheet && (
        <div className="sheet-back" onClick={() => setSheet(false)}>
          <section className="sheet" onClick={(e) => e.stopPropagation()}>
            <header><strong>Conversation</strong>
              {messages.length > 0 && <button type="button" className="quiet" onClick={clearChat}>Clear</button>}
              <button type="button" className="ic" onClick={() => setSheet(false)} aria-label="Close"><CloseIcon /></button></header>
            <Transcript messages={messages} currentTool={currentTool} />
          </section>
        </div>
      )}
    </div>
  );
}
