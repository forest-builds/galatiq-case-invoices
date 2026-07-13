import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Sidebar from "./components/Sidebar.jsx";
import PipelineView from "./components/PipelineView.jsx";
import BatchView from "./components/BatchView.jsx";
import InboxView from "./components/InboxView.jsx";
import ReportView from "./components/ReportView.jsx";

const TABS = [
  { key: "pipeline", label: "Pipeline" },
  { key: "inbox", label: "Inbox" },
  { key: "report", label: "Report" },
];

export default function App() {
  const [status, setStatus] = useState(null);
  const [liveMode, setLiveMode] = useState(false);
  const [invoices, setInvoices] = useState([]);
  const [selected, setSelected] = useState(null);
  const [results, setResults] = useState({}); // filename -> last run result
  const [running, setRunning] = useState(false);
  const [runningAll, setRunningAll] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [batch, setBatch] = useState(null);
  const [inbox, setInbox] = useState([]);
  const [report, setReport] = useState(null);
  const [tab, setTab] = useState("pipeline");
  const [toast, setToast] = useState(null);
  const toastTimer = useRef(null);

  const notify = useCallback((kind, text) => {
    setToast({ kind, text });
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 5000);
  }, []);

  const refreshInvoices = useCallback(async () => {
    try {
      setInvoices(await api.invoices());
    } catch (e) {
      notify("error", `Could not load invoices: ${e.message}`);
    }
  }, [notify]);

  const refreshInbox = useCallback(async () => {
    try {
      setInbox(await api.inbox());
    } catch {
      /* non-fatal; badge just stays stale */
    }
  }, []);

  const refreshReport = useCallback(async () => {
    try {
      setReport(await api.escalationReport());
    } catch (e) {
      notify("error", `Could not load report: ${e.message}`);
    }
  }, [notify]);

  useEffect(() => {
    api.status().then(setStatus).catch(() => setStatus({ live_available: false }));
    refreshInvoices();
    refreshInbox();
  }, [refreshInvoices, refreshInbox]);

  useEffect(() => {
    if (tab === "report") refreshReport();
    if (tab === "inbox") refreshInbox();
  }, [tab, refreshReport, refreshInbox]);

  const runOne = useCallback(
    async (filename) => {
      setRunning(true);
      try {
        const result = await api.run(filename, !liveMode);
        setResults((prev) => ({ ...prev, [filename]: result }));
        refreshInvoices();
        refreshInbox();
      } catch (e) {
        notify("error", `Run failed: ${e.message}`);
      } finally {
        setRunning(false);
      }
    },
    [liveMode, notify, refreshInvoices, refreshInbox]
  );

  const runAll = useCallback(async () => {
    setRunningAll(true);
    try {
      const result = await api.runAll(!liveMode);
      setBatch(result);
      setTab("batch");
      refreshInvoices();
      refreshInbox();
    } catch (e) {
      notify("error", `Batch run failed: ${e.message}`);
    } finally {
      setRunningAll(false);
    }
  }, [liveMode, notify, refreshInvoices, refreshInbox]);

  const resolve = useCallback(
    async (invoiceNumber, decision) => {
      try {
        const result = await api.resolve(invoiceNumber, decision);
        notify(decision === "approve" ? "success" : "info", result.detail);
        refreshInbox();
        refreshInvoices();
      } catch (e) {
        notify("error", `Resolve failed: ${e.message}`);
      }
    },
    [notify, refreshInbox, refreshInvoices]
  );

  const selectInvoice = useCallback((filename) => {
    setSelected(filename);
    setTab("pipeline");
  }, []);

  const uploadInvoice = useCallback(
    async (file) => {
      setUploading(true);
      try {
        const row = await api.upload(file);
        await refreshInvoices();
        selectInvoice(row.filename);
        notify("success", `Added ${row.filename} — ready to run.`);
      } catch (e) {
        notify("error", `Upload failed: ${e.message}`);
      } finally {
        setUploading(false);
      }
    },
    [notify, refreshInvoices, selectInvoice]
  );

  const resetDemo = useCallback(async () => {
    try {
      await api.reset();
      setResults({});
      setBatch(null);
      setSelected(null);
      setTab("pipeline");
      refreshInvoices();
      refreshInbox();
      notify("info", "Demo reset to a fresh start.");
    } catch (e) {
      notify("error", `Reset failed: ${e.message}`);
    }
  }, [notify, refreshInvoices, refreshInbox]);

  const liveAvailable = Boolean(status?.live_available);
  const tabs = batch ? [...TABS.slice(0, 1), { key: "batch", label: "Batch" }, ...TABS.slice(1)] : TABS;

  return (
    <div className="app">
      <header className="header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">G</div>
          <div>
            <div className="brand-name">Galatiq Invoice Pipeline</div>
            <div className="brand-sub">Every payment is checked twice before money moves.</div>
          </div>
        </div>

        <nav className="tabs" aria-label="Views">
          {tabs.map((t) => (
            <button
              key={t.key}
              className={`tab ${tab === t.key ? "active" : ""}`}
              onClick={() => setTab(t.key)}
            >
              {t.label}
              {t.key === "inbox" && inbox.length > 0 && <span className="tab-badge">{inbox.length}</span>}
            </button>
          ))}
        </nav>

        <div className="mode">
          {liveAvailable ? (
            <div className="mode-toggle" role="group" aria-label="Reasoning mode">
              <button className={!liveMode ? "on" : ""} onClick={() => setLiveMode(false)}>
                Offline
              </button>
              <button className={liveMode ? "on" : ""} onClick={() => setLiveMode(true)}>
                Live Grok
              </button>
            </div>
          ) : (
            <span className="mode-pill">
              <span className="dot dot-offline" /> Offline
            </span>
          )}
          <button className="reset-link" onClick={resetDemo} title="Reset the demo to a fresh start">
            Reset demo
          </button>
        </div>
      </header>

      <div className="body">
        <Sidebar
          invoices={invoices}
          selected={selected}
          onSelect={selectInvoice}
          onRunAll={runAll}
          runningAll={runningAll}
          disabled={running || runningAll}
          onUpload={uploadInvoice}
          uploading={uploading}
        />
        <main className="main">
          {tab === "pipeline" && (
            <PipelineView
              invoice={invoices.find((i) => i.filename === selected) || null}
              result={selected ? results[selected] : null}
              running={running}
              liveMode={liveMode}
              onRun={() => selected && runOne(selected)}
            />
          )}
          {tab === "batch" && batch && <BatchView batch={batch} onSelect={selectInvoice} />}
          {tab === "inbox" && <InboxView items={inbox} onResolve={resolve} />}
          {tab === "report" && <ReportView report={report} />}
        </main>
      </div>

      {toast && (
        <div className={`toast toast-${toast.kind}`} role="status">
          {toast.text}
        </div>
      )}
    </div>
  );
}
