import { ReasonChip } from "./Badges.jsx";
import { normalizeInvoiceId, formatAmount, relativeTime } from "../format.js";

export default function InboxView({ items, onResolve }) {
  if (!items?.length) {
    return (
      <section className="empty">
        <h2>Nothing waiting on you</h2>
        <p>When an invoice needs a person to approve or reject it, it shows up here.</p>
      </section>
    );
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Waiting for you</h2>
          <p className="fine">{items.length} invoice{items.length === 1 ? "" : "s"} to approve or reject.</p>
        </div>
      </div>

      <div className="inbox-list">
        {items.map((item) => {
          const amount = formatAmount(item.amount);
          const when = relativeTime(item.escalated_at || item.created_at);
          const iso = item.escalated_at || item.created_at || "";
          return (
            <article className="inbox-card" key={item.invoice_number}>
              <div className="inbox-top">
                <span className="inbox-id">{normalizeInvoiceId(item.invoice_number)}</span>
                {amount && <span className="inbox-amount num">{amount}</span>}
                {item.vendor && <span className="inbox-vendor">{item.vendor}</span>}
              </div>

              <div className="inbox-meta">
                <ReasonChip category={item.primary_reason} />
                {when && <span className="inbox-time" title={iso}>{when}</span>}
              </div>

              {item.rationale && (
                <details className="inbox-details">
                  <summary>Details</summary>
                  <p className="rationale">{item.rationale}</p>
                </details>
              )}

              <div className="actions">
                <button className="btn btn-success btn-sm" onClick={() => onResolve(item.invoice_number, "approve")}>
                  Approve & pay
                </button>
                <button className="btn btn-danger btn-sm" onClick={() => onResolve(item.invoice_number, "reject")}>
                  Reject
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
