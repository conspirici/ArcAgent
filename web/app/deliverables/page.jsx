"use client";
import React, { useState, useEffect, useCallback } from 'react';
import { Loader, RefreshCw, FileText, ExternalLink, RotateCw, Edit3, Send, CheckCircle2 } from '../components/icons';
import { fetchWithAuth } from '../components/AuthProvider';
import { Button } from '../components/Button';
import { useToast } from '../components/ToastContext';
import Modal from '../components/Modal';
import { useConfirm } from '../components/ConfirmDialog';
import { apiError, friendlyError } from '../components/errors';

function formatDateTime(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

// The stored last_error is the raw server exception (kept for debugging on
// the backend); people see what it means for them instead.
function failureReason(lastError) {
  const e = (lastError || '').toLowerCase();
  if (e.includes('no connected gmail') || e.includes('credentials') || e.includes('invalid_grant')) {
    return 'The Google account needs reconnecting (Email Triage → Reconnect).';
  }
  if (e.includes('storagequota') || e.includes('insufficient') || e.includes('403') || e.includes('permission')) {
    return "Google Drive didn't allow the file to be created.";
  }
  if (e.startsWith('approve/send failed')) return "The document couldn't be sent. Try again.";
  return "The document couldn't be generated. Try again.";
}

function DeliverableRow({ deliverable, onRetry, retrying, onOpenChanges, onApprove, approving, fresh }) {
  const pending = !deliverable.generated_at;
  const approved = !!deliverable.approved_at;
  const statusLabel = approved ? 'Sent' : pending ? (deliverable.last_error ? 'Failed' : 'Pending') : 'Ready to review';
  const statusClass = approved ? 'badge-success' : pending ? (deliverable.last_error ? 'badge-error' : 'badge-neutral') : 'badge-warning';
  return (
    <tr className={`table-row${fresh ? ' row-fresh' : ''}`} style={{ borderBottom: '1px solid var(--border-color)' }}>
      <td style={{ padding: '12px 16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div style={{
            width: '32px', height: '32px', borderRadius: '50%', flexShrink: 0,
            background: 'var(--bg-tertiary)', color: 'var(--text-secondary)',
            display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '12px', fontWeight: 700,
          }}>
            {(deliverable.client_label || '?').charAt(0).toUpperCase()}
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="text-sm font-semibold text-color-primary truncate" style={{ maxWidth: '220px' }}>{deliverable.client_label}</div>
            <div className="text-xs text-color-secondary">{deliverable.client_id}</div>
          </div>
        </div>
      </td>
      <td style={{ padding: '12px 16px' }}>{deliverable.step}</td>
      <td style={{ padding: '12px 16px' }}>
        <span className={`badge ${statusClass}`} style={{ fontSize: '11px' }}>{statusLabel}</span>
        {pending && deliverable.last_error && (
          <div className="text-xs text-color-tertiary" style={{ maxWidth: '260px', marginTop: '4px' }}>
            {failureReason(deliverable.last_error)}
          </div>
        )}
      </td>
      <td style={{ padding: '12px 16px', fontSize: '12px', color: 'var(--text-tertiary)' }}>
        {formatDateTime(deliverable.approved_at || deliverable.generated_at || deliverable.created_at)}
      </td>
      <td style={{ padding: '12px 16px', textAlign: 'right' }}>
        <div style={{ display: 'inline-flex', gap: '6px', alignItems: 'center' }}>
          {approved ? (
            deliverable.client_doc_link && (
              <a href={deliverable.client_doc_link} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--accent-color)', fontSize: '12px', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                View sent PDF <ExternalLink size={11} />
              </a>
            )
          ) : pending ? (
            <Button variant="outline" disabled={retrying} onClick={() => onRetry(deliverable.id)} style={{ fontSize: '12px', padding: '4px 10px' }}>
              <RotateCw size={11} className={retrying ? 'spin-animation' : ''} /> Retry
            </Button>
          ) : (
            <>
              {deliverable.drive_link && (
                <a href={deliverable.drive_link} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--accent-color)', fontSize: '12px', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                  Review <ExternalLink size={11} />
                </a>
              )}
              <Button variant="outline" onClick={() => onOpenChanges(deliverable)} style={{ fontSize: '12px', padding: '4px 10px' }}>
                <Edit3 size={11} /> Make changes
              </Button>
              <Button variant="solid" disabled={approving} onClick={() => onApprove(deliverable)} style={{ fontSize: '12px', padding: '4px 10px' }}>
                {approving ? <Loader size={11} className="spin-animation" /> : <Send size={11} />} Approve &amp; send
              </Button>
            </>
          )}
        </div>
      </td>
    </tr>
  );
}

