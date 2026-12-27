// topics.js: what the hologram should turn into for this answer, or "home" (just Jarvis).
// Only from what was really said: a time or price is shown exactly as it stands in the reply.
const CHIP = /\b(esp ?-?32|esp ?-?8266|stm ?-?32|arduino|microcontroller|mcu|fpga|vlsi|chip|pcb|kicad|verilog|raspberry pi)\b/i;
const NEWS = /\b(news|headlines?)\b/i;
const SLIDES = /\b(slides?|ppt|powerpoint|presentation|slide deck)\b/i;
const JOKE = /\b(joke|make me laugh|something funny)\b/i;
const TIMED = /\b(remind(er)?|alarm|appointment|meeting|dentist|doctor|wake me|what('s| is) the time|what time)\b/i;
const PRICE = /\b(price|cost|rate|how much)\b/i;
const HOT = /\b(weather|temperature|how (hot|cold)|forecast)\b/i;

export function topicOf(asked, reply, tools = []) {
  const q = asked || "", a = reply || "";
  if (!a) return "home";
  if (JOKE.test(q)) return "smile";
  if (tools.includes("news_search") || NEWS.test(q)) return "globe";
  if (tools.includes("create_presentation") || SLIDES.test(q)) return "slides";
  if (TIMED.test(q) || TIMED.test(a.slice(0, 160))) {
    const m = a.match(/\b(\d{1,2}[:.]\d{2})\b/);
    if (m) return m[1].replace(".", ":");
  }
  if (HOT.test(q)) { const m = a.match(/(-?\d{1,2})(?:\.\d)?\s?°/); if (m) return `${m[1]}°`; }
  if (PRICE.test(q)) { const m = a.match(/₹\s?[\d,]+/); if (m && m[0].length <= 11) return m[0].replace(/[\s,]+$/, "").replace(/\s/g, ""); }
  if (CHIP.test(q)) return "chip";
  return "home";
}
