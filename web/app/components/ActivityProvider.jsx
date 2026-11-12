"use client";

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { fetchWithAuth, getAuthToken } from './AuthProvider';
import { WS_BASE_URL } from '../apiConfig';
import { useToast } from './ToastContext';
import { RefreshCw } from './icons';

/*
 * App-wide view of background work the API process pushes live (today:
 * Competitor Intelligence scrapes over /ws/intelligence). Lives in the app
 * shell rather than on one page, so a running scrape stays visible, and its
 * completion is announced, wherever the person is.
 *
 *   const { scrapes, subscribe, noteScrapeStarted } = useActivity();
 *   scrapes: { [assetId]: { name, done, total, found } } for running scrapes
 *   subscribe(fn): receive every raw event (e.g. to insert products live)
 */

const ActivityContext = createContext(null);

export function ActivityProvider({ children }) {
  const showToast = useToast();
  const [scrapes, setScrapes] = useState({});
  const listeners = useRef(new Set());
  const scrapesRef = useRef(scrapes);
  scrapesRef.current = scrapes;

  const subscribe = useCallback((fn) => {
    listeners.current.add(fn);
    return () => listeners.current.delete(fn);
  }, []);

  // Shows a scrape as running the moment it's requested, before the
  // server's run_started event arrives.
  const noteScrapeStarted = useCallback((assetId, name) => {
    setScrapes((prev) => (prev[assetId] ? prev : { ...prev, [assetId]: { name, done: 0, total: null, found: 0 } }));
  }, []);

  // Pick up a scrape that was already running when the app loaded.
  useEffect(() => {
    let cancelled = false;
    fetchWithAuth('/api/status')
      .then((res) => (res.ok ? res.json() : null))
      .then((state) => {
        if (cancelled || state?.status !== 'running' || !state.asset_id) return;
        setScrapes((prev) => ({
          ...prev,
          [state.asset_id]: { name: state.asset_name, done: state.done || 0, total: state.total ?? null, found: 0 },
        }));
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let socket;
    let reconnectTimer;
    let cancelled = false;

    const handle = (msg) => {
      const id = msg.asset_id;
      if (msg.type === 'run_started') {
        setScrapes((prev) => ({ ...prev, [id]: { name: msg.asset_name || prev[id]?.name, done: 0, total: null, found: 0 } }));
      } else if (msg.type === 'run_progress') {
        setScrapes((prev) => ({
          ...prev,
          [id]: { ...(prev[id] || { name: null, found: 0 }), done: msg.done, total: msg.total },
        }));
      } else if (msg.type === 'product' && msg.run_id) {
        setScrapes((prev) => (prev[id] ? { ...prev, [id]: { ...prev[id], found: prev[id].found + 1 } } : prev));
      } else if (msg.type === 'run_finished') {
        const name = msg.asset_name || scrapesRef.current[id]?.name || 'Store';
        setScrapes((prev) => {
          const next = { ...prev };
          delete next[id];
          return next;
        });
        if (msg.status === 'success') {
          const changed = msg.changed_count ?? 0;
          showToast(`${name} scraped: ${msg.extracted_count ?? 0} products${changed ? `, ${changed} changed` : ''}`, 'success');
        } else {
          showToast(`${name}: the scrape didn't finish. Try again from Competitor Intelligence.`, 'error');
        }
      }
      listeners.current.forEach((fn) => fn(msg));
    };

    const connect = async () => {
      try {
        const token = await getAuthToken();
        if (cancelled) return;
        socket = new WebSocket(`${WS_BASE_URL}/ws/intelligence?token=${encodeURIComponent(token)}`);
        socket.onmessage = (event) => {
          let msg;
          try { msg = JSON.parse(event.data); } catch { return; }
          handle(msg);
        };
        socket.onclose = () => {
          if (!cancelled) reconnectTimer = setTimeout(connect, 3000);
        };
        socket.onerror = () => socket.close();
      } catch {
        if (!cancelled) reconnectTimer = setTimeout(connect, 3000);
      }
    };

    connect();
    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      if (socket) socket.close();
    };
  }, [showToast]);

  return (
    <ActivityContext.Provider value={{ scrapes, subscribe, noteScrapeStarted }}>
      {children}
    </ActivityContext.Provider>
  );
}

export function useActivity() {
  const value = useContext(ActivityContext);
  if (!value) throw new Error('useActivity must be used within ActivityProvider');
  return value;
}

const progressLabel = ({ done, total }) => (total ? `${Math.min(done, total)} / ${total}` : 'finding products…');

/** Pulsing dot for a nav item whose area has work running. */
export function LiveDot({ label }) {
  return <span className="live-dot" role="status" aria-label={label} title={label} />;
}

/** Top-bar pill: what's running right now, with progress; opens its page. */
export function ActivityPill() {
  const { scrapes } = useActivity();
  const router = useRouter();
  const running = Object.values(scrapes);
  if (running.length === 0) return null;

  const [first] = running;
  const pct = first.total ? Math.min(100, Math.round((first.done / first.total) * 100)) : null;
  const extra = running.length > 1 ? ` +${running.length - 1} more` : '';

  return (
    <button
      type="button"
      className="activity-pill"
      onClick={() => router.push('/intelligence')}
      title="Open Competitor Intelligence"
    >
      <RefreshCw size={13} className="spin-animation" />
      <span className="activity-pill-text">
        Scraping <strong>{first.name || 'store'}</strong>{extra}
        <span className="activity-pill-count">{progressLabel(first)}</span>
      </span>
      <span className="activity-pill-track" aria-hidden="true">
        <span
          className={`activity-pill-bar${pct === null ? ' is-indeterminate' : ''}`}
          style={pct === null ? undefined : { width: `${pct}%` }}
        />
      </span>
    </button>
  );
}
