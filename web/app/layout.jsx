"use client";

import './globals.css';
import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { useState, useEffect } from 'react';
import { Inbox, LineChart, UserCircle2, Box, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import { ToastProvider } from './components/ToastContext';

export default function RootLayout({ children }) {
  const pathname = usePathname();

  const getPageTitle = () => {
    if (pathname.startsWith('/triage')) return "Triage Inbox";
    if (pathname.startsWith('/intelligence')) return "Competitor Intelligence";
    return "ARC Agent";
  };

  const [isCollapsed, setIsCollapsed] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    const savedState = localStorage.getItem('sidebar_collapsed');
    if (savedState !== null) {
      setIsCollapsed(savedState === 'true');
    }
  }, []);

  const toggleSidebar = () => {
    const newState = !isCollapsed;
    setIsCollapsed(newState);
    localStorage.setItem('sidebar_collapsed', newState.toString());
  };

  return (
    <html lang="en">
      <head>
        <title>ARC Agent</title>
      </head>
      <body>
        <ToastProvider>
          <div className="app-container">
            <aside className="sidebar" style={{ width: mounted && isCollapsed ? '64px' : '240px', transition: 'width 200ms ease' }}>
            <div className="sidebar-header" style={{ justifyContent: mounted && isCollapsed ? 'center' : 'space-between', padding: mounted && isCollapsed ? '0' : '0 24px' }}>
              {(!mounted || !isCollapsed) ? (
                <>
                  <span className="text-base font-semibold text-color-primary truncate">ARC Agent</span>
                  <button onClick={toggleSidebar} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)' }}>
                    <PanelLeftClose size={20} />
                  </button>
                </>
              ) : (
                <button onClick={toggleSidebar} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-primary)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                  <Box size={24} />
                </button>
              )}
            </div>
            <nav className="sidebar-nav" style={{ alignItems: mounted && isCollapsed ? 'center' : 'stretch' }}>
              <Link 
                href="/triage" 
                className={`nav-item ${pathname.startsWith('/triage') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Email Triage"
              >
                <Inbox size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Email Triage</span>}
              </Link>
              <Link 
                href="/intelligence" 
                className={`nav-item ${pathname.startsWith('/intelligence') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Competitor Intelligence"
              >
                <LineChart size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Competitor Intelligence</span>}
              </Link>
            </nav>
            <div className="sidebar-footer" style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '24px 0' : '24px' }}>
              <UserCircle2 size={16} strokeWidth={2} className="text-color-muted" />
              {(!mounted || !isCollapsed) && <span className="text-xs text-color-muted truncate">admin@arcagent.local</span>}
            </div>
          </aside>

          <main className="main-wrapper">
            <header className="top-bar">
              <h1 className="text-2xl font-semibold text-color-primary">{getPageTitle()}</h1>
            </header>
            <div className="content-area">
              <div className="content-container">
                {children}
              </div>
            </div>
          </main>
        </div>
        </ToastProvider>
      </body>
    </html>
  );
}
