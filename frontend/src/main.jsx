import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import Mini from './Mini.jsx'

// "#mini" is the small always-on-top Jarvis icon; it needs no token or server link.
const mini = window.location.hash.startsWith('#mini')

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {mini ? <Mini /> : <App />}
  </StrictMode>,
)

// The browser-install approach was replaced by a native Android app. Phones
// that visited the site may still hold its service worker, so remove it.
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.getRegistrations()
    .then((regs) => regs.forEach((r) => r.unregister())).catch(() => {});
}
