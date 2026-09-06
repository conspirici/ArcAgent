"use client";

import { useState, useEffect, useMemo } from 'react';
import { ArrowDown, ExternalLink, Download } from 'lucide-react';
import { useToast } from '../components/ToastContext';
import { ListContainer, ListRow } from '../components/List';
import { Button } from '../components/Button';

export default function CompetitorIntelligence() {
  const [products, setProducts] = useState([]);
  const [allProducts, setAllProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  
  const [page, setPage] = useState(1);
  const itemsPerPage = 6;
  const [totalPages, setTotalPages] = useState(1);
  
  const [exporting, setExporting] = useState(false);
  
  // Store filter state
  const [selectedStore, setSelectedStore] = useState('All Stores');
  const [availableStores, setAvailableStores] = useState([{ id: 'all', name: 'All Stores' }]);

  const showToast = useToast();

  useEffect(() => {
    fetchStores();
  }, []);

  useEffect(() => {
    fetchData();
  }, [selectedStore]);

  const fetchStores = async () => {
    try {
      const res = await fetch('http://localhost:8000/api/assets', {credentials: 'include'});
      if (!res.ok) throw new Error("Failed to fetch stores");
      const data = await res.json();
      const storeOptions = data.assets.map(a => ({ id: a.id, name: a.name || a.url }));
      setAvailableStores([{ id: 'all', name: 'All Stores' }, ...storeOptions]);
    } catch (err) {
      showToast("Could not load stores", 'error');
    }
  };

  const fetchData = async () => {
    try {
      setLoading(true);
      setPage(1);
      
      let endpoint = 'http://localhost:8000/api/assets';
      let fetchedProducts = [];
      
      if (selectedStore === 'All Stores') {
        // Fallback for all stores - we'll just fetch from all active assets if needed, 
        // but for now let's just pick the first asset or leave it empty if no stores.
        const res = await fetch(endpoint, {credentials: 'include'});
        const data = await res.json();
        
        if (data.assets && data.assets.length > 0) {
          // Fetch products from the first asset just to show something when 'All' is selected
          const pRes = await fetch(`http://localhost:8000/api/assets/${data.assets[0].id}/products`, {credentials: 'include'});
          const pData = await pRes.json();
          fetchedProducts = pData.products || [];
        }
      } else {
        const storeId = availableStores.find(s => s.name === selectedStore)?.id;
        if (storeId) {
          const res = await fetch(`http://localhost:8000/api/assets/${storeId}/products`, {credentials: 'include'});
          const data = await res.json();
          fetchedProducts = data.products || [];
        }
      }

      setAllProducts(fetchedProducts);
      setProducts(fetchedProducts.slice(0, itemsPerPage));
      setTotalPages(Math.ceil(fetchedProducts.length / itemsPerPage) || 1);
    } catch (err) {
      showToast(err.message || "Failed to fetch products", 'error');
    } finally {
      setLoading(false);
    }
  };

  const handlePageChange = async (newPage) => {
    if (newPage < 1 || newPage > totalPages) return;
    setLoading(true);
    try {
      await new Promise(r => setTimeout(r, 300));
      setPage(newPage);
      setProducts(allProducts.slice((newPage - 1) * itemsPerPage, newPage * itemsPerPage));
    } catch (err) {
      showToast("Failed to change page", 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleLoadAll = async () => {
    setLoading(true);
    try {
      await new Promise(r => setTimeout(r, 400));
      setProducts(allProducts);
      setTotalPages(1); // Removes pagination controls since all are loaded
      setPage(1);
    } catch (err) {
      showToast("Failed to load all", 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      await new Promise(r => setTimeout(r, 800)); // simulate server generation
      
      // Client-side CSV generation for the entire filtered dataset
      const headers = ["ID", "Product Name", "Store", "Price", "Original Price", "Has Discount", "Stock Status", "URL"];
      const rows = allProducts.map(p => [
        p.id,
        `"${p.product_name}"`,
        `"${p.asset_name}"`,
        p.price,
        p.original_price,
        p.has_discount ? "Yes" : "No",
        p.stock_status,
        `"${p.product_url}"`
      ]);
      
      const csvContent = [headers.join(","), ...rows.map(r => r.join(","))].join("\n");
      const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      
      const link = document.createElement('a');
      link.setAttribute('href', url);
      link.setAttribute('download', `competitor_intelligence_${selectedStore.replace(/\s+/g, '_').toLowerCase()}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      
      showToast("Export downloaded successfully.");
    } catch (err) {
      showToast("Failed to export data", 'error');
    } finally {
      setExporting(false);
    }
  };

  const formatPrice = (val) => {
    if (val == null) return "N/A";
    return "$" + Number(val).toFixed(2);
  };

  return (
    <div className="flex-col" style={{ width: '100%' }}>
      {/* Control Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '24px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', position: 'relative' }}>
          <span className="text-sm font-semibold text-color-secondary">Store Filter:</span>
          <div style={{ position: 'relative', display: 'inline-block' }}>
            <select 
              value={selectedStore}
              onChange={(e) => setSelectedStore(e.target.value)}
              style={{
                appearance: 'none',
                WebkitAppearance: 'none',
                padding: '10px 36px 10px 16px',
                borderRadius: '4px',
                border: '1px solid var(--border-color)',
                backgroundColor: 'var(--bg-primary)',
                color: 'var(--text-primary)',
                fontSize: '14px',
                fontWeight: '500',
                outline: 'none',
                cursor: 'pointer',
                transition: 'border-color 150ms ease'
              }}
              onFocus={(e) => e.target.style.borderColor = 'var(--accent-color)'}
              onBlur={(e) => e.target.style.borderColor = 'var(--border-color)'}
            >
              {availableStores.map(store => (
                <option key={store.id} value={store.name}>{store.name}</option>
              ))}
            </select>
            <ArrowDown size={14} style={{ position: 'absolute', right: '12px', top: '50%', transform: 'translateY(-50%)', pointerEvents: 'none', color: 'var(--text-secondary)' }} />
          </div>
        </div>

        <Button 
          variant="outline" 
          onClick={handleExport}
          isLoading={exporting}
          loadingText="Exporting..."
        >
          <Download size={16} /> Export to Excel
        </Button>
      </div>

      <ListContainer 
        isLoading={loading}
        isEmpty={products.length === 0}
        emptyText="No products are currently being tracked."
        currentPage={page}
        totalPages={totalPages}
        onPageChange={handlePageChange}
        onLoadAll={handleLoadAll}
      >
        {products.map(product => (
          <ListRow 
            key={product.id} 
            id={product.id}
            renderHeader={() => (
              <>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <span className="text-base font-semibold text-color-primary truncate" title={product.product_name}>
                    {product.product_name}
                  </span>
                  <span className="text-sm font-regular text-color-secondary truncate" title={product.asset_name}>
                    {product.asset_name}
                  </span>
                </div>
                <div style={{ width: '100px', flexShrink: 0, textAlign: 'right' }}>
                  <span className="text-base font-semibold text-color-primary truncate">
                    {formatPrice(product.price)}
                  </span>
                </div>
              </>
            )}
          >
            <div className="flex-row" style={{ alignItems: 'center', justifyContent: 'space-between', marginTop: '8px', paddingBottom: '8px' }}>
              <div className="flex-row gap-6 items-center">
                {product.has_discount ? (
                  <div className="flex-row items-center gap-1">
                    <ArrowDown size={14} color="var(--text-secondary)" strokeWidth={2} />
                    <span className="text-sm font-regular text-color-secondary" style={{ textDecoration: 'line-through' }}>
                      {formatPrice(product.original_price)}
                    </span>
                  </div>
                ) : (
                  <span className="text-sm font-regular text-color-tertiary">No recent discount</span>
                )}

                <span className={`badge ${product.stock_status === 'IN_STOCK' ? 'badge-success' : 'badge-error'}`}>
                  {product.stock_status.replace('_', ' ')}
                </span>
              </div>

              <a href={product.product_url} target="_blank" rel="noopener noreferrer" style={{ textDecoration: 'none' }} onClick={(e) => e.stopPropagation()}>
                <Button variant="link" as="span">
                  View on site <ExternalLink size={14} strokeWidth={2} />
                </Button>
              </a>
            </div>
          </ListRow>
        ))}
      </ListContainer>
    </div>
  );
}
