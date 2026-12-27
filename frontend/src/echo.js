// echo.js: is that sir talking over Jarvis, or Jarvis hearing himself through the speakers?
// Adapted from Open Ultron's frontend/src/lib/echo.ts (Apache 2.0,
// Copyright 2026 Nitish, github.com/codeWithNitish01/OpenUltron). Changed for Jarvis: see NOTICE.
const words = (s) => (s || "").toLowerCase().match(/[a-z0-9']+/g) ?? [];

export const STOP_WORDS =
  /^\s*(?:(?:ok|okay|hey)\s+)?(?:jarvis[\s,.!]+)?(?:stop|wait|hold on|enough|quiet|be quiet|shut up|that's enough|stop talking)(?:\s+(?:jarvis|please|now|it|sir))*[\s.!,]*$/i;

/** Three or more real words, under 30% of them words he is saying now. */
export function talkingOver(heard, speaking) {
  const said = words(speaking);
  const long = words(heard).filter((w) => w.length > 3);
  const his = long.filter((w) => said.some((r) => r === w || r.startsWith(w.slice(0, 4))));
  return long.length >= 3 && his.length < 0.3 * long.length;
}

/** "stop", "over", or null, for what was heard while he is thinking or speaking. */
export function interruption(heard, { busy, speaking, caption }) {
  if ((busy || speaking) && STOP_WORDS.test(heard)) return "stop";
  return speaking && talkingOver(heard, caption) ? "over" : null;
}
