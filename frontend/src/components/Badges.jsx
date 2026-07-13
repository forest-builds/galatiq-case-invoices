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
  escalate_to_human: { label: "Hold for review", tone: "warn" },
};

// Plain, one-line meaning of each decision — no policy jargon.
export const DECISION_SENTENCE = {
  approve: "Clear to pay.",
  reject: "Do not pay this invoice.",
  escalate_to_human: "Needs a person to decide.",
};

// Raw finding categories → friendly labels a reviewer can read at a glance.
export const CATEGORY_LABELS = {
  DUPLICATE_INVOICE: "Duplicate",
  STOCK_EXCEEDED: "Not enough stock",
  FRAUD_SIGNAL: "Fraud warning",
  DATA_INTEGRITY: "Missing/unreadable data",
  CURRENCY_MISMATCH: "Foreign currency",
  MATH_MISMATCH: "Totals don't add up",
  PRICE_DEVIATION: "Unusual price",
  UNKNOWN_ITEM: "Unknown item",
};

// Same severity the backend assigns each category (core/agents/validation.py)
// — lets a reason chip be genuinely red for a blocking problem and amber for
// something that just needs a look, instead of painting every escalation
// the same colour.
export const CATEGORY_SEVERITY = {
  DATA_INTEGRITY: "CRITICAL",
  UNKNOWN_ITEM: "CRITICAL",
  STOCK_EXCEEDED: "CRITICAL",
  CURRENCY_MISMATCH: "CRITICAL",
  DUPLICATE_INVOICE: "CRITICAL",
  MATH_MISMATCH: "WARNING",
  FRAUD_SIGNAL: "WARNING",
  PRICE_DEVIATION: "WARNING",
};

export function friendlyCategory(category) {
  if (!category) return "";
  if (CATEGORY_LABELS[category]) return CATEGORY_LABELS[category];
  // Unknown enum → Title Case fallback.
  return String(category)
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function decisionShort(decision) {
  return (DECISION_META[decision] || { label: decision || "—" }).label;
}

export function decisionSentence(decision) {
  return DECISION_SENTENCE[decision] || "";
}

// Friendly finding label as primary text; raw enum kept as a small muted tag.
export function FindingLabel({ category }) {
  if (!category) return null;
  return (
    <span className="finding-label">
      <span>{friendlyCategory(category)}</span>
      <code className="enum-tag">{category}</code>
    </span>
  );
}

// Compact reason chip for the inbox / scan views. Coloured by the finding's
// real severity — critical/blocking reasons read red, judgment-call reasons
// read amber — not a single colour for every escalation.
export function ReasonChip({ category }) {
  if (!category) return null;
  const tone = CATEGORY_SEVERITY[category] === "CRITICAL" ? "bad" : "warn";
  return (
    <span className={`chip chip-solid chip-solid-${tone}`} title={category}>
      {friendlyCategory(category)}
    </span>
  );
}

export function StatusDot({ status, quarantined }) {
  const tone = quarantined ? "muted" : (STATUS_META[status] || STATUS_META.unprocessed).tone;
  return <span className={`dot dot-${tone}`} aria-hidden="true" />;
}

// The verdict chips (status / decision) are the primary signal on a card, so
// they're solid fills, not soft tints — the same idle/pay-green/review-amber
// /reject-red family used everywhere else, just turned up.
export function StatusChip({ status, quarantined }) {
  const meta = quarantined ? STATUS_META.quarantined : STATUS_META[status] || STATUS_META.unprocessed;
  return <span className={`chip chip-solid chip-solid-${meta.tone}`}>{meta.label}</span>;
}

export function DecisionChip({ decision }) {
  if (!decision) return <span className="chip chip-solid chip-solid-idle">&mdash;</span>;
  const meta = DECISION_META[decision] || { label: decision, tone: "idle" };
  return <span className={`chip chip-solid chip-solid-${meta.tone}`}>{meta.label}</span>;
}

export function SeverityChip({ severity }) {
  const tone = { CRITICAL: "bad", WARNING: "warn", INFO: "info" }[severity] || "idle";
  return <span className={`chip chip-${tone} chip-sm`}>{severity}</span>;
}
