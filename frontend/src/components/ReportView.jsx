import { friendlyCategory } from "./Badges.jsx";
import { normalizeInvoiceId } from "../format.js";

export default function ReportView({ report }) {
  if (!report) {
    return (
      <section className="empty">
        <h2>Escalation report</h2>
        <p>Open this tab after running invoices to summarize pending and resolved escalations.</p>
      </section>
    );
  }

  const causes = Object.entries(report.cause_breakdown || {});
  const records = report.records || [];

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Escalation report</h2>
          <p className="fine">Historical escalation analysis from the ledger audit trail.</p>
        </div>
        <div className="metric-row">
          <span className="metric warn">{report.pending_count} pending</span>
          <span className="metric good">{report.resolved_approved} approved</span>
          <span className="metric bad">{report.resolved_rejected} rejected</span>
        </div>
      </div>

      <div className="split">
        <div className="mini-panel">
          <h3>Causes</h3>
          {causes.length === 0 ? (
            <p className="fine">No cause categories found yet.</p>
          ) : (
            <ul className="cause-list">
              {causes.map(([category, count]) => (
                <li key={category}>
                  <span>{friendlyCategory(category)}</span>
                  <strong>{count}</strong>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="mini-panel">
          <h3>Records</h3>
          <table className="data-table compact">
            <thead>
              <tr><th>Invoice</th><th>Status</th><th>Human</th></tr>
            </thead>
            <tbody>
              {records.map((r) => (
                <tr key={r.invoice_number}>
                  <td className="num">{normalizeInvoiceId(r.invoice_number)}</td>
                  <td>{r.status}</td>
                  <td>{r.human_decision || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
