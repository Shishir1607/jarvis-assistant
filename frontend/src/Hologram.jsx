// Hologram.jsx: draws Jarvis on a canvas behind the page, centred on the element `slot`. "check for
// overlaps").
import { useEffect, useRef, useState } from "react";
import { createHologram } from "./hologram.js";
import { outputLevel } from "./mic.js";

export default function Hologram({ slot, state = "idle", level = 0, shape = "home", onTap, className = "" }) {
  const canvas = useRef(null);
  const live = useRef({});
  const [failed, setFailed] = useState(false);
  const [round, setRound] = useState(0);
  live.current = { state, level, shape, onTap };

  useEffect(() => {
    const cv = canvas.current;
    const read = () => {
      const { state: st, level: lv, shape: sh, onTap: tap } = live.current;
      const c = cv.getBoundingClientRect(), s = (slot?.current || cv).getBoundingClientRect();
      return {
        state: st, shape: sh, onTap: tap,
        level: st === "speaking" ? outputLevel() * 5 : lv * 5,
        x: ((s.left + s.width / 2 - c.left) / (c.width || 1)) * 2 - 1,
        y: 1 - ((s.top + s.height / 2 - c.top) / (c.height || 1)) * 2,
        // his outer rings swing out to 1.25 times this radius
        size: Math.max(0.05, 0.8 * Math.min(s.width, s.height) / (c.height || 1)),
      };
    };
    const h = createHologram(cv, read);
    if (!h) { setFailed(true); return undefined; }
    // The graphics driver can take the canvas away (sleep, driver update): start again.
    const lost = (e) => { e.preventDefault(); h.stop(); };
    const back = () => setRound((n) => n + 1);
    cv.addEventListener("webglcontextlost", lost);
    cv.addEventListener("webglcontextrestored", back);
    return () => {
      h.stop();
      cv.removeEventListener("webglcontextlost", lost);
      cv.removeEventListener("webglcontextrestored", back);
    };
  }, [slot, round]);

  return failed
    ? <div className={`holo-plain ${className}`} data-state={state} />
    : <canvas ref={canvas} className={`holo ${className}`} aria-hidden="true" />;
}
