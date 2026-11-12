import React, { useState, useEffect, useRef } from 'react';
import { Bell, Check, CheckCircle2 } from './icons';
import { playSound } from './sound';
import { fetchWithAuth } from './AuthProvider';
import { useRouter } from 'next/navigation';

export default function NotificationCenter() {
  const [notifications, setNotifications] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef(null);
  const router = useRouter();
  const bellRef = useRef(null);
  // Unread ids already seen; null until the first poll, so the backlog that
  // exists at page load doesn't ring the bell.
  const seenUnreadRef = useRef(null);

  const fetchNotifications = async () => {
    try {
      const res = await fetchWithAuth('/api/notifications', { method: 'GET' });
      if (res.ok) {
        const data = await res.json();
        const list = data.notifications || [];
        const unreadIds = list.filter(n => !n.is_read).map(n => n.id);
        const seen = seenUnreadRef.current;
        if (seen && unreadIds.some(id => !seen.has(id))) {
          playSound('notify');
          bellRef.current?.startAnimation();
        }
        seenUnreadRef.current = new Set([...(seen || []), ...unreadIds]);
        setNotifications(list);
      }
    } catch {
      // Tolerated by design: the poll retries in 15s, and a backend
      // restart/deploy briefly makes it unreachable. Nothing to tell the user.
    }
  };

  useEffect(() => {
    fetchNotifications();
    const interval = setInterval(fetchNotifications, 15000);
    return () => clearInterval(interval);
  }, []);

  // Close on a click outside the panel or on Escape, like any popover.
  useEffect(() => {
    if (!isOpen) return undefined;
    const onPointerDown = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) setIsOpen(false);
    };
    const onKeyDown = (e) => { if (e.key === 'Escape') setIsOpen(false); };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [isOpen]);

  const unreadCount = notifications.filter(n => !n.is_read).length;

  const markAsRead = async (id, e) => {
    e.stopPropagation();
    try {
      const res = await fetchWithAuth(`/api/notifications/${id}/read`, { method: 'PATCH' });
      if (res.ok) {
        setNotifications(prev => prev.map(n => n.id === id ? { ...n, is_read: true } : n));
      }
    } catch {
      // Stays unread; the next poll shows the true state.
    }
  };

  const markAllAsRead = async (e) => {
    e.stopPropagation();
    try {
      const res = await fetchWithAuth('/api/notifications/mark-all-read', { method: 'POST' });
      if (res.ok) {
        setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
        setIsOpen(false);
      }
    } catch {
      // Stays unread; the next poll shows the true state.
    }
  };

  const handleNotificationClick = async (notif) => {
    if (!notif.is_read) {
      try {
        await fetchWithAuth(`/api/notifications/${notif.id}/read`, { method: 'PATCH' });
        setNotifications(prev => prev.map(n => n.id === notif.id ? { ...n, is_read: true } : n));
      } catch {
        // Opening the notification still works; it just stays unread.
      }
    }
    setIsOpen(false);
    if (notif.action_url) {
      router.push(notif.action_url);
    }
  };

  return (
    <div ref={containerRef} style={{ position: 'relative' }}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="icon-btn icon-btn-round"
        aria-label={unreadCount > 0 ? `Notifications, ${unreadCount} unread` : 'Notifications'}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        style={{ position: 'relative', width: '36px', height: '36px', backgroundColor: isOpen ? 'var(--bg-tertiary)' : 'transparent' }}
      >
        <Bell ref={bellRef} size={20} className={unreadCount > 0 ? 'icon-wiggle-loop' : ''} />
        {unreadCount > 0 && (
          <div key={unreadCount} className="badge-pop-in" style={{
            position: 'absolute', top: '4px', right: '4px',
            backgroundColor: 'var(--accent-color)', color: 'var(--accent-contrast)',
            fontSize: '10px', fontWeight: 'bold', borderRadius: '50%',
            width: '16px', height: '16px', display: 'flex', alignItems: 'center', justifyContent: 'center'
          }}>
            {unreadCount > 9 ? '9+' : unreadCount}
          </div>
        )}
      </button>

      {isOpen && (
        <div style={{
          position: 'absolute', top: '100%', right: '0', marginTop: '8px',
          width: '320px', backgroundColor: 'var(--bg-secondary)',
          borderRadius: '10px', boxShadow: '0 12px 28px var(--shadow-color-strong)',
          border: '1px solid var(--border-color)', zIndex: 50,
          maxHeight: '400px', display: 'flex', flexDirection: 'column',
          animation: 'modalScaleIn 160ms cubic-bezier(0.2, 0.8, 0.2, 1)'
        }}>
          <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ margin: 0, fontSize: '14px', fontWeight: '600', color: 'var(--text-primary)' }}>Notifications</h3>
            {unreadCount > 0 && (
              <button type="button" onClick={markAllAsRead} className="link-button">
                Mark all as read
              </button>
            )}
          </div>
          
          <div style={{ overflowY: 'auto', flex: 1 }}>
            {notifications.length === 0 ? (
              <div style={{ padding: '24px', textAlign: 'center', color: 'var(--text-tertiary)', fontSize: '13px' }}>
                No notifications yet.
              </div>
            ) : (
              notifications.map(notif => (
                <div
                  key={notif.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => handleNotificationClick(notif)}
                  onKeyDown={(e) => {
                    if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                      e.preventDefault();
                      handleNotificationClick(notif);
                    }
                  }}
                  style={{ 
                    padding: '12px 16px', borderBottom: '1px solid var(--border-color)',
                    backgroundColor: notif.is_read ? 'transparent' : 'var(--bg-tertiary)',
                    cursor: 'pointer', display: 'flex', gap: '12px', alignItems: 'flex-start',
                    transition: 'background-color 0.2s'
                  }}
                >
                  <div style={{ flex: 1 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                      <span style={{ fontSize: '13px', fontWeight: notif.is_read ? '500' : '600', color: 'var(--text-primary)' }}>
                        {notif.title}
                      </span>
                      {!notif.is_read && (
                        <button
                          type="button"
                          className="icon-btn"
                          onClick={(e) => markAsRead(notif.id, e)}
                          aria-label="Mark as read"
                          title="Mark as read"
                          style={{ width: '22px', height: '22px' }}
                        >
                          <CheckCircle2 size={14} color="var(--text-tertiary)" />
                        </button>
                      )}
                    </div>
                    <p style={{ margin: 0, fontSize: '12px', color: 'var(--text-secondary)', lineHeight: '1.4' }}>
                      {notif.message}
                    </p>
                    <span style={{ fontSize: '10px', color: 'var(--text-tertiary)', marginTop: '6px', display: 'block' }}>
                      {notif.created_at ? new Date(notif.created_at).toLocaleString() : 'Just now'}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
