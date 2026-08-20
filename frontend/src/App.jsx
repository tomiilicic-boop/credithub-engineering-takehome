import React, { useCallback, useEffect, useState } from "react";
import "./styles.css";

const WEBHOOK_TOKEN = "dev-webhook-secret";

const ngn = new Intl.NumberFormat("en-NG", {
  style: "currency",
  currency: "NGN",
  maximumFractionDigits: 2,
});

const LOAN_LABEL = { active: "Active", paid_off: "Paid off", cancelled: "Cancelled", written_off: "Written off" };
const PAY_LABEL = { pending: "Pending", applied: "Applied", rejected: "Rejected" };

const formatDate = (value) => value
  ? new Intl.DateTimeFormat("en-NG", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value))
  : "—";

// SVG Icons for extra polish
const Icons = {
  CreditCard: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <rect x="1" y="4" width="22" height="16" rx="2" ry="2"></rect>
      <line x1="1" y1="10" x2="23" y2="10"></line>
    </svg>
  ),
  Zap: () => (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon>
    </svg>
  ),
  Refresh: () => (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="23 4 23 10 17 10"></polyline>
      <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
    </svg>
  ),
  ShieldCheck: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>
      <polyline points="9 12 11 14 15 10"></polyline>
    </svg>
  ),
  Activity: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>
    </svg>
  ),
  AlertTriangle: () => (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path>
      <line x1="12" y1="9" x2="12" y2="13"></line>
      <line x1="12" y1="17" x2="12.01" y2="17"></line>
    </svg>
  ),
  Search: () => (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8"></circle>
      <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
    </svg>
  ),
  CheckCircle: () => (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path>
      <polyline points="22 4 12 14.01 9 11.01"></polyline>
    </svg>
  ),
  Sun: () => (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="5"></circle>
      <line x1="12" y1="1" x2="12" y2="3"></line>
      <line x1="12" y1="21" x2="12" y2="23"></line>
      <line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line>
      <line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line>
      <line x1="1" y1="12" x2="3" y2="12"></line>
      <line x1="21" y1="12" x2="23" y2="12"></line>
      <line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line>
      <line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line>
    </svg>
  ),
  Moon: () => (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>
    </svg>
  )
};

