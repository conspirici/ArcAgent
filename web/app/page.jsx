"use client";

import { useEffect, useMemo, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

async function api(path, options = {}) {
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
}

function formatPrice(value) {
  if (value === null || value === undefined || value === "") return "—";
  const num = Number(value);
  return Number.isFinite(num) ? `$${num.toFixed(2)}` : String(value);
}

function statusClass(value) {
  const normalized = (value || "").toLowerCase();
  if (normalized.includes("success")) return "good";
  if (normalized.includes("running")) return "warn";
  if (normalized.includes("fail")) return "bad";
  return "";
}

export default function Page() {
  const [assets, setAssets] = useState([]);
  const [products, setProducts] = useState([]);
  const [logs, setLogs] = useState([]);
  const [status, setStatus] = useState({});
  const [selectedAssetId, setSelectedAssetId] = useState(null);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const selectedAsset = useMemo(
    () => assets.find((item) => item.id === selectedAssetId) || null,
    [assets, selectedAssetId]
  );

  async function refreshAssets() {
    const data = await api("/api/assets");
    setAssets(data.assets || []);
    if (!selectedAssetId && data.assets?.length) {
      setSelectedAssetId(data.assets[0].id);
    }
  }

  async function refreshSelectedProducts(assetId = selectedAssetId) {
    if (!assetId) return;
    const data = await api(`/api/assets/${assetId}/products`);
    setProducts(data.products || []);
  }

  async function refreshStatus() {
    const data = await api("/api/status");
    setStatus(data);
  }

  async function refreshLogs() {
    const data = await api("/api/logs");
    setLogs(data.logs || []);
  }

  async function refreshAll() {
    await Promise.all([refreshAssets(), refreshStatus(), refreshLogs(), refreshSelectedProducts()]);
  }

  useEffect(() => {
    refreshAll().catch(console.error);
    const timer = setInterval(() => {
      refreshStatus().catch(() => {});
      refreshLogs().catch(() => {});
      if (selectedAssetId) {
        refreshSelectedProducts(selectedAssetId).catch(() => {});
      }
    }, 3000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedAssetId]);

  async function addAsset({ runAfter = false } = {}) {
    if (!url.trim()) return;
    setBusy(true);
    try {
      const data = await api("/api/assets", {
        method: "POST",
        body: JSON.stringify({ name: name.trim() || null, url: url.trim(), active: true, monitor_enabled: true }),
      });
      const asset = data.asset;
      await refreshAssets();
      setSelectedAssetId(asset.id);
      if (runAfter) {
        await api(`/api/assets/${asset.id}/extract`, { method: "POST", body: JSON.stringify({}) });
      }
      setName("");
      setUrl("");
      await refreshLogs();
    } finally {
      setBusy(false);
    }
  }

  async function startExtract(assetId) {
    setBusy(true);
    try {
      await api(`/api/assets/${assetId}/extract`, { method: "POST", body: JSON.stringify({}) });
      await refreshStatus();
      await refreshLogs();
    } finally {
      setBusy(false);
    }
  }

  async function toggleMonitor(asset) {
    setBusy(true);
    try {
      await api(`/api/assets/${asset.id}`, {
        method: "PATCH",
        body: JSON.stringify({ monitor_enabled: !asset.monitor_enabled }),
      });
      await refreshAssets();
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(asset) {
    setBusy(true);
    try {
      await api(`/api/assets/${asset.id}`, {
        method: "PATCH",
        body: JSON.stringify({ active: !asset.active }),
      });
      await refreshAssets();
    } finally {
      setBusy(false);
    }
  }

  async function removeAsset(assetId) {
    setBusy(true);
    try {
      await api(`/api/assets/${assetId}`, { method: "DELETE" });
      if (selectedAssetId === assetId) {
        setSelectedAssetId(null);
        setProducts([]);
      }
      await refreshAssets();
    } finally {
      setBusy(false);
    }
  }

  async function monitorNow(assetId) {
    setBusy(true);
    try {
      await api(`/api/assets/${assetId}/monitor`, {
        method: "POST",
        body: JSON.stringify({ enabled: true }),
      });
      await api(`/api/assets/${assetId}/extract`, { method: "POST", body: JSON.stringify({}) });
      await refreshAssets();
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <div className="hero">
        <div>
          <h1>ArcAgent</h1>
          <p>Minimal extraction console for ecommerce sites. Crawl, extract, monitor, export.</p>
        </div>
        <div className={`pill ${statusClass(status.status)}`}>
          <i className="bi bi-broadcast" />
          {status.message || "Idle"}
        </div>
      </div>

      <section className="grid">
        <div className="panel">
          <h2>Add Asset</h2>
          <div className="stack">
            <div className="field">
              <label>Site URL</label>
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com" />
            </div>
            <div className="field">
              <label>Name</label>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Optional asset name" />
            </div>
            <div className="actions">
              <button className="btn" onClick={addAsset} disabled={busy || !url.trim()}>
                <i className="bi bi-plus-circle" /> Save asset
              </button>
              <button className="btn secondary" onClick={() => addAsset({ runAfter: true })} disabled={busy || !url.trim()}>
                <i className="bi bi-lightning-charge" /> Save & extract
              </button>
              <button className="btn secondary" onClick={refreshAll} disabled={busy}>
                <i className="bi bi-arrow-clockwise" /> Refresh
              </button>
            </div>
            <div className="mutedBox">
              <div className="mini">Weekly monitoring runs every Sunday at 8:00 AM on the backend scheduler.</div>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0 }}>Assets</h2>
            <span className="subtle">{assets.length} tracked sites</span>
          </div>
          <div className="tableWrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>URL</th>
                  <th>State</th>
                  <th>Monitor</th>
                  <th>Products</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((asset) => (
                  <tr key={asset.id} style={{ background: asset.id === selectedAssetId ? "#fafafa" : "transparent" }}>
                    <td>
                      <div className="productTitle">{asset.name || "Unnamed"}</div>
                      <div className="mini">Last run: {asset.last_run_at || "—"}</div>
                    </td>
                    <td>
                      <a href={asset.url} target="_blank" rel="noreferrer">
                        {asset.url}
                      </a>
                    </td>
                    <td>
                      <span className={`pill ${asset.last_status === "SUCCESS" ? "good" : asset.last_status === "FAILED" ? "bad" : ""}`}>
                        {asset.active ? "active" : "paused"}
                      </span>
                    </td>
                    <td>
                      <button className="btn ghost" onClick={() => toggleMonitor(asset)} disabled={busy}>
                        {asset.monitor_enabled ? "Enabled" : "Disabled"}
                      </button>
                    </td>
                    <td>{asset.last_product_count || 0}</td>
                    <td>
                      <div className="actions">
                        <button className="btn secondary" onClick={() => setSelectedAssetId(asset.id)} disabled={busy}>
                          View
                        </button>
                        <button className="btn" onClick={() => startExtract(asset.id)} disabled={busy}>
                          Extract
                        </button>
                        <a className="btn ghost" href={`${API_BASE}/api/assets/${asset.id}/download.csv`} target="_blank" rel="noreferrer">
                          CSV
                        </a>
                        <button className="btn ghost" onClick={() => toggleActive(asset)} disabled={busy}>
                          {asset.active ? "Disable" : "Enable"}
                        </button>
                        <button className="btn ghost" onClick={() => removeAsset(asset.id)} disabled={busy}>
                          Remove
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="split">
        <div className="panel">
          <div className="actions" style={{ justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0 }}>{selectedAsset ? selectedAsset.name || selectedAsset.url : "Products"}</h2>
            {selectedAsset ? (
              <div className="actions">
                <button className="btn" onClick={() => startExtract(selectedAsset.id)} disabled={busy}>
                  <i className="bi bi-lightning-charge" /> Extract
                </button>
                <button className="btn secondary" onClick={() => monitorNow(selectedAsset.id)} disabled={busy}>
                  <i className="bi bi-calendar-week" /> Monitor now
                </button>
              </div>
            ) : null}
          </div>
          {selectedAsset ? (
            <div className="tableWrap">
              <table>
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Price</th>
                    <th>Discount</th>
                    <th>Stock</th>
                    <th>Images</th>
                  </tr>
                </thead>
                <tbody>
                  {products.map((product) => (
                    <tr key={product.id}>
                      <td>
                        <div className="productTitle">{product.product_name || "Unnamed product"}</div>
                        <div className="mini">
                          <a href={product.product_url} target="_blank" rel="noreferrer">
                            {product.product_url}
                          </a>
                        </div>
                        {product.description ? <div className="mini">{product.description}</div> : null}
                      </td>
                      <td>{formatPrice(product.price)}</td>
                      <td>
                        {product.has_discount ? (
                          <div className="stack" style={{ gap: 4 }}>
                            <span className="pill good">Yes</span>
                            <span className="mini">Original: {formatPrice(product.original_price)}</span>
                            <span className="mini">Sale: {formatPrice(product.discounted_price)}</span>
                          </div>
                        ) : (
                          <span className="pill">No</span>
                        )}
                      </td>
                      <td>{product.stock_status || "unknown"}</td>
                      <td>{(product.image_urls || []).length}</td>
                    </tr>
                  ))}
                  {!products.length ? (
                    <tr>
                      <td colSpan={5} className="subtle">
                        No products yet. Click Extract to start.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="subtle">Select an asset to inspect extracted products.</div>
          )}
        </div>

        <div className="panel">
          <h2>Live Logs</h2>
          <div className="logBox">
            {logs.length ? (
              logs
                .slice()
                .reverse()
                .map((entry, index) => (
                  <div className="logLine" key={`${entry.timestamp}-${index}`}>
                    <span>{entry.timestamp}</span>
                    <span>{entry.level}</span>
                    <span>{entry.message}</span>
                  </div>
                ))
            ) : (
              <div className="subtle">No logs yet.</div>
            )}
          </div>
        </div>
      </section>
    </main>
  );
}
