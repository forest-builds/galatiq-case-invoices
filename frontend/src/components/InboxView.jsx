export default function InboxView({ items, onResolve }) {
  if (!items?.length) {
    return (
      <section className="empty">
        <h2>No pending escalations</h2>
        <p>Invoices that require human approval or rejection will appear here. Until then, no money is waiting on manual resolution.</p>
      </section>
    );
  }

  return (
    <section className="panel">
      <div className="panel-head">
        <div>
          <h2>Human inbox</h2>
          <p className="fine">{items.length} invoice(s) waiting for approve / reject resolution.</p>
        </div>
      </div>

      <div className="card-grid">
        {items.map((item) => (
          <article className="resolution-card" key={item.invoice_number}>
            <div>
              <h3>{item.invoice_number}</h3>
              <p className="fine">Round {item.round} · escalated {item.created_at}</p>
            </div>
            <p className="rationale">{item.rationale || "No rationale recorded."}</p>
            <div className="actions">
              <button className="btn btn-primary" onClick={() => onResolve(item.invoice_number, "approve")}>
                Approve & pay
              </button>
              <button className="btn btn-danger" onClick={() => onResolve(item.invoice_number, "reject")}>
                Reject
              </button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