export default function App() {
  const [loans, setLoans] = useState(null);
  const [events, setEvents] = useState(null);
  const [audit, setAudit] = useState(null);
  const [tab, setTab] = useState("operations");
  const [error, setError] = useState(null);
  const [note, setNote] = useState(null);
  const [busy, setBusy] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [toast, setToast] = useState(null);
  const [theme, setTheme] = useState(() => localStorage.getItem("theme") || "light");

  const toggleTheme = () => {
    const nextTheme = theme === "light" ? "dark" : "light";
    setTheme(nextTheme);
    localStorage.setItem("theme", nextTheme);
  };

  const load = useCallback(() => {
    setError(null);
    Promise.all([
      fetch("/loans").then((r) => { if (!r.ok) throw new Error(`loans HTTP ${r.status}`); return r.json(); }),
      fetch("/payment-events").then((r) => { if (!r.ok) throw new Error(`events HTTP ${r.status}`); return r.json(); }),
      fetch("/audit-log").then((r) => { if (!r.ok) throw new Error(`audit HTTP ${r.status}`); return r.json(); }),
    ])
      .then(([l, e, a]) => { setLoans(l); setEvents(e); setAudit(a); })
      .catch((err) => setError(String(err.message || err)));
  }, []);

  useEffect(load, [load]);

  const showToast = (message, type = "success") => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 4000);
  };

  // POST a synthetic payment to the webhook
  const send = async (payload) => {
    setBusy(true);
    setNote(null);
    try {
      const r = await fetch("/webhooks/payments", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Webhook-Token": WEBHOOK_TOKEN },
        body: JSON.stringify(payload),
      });
      const data = await r.json().catch(() => ({}));
      if (r.status === 501) {
        setNote("The payments webhook isn’t built yet — POST /webhooks/payments.");
      } else if (!r.ok) {
        setNote(`Webhook returned HTTP ${r.status}`);
      } else if (data.event) {
        if (data.event.status === "applied") {
          showToast(`Applied ${ngn.format(data.event.amount)} to Loan #${data.event.loan_id} (${data.event.external_ref})`, "success");
        } else {
          showToast(`Rejected ${data.event.external_ref}: ${data.event.reason || 'Not eligible'}`, "warning");
        }
      }
    } catch (e) {
      setNote(String(e));
    } finally {
      setBusy(false);
      load();
    }
  };

  const simulate = () => {
    const list = loans ?? [];
    if (!list.length) return;
    const loan = list[Math.floor(Math.random() * list.length)];
    const amount = [5000, 10000, 20000, loan.outstanding][Math.floor(Math.random() * 4)];
    send({
      external_ref: "SIM-" + crypto.randomUUID().slice(0, 8).toUpperCase(),
      loan_id: loan.id,
      amount,
      channel: "paystack",
    });
  };

  const resend = (e) =>
    send({ external_ref: e.external_ref, loan_id: e.loan_id, amount: e.amount, channel: e.channel });

  const resetDemo = async () => {
    if (!window.confirm("Reset loans, payments, and audit history to the demo data?")) return;
    setResetting(true);
    setError(null);
    try {
      const response = await fetch("/demo/reset", {
        method: "POST",
        headers: { "X-Webhook-Token": WEBHOOK_TOKEN },
      });
      if (!response.ok) throw new Error(`reset HTTP ${response.status}`);
      showToast("Demo data reset to the original seeded state.");
      await load();
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setResetting(false);
    }
  };

  const loanList = loans ?? [];
  const eventList = events ?? [];
  const auditList = audit ?? [];
  const active = loanList.filter((l) => l.status === "active");
  const outstanding = active.reduce((s, l) => s + (l.outstanding || 0), 0);
  const appliedEvents = eventList.filter((e) => e.status === "applied");
  const rejectedEvents = eventList.filter((e) => e.status === "rejected");
  const reconciledTotal = appliedEvents.reduce((sum, event) => sum + event.amount, 0);
  const failureRate = eventList.length ? Math.round((rejectedEvents.length / eventList.length) * 100) : 0;
  
  const issueGroups = Object.values(rejectedEvents.reduce((groups, event) => {
    const reason = event.reason || "Unspecified rejection";
    if (!groups[reason]) groups[reason] = { reason, count: 0, total: 0, latest: event };
    groups[reason].count += 1;
    groups[reason].total += event.amount;
    if (event.id > groups[reason].latest.id) groups[reason].latest = event;
    return groups;
  }, {})).sort((a, b) => b.count - a.count);

  const filteredEvents = eventList.filter(e => {
    if (!searchQuery) return true;
    const q = searchQuery.toLowerCase();
    return (
      e.external_ref.toLowerCase().includes(q) ||
      `loan #${e.loan_id}`.toLowerCase().includes(q) ||
      e.channel.toLowerCase().includes(q) ||
      e.status.toLowerCase().includes(q)
    );
  });

  const getInitials = (name) => {
    if (!name) return "?";
    return name.split(" ").map(n => n[0]).join("").toUpperCase().slice(0, 2);
  };

  const renderStats = (items) => (
    <div className="stats-grid">
      {items.map((item) => (
        <div className={`glass-stat-card ${item.tone || ""}`} key={item.label}>
          <div className="stat-header">
            <span className="stat-title">{item.label}</span>
            {item.icon && <span className="stat-icon-wrapper">{item.icon}</span>}
          </div>
          <div className="stat-value">{item.value}</div>
          {item.detail && <div className="stat-caption">{item.detail}</div>}
        </div>
      ))}
    </div>
  );

  const operationsView = (
    <>
      {renderStats([
        { label: "Active Loans", value: loans ? active.length : "—", icon: <Icons.CreditCard />, detail: "Currently serviced loans" },
        { label: "Total Outstanding", value: loans ? ngn.format(outstanding) : "—", icon: <Icons.Activity />, tone: "glow-indigo", detail: "Active principal & interest" },
        { label: "Payments Received", value: events ? eventList.length : "—", icon: <Icons.Zap />, detail: "Incoming gateway callbacks" },
      ])}

      <div className="glass-card feed-card">
        <div className="glass-card-header">
          <div className="header-title-group">
            <span className="card-title">Payments Feed</span>
            <span className="pulse-pill">Live Callback Queue</span>
          </div>
          <div className="header-actions">
            <div className="glass-search">
              <Icons.Search />
              <input
                type="text"
                placeholder="Search payments..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
            <button className="glass-btn primary-glow-btn" onClick={simulate} disabled={busy || !loans}>
              <Icons.Zap />
              <span>{busy ? "Processing…" : "Simulate Incoming Payment"}</span>
            </button>
          </div>
        </div>
        
        <div className="table-wrapper">
          <table className="glass-table feed-table">
            <thead>
              <tr>
                <th>Reference & Channel</th>
                <th>Target Loan</th>
                <th className="num">Amount</th>
                <th>Reconciliation Status</th>
                <th className="num">Action</th>
              </tr>
            </thead>
            <tbody>
              {events === null && !error && [0, 1, 2].map((i) => (
                <tr key={i}><td colSpan="5"><div className="glass-skeleton" /></td></tr>
              ))}
              {events && filteredEvents.map((e) => (
                <tr key={e.id} className="glass-row">
                  <td className="ref-cell">
                    <div className="ref-code">{e.external_ref}</div>
                    <div className="channel-tag">{e.channel}</div>
                  </td>
                  <td>
                    <span className="loan-pill">Loan #{e.loan_id}</span>
                  </td>
                  <td className="num amount-highlight">{ngn.format(e.amount)}</td>
                  <td>
                    <div className="status-container">
                      <span className={`glass-badge ${e.status}`}>
                        <span className="badge-dot" />
                        {PAY_LABEL[e.status] || e.status}
                      </span>
                      {e.reason && <span className="rejection-reason">{e.reason}</span>}
                    </div>
                  </td>
                  <td className="num">
                    <button className="glass-btn secondary-btn compact-btn" onClick={() => resend(e)} disabled={busy} title="Simulate rail redelivery">
                      <Icons.Refresh />
                      <span>Resend</span>
                    </button>
                  </td>
                </tr>
              ))}
              {events && filteredEvents.length === 0 && (
                <tr>
                  <td colSpan="5" className="empty-table-cell">
                    <div className="empty-state-content">
                      <Icons.CreditCard />
                      <p>No payments found matching your filter.</p>
                    </div>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="section-header-glass">
        <h3>Loan Portfolio</h3>
        <span className="section-count">{loanList.length} total loans</span>
      </div>

      <div className="glass-card">
        <div className="table-wrapper">
          <table className="glass-table">
            <thead>
              <tr>
                <th>Borrower</th>
                <th className="num">Principal</th>
                <th className="num">Total Repayable</th>
                <th className="num">Outstanding Balance</th>
                <th>Repayment Progress</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {loans === null && !error && [0, 1, 2].map((i) => (
                <tr key={i}><td colSpan="6"><div className="glass-skeleton" /></td></tr>
              ))}
              {loans && loanList.map((l) => {
                const paidPercentage = l.total_repayable ? Math.min(100, Math.round((l.total_paid / l.total_repayable) * 100)) : 0;
                return (
                  <tr key={l.id} className="glass-row">
                    <td>
                      <div className="borrower-profile">
                        <div className="avatar-circle">{getInitials(l.borrower_name)}</div>
                        <div>
                          <div className="borrower-name">{l.borrower_name}</div>
                          <div className="borrower-id">Loan ID #{l.id}</div>
                        </div>
                      </div>
                    </td>
                    <td className="num">{ngn.format(l.principal)}</td>
                    <td className="num muted-val">{ngn.format(l.total_repayable)}</td>
                    <td className="num amount-highlight">{ngn.format(l.outstanding)}</td>
                    <td className="progress-cell">
                      <div className="progress-bar-container">
                        <div className="progress-bar-fill" style={{ width: `${paidPercentage}%` }} />
                      </div>
                      <span className="progress-text">{paidPercentage}% paid</span>
                    </td>
                    <td>
                      <span className={`glass-badge loan-${l.status}`}>
                        <span className="badge-dot" />
                        {LOAN_LABEL[l.status] || l.status}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );

  const adminView = (
    <>
      {renderStats([
        { label: "Applied Payments", value: events ? appliedEvents.length : "—", detail: "Successfully reconciled", tone: "glow-emerald", icon: <Icons.CheckCircle /> },
        { label: "Rejected Payments", value: events ? rejectedEvents.length : "—", detail: "Requires attention", tone: "glow-rose", icon: <Icons.AlertTriangle /> },
        { label: "Failure Rate", value: events ? `${failureRate}%` : "—", detail: `${eventList.length} total events`, tone: failureRate ? "glow-amber" : "glow-emerald", icon: <Icons.Activity /> },
        { label: "Total Reconciled", value: events ? ngn.format(reconciledTotal) : "—", detail: "Applied value total", tone: "glow-indigo", icon: <Icons.ShieldCheck /> },
      ])}

      <div className="admin-grid-glass">
        <div className="glass-card issues-card">
          <div className="glass-card-header">
            <div>
              <span className="card-title">Rejection Audit & Issues</span>
              <div className="card-sub-caption">Grouped exception analysis</div>
            </div>
            <span className="glass-pill rose-pill">{rejectedEvents.length} exceptions</span>
          </div>

          {issueGroups.length === 0 ? (
            <div className="glass-empty-panel">
              <div className="empty-icon-emerald">
                <Icons.CheckCircle />
              </div>
              <strong>Zero Reconciliation Exceptions</strong>
              <span>All payment callbacks have reconciled seamlessly with active loans.</span>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="glass-table issues-table">
                <thead>
                  <tr>
                    <th>Rejection Reason</th>
                    <th className="num">Occurrences</th>
                    <th className="num">Affected Amount</th>
                    <th>Latest Reference</th>
                  </tr>
                </thead>
                <tbody>
                  {issueGroups.map((issue) => (
                    <tr key={issue.reason} className="glass-row">
                      <td>
                        <div className="reason-flex">
                          <span className="rose-pulse-dot" />
                          <span className="reason-text">{issue.reason}</span>
                        </div>
                      </td>
                      <td className="num highlight-rose-num">{issue.count}</td>
                      <td className="num">{ngn.format(issue.total)}</td>
                      <td className="ref-cell">
                        <span className="ref-code">{issue.latest.external_ref}</span>
                        <span className="channel-tag">Loan #{issue.latest.loan_id}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="glass-card timeline-card">
          <div className="glass-card-header">
            <div>
              <span className="card-title">Audit Log Trail</span>
              <div className="card-sub-caption">Real-time ledger events</div>
            </div>
            <span className="glass-pill count-pill">{auditList.length}</span>
          </div>

          <div className="glass-timeline">
            {audit === null && !error && [0, 1, 2].map((i) => (
              <div className="timeline-skeleton-item" key={i}><div className="glass-skeleton" /></div>
            ))}
            {auditList.length === 0 && audit !== null && (
              <div className="glass-empty-panel compact">
                <strong>No audit activity recorded yet</strong>
                <span>Transactions will populate here upon payment processing.</span>
              </div>
            )}
            {auditList.map((entry) => (
              <div className="glass-timeline-item" key={entry.id}>
                <div className={`timeline-indicator ${entry.action.includes("rejected") ? "is-rejected" : "is-applied"}`} />
                <div className="timeline-content">
                  <div className="timeline-action">{entry.action.replaceAll(".", " · ")}</div>
                  <div className="timeline-detail-text">{entry.detail || `${entry.entity} #${entry.entity_id}`}</div>
                  <div className="timeline-footer">
                    <span>{formatDate(entry.created_at)}</span>
                    <span className="actor-badge">{entry.actor}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </>
  );

  return (
    <div className="glass-app-wrapper" data-theme={theme}>
      {/* Ambient background glowing elements */}
      <div className="ambient-glow glow-1"></div>
      <div className="ambient-glow glow-2"></div>
      <div className="ambient-glow glow-3"></div>

      <div className="app-container">
        <header className="glass-navbar">
          <div className="brand-group">
            <div className="logo-icon-glass">
              <Icons.ShieldCheck />
            </div>
            <div>
              <div className="brand-row">
                <h1 className="brand-title">CreditHub</h1>
                <span className="brand-badge">Loan Servicing Engine</span>
              </div>
              <p className="brand-subtitle">Real-time payment gateway ingestion & automated loan reconciliation.</p>
            </div>
          </div>

          <div className="header-status">
            <button
              className="theme-toggle-btn reset-demo-btn"
              onClick={resetDemo}
              disabled={resetting || busy}
              title="Reset loans, payments, and audit history"
            >
              <Icons.Refresh />
              <span>{resetting ? "Resetting…" : "Reset Demo"}</span>
            </button>
            <button 
              className="theme-toggle-btn" 
              onClick={toggleTheme}
              title={`Switch to ${theme === "light" ? "Dark" : "Light"} mode`}
              aria-label="Toggle dark mode"
            >
              {theme === "light" ? <Icons.Moon /> : <Icons.Sun />}
              <span>{theme === "light" ? "Dark Mode" : "Light Mode"}</span>
            </button>
            <span className="live-indicator">
              <span className="live-dot" />
              API Connected
            </span>
          </div>
        </header>

        {error && (
          <div className="glass-alert error-alert">
            <Icons.AlertTriangle />
            <span>Connection issue: <b>{error}</b>. Please check backend status.</span>
          </div>
        )}

        {note && (
          <div className="glass-alert note-alert">
            <Icons.Zap />
            <span>{note}</span>
          </div>
        )}

        {toast && (
          <div className={`glass-toast ${toast.type}`}>
            {toast.type === "success" ? <Icons.CheckCircle /> : <Icons.AlertTriangle />}
            <span>{toast.message}</span>
          </div>
        )}

        <div className="glass-tabs-nav" aria-label="Workspace views">
          <button className={`glass-tab-btn ${tab === "operations" ? "active" : ""}`} onClick={() => setTab("operations")}>
            <Icons.Activity />
            <span>Operations</span>
            <span className="tab-badge">{eventList.length}</span>
          </button>
          <button className={`glass-tab-btn ${tab === "admin" ? "active" : ""}`} onClick={() => setTab("admin")}>
            <Icons.ShieldCheck />
            <span>Admin & Reconciliations</span>
            <span className={`tab-badge ${rejectedEvents.length ? "has-rejections" : ""}`}>
              {rejectedEvents.length || "0"}
            </span>
          </button>
        </div>

        <main className="tab-content-area">
          {tab === "operations" ? operationsView : adminView}
        </main>
      </div>
    </div>
  );
}
