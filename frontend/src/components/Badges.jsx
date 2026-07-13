export const STATUS_META = {
  paid: { label: "Paid", tone: "good" },
  approved: { label: "Approved", tone: "good" },
  escalated: { label: "Escalated", tone: "warn" },
  rejected: { label: "Rejected", tone: "bad" },
  quarantined: { label: "Quarantined", tone: "muted" },
  unprocessed: { label: "Not run", tone: "idle" },
};

export const DECISION_META = {
  approve: { label: "Approve", tone: "good" },
  reject: { label: "Reject", tone: "bad" },
  escalate_to_human: { label: "Escalate to human", tone: "warn" },
};

export function StatusDot({ status, quarantined }) {
  const tone = quarantined ? "muted" : (STATUS_META[status] || STATUS_META.unprocessed).tone;
  return <span className={`dot dot-${tone}`} aria-hidden="true" />;
}

export function StatusChip({ status, quarantined }) {
  const meta = quarantined ? STATUS_META.quarantined : STATUS_META[status] || STATUS_META.unprocessed;
  return <span className={`chip chip-${meta.tone}`}>{meta.label}</span>;
}

export function DecisionChip({ decision }) {
  if (!decision) return <span className="chip chip-idle">&mdash;</span>;
  const meta = DECISION_META[decision] || { label: decision, tone: "idle" };
  return <span className={`chip chip-${meta.tone}`}>{meta.label}</span>;
}

export function SeverityChip({ severity }) {
  const tone = { CRITICAL: "bad", WARNING: "warn", INFO: "info" }[severity] || "idle";
  return <span className={`chip chip-${tone} chip-sm`}>{severity}</span>;
}
