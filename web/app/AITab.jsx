"use client";

import { useEffect, useState } from "react";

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

export default function AITab() {
  const [domain, setDomain] = useState("");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState({
    ok: true,
    is_running: false,
    metrics: {
      pending_domains: 0,
      processing_domains: 0,
      pending_urls: 0,
      processing_urls: 0,
      total_leads: 0,
    }
  });
  const [leads, setLeads] = useState([]);
  const [expandedLeadId, setExpandedLeadId] = useState(null);
  const [logOutput, setLogOutput] = useState("");
  
  async function fetchStatus() {
    try {
      const data = await api("/api/swarm/status");
      setStatus(data);
    } catch (err) {
      console.warn("Status fetch failed:", err);
    }
  }

  async function fetchLeads() {
    try {
      const data = await api("/api/swarm/leads");
      if (data.ok) {
        setLeads(data.leads || []);
      }
    } catch (err) {
      console.warn("Leads fetch failed:", err);
    }
  }

  useEffect(() => {
    fetchStatus();
    fetchLeads();
    const timer = setInterval(() => {
      fetchStatus();
      fetchLeads();
    }, 2000);
    return () => clearInterval(timer);
  }, []);

  const startPipeline = async () => {
    try {
      setBusy(true);
      setLogOutput("Connecting to AI Control Plane...\n");
      const res = await fetch(`${API_BASE}/api/swarm/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          domain: domain,
          depth: 1,
          prompt: prompt,
          reset: true
        }),
      });

      if (!res.ok) throw new Error("Failed to start workflow");
      
      const data = await res.json();
      setLogOutput(prev => prev + `Workflow initiated. Trace ID: ${data.job_id}\n`);
      
      // Initialize Real-Time SSE Stream for Decision Recorder
      const eventSource = new EventSource(`${API_BASE}/api/swarm/stream/${data.job_id}`);
      
      eventSource.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data);
          setLogOutput(prev => prev + `[${new Date().toISOString()}] ${parsed.event_type}: ${JSON.stringify(parsed.data)}\n`);
        } catch(e) {
          if (event.data !== "keepalive") {
            setLogOutput(prev => prev + event.data + "\n");
          }
        }
      };
      
      eventSource.onerror = (error) => {
        console.error("SSE Error:", error);
        eventSource.close();
      };
      
    } catch (e) {
      console.error(e);
      setLogOutput(prev => prev + "Error starting workflow.\n");
      setBusy(false);
    }
  };

  return (
    <>
      <div className="statsGrid" style={{ marginBottom: "20px" }}>
        <div className="statCard">
          <div className="statLabel">Domains Pending</div>
          <div className="statValue">{status.metrics.pending_domains}</div>
        </div>
        <div className="statCard">
          <div className="statLabel">URLs In Queue</div>
          <div className="statValue" style={{ color: status.metrics.pending_urls > 0 ? "#111" : "inherit" }}>
            {status.metrics.pending_urls}
          </div>
        </div>
        <div className="statCard">
          <div className="statLabel">Processing Domains</div>
          <div className="statValue" style={{ color: status.metrics.processing_domains > 0 ? "#10b981" : "inherit" }}>
            {status.metrics.processing_domains}
          </div>
        </div>
        <div className="statCard" style={{ background: "#111", color: "white" }}>
          <div className="statLabel" style={{ color: "#aaa" }}>Total Extracted Entities</div>
          <div className="statValue">{status.metrics.total_leads}</div>
        </div>
      </div>

      <section className="grid" style={{ gridTemplateColumns: "3fr 1fr", alignItems: "start" }}>
        
        <div className="stack" style={{ gap: "20px" }}>
          <div className="panel">
            <h2>Inject Seed Domain</h2>
            <div className="stack">
              <div className="field">
                <label>Target Domain URL</label>
                <input 
                  value={domain} 
                  onChange={(e) => setDomain(e.target.value)} 
                  placeholder="https://ycombinator.com" 
                />
              </div>
              <div className="field">
                <label>Custom Extraction Prompt (Optional)</label>
                <textarea 
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="e.g. Extract the names of all the founders listed on the page."
                  style={{ minHeight: "80px", fontFamily: "inherit", padding: "12px", borderRadius: "8px", border: "1px solid #ddd" }}
                />
              </div>
              <div className="actions">
                <button className="btn" onClick={startPipeline} disabled={busy || !domain.trim()}>
                  <i className="bi bi-play-fill" /> Start AI Pipeline
                </button>
              </div>
              <div className="mutedBox">
                <div className="mini">
                  The URL will be sent to the distributed scheduler. The HTTP Worker will discover pages, the Browser Worker will render them, and the LangGraph AI Platform will extract structured data.
                </div>
              </div>
            </div>
          </div>
          
          <div className="panel" style={{ background: "#1e1e1e", color: "#00ff00", fontFamily: "monospace" }}>
            <h2>Decision Recorder (AI-OS Stream)</h2>
            <div style={{ maxHeight: "300px", overflowY: "auto", whiteSpace: "pre-wrap", fontSize: "12px" }}>
              {logOutput || "Ready. Awaiting execution..."}
            </div>
          </div>

          <div className="panel">
            <div className="actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <h2 style={{ margin: 0 }}>Extracted Data</h2>
              <a className="btn ghost" href={`${API_BASE}/api/swarm/download.csv`} target="_blank" rel="noreferrer">
                <i className="bi bi-download" /> Download CSV
              </a>
            </div>
            
            <div className="tableWrap" style={{ marginTop: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th>Domain</th>
                    <th>Extracted URL</th>
                    <th>Data Preview</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.map((lead) => (
                    <tr key={lead.id}>
                      <td><strong>{lead.domain}</strong></td>
                      <td>
                        <a href={lead.url} target="_blank" rel="noreferrer" className="mini" style={{wordBreak: "break-all"}}>
                          {lead.url}
                        </a>
                      </td>
                      <td>
                        <div className="mini" style={{ maxWidth: "300px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {JSON.stringify(lead.data)}
                        </div>
                      </td>
                      <td>
                        <button className="btn ghost" onClick={() => setExpandedLeadId(expandedLeadId === lead.id ? null : lead.id)}>
                          {expandedLeadId === lead.id ? "Hide" : "View"}
                        </button>
                      </td>
                    </tr>
                  ))}
                  {leads.length === 0 && (
                    <tr>
                      <td colSpan={4} className="subtle" style={{ textAlign: "center", padding: "30px" }}>
                        No data extracted yet. Inject a seed domain to begin.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            
            {expandedLeadId && (
              <div style={{ marginTop: 20, padding: 15, background: "#f8f9fa", borderRadius: 8, border: "1px solid #ddd" }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 10 }}>
                  <h3 style={{ margin: 0, fontSize: "1rem" }}>Raw JSON Payload</h3>
                  <button className="btn ghost" style={{ padding: "4px 8px" }} onClick={() => setExpandedLeadId(null)}>Close</button>
                </div>
                <pre style={{ margin: 0, fontSize: "12px", whiteSpace: "pre-wrap", color: "#333" }}>
                  {JSON.stringify(leads.find(l => l.id === expandedLeadId)?.data, null, 2)}
                </pre>
              </div>
            )}
            
          </div>
        </div>

        <div className="panel" style={{ background: "#f8f9fa", border: "1px solid #e2e8f0" }}>
          <h2>Observability Stack</h2>
          <p className="mini subtle" style={{ marginBottom: 15 }}>Monitor the underlying infrastructure and AI pipelines in real-time.</p>
          
          <div className="stack" style={{ gap: 10 }}>
            <a href="http://localhost:15672" target="_blank" rel="noreferrer" style={{ display: "flex", alignItems: "center", gap: 10, padding: 12, background: "white", borderRadius: 8, textDecoration: "none", color: "#111", border: "1px solid #e2e8f0", fontWeight: 500 }}>
              <span style={{ fontSize: "1.2rem" }}>🐰</span>
              <div>
                <div>RabbitMQ</div>
                <div className="mini subtle">Queue Metrics</div>
              </div>
            </a>
            
            <a href="http://localhost:9001" target="_blank" rel="noreferrer" style={{ display: "flex", alignItems: "center", gap: 10, padding: 12, background: "white", borderRadius: 8, textDecoration: "none", color: "#111", border: "1px solid #e2e8f0", fontWeight: 500 }}>
              <span style={{ fontSize: "1.2rem" }}>🪣</span>
              <div>
                <div>MinIO Console</div>
                <div className="mini subtle">HTML Blob Storage</div>
              </div>
            </a>
            
            <a href="http://localhost:16686" target="_blank" rel="noreferrer" style={{ display: "flex", alignItems: "center", gap: 10, padding: 12, background: "white", borderRadius: 8, textDecoration: "none", color: "#111", border: "1px solid #e2e8f0", fontWeight: 500 }}>
              <span style={{ fontSize: "1.2rem" }}>🔍</span>
              <div>
                <div>Jaeger UI</div>
                <div className="mini subtle">Distributed Tracing</div>
              </div>
            </a>

            <a href="http://localhost:3030" target="_blank" rel="noreferrer" style={{ display: "flex", alignItems: "center", gap: 10, padding: 12, background: "white", borderRadius: 8, textDecoration: "none", color: "#111", border: "1px solid #e2e8f0", fontWeight: 500 }}>
              <span style={{ fontSize: "1.2rem" }}>📊</span>
              <div>
                <div>Grafana</div>
                <div className="mini subtle">Telemetry Dashboards</div>
              </div>
            </a>
          </div>
        </div>

      </section>
    </>
  );
}
