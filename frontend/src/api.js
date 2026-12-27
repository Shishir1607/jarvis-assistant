// api.js — every request to Jarvis goes through here, so none can forget the token.
//
// The server refuses anything without it (it used to accept requests from any
// website, which let a malicious page read Jarvis's replies). The token arrives
// one of two ways:
//   - the desktop launcher opens the app with #token=... in the URL FRAGMENT,
//     which browsers never send to a server, so it stays out of request logs;
//   - a phone pairs with a 6-digit code and is handed the token once.
// Either way it is kept in localStorage and the fragment is wiped from the URL.

const KEY = "jarvis_token";

// Same origin in the built app. Vite's dev server (5173) proxies nothing, so in
// development the API is the backend on 8000.
const ORIGIN = window.location.port === "5173" ? "127.0.0.1:8000" : window.location.host;
const HTTP = `${window.location.protocol}//${ORIGIN}`;
const WS = `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${ORIGIN}`;

function readFragmentToken() {
  const m = window.location.hash.match(/token=([A-Za-z0-9_-]+)/);
  if (!m) return null;
  try { localStorage.setItem(KEY, m[1]); } catch { /* private mode: in-memory only */ }
  // Remove it from the address bar and from history.
  history.replaceState(null, "", window.location.pathname + window.location.search);
  return m[1];
}

let memoryToken = readFragmentToken();

export function getToken() {
  if (memoryToken) return memoryToken;
  try { memoryToken = localStorage.getItem(KEY); } catch { /* ignore */ }
  return memoryToken;
}

export function setToken(t) {
  memoryToken = t;
  try { localStorage.setItem(KEY, t); } catch { /* ignore */ }
}

export function forgetToken() {
  memoryToken = null;
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
}

// Fired when the server rejects the token, so the app can show pairing again
// rather than failing every request silently.
const listeners = new Set();
export function onUnauthorised(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function unauthorised() { forgetToken(); listeners.forEach((fn) => fn()); }

export async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}), "x-jarvis-token": getToken() || "" };
  const res = await fetch(`${HTTP}/api${path}`, { ...opts, headers });
  if (res.status === 401) {
    unauthorised();
    throw new Error("This device is not paired with Jarvis.");
  }
  return res;
}

export async function apiJson(path, opts) {
  const res = await api(path, opts);
  return res.json();
}

export function socketUrl(path = "/ws/chat") {
  // Browsers cannot set headers on a WebSocket, so the token rides the query.
  return `${WS}${path}?token=${encodeURIComponent(getToken() || "")}`;
}

/** Exchange a 6-digit pairing code for the token. No token needed for this. */
export async function pair(code) {
  const res = await fetch(`${HTTP}/api/pair`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: String(code).trim() }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.token) throw new Error(data.error || "Pairing failed.");
  setToken(data.token);
  return true;
}
