"use client";
import React, { useState, useEffect, useCallback } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Loader, AlertTriangle, RefreshCw, Pencil, Check, X as XIcon, ChevronDown, ArrowRight, CheckCircle2 } from '../components/icons';
import { fetchWithAuth } from '../components/AuthProvider';
import { Button } from '../components/Button';
import { useToast } from '../components/ToastContext';
import Modal from '../components/Modal';
import DropdownMenu from '../components/DropdownMenu';
import { useConfirm } from '../components/ConfirmDialog';
import { apiError, friendlyError } from '../components/errors';
import { CountBadge } from '../components/live';
import { PageTourButton } from '../components/PageTour';
import { pipelineTourSteps } from '../components/tourContent';

const LEAD_STAGES = [
  "Referral/Sourcing",
  "New Referral",
  "Contacted",
  "Qualified",
  "Proposal Sent",
  "Negotiation",
  "Closed-Won",
  "Closed-Lost",
];

const CLIENT_STEPS = [
  "Client Presentation",
  "Pre-Client Onboarding",
  "Reimbursement Strategy & Payment",
  "Infrastructure Setup",
  "Placement",
  "Marketing & Social Media Outreach",
  "Expansion",
  "Finished/Paused",
];

// Overdue thresholds in days (null = no threshold)
const STEP_OVERDUE_DAYS = [null, 7, 14, 30, 45, 30, null, null];

// Leads with no stage change for this long are "stale" (closed ones never are).
const LEAD_STALE_DAYS = 14;
const CLOSED_STAGES = ['Closed-Won', 'Closed-Lost'];
const FINAL_STEPS = ['Finished/Paused'];

// Short names for the funnel; the full name is in each segment's tooltip.
const SHORT_LABELS = {
  'Referral/Sourcing': 'Sourcing',
  'New Referral': 'New',
  'Proposal Sent': 'Proposal',
  'Closed-Won': 'Won',
  'Closed-Lost': 'Lost',
  'Client Presentation': 'Presentation',
  'Pre-Client Onboarding': 'Onboarding',
  'Reimbursement Strategy & Payment': 'Payment',
  'Infrastructure Setup': 'Infrastructure',
  'Marketing & Social Media Outreach': 'Marketing',
  'Finished/Paused': 'Finished',
};
const shortLabel = (stage) => SHORT_LABELS[stage] || stage;

function rowOpenProps(onOpen) {
  return {
    tabIndex: 0,
    onClick: onOpen,
    onKeyDown: (e) => {
      if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault();
        onOpen();
      }
    },
  };
}

function daysAgo(isoString) {
  if (!isoString) return null;
  const then = new Date(isoString);
  const now = new Date();
  return Math.floor((now - then) / (1000 * 60 * 60 * 24));
}

function isLeadStale(lead) {
  const days = daysAgo(lead.date_entered_status);
  return !CLOSED_STAGES.includes(lead.pipeline_stage) && days !== null && days > LEAD_STALE_DAYS;
}

function isClientOverdue(client) {
  const days = daysAgo(client.date_entered_status);
  const threshold = STEP_OVERDUE_DAYS[CLIENT_STEPS.indexOf(client.current_step)] ?? null;
  return client.status !== 'Paused' && days !== null && threshold !== null && days > threshold;
}

function TierBadge({ tier }) {
  // Tier 1 (top) gets the solid accent treatment; lower tiers step down through neutral greys.
  const isTop = tier === 1;
  return (
    <span style={{
      display: 'inline-flex', alignItems: 'center', padding: '2px 8px',
      borderRadius: '4px', fontSize: '11px', fontWeight: 700,
      background: isTop ? 'var(--accent-color)' : 'var(--bg-tertiary)',
      color: isTop ? 'var(--accent-contrast)' : 'var(--text-secondary)',
    }}>
      T{tier}
    </span>
  );
}

// Time in the current stage. Late items turn red with a small dot: no
// pulsing badges, so a table with several stale rows stays calm to read.
function AgeCell({ days, late, lateLabel }) {
  if (days === null) return <span className="text-color-tertiary">—</span>;
  return (
    <span className={`age-cell${late ? ' is-late' : ''}`} title={late ? lateLabel : `${days} days in this stage`}>
      {late && <span className="age-dot" aria-hidden="true" />}
      {days}d
    </span>
  );
}

