import { StatusDot, STATUS_META } from "./Badges.jsx";

export default function Sidebar({ invoices, selected, onSelect, onRunAll, runningAll, disabled }) {
  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <h2>
          Invoices <span className="count">{invoices.length}</span>
        </h2>
        <button className="btn btn-secondary btn-sm" onClick={onRunAll} disabled={disabled}>
          {runningAll ? <span className="spinner" aria-hidden="true" /> : null}
          {runningAll ? "Running…" : "Run all"}
        </button>
      </div>

      <ul className="invoice-list">
        {invoices.length === 0 && <li className="sidebar-empty">Loading invoice fixtures&hellip;</li>}
        {invoices.map((inv) => {
          const meta = inv.quarantined
            ? STATUS_META.quarantined
            : STATUS_META[inv.status] || STATUS_META.unprocessed;
          return (
            <li key={inv.filename}>
              <button
                className={`invoice-item ${selected === inv.filename ? "selected" : ""}`}
                onClick={() => onSelect(inv.filename)}
              >
                <StatusDot status={inv.status} quarantined={inv.quarantined} />
                <span className="invoice-file">{inv.filename}</span>
                <span className="invoice-meta">
                  <span className="format-tag">{inv.format}</span>
                  <span className="invoice-status">{meta.label}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="sidebar-foot">
        Statuses come from the invoice ledger. &ldquo;Run all&rdquo; processes every fixture against the
        shared inventory &mdash; later invoices see stock already consumed by earlier approvals.
      </div>
    </aside>
  );
}
