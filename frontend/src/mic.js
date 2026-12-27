import { api } from "./api.js";

// mic.js — microphone capture for the Jarvis web UI.
//
// The microphone exists ONLY while this page is open. There is no background
// listener, no wake word, no always-on process: you click the mic, the browser
// asks permission, and closing the tab ends it. That is a deliberate design
// choice, not a limitation.
//
// WHY WAV IS ENCODED HERE RATHER THAN SENT AS webm/opus
// MediaRecorder gives webm/Opus, which the Python speech layer cannot read
// without ffmpeg. Requiring an ffmpeg install for a project whose whole premise
// is zero setup cost is the wrong trade, so raw PCM is captured through Web
// Audio and a WAV header written in the browser. No server dependency, and the
// same AudioContext drives the level meter.
//
// WHY NOT THE BROWSER'S OWN SpeechRecognition
// Chrome-only, ships your audio to Google from the page, and in some browsers
// it is a silent stub: you talk, nothing happens, no error. Server-side
// transcription works everywhere and shares one code path with the CLI.

const TARGET_RATE = 16000;   // what the speech layer expects
const SILENCE_MS = 900;      // quiet for this long ends the turn — tune here
const SILENCE_LEVEL = 0.012; // RMS below this counts as silence
const MIN_SPEECH_MS = 400;   // ignore a stray click or cough
const LEVEL_TICK_MS = 100;   // setInterval, NOT requestAnimationFrame: RAF is
                             // frozen in a backgrounded tab and the mic would
                             // appear to go deaf with no error.

let ctx = null, stream = null, source = null, processor = null, analyser = null;
let chunks = [], recording = false, levelTimer = null;
let sawSpeech = false, quietSince = null, startedAt = 0;
let deaf = false;            // true while Jarvis is speaking — see playBlob()

function floatTo16BitPCM(input) {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

function downsample(buffer, from, to) {
  if (to === from) return buffer;
  const ratio = from / to;
  const out = new Float32Array(Math.round(buffer.length / ratio));
  let o = 0, i = 0;
  while (o < out.length) {
    const next = Math.round((o + 1) * ratio);
    let sum = 0, n = 0;
    for (; i < next && i < buffer.length; i++) { sum += buffer[i]; n++; }
    out[o++] = n ? sum / n : 0;
  }
  return out;
}

function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buf);
  const w = (off, str) => { for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i)); };
  w(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  w(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);          // PCM
  view.setUint16(22, 1, true);          // mono
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  w(36, "data");
  view.setUint32(40, samples.length * 2, true);
  new Int16Array(buf, 44).set(samples);
  return new Blob([buf], { type: "audio/wav" });
}

/**
 * Begin listening. onLevel(0..1) drives the meter; onAutoStop() fires when the
 * speaker has been quiet long enough that the turn is over.
 */
export async function startListening({ onLevel, onAutoStop } = {}) {
  if (recording) return;
  stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  source = ctx.createMediaStreamSource(stream);
  analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  processor = ctx.createScriptProcessor(4096, 1, 1);

  chunks = [];
  recording = true;
  sawSpeech = false;
  quietSince = null;
  startedAt = Date.now();

  processor.onaudioprocess = (e) => {
    if (!recording || deaf) return;   // never record our own voice
    chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  };
  source.connect(analyser);
  analyser.connect(processor);
  processor.connect(ctx.destination);

  const data = new Float32Array(analyser.fftSize);
  levelTimer = setInterval(() => {
    if (!analyser) return;
    analyser.getFloatTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
    const rms = Math.sqrt(sum / data.length);
    if (onLevel) onLevel(deaf ? 0 : Math.min(1, rms * 8));
    if (deaf) return;

    const now = Date.now();
    if (rms > SILENCE_LEVEL) {
      sawSpeech = true;
      quietSince = null;
    } else if (sawSpeech && now - startedAt > MIN_SPEECH_MS) {
      if (quietSince === null) quietSince = now;
      else if (now - quietSince > SILENCE_MS && onAutoStop) onAutoStop();
    }
  }, LEVEL_TICK_MS);
}

/** Stop listening and return the recording as a WAV Blob (null if silent). */
export async function stopListening() {
  if (!recording) return null;
  recording = false;
  if (levelTimer) { clearInterval(levelTimer); levelTimer = null; }
  try { processor.disconnect(); analyser.disconnect(); source.disconnect(); } catch { /* already torn down */ }
  if (stream) stream.getTracks().forEach((t) => t.stop());   // releases the mic indicator
  const rate = ctx ? ctx.sampleRate : 48000;
  try { await ctx.close(); } catch { /* ignore */ }
  ctx = analyser = processor = source = stream = null;

  if (!sawSpeech || !chunks.length) return null;
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const merged = new Float32Array(total);
  let off = 0;
  for (const c of chunks) { merged.set(c, off); off += c.length; }
  chunks = [];
  return encodeWav(floatTo16BitPCM(downsample(merged, rate, TARGET_RATE)), TARGET_RATE);
}

export function isListening() { return recording; }

/** Send a recording for server-side transcription: { text, say }. `say` is Jarvis's own answer
 *  about the voice itself (learning it, or a stranger's). */
export async function transcribe(blob) {
  const form = new FormData();
  form.append("audio", blob, "speech.wav");
  const res = await api("/listen", { method: "POST", body: form });
  if (!res.ok) throw new Error(`transcription failed (${res.status})`);
  const data = await res.json();
  if (data.error) throw new Error(data.error);
  return { text: (data.text || "").trim(), say: data.say || "", stranger: !!data.stranger };
}

