// Display-only formatting helpers. None of these change values sent to the API.

// Source invoice IDs are inconsistent ("1002", "INV-1003", "INV 1012").
// For DISPLAY only, normalize to "INV-1002" form. Never send this to the API —
// the ledger is keyed on the raw invoice_number.
export function normalizeInvoiceId(raw) {
  if (raw == null) return "";
  const s = String(raw).trim();
  const digits = s.match(/(\d{2,})/);
  if (digits) return `INV-${digits[1]}`;
  return s;
}

// Turn amount {value, currency} (or a pre-formatted string) into "$5,000" / "5,000 EUR".
export function formatAmount(amount) {
  if (amount == null || amount === "") return "";
  if (typeof amount === "string" || typeof amount === "number") {
    const n = Number(amount);
    return Number.isFinite(n) ? `$${n.toLocaleString()}` : String(amount);
  }
  const value = amount.value;
  const currency = amount.currency;
  if (value == null) return "";
  const n = Number(value);
  const num = Number.isFinite(n) ? n.toLocaleString() : String(value);
  if (!currency || currency === "USD") return `$${num}`;
  return `${num} ${currency}`;
}

// "2h ago" style relative time; empty string if unparseable.
export function relativeTime(iso) {
  if (!iso) return "";
  const then = new Date(iso);
  const ms = then.getTime();
  if (Number.isNaN(ms)) return "";
  const secs = Math.round((Date.now() - ms) / 1000);
  if (secs < 0) return "just now";
  if (secs < 60) return "just now";
  const mins = Math.round(secs / 60);
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  return `${days}d ago`;
}
