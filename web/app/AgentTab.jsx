"use client";

import { useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

async function api(path, options = {}) {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(text || `Request failed: ${res.status}`);
    }
    return res.headers.get("content-type")?.includes("text/csv") ? res : res.json();
  } catch (err) {
    if (err.name === "TypeError" && err.message === "Failed to fetch") {
      throw new Error("SERVER_OFFLINE");
    }
    throw err;
  }
}

export default function AgentTab() {
  const [domain, setDomain] = useState("");
  const [depth, setDepth] = useState(1);
  const [prompt, setPrompt] = useState("");
  const [cookies, setCookies] = useState("");
  const [busy, setBusy] = useState(false);
  
  const [status, setStatus] = useState({ is_running: false, metrics: {} });
  const [leads, setLeads] = useState([]);

  async function fetchStatus() {
    try {
      const data = await api("/api/swarm/status");
      setStatus(data);
    } catch(err) {
      // ignore offline errors quietly for interval
    }
  }

  async function fetchLeads() {
    try {
      const data = await api("/api/swarm/leads");
      setLeads(data.leads || []);
    } catch(err) {}
  }

  useEffect(() => {
    fetchStatus();
    fetchLeads();
    const timer = setInterval(() => {
      fetchStatus();
      fetchLeads();
    }, 3000);
    return () => clearInterval(timer);
  }, []);

  async function deploySwarm() {
    if (!domain.trim()) return;
    setBusy(true);
    try {
      await api("/api/swarm/start", {
        method: "POST",
        body: JSON.stringify({
          domain: domain.trim(),
          depth: parseInt(depth) || 0,
          prompt: prompt.trim(),
          cookies: cookies.trim() || "{}"
        })
      });
      await fetchStatus();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function haltSwarm() {
    setBusy(true);
    try {
      await api("/api/swarm/stop", { method: "POST" });
      await fetchStatus();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  const dynamicColumns = useMemo(() => {
    const keys = new Set();
    leads.forEach(lead => {
      if (typeof lead.data === "object" && lead.data !== null) {
        Object.keys(lead.data).forEach(k => keys.add(k));
      }
    });
    return Array.from(keys).sort();
  }, [leads]);

  return (
    <div className="stack">
      {/* Header section with telemetry */}
      <div className="panel" style={{ padding: "32px", backgroundImage: "radial-gradient(ellipse at top, rgba(59, 130, 246, 0.1), transparent 70%)" }}>
        <div className="actions" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: "32px" }}>
          <h1 style={{ margin: 0, fontSize: "1.8rem", background: "linear-gradient(90deg, #fff, #94a3b8)", WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent" }}>
            <i className="bi bi-cpu" style={{ marginRight: 8, color: "var(--accent)" }}></i>
            Multi-Agent Swarm Command
          </h1>
          <div className={`pill ${status.is_running ? "good" : "bad"}`} style={{ padding: "8px 16px", fontSize: "0.9rem" }}>
            {status.is_running ? (
              <><i className="bi bi-activity"></i> SWARM ACTIVE</>
            ) : (
              <><i className="bi bi-slash-circle"></i> SYSTEM IDLE</>
            )}
          </div>
        </div>

        <div className="statsGrid">
          <div className="statCard">
            <div className="statLabel">Domains Queued</div>
            <div className="statValue" style={{ background: "linear-gradient(90deg, #4ade80, #3b82f6)", WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent" }}>
              {status.metrics?.pending_domains || 0}
            </div>
            <div className="mini">Discovery Phase</div>
          </div>
          <div className="statCard">
            <div className="statLabel">URLs Queued</div>
            <div className="statValue" style={{ background: "linear-gradient(90deg, #3b82f6, #8b5cf6)", WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent" }}>
              {status.metrics?.pending_urls || 0}
            </div>
            <div className="mini">Extraction Phase</div>
          </div>
          <div className="statCard">
            <div className="statLabel">Total Leads</div>
            <div className="statValue" style={{ background: "linear-gradient(90deg, #f59e0b, #ef4444)", WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent" }}>
              {status.metrics?.total_leads || 0}
            </div>
            <div className="mini">Successfully Extracted</div>
          </div>
        </div>
      </div>

      <div className="grid">
        {/* Control Panel */}
        <div className="panel">
          <h2>Mission Control</h2>
          
          <div className="stack">
            <div className="field">
              <label>Root Target Domain</label>
              <input 
                placeholder="e.g. example.com" 
                value={domain} 
                onChange={e => setDomain(e.target.value)}
                disabled={status.is_running}
              />
            </div>

            <div className="field">
              <label>Recursion Depth (0 = Stay on target, 1+ = Follow links)</label>
              <input 
                type="number"
                min="0"
                max="5"
                value={depth} 
                onChange={e => setDepth(e.target.value)}
                disabled={status.is_running}
              />
            </div>

            <div className="field">
              <label>Extraction Instructions (Optional)</label>
              <textarea 
                style={{ minHeight: "100px", resize: "vertical" }} 
                placeholder="Leave blank for default lead extraction. Or provide custom extraction prompt..."
                value={prompt}
                onChange={e => setPrompt(e.target.value)}
                disabled={status.is_running}
              />
            </div>

            <div className="field">
              <label>Session Cookies (Optional JSON)</label>
              <textarea 
                style={{ minHeight: "60px", resize: "vertical", fontFamily: "monospace", fontSize: "0.85rem" }} 
                placeholder='{"Cookie": "session=123"}'
                value={cookies}
                onChange={e => setCookies(e.target.value)}
                disabled={status.is_running}
              />
            </div>

            <div style={{ marginTop: "12px" }}>
              {!status.is_running ? (
                <button className="btn" style={{ width: "100%", padding: "16px", fontSize: "1.1rem", background: "linear-gradient(90deg, #3b82f6, #8b5cf6)", border: "none" }} onClick={deploySwarm} disabled={busy || !domain.trim()}>
                  <i className="bi bi-rocket-takeoff" /> DEPLOY SWARM
                </button>
              ) : (
                <button className="btn" style={{ width: "100%", padding: "16px", fontSize: "1.1rem", background: "linear-gradient(90deg, #ef4444, #f97316)", border: "none" }} onClick={haltSwarm} disabled={busy}>
                  <i className="bi bi-sign-stop" /> HALT OPERATION
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Data View */}
        <div className="panel">
          <div className="actions" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: "20px" }}>
            <h2 style={{ margin: 0 }}>Extracted Intel ({leads.length})</h2>
            <a 
              className="btn secondary"
              href={`${API_BASE}/api/swarm/download.csv`} 
              download
            >
              <i className="bi bi-cloud-download" /> Export CSV
            </a>
          </div>

          <div className="tableWrap" style={{ maxHeight: "600px", overflowY: "auto" }}>
            <table>
              <thead style={{ position: "sticky", top: 0, zIndex: 1, background: "var(--panel)" }}>
                <tr>
                  <th>Domain</th>
                  <th>Source URL</th>
                  {dynamicColumns.map(col => (
                    <th key={col}>{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {leads.map(lead => (
                  <tr key={lead.id}>
                    <td>
                      <span className="pill" style={{ background: "rgba(59, 130, 246, 0.2)", color: "#60a5fa" }}>
                        {lead.domain}
                      </span>
                    </td>
                    <td style={{ maxWidth: "200px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      <a href={lead.url} target="_blank" rel="noreferrer">{lead.url}</a>
                    </td>
                    {dynamicColumns.map(col => (
                      <td key={col}>
                        {lead.data && lead.data[col] !== undefined && lead.data[col] !== null ? String(lead.data[col]) : "—"}
                      </td>
                    ))}
                  </tr>
                ))}
                {!leads.length && (
                  <tr>
                    <td colSpan={dynamicColumns.length + 2} className="subtle" style={{ padding: "32px", textAlign: "center" }}>
                      Awaiting Intel... Deploy the swarm to begin extraction.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
