// Per-agent visual identity: a colour + a simple line icon each, so the
// five-step pipeline reads as a journey you can *see* progress through
// (indigo → blue → teal → amber → emerald). Icons are inline SVG (feather
// style) so there's no icon dependency to ship.

const stroke = {
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
};

function Svg({ children }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" {...stroke}>
      {children}
    </svg>
  );
}

// Read the invoice — a document
const IngestionIcon = () => (
  <Svg>
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <polyline points="14 2 14 8 20 8" />
    <line x1="8" y1="13" x2="16" y2="13" />
    <line x1="8" y1="17" x2="14" y2="17" />
  </Svg>
);

// Check the facts — a magnifier
const ValidationIcon = () => (
  <Svg>
    <circle cx="11" cy="11" r="7" />
    <line x1="21" y1="21" x2="16.65" y2="16.65" />
  </Svg>
);

// Decide — a signed-off square
const ApprovalIcon = () => (
  <Svg>
    <polyline points="9 11 12 14 22 4" />
    <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
  </Svg>
);

// Double-check — a shield with a tick
const QAIcon = () => (
  <Svg>
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
    <polyline points="9 12 11 14 15 10" />
  </Svg>
);

// Pay or hold — a card
const PaymentIcon = () => (
  <Svg>
    <rect x="2" y="5" width="20" height="14" rx="2" />
    <line x1="2" y1="10" x2="22" y2="10" />
  </Svg>
);

export const AGENTS = {
  ingestion: { color: "#6366f1", Icon: IngestionIcon },
  validation: { color: "#2563eb", Icon: ValidationIcon },
  approval: { color: "#0891b2", Icon: ApprovalIcon },
  qa_critic: { color: "#d97706", Icon: QAIcon },
  finalize: { color: "#059669", Icon: PaymentIcon },
};
