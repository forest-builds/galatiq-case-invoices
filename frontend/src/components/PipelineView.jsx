import { useEffect, useState } from "react";
import { DecisionChip, SeverityChip, StatusChip } from "./Badges.jsx";

const STAGES = [
  { key: "ingestion", title: "Ingestion", sub: "deterministic parse" },
  { key: "validation", title: "Validation", sub: "facts, not opinions" },
  { key: "approval", title: "Approval", sub: "drafts the decision" },
  { key: "qa_critic", title: "QA / Critic", sub: "adversarial checker" },
  { key: "finalize", title: "Payment", sub: "idempotent, fail-closed" },
];

const AGENT_BLURBS = {
  ingestion: "Extracts structured data from any of 6 formats. Content sniff beats file extension; unknown payloads are quarantined, never crash.",
  validation: "Every finding is computed by plain Python — stock, duplicates, math, currency, fraud signals. The LLM never does arithmetic.",
  approval: "Reasons over the findings and drafts approve / reject / escalate with a written rationale.",
  qa_critic: "A second agent adversarially reviews the draft. It can only tighten or send back — never loosen. Maker–checker, applied to agents.",
  finalize: "Approved invoices are paid exactly once (idempotency key = invoice number). Everything else is logged and blocked.",
};

function eventsFor(result, agent) {
  return (result?.trace || []).filter((e) => e.agent === agent).map((e) => e.update);
}

function IngestionBody({ result }) {
  const events = eventsFor(result, "ingestion");
  const last = events[events.length - 1] || {};
  const inv = last.invoice || {};
  const raw = last.raw_extraction || {};
  const repairs = result.repair_rounds || 0;
  return (
    <>
      {repairs > 0 && (
        <div className="loop-note">
          Repair loop &times;{repairs} &mdash; Validation named the unresolved field(s); Ingestion got one
          targeted retry each.
        </div>
      )}
      <dl className="kv">
        <div><dt>Invoice #</dt><dd>{inv.invoice_number || "—"}</dd></div>
        <div><dt>Vendor</dt><dd>{inv.vendor_parsed || inv.vendor_raw || "—"}</dd></div>
        <div>
          <dt>Amount</dt>
          <dd className="num">{inv.amount ? `${inv.amount.value} ${inv.amount.currency}` : "—"}</dd>
        </div>
        <div><dt>Due date</dt><dd>{inv.due_date_parsed || inv.due_date_raw || "—"}</dd></div>
        <div><dt>Format</dt><dd>{raw.source_format || "—"}</dd></div>
        <div><dt>Line items</dt><dd className="num">{(inv.line_items || []).length}</dd></div>
      </dl>
      {(inv.raw_extraction_notes || []).length > 0 && (
        <details className="fine">
          <summary>{inv.raw_extraction_notes.length} extraction note(s)</summary>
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
          Bounced back to Ingestion &mdash; unresolvable: {(b.repair_targets || []).join(", ")}
        </div>
      ))}
      {findings.length === 0 ? (
        <div className="clean-note">No findings &mdash; clean invoice.</div>
      ) : (
        <table className="findings">
          <thead>
            <tr><th>Severity</th><th>Category</th><th>Detail</th></tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={i}>
                <td><SeverityChip severity={f.severity} /></td>
                <td className="cat">{f.category}</td>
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
  if (!last) return <div className="clean-note">No draft recorded.</div>;
  return (
    <>
      {drafts.length > 1 && (
        <div className="loop-note">{drafts.length} drafts &mdash; QA sent earlier one(s) back for revision.</div>
      )}
      <div className="decision-row">
        <DecisionChip decision={last.decision} />
        <span className="fine">draft, round {last.round}</span>
      </div>
      <p className="rationale">{last.rationale}</p>
    </>
  );
}

function QABody({ result }) {
  const events = eventsFor(result, "qa_critic");
  const revisions = events.filter((u) => u.critique_note && u.stage === "approval");
  const finals = events.filter((u) => u.approval_decision);
  const final = finals[finals.length - 1];
  const drafts = eventsFor(result, "approval").map((u) => u.approval_decision).filter(Boolean);
  const lastDraft = drafts[drafts.length - 1];

  let verdict = null;
  if (final && lastDraft) {
    verdict =
      final.approval_decision.decision === lastDraft.decision
        ? { label: "Concurred with Approval's draft", tone: "good" }
        : {
            label: `Tightened: ${lastDraft.decision.replace(/_/g, " ")} → ${final.approval_decision.decision.replace(/_/g, " ")}`,
            tone: "warn",
          };
  }
  return (
    <>
      {revisions.map((r, i) => (
        <div className="loop-note" key={i}>
          Revision requested: {r.critique_note?.required_change}
        </div>
      ))}
      {verdict && <div className={`verdict verdict-${verdict.tone}`}>{verdict.label}</div>}
      {final && (
        <div className="decision-row">
          <DecisionChip decision={final.approval_decision.decision} />
          <span className="fine">
            final{result.qa_revisions > 0 ? ` · after ${result.qa_revisions} revision round(s)` : ""}
          </span>
        </div>
      )}
      <p className="fine">
        Tighten-only by contract: QA can turn approve into escalate, or escalate into reject — never the
        reverse. A CRITICAL finding can never be silently auto-approved.
      </p>
    </>
  );
}

function PaymentBody({ result }) {
  const inv = result.invoice || {};
  if (result.stage === "paid") {
    return (
      <>
        <div className="verdict verdict-good">Paid {inv.amount} to {inv.vendor}</div>
        <p className="fine">
          Idempotency key <code>{inv.invoice_number}</code> &mdash; a retry returns the original result
          instead of paying twice. Ledger + stock updated in one atomic transaction.
        </p>
      </>
    );
  }
  if (result.stage === "escalated") {
    return (
      <>
        <div className="verdict verdict-warn">Payment blocked &mdash; escalated to a human</div>
        <p className="fine">Waiting in the Inbox for an approve / reject resolution.</p>
      </>
    );
  }
  return (
    <>
      <div className="verdict verdict-bad">Payment blocked &mdash; rejected</div>
      <p className="fine">Rejection and rationale written to the audit log. No money moved.</p>
    </>
  );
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
        const state = running ? "running" : result && i < revealed ? "done" : "pending";
        return (
          <div className={`stage-wrap`} key={stage.key}>
            <section className={`stage stage-${state}`} aria-label={stage.title}>
              <header className="stage-head">
                <span className="stage-n">{i + 1}</span>
                <div>
                  <h3>{stage.title}</h3>
                  <div className="stage-sub">{stage.sub}</div>
                </div>
              </header>
              <div className="stage-body">
                {state === "done" && result ? (
                  <Body result={result} />
                ) : (
                  <p className="stage-blurb">{AGENT_BLURBS[stage.key]}</p>
                )}
              </div>
            </section>
            {i < STAGES.length - 1 && <div className={`rail-arrow ${state === "done" ? "lit" : ""}`}>→</div>}
          </div>
        );
      })}
    </div>
  );
}

