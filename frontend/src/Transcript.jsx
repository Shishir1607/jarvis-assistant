// Transcript.jsx: the conversation, for reading. Cards come from the tools' own data (Card.jsx).
import { useEffect, useRef, useState } from "react";
import Markdown from "./Markdown.jsx";
import Card from "./Card.jsx";
import { doing } from "./words.js";

const LABEL = { reminder: "Reminder", brief: "While you were away" };

export function Transcript({ messages, currentTool }) {
  const bottom = useRef(null);
  const [copied, setCopied] = useState(null);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [messages, currentTool]);

  const copy = (text, i) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopied(i);
      setTimeout(() => setCopied((c) => (c === i ? null : c)), 1600);
    }).catch(() => {});
  };

  return (
    <div className="turns">
      {messages.map((m, i) => (
        m.role === "card" ? <Card key={i} card={m.card} /> : (
          <article key={i} className={`turn ${m.role}`}>
            {LABEL[m.role] && <h3>{LABEL[m.role]}</h3>}
            {m.role === "user" ? m.content
              : m.content ? <Markdown text={m.content} />
              : <span className="dots" aria-label="Thinking"><i /><i /><i /></span>}
            {m.role === "assistant" && m.content && (
              <button type="button" className="copy" onClick={() => copy(m.content, i)}>
                {copied === i ? "Copied" : "Copy"}
              </button>
            )}
          </article>
        )
      ))}
      {currentTool && <p className="tool">{doing("thinking", currentTool)}</p>}
      <div ref={bottom} />
    </div>
  );
}