let current = null;

// The HUD pulses with Jarvis's actual voice, so playback is routed through an
// analyser. One context for the page; one source node per utterance.
let outCtx = null, outAnalyser = null;
const outData = new Float32Array(512);

function meter(audio) {
  try {
    outCtx = outCtx || new (window.AudioContext || window.webkitAudioContext)();
    if (outCtx.state === "suspended") outCtx.resume().catch(() => {});
    if (!outAnalyser) {
      outAnalyser = outCtx.createAnalyser();
      outAnalyser.fftSize = 512;
      outAnalyser.connect(outCtx.destination);
    }
    outCtx.createMediaElementSource(audio).connect(outAnalyser);
  } catch { /* no Web Audio: the sound still plays, the HUD just doesn't pulse */ }
}

/** RMS of what Jarvis is saying right now, roughly 0–0.3. */
export function outputLevel() {
  if (!outAnalyser || !current) return 0;
  outAnalyser.getFloatTimeDomainData(outData);
  let s = 0;
  for (let i = 0; i < outData.length; i++) s += outData[i] * outData[i];
  return Math.sqrt(s / outData.length);
}

// The microphone is deafened while Jarvis speaks (playBlob). Without that, an
// open mic hears Jarvis through the speakers and transcribes it back — the CLI
// version of this bug had Jarvis answering its own greeting.
export function stopSpeaking() {
  if (current) { try { current.pause(); } catch { /* ignore */ } current = null; }
  deaf = false;
}

// ── speaking as the reply streams ────────────────────────────────────────────
// Speech used to start only after the whole reply had arrived AND the whole of
// it had been synthesised: 5–10 s of silence after the text was on screen.
// Now the stream is cut into sentences as it arrives; each is synthesised as
// soon as it is complete (up to PREFETCH ahead) and played in order, so the
// first sentence is heard while the rest is still being written.
const PREFETCH = 3;
const POINT_PAUSE = 380;      // ms of silence before the next point of a list

import { createCutter } from "./speech.js";
import { createCodeFilter } from "./codefilter.js";

export function createSpeaker(onChange = () => {}) {
  const code = createCodeFilter();
  const cutter = createCutter();
  let queue = [], playing = false, open = false, gen = 0, spoken = 0;
  const report = () => onChange(open || playing || queue.length > 0);

  const fetchAudio = (text) => api("/speak", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
  }).then((r) => (r.ok && r.status !== 204 ? r.blob() : null)).catch(() => null);

  function enqueue(pieces) {
    for (const { text, pause } of pieces) {
      queue.push({ text, pause, audio: null });
      spoken++;
    }
    queue.slice(0, PREFETCH).forEach((q) => { q.audio = q.audio || fetchAudio(q.text); });
    if (pieces.length) pump();
  }

  async function pump() {
    if (playing) return;
    playing = true; report();
    const my = gen;
    while (queue.length && my === gen) {
      const next = queue[0];
      next.audio = next.audio || fetchAudio(next.text);
      const blob = await next.audio;
      if (my !== gen) break;
      queue.shift();
      queue.slice(0, PREFETCH).forEach((q) => { q.audio = q.audio || fetchAudio(q.text); });
      if (blob && next.pause) await new Promise((ok) => setTimeout(ok, POINT_PAUSE));
      if (my !== gen) break;
      if (blob) await playBlob(blob, () => my !== gen);
    }
    playing = false;
    if (my === gen) report();
  }

  return {
    /** Start a reply that will arrive in pieces. */
    begin() { code.reset(); open = true; report(); },
    /** More of the reply. */
    feed(text) { enqueue(cutter.push(code.push(text))); },
    /** The reply is complete; `then` runs once the last sentence has been spoken
     *  (used to re-open the mic when Jarvis asks a question back). */
    end(then) {
      enqueue(cutter.push(code.push("", true), true));
      // A reply that was only code: say where it is instead of staying silent.
      if (code.sawCode && spoken === 0) enqueue([{ text: "Here's the code, sir. It's on your screen." }]);
      open = false; report();
      if (!then) return;
      const my = gen;
      const check = setInterval(() => {
        if (my !== gen) { clearInterval(check); return; }
        if (!playing && !queue.length && !open) { clearInterval(check); then(); }
      }, 120);
    },
    /** Say a whole piece of text (the brief, a reminder). */
    say(text) { this.begin(); this.feed(text); this.end(); },
    stop() {
      code.reset(); gen++; queue = []; cutter.reset(); open = false; playing = false; spoken = 0;
      stopSpeaking(); report();
    },
  };
}

async function playBlob(blob, cancelled) {
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  meter(audio);
  current = audio;
  deaf = true;
  try {
    await audio.play();
    await new Promise((done) => {
      audio.onended = done; audio.onerror = done; audio.onpause = done;
      const t = setInterval(() => { if (cancelled()) { clearInterval(t); audio.pause(); } }, 100);
      audio.addEventListener("ended", () => clearInterval(t));
      audio.addEventListener("pause", () => clearInterval(t));
    });
  } catch { /* autoplay refused or decode error: skip this sentence */ }
  finally {
    URL.revokeObjectURL(url);
    if (current === audio) current = null;
    setTimeout(() => { if (!current) deaf = false; }, 350);
  }
}

export function isSpeaking() { return current !== null; }