// The stage *is* the control: one pill per row that opens "move to next
// stage" first, then every other stage (replaces the old badge + dropdown).
function StageControl({ current, stages, finalStages, onMove, name }) {
  const idx = stages.indexOf(current);
  const next = idx >= 0 && idx < stages.length - 1 && !finalStages.includes(current) ? stages[idx + 1] : null;
  const tone = current === 'Closed-Won' ? 'is-won' : current === 'Closed-Lost' ? 'is-lost' : '';
  const items = [
    next && {
      label: `Move to ${next}`,
      hint: 'Next stage',
      icon: <ArrowRight size={16} style={{ color: 'var(--success-color)' }} />,
      onSelect: () => onMove(next),
    },
    ...stages
      .filter((stage) => stage !== current && stage !== next)
      .map((stage) => ({
        label: stage,
        icon: <span className="menu-dot" aria-hidden="true" />,
        tone: stage === 'Closed-Lost' ? 'danger' : undefined,
        onSelect: () => onMove(stage),
      })),
  ];
  return (
    <DropdownMenu
      minWidth={250}
      items={items}
      trigger={({ open, toggle }) => (
        <button
          type="button"
          className={`stage-pill ${tone}`}
          onClick={(e) => { e.stopPropagation(); toggle(); }}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={`${name} is in ${current}. Change stage`}
          title={current}
        >
          <span className="stage-pill-label">{current}</span>
          <ChevronDown size={12} />
        </button>
      )}
    />
  );
}

const ROW_MOTION = {
  initial: { opacity: 0, y: -4 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, x: 32, transition: { duration: 0.22 } },
  transition: { duration: 0.2 },
};

function EntityCell({ name, sub }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
      <div className="entity-avatar">{(name || '?').charAt(0).toUpperCase()}</div>
      <div style={{ minWidth: 0 }}>
        <span className="entity-link truncate" style={{ maxWidth: '240px' }}>{name}</span>
        {sub && <div className="text-xs text-color-secondary truncate" style={{ maxWidth: '240px' }}>{sub}</div>}
      </div>
    </div>
  );
}

function LeadRow({ lead, selected, onStageChange, onOpenDetail, fresh }) {
  const days = daysAgo(lead.date_entered_status);
  const isLost = lead.pipeline_stage === 'Closed-Lost';
  const name = lead.company_name || lead.email;

  return (
    <motion.tr
      {...ROW_MOTION}
      className={`table-row${fresh ? ' row-fresh' : ''}${selected ? ' is-selected' : ''}`}
      {...rowOpenProps(() => onOpenDetail(lead))}
      data-drawer-trigger
      aria-current={selected ? 'true' : undefined}
      style={{ borderBottom: '1px solid var(--border-color)', cursor: 'pointer', opacity: isLost ? 0.6 : 1 }}
    >
      <td style={{ padding: '10px 16px' }}><EntityCell name={name} sub={lead.contact_name} /></td>
      <td style={{ padding: '10px 16px' }} onClick={(e) => e.stopPropagation()}>
        <StageControl
          current={lead.pipeline_stage}
          stages={LEAD_STAGES}
          finalStages={CLOSED_STAGES}
          name={name}
          onMove={(stage) => onStageChange(lead, stage)}
        />
      </td>
      <td style={{ padding: '10px 16px' }}>{lead.tier != null ? <TierBadge tier={lead.tier} /> : <span className="text-color-tertiary">—</span>}</td>
      <td style={{ padding: '10px 16px' }}>
        <AgeCell days={days} late={isLeadStale(lead)} lateLabel={`No stage change for ${days} days`} />
      </td>
    </motion.tr>
  );
}

// Reuses the shared status hues so tags stay meaningful without adding new colors:
// Referral (positive signal) -> success, Warm (needs attention) -> warning, Cold -> neutral.
const CLASSIFICATION_COLORS = {
  Warm: { bg: 'var(--badge-warning-bg)', color: 'var(--badge-warning-fg)' },
  Cold: { bg: 'var(--badge-neutral-bg)', color: 'var(--badge-neutral-fg)' },
  Referral: { bg: 'var(--badge-success-bg)', color: 'var(--badge-success-fg)' },
};

