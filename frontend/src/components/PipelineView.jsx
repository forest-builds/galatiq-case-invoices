import { useEffect, useState } from "react";
import { api } from "../api.js";
import {
  DecisionChip,
  StatusChip,
  SeverityChip,
  FindingLabel,
  decisionSentence,
  decisionShort,
} from "./Badges.jsx";
import { normalizeInvoiceId, formatAmount } from "../format.js";
import { AGENTS } from "../agents.jsx";

const STAGES = [
  { key: "ingestion", title: "Ingestion", sub: "Read the invoice" },
  { key: "validation", title: "Validation", sub: "Check the facts" },
  { key: "approval", title: "Approval", sub: "Decide" },
  { key: "qa_critic", title: "QA / Critic", sub: "Double-check" },
  { key: "finalize", title: "Payment", sub: "Pay or hold" },
];

// The deeper explanation, collected in one place instead of on every card.
const HOW_IT_WORKS = [
  { title: "Read the invoice", text: "Pulls the numbers out of the invoice, whatever the file format. Files it can't read are set aside instead of crashing the run." },
  { title: "Check the facts", text: "Checks stock, duplicate payments, totals, currency, and fraud signals with plain code. The math is never left to the AI." },
  { title: "Decide", text: "Weighs what was found and recommends pay, reject, or hold — with a written reason." },
  { title: "Double-check", text: "A second reviewer that can make a decision stricter, never looser. A serious problem can never be waved through." },
  { title: "Pay or hold", text: "Pays an approved invoice once and only once. Everything else is held or blocked, and written to the log." },
];

function eventsFor(result, agent) {
  return (result?.trace || []).filter((e) => e.agent === agent).map((e) => e.update);
}

// The physical goods on the invoice, shown as chips — the items are what a
// manufacturer actually cares about.
function ItemChips({ items }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="item-chips">
      {items.map((li, i) => {
        const name = li.matched_item || li.raw_name || li.item_name || "item";
        const qty = li.quantity;
        return (
          <span className="item-chip" key={i}>
            {name}
            {qty != null && <b>×{qty}</b>}
          </span>
        );
      })}
    </div>
  );
}

function OutcomeBanner({ decision }) {
  // One canonical line — the decision + a plain sentence. The *why* lives in
  // the findings table below, so we don't repeat the raw rationale here.
  return (
    <div className={`outcome outcome-${decision}`}>
      <div className="outcome-head">
        <DecisionChip decision={decision} />
        <span className="outcome-sentence">{decisionSentence(decision)}</span>
      </div>
    </div>
  );
}

