"use client";

import { useState, useEffect, useCallback, useRef } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { fetchWithAuth } from '../components/AuthProvider';
import { Mail, Trash2, RefreshCw, Send, Archive, X, Inbox, FileText, Pause, AlertCircle, Check, Loader } from '../components/icons';
import { useToast } from '../components/ToastContext';
import { useConfirm } from '../components/ConfirmDialog';
import { apiError, friendlyError } from '../components/errors';
import { playSound } from '../components/sound';
import { CountBadge, RelativeTime } from '../components/live';
import { Button } from '../components/Button';
import { PageTourButton } from '../components/PageTour';
import { triageTourSteps } from '../components/tourContent';

// Where each action sends an email: a tab id, null (leaves Triage), or
// undefined (stays where it is).
function destinationFor(endpoint, method, data) {
  if (method === 'DELETE') return endpoint.endsWith('/permanent') ? null : 'BIN';
  if (endpoint.endsWith('/send')) return null;
  if (endpoint.endsWith('/hold')) return 'HOLD';
  if (endpoint.endsWith('/approve')) return 'DRAFTS';
  if (endpoint.endsWith('/reject') || endpoint.endsWith('/release-hold') || endpoint.endsWith('/restore')) return 'REVIEW';
  if (endpoint.endsWith('/draft')) return data?.message?.ai_questions?.length ? undefined : 'SEND';
  return undefined;
}

function pendingLabelFor(endpoint, method) {
  if (endpoint.endsWith('/draft')) return 'Writing draft…';
  if (endpoint.endsWith('/send')) return 'Sending…';
  if (method === 'DELETE') return 'Deleting…';
  return 'Saving…';
}

// Long enough to read the outcome, short enough not to feel like waiting.
const OUTCOME_MS = 650;
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const TABS = [
  { id: 'REVIEW',  label: 'Review',  icon: Inbox,    statusFilter: 'TRIAGED' },
  { id: 'SEND',    label: 'Send',    icon: Send,     statusFilter: 'DRAFTED' },
  { id: 'DRAFTS',  label: 'Drafts',  icon: FileText, statusFilter: 'SAVED_TO_DRAFTS' },
  { id: 'HOLD',    label: 'Hold',    icon: Pause,    statusFilter: 'HOLD' },
  { id: 'BIN',     label: 'Bin',     icon: Trash2,   statusFilter: 'DELETED' },
];