function DetailRow({ label, value }) {
  if (!value) return null;
  return (
    <div style={{ marginBottom: '10px' }}>
      <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '2px' }}>
        {label}
      </div>
      <div style={{ fontSize: '13px', color: 'var(--text-primary)' }}>{value}</div>
    </div>
  );
}

function formatMeetingDate(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function MeetingsSection({ contactId }) {
  const [meetings, setMeetings] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchWithAuth(`/api/setup/contacts/${contactId}/meetings`)
      .then(res => (res.ok ? res.json() : []))
      .then(data => { if (!cancelled) setMeetings(data); })
      .catch(() => { if (!cancelled) setMeetings([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [contactId]);

  return (
    <div style={{ marginTop: '14px' }}>
      <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '4px' }}>
        Meetings
      </div>
      {loading ? (
        <div style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>Loading…</div>
      ) : meetings.length === 0 ? (
        <div style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>No calendar meetings on file.</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          {meetings.map(m => (
            <div key={m.id} style={{
              fontSize: '12px', color: 'var(--text-primary)', background: 'var(--bg-secondary)',
              border: '1px solid var(--border-color)', borderRadius: '6px', padding: '8px 10px',
            }}>
              <div style={{ fontWeight: 600 }}>{formatMeetingDate(m.starts_at) || 'Unscheduled'}</div>
              <div style={{ fontSize: '11px', color: 'var(--text-tertiary)', marginTop: '2px' }}>
                Brief: {m.brief_generated_at ? 'sent' : 'not sent'} · Notes: {m.notes_processed_at ? 'processed' : 'pending'}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function OwnerField({ leadId, owner, onSaved }) {
  const showToast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(owner || '');
  const [saving, setSaving] = useState(false);

  const invalid = value.trim() !== '' && !value.includes('@');

  const save = async () => {
    if (invalid) return;
    setSaving(true);
    try {
      const res = await fetchWithAuth(`/api/setup/contacts/${leadId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ owner: value.trim() }),
      });
      if (!res.ok) throw await apiError(res, "Couldn't update the owner.");
      showToast('Owner updated', 'success');
      setEditing(false);
      onSaved && onSaved();
    } catch (err) {
      showToast(friendlyError(err, "Couldn't update the owner."), 'error');
    } finally {
      setSaving(false);
    }
  };

  if (!editing) {
    return (
      <div style={{ marginBottom: '10px' }}>
        <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '2px' }}>
          Owner
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
          <span style={{ fontSize: '13px', color: owner ? 'var(--text-primary)' : 'var(--text-tertiary)' }}>
            {owner || 'Unassigned'}
          </span>
          {owner && !owner.includes('@') && (
            <span className="badge badge-error" style={{ fontSize: '10px', padding: '2px 6px' }}>
              not an email — won't receive the team digest
            </span>
          )}
          <button onClick={() => { setValue(owner || ''); setEditing(true); }} className="icon-btn" style={{ width: '20px', height: '20px' }} aria-label="Edit owner" title="Edit owner">
            <Pencil size={12} />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div style={{ marginBottom: '10px' }}>
      <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '2px' }}>
        Owner
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
        <input
          className="form-input"
          type="email"
          placeholder="sarah@company.com"
          value={value}
          onChange={e => setValue(e.target.value)}
          style={{ fontSize: '13px', padding: '6px 8px', width: '220px' }}
        />
        <button onClick={save} disabled={saving || invalid} className="icon-btn" style={{ width: '24px', height: '24px' }} aria-label="Save owner" title="Save">
          <Check size={14} />
        </button>
        <button onClick={() => setEditing(false)} className="icon-btn" style={{ width: '24px', height: '24px' }} aria-label="Cancel editing owner" title="Cancel">
          <XIcon size={14} />
        </button>
      </div>
      {invalid && <div style={{ fontSize: '11px', color: 'var(--error-color)', marginTop: '2px' }}>Must be a valid email — used for the daily team digest.</div>}
    </div>
  );
}

function LeadDetailModal({ lead, onClose, onUpdated }) {
  if (!lead) return null;
  const classificationStyle = CLASSIFICATION_COLORS[lead.lead_classification] || { bg: 'var(--bg-secondary)', color: 'var(--text-secondary)' };

  return (
    <Modal isOpen={!!lead} onClose={onClose} title={lead.company_name || lead.email} variant="drawer">
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '14px', flexWrap: 'wrap' }}>
        {lead.lead_classification && (
          <span style={{
            display: 'inline-flex', alignItems: 'center', padding: '3px 10px',
            borderRadius: '20px', fontSize: '11px', fontWeight: 700,
            background: classificationStyle.bg, color: classificationStyle.color,
          }}>
            {lead.lead_classification}
          </span>
        )}
        {lead.tier != null && (
          <TierBadge tier={lead.tier} />
        )}
        {lead.tier_score != null && (
          <span style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{lead.tier_score}/12</span>
        )}
      </div>

      <DetailRow label="Contact" value={lead.contact_name} />
      <DetailRow label="Email" value={lead.email} />
      <OwnerField leadId={lead.id} owner={lead.owner} onSaved={onUpdated} />
      <DetailRow label="Product interest" value={lead.product_type} />
      <DetailRow label="Market" value={lead.market} />
      <DetailRow label="Message intent" value={lead.message_intent} />

      <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '4px', marginTop: '4px' }}>
        Briefing
      </div>
      {lead.briefing_card ? (
        <div style={{
          whiteSpace: 'pre-wrap', fontSize: '12px', lineHeight: 1.6, color: 'var(--text-primary)',
          background: 'var(--bg-secondary)', border: '1px solid var(--border-color)',
          borderRadius: '6px', padding: '10px 12px',
        }}>
          {lead.briefing_card}
        </div>
      ) : (
        <div style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>No briefing card available.</div>
      )}

      <MeetingsSection contactId={lead.id} />
    </Modal>
  );
}

function ClientRow({ client, selected, onStepChange, onOpenDetail, fresh }) {
  const days = daysAgo(client.date_entered_status);
  const isPaused = client.status === 'Paused';
  const name = client.company_name || client.email;

  return (
    <motion.tr
      {...ROW_MOTION}
      className={`table-row${fresh ? ' row-fresh' : ''}${selected ? ' is-selected' : ''}`}
      {...rowOpenProps(() => onOpenDetail(client))}
      data-drawer-trigger
      aria-current={selected ? 'true' : undefined}
      style={{ borderBottom: '1px solid var(--border-color)', cursor: 'pointer', opacity: isPaused ? 0.6 : 1 }}
    >
      <td style={{ padding: '10px 16px' }}><EntityCell name={name} sub={client.contact_name} /></td>
      <td style={{ padding: '10px 16px' }} onClick={(e) => e.stopPropagation()}>
        <StageControl
          current={client.current_step}
          stages={CLIENT_STEPS}
          finalStages={FINAL_STEPS}
          name={name}
          onMove={(step) => onStepChange(client.id, step)}
        />
      </td>
      <td style={{ padding: '10px 16px' }}>{client.tier != null ? <TierBadge tier={client.tier} /> : <span className="text-color-tertiary">—</span>}</td>
      <td style={{ padding: '10px 16px' }}>
        <span className={`badge ${isPaused ? 'badge-neutral' : 'badge-success'}`}>{client.status || 'Active'}</span>
      </td>
      <td style={{ padding: '10px 16px' }}>
        <AgeCell days={days} late={isClientOverdue(client)} lateLabel={`Over the time expected for this step (${days} days)`} />
      </td>
    </motion.tr>
  );
}

function DeliverablesSection({ contactId }) {
  const [deliverables, setDeliverables] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchWithAuth(`/api/setup/contacts/${contactId}/deliverables`)
      .then(res => (res.ok ? res.json() : []))
      .then(data => { if (!cancelled) setDeliverables(data); })
      .catch(() => { if (!cancelled) setDeliverables([]); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [contactId]);

  return (
    <div style={{ marginTop: '14px' }}>
      <div style={{ fontSize: '11px', fontWeight: 600, color: 'var(--text-tertiary)', textTransform: 'uppercase', marginBottom: '4px' }}>
        Deliverables
      </div>
      {loading ? (
        <div style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>Loading…</div>
      ) : deliverables.length === 0 ? (
        <div style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>No deliverables generated yet.</div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          {deliverables.map(d => (
            <div key={d.id} style={{
              fontSize: '12px', color: 'var(--text-primary)', background: 'var(--bg-secondary)',
              border: '1px solid var(--border-color)', borderRadius: '6px', padding: '8px 10px',
              display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px',
            }}>
              <span style={{ fontWeight: 600 }}>{d.step}</span>
              {d.drive_link ? (
                <a href={d.drive_link} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--accent-color)', fontSize: '11px' }}>
                  Open
                </a>
              ) : d.last_error ? (
                <span style={{ fontSize: '11px', color: 'var(--error-color)' }} title="Couldn't be generated. Retry it from the Deliverables page.">failed</span>
              ) : (
                <span style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>pending</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ClientDetailModal({ client, onClose }) {
  if (!client) return null;

  return (
    <Modal isOpen={!!client} onClose={onClose} title={client.company_name || client.email} variant="drawer">
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '14px', flexWrap: 'wrap' }}>
        {client.tier != null && <TierBadge tier={client.tier} />}
        {client.tier_score != null && (
          <span style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>{client.tier_score}/12</span>
        )}
        <span className={`badge ${client.status === 'Paused' ? 'badge-neutral' : 'badge-success'}`}>
          {client.status || 'Active'}
        </span>
      </div>

      <DetailRow label="Contact" value={client.contact_name} />
      <DetailRow label="Email" value={client.email} />
      <DetailRow label="Current step" value={client.current_step} />

      <DeliverablesSection contactId={client.id} />
    </Modal>
  );
}

const ROWS_PER_PAGE = 25;

function TablePagination({ page, totalPages, onPageChange }) {
  if (totalPages <= 1) return null;
  return (
    <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '12px', padding: '12px', borderTop: '1px solid var(--border-color)' }}>
      <Button variant="ghost" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>&lt; Prev</Button>
      <span className="text-xs text-color-secondary">Page {page} of {totalPages}</span>
      <Button variant="ghost" disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}>Next &gt;</Button>
    </div>
  );
}

// Left-to-right stages with counts: reads as flow and filters on click. A
// red dot marks a stage holding stale/overdue items. Terminal stages (won,
// lost, finished) sit apart at the end.
function FunnelStrip({ stages, finalStages, counts, lateCounts, total, active, onSelect, noun }) {
  const flow = stages.filter((s) => !finalStages.includes(s));
  const ends = stages.filter((s) => finalStages.includes(s));
  const largest = Math.max(1, ...stages.map((s) => counts[s]));
  const segment = (stage) => (
    <button
      key={stage}
      type="button"
      className={`funnel-step${active === stage ? ' active' : ''}${counts[stage] ? '' : ' is-empty'}`}
      onClick={() => onSelect(active === stage ? 'ALL' : stage)}
      title={`${stage}: ${counts[stage]} ${noun}${lateCounts[stage] ? ` (${lateCounts[stage]} need attention)` : ''}`}
      aria-pressed={active === stage}
    >
      <span className="funnel-label">{shortLabel(stage)}</span>
      {lateCounts[stage] > 0 && <span className="age-dot" aria-hidden="true" />}
      <CountBadge className="funnel-count" count={counts[stage]} />
      <span className="funnel-share" aria-hidden="true">
        <span style={{ width: `${(counts[stage] / largest) * 100}%` }} />
      </span>
    </button>
  );
  return (
    <div className="funnel" role="group" aria-label={`Filter ${noun} by stage`}>
      <button
        type="button"
        className={`funnel-step funnel-all${active === 'ALL' ? ' active' : ''}`}
        onClick={() => onSelect('ALL')}
        aria-pressed={active === 'ALL'}
      >
        <span className="funnel-label">All</span>
        <CountBadge className="funnel-count" count={total} />
      </button>
      <span className="funnel-divider" aria-hidden="true" />
      {flow.map((stage, i) => (
        <React.Fragment key={stage}>
          {i > 0 && <ChevronDown size={12} className="funnel-arrow" aria-hidden="true" />}
          {segment(stage)}
        </React.Fragment>
      ))}
      <span className="funnel-divider" aria-hidden="true" />
      {ends.map(segment)}
    </div>
  );
}

// "What needs me today?" in one line, doubling as a filter.
function AttentionLine({ count, message, active, onToggle, calmMessage }) {
  if (count === 0) {
    return (
      <div className="attention-line is-calm">
        <CheckCircle2 size={14} /> {calmMessage}
      </div>
    );
  }
  return (
    <button type="button" className={`attention-line${active ? ' active' : ''}`} onClick={onToggle} aria-pressed={active}>
      <AlertTriangle size={14} />
      <span>{message}</span>
      <span className="attention-action">{active ? 'Show all' : 'Show them'}</span>
    </button>
  );
}

export default function PipelinePage() {
  const showToast = useToast();
  const confirm = useConfirm();
  const [activeTab, setActiveTab] = useState('leads');
  const [leads, setLeads] = useState([]);
  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedLeadId, setSelectedLeadId] = useState(null);
  const [selectedClientId, setSelectedClientId] = useState(null);
  const [stageFilter, setStageFilter] = useState('ALL');
  const [stepFilter, setStepFilter] = useState('ALL');
  const [leadsPage, setLeadsPage] = useState(1);
  const [clientsPage, setClientsPage] = useState(1);
  // `loading` is only the first load (full-page spinner); later refreshes
  // update in place so an open detail panel doesn't blink away.
  const [refreshing, setRefreshing] = useState(false);
  // Rows just moved, glowing briefly so the change is visible where it landed.
  const [freshIds, setFreshIds] = useState(() => new Set());
  const markFresh = useCallback((id) => {
    setFreshIds(prev => new Set(prev).add(id));
    setTimeout(() => setFreshIds(prev => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    }), 2600);
  }, []);

  const fetchData = useCallback(async () => {
    try {
      setRefreshing(true);
      const [leadsRes, clientsRes] = await Promise.all([
        fetchWithAuth('/api/setup/contacts?category=LEAD'),
        fetchWithAuth('/api/setup/contacts?category=CLIENT'),
      ]);
      if (!leadsRes.ok) throw await apiError(leadsRes, "Couldn't load the pipeline.");
      if (!clientsRes.ok) throw await apiError(clientsRes, "Couldn't load the pipeline.");
      setLeads(await leadsRes.json());
      setClients(await clientsRes.json());
    } catch (err) {
      showToast(friendlyError(err, "Couldn't load the pipeline."), 'error');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [showToast]);

  useEffect(() => { fetchData(); }, [fetchData]);

  const handleStageChange = async (lead, newStage) => {
    const wasWon = newStage === 'Closed-Won';
    // Winning a lead creates a client record that starts onboarding; moving
    // the lead back later doesn't undo that, so ask first.
    if (wasWon) {
      const ok = await confirm({
        title: 'Mark this lead as won?',
        message: 'It becomes a client and starts onboarding at "Client Presentation". Moving it back later does not remove the client.',
        details: [['Lead', lead.company_name || lead.contact_name || lead.email], ['Email', lead.email]],
        confirmLabel: 'Mark as won',
      });
      if (!ok) return;
    }
    try {
      const res = await fetchWithAuth(`/api/setup/contacts/${lead.id}/stage`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stage: newStage }),
      });
      if (!res.ok) throw await apiError(res, "Couldn't move that lead.");
      showToast(wasWon ? 'Lead won and converted to a client!' : `Moved to "${newStage}"`, 'success');
      markFresh(lead.id);
      await fetchData();
    } catch (err) {
      showToast(friendlyError(err, "Couldn't move that lead."), 'error');
    }
  };

  const handleStepChange = async (clientId, newStep) => {
    try {
      const res = await fetchWithAuth(`/api/setup/contacts/${clientId}/step`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ step: newStep }),
      });
      // The server explains a refused move (e.g. which steps must finish
      // before Expansion); show that instead of a generic failure.
      if (!res.ok) throw await apiError(res, "Couldn't move that client.");
      showToast(`Moved to "${newStep}"`, 'success');
      markFresh(clientId);
      await fetchData();
    } catch (err) {
      showToast(friendlyError(err, "Couldn't move that client."), 'error');
    }
  };

  const countBy = (items, key, stages, predicate = () => true) => stages.reduce((acc, s) => {
    acc[s] = items.filter(item => item[key] === s && predicate(item)).length;
    return acc;
  }, {});
  const leadStageCounts = countBy(leads, 'pipeline_stage', LEAD_STAGES);
  const leadLateCounts = countBy(leads, 'pipeline_stage', LEAD_STAGES, isLeadStale);
  const clientStepCounts = countBy(clients, 'current_step', CLIENT_STEPS);
  const clientLateCounts = countBy(clients, 'current_step', CLIENT_STEPS, isClientOverdue);
  const staleLeadCount = leads.filter(isLeadStale).length;
  const overdueClientCount = clients.filter(isClientOverdue).length;

  // Filters: 'ALL', a stage/step name, or 'ATTENTION' (stale/overdue only).
  const applyFilter = (items, filter, key, isLate) => (
    filter === 'ALL' ? items
      : filter === 'ATTENTION' ? items.filter(isLate)
        : items.filter(item => item[key] === filter)
  );
  const filteredLeads = applyFilter(leads, stageFilter, 'pipeline_stage', isLeadStale);
  const filteredClients = applyFilter(clients, stepFilter, 'current_step', isClientOverdue);

  const leadsTotalPages = Math.ceil(filteredLeads.length / ROWS_PER_PAGE) || 1;
  const clientsTotalPages = Math.ceil(filteredClients.length / ROWS_PER_PAGE) || 1;

  const paginatedLeads = filteredLeads.slice((leadsPage - 1) * ROWS_PER_PAGE, leadsPage * ROWS_PER_PAGE);
  const paginatedClients = filteredClients.slice((clientsPage - 1) * ROWS_PER_PAGE, clientsPage * ROWS_PER_PAGE);

  const handleStageFilter = (stage) => { setStageFilter(stage); setLeadsPage(1); };
  const handleStepFilter = (step) => { setStepFilter(step); setClientsPage(1); };

  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100%' }}>
        <Loader size={24} className="spin-animation" style={{ color: 'var(--accent-color)' }} />
      </div>
    );
  }

  const onLeads = activeTab === 'leads';
  const emptyMessage = (filter, noun, unit) => (
    filter === 'ATTENTION' ? `No ${noun} need attention right now.`
      : filter === 'ALL' ? `No ${noun} yet.`
        : `No ${noun} in ${unit} "${filter}".`
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', overflow: 'hidden' }}>
      {/* Tab Bar */}
      <div data-tour="pipeline-tabs" style={{
        display: 'flex', alignItems: 'center', gap: '4px',
        padding: '10px 20px', borderBottom: '1px solid var(--border-color)',
        background: 'var(--bg-primary)', flexShrink: 0,
      }}>
        <PageTourButton steps={pipelineTourSteps} tourKey="pipeline" compact />
        {[{ key: 'leads', label: 'Leads', count: leads.length }, { key: 'clients', label: 'Clients', count: clients.length }].map(tab => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`tab-btn ${activeTab === tab.key ? 'active' : ''}`}
          >
            {tab.label}
            <CountBadge count={tab.count} style={{
              marginLeft: '8px', padding: '1px 7px', borderRadius: '20px', fontSize: '11px',
              background: activeTab === tab.key ? 'color-mix(in srgb, var(--accent-contrast) 25%, transparent)' : 'var(--bg-tertiary)',
              color: activeTab === tab.key ? 'var(--accent-contrast)' : 'var(--text-tertiary)',
            }} />
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <button type="button" className="icon-btn" onClick={fetchData} disabled={refreshing} aria-label="Refresh" title="Refresh">
          <RefreshCw size={16} className={refreshing ? 'spin-animation' : ''} />
        </button>
      </div>

      {/* Funnel + what needs attention */}
      <div data-tour="pipeline-filters" className="pipeline-overview">
        {onLeads ? (
          <>
            <FunnelStrip
              stages={LEAD_STAGES}
              finalStages={CLOSED_STAGES}
              counts={leadStageCounts}
              lateCounts={leadLateCounts}
              total={leads.length}
              active={stageFilter}
              onSelect={handleStageFilter}
              noun="leads"
            />
            <AttentionLine
              count={staleLeadCount}
              message={`${staleLeadCount} ${staleLeadCount === 1 ? "lead hasn't" : "leads haven't"} moved in over ${LEAD_STALE_DAYS} days`}
              calmMessage="Every open lead has moved in the last two weeks."
              active={stageFilter === 'ATTENTION'}
              onToggle={() => handleStageFilter(stageFilter === 'ATTENTION' ? 'ALL' : 'ATTENTION')}
            />
          </>
        ) : (
          <>
            <FunnelStrip
              stages={CLIENT_STEPS}
              finalStages={FINAL_STEPS}
              counts={clientStepCounts}
              lateCounts={clientLateCounts}
              total={clients.length}
              active={stepFilter}
              onSelect={handleStepFilter}
              noun="clients"
            />
            <AttentionLine
              count={overdueClientCount}
              message={`${overdueClientCount} ${overdueClientCount === 1 ? 'client is' : 'clients are'} past the expected time for their step`}
              calmMessage="Every active client is on schedule."
              active={stepFilter === 'ATTENTION'}
              onToggle={() => handleStepFilter(stepFilter === 'ATTENTION' ? 'ALL' : 'ATTENTION')}
            />
          </>
        )}
      </div>

      {/* Table */}
      <div data-tour="pipeline-table" style={{ flex: 1, overflowY: 'auto', padding: '20px' }}>
        {onLeads && (
          filteredLeads.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>{emptyMessage(stageFilter, 'leads', 'stage')}</div>
          ) : (
            <div className="data-table-card">
              <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                    <th className="table-header-cell">Lead</th>
                    <th className="table-header-cell">Stage</th>
                    <th className="table-header-cell">Tier</th>
                    <th className="table-header-cell">In stage</th>
                  </tr>
                </thead>
                <tbody>
                  <AnimatePresence initial={false}>
                    {paginatedLeads.map(lead => (
                      <LeadRow key={lead.id} lead={lead} selected={selectedLeadId === lead.id} fresh={freshIds.has(lead.id)} onStageChange={handleStageChange} onOpenDetail={(l) => setSelectedLeadId(prev => (prev === l.id ? null : l.id))} />
                    ))}
                  </AnimatePresence>
                </tbody>
              </table>
              <TablePagination page={leadsPage} totalPages={leadsTotalPages} onPageChange={setLeadsPage} />
            </div>
          )
        )}

        {!onLeads && (
          filteredClients.length === 0 ? (
            <div style={{ textAlign: 'center', padding: '64px 0', color: 'var(--text-tertiary)' }}>{emptyMessage(stepFilter, 'clients', 'step')}</div>
          ) : (
            <div className="data-table-card">
              <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
                <thead>
                  <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
                    <th className="table-header-cell">Client</th>
                    <th className="table-header-cell">Step</th>
                    <th className="table-header-cell">Tier</th>
                    <th className="table-header-cell">Status</th>
                    <th className="table-header-cell">In step</th>
                  </tr>
                </thead>
                <tbody>
                  <AnimatePresence initial={false}>
                    {paginatedClients.map(client => (
                      <ClientRow key={client.id} client={client} selected={selectedClientId === client.id} fresh={freshIds.has(client.id)} onStepChange={handleStepChange} onOpenDetail={(c) => setSelectedClientId(prev => (prev === c.id ? null : c.id))} />
                    ))}
                  </AnimatePresence>
                </tbody>
              </table>
              <TablePagination page={clientsPage} totalPages={clientsTotalPages} onPageChange={setClientsPage} />
            </div>
          )
        )}
      </div>

      <LeadDetailModal lead={leads.find(l => l.id === selectedLeadId) || null} onClose={() => setSelectedLeadId(null)} onUpdated={fetchData} />
      <ClientDetailModal client={clients.find(c => c.id === selectedClientId) || null} onClose={() => setSelectedClientId(null)} />
    </div>
  );
}
