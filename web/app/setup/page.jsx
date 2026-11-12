"use client";

import React, { useState, useEffect, useCallback } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { fetchWithAuth } from '../components/AuthProvider';
import { Upload, Plus, Trash2, AlertCircle, CheckCircle2, FileText, Download, Loader, RefreshCw, UserCircle2 } from '../components/icons';
import { useToast } from '../components/ToastContext';
import { useConfirm } from '../components/ConfirmDialog';
import { apiError, friendlyError } from '../components/errors';
import { Button } from '../components/Button';
import Modal from '../components/Modal';
import { CountBadge } from '../components/live';
import { PageTourButton } from '../components/PageTour';
import { setupTourSteps } from '../components/tourContent';

const VALID_STAGES = ["Referral/Sourcing", "New Referral", "Contacted", "Qualified", "Proposal Sent", "Negotiation", "Closed-Won", "Closed-Lost"];
const VALID_STEPS = ["Client Presentation", "Pre-Client Onboarding", "Reimbursement Strategy & Payment", "Infrastructure Setup", "Placement", "Marketing & Social Media Outreach", "Expansion", "Finished/Paused"];
const SOURCES = ['Referral', 'Inbound', 'Outbound', 'Social Media', 'Event', 'Other'];

// One entry per record type: tab label, badge tone, and what it means for
// the rest of the app (shown on the type picker and under the tabs).
const CATEGORIES = {
  LEAD: {
    label: 'Lead', plural: 'Leads', badge: 'badge-warning',
    hint: 'A prospect moving through the sales pipeline.',
    about: 'Leads show up on the Pipeline page and get scored, briefed and nudged when they stall.',
  },
  CLIENT: {
    label: 'Client', plural: 'Clients', badge: 'badge-success',
    hint: 'An account going through onboarding steps.',
    about: 'Clients show up on the Pipeline page; each onboarding step can generate a deliverable.',
  },
  VENDOR: {
    label: 'Vendor', plural: 'Vendors', badge: 'badge-neutral',
    hint: 'A supplier. Their email is never treated as a lead.',
    about: 'Email from vendors is triaged normally but never turned into a new lead.',
  },
  INTERNAL: {
    label: 'Internal', plural: 'Internal', badge: 'badge-neutral',
    hint: 'Your own team. Never treated as a lead.',
    about: 'Your own team’s addresses or domains, so internal mail is never mistaken for a lead.',
  },
};
const CATEGORY_KEYS = Object.keys(CATEGORIES);
const ALL_ABOUT = 'Everyone ArcAgent should recognize in your inbox. Use an address like jo@acme.com, or @acme.com to match a whole domain.';

const ROWS_PER_PAGE = 25;

const TEMPLATE_CSV = "category,company_name,contact_name,email,pipeline_stage,current_step,tier,source,owner,status,date_entered_status\nLEAD,Acme Corp,John Doe,john@acme.com,Contacted,,,Referral,sarah@company.com,Active,2026-09-01T00:00:00Z\nCLIENT,Beta Inc,Jane Smith,jane@beta.com,,Pre-Client Onboarding,1,,,Active,2026-09-01T00:00:00Z\nVENDOR,,,@vendor.com,,,,,,,";

const EMPTY_FORM = {
  category: 'LEAD',
  company_name: '',
  contact_name: '',
  email: '',
  pipeline_stage: VALID_STAGES[0],
  current_step: VALID_STEPS[0],
  tier: '',
  source: '',
  owner: '',
  status: 'Active',
};

const isPerson = (category) => category === 'LEAD' || category === 'CLIENT';
const isDomainRule = (contact) => (contact.email || '').startsWith('@');

function displayName(c) {
  if (c.company_name) return c.company_name;
  if (c.contact_name) return c.contact_name;
  if (isDomainRule(c)) return `Everyone at ${c.email.slice(1)}`;
  return c.email;
}

function downloadTemplate() {
  const url = window.URL.createObjectURL(new Blob([TEMPLATE_CSV], { type: 'text/csv' }));
  const a = document.createElement('a');
  a.hidden = true;
  a.href = url;
  a.download = 'contacts_import_template.csv';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.URL.revokeObjectURL(url);
}

const ROW_MOTION = {
  initial: { opacity: 0, y: -4 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, x: 32, transition: { duration: 0.22 } },
  transition: { duration: 0.2 },
};

