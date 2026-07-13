async function readJsonOrThrow(res) {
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

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  return readJsonOrThrow(res);
}

// File uploads use multipart/form-data -- no manual Content-Type here, the
// browser sets the correct boundary itself.
async function uploadFile(path, file) {
  const body = new FormData();
  body.append("file", file);
  const res = await fetch(path, { method: "POST", body });
  return readJsonOrThrow(res);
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
  upload: (file) => uploadFile("/api/upload", file),
  result: (filename) => request(`/api/result?filename=${encodeURIComponent(filename)}`),
  reset: () => request("/api/reset", { method: "POST" }),
  resolve: (invoice_number, decision) =>
    request("/api/resolve", {
      method: "POST",
      body: JSON.stringify({ invoice_number, decision }),
    }),
  escalationReport: () => request("/api/escalation-report"),
};
