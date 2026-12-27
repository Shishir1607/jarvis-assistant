// "battery efficient"). Both animations used to redraw 60 times a second all day, even with nothing
// happening. busy (listening, thinking, speaking) 60 a second waiting 30 a second, steady left
// alone still 30 a second: he is never seen standing still. "after a few seconds, the app becomes
// static". Only on battery, untouched for 10 minutes, does he glide to a stop.) minimised nothing
// is drawn
let onBattery = false;
if (typeof navigator !== "undefined" && navigator.getBattery) {
  navigator.getBattery().then((b) => {
    const f = () => { onBattery = !b.charging; };
    f(); b.addEventListener("chargingchange", f);
  }).catch(() => {});
}

/** The sharpest the graphics are drawn: full on mains, plain pixels on battery. */
export const pixelRatio = () => (onBattery ? 1 : 1.5);

/** Frames a second for this moment. "it is moving 1 frame per second"). */
export function frameRate({ busy, hidden, resting }) {
  if (hidden) return 0;
  if (busy) return 60;
  return resting ? 0 : 30;
}

/** How long he keeps moving with nothing happening. Being behind another program does not count:
 *  sir can often still see him there, and a window he cannot see is "hidden" and costs nothing. */
export const restAfter = ({ battery }) => (battery ? 600000 : Infinity);

/** Call draw(now, pace) at the right rate; pace (1 to 0) is how fast he should move, eased so
 *  that stopping and starting are never sudden. isBusy() is asked every time. */
export function animate(draw, isBusy) {
  let raf = 0, timer = 0, dead = false, active = performance.now(), pace = 1, last = active;
  const next = () => {
    if (dead) return;
    const now = performance.now(), busy = isBusy();
    if (busy) active = now;
    const rest = !busy && now - active > restAfter({ battery: onBattery });
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    pace += ((rest ? 0 : 1) - pace) * Math.min(1, dt * (rest ? 1.6 : 5));
    const fps = frameRate({ busy, hidden: document.hidden, resting: rest && pace < 0.02 });
    clearTimeout(timer); cancelAnimationFrame(raf);
    if (!fps) timer = setTimeout(next, 250);          // look again, but draw nothing
    else if (fps >= 60) raf = requestAnimationFrame(run);
    else timer = setTimeout(() => { raf = requestAnimationFrame(run); }, 20);   // every second frame
  };
  const run = (now) => { if (!dead) { draw(now, pace); next(); } };
  const wake = () => { active = performance.now(); if (!document.hidden) next(); };
  const events = ["pointerdown", "pointermove", "keydown", "focus"];
  document.addEventListener("visibilitychange", wake);
  events.forEach((e) => window.addEventListener(e, touch, { passive: true }));
  function touch() { if (pace < 0.5) wake(); else active = performance.now(); }
  raf = requestAnimationFrame(run);
  return () => {
    dead = true; clearTimeout(timer); cancelAnimationFrame(raf);
    document.removeEventListener("visibilitychange", wake);
    events.forEach((e) => window.removeEventListener(e, touch));
  };
}