export default function PipelineView({ invoice, result, running, liveMode, onRun }) {
  const [revealed, setRevealed] = useState(0);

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
        <h2>Trace an invoice through five agents</h2>
        <p>
          Pick an invoice on the left, hit <strong>Run</strong>, and watch it move through
          Ingestion &rarr; Validation &rarr; Approval &rarr; QA/Critic &rarr; Payment. Facts are computed
          deterministically; the LLM only makes the judgment call &mdash; and a second agent checks it.
        </p>
        <StageRail result={null} running={false} revealed={0} />
        <p className="fine">
          Or use <strong>Run all</strong> to batch-process every fixture and see the summary.
        </p>
      </div>
    );
  }

  return (
    <div className="pipeline">
      <div className="run-bar">
        <div className="run-info">
          <h2>{invoice.filename}</h2>
          <div className="run-meta">
            {invoice.invoice_number && <span className="num">{invoice.invoice_number}</span>}
            <StatusChip status={invoice.status} quarantined={invoice.quarantined} />
            {result && (
              <span className="fine">
                {result.mode} · {result.duration_ms} ms · exit {result.exit_code}
              </span>
            )}
          </div>
        </div>
        <button className="btn btn-primary" onClick={onRun} disabled={running}>
          {running ? <span className="spinner" aria-hidden="true" /> : null}
          {running ? "Running…" : `Run ${liveMode ? "(live Grok)" : "(offline)"}`}
        </button>
      </div>

      {invoice.status === "paid" && !running && (
        <div className="hint-banner">
          This invoice is already in the ledger as paid &mdash; running it again will flag
          DUPLICATE_INVOICE and block a second payment. That&rsquo;s the point.
        </div>
      )}

      <StageRail result={result} running={running} revealed={revealed} />

      {result && revealed >= STAGES.length && (
        <div className={`outcome outcome-${result.decision}`}>
          <DecisionChip decision={result.decision} />
          <p>{result.rationale}</p>
        </div>
      )}

      {!result && !running && (
        <p className="fine center">No run yet for this file &mdash; hit Run to see the agent-by-agent trace.</p>
      )}
    </div>
  );
}
