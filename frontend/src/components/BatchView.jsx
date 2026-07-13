import { DecisionChip } from "./Badges.jsx";
import { normalizeInvoiceId } from "../format.js";

export default function BatchView({ batch, onSelect }) {
  const rows = batch?.rows || [];
  const approved = rows.filter((r) => r.decision === "approve").length;
  const rejected = rows.filter((r) => r.decision === "reject").length;
  const escalated = rows.filter((r) => r.decision === "escalate_to_human").length;

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Batch run</h2>
          <p className="fine">
            {rows.length} invoices · {batch?.mode || "offline"} · {batch?.duration_ms ?? 0} ms
          </p>
        </div>
        <div className="metric-row">
          <span className="metric good">{approved} approved</span>
          <span className="metric bad">{rejected} rejected</span>
          <span className="metric warn">{escalated} escalated</span>
        </div>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>File</th>
            <th>Invoice</th>
            <th>Decision</th>
            <th>Findings</th>
            <th>Exit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.filename} className={row.error ? "row-error" : ""}>
              <td>
                <button className="link-button" onClick={() => onSelect(row.filename)}>
                  {row.filename}
                </button>
              </td>
              <td className="num">{normalizeInvoiceId(row.invoice_number) || "-"}</td>
              <td><DecisionChip decision={row.decision} /></td>
              <td className="num">{row.findings_count}</td>
              <td className="num">{row.exit_code}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
