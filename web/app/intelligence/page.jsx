
"use client";
import React, { useState, useEffect, useCallback, useRef } from 'react';
import { RefreshCw, Plus, Loader, Trash2, Package, Download, Edit2, AlertCircle, ExternalLink, TrendingUp, TrendingDown, ChevronDown, FileSpreadsheet, Sheet, Ellipsis } from '../components/icons';
import { fetchWithAuth } from '../components/AuthProvider';
import { useActivity } from '../components/ActivityProvider';
import { AnimatedNumber, CountBadge } from '../components/live';
import Modal from '../components/Modal';
import DropdownMenu from '../components/DropdownMenu';
import { Button } from '../components/Button';
import { useToast } from '../components/ToastContext';
import { useConfirm } from '../components/ConfirmDialog';
import { apiError, friendlyError } from '../components/errors';
import { PageTourButton } from '../components/PageTour';
import { intelligenceTourSteps } from '../components/tourContent';

// Prices carry their own currency (ISO code) since change detection landed;
// older rows / sources that couldn't tell show the bare number.
const formatPrice = (amount, currency) => {
  if (amount === null || amount === undefined || amount === '') return '-';
  const value = Number(amount);
  if (Number.isNaN(value)) return '-';
  if (currency) {
    try {
      return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(value);
    } catch {
      return `${currency} ${value.toFixed(2)}`;
    }
  }
  return value.toFixed(2);
};

// Unverified reasons are either the extractor's own sentences or, for an
// unexpected failure, raw exception text (browser timeouts etc.). Show the
// former, translate the latter.
const KNOWN_REASONS = {
  'no price shown on page': 'No price shown on the page',
  'no price found on page': 'No price shown on the page',
  'not a product page': "This doesn't look like a product page",
  'llm-reported price not found on page': "The price couldn't be confirmed on the page",
};
const unverifiedReason = (reason) => {
  const text = (reason || '').trim();
  if (KNOWN_REASONS[text.toLowerCase()]) return KNOWN_REASONS[text.toLowerCase()];
  if (/time(d)?\s?out|timeout/i.test(text)) return 'The page took too long to load';
  if (/\b403\b|forbidden|captcha|blocked|access denied|cloudflare/i.test(text)) return 'The site blocked the request';
  if (/\b404\b|not found/i.test(text)) return "The page wasn't found";
  return "Couldn't read product details from this page";
};

const CHANGE_LABELS = {
  price: 'Price', stock: 'Stock', discount: 'Discount', variants: 'Variants',
  new: 'New', delisted: 'Delisted', relisted: 'Relisted',
};

const changeBadgeClass = (change) => {
  if (change.change_type === 'delisted') return 'badge-error';
  if (change.change_type === 'stock') {
    return change.new_value?.stock_status === 'in stock' ? 'badge-success' : 'badge-error';
  }
  if (change.change_type === 'new' || change.change_type === 'relisted') return 'badge-success';
  return 'badge-warning';
};

const timeAgo = (iso) => {
  if (!iso) return '';
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `on ${new Date(iso).toLocaleDateString()}`;
};

// The API names the file after the store and date; prefer the UTF-8 form
// (filename*) so store names like "Café" survive.
const filenameFromDisposition = (header) => {
  if (!header) return null;
  const encoded = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (encoded) {
    try { return decodeURIComponent(encoded[1]); } catch { /* fall through */ }
  }
  const plain = header.match(/filename="([^"]+)"/i);
  return plain ? plain[1] : null;
};

const ExportMenu = ({ disabled, busy, onExcel, onGoogleSheet }) => (
  <DropdownMenu
    trigger={({ open, toggle }) => (
      <Button variant="outline" onClick={toggle} disabled={disabled || Boolean(busy)} aria-haspopup="menu" aria-expanded={open} style={TOOLBAR_BUTTON}>
        {busy ? <Loader size={14} className="spin-animation" /> : <Download size={14} />}
        {busy === 'sheet' ? 'Creating sheet…' : busy === 'excel' ? 'Exporting…' : 'Export'}
        {!busy && <ChevronDown size={14} className="text-color-tertiary" />}
      </Button>
    )}
    items={[
      {
        label: 'Download Excel',
        hint: 'Summary, products & variants (.xlsx)',
        icon: <FileSpreadsheet size={16} className="text-color-secondary" />,
        onSelect: onExcel,
      },
      {
        label: 'Create Google Sheet',
        hint: 'New sheet in your connected Google Drive',
        icon: <Sheet size={16} style={{ color: 'var(--success-color)' }} />,
        onSelect: onGoogleSheet,
      },
    ]}
  />
);

// Toolbar controls share one compact height so the row reads as a unit.
const TOOLBAR_BUTTON = { padding: '6px 12px', fontSize: '12px' };

