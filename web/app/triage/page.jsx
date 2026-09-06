"use client";

import { useState, useEffect } from 'react';
import { Mail, Check, AlertCircle, Clock, Trash2, Edit3, X, RefreshCw } from 'lucide-react';
import { useToast } from '../components/ToastContext';
import { ListContainer, ListRow } from '../components/List';
import { Button } from '../components/Button';

export default function TriageInbox() {
  const [activeTab, setActiveTab] = useState('REVIEW');
  const [emails, setEmails] = useState([]);
  const [allEmails, setAllEmails] = useState([]);
  const [loading, setLoading] = useState(true);
  
  // Pagination State
  const [page, setPage] = useState(1);
  const itemsPerPage = 6;
  const [totalPages, setTotalPages] = useState(1);

  // Animation State
  const [removingId, setRemovingId] = useState(null);

  const showToast = useToast();

  const tabs = [
    { id: 'REVIEW', label: 'Review' },
    { id: 'SEND', label: 'Send' },
    { id: 'HOLD', label: 'Hold' },
    { id: 'DELETE', label: 'Delete' }
  ];

  const [tabCounts, setTabCounts] = useState({
    'REVIEW': 0,
    'SEND': 0,
    'HOLD': 0,
    'DELETE': 0
  });

  const getTabBadgeColor = (tabId, isActive) => {
    if (!isActive) return 'badge-neutral';
    if (tabId === 'REVIEW') return 'badge-warning';
    if (tabId === 'SEND') return 'badge-success';
    if (tabId === 'HOLD') return 'badge-warning';
    if (tabId === 'DELETE') return 'badge-error';
    return 'badge-neutral';
  };

  useEffect(() => {
    fetchData();
  }, [activeTab]);

  const fetchData = async () => {
    try {
      setLoading(true);
      setPage(1);

      let statusQuery = '';
      if (activeTab === 'REVIEW') statusQuery = 'TRIAGED';
      else if (activeTab === 'SEND') statusQuery = 'DRAFTED';
      else if (activeTab === 'HOLD') statusQuery = 'HOLD';
      else if (activeTab === 'DELETE') statusQuery = 'DELETE';

      const res = await fetch(`http://localhost:8000/api/email/messages?status=${statusQuery}`, {credentials: 'include'});
      if (!res.ok) throw new Error("Failed to fetch messages");
      
      const data = await res.json();
      
      // Update the specific tab count
      setTabCounts(prev => ({
        ...prev,
        [activeTab]: data.messages ? data.messages.length : 0
      }));

      // Map backend data to UI
      const fetchedData = (data.messages || []).map(msg => ({
        id: msg.id,
        subject: msg.subject || "No Subject",
        sender: msg.sender_name ? `${msg.sender_name} <${msg.sender_email}>` : msg.sender_email,
        received_at: new Date(msg.received_at).toLocaleDateString(),
        status: activeTab,
        client_message: msg.snippet || "No preview available",
        ai_notes: msg.ai_notes || msg.ai_summary || "No AI notes provided.",
        confidence: msg.confidence || "Unknown",
        // Drafts and actions need to be joined from the backend, but we'll mock them if missing
        action_items: [],
        draft_subject: msg.subject ? `Re: ${msg.subject}` : "Draft",
        draft_snippet: "Waiting for backend to populate draft body...",
      }));

      setAllEmails(fetchedData);
      setProductsPage(fetchedData, 1);
    } catch (err) {
      showToast(err.message || "Failed to fetch inbox", 'error');
    } finally {
      setLoading(false);
    }
  };

  const setProductsPage = (dataset, pageNum) => {
    setTotalPages(Math.ceil(dataset.length / itemsPerPage) || 1);
    setEmails(dataset.slice((pageNum - 1) * itemsPerPage, pageNum * itemsPerPage));
  };

  const handlePageChange = async (newPage) => {
    if (newPage < 1 || newPage > totalPages) return;
    setLoading(true);
    await new Promise(r => setTimeout(r, 200));
    setPage(newPage);
    setProductsPage(allEmails, newPage);
    setLoading(false);
  };

  const handleLoadAll = async () => {
    setLoading(true);
    await new Promise(r => setTimeout(r, 300));
    setEmails(allEmails);
    setTotalPages(1);
    setPage(1);
    setLoading(false);
  };

  const handleAction = async (id, e, successMessage, endpoint = null, method = 'POST') => {
    e.stopPropagation();
    setRemovingId(id);
    
    try {
      if (endpoint) {
        // In a real app we'd map email.id to draft.id, but since we're mocking the join we assume they share an ID for now
        const res = await fetch(`http://localhost:8000/api/${endpoint}`, { method, credentials: 'include' });
        if (!res.ok) throw new Error("API action failed");
      } else {
        await new Promise(r => setTimeout(r, 300));
      }
      const updatedAll = allEmails.filter(email => email.id !== id);
      setAllEmails(updatedAll);
      setProductsPage(updatedAll, page);
      showToast(successMessage);
    } catch (err) {
      setRemovingId(null);
      showToast("Action failed. Please try again.", 'error');
    }
  };

  const getEmptyText = () => {
    switch (activeTab) {
      case 'REVIEW': return 'Inbox Zero! No emails require your review right now.';
      case 'SEND': return 'No drafts are queued to send.';
      case 'HOLD': return 'No emails are currently on hold.';
      case 'DELETE': return 'No emails queued for deletion.';
      default: return 'No emails found.';
    }
  };

  return (
    <div className="flex-col" style={{ width: '100%' }}>
      {/* Filter Tabs */}
      <div 
        style={{ 
          display: 'flex', 
          borderBottom: '1px solid var(--border-color)', 
          marginBottom: '24px',
          overflowX: 'auto',
          WebkitOverflowScrolling: 'touch'
        }}
      >
        {tabs.map(tab => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            style={{
              padding: '12px 24px',
              border: 'none',
              backgroundColor: 'transparent',
              borderBottom: activeTab === tab.id ? '2px solid var(--accent-color)' : '2px solid transparent',
              color: activeTab === tab.id ? 'var(--text-primary)' : 'var(--text-secondary)',
              fontWeight: activeTab === tab.id ? '600' : '500',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              transition: 'all 150ms ease'
            }}
            className="text-sm"
          >
            {tab.label}
            <span className={`badge ${getTabBadgeColor(tab.id, activeTab === tab.id)}`}>
              {tabCounts[tab.id]}
            </span>
          </button>
        ))}
      </div>

      <ListContainer 
        isLoading={loading}
        isEmpty={emails.length === 0}
        emptyText={getEmptyText()}
        currentPage={page}
        totalPages={totalPages}
        onPageChange={handlePageChange}
        onLoadAll={handleLoadAll}
      >
        {emails.map((email) => (
          <ListRow 
            key={email.id} 
            id={email.id}
            isRemoving={removingId === email.id}
            renderHeader={() => (
              <>
                <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <span className="text-base font-semibold text-color-primary truncate" title={email.subject}>
                    {email.subject}
                  </span>
                  <div className="flex-row items-center gap-2">
                    <span className="text-sm font-regular text-color-secondary truncate">
                      {email.sender}
                    </span>
                    {activeTab === 'REVIEW' && email.action_items && (
                      <span className="text-xs font-semibold" style={{ color: 'var(--text-tertiary)', padding: '2px 6px', backgroundColor: 'var(--bg-tertiary)', borderRadius: '4px' }}>
                        {email.action_items.filter(a => a.status === 'pending').length} Actions
                      </span>
                    )}
                    {activeTab === 'SEND' && (
                      <span className="text-xs font-semibold" style={{ color: 'var(--success-color)', padding: '2px 6px', backgroundColor: '#ecfdf5', borderRadius: '4px' }}>
                        Draft Ready
                      </span>
                    )}
                  </div>
                </div>
                <div style={{ width: '100px', flexShrink: 0, textAlign: 'right' }}>
                  <span className="text-sm font-regular text-color-tertiary">
                    {email.received_at}
                  </span>
                </div>
              </>
            )}
          >
            <div className="flex-col gap-6" style={{ marginTop: '16px' }}>

              {/* === ORIGINAL MESSAGE === */}
              <div style={{ padding: '0 4px' }}>
                <p className="text-sm font-regular" style={{ color: 'var(--text-secondary)', borderLeft: '3px solid var(--border-color)', paddingLeft: '12px', fontStyle: 'italic' }}>
                  "{email.client_message}"
                </p>
              </div>
              
              {/* === REVIEW TAB CONTENT === */}
              {activeTab === 'REVIEW' && (
                <>
                  <div style={{ padding: '16px', backgroundColor: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: '8px' }}>
                    <div className="flex-row items-center gap-2" style={{ marginBottom: '8px' }}>
                      <AlertCircle size={16} color="var(--text-secondary)" />
                      <span className="text-sm font-semibold text-color-secondary">AI Notes</span>
                    </div>
                    <p className="text-sm font-regular text-color-primary">
                      {email.ai_notes}
                    </p>
                  </div>
                  
                  {email.action_items && email.action_items.length > 0 && (
                    <div>
                      <div className="flex-row items-center gap-2" style={{ marginBottom: '12px' }}>
                        <Check size={16} color="var(--text-secondary)" />
                        <span className="text-sm font-semibold text-color-secondary">Action Items</span>
                      </div>
                      <div className="flex-col gap-2">
                        {email.action_items.map(action => (
                          <label key={action.id} className="flex-row items-center gap-3" style={{ cursor: 'pointer', padding: '4px 0' }}>
                            <input 
                              type="checkbox" 
                              defaultChecked={action.status === 'done'}
                              style={{ width: '16px', height: '16px', cursor: 'pointer', accentColor: 'var(--accent-color)' }}
                            />
                            <span 
                              className="text-sm font-regular" 
                              style={{ 
                                color: action.status === 'done' ? 'var(--text-tertiary)' : 'var(--text-primary)',
                                textDecoration: action.status === 'done' ? 'line-through' : 'none'
                              }}
                            >
                              {action.task_description}
                            </span>
                            <span className={`badge ${action.status === 'done' ? 'badge-success' : 'badge-warning'}`} style={{ marginLeft: 'auto' }}>
                              {action.status.toUpperCase()}
                            </span>
                          </label>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="flex-row gap-3">
                    <Button variant="solid" onClick={(e) => handleAction(email.id, e, "Generating reply...", `email/messages/${email.id}/draft`)}>
                      <RefreshCw size={16} /> Generate Reply
                    </Button>
                  </div>
                </>
              )}

              {/* === SEND TAB CONTENT === */}
              {activeTab === 'SEND' && (
                <>
                  <div style={{ padding: '16px', backgroundColor: 'var(--bg-tertiary)', borderRadius: '8px' }}>
                    <div className="flex-row items-center justify-between" style={{ marginBottom: '8px' }}>
                      <div className="flex-row items-center gap-2">
                        <Mail size={16} color="var(--text-secondary)" />
                        <span className="text-sm font-semibold text-color-secondary">AI Drafted Reply</span>
                      </div>
                      <span className="text-xs font-semibold text-color-secondary">Confidence: {email.confidence}</span>
                    </div>
                    <h4 className="text-base font-semibold text-color-primary" style={{ marginBottom: '4px' }}>
                      {email.draft_subject}
                    </h4>
                    <p className="text-sm font-regular text-color-secondary" style={{ fontStyle: 'italic' }}>
                      "{email.draft_snippet}"
                    </p>
                  </div>

                  <div className="flex-row gap-3">
                    <Button variant="solid" onClick={(e) => handleAction(email.id, e, "Draft sent successfully!", `email/drafts/${email.id}/send`)}>
                      <Check size={16} strokeWidth={3} /> Approve & Send
                    </Button>
                    <Button variant="outline" onClick={(e) => handleAction(email.id, e, "Draft sent back for review.", `email/drafts/${email.id}/reject`)}>
                      <X size={16} /> Reject
                    </Button>
                  </div>
                </>
              )}

              {/* === HOLD TAB CONTENT === */}
              {activeTab === 'HOLD' && (
                <>
                  <div style={{ padding: '16px', backgroundColor: '#fffbeb', border: '1px solid #fde68a', borderRadius: '8px' }}>
                    <div className="flex-row items-center gap-2" style={{ marginBottom: '8px' }}>
                      <Clock size={16} color="#92400e" />
                      <span className="text-sm font-semibold" style={{ color: '#92400e' }}>Reason for Hold</span>
                    </div>
                    <p className="text-sm font-regular" style={{ color: '#92400e' }}>
                      {email.hold_reason}
                    </p>
                    <p className="text-xs font-semibold" style={{ color: '#b45309', marginTop: '8px' }}>
                      Check again: {email.expected_resolution}
                    </p>
                  </div>

                  <div className="flex-row gap-3">
                    <Button variant="outline" onClick={(e) => handleAction(email.id, e, "Hold released. Moved to Review.")}>
                      <Check size={16} /> Release Hold
                    </Button>
                  </div>
                </>
              )}

              {/* === DELETE TAB CONTENT === */}
              {activeTab === 'DELETE' && (
                <>
                  <div style={{ padding: '16px', backgroundColor: '#fef2f2', border: '1px solid #fecaca', borderRadius: '8px' }}>
                    <div className="flex-row items-center justify-between" style={{ marginBottom: '8px' }}>
                      <div className="flex-row items-center gap-2">
                        <Trash2 size={16} color="#991b1b" />
                        <span className="text-sm font-semibold" style={{ color: '#991b1b' }}>AI Deletion Flag</span>
                      </div>
                      <span className="text-xs font-semibold" style={{ color: '#991b1b' }}>Spam Score: {email.spam_score}</span>
                    </div>
                    <p className="text-sm font-regular" style={{ color: '#991b1b' }}>
                      {email.delete_reason}
                    </p>
                  </div>

                  <div className="flex-row gap-3">
                    <Button variant="outline" onClick={(e) => handleAction(email.id, e, "Deleted permanently.")}>
                      <Trash2 size={16} /> Confirm Deletion
                    </Button>
                    <Button variant="outline" onClick={(e) => handleAction(email.id, e, "Restored to Inbox.")}>
                      <RefreshCw size={16} /> Restore
                    </Button>
                  </div>
                </>
              )}

            </div>
          </ListRow>
        ))}
      </ListContainer>
    </div>
  );
}
