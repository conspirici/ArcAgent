"use client";
import React, { useState, useEffect, useCallback } from 'react';
import { Loader, RefreshCw, Calendar, Mail, CheckCircle2, Clock } from '../components/icons';
import { fetchWithAuth } from '../components/AuthProvider';
import { Button } from '../components/Button';
import { useToast } from '../components/ToastContext';
import { apiError, friendlyError } from '../components/errors';

function formatDateTime(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function isPast(iso) {
  if (!iso) return false;
  return new Date(iso).getTime() < Date.now();
}

function StatusPill({ ok, trueLabel, falseLabel }) {
  return (
    <span className={`badge ${ok ? 'badge-success' : 'badge-neutral'}`} style={{ fontSize: '11px', whiteSpace: 'nowrap' }}>
      {ok ? <CheckCircle2 size={10} style={{ marginRight: '4px' }} /> : <Clock size={10} style={{ marginRight: '4px' }} />}
      {ok ? trueLabel : falseLabel}
    </span>
  );
}

function MeetingRow({ meeting }) {
  const past = isPast(meeting.starts_at);
  return (
    <tr className="table-row" style={{ borderBottom: '1px solid var(--border-color)', opacity: past ? 0.7 : 1 }}>
      <td style={{ padding: '12px 16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div style={{
            width: '32px', height: '32px', borderRadius: '50%', flexShrink: 0,
            background: 'var(--bg-tertiary)', color: 'var(--text-secondary)',
            display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '12px', fontWeight: 700,
          }}>
            {(meeting.contact_label || '?').charAt(0).toUpperCase()}
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="text-sm font-semibold text-color-primary truncate" style={{ maxWidth: '220px' }}>{meeting.contact_label}</div>
            <div className="text-xs text-color-secondary">{meeting.entity_type === 'LEAD' ? 'Lead' : 'Client'} · {meeting.contact_id}</div>
          </div>
        </div>
      </td>
      <td style={{ padding: '12px 16px' }}>
        <div style={{ fontSize: '13px', color: 'var(--text-primary)' }}>{formatDateTime(meeting.starts_at)}</div>
        {meeting.ends_at && <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>ends {formatDateTime(meeting.ends_at)}</div>}
      </td>
      <td style={{ padding: '12px 16px' }}>{meeting.organizer_email || '—'}</td>
      <td style={{ padding: '12px 16px' }}>
        <StatusPill ok={!!meeting.brief_generated_at} trueLabel="Brief sent" falseLabel="No brief yet" />
      </td>
      <td style={{ padding: '12px 16px' }}>
        <StatusPill ok={!!meeting.notes_processed_at} trueLabel="Notes scanned" falseLabel="Pending" />
      </td>
    </tr>
  );
}

export default function MeetingsPage() {
  const showToast = useToast();
  const [meetings, setMeetings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('upcoming');

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      const res = await fetchWithAuth('/api/setup/meetings');
      if (!res.ok) throw await apiError(res, "Couldn't load meetings.");
      setMeetings(await res.json());
    } catch (err) {
      showToast(friendlyError(err, "Couldn't load meetings."), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const filtered = meetings.filter(m => filter === 'all' ? true : filter === 'upcoming' ? !isPast(m.starts_at) : isPast(m.starts_at));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', overflow: 'hidden' }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: '4px',
        padding: '10px 20px', borderBottom: '1px solid var(--border-color)',
        background: 'var(--bg-primary)', flexShrink: 0,
      }}>
        {[
          { key: 'upcoming', label: 'Upcoming' },
          { key: 'past', label: 'Past' },
          { key: 'all', label: 'All' },
        ].map(tab => (
          <button key={tab.key} onClick={() => setFilter(tab.key)} className={`tab-btn ${filter === tab.key ? 'active' : ''}`}>
            {tab.label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <Button variant="outline" onClick={fetchData} style={{ fontSize: '12px', padding: '6px 14px' }}>
          <RefreshCw size={12} /> Refresh
        </Button>
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: '20px' }}>
        {loading ? (
          <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '200px' }}>
            <Loader size={24} className="spin-animation" style={{ color: 'var(--accent-color)' }} />
          </div>
        ) : filtered.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>
            <Calendar size={28} style={{ marginBottom: '8px', opacity: 0.5 }} />
            <div>No {filter === 'all' ? '' : filter} meetings on file.</div>
            <div style={{ fontSize: '12px', marginTop: '6px' }}>
              Meetings appear here once the calendar watcher matches an event attendee to a Lead or Client (checked every 30 minutes).
            </div>
          </div>
        ) : (
          <div style={{ border: '1px solid var(--border-color)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-primary)' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
              <thead>
                <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                  <th className="table-header-cell">Contact</th>
                  <th className="table-header-cell">When</th>
                  <th className="table-header-cell"><Mail size={11} style={{ marginRight: '4px' }} />Organizer</th>
                  <th className="table-header-cell">Brief</th>
                  <th className="table-header-cell">Follow-ups</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map(m => <MeetingRow key={m.id} meeting={m} />)}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