function IngestionBody({ result }) {
  const events = eventsFor(result, "ingestion");
  const last = events[events.length - 1] || {};
  const inv = last.invoice || {};
  const raw = last.raw_extraction || {};
  const repairs = result.repair_rounds || 0;
  const items = inv.line_items || [];
  return (
    <>
      {repairs > 0 && (
        <div className="loop-note">Re-read {repairs} time{repairs === 1 ? "" : "s"} to fill in missing fields.</div>
      )}
      <dl className="kv">
        <div><dt>Invoice #</dt><dd>{normalizeInvoiceId(inv.invoice_number) || "—"}</dd></div>
        <div><dt>Vendor</dt><dd>{inv.vendor_parsed || inv.vendor_raw || "—"}</dd></div>
        <div><dt>Amount</dt><dd className="num">{formatAmount(inv.amount) || "—"}</dd></div>
        <div><dt>Due date</dt><dd>{inv.due_date_parsed || inv.due_date_raw || "—"}</dd></div>
      </dl>
      <ItemChips items={items} />
      {(inv.raw_extraction_notes || []).length > 0 && (
        <details className="fine">
          <summary>{inv.raw_extraction_notes.length} note(s) from reading the file</summary>
          <ul>{inv.raw_extraction_notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function ValidationBody({ result }) {
  const events = eventsFor(result, "validation");
  const bounces = events.filter((u) => u.stage === "ingestion");
  const findings = result.findings || [];
  return (
    <>
      {bounces.map((b, i) => (
        <div className="loop-note" key={i}>
          Sent back to re-read — still missing: {(b.repair_targets || []).join(", ")}
        </div>
      ))}
      {findings.length === 0 ? (
        <div className="clean-note">Nothing wrong — clean invoice.</div>
      ) : (
        <table className="findings">
          <thead>
            <tr><th>Severity</th><th>What we found</th><th>Detail</th></tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={i}>
                <td><SeverityChip severity={f.severity} /></td>
                <td className="cat"><FindingLabel category={f.category} /></td>
                <td>{f.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function ApprovalBody({ result }) {
  const drafts = eventsFor(result, "approval")
    .map((u) => u.approval_decision)
    .filter(Boolean);
  const last = drafts[drafts.length - 1];
  if (!last) return <div className="clean-note">No decision recorded.</div>;
  return (
    <>
      {drafts.length > 1 && (
        <div className="loop-note">Revised {drafts.length - 1} time(s) after a second look.</div>
      )}
      <div className="decision-row">
        <DecisionChip decision={last.decision} />
        <span className="fine">{decisionSentence(last.decision)}</span>
      </div>
    </>
  );
}

function QABody({ result }) {
  const events = eventsFor(result, "qa_critic");
  const finals = events.filter((u) => u.approval_decision);
  const final = finals[finals.length - 1];
  const drafts = eventsFor(result, "approval").map((u) => u.approval_decision).filter(Boolean);
  const lastDraft = drafts[drafts.length - 1];

  if (!final || !lastDraft) return <div className="clean-note">No review recorded.</div>;

  const finalDecision = final.approval_decision.decision;
  const agreed = finalDecision === lastDraft.decision;
  const verdict = agreed
    ? { label: "Agreed with the decision.", tone: "good" }
    : { label: `Made it stricter: ${decisionShort(lastDraft.decision)} → ${decisionShort(finalDecision)}.`, tone: "warn" };

  return <div className={`verdict verdict-${verdict.tone}`}>{verdict.label}</div>;
}

function PaymentBody({ result }) {
  const inv = result.invoice || {};
  if (result.stage === "paid") {
    const amount = formatAmount(inv.amount);
    return <div className="verdict verdict-good">{amount ? `Paid ${amount}` : "Paid"}</div>;
  }
  if (result.stage === "escalated") {
    return <div className="verdict verdict-warn">Held for review</div>;
  }
  return <div className="verdict verdict-bad">Rejected — no payment made.</div>;
}

const BODIES = {
  ingestion: IngestionBody,
  validation: ValidationBody,
  approval: ApprovalBody,
  qa_critic: QABody,
  finalize: PaymentBody,
};

function StageRail({ result, running, revealed }) {
  return (
    <div className="rail">
      {STAGES.map((stage, i) => {
        const Body = BODIES[stage.key];
        const agent = AGENTS[stage.key];
        // The active node while running is the one about to be revealed.
        const state = result && i < revealed ? "done" : running && i === revealed ? "running" : "pending";
        const last = i === STAGES.length - 1;
        return (
          <div
            className={`step step-${state} ${last ? "step-last" : ""}`}
            key={stage.key}
            style={{ "--agent": agent.color }}
          >
            <div className="step-spine">
              <span className="step-node" aria-hidden="true">
                {state === "done" ? <agent.Icon /> : <span className="step-n">{i + 1}</span>}
              </span>
              {!last && <span className="step-line" />}
            </div>
            <section className="stage" aria-label={stage.title}>
              <header className="stage-head">
                <div>
                  <h3>{stage.title}</h3>
                  <div className="stage-sub">{stage.sub}</div>
                </div>
                {stage.key === "qa_critic" && <span className="check-tag">checks the decision</span>}
              </header>
              {state === "done" && result && (
                <div className="stage-body">
                  <Body result={result} />
                </div>
              )}
            </section>
          </div>
        );
      })}
    </div>
  );
}

function StoredSummary({ stored }) {
  const inv = stored.invoice || {};
  const findings = stored.findings || [];
  return (
    <>
      <dl className="kv">
        <div><dt>Invoice #</dt><dd>{normalizeInvoiceId(stored.invoice_number) || "—"}</dd></div>
        <div><dt>Vendor</dt><dd>{inv.vendor || "—"}</dd></div>
        <div><dt>Amount</dt><dd className="num">{formatAmount(inv.amount) || "—"}</dd></div>
        <div><dt>Status</dt><dd><StatusChip status={stored.status} /></dd></div>
      </dl>
      <ItemChips items={inv.line_items} />
      {findings.length > 0 && (
        <table className="findings">
          <thead>
            <tr><th>Severity</th><th>What we found</th><th>Detail</th></tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={i}>
                <td><SeverityChip severity={f.severity} /></td>
                <td className="cat"><FindingLabel category={f.category} /></td>
                <td>{f.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

export default function PipelineView({ invoice, result, running, liveMode, onRun }) {
  const [revealed, setRevealed] = useState(0);
  const [stored, setStored] = useState(null);

  // Fetch the stored outcome for an already-processed invoice so we show what
  // happened instead of a blank "hit Run" state. Endpoint is being built in
  // parallel, so treat any failure / {processed:false} as "no stored outcome".
  useEffect(() => {
    setStored(null);
    if (!invoice || invoice.status === "unprocessed" || result) return;
    let cancelled = false;
    api
      .result(invoice.filename)
      .then((r) => {
        if (!cancelled) setStored(r && r.processed ? r : null);
      })
      .catch(() => {
        if (!cancelled) setStored(null);
      });
    return () => {
      cancelled = true;
    };
  }, [invoice, result]);

  useEffect(() => {
    if (!result) {
      setRevealed(0);
      return;
    }
    setRevealed(0);
    let i = 0;
    const timer = setInterval(() => {
      i += 1;
      setRevealed(i);
      if (i >= STAGES.length) clearInterval(timer);
    }, 260);
    return () => clearInterval(timer);
  }, [result]);

  if (!invoice) {
    return (
      <div className="empty">
        <h2>See how an invoice gets handled</h2>
        <p>
          Pick an invoice on the left and hit <strong>Run</strong>. You'll watch it move through five
          steps and end with a clear answer: pay, hold, or reject.
        </p>
        <details className="how-it-works">
          <summary>How this works</summary>
          <ol className="how-list">
            {HOW_IT_WORKS.map((s, i) => (
              <li key={i}><strong>{s.title}.</strong> {s.text}</li>
            ))}
          </ol>
        </details>
        <StageRail result={null} running={false} revealed={0} />
        <p className="fine">
          Or use <strong>Run all</strong> to handle every invoice at once.
        </p>
      </div>
    );
  }

  const showStored = !result && Boolean(stored);
  const alreadyProcessed = invoice.status !== "unprocessed";

  return (
    <div className="pipeline">
      <div className="run-bar">
        <div className="run-info">
          <h2>{invoice.filename}</h2>
          <div className="run-meta">
            {invoice.invoice_number && (
              <span className="num">{normalizeInvoiceId(invoice.invoice_number)}</span>
            )}
            <StatusChip status={invoice.status} quarantined={invoice.quarantined} />
            {result && <span className="fine">{result.mode} · {result.duration_ms} ms</span>}
          </div>
        </div>
        <button
          className={`btn ${showStored ? "btn-secondary" : "btn-primary"}`}
          onClick={onRun}
          disabled={running}
        >
          {running ? <span className="spinner" aria-hidden="true" /> : null}
          {running ? "Running…" : showStored ? "Re-run" : `Run ${liveMode ? "(live Grok)" : "(offline)"}`}
        </button>
      </div>

      {result && <OutcomeBanner decision={result.decision} />}
      {showStored && <OutcomeBanner decision={stored.decision} />}

      {showStored ? (
        <StoredSummary stored={stored} />
      ) : (
        <>
          {alreadyProcessed && !result && !running && (
            <div className="hint-banner">
              This invoice was already handled. Running it again processes it from scratch.
            </div>
          )}
          <StageRail result={result} running={running} revealed={revealed} />
          {!result && !running && (
            <p className="fine center">No run yet — hit Run to watch it move through the five steps.</p>
          )}
        </>
      )}
    </div>
  );
}
