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

export default function GenericScraperTab() {
  const [assets, setAssets] = useState([]);
  const [selectedAssetId, setSelectedAssetId] = useState(null);
  const [items, setItems] = useState([]);
  
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [headersJson, setHeadersJson] = useState("");
  const [jsCode, setJsCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [fallbackPrompt, setFallbackPrompt] = useState("");

  const selectedAsset = useMemo(
    () => {
      const asset = assets.find((item) => item.id === selectedAssetId) || null;
      if (asset && fallbackPrompt === "" && asset.last_status === "NEEDS_INPUT") {
        setFallbackPrompt(asset.prompt);
      }
      return asset;
    },
    [assets, selectedAssetId]
  );

  async function refreshAssets() {
    try {
      const data = await api("/api/generic/assets");
      setAssets(data.assets || []);
      if (!selectedAssetId && data.assets?.length) {
        setSelectedAssetId(data.assets[0].id);
      }
    } catch(err) {
      console.error(err);
    }
  }

  async function refreshItems(assetId = selectedAssetId) {
    if (!assetId) return;
    try {
      const data = await api(`/api/generic/assets/${assetId}/items`);
      setItems(data.items || []);
    } catch(err) {
      if (err.message !== "SERVER_OFFLINE") {
        console.error(err);
      }
    }
  }

  useEffect(() => {
    refreshAssets();
    const assetTimer = setInterval(refreshAssets, 5000);
    return () => clearInterval(assetTimer);
  }, []);

  useEffect(() => {
    refreshItems(selectedAssetId);
    const timer = setInterval(() => {
      if (selectedAssetId) refreshItems(selectedAssetId);
    }, 5000);
    return () => clearInterval(timer);
  }, [selectedAssetId]);

  async function addAsset() {
    if (!url.trim() || !prompt.trim()) return;
    setBusy(true);
    try {
      const data = await api("/api/generic/assets", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() || null, url: url.trim(), prompt: prompt.trim(), active: true, headers_json: headersJson.trim() || "{}", js_code: jsCode.trim() }),
      });
      const asset = data.asset;
      await refreshAssets();
      setSelectedAssetId(asset.id);
      
      // Auto extract
      await api(`/api/generic/assets/${asset.id}/extract`, { method: "POST" });
      await refreshAssets();
      
      setName("");
      setUrl("");
      setPrompt("");
      setHeadersJson("");
      setJsCode("");
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function startExtract(assetId) {
    setBusy(true);
    try {
      await api(`/api/generic/assets/${assetId}/extract`, { method: "POST" });
      await refreshAssets();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function stopExtract(assetId) {
    setBusy(true);
    try {
      await api(`/api/generic/assets/${assetId}/cancel`, { method: "POST" });
      await refreshAssets();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function resumeExtract(assetId) {
    if (!fallbackPrompt.trim()) return;
    setBusy(true);
    try {
      await api(`/api/generic/assets/${assetId}/resume`, { 
        method: "POST",
        body: JSON.stringify({ prompt: fallbackPrompt.trim() })
      });
      setFallbackPrompt("");
      await refreshAssets();
    } catch (err) {
      alert(err.message);
    } finally {
      setBusy(false);
    }
  }

  // Derive dynamic columns from items
  const dynamicColumns = useMemo(() => {
    const keys = new Set();
    items.forEach(item => {
      const data = item.extracted_data;
      if (Array.isArray(data)) {
        data.forEach(d => {
          if (typeof d === "object" && d !== null) {
            Object.keys(d).forEach(k => keys.add(k));
          }
        });
      } else if (typeof data === "object" && data !== null) {
        Object.keys(data).forEach(k => keys.add(k));
      }
    });
    return Array.from(keys).sort();
  }, [items]);

  // Flatten items for table rendering
  const flattenedRows = useMemo(() => {
    const rows = [];
    items.forEach(item => {
      const data = item.extracted_data;
      if (Array.isArray(data)) {
        data.forEach(d => {
          if (typeof d === "object" && d !== null) {
            rows.push({ _page_url: item.page_url, ...d });
          }
        });
      } else if (typeof data === "object" && data !== null) {
        rows.push({ _page_url: item.page_url, ...data });
      }
    });
    return rows;
  }, [items]);

  return (
    <>
      <section className="grid">
        <div className="panel">
          <h2>Add Generic Scraper</h2>
          <div className="stack">
            <div className="field">
              <label>Site URL</label>
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com" />
            </div>
            <div className="field">
              <label>Name (Optional)</label>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Sales Leads Source" />
            </div>
            <div className="field">
              <label>Extraction Prompt</label>
              <textarea 
                value={prompt} 
                onChange={(e) => setPrompt(e.target.value)} 
                placeholder="E.g. Find all email addresses and contact names for sales leads"
                rows={3}
              />
            </div>
            <div className="field">
              <label>Custom Headers / Cookies (JSON)</label>
              <textarea 
                value={headersJson} 
                onChange={(e) => setHeadersJson(e.target.value)} 
                placeholder='{"Cookie": "session_id=12345"}'
                rows={2}
              />
              <div className="mini subtle" style={{marginTop: 4}}>Optional. Used to simulate a logged-in session.</div>
            </div>
            <div className="field">
              <label>Custom JavaScript (Run before extraction)</label>
              <textarea 
                value={jsCode} 
                onChange={(e) => setJsCode(e.target.value)} 
                placeholder="document.querySelectorAll('button').forEach(b => b.click());"
                rows={2}
              />
              <div className="mini subtle" style={{marginTop: 4}}>Optional. Run scripts to click buttons or unhide elements.</div>
            </div>
            <div className="actions">
              <button className="btn" onClick={addAsset} disabled={busy || !url.trim() || !prompt.trim()}>
                <i className="bi bi-plus-circle" /> Save & Extract
              </button>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0 }}>Scraper Assets</h2>
            <span className="subtle">{assets.length} scrapers</span>
          </div>
          <div className="tableWrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>URL</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id} className={a.id === selectedAssetId ? "selected" : ""} onClick={() => setSelectedAssetId(a.id)} style={{ cursor: "pointer" }}>
                    <td><strong>{a.name}</strong></td>
                    <td><a href={a.url} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()}>{a.url}</a></td>
                    <td>
                      {a.last_status === "RUNNING" ? (
                        <button className="btn ghost danger" onClick={(e) => { e.stopPropagation(); stopExtract(a.id); }} disabled={busy}>
                          Stop Scrape
                        </button>
                      ) : (
                        <button className="btn ghost" onClick={(e) => { e.stopPropagation(); startExtract(a.id); }} disabled={busy}>
                          Extract Now
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {!assets.length && <tr><td colSpan={3} className="subtle">No scrapers yet.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {selectedAsset && (
        <section className="panel" style={{ marginTop: 18 }}>
          <div className="actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <div>
              <h2 style={{ margin: 0 }}>Results: {selectedAsset.name}</h2>
              <div className="mini">Prompt: {selectedAsset.prompt}</div>
              <div className="mini subtle" style={{marginTop: 4}}>Status: <strong>{selectedAsset.last_status || "IDLE"}</strong> - {selectedAsset.last_message || "Ready"}</div>
            </div>
            <div className="actions">
              <button className="btn secondary" onClick={() => refreshItems()} disabled={busy}>
                <i className="bi bi-arrow-clockwise" /> Refresh
              </button>
              <a className="btn" href={`${API_BASE}/api/generic/assets/${selectedAsset.id}/download.csv`} download>
                <i className="bi bi-download" /> Download CSV
              </a>
            </div>
          </div>
          
          {selectedAsset.last_status === "NEEDS_INPUT" && (
            <div className="alert warning" style={{ marginTop: 12, padding: 12, borderRadius: 8, background: "rgba(255, 170, 0, 0.1)", border: "1px solid var(--accent-warning)" }}>
              <h3 style={{ margin: "0 0 8px 0", color: "var(--accent-warning)" }}>Action Required</h3>
              <p style={{ margin: "0 0 12px 0" }}>{selectedAsset.last_message}</p>
              <div className="field">
                <label>Other Instructions</label>
                <textarea 
                  value={fallbackPrompt} 
                  onChange={(e) => setFallbackPrompt(e.target.value)} 
                  placeholder="Provide a new prompt or more context..."
                  rows={2}
                />
              </div>
              <div className="actions" style={{ marginTop: 12 }}>
                <button className="btn" onClick={() => resumeExtract(selectedAsset.id)} disabled={busy || !fallbackPrompt.trim()}>
                  Update & Resume
                </button>
                <button className="btn ghost danger" onClick={() => stopExtract(selectedAsset.id)} disabled={busy}>
                  Stop Campaign
                </button>
              </div>
            </div>
          )}

          <div className="tableWrap" style={{ marginTop: 12 }}>
            <table>
              <thead>
                <tr>
                  <th>Page URL</th>
                  {dynamicColumns.map(col => <th key={col}>{col}</th>)}
                </tr>
              </thead>
              <tbody>
                {flattenedRows.map((row, i) => (
                  <tr key={i}>
                    <td>
                      <div className="mini" style={{ maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        <a href={row._page_url} target="_blank" rel="noreferrer" title={row._page_url}>{row._page_url}</a>
                      </div>
                    </td>
                    {dynamicColumns.map(col => (
                      <td key={col}>{row[col] !== undefined && row[col] !== null ? String(row[col]) : "—"}</td>
                    ))}
                  </tr>
                ))}
                {!flattenedRows.length && (
                  <tr>
                    <td colSpan={dynamicColumns.length + 1} className="subtle">No data extracted yet.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
