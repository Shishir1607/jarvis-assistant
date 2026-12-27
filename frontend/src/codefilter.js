// codefilter.js: takes the code out of a streamed reply before it is spoken. This filter keeps
// state across the chunks: whatever sits between a pair of fences is dropped.
export function createCodeFilter() {
  let inCode = false, hold = "", saw = false;
  return {
    get sawCode() { return saw; },
    reset() { inCode = false; hold = ""; saw = false; },
    /** Feed a chunk; returns the part that may be spoken. `flush` at the end of the reply. */
    push(chunk, flush = false) {
      let s = hold + chunk, out = "";
      hold = "";
      for (;;) {
        const i = s.indexOf("```");
        if (i < 0) break;
        if (!inCode) out += s.slice(0, i) + "\n";
        s = s.slice(i + 3);
        inCode = !inCode;
        if (inCode) saw = true;
      }
      if (!flush) {                           // a fence may be split across two chunks
        const m = s.match(/`{1,2}$/);
        if (m) { hold = m[0]; s = s.slice(0, -m[0].length); }
      }
      if (!inCode) out += s;
      return out;
    },
  };
}
