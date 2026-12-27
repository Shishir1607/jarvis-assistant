// Markdown.jsx — just enough markdown for what Jarvis actually emits.
//
// The text interface was told to use bold, bullets and numbered lists, and the
// UI was rendering them literally — replies arrived full of "**" and read as
// broken. A full markdown library is a dependency and a bundle for a handful of
// constructs, so this covers exactly the ones that appear: headings, bold,
// italics, inline code, links, bullets, numbered lists and fenced code.
//
// Tables are deliberately NOT parsed into <table>. Jarvis emits them for ledger
// and claim-check output where column alignment carries meaning, so they are
// kept as preformatted text, which preserves it. A half-built table renderer
// that drops alignment would be worse than none.

import { useState } from "react";
import { api } from "./api.js";

// On the phone the link just opens in the phone's browser.
const ON_LAPTOP = /^(127\.0\.0\.1|localhost)$/.test(window.location.hostname);

function Link({ href, children }) {
  const open = (e) => {
    if (!ON_LAPTOP) return;
    e.preventDefault();
    api("/open-url", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: href }),
    }).catch(() => window.open(href, "_blank", "noopener"));
  };
  return <a className="md-link" href={href} target="_blank" rel="noopener noreferrer" onClick={open}>{children}</a>;
}

// A fenced code block with a language label and a Copy button, like Claude or ChatGPT.
function CodeBlock({ code, lang }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
    } catch {                                   // no clipboard permission: the old way
      const t = document.createElement("textarea");
      t.value = code; t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.select();
      try { document.execCommand("copy"); } finally { document.body.removeChild(t); }
    }
    setDone(true);
    setTimeout(() => setDone(false), 1600);
  };
  return (
    <div className="md-codebox">
      <div className="md-codebar">
        <span className="md-codelang">{lang || "code"}</span>
        <button type="button" className={`md-copy${done ? " done" : ""}`} onClick={copy}
                title="Copy this code">
          {done ? (
            <><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg> Copied</>
          ) : (
            <><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></svg> Copy</>
          )}
        </button>
      </div>
      <pre className="md-code">{code}</pre>
    </div>
  );
}

function inline(text, keyBase) {
  // Split on the inline constructs, keeping the delimiters so they can be
  // turned into elements. Order matters: code first, so ** inside `code` is
  // left alone.
  const parts = [];
  const re = /(`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"]|\*\*[^*]+\*\*|\*[^*]+\*|_[^_]+_)/g;
  let last = 0, m, i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const tok = m[0];
    const key = `${keyBase}-i${i++}`;
    if (tok.startsWith("`")) parts.push(<code key={key}>{tok.slice(1, -1)}</code>);
    else if (tok.startsWith("[")) {
      const [, label, href] = tok.match(/^\[([^\]]+)\]\((.+)\)$/);
      parts.push(<Link key={key} href={href}>{label}</Link>);
    }
    else if (tok.startsWith("http")) parts.push(<Link key={key} href={tok}>{tok.replace(/^https?:\/\/(www\.)?/, "")}</Link>);
    else if (tok.startsWith("**")) parts.push(<strong key={key}>{tok.slice(2, -2)}</strong>);
    else parts.push(<em key={key}>{tok.slice(1, -1)}</em>);
    last = m.index + tok.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export default function Markdown({ text }) {
  if (!text) return null;
  const lines = String(text).split("\n");
  const out = [];
  let list = null, listType = null, fence = null, fenceLang = "", table = null;

  const flushList = () => {
    if (!list) return;
    const Tag = listType === "ol" ? "ol" : "ul";
    out.push(<Tag key={`l${out.length}`} className="md-list">{list}</Tag>);
    list = null; listType = null;
  };
  const flushTable = () => {
    if (!table) return;
    out.push(<pre key={`t${out.length}`} className="md-table">{table.join("\n")}</pre>);
    table = null;
  };

  lines.forEach((raw, idx) => {
    const line = raw.replace(/\s+$/, "");

    if (line.trim().startsWith("```")) {                 // fenced code
      if (fence === null) { flushList(); flushTable(); fence = []; fenceLang = line.trim().slice(3).trim(); }
      else { out.push(<CodeBlock key={`c${idx}`} code={fence.join("\n")} lang={fenceLang} />); fence = null; }
      return;
    }
    if (fence !== null) { fence.push(raw); return; }

    if (line.includes("|") && line.trim().startsWith("|")) {   // keep tables as-is
      flushList();
      (table = table || []).push(line);
      return;
    }
    flushTable();

    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { flushList(); const L = `h${h[1].length + 2}`;
      out.push(<L key={idx} className="md-h">{inline(h[2], idx)}</L>); return; }

    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    if (bullet) {
      if (listType !== "ul") { flushList(); list = []; listType = "ul"; }
      list.push(<li key={idx}>{inline(bullet[1], idx)}</li>);
      return;
    }
    const num = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (num) {
      if (listType !== "ol") { flushList(); list = []; listType = "ol"; }
      list.push(<li key={idx}>{inline(num[1], idx)}</li>);
      return;
    }

    flushList();
    if (!line.trim()) { out.push(<div key={idx} className="md-gap" />); return; }
    out.push(<p key={idx} className="md-p">{inline(line, idx)}</p>);
  });

  flushList();
  flushTable();
  if (fence !== null) out.push(<CodeBlock key="cf" code={fence.join("\n")} lang={fenceLang} />);
  return <div className="md">{out}</div>;
}
