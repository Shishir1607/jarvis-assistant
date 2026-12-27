// speech.js: turns a reply into what is said aloud, piece by piece.
//
// Headlines have no full stop and the line breaks were flattened to spaces, so two of them were one
// sentence. Every line now ends like a sentence, and each point of a list is a piece of its own.
const POINT = /^\s*(?:[-•*]|\d{1,2}[.)])\s+/;

/** What should be said aloud: no markdown, code, tables or raw links. */
export function speakable(text) {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/```[\s\S]*$/, " ")
    .split("\n").filter((l) => !l.trim().startsWith("|")).join("\n")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "the link on screen")
    .replace(/^\s*[-•*]\s+/gm, "")
    .replace(/[*_`#>]/g, "")
    .split("\n").map((l) => l.trim()).filter(Boolean)
    .map((l) => (/[.!?…,:;—-]["'”’)\]]*$/.test(l) ? l : `${l}.`))
    .join(" ").replace(/\s+/g, " ").trim();
}

// The FIRST piece is spoken as soon as a few words land (breaks on , : ; too), so Jarvis starts
// talking in under a second. Later pieces break only on sentence-ends, to keep the prosody.
const FIRST_CHUNK = 18;
const MIN_CHUNK = 40;

/** Cuts a streamed reply into pieces: {text, pause}. `pause`: a new point starts here. */
export function createCutter() {
  let buf = "", pending = "", count = 0, atPoint = false;
  const out = [];
  const emit = (raw) => {
    const text = speakable(raw);
    if (text) out.push({ text, pause: atPoint && count > 0 });
    if (text) count++;
    atPoint = false;
  };
  return {
    get empty() { return !pending.trim(); },
    push(text, final = false) {
      buf += text;
      // Hold back an unfinished ``` block until it closes.
      const usable = (buf.match(/```/g) || []).length % 2 ? buf.slice(0, buf.lastIndexOf("```")) : buf;
      const keep = buf.slice(usable.length);
      const re = count === 0 ? /[.!?…,:;—]["')\]]*\s+|\n+/g : /[.!?…]+["')\]]*\s+|\n+/g;
      const minLen = count === 0 ? FIRST_CHUNK : MIN_CHUNK;
      let start = 0, m;
      while ((m = re.exec(usable))) {
        const end = m.index + m[0].length;
        if (/^\s*\d{1,2}[.)]\s+$/.test(usable.slice(start, end)) && !pending.trim()) continue;   // "1. " is not a sentence
        if (!pending.trim() && POINT.test(usable.slice(start, end))) atPoint = true;
        pending += usable.slice(start, end);
        start = end;
        // The end of a point is always the end of a piece, however short the headline.
        const pointOver = m[0].includes("\n") && (POINT.test(pending) || atPoint || POINT.test(usable.slice(end)));
        if (pending.trim().length >= minLen || pointOver) { emit(pending); pending = ""; }
      }
      buf = usable.slice(start) + keep;
      if (final) {
        if (!pending.trim() && POINT.test(buf)) atPoint = true;
        emit(pending + buf); pending = ""; buf = "";
      }
      return out.splice(0);
    },
    reset() { buf = ""; pending = ""; count = 0; atPoint = false; out.length = 0; },
  };
}