function TierBadge({ tier }) {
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

function ContactRow({ contact, onDelete }) {
  const name = displayName(contact);
  const sub = [contact.company_name && contact.contact_name, name !== contact.email && contact.email].filter(Boolean).join(' · ');
  const category = CATEGORIES[contact.category];
  const state = contact.pipeline_stage || contact.current_step;

  let details;
  if (contact.category === 'LEAD') {
    const badOwner = contact.owner && !contact.owner.includes('@');
    details = (
      <>
        <div className="text-sm truncate" style={{ maxWidth: '220px', color: contact.owner ? 'var(--text-primary)' : 'var(--text-tertiary)' }} title={contact.owner || undefined}>
          {contact.owner || 'No owner'}
        </div>
        {badOwner ? (
          <div className="text-xs" style={{ color: 'var(--error-color)' }}>Not an email, so no team digest</div>
        ) : contact.source ? (
          <div className="text-xs text-color-tertiary">via {contact.source}</div>
        ) : null}
      </>
    );
  } else if (contact.category === 'CLIENT') {
    details = <span className={`badge ${contact.status === 'Paused' ? 'badge-neutral' : 'badge-success'}`}>{contact.status || 'Active'}</span>;
  } else {
    details = <span className="text-xs text-color-tertiary">{isDomainRule(contact) ? 'Whole domain' : 'One address'}</span>;
  }

  return (
    <motion.tr {...ROW_MOTION} className="table-row" style={{ borderBottom: '1px solid var(--border-color)' }}>
      <td style={{ padding: '10px 16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div className="entity-avatar">{(isDomainRule(contact) ? '@' : name.charAt(0)).toUpperCase()}</div>
          <div style={{ minWidth: 0 }}>
            <div className="text-sm font-semibold truncate" style={{ maxWidth: '280px' }} title={name}>{name}</div>
            {sub && <div className="text-xs text-color-secondary truncate" style={{ maxWidth: '280px' }} title={sub}>{sub}</div>}
          </div>
        </div>
      </td>
      <td style={{ padding: '10px 16px' }}>
        <span className={`badge ${category?.badge || 'badge-neutral'}`}>{category?.label || contact.category}</span>
      </td>
      <td style={{ padding: '10px 16px' }}>
        {state ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span className="text-sm truncate" style={{ maxWidth: '220px' }} title={state}>{state}</span>
            {contact.tier != null && <TierBadge tier={contact.tier} />}
          </div>
        ) : <span className="text-color-tertiary">—</span>}
      </td>
      <td style={{ padding: '10px 16px' }}>{details}</td>
      <td style={{ padding: '10px 16px', textAlign: 'right' }}>
        <button
          type="button"
          className="icon-btn row-actions"
          onClick={() => onDelete(contact)}
          aria-label={`Delete ${name}`}
          title="Delete"
          style={{ color: 'var(--error-color)' }}
        >
          <Trash2 size={16} />
        </button>
      </td>
    </motion.tr>
  );
}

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

function Field({ label, hint, error, span, children }) {
  return (
    <label className={`form-field${span ? ' span-2' : ''}`}>
      <span className="form-label">{label}</span>
      {children}
      {error ? <span className="form-hint is-error">{error}</span> : hint ? <span className="form-hint">{hint}</span> : null}
    </label>
  );
}

function AddContactModal({ isOpen, initialCategory, onClose, onSaved }) {
  const showToast = useToast();
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (isOpen) setForm({ ...EMPTY_FORM, category: initialCategory || 'LEAD' });
  }, [isOpen, initialCategory]);

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const { category } = form;
  const ownerError = category === 'LEAD' && form.owner.trim() && !form.owner.includes('@')
    ? 'Must be an email address. The daily team digest is sent to it.'
    : null;
  const emailError = !isPerson(category) && form.email.trim() && !form.email.includes('@')
    ? 'Use a full address (jo@acme.com) or a domain starting with @ (@acme.com).'
    : null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (ownerError || emailError) return;
    const payload = { ...form, email: form.email.trim(), owner: form.owner.trim() };
    if (category !== 'LEAD') {
      delete payload.pipeline_stage;
      delete payload.source;
      delete payload.owner;
    }
    if (category !== 'CLIENT') {
      delete payload.current_step;
      delete payload.tier;
      delete payload.status;
    }
    if (!isPerson(category)) delete payload.contact_name;
    Object.keys(payload).forEach((key) => { if (payload[key] === '') delete payload[key]; });
    if (payload.tier) payload.tier = parseInt(payload.tier, 10);

    setSaving(true);
    try {
      const res = await fetchWithAuth('/api/setup/contacts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw await apiError(res, "Couldn't add the contact.");
      showToast(`${CATEGORIES[category].label} added`, 'success');
      onSaved(category);
    } catch (err) {
      showToast(friendlyError(err, "Couldn't add the contact."), 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Add a contact" width={560}>
      <form onSubmit={handleSubmit} className="flex-col gap-4">
        <div>
          <div className="form-section-label" id="contact-type-label">Type</div>
          <div className="choice-grid" role="radiogroup" aria-labelledby="contact-type-label">
            {CATEGORY_KEYS.map((key) => (
              <button
                key={key}
                type="button"
                role="radio"
                aria-checked={category === key}
                className="choice-card"
                onClick={() => setForm((f) => ({ ...f, category: key }))}
              >
                <span className="choice-card-title">{CATEGORIES[key].label}</span>
                <span className="choice-card-hint">{CATEGORIES[key].hint}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="form-grid">
          {isPerson(category) ? (
            <>
              <Field label="Company">
                <input className="form-input" value={form.company_name} onChange={set('company_name')} placeholder="Acme Corp" />
              </Field>
              <Field label="Contact name">
                <input className="form-input" value={form.contact_name} onChange={set('contact_name')} placeholder="John Doe" />
              </Field>
              <Field label="Email" span>
                <input required className="form-input" type="email" value={form.email} onChange={set('email')} placeholder="john@acme.com" />
              </Field>
            </>
          ) : (
            <>
              <Field label="Email or domain" error={emailError} hint="Start with @ to cover everyone at that domain." span>
                <input required className="form-input" value={form.email} onChange={set('email')} placeholder="billing@vendor.com or @vendor.com" />
              </Field>
              <Field label="Name (optional)" span>
                <input className="form-input" value={form.company_name} onChange={set('company_name')} placeholder={category === 'VENDOR' ? 'Vendor Ltd' : 'Our team'} />
              </Field>
            </>
          )}

          {category === 'LEAD' && (
            <>
              <Field label="Pipeline stage">
                <select className="form-input" value={form.pipeline_stage} onChange={set('pipeline_stage')}>
                  {VALID_STAGES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </Field>
              <Field label="Source">
                <select className="form-input" value={form.source} onChange={set('source')}>
                  <option value="">Not specified</option>
                  {SOURCES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </Field>
              <Field label="Owner" error={ownerError} hint="Receives this lead in the daily team digest." span>
                <input className="form-input" type="email" value={form.owner} onChange={set('owner')} placeholder="sarah@company.com" />
              </Field>
            </>
          )}

          {category === 'CLIENT' && (
            <>
              <Field label="Onboarding step" span>
                <select className="form-input" value={form.current_step} onChange={set('current_step')}>
                  {VALID_STEPS.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </Field>
              <Field label="Tier">
                <select className="form-input" value={form.tier} onChange={set('tier')}>
                  <option value="">Not set</option>
                  {[1, 2, 3, 4].map((t) => <option key={t} value={t}>Tier {t}{t === 1 ? ' (top)' : ''}</option>)}
                </select>
              </Field>
              <Field label="Status">
                <select className="form-input" value={form.status} onChange={set('status')}>
                  <option value="Active">Active</option>
                  <option value="Paused">Paused</option>
                </select>
              </Field>
            </>
          )}
        </div>

        <div className="flex-row justify-end gap-2" style={{ marginTop: '4px' }}>
          <Button variant="outline" type="button" onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" isLoading={saving} loadingText="Saving..." disabled={!!(ownerError || emailError)}>
            Add {CATEGORIES[category].label.toLowerCase()}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// The server prefixes each message with "Row N:", which the list already shows.
const stripRowPrefix = (msg) => msg.replace(/^Row \d+:\s*/, '');

function ImportModal({ isOpen, onClose, onImported }) {
  const showToast = useToast();
  const [file, setFile] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(null); // 'checking' | 'importing' | null
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!isOpen) {
      setFile(null);
      setReport(null);
      setBusy(null);
      setDragging(false);
    }
  }, [isOpen]);

  // Checking starts as soon as a file is picked: there's nothing to decide in between.
  const checkFile = async (picked) => {
    if (!picked) return;
    if (!/\.csv$/i.test(picked.name)) {
      showToast('Choose a .csv file. You can start from the template.', 'error');
      return;
    }
    setFile(picked);
    setReport(null);
    setBusy('checking');
    const body = new FormData();
    body.append('file', picked);
    try {
      const res = await fetchWithAuth('/api/setup/contacts/validate', { method: 'POST', body });
      if (!res.ok) throw await apiError(res, "Couldn't check that file. Make sure it's a CSV made from the template.");
      setReport(await res.json());
    } catch (err) {
      showToast(friendlyError(err, "Couldn't check that file. Make sure it's a CSV made from the template."), 'error');
      setFile(null);
    } finally {
      setBusy(null);
    }
  };

  const validRows = report ? report.filter((r) => r.is_valid) : [];
  const invalidRows = report ? report.filter((r) => !r.is_valid) : [];

  const handleImport = async () => {
    if (validRows.length === 0) return;
    setBusy('importing');
    try {
      const res = await fetchWithAuth('/api/setup/contacts/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ contacts: validRows.map((r) => r.data) }),
      });
      if (!res.ok) throw await apiError(res, "The import didn't go through. Please try again.");
      showToast(`Imported ${validRows.length} ${validRows.length === 1 ? 'contact' : 'contacts'}`, 'success');
      onImported();
    } catch (err) {
      showToast(friendlyError(err, "The import didn't go through. Please try again."), 'error');
    } finally {
      setBusy(null);
    }
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    checkFile(e.dataTransfer.files?.[0]);
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Import contacts from CSV" width={600}>
      <div className="flex-col gap-4">
        {!report ? (
          <>
            <label
              className={`drop-zone${dragging ? ' is-dragging' : ''}${busy ? ' is-busy' : ''}`}
              onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <input
                type="file"
                accept=".csv,text/csv"
                className="sr-only"
                disabled={!!busy}
                onChange={(e) => { checkFile(e.target.files[0]); e.target.value = ''; }}
              />
              <span className="drop-zone-icon">
                {busy ? <Loader size={20} className="spin-animation" /> : <Upload size={20} />}
              </span>
              {busy ? (
                <span className="text-sm font-semibold">Checking {file?.name}…</span>
              ) : (
                <>
                  <span className="text-sm font-semibold">Drop a CSV here, or <span style={{ textDecoration: 'underline', textUnderlineOffset: '3px' }}>browse</span></span>
                  <span className="text-xs text-color-tertiary">Every row is checked before anything is imported.</span>
                </>
              )}
            </label>

            <div className="import-help">
              <div className="flex-col gap-1" style={{ minWidth: 0 }}>
                <span className="text-sm font-semibold">Start from the template</span>
                <span className="text-xs text-color-secondary">
                  Every row needs a <code>category</code> (LEAD, CLIENT, VENDOR or INTERNAL) and an <code>email</code>.
                  Leads also need a <code>pipeline_stage</code>; clients need a <code>current_step</code>.
                </span>
              </div>
              <Button variant="outline" type="button" onClick={downloadTemplate} style={{ flexShrink: 0, fontSize: '12px', padding: '6px 12px' }}>
                <Download size={14} /> Template
              </Button>
            </div>
          </>
        ) : (
          <>
            <div className="import-file">
              <FileText size={18} className="text-color-secondary" />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="text-sm font-semibold truncate">{file?.name}</div>
                <div className="text-xs text-color-tertiary">{report.length} {report.length === 1 ? 'row' : 'rows'} · {((file?.size || 0) / 1024).toFixed(1)} KB</div>
              </div>
              <button type="button" className="link-button" onClick={() => { setReport(null); setFile(null); }} disabled={!!busy}>
                Choose another file
              </button>
            </div>

            {report.length === 0 ? (
              <div className="text-sm text-color-secondary">That file has a header but no rows under it.</div>
            ) : (
              <div className="import-summary">
                <span className="badge badge-success"><CheckCircle2 size={12} /> {validRows.length} ready to import</span>
                {invalidRows.length > 0 && (
                  <span className="badge badge-error"><AlertCircle size={12} /> {invalidRows.length} with problems</span>
                )}
              </div>
            )}

            {invalidRows.length > 0 && (
              <div className="flex-col gap-2">
                <div className="text-xs text-color-secondary">
                  {validRows.length > 0
                    ? 'These rows will be skipped. Fix them in the file and import it again to add them.'
                    : 'Fix these rows in the file, then choose it again.'}
                </div>
                <div className="import-issues">
                  {invalidRows.map((row) => (
                    <div key={row.row} className="import-issue">
                      <span className="import-issue-row">Row {row.row}</span>
                      <div className="flex-col gap-1" style={{ minWidth: 0 }}>
                        {row.errors.map((err, i) => <span key={i}>{stripRowPrefix(err)}</span>)}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}

        <div className="flex-row justify-end gap-2" style={{ marginTop: '4px' }}>
          <Button variant="outline" type="button" onClick={onClose}>Cancel</Button>
          {report && (
            <Button
              variant="primary"
              type="button"
              onClick={handleImport}
              isLoading={busy === 'importing'}
              loadingText="Importing..."
              disabled={validRows.length === 0}
            >
              Import {validRows.length} {validRows.length === 1 ? 'contact' : 'contacts'}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}

function EmptyState({ title, body, children }) {
  return (
    <div className="empty-state">
      <span className="empty-state-icon"><UserCircle2 size={22} /></span>
      <div className="empty-state-title">{title}</div>
      {body && <div className="empty-state-body">{body}</div>}
      {children && <div className="empty-state-actions">{children}</div>}
    </div>
  );
}

export default function SetupPage() {
  const showToast = useToast();
  const confirm = useConfirm();
  const [contacts, setContacts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [filterCategory, setFilterCategory] = useState('ALL');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);

  // Loaded once and filtered here, so every tab can show its count.
  const fetchContacts = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await fetchWithAuth('/api/setup/contacts');
      if (!res.ok) throw await apiError(res, "Couldn't load contacts.");
      setContacts(await res.json());
    } catch (err) {
      showToast(friendlyError(err, "Couldn't load contacts."), 'error');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [showToast]);

  useEffect(() => { fetchContacts(); }, [fetchContacts]);

  const handleDelete = async (contact) => {
    const ok = await confirm({
      title: `Delete this ${(CATEGORIES[contact.category]?.label || 'record').toLowerCase()}?`,
      message: 'It is removed from ArcAgent. This cannot be undone.',
      details: [
        ['Name', displayName(contact)],
        ['Email', contact.email],
      ],
      confirmLabel: 'Delete',
      tone: 'danger',
    });
    if (!ok) return;
    try {
      const res = await fetchWithAuth(`/api/setup/contacts/${contact.id}`, { method: 'DELETE' });
      if (!res.ok) throw await apiError(res, "Couldn't delete that record.");
      setContacts((prev) => prev.filter((c) => c.id !== contact.id));
      showToast('Deleted', 'success', { sound: 'delete' });
    } catch (err) {
      showToast(friendlyError(err, "Couldn't delete that record."), 'error');
    }
  };

  const selectCategory = (key) => { setFilterCategory(key); setPage(1); };
  const openAdd = () => setShowAdd(true);
  const openImport = () => setShowImport(true);

  const counts = CATEGORY_KEYS.reduce((acc, key) => {
    acc[key] = contacts.filter((c) => c.category === key).length;
    return acc;
  }, {});

  const query = search.trim().toLowerCase();
  const filtered = contacts.filter((c) => (
    (filterCategory === 'ALL' || c.category === filterCategory)
    && (!query || [c.company_name, c.contact_name, c.email, c.owner].some((v) => v && v.toLowerCase().includes(query)))
  ));
  const totalPages = Math.ceil(filtered.length / ROWS_PER_PAGE) || 1;
  const currentPage = Math.min(page, totalPages);
  const visible = filtered.slice((currentPage - 1) * ROWS_PER_PAGE, currentPage * ROWS_PER_PAGE);
  const activeCategory = CATEGORIES[filterCategory];

  const tabs = [
    { key: 'ALL', label: 'All', count: contacts.length },
    ...CATEGORY_KEYS.map((key) => ({ key, label: CATEGORIES[key].plural, count: counts[key] })),
  ];

  let body;
  if (loading) {
    body = (
      <div role="status" aria-label="Loading" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '200px' }}>
        <Loader size={24} className="spin-animation" style={{ color: 'var(--accent-color)' }} />
      </div>
    );
  } else if (contacts.length === 0) {
    body = (
      <EmptyState
        title="No contacts yet"
        body="Add your leads, clients, vendors and your own team's addresses so ArcAgent knows who is who in your inbox. Bringing over a list? Import it from a spreadsheet."
      >
        <Button variant="outline" onClick={openImport}><Upload size={16} /> Import CSV</Button>
        <Button variant="primary" onClick={openAdd}><Plus size={16} /> Add contact</Button>
      </EmptyState>
    );
  } else if (filtered.length === 0) {
    body = query ? (
      <EmptyState title={`No matches for "${search.trim()}"`} body={activeCategory ? `Searched ${activeCategory.plural.toLowerCase()} only.` : null}>
        <Button variant="outline" onClick={() => setSearch('')}>Clear search</Button>
      </EmptyState>
    ) : (
      <EmptyState title={`No ${activeCategory.plural.toLowerCase()} yet`} body={activeCategory.about}>
        <Button variant="primary" onClick={openAdd}><Plus size={16} /> Add {activeCategory.label.toLowerCase()}</Button>
      </EmptyState>
    );
  } else {
    body = (
      <div className="data-table-card">
        <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
          <thead>
            <tr style={{ backgroundColor: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)' }}>
              <th className="table-header-cell">Contact</th>
              <th className="table-header-cell">Type</th>
              <th className="table-header-cell">Stage / step</th>
              <th className="table-header-cell">Details</th>
              <th className="table-header-cell" style={{ width: '56px' }}><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <AnimatePresence initial={false}>
              {visible.map((c) => <ContactRow key={c.id} contact={c} onDelete={handleDelete} />)}
            </AnimatePresence>
          </tbody>
        </table>
        <TablePagination page={currentPage} totalPages={totalPages} onPageChange={setPage} />
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: 'calc(100vh - 64px)', overflow: 'hidden' }}>
      {/* Tab Bar */}
      <div style={{
        display: 'flex', alignItems: 'center', gap: '4px', flexWrap: 'wrap',
        padding: '10px 20px', borderBottom: '1px solid var(--border-color)',
        background: 'var(--bg-primary)', flexShrink: 0,
      }}>
        <PageTourButton steps={setupTourSteps} tourKey="setup" compact />
        {tabs.map((tab) => (
          <button
            key={tab.key}
            onClick={() => selectCategory(tab.key)}
            className={`tab-btn ${filterCategory === tab.key ? 'active' : ''}`}
            aria-pressed={filterCategory === tab.key}
          >
            {tab.label}
            <CountBadge count={tab.count} style={{
              marginLeft: '8px', padding: '1px 7px', borderRadius: '20px', fontSize: '11px',
              background: filterCategory === tab.key ? 'color-mix(in srgb, var(--accent-contrast) 25%, transparent)' : 'var(--bg-tertiary)',
              color: filterCategory === tab.key ? 'var(--accent-contrast)' : 'var(--text-tertiary)',
            }} />
          </button>
        ))}
        <div className="toolbar-group">
          <input
            type="search"
            className="form-input toolbar-search"
            placeholder="Search name or email"
            aria-label="Search contacts"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
          />
          <button type="button" className="icon-btn" onClick={fetchContacts} disabled={refreshing} aria-label="Refresh" title="Refresh">
            <RefreshCw size={16} className={refreshing ? 'spin-animation' : ''} />
          </button>
          <Button variant="outline" data-tour="setup-import" onClick={openImport} style={{ fontSize: '12px', padding: '6px 14px' }}>
            <Upload size={14} /> Import CSV
          </Button>
          <Button variant="primary" data-tour="setup-addcontact" onClick={openAdd} style={{ fontSize: '12px', padding: '7px 14px' }}>
            <Plus size={14} /> Add contact
          </Button>
        </div>
      </div>

      {/* What this list is for */}
      <div className="pipeline-overview">
        <span className="text-xs text-color-secondary">{activeCategory ? activeCategory.about : ALL_ABOUT}</span>
      </div>

      <div data-tour="setup-list" style={{ flex: 1, overflowY: 'auto', padding: '20px' }}>
        {body}
      </div>

      <AddContactModal
        isOpen={showAdd}
        initialCategory={activeCategory ? filterCategory : 'LEAD'}
        onClose={() => setShowAdd(false)}
        onSaved={(category) => {
          setShowAdd(false);
          // Show the new record where it landed, unless it's hidden by the current tab.
          if (filterCategory !== 'ALL' && filterCategory !== category) selectCategory(category);
          fetchContacts();
        }}
      />
      <ImportModal
        isOpen={showImport}
        onClose={() => setShowImport(false)}
        onImported={() => { setShowImport(false); fetchContacts(); }}
      />
    </div>
  );
}