const Pagination = ({ currentPage, totalPages, onPageChange }) => {
  if (totalPages <= 1) return null;
  const getPages = () => {
    const pages = [];
    if (totalPages <= 5) {
      for (let i = 1; i <= totalPages; i++) pages.push(i);
    } else {
      if (currentPage <= 3) {
        pages.push(1, 2, 3, 4, 5);
      } else if (currentPage >= totalPages - 2) {
        pages.push(totalPages - 4, totalPages - 3, totalPages - 2, totalPages - 1, totalPages);
      } else {
        pages.push(currentPage - 2, currentPage - 1, currentPage, currentPage + 1, currentPage + 2);
      }
    }
    return pages;
  };

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '4px', padding: '8px', justifyContent: 'center', borderTop: '1px solid var(--border-color)', background: 'var(--bg-primary)' }}>
      <Button variant="ghost" disabled={currentPage === 1} onClick={() => onPageChange(currentPage - 1)}>&lt; Prev</Button>
      {getPages().map(p => (
        <Button 
          key={p} 
          variant={p === currentPage ? 'solid' : 'ghost'} 
          onClick={() => onPageChange(p)}
         
        >
          {p}
        </Button>
      ))}
      <Button variant="ghost" disabled={currentPage === totalPages} onClick={() => onPageChange(currentPage + 1)}>Next &gt;</Button>
    </div>
  );
};