export default function TriageInbox() {
  const [activeTab, setActiveTab] = useState('REVIEW');
  const [allEmails, setAllEmails] = useState([]);
  const [loading, setLoading] = useState(true);
  const [actioningId, setActioningId] = useState(null);
  const [pendingLabel, setPendingLabel] = useState('');
  // id -> short outcome shown on the card ("Moved to Hold.") before it moves on.
  const [outcomes, setOutcomes] = useState({});
  // Emails with a request in flight: a fast double-click must not act twice.
  const inFlight = useRef(new Set());
  const [account, setAccount] = useState(null);
  // 'loading' | 'ready' | 'error': until the account check finishes we don't
  // know whether Gmail is connected, so don't claim that it isn't.
  const [accountStatus, setAccountStatus] = useState('loading');
  const [loadError, setLoadError] = useState(null);
  const [syncing, setSyncing] = useState(false);
  const [expandedId, setExpandedId] = useState(null);
  const [tabCounts, setTabCounts] = useState({ REVIEW: 0, SEND: 0, DRAFTS: 0, HOLD: 0, BIN: 0 });
  const [instructions, setInstructions] = useState({});

  const showToast = useToast();
  const confirm = useConfirm();

  // The consent URL comes from an authenticated call (a plain navigation
  // can't carry the Firebase token), then the browser is sent to Google.
  const startGmailOAuth = async () => {
    try {
      const res = await fetchWithAuth('/api/email/oauth/url');
      if (!res.ok) throw await apiError(res, "Couldn't start the Gmail connection.");
      const { url } = await res.json();
      window.location.href = url;
    } catch (e) {
      showToast(friendlyError(e, "Couldn't start the Gmail connection."), 'error');
    }
  };

  useEffect(() => { fetchAccountStatus(); }, []);

  useEffect(() => {
    if (account) {
      fetchData();
      const interval = setInterval(() => fetchData(true), 15000);
      return () => clearInterval(interval);
    }
  }, [account]);

  const fetchAccountStatus = async () => {
    try {
      const res = await fetchWithAuth('/api/email/accounts');
      if (!res.ok) throw await apiError(res, "Couldn't load your email account.");
      const data = await res.json();
      setAccount(data.accounts?.length > 0 ? data.accounts[0] : null);
      setAccountStatus('ready');
    } catch (e) {
      setLoadError(friendlyError(e, "Couldn't load your email account."));
      setAccountStatus('error');
    }
  };

  const retryLoad = () => {
    setLoadError(null);
    if (accountStatus === 'error') {
      setAccountStatus('loading');
      fetchAccountStatus();
    } else {
      fetchData();
    }
  };

  const fetchData = useCallback(async (isSilent = false) => {
    if (!account || !account.active) {
      setLoading(false);
      return;
    }
    try {
      if (!isSilent) setLoading(true);
      const [res, countsRes] = await Promise.all([
        fetchWithAuth(`/api/email/messages?status=TRIAGED,DRAFTED,SAVED_TO_DRAFTS,HOLD,DELETED&account_id=${account?.id}&limit=200`),
        fetchWithAuth(`/api/email/messages-counts?account_id=${account?.id}`)
      ]);
      if (!res.ok) throw await apiError(res, "Couldn't load your emails.");
      const data = await res.json();

      if (countsRes.ok) {
        const c = (await countsRes.json()).counts || {};
        setTabCounts({ REVIEW: c.REVIEW || 0, SEND: c.SEND || 0, DRAFTS: c.DRAFTS || 0, HOLD: c.HOLD || 0, BIN: c.BIN || 0 });
      }

      const mapped = (data.messages || []).map(msg => {
        let col = 'REVIEW';
        if (msg.status === 'DRAFTED') col = 'SEND';
        else if (msg.status === 'SAVED_TO_DRAFTS') col = 'DRAFTS';
        else if (msg.status === 'HOLD') col = 'HOLD';
        else if (msg.status === 'DELETED') col = 'BIN';
        return {
          id: msg.id,
          subject: msg.subject || 'No Subject',
          sender_name: msg.sender_name || '',
          sender_email: msg.sender_email || '',
          received_at: msg.received_at,
          column: col,
          snippet: msg.snippet || '',
          ai_notes: msg.ai_notes || msg.ai_summary || '',
          ai_questions: msg.ai_questions || [],
          confidence: msg.confidence || '',
          draft_id: msg.draft_id,
          draft_snippet: msg.draft_snippet || '',
          is_potential_lead: msg.is_potential_lead || false,
        };
      });

      setAllEmails(mapped);
      setLoadError(null);
      setLoading(false);
    } catch (e) {
      // A failed background refresh keeps the list already on screen; only
      // an initial/explicit load replaces it with an error state.
      if (!isSilent) setLoadError(friendlyError(e, "Couldn't load your emails."));
      setLoading(false);
    }
  }, [account]);

  const handleSyncNow = async () => {
    if (!account) return;
    setSyncing(true);
    try {
      const res = await fetchWithAuth(`/api/email/accounts/${account.id}/sync`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ limit: 50, lookback_hours: 168 }),
      });
      if (!res.ok) {
        if (res.status === 401) fetchAccountStatus();
        throw await apiError(res, "Sync didn't finish. Please try again.");
      }
      showToast('Sync completed!', 'success');
      fetchData(true);
    } catch (e) {
      showToast(friendlyError(e, "Sync didn't finish. Please try again."), 'error');
    } finally { setSyncing(false); }
  };

  const handleAction = async (emailId, endpoint, method, successMsg, extraBody = {}) => {
    if (inFlight.current.has(emailId)) return;
    inFlight.current.add(emailId);
    const from = allEmails.find(e => e.id === emailId)?.column;
    setActioningId(emailId);
    setPendingLabel(pendingLabelFor(endpoint, method));
    try {
      const options = { method };
      if (method === 'POST' || method === 'PATCH') {
        options.headers = { 'Content-Type': 'application/json' };
        const base = endpoint.endsWith('/draft') ? { force_refresh: true } : {};
        options.body = JSON.stringify({ ...base, ...extraBody });
      }

      const res = await fetchWithAuth(`/api/${endpoint}`, options);
      if (!res.ok) throw await apiError(res, "That didn't work. Please try again.");
      const data = await res.json();

      setActioningId(null);
      if (endpoint.endsWith('/draft') && data.message?.ai_questions?.length > 0) {
        showToast('AI needs more information.', 'error');
        fetchData(true);
        return;
      }

      // The outcome shows on the card itself (no toast needed), then the card
      // moves to its new tab, whose count pops, while the list closes up.
      playSound(endpoint.endsWith('/send') ? 'send' : method === 'DELETE' ? 'delete' : 'success');
      setOutcomes(prev => ({ ...prev, [emailId]: successMsg }));
      await wait(OUTCOME_MS);
      setOutcomes(prev => {
        const next = { ...prev };
        delete next[emailId];
        return next;
      });

      const dest = destinationFor(endpoint, method, data);
      if (dest !== undefined && dest !== from) {
        setAllEmails(prev => (dest === null
          ? prev.filter(e => e.id !== emailId)
          : prev.map(e => (e.id === emailId ? { ...e, column: dest } : e))));
        setTabCounts(prev => ({
          ...prev,
          ...(from ? { [from]: Math.max(0, (prev[from] || 0) - 1) } : {}),
          ...(dest ? { [dest]: (prev[dest] || 0) + 1 } : {}),
        }));
        setExpandedId(prev => (prev === emailId ? null : prev));
      }
      // Reconcile with the server (drafts, counts) without blanking the list.
      fetchData(true);
    } catch (err) {
      setActioningId(null);
      showToast(friendlyError(err, "That didn't work. Please try again."), 'error');
    } finally {
      inFlight.current.delete(emailId);
    }
  };

  // Sending emails a real person and can't be recalled: show who and what first.
  const confirmAndSend = async (email) => {
    const ok = await confirm({
      title: 'Send this reply?',
      message: 'It goes out from your Gmail right away and cannot be recalled.',
      details: [
        ['To', email.sender_name ? `${email.sender_name} <${email.sender_email}>` : email.sender_email],
        ['Subject', `Re: ${email.subject}`],
      ],
      confirmLabel: 'Send now',
    });
    if (ok) handleAction(email.id, `email/drafts/${email.draft_id}/send`, 'POST', 'Sent!');
  };

  const confirmAndDeleteForever = async (email) => {
    const ok = await confirm({
      title: 'Delete this email forever?',
      message: "It's removed from ArcAgent permanently. This cannot be undone.",
      details: [['From', email.sender_name || email.sender_email], ['Subject', email.subject]],
      confirmLabel: 'Delete forever',
      tone: 'danger',
    });
    if (ok) handleAction(email.id, `email/messages/${email.id}/permanent`, 'DELETE', 'Permanently deleted.');
  };

  const toggleExpanded = (id) => setExpandedId(prev => (prev === id ? null : id));

  const tabEmails = allEmails.filter(e => e.column === activeTab);

  const formatDate = (dateStr) => {
    if (!dateStr) return '';
    const d = new Date(dateStr);
    const now = new Date();
    const diff = now - d;
    if (diff < 86400000) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (diff < 604800000) return d.toLocaleDateString([], { weekday: 'short' });
    return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
  };

  const getInitial = (name, email) => {
    if (name) return name.charAt(0).toUpperCase();
    if (email) return email.charAt(0).toUpperCase();
    return '?';
  };

  // ── Render ──────────────────────────────────────────────
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', backgroundColor: 'var(--bg-secondary)' }}>

      {/* ── Header ─────────────────────────────────────── */}
      <div style={{
        padding: '20px 32px 0',
        backgroundColor: 'var(--bg-primary)',
        borderBottom: '1px solid var(--border-color)',
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '20px' }}>
          <div>
            {account && (
              <p className="text-sm text-color-secondary" style={{ margin: 0 }}>
                {account.email}
                {account.last_sync_at && <span style={{ opacity: 0.6 }}> · Last sync <RelativeTime iso={account.last_sync_at} /></span>}
              </p>
            )}
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <PageTourButton steps={triageTourSteps} tourKey="triage" compact />
            {accountStatus === 'ready' && (!account || !account.active) && (
              <Button variant="solid" onClick={startGmailOAuth}>
                {!account ? 'Connect Gmail' : 'Reconnect Gmail'}
              </Button>
            )}
            {account && account.active && (
              <>
                {/* Re-runs Google consent even for an already-connected, active
                    account — needed whenever this app starts requesting a new
                    scope (e.g. Drive access for deliverables) that an existing
                    token was never granted. Without this, an active account had
                    no UI path back to the consent screen at all. */}
                <Button variant="outline" onClick={startGmailOAuth}>
                  Reconnect
                </Button>
                <Button variant="solid" data-tour="triage-sync" onClick={handleSyncNow} disabled={syncing}>
                  <RefreshCw size={14} className={syncing ? 'spin-animation' : ''} />
                  {syncing ? 'Syncing...' : 'Sync Now'}
                </Button>
              </>
            )}
          </div>
        </div>

        {/* ── Tab Bar (pill style) ───────────────────── */}
        <div data-tour="triage-tabs" style={{
          display: 'flex',
          gap: '4px',
          padding: '4px',
          backgroundColor: 'var(--bg-tertiary)',
          borderRadius: '12px',
          marginBottom: '-1px',
          width: 'fit-content',
        }}>
          {TABS.map(tab => {
            const isActive = activeTab === tab.id;
            const count = tabCounts[tab.id] || 0;
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`tab-btn ${isActive ? 'active' : ''}`}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '8px 16px',
                  borderRadius: '10px',
                  fontSize: '13px',
                  boxShadow: isActive ? '0 1px 3px var(--shadow-color-strong)' : 'none',
                }}
              >
                <Icon size={14} />
                {tab.label}
                {count > 0 && (
                  <CountBadge count={count} style={{
                    fontSize: '11px',
                    fontWeight: 700,
                    backgroundColor: isActive ? 'color-mix(in srgb, var(--accent-contrast) 20%, transparent)' : 'var(--border-color)',
                    color: isActive ? 'var(--accent-contrast)' : 'var(--text-secondary)',
                    padding: '1px 7px',
                    borderRadius: '9999px',
                    minWidth: '20px',
                    textAlign: 'center',
                  }} />
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Email List ─────────────────────────────────── */}
      <div data-tour="triage-list" style={{ flex: 1, overflowY: 'auto', padding: '16px 32px' }}>

        {(accountStatus === 'loading' || (account?.active && loading)) && !loadError && (
          <div role="status" style={{ textAlign: 'center', padding: '80px 0' }}>
            <RefreshCw size={24} className="spin-animation" style={{ color: 'var(--text-tertiary)', marginBottom: '12px' }} />
            <p className="text-sm text-color-secondary">Loading emails...</p>
          </div>
        )}

        {loadError && (
          <div role="alert" style={{ textAlign: 'center', padding: '80px 0' }}>
            <AlertCircle size={40} playOnMount style={{ color: 'var(--text-tertiary)', marginBottom: '16px' }} />
            <p className="text-base font-semibold text-color-secondary">{loadError}</p>
            <div style={{ marginTop: '12px' }}>
              <Button variant="outline" onClick={retryLoad}><RefreshCw size={14} /> Try again</Button>
            </div>
          </div>
        )}

        {accountStatus === 'ready' && (!account || !account.active) && (
          <div style={{ textAlign: 'center', padding: '80px 0' }}>
            <Mail size={48} style={{ color: 'var(--text-tertiary)', marginBottom: '16px' }} />
            <p className="text-base font-semibold text-color-secondary">{!account ? 'No Gmail account connected' : 'Gmail account disconnected'}</p>
            <p className="text-sm text-color-tertiary" style={{ marginTop: '4px' }}>{!account ? 'Connect your Gmail to start triaging emails.' : 'Your Gmail authentication expired. Please reconnect.'}</p>
          </div>
        )}

        {account && account.active && !loading && !loadError && tabEmails.length === 0 && (
          <div style={{ textAlign: 'center', padding: '80px 0' }}>
            <Inbox size={48} style={{ color: 'var(--text-tertiary)', marginBottom: '16px' }} />
            <p className="text-base font-semibold text-color-secondary">No emails in {TABS.find(t => t.id === activeTab)?.label}</p>
            <p className="text-sm text-color-tertiary" style={{ marginTop: '4px' }}>
              {activeTab === 'REVIEW' ? 'Click Sync Now to fetch new emails.' : 'Emails will appear here as they move through triage.'}
            </p>
          </div>
        )}

        {/* ── Cards ──────────────────────────────────── */}
        <div style={{ display: 'flex', flexDirection: 'column', maxWidth: '900px' }}>
          <AnimatePresence initial={false}>
          {account && account.active && !loadError && tabEmails.map(email => {
            const isExpanded = expandedId === email.id;
            const isActioning = actioningId === email.id;
            const outcome = outcomes[email.id];
            const userInstr = instructions[email.id] || '';

            return (
              <motion.div
                key={email.id}
                layout="position"
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, x: 48, height: 0, marginBottom: 0, paddingTop: 0, paddingBottom: 0, transition: { duration: 0.28, ease: [0.4, 0, 0.2, 1] } }}
                transition={{ duration: 0.22, ease: [0.2, 0.8, 0.2, 1] }}
                role="button"
                tabIndex={0}
                aria-expanded={isExpanded}
                onClick={() => toggleExpanded(email.id)}
                onKeyDown={(e) => {
                  if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                    e.preventDefault();
                    toggleExpanded(email.id);
                  }
                }}
                className={`hover-card${outcome ? ' card-fresh' : ''}`}
                style={{
                  backgroundColor: 'var(--bg-primary)',
                  border: '1px solid var(--border-color)',
                  borderRadius: '8px',
                  padding: '14px 16px',
                  marginBottom: '8px',
                  overflow: 'hidden',
                  cursor: 'pointer',
                  // Only colors transition in CSS; motion owns position/opacity.
                  transition: 'box-shadow 150ms ease, border-color 150ms ease',
                  boxShadow: isExpanded ? '0 2px 8px var(--shadow-color)' : '0 1px 2px var(--shadow-color)',
                  borderLeft: isExpanded ? '3px solid var(--accent-color)' : '3px solid transparent',
                }}
              >
                {/* ── Row 1: Sender + Date ──────────── */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                    <div style={{
                      width: '28px', height: '28px', borderRadius: '50%',
                      backgroundColor: 'var(--accent-color)',
                      color: 'var(--accent-contrast)', fontSize: '12px', fontWeight: 700,
                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                      flexShrink: 0,
                    }}>
                      {getInitial(email.sender_name, email.sender_email)}
                    </div>
                    <span className="text-sm font-semibold text-color-primary" style={{
                      whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: '300px'
                    }}>
                      {email.sender_name || email.sender_email}
                    </span>
                  </div>
                  {outcome ? (
                    <span className="done-chip" role="status">
                      <Check size={12} strokeWidth={3} playOnMount /> {outcome.replace(/[.!]+$/, '')}
                    </span>
                  ) : isActioning ? (
                    <span className="text-xs text-color-secondary" role="status" style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
                      <Loader size={12} className="spin-animation" /> {pendingLabel}
                    </span>
                  ) : (
                    <span className="text-xs text-color-tertiary" style={{ flexShrink: 0 }}>
                      {formatDate(email.received_at)}
                    </span>
                  )}
                </div>

                {/* ── Row 2: Subject ────────────────── */}
                <p className="text-sm font-semibold text-color-primary" style={{
                  margin: '0 0 2px 38px',
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                }}>
                  {email.subject}
                </p>

                {/* ── Row 3: Snippet ────────────────── */}
                <p className="text-xs text-color-secondary" style={{
                  margin: '0 0 0 38px',
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                }}>
                  {email.snippet}
                </p>

                {/* ── Expanded Content ──────────────── */}
                {isExpanded && (
                  <div style={{ marginTop: '12px', marginLeft: '38px' }} onClick={e => e.stopPropagation()}>

                    {/* AI Notes (Review & Hold) */}
                    {(activeTab === 'REVIEW' || activeTab === 'HOLD') && email.ai_notes && (
                      <div style={{
                        padding: '10px 12px', marginBottom: '10px',
                        backgroundColor: 'var(--bg-secondary)', borderRadius: '6px',
                        borderLeft: '3px solid var(--text-primary)',
                      }}>
                        <span className="text-xs font-semibold text-color-primary" style={{ display: 'block', marginBottom: '3px' }}>AI Analysis</span>
                        <p className="text-xs text-color-secondary" style={{ margin: 0, lineHeight: '1.5' }}>{email.ai_notes}</p>
                      </div>
                    )}

                    {/* AI Questions */}
                    {email.ai_questions?.length > 0 && (
                      <div style={{
                        padding: '10px 12px', marginBottom: '10px',
                        backgroundColor: 'var(--badge-warning-bg)', borderRadius: '6px',
                        border: '1px solid var(--badge-warning-bg)',
                      }}>
                        <span className="text-xs font-semibold" style={{ color: 'var(--badge-warning-fg)', display: 'block', marginBottom: '4px' }}>AI needs input</span>
                        <ul style={{ listStyleType: 'disc', paddingLeft: '16px', margin: 0 }}>
                          {email.ai_questions.map((q, i) => (
                            <li key={i} className="text-xs" style={{ color: 'var(--badge-warning-fg)', marginBottom: '2px' }}>{q}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Draft Preview (Send & Drafts tabs) */}
                    {(activeTab === 'SEND' || activeTab === 'DRAFTS') && email.draft_snippet && (
                      <div style={{
                        padding: '10px 12px', marginBottom: '10px',
                        backgroundColor: 'var(--badge-success-bg)', borderRadius: '6px',
                        borderLeft: '3px solid var(--success-color)',
                      }}>
                        <span className="text-xs font-semibold" style={{ color: 'var(--success-color)', display: 'block', marginBottom: '3px' }}>Draft Preview</span>
                        <p className="text-xs text-color-secondary" style={{ margin: 0, fontStyle: 'italic', lineHeight: '1.5' }}>
                          "{email.draft_snippet}"
                        </p>
                      </div>
                    )}

                    {/* Lead badge */}
                    {email.is_potential_lead && activeTab !== 'BIN' && (
                      <div className="badge badge-success" style={{ marginBottom: '10px' }}>
                        ★ Potential Lead
                      </div>
                    )}

                    {/* Instructions input (Review & Hold) */}
                    {(activeTab === 'REVIEW' || activeTab === 'HOLD' || activeTab === 'SEND') && (
                      <textarea
                        placeholder="Instructions for AI (e.g. 'Be more formal', 'Mention the deadline')..."
                        value={userInstr}
                        onClick={e => e.stopPropagation()}
                        onChange={e => setInstructions(prev => ({ ...prev, [email.id]: e.target.value }))}
                        rows={2}
                        className="form-input"
                        style={{ marginBottom: '10px', fontSize: '12px', resize: 'none' }}
                      />
                    )}

                    {/* ── Action Buttons ──────────────── */}
                    <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>

                      {activeTab === 'REVIEW' && (
                        <>
                          <Button variant="solid" onClick={() => handleAction(email.id, `email/messages/${email.id}/draft`, 'POST', 'Draft generated!', { user_instructions: userInstr })} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <RefreshCw size={12} /> {email.ai_questions?.length > 0 ? 'Answer & Gen' : 'Generate Draft'}
                          </Button>
                          <Button variant="outline" onClick={() => handleAction(email.id, `email/messages/${email.id}/hold`, 'POST', 'Moved to Hold.')} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Pause size={12} /> Hold
                          </Button>
                          <Button variant="ghost" onClick={() => handleAction(email.id, `email/messages/${email.id}`, 'DELETE', 'Deleted.')} style={{ padding: '7px 14px', fontSize: '12px', color: 'var(--error-color)' }}>
                            <Trash2 size={12} /> Delete
                          </Button>
                        </>
                      )}

                      {activeTab === 'SEND' && (
                        <>
                          <Button variant="solid" onClick={() => confirmAndSend(email)} disabled={!email.draft_id} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Send size={12} /> Send Now
                          </Button>
                          <Button variant="outline" onClick={() => handleAction(email.id, `email/drafts/${email.draft_id}/approve`, 'POST', 'Saved to Drafts!')} disabled={!email.draft_id} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Archive size={12} /> Save Draft
                          </Button>
                          <Button variant="outline" onClick={() => handleAction(email.id, `email/messages/${email.id}/draft`, 'POST', 'Regenerating...', { user_instructions: userInstr })} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <RefreshCw size={12} /> Regen
                          </Button>
                          <Button variant="ghost" onClick={() => handleAction(email.id, `email/drafts/${email.draft_id}/reject`, 'POST', 'Draft rejected.')} disabled={!email.draft_id} style={{ padding: '7px 14px', fontSize: '12px', color: 'var(--error-color)' }}>
                            <X size={12} /> Reject
                          </Button>
                        </>
                      )}

                      {activeTab === 'DRAFTS' && (
                        <>
                          <Button variant="solid" onClick={() => confirmAndSend(email)} disabled={!email.draft_id} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Send size={12} /> Send Now
                          </Button>
                          <Button variant="ghost" onClick={() => handleAction(email.id, `email/messages/${email.id}`, 'DELETE', 'Deleted.')} style={{ padding: '7px 14px', fontSize: '12px', color: 'var(--error-color)' }}>
                            <Trash2 size={12} /> Delete
                          </Button>
                        </>
                      )}

                      {activeTab === 'HOLD' && (
                        <>
                          <Button variant="solid" onClick={() => handleAction(email.id, `email/messages/${email.id}/draft`, 'POST', 'Draft generated!', { user_instructions: userInstr })} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <RefreshCw size={12} /> Generate Draft
                          </Button>
                          <Button variant="outline" onClick={() => handleAction(email.id, `email/messages/${email.id}/release-hold`, 'POST', 'Released back to Review.')} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Inbox size={12} /> Release
                          </Button>
                          <Button variant="ghost" onClick={() => handleAction(email.id, `email/messages/${email.id}`, 'DELETE', 'Deleted.')} style={{ padding: '7px 14px', fontSize: '12px', color: 'var(--error-color)' }}>
                            <Trash2 size={12} /> Delete
                          </Button>
                        </>
                      )}

                      {activeTab === 'BIN' && (
                        <>
                          <Button variant="outline" onClick={() => handleAction(email.id, `email/messages/${email.id}/restore`, 'POST', 'Restored to Review.')} style={{ padding: '7px 14px', fontSize: '12px' }}>
                            <Inbox size={12} /> Restore
                          </Button>
                          <Button
                            variant="ghost"
                            onClick={() => confirmAndDeleteForever(email)}
                            style={{ padding: '7px 14px', fontSize: '12px', color: 'var(--error-color)' }}
                          >
                            <Trash2 size={12} /> Delete Forever
                          </Button>
                        </>
                      )}

                      {email.is_potential_lead && activeTab !== 'BIN' && (
                        <Button
                          variant="success"
                          onClick={() => handleAction(email.id, `email/messages/${email.id}/create-lead`, 'POST', 'Lead created!', {
                            email: email.sender_email,
                            contact_name: email.sender_name || null,
                            company_name: email.sender_name || null,
                          })}
                          style={{ padding: '7px 14px', fontSize: '12px' }}
                        >
                          Add to CRM
                        </Button>
                      )}
                    </div>
                  </div>
                )}
              </motion.div>
            );
          })}
          </AnimatePresence>
        </div>
      </div>

    </div>
  );
}
