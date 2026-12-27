// Card.jsx — the screen half of a two-channel response.
//
// The voice says the headline; this shows the detail. They deliberately never
// carry the same text: a ledger read aloud is unbearable, and a one-line
// summary on screen throws away what the tool actually found.
//
// Rendered from structured data the tool emitted, NOT from the model's prose.
// That matters: a table of real figures should never be re-typed by a language
// model on its way to the display, because that is exactly where numbers get
// quietly altered.
export default function Card({ card }) {
  if (!card) return null;
  const { title, subtitle, stats, columns, rows, lines, chips, tone, kind } = card;

  return (
    <div className={`card${tone ? ` card-${tone}` : ""}`} data-kind={kind}>
      <div className="card-head">
        <span className="card-title">{title}</span>
        {subtitle && <span className="card-sub">{subtitle}</span>}
      </div>

      {!!stats?.length && (
        <div className="card-stats">
          {stats.map((s) => (
            <div className="stat" key={s.label}>
              <div className="stat-v">{s.value}</div>
              <div className="stat-l">{s.label}</div>
            </div>
          ))}
        </div>
      )}

      {!!columns?.length && !!rows?.length && (
        <div className="card-table-wrap">
          <table className="card-table">
            <thead>
              <tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  {r.map((cell, j) => (
                    <td key={j} data-cell={String(cell).toLowerCase()}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!!lines?.length && (
        <ul className="card-lines">
          {lines.map((l, i) => <li key={i}>{l}</li>)}
        </ul>
      )}

      {/* Source chips — which files or records this came from, so any figure
          can be traced back without asking. */}
      {!!chips?.length && (
        <div className="card-chips">
          {chips.map((c) => <span className="chip" key={c}>{c}</span>)}
        </div>
      )}
    </div>
  );
}