export default function IntelligencePage() {
  const showToast = useToast();
  const confirm = useConfirm();

  const [activeTab, setActiveTab] = useState('catalog');
  const [stores, setStores] = useState([]);
  const [selectedStoreId, setSelectedStoreId] = useState('all');
  
  const [allProducts, setAllProducts] = useState([]);
  const [productsPage, setProductsPage] = useState(1);
  const productsPerPage = 6;
  
  const [allUnverified, setAllUnverified] = useState([]);
  const [unverifiedPage, setUnverifiedPage] = useState(1);
  const unverifiedPerPage = 6;

  const [allChanges, setAllChanges] = useState([]);
  const [changesPage, setChangesPage] = useState(1);
  const changesPerPage = 12;
  
  const [loading, setLoading] = useState(true);
  const [productsLoading, setProductsLoading] = useState(false);
  
  const [showAddModal, setShowAddModal] = useState(false);
  const [newStoreDomain, setNewStoreDomain] = useState('');
  const [newStoreName, setNewStoreName] = useState('');
  
  const [showEditModal, setShowEditModal] = useState(false);
  const [editingProduct, setEditingProduct] = useState(null);
  const [editForm, setEditForm] = useState({});

  // Running scrapes come from the app-wide activity feed, so this page and
  // the sidebar/top bar always agree.
  const { scrapes, subscribe, noteScrapeStarted } = useActivity();
  // Rows that just arrived or changed during a live scrape: id -> 'new' | 'updated'.
  const [freshRows, setFreshRows] = useState({});
  const freshTimers = useRef({});
  const [retryingId, setRetryingId] = useState(null);
  const [retryingAll, setRetryingAll] = useState(false);
  const [exporting, setExporting] = useState(null); // null | 'excel' | 'sheet'
  // Per-store sheet links persist on the store (last_sheet_url); an
  // All Stores sheet has no store to live on, so it's kept for the session.
  const [allStoresSheet, setAllStoresSheet] = useState(null);

  const fetchStores = useCallback(async () => {
    try {
      const res = await fetchWithAuth('/api/assets');
      if (!res.ok) throw await apiError(res, "Couldn't load stores.");
      const data = await res.json();
      setStores(data.assets || []);
    } catch (err) {
      showToast("Could not load stores", 'error');
    }
  }, [showToast]);

  const fetchProducts = useCallback(async (storeId, silent = false) => {
    try {
      if (!silent) setProductsLoading(true);
      setProductsPage(1);
      setUnverifiedPage(1);

      let fetchedProducts = [];
      let fetchedUnverified = [];
      
      if (storeId === 'all') {
        const storesRes = await fetchWithAuth('/api/assets');
        const storesData = await storesRes.json();
        if (storesData.assets && storesData.assets.length > 0) {
          const promises = storesData.assets.map(a => 
            fetchWithAuth(`/api/assets/${a.id}/products`).then(r => r.json())
          );
          const results = await Promise.all(promises);
          fetchedProducts = results.flatMap(r => r.products || []);
          
          const unverifiedPromises = storesData.assets.map(a => 
            fetchWithAuth(`/api/assets/${a.id}/unverified`).then(r => r.json())
          );
          const uResults = await Promise.all(unverifiedPromises);
          fetchedUnverified = uResults.flatMap(r => r.unverified_urls || []);
        }
      } else {
        const res = await fetchWithAuth(`/api/assets/${storeId}/products`);
        if (!res.ok) throw await apiError(res, "Couldn't load products.");
        const data = await res.json();
        fetchedProducts = data.products || [];
        
        const res2 = await fetchWithAuth(`/api/assets/${storeId}/unverified`);
        const data2 = await res2.json();
        fetchedUnverified = data2.unverified_urls || [];
      }

      setAllProducts(fetchedProducts);
      setAllUnverified(fetchedUnverified);
    } catch (err) {
      if (!silent) showToast(friendlyError(err, "Couldn't load products."), 'error');
    } finally {
      if (!silent) setProductsLoading(false);
    }
  }, [showToast]);

  const fetchChanges = useCallback(async (storeId) => {
    try {
      const qs = storeId === 'all' ? '' : `?asset_id=${storeId}`;
      const res = await fetchWithAuth(`/api/changes${qs}`);
      if (!res.ok) throw await apiError(res, "Couldn't load changes.");
      const data = await res.json();
      setAllChanges(data.changes || []);
      setChangesPage(1);
    } catch {
      // The catalog is still usable without the change feed; stay quiet.
    }
  }, []);

  useEffect(() => {
    const init = async () => {
      await fetchStores();
      await fetchProducts('all');
      setLoading(false);
    };
    init();
  }, [fetchStores, fetchProducts]);

  useEffect(() => {
    if (!loading) {
      fetchProducts(selectedStoreId);
      fetchChanges(selectedStoreId);
    }
  }, [selectedStoreId, loading, fetchProducts, fetchChanges]);

  // Live scrape progress: the backend pushes each product the instant it's
  // saved, so the list grows in place (and new/changed rows glow briefly)
  // instead of the table being replaced, which used to blow away scroll
  // position or an open edit modal. The connection itself lives in the app
  // shell (ActivityProvider), which also announces completion.
  const selectedStoreIdRef = useRef(selectedStoreId);
  useEffect(() => { selectedStoreIdRef.current = selectedStoreId; }, [selectedStoreId]);
  // Ids already on screen, read synchronously when a live product arrives.
  const productIdsRef = useRef(new Set());
  useEffect(() => { productIdsRef.current = new Set(allProducts.map(p => p.id)); }, [allProducts]);

  const markFresh = useCallback((id, kind) => {
    setFreshRows(prev => ({ ...prev, [id]: prev[id] === 'new' ? 'new' : kind }));
    clearTimeout(freshTimers.current[id]);
    freshTimers.current[id] = setTimeout(() => {
      setFreshRows(prev => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
    }, 2600);
  }, []);

  useEffect(() => () => Object.values(freshTimers.current).forEach(clearTimeout), []);

  useEffect(() => subscribe((msg) => {
    if (msg.type === 'product' && msg.product) {
      const matchesFilter = selectedStoreIdRef.current === 'all' || String(msg.asset_id) === String(selectedStoreIdRef.current);
      if (!matchesFilter) return;
      const isNew = !productIdsRef.current.has(msg.product.id);
      productIdsRef.current.add(msg.product.id);
      setAllProducts(prev => {
        const idx = prev.findIndex(p => p.id === msg.product.id);
        if (idx === -1) return [msg.product, ...prev];
        const next = [...prev];
        next[idx] = msg.product;
        return next;
      });
      markFresh(msg.product.id, isNew ? 'new' : 'updated');
    } else if (msg.type === 'run_finished') {
      fetchStores();
      // Delistings, Unverified moves and the change feed only settle at the
      // end of a run, so refresh them quietly here.
      fetchProducts(selectedStoreIdRef.current, true);
      fetchChanges(selectedStoreIdRef.current);
    } else if (msg.type === 'retry_all_finished') {
      // Retry-all runs in the background on the scraping worker.
      showToast(
        `Retried all: ${msg.extracted || 0} extracted, ${msg.still_unverified || 0} still failed`,
        msg.extracted > 0 ? 'success' : 'error',
      );
      fetchProducts(selectedStoreIdRef.current, true);
    }
  }), [subscribe, markFresh, fetchStores, fetchProducts, fetchChanges, showToast]);

  const handleAddStore = async (e, scrapeNow = false) => {
    e.preventDefault();
    if (!newStoreDomain || !newStoreName) return;
    try {
      const res = await fetchWithAuth('/api/assets', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: newStoreDomain, name: newStoreName, scrape_now: scrapeNow }),
      });
      if (!res.ok) throw await apiError(res, "Couldn't add that store.");
      await fetchStores();
      setNewStoreDomain('');
      setNewStoreName('');
      setShowAddModal(false);
      showToast(scrapeNow ? 'Store added — scraping started!' : 'Store added successfully!', 'success');
    } catch (err) {
      showToast(friendlyError(err, "Couldn't add that store."), 'error');
    }
  };

  const deleteStore = async (storeId) => {
    const store = stores.find(s => String(s.id) === String(storeId));
    const ok = await confirm({
      title: 'Delete this store?',
      message: 'The store, all its products and their price history are removed. This cannot be undone.',
      details: [['Store', store?.name], ['Website', store?.url]],
      confirmLabel: 'Delete store',
      tone: 'danger',
    });
    if (!ok) return;
    try {
      const res = await fetchWithAuth(`/api/assets/${storeId}`, { method: 'DELETE' });
      if (!res.ok) throw await apiError(res, "Couldn't delete that store.");
      showToast('Store deleted', 'success', { sound: 'delete' });
      await fetchStores();
      if (selectedStoreId === String(storeId)) {
        setSelectedStoreId('all');
      } else {
        await fetchProducts(selectedStoreId, true);
      }
    } catch (err) {
      showToast(friendlyError(err, "Couldn't delete that store."), 'error');
    }
  };

  const triggerScrape = async (storeId) => {
    try {
      const res = await fetchWithAuth(`/api/assets/${storeId}/extract`, { method: 'POST' });
      if (!res.ok) throw await apiError(res, "Couldn't start the scrape.");
      noteScrapeStarted(storeId, stores.find(st => String(st.id) === String(storeId))?.name);
      showToast('Scraping started!', 'success');
    } catch (err) {
      showToast(friendlyError(err, "Couldn't start the scrape."), 'error');
    }
  };

  const clearStoreProducts = async (storeId) => {
    const store = stores.find(s => String(s.id) === String(storeId));
    const ok = await confirm({
      title: 'Clear all products?',
      message: 'Every product saved for this store is removed. The store stays, and the next scrape finds its products again, but past price history is lost.',
      details: [['Store', store?.name]],
      confirmLabel: 'Clear products',
      tone: 'danger',
    });
    if (!ok) return;
    try {
      const res = await fetchWithAuth(`/api/assets/${storeId}/products`, { method: 'DELETE' });
      if (!res.ok) throw await apiError(res, "Couldn't clear the products.");
      showToast('Products cleared', 'success', { sound: 'delete' });
      await fetchProducts(selectedStoreId, true);
    } catch (err) {
      showToast(friendlyError(err, "Couldn't clear the products."), 'error');
    }
  };

  const deleteSingleProduct = async (id) => {
    try {
      const res = await fetchWithAuth(`/api/products/${id}`, { method: 'DELETE' });
      if (!res.ok) throw await apiError(res, "Couldn't delete that product.");
      setAllProducts(prev => prev.filter(p => p.id !== id));
      showToast('Product deleted', 'success', { sound: 'delete' });
    } catch (err) {
      showToast(friendlyError(err, "Couldn't delete that product."), 'error');
    }
  };

  const saveProductEdit = async (e) => {
    e.preventDefault();
    try {
      const payload = {
        product_name: editForm.product_name,
        price: parseFloat(editForm.price) || null,
        stock_status: editForm.stock_status,
      };
      const res = await fetchWithAuth(`/api/products/${editingProduct.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!res.ok) throw await apiError(res, "Couldn't save those changes.");
      showToast('Product updated', 'success');
      setShowEditModal(false);
      fetchProducts(selectedStoreId, true);
    } catch (err) {
      showToast(friendlyError(err, "Couldn't save those changes."), 'error');
    }
  };

  const deleteUnverified = async (id) => {
    try {
      const res = await fetchWithAuth(`/api/unverified/${id}`, { method: 'DELETE' });
      if (!res.ok) throw await apiError(res, "Couldn't remove that URL.");
      setAllUnverified(prev => prev.filter(u => u.id !== id));
      showToast('URL removed', 'success', { sound: 'delete' });
    } catch (err) {
      showToast(friendlyError(err, "Couldn't remove that URL."), 'error');
    }
  };

  const retryUnverified = async (id) => {
    setRetryingId(id);
    try {
      const res = await fetchWithAuth(`/api/unverified/${id}/retry`, { method: 'POST' });
      if (!res.ok) throw await apiError(res, "Couldn't retry that page.");
      const data = await res.json();
      if (data.status === 'extracted') {
        setAllUnverified(prev => prev.filter(u => u.id !== id));
        showToast('Product extracted successfully!', 'success');
      } else if (data.status === 'queued') {
        // Slow page: still retrying on the worker; the product (if found)
        // arrives over the live feed.
        showToast('Still working on this page. It will appear here if it succeeds.', 'success', { sound: false });
      } else {
        setAllUnverified(prev => prev.map(u => (u.id === id ? { ...u, reason: data.reason } : u)));
        showToast('Still could not extract this page', 'error');
      }
    } catch (err) {
      showToast(friendlyError(err, "Couldn't retry that page."), 'error');
    } finally {
      setRetryingId(null);
    }
  };

  const retryAllUnverified = async () => {
    if (allUnverified.length === 0) return;
    setRetryingAll(true);
    try {
      const assetIds = selectedStoreId === 'all'
        ? [...new Set(allUnverified.map(u => u.asset_id))]
        : [selectedStoreId];
      const results = await Promise.all(assetIds.map(id =>
        fetchWithAuth(`/api/assets/${id}/unverified/retry-all`, { method: 'POST' }).then(r => r.json())
      ));
      const queued = results.reduce((sum, r) => sum + (r.queued || 0), 0);
      // Runs in the background; a summary toast arrives with retry_all_finished.
      showToast(`Retrying ${queued} page${queued === 1 ? '' : 's'} in the background`, 'success', { sound: false });
    } catch (err) {
      showToast(friendlyError(err, "Couldn't retry those pages."), 'error');
    } finally {
      setRetryingAll(false);
    }
  };

  const exportQuery = selectedStoreId === 'all' ? '' : `?asset_id=${selectedStoreId}`;

  const handleExportExcel = async () => {
    setExporting('excel');
    try {
      const res = await fetchWithAuth(`/api/export/products.xlsx${exportQuery}`);
      if (!res.ok) throw await apiError(res, "Couldn't create the Excel file.");
      const blob = await res.blob();
      const filename = filenameFromDisposition(res.headers.get('Content-Disposition'))
        || `Competitor Products - ${new Date().toISOString().slice(0, 10)}.xlsx`;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      showToast(friendlyError(err, "Couldn't create the Excel file."), 'error');
    } finally {
      setExporting(null);
    }
  };

  const handleExportGoogleSheet = async () => {
    const storeId = selectedStoreId;
    setExporting('sheet');
    try {
      const res = await fetchWithAuth(`/api/export/products/google-sheet${exportQuery}`, { method: 'POST' });
      if (!res.ok) throw await apiError(res, "Couldn't create the Google Sheet.");
      const data = await res.json();
      if (storeId === 'all') {
        setAllStoresSheet({ url: data.url, at: data.created_at });
      } else {
        setStores(prev => prev.map(s => (String(s.id) === String(storeId)
          ? { ...s, last_sheet_url: data.url, last_sheet_at: data.created_at } : s)));
      }
      showToast('Google Sheet ready. Open it with the Sheet button.', 'success');
    } catch (err) {
      showToast(friendlyError(err, "Couldn't create the Google Sheet."), 'error');
    } finally {
      setExporting(null);
    }
  };

  if (loading) {
    return <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
      <Loader size={24} className="spin-animation" style={{ color: 'var(--accent-color)' }} />
    </div>;
  }

  const selectedStore = selectedStoreId === 'all' ? null : stores.find(s => String(s.id) === selectedStoreId);
  const activeScrape = selectedStore ? scrapes[selectedStore.id] : null;
  const lastSheet = selectedStore
    ? (selectedStore.last_sheet_url ? { url: selectedStore.last_sheet_url, at: selectedStore.last_sheet_at } : null)
    : allStoresSheet;

  const paginatedProducts = allProducts.slice((productsPage - 1) * productsPerPage, productsPage * productsPerPage);
  const productsTotalPages = Math.ceil(allProducts.length / productsPerPage) || 1;

  const paginatedUnverified = allUnverified.slice((unverifiedPage - 1) * unverifiedPerPage, unverifiedPage * unverifiedPerPage);
  const unverifiedTotalPages = Math.ceil(allUnverified.length / unverifiedPerPage) || 1;

  const paginatedChanges = allChanges.slice((changesPage - 1) * changesPerPage, changesPage * changesPerPage);
  const changesTotalPages = Math.ceil(allChanges.length / changesPerPage) || 1;

  const listedProducts = allProducts.filter(p => p.status !== 'DELISTED');
  const inStockCount = listedProducts.filter(p => p.stock_status === 'in stock').length;
  const outOfStockCount = listedProducts.filter(p => p.stock_status === 'out of stock').length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', overflow: 'hidden' }}>

      {/* Stat strip */}
      <div data-tour="intel-stats" className="stat-strip">
        <div className="stat-card">
          <div className={`stat-value${productsLoading ? ' is-refreshing' : ''}`}><AnimatedNumber value={listedProducts.length} /></div>
          <div className="stat-label">Listed Products</div>
        </div>
        <div className="stat-card">
          <div className={`stat-value${productsLoading ? ' is-refreshing' : ''}`}><AnimatedNumber value={inStockCount} /></div>
          <div className="stat-label">In Stock</div>
        </div>
        <div className="stat-card">
          <div className={`stat-value${productsLoading ? ' is-refreshing' : ''}`}><AnimatedNumber value={outOfStockCount} /></div>
          <div className="stat-label">Out of Stock</div>
        </div>
        <div className="stat-card">
          <div className={`stat-value${productsLoading ? ' is-refreshing' : ''}`}><AnimatedNumber value={allUnverified.length} /></div>
          <div className="stat-label">Needs Verification</div>
        </div>
      </div>

      {/* Tab bar + toolbar */}
      <div data-tour="intel-tabs" style={{
        display: 'flex', alignItems: 'center', gap: '4px', flexWrap: 'wrap',
        padding: '10px 20px', borderBottom: '1px solid var(--border-color)',
        background: 'var(--bg-primary)', flexShrink: 0,
      }}>
        <PageTourButton steps={intelligenceTourSteps} tourKey="intelligence" compact />
        <button className={`tab-btn ${activeTab === 'catalog' ? 'active' : ''}`} onClick={() => setActiveTab('catalog')}>
          Product Catalog
          <CountBadge count={allProducts.length} style={{
            marginLeft: '8px', padding: '1px 7px', borderRadius: '20px', fontSize: '11px',
            background: activeTab === 'catalog' ? 'color-mix(in srgb, var(--accent-contrast) 25%, transparent)' : 'var(--bg-tertiary)',
            color: activeTab === 'catalog' ? 'var(--accent-contrast)' : 'var(--text-tertiary)',
          }} />
        </button>
        <button className={`tab-btn ${activeTab === 'changes' ? 'active' : ''}`} onClick={() => setActiveTab('changes')}>
          Changes
          <CountBadge count={allChanges.length} style={{
            marginLeft: '8px', padding: '1px 7px', borderRadius: '20px', fontSize: '11px',
            background: activeTab === 'changes' ? 'color-mix(in srgb, var(--accent-contrast) 25%, transparent)' : 'var(--bg-tertiary)',
            color: activeTab === 'changes' ? 'var(--accent-contrast)' : 'var(--text-tertiary)',
          }} />
        </button>
        <button className={`tab-btn ${activeTab === 'verification' ? 'active' : ''}`} onClick={() => setActiveTab('verification')}>
          Needs Verification
          <CountBadge count={allUnverified.length} style={{
            marginLeft: '8px', padding: '1px 7px', borderRadius: '20px', fontSize: '11px',
            background: activeTab === 'verification' ? 'color-mix(in srgb, var(--accent-contrast) 25%, transparent)' : 'var(--bg-tertiary)',
            color: activeTab === 'verification' ? 'var(--accent-contrast)' : 'var(--text-tertiary)',
          }} />
        </button>

        <div className="toolbar-group">
          <div className="store-picker">
            <select
              value={selectedStoreId}
              onChange={(e) => setSelectedStoreId(e.target.value)}
              className="form-input"
              aria-label="Store"
            >
              <option value="all">All Stores</option>
              {stores.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <button
              type="button"
              className="store-picker-add"
              data-tour="intel-addstore"
              onClick={() => setShowAddModal(true)}
              aria-label="Add store"
              title="Add store"
            >
              <Plus size={14} />
            </button>
          </div>

          {selectedStore && (
            <Button variant="solid" onClick={() => triggerScrape(selectedStore.id)} disabled={Boolean(activeScrape)} style={TOOLBAR_BUTTON}>
              <RefreshCw size={14} className={activeScrape ? 'spin-animation' : ''} />
              {activeScrape
                ? (activeScrape.total ? `Scraping ${Math.min(activeScrape.done, activeScrape.total)} / ${activeScrape.total}` : 'Scraping...')
                : 'Scrape'}
            </Button>
          )}

          <ExportMenu
            disabled={allProducts.length === 0}
            busy={exporting}
            onExcel={handleExportExcel}
            onGoogleSheet={handleExportGoogleSheet}
          />

          {lastSheet && (
            <a
              key={lastSheet.url}
              href={lastSheet.url}
              target="_blank"
              rel="noopener noreferrer"
              className="icon-btn fade-scale-in"
              aria-label="Open the Google Sheet"
              title={`Open the Google Sheet created ${timeAgo(lastSheet.at)}`}
            >
              <Sheet size={16} style={{ color: 'var(--success-color)' }} />
            </a>
          )}

          {/* Rare and destructive: kept out of the way, one click deeper. */}
          {selectedStore && (
            <DropdownMenu
              minWidth={220}
              trigger={({ open, toggle }) => (
                <button type="button" className="icon-btn" onClick={toggle} aria-haspopup="menu" aria-expanded={open} aria-label="More store actions" title="More store actions">
                  <Ellipsis size={16} />
                </button>
              )}
              items={[
                {
                  label: 'Clear products',
                  hint: 'Remove saved products; the store stays',
                  icon: <Trash2 size={16} className="text-color-secondary" />,
                  onSelect: () => clearStoreProducts(selectedStore.id),
                },
                {
                  label: 'Delete store',
                  hint: 'Remove the store and all its data',
                  icon: <Trash2 size={16} />,
                  tone: 'danger',
                  onSelect: () => deleteStore(selectedStore.id),
                },
              ]}
            />
          )}
        </div>
      </div>

      {/* Body */}
      <div style={{ flex: 1, overflowY: 'auto', padding: '20px' }}>
        {activeTab === 'catalog' && (
          productsLoading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: '64px 0' }}>
              <Loader size={20} className="spin-animation text-color-accent" />
            </div>
          ) : allProducts.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>No products found.</div>
          ) : (
            <div style={{ border: '1px solid var(--border-color)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-primary)' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                    <th className="table-header-cell">Product</th>
                    {!selectedStore && <th className="table-header-cell">Store</th>}
                    <th className="table-header-cell">Price</th>
                    <th className="table-header-cell">Status</th>
                    <th className="table-header-cell" style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {paginatedProducts.map((p) => (
                    <tr
                      key={p.id}
                      className={`table-row${freshRows[p.id] ? ' row-fresh' : ''}${freshRows[p.id] === 'new' ? ' row-enter' : ''}`}
                      style={{ borderBottom: '1px solid var(--border-color)' }}
                    >
                      <td style={{ padding: '10px 16px' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                          {p.image_urls && p.image_urls.length > 0 ? (
                            <img src={p.image_urls[0]} alt={p.product_name} style={{ width: '40px', height: '40px', objectFit: 'cover', borderRadius: '6px', border: '1px solid var(--border-color)', flexShrink: 0 }} />
                          ) : (
                            <div style={{ width: '40px', height: '40px', borderRadius: '6px', background: 'var(--bg-tertiary)', border: '1px solid var(--border-color)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                              <Package size={18} className="text-color-tertiary" />
                            </div>
                          )}
                          <a
                            href={p.product_url} target="_blank" rel="noopener noreferrer"
                            className="text-sm font-semibold text-color-primary truncate"
                            title={p.product_name}
                            style={{ maxWidth: '320px', display: 'inline-flex', alignItems: 'center', gap: '6px', textDecoration: 'none' }}
                          >
                            {p.product_name}
                            <ExternalLink size={11} className="text-color-tertiary" style={{ flexShrink: 0 }} />
                          </a>
                        </div>
                      </td>
                      {!selectedStore && (
                        <td className="text-sm text-color-secondary" style={{ padding: '10px 16px' }}>{p.asset_name}</td>
                      )}
                      <td className="text-sm font-semibold text-color-primary" style={{ padding: '10px 16px' }}>
                        {formatPrice(p.price, p.currency)}
                        {p.has_discount && p.discount_percent ? (
                          <span className="text-xs text-color-tertiary" style={{ marginLeft: '6px', fontWeight: 400 }}>
                            up to {Math.round(p.discount_percent)}% off
                          </span>
                        ) : null}
                      </td>
                      <td style={{ padding: '10px 16px' }}>
                        {p.status === 'DELISTED' ? (
                          <span className="badge badge-error" title={p.delisted_at ? `Not found since ${new Date(p.delisted_at).toLocaleString()}` : undefined}>delisted</span>
                        ) : (
                          <span className={`badge ${p.stock_status === 'in stock' ? 'badge-success' : 'badge-error'}`}>
                            {p.stock_status || 'unknown'}
                          </span>
                        )}
                      </td>
                      <td style={{ padding: '10px 16px', textAlign: 'right' }}>
                        <div style={{ display: 'flex', gap: '2px', justifyContent: 'flex-end' }}>
                          <Button variant="ghost" onClick={() => { setEditingProduct(p); setEditForm({product_name: p.product_name, price: p.price, stock_status: p.stock_status}); setShowEditModal(true); }}>
                            <Edit2 size={12} />
                          </Button>
                          <Button variant="ghost" onClick={() => deleteSingleProduct(p.id)} style={{ color: 'var(--error-color)' }}>
                            <Trash2 size={12} />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pagination currentPage={productsPage} totalPages={productsTotalPages} onPageChange={setProductsPage} />
            </div>
          )
        )}

        {activeTab === 'changes' && (
          allChanges.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>
              No changes detected yet. Changes appear after a store's second scrape.
            </div>
          ) : (
            <div style={{ border: '1px solid var(--border-color)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-primary)' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                    <th className="table-header-cell">Detected</th>
                    {!selectedStore && <th className="table-header-cell">Store</th>}
                    <th className="table-header-cell">Product</th>
                    <th className="table-header-cell">Type</th>
                    <th className="table-header-cell">Change</th>
                  </tr>
                </thead>
                <tbody>
                  {paginatedChanges.map((c) => {
                    const oldPrice = c.old_value?.price;
                    const newPrice = c.new_value?.price;
                    const direction = c.change_type === 'price' && oldPrice != null && newPrice != null
                      ? (newPrice > oldPrice ? 'up' : 'down') : null;
                    return (
                      <tr key={c.id} className="table-row" style={{ borderBottom: '1px solid var(--border-color)' }}>
                        <td className="text-xs text-color-tertiary" style={{ padding: '10px 16px', whiteSpace: 'nowrap' }}>
                          {new Date(c.detected_at).toLocaleString()}
                        </td>
                        {!selectedStore && (
                          <td className="text-sm text-color-secondary" style={{ padding: '10px 16px' }}>{c.asset_name}</td>
                        )}
                        <td style={{ padding: '10px 16px', maxWidth: '320px' }}>
                          <a href={c.product_url} target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-color-primary truncate" style={{ display: 'block', textDecoration: 'none' }} title={c.product_name}>
                            {c.product_name || c.product_url}
                          </a>
                        </td>
                        <td style={{ padding: '10px 16px' }}>
                          <span className={`badge ${changeBadgeClass(c)}`}>{CHANGE_LABELS[c.change_type] || c.change_type}</span>
                        </td>
                        <td className="text-sm text-color-primary" style={{ padding: '10px 16px' }}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                            {direction === 'up' && <TrendingUp size={14} style={{ color: 'var(--error-color)' }} />}
                            {direction === 'down' && <TrendingDown size={14} style={{ color: 'var(--success-color)' }} />}
                            {c.summary}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <Pagination currentPage={changesPage} totalPages={changesTotalPages} onPageChange={setChangesPage} />
            </div>
          )
        )}

        {activeTab === 'verification' && (
          productsLoading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: '64px 0' }}>
              <Loader size={20} className="spin-animation text-color-accent" />
            </div>
          ) : allUnverified.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>Queue clear — nothing needs verification.</div>
          ) : (
            <div style={{ border: '1px solid var(--border-color)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-primary)' }}>
              <div style={{ padding: '10px 16px', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'flex-end', background: 'var(--bg-secondary)' }}>
                <Button variant="outline" onClick={retryAllUnverified} disabled={retryingAll}>
                  <RefreshCw size={14} className={retryingAll ? 'spin-animation' : ''} />
                  {retryingAll ? 'Retrying all...' : `Retry all (${allUnverified.length})`}
                </Button>
              </div>
              {paginatedUnverified.map(u => (
                <div key={u.id} className="table-row" style={{ padding: '14px 16px', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
                  <div style={{ overflow: 'hidden', display: 'flex', alignItems: 'center', gap: '10px' }}>
                    <div style={{ width: '32px', height: '32px', borderRadius: '8px', background: 'var(--badge-warning-bg)', color: 'var(--badge-warning-fg)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                      <AlertCircle size={16} className="icon-attention-pulse" />
                    </div>
                    <div style={{ overflow: 'hidden' }}>
                      <a href={u.url} target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-color-primary truncate" style={{ display: 'block', textDecoration: 'none' }}>
                        {u.url.replace(/^https?:\/\//, '')}
                      </a>
                      <span className="text-xs text-color-tertiary">{unverifiedReason(u.reason)}</span>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: '4px', flexShrink: 0 }}>
                    <Button variant="ghost" onClick={() => retryUnverified(u.id)} disabled={retryingId === u.id}>
                      <RefreshCw size={12} className={retryingId === u.id ? 'spin-animation' : ''} />
                    </Button>
                    <Button variant="ghost" onClick={() => deleteUnverified(u.id)} style={{ color: 'var(--error-color)' }}>
                      <Trash2 size={12} />
                    </Button>
                  </div>
                </div>
              ))}
              <Pagination currentPage={unverifiedPage} totalPages={unverifiedTotalPages} onPageChange={setUnverifiedPage} />
            </div>
          )
        )}
      </div>

      {/* Add Store Modal */}
      <Modal isOpen={showAddModal} onClose={() => setShowAddModal(false)} title="Track New Store">
        <form onSubmit={(e) => handleAddStore(e, false)} className="flex-col gap-4 mt-4">
          <div>
            <label className="text-sm font-semibold text-color-secondary" style={{ display: 'block', marginBottom: '6px' }}>Store URL</label>
            <input autoFocus type="url" placeholder="https://www.example.com" value={newStoreDomain} onChange={(e) => setNewStoreDomain(e.target.value)} required className="form-input" />
          </div>
          <div>
            <label className="text-sm font-semibold text-color-secondary" style={{ display: 'block', marginBottom: '6px' }}>Display Name</label>
            <input type="text" placeholder="e.g. My Awesome Brand" value={newStoreName} onChange={(e) => setNewStoreName(e.target.value)} required className="form-input" />
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '8px' }}>
            <Button variant="outline" type="button" onClick={() => setShowAddModal(false)}>Cancel</Button>
            <Button variant="outline" type="submit">Add Store</Button>
            <Button variant="solid" type="button" onClick={(e) => handleAddStore(e, true)}>Add &amp; Scrape</Button>
          </div>
        </form>
      </Modal>

      {/* Edit Product Modal */}
      <Modal isOpen={showEditModal} onClose={() => setShowEditModal(false)} title="Edit Product">
        <form onSubmit={saveProductEdit} className="flex-col gap-4 mt-4">
          <div>
            <label className="text-sm font-semibold text-color-secondary" style={{ display: 'block', marginBottom: '6px' }}>Product Name</label>
            <input type="text" value={editForm.product_name || ''} onChange={(e) => setEditForm({...editForm, product_name: e.target.value})} required className="form-input" />
          </div>
          <div>
            <label className="text-sm font-semibold text-color-secondary" style={{ display: 'block', marginBottom: '6px' }}>Price</label>
            <input type="number" step="0.01" value={editForm.price || ''} onChange={(e) => setEditForm({...editForm, price: e.target.value})} className="form-input" />
          </div>
          <div>
            <label className="text-sm font-semibold text-color-secondary" style={{ display: 'block', marginBottom: '6px' }}>Stock Status</label>
            <select value={editForm.stock_status || 'unknown'} onChange={(e) => setEditForm({...editForm, stock_status: e.target.value})} className="form-input">
              <option value="in stock">In Stock</option>
              <option value="out of stock">Out of Stock</option>
              <option value="unknown">Unknown</option>
            </select>
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '8px' }}>
            <Button variant="outline" type="button" onClick={() => setShowEditModal(false)}>Cancel</Button>
            <Button variant="solid" type="submit">Save</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
