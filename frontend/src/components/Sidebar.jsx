import { useRef } from "react";
import { StatusDot, STATUS_META } from "./Badges.jsx";

// Keep in sync with backend's _INVOICE_SUFFIXES (backend/main.py).
const ACCEPT = ".txt,.csv,.json,.xml,.pdf,.xlsx,.xlsm";

export default function Sidebar({
  invoices,
  selected,
  onSelect,
  onRunAll,
  runningAll,
  disabled,
  onUpload,
  uploading,
}) {
  const fileInput = useRef(null);

  const handleFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-selecting the same filename later
    if (file) onUpload(file);
  };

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

      <input
        ref={fileInput}
        type="file"
        accept={ACCEPT}
        onChange={handleFile}
        className="upload-input"
        aria-hidden="true"
        tabIndex={-1}
      />
      <button
        className="upload-button"
        onClick={() => fileInput.current?.click()}
        disabled={uploading || disabled}
      >
        {uploading ? <span className="spinner spinner-dark" aria-hidden="true" /> : <span aria-hidden="true">+</span>}
        {uploading ? "Adding…" : "Add an invoice"}
      </button>

      <ul className="invoice-list">
        {invoices.length === 0 && <li className="sidebar-empty">Loading invoices&hellip;</li>}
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
                  {inv.source === "uploaded" && <span className="format-tag uploaded-tag">yours</span>}
                  <span className="format-tag">{inv.format}</span>
                  <span className="invoice-status">{meta.label}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <div className="sidebar-foot">
        &ldquo;Run all&rdquo; handles every invoice in order against the same stock &mdash; so later invoices
        may find stock already used up by earlier ones.
      </div>
    </aside>
  );
}
