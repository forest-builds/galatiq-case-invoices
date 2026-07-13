async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body.detail) detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  status: () => request("/api/status"),
  invoices: () => request("/api/invoices"),
  run: (filename, offline) =>
    request("/api/run", {
      method: "POST",
      body: JSON.stringify({ filename, offline }),
    }),
  runAll: (offline) =>
    request("/api/run-all", {
      method: "POST",
      body: JSON.stringify({ offline }),
    }),
  inbox: () => request("/api/inbox"),
  resolve: (invoice_number, decision) =>
    request("/api/resolve", {
      method: "POST",
      body: JSON.stringify({ invoice_number, decision }),
    }),
  escalationReport: () => request("/api/escalation-report"),
};
