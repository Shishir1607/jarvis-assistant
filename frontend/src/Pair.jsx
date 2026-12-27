// Pair.jsx — pairing a new device, from both ends.
//
// <PairScreen/>  what an unpaired device (a phone, a fresh browser) sees: enter
//                the 6-digit code shown on the laptop.
// <PairPhone/>   the panel on an already-paired device that issues that code.
//
// A code lives five minutes, works once, and dies after five wrong guesses.
import { useState } from "react";
import { api, pair } from "./api.js";

export function PairScreen({ onPaired }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e?.preventDefault();
    if (code.length !== 6) return;
    setBusy(true); setError(null);
    try { await pair(code); onPaired(); }
    catch (err) { setError(err.message); setCode(""); }
    finally { setBusy(false); }
  };

  return (
    <div className="pair-screen">
      <div className="pair-card">
        <div className="pair-brand">Jarvis</div>
        <h1>Connect this device</h1>
        <p>
          On your laptop, open Jarvis and choose <b>Connect phone</b>. Enter the
          six digits it shows.
        </p>
        <form onSubmit={submit}>
          <input
            className="pair-input"
            inputMode="numeric" autoComplete="one-time-code" maxLength={6}
            value={code} autoFocus placeholder="••••••"
            onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
          />
          <button type="submit" disabled={code.length !== 6 || busy}>
            {busy ? "Connecting…" : "Connect"}
          </button>
        </form>
        {error && <div className="pair-error">{error}</div>}
        <p className="pair-note">
          The code works once and expires after five minutes. Jarvis never asks
          for a password.
        </p>
      </div>
    </div>
  );
}

export function PairPhone({ onClose }) {
  const [code, setCode] = useState(null);
  const [error, setError] = useState(null);

  const issue = async () => {
    setError(null);
    try {
      const res = await api("/pair/new", { method: "POST" });
      setCode((await res.json()).code);
    } catch (err) { setError(err.message); }
  };

  const origin = window.location.origin;
  const local = /127\.0\.0\.1|localhost/.test(origin);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h2>Connect your phone</h2>
        {local ? (
          <p className="pair-warn">
            Open the <b>Jarvis app</b> on your phone while it is on the same Wi‑Fi,
            then enter the code below.
          </p>
        ) : (
          <p>Open the <b>Jarvis app</b> on your phone and enter the code below.</p>
        )}
        {code ? (
          <>
            <div className="pair-code">{code.slice(0, 3)} {code.slice(3)}</div>
            <p className="pair-note">Enter this on the phone. Valid once, for five minutes.</p>
          </>
        ) : (
          <button onClick={issue}>Show the code</button>
        )}
        {error && <div className="pair-error">{error}</div>}
        <button className="modal-close" onClick={onClose}>Close</button>
      </div>
    </div>
  );
}