export default function DeliverablesPage() {
  const showToast = useToast();
  const confirm = useConfirm();
  const [deliverables, setDeliverables] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('all');
  const [retryingId, setRetryingId] = useState(null);
  const [approvingId, setApprovingId] = useState(null);
  const [changesTarget, setChangesTarget] = useState(null);
  const [changesText, setChangesText] = useState('');
  const [savingChanges, setSavingChanges] = useState(false);
  const [freshId, setFreshId] = useState(null);
  const markFresh = (id) => {
    setFreshId(id);
    setTimeout(() => setFreshId(prev => (prev === id ? null : prev)), 2600);
  };

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      const qs = filter === 'all' ? '' : `?status=${filter}`;
      const res = await fetchWithAuth(`/api/setup/deliverables${qs}`);
      if (!res.ok) throw await apiError(res, "Couldn't load deliverables.");
      setDeliverables(await res.json());
    } catch (err) {
      showToast(friendlyError(err, "Couldn't load deliverables."), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast, filter]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const handleRetry = async (id) => {
    setRetryingId(id);
    try {
      const res = await fetchWithAuth(`/api/setup/deliverables/${id}/retry`, { method: 'POST' });
      if (!res.ok) throw await apiError(res, "Couldn't retry this document.");
      const data = await res.json();
      if (data.status === 'generated') {
        showToast('Deliverable generated', 'success');
        markFresh(id);
      } else {
        showToast("Still couldn't generate this document. The reason is shown in the list.", 'error');
      }
      await fetchData();
    } catch (err) {
      showToast(friendlyError(err, "Couldn't retry this document."), 'error');
    } finally {
      setRetryingId(null);
    }
  };

  const handleApprove = async (d) => {
    const ok = await confirm({
      title: 'Send this document to the client?',
      message: 'A PDF is shared with the client and a real email goes out. This cannot be undone.',
      details: [
        ['Client', d.client_label],
        ['Email', d.client_email || 'No email on file'],
        ['Document', d.step],
      ],
      confirmLabel: 'Approve & send',
    });
    if (!ok) return;
    setApprovingId(d.id);
    try {
      const res = await fetchWithAuth(`/api/setup/deliverables/${d.id}/approve`, { method: 'POST' });
      if (!res.ok) throw await apiError(res, "The document couldn't be sent.");
      showToast('Sent to client!', 'success', { sound: 'send' });
      markFresh(d.id);
      await fetchData();
    } catch (err) {
      showToast(friendlyError(err, "The document couldn't be sent."), 'error');
    } finally {
      setApprovingId(null);
    }
  };

  const openChanges = (d) => {
    setChangesTarget(d);
    setChangesText('');
  };

  const submitChanges = async () => {
    if (!changesText.trim() || !changesTarget) return;
    setSavingChanges(true);
    try {
      const res = await fetchWithAuth(`/api/setup/deliverables/${changesTarget.id}/request-changes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ instructions: changesText }),
      });
      if (!res.ok) throw await apiError(res, "Couldn't apply those changes.");
      showToast('Document updated — review it before sending', 'success');
      markFresh(changesTarget.id);
      setChangesTarget(null);
      setChangesText('');
      await fetchData();
    } catch (err) {
      showToast(friendlyError(err, "Couldn't apply those changes."), 'error');
    } finally {
      setSavingChanges(false);
    }
  };

  const pendingCount = deliverables.filter(d => !d.generated_at).length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', overflow: 'hidden' }}>
      <div style={{
        display: 'flex', alignItems: 'center', gap: '4px',
        padding: '10px 20px', borderBottom: '1px solid var(--border-color)',
        background: 'var(--bg-primary)', flexShrink: 0,
      }}>
        {[
          { key: 'all', label: 'All' },
          { key: 'pending', label: `Pending${pendingCount ? ` (${pendingCount})` : ''}` },
          { key: 'generated', label: 'Generated' },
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
        ) : deliverables.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>
            <FileText size={28} style={{ marginBottom: '8px', opacity: 0.5 }} />
            <div>No deliverables{filter !== 'all' ? ` (${filter})` : ''} on file.</div>
            <div style={{ fontSize: '12px', marginTop: '6px' }}>
              A document is generated automatically whenever a Client moves to a new onboarding step.
            </div>
          </div>
        ) : (
          <div style={{ border: '1px solid var(--border-color)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-primary)' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
              <thead>
                <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                  <th className="table-header-cell">Client</th>
                  <th className="table-header-cell">Document</th>
                  <th className="table-header-cell">Status</th>
                  <th className="table-header-cell">Date</th>
                  <th className="table-header-cell" style={{ textAlign: 'right' }}>Action</th>
                </tr>
              </thead>
              <tbody>
                {deliverables.map(d => (
                  <DeliverableRow
                    key={d.id}
                    deliverable={d}
                    onRetry={handleRetry}
                    retrying={retryingId === d.id}
                    onOpenChanges={openChanges}
                    onApprove={handleApprove}
                    approving={approvingId === d.id}
                    fresh={freshId === d.id}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal isOpen={!!changesTarget} onClose={() => setChangesTarget(null)} title="Request changes">
        <div className="flex-col gap-4 mt-4">
          <p className="text-sm text-color-secondary" style={{ margin: 0 }}>
            Describe what to change in the <strong>{changesTarget?.step}</strong> document for{' '}
            <strong>{changesTarget?.client_label}</strong>. This only edits the private working copy —
            the client won't see anything until you click Approve &amp; send.
          </p>
          <textarea
            autoFocus
            rows={5}
            className="form-input"
            placeholder="e.g. Mention that onboarding calls happen on Tuesdays, and remove the billing contact line."
            value={changesText}
            onChange={(e) => setChangesText(e.target.value)}
          />
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <Button variant="outline" type="button" onClick={() => setChangesTarget(null)}>Cancel</Button>
            <Button variant="solid" type="button" disabled={savingChanges || !changesText.trim()} onClick={submitChanges}>
              {savingChanges ? <Loader size={14} className="spin-animation" /> : <CheckCircle2 size={14} />}
              {savingChanges ? 'Applying...' : 'Apply changes'}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
