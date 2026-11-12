"use client";

import './globals.css';
import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { useState, useEffect } from 'react';
import { Inbox, LineChart, UserCircle2, Box, PanelLeftClose, PanelLeftOpen, Kanban, HelpCircle, Calendar, FileText } from './components/icons';
import { ToastProvider } from './components/ToastContext';
import { ConfirmProvider } from './components/ConfirmDialog';
import { ActivityProvider, ActivityPill, LiveDot, useActivity } from './components/ActivityProvider';
import { AuthProvider, useAuth } from './components/AuthProvider';
import { ThemeProvider, THEME_INIT_SCRIPT } from './components/ThemeProvider';
import ThemeToggle from './components/ThemeToggle';
import SoundToggle from './components/SoundToggle';
import NotificationCenter from './components/NotificationCenter';
import { TourProvider, useTour } from './components/Tour';
import { welcomeTourSteps } from './components/tourContent';

function HelpButton() {
  const { startTour } = useTour();
  return (
    <button
      data-tour="help-btn"
      onClick={() => startTour(welcomeTourSteps, 'welcome')}
      className="icon-btn"
      aria-label="Take the app tour"
      title="Take the app tour"
    >
      <HelpCircle size={18} />
    </button>
  );
}

function AutoStartWelcomeTour() {
  const { startTourOnce } = useTour();
  useEffect(() => {
    const t = setTimeout(() => startTourOnce(welcomeTourSteps, 'welcome'), 600);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

// Pulses on the nav item while a scrape is running, from any page.
function ScrapeNavDot() {
  const { scrapes } = useActivity();
  const running = Object.values(scrapes);
  if (running.length === 0) return null;
  const label = running.length === 1
    ? `Scraping ${running[0].name || 'a store'}`
    : `Scraping ${running.length} stores`;
  return <LiveDot label={label} />;
}

function SidebarFooter({ mounted, isCollapsed }) {
  const { user, logout } = useAuth();
  return (
    <div className="sidebar-footer" style={{ flexDirection: 'column', alignItems: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '24px 0' : '24px', gap: '12px' }}>
      <ThemeToggle collapsed={mounted && isCollapsed} />
      <SoundToggle collapsed={mounted && isCollapsed} />
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <UserCircle2 size={16} strokeWidth={2} className="text-color-muted" />
        {(!mounted || !isCollapsed) && <span className="text-xs text-color-muted truncate">{user?.email || "User"}</span>}
      </div>
      {(!mounted || !isCollapsed) && (
        <button onClick={logout} style={{ fontSize: '0.75rem', color: 'var(--error-color)', background: 'none', border: 'none', cursor: 'pointer', padding: 0, textAlign: 'left' }}>
          Sign Out
        </button>
      )}
    </div>
  );
}

const FULL_BLEED_ROUTES = ['/triage', '/intelligence', '/pipeline', '/setup', '/meetings', '/deliverables'];

export default function RootLayout({ children }) {
  const pathname = usePathname();

  const getPageTitle = () => {
    if (pathname.startsWith('/triage')) return "Triage Inbox";
    if (pathname.startsWith('/intelligence')) return "Competitor Intelligence";
    if (pathname.startsWith('/setup')) return "Contacts & Domain Rules";
    if (pathname.startsWith('/pipeline')) return "Pipeline & CRM";
    if (pathname.startsWith('/meetings')) return "Meetings";
    if (pathname.startsWith('/deliverables')) return "Deliverables";
    return "ARC Agent";
  };

  // Pages that lay out their own full-height toolbar + scrolling body.
  const fullBleed = FULL_BLEED_ROUTES.some((route) => pathname.startsWith(route));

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
    <html lang="en" suppressHydrationWarning>
      <head>
        <title>ARC Agent</title>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider>
        <AuthProvider>
        <ToastProvider>
        <ConfirmProvider>
        <ActivityProvider>
        <TourProvider>
          <AutoStartWelcomeTour />
          <div className="app-container">
            <aside className="sidebar" style={{ width: mounted && isCollapsed ? '64px' : '240px', transition: 'width 200ms ease' }}>
            <div className="sidebar-header" style={{ justifyContent: mounted && isCollapsed ? 'center' : 'space-between', padding: mounted && isCollapsed ? '0' : '0 24px' }}>
              {(!mounted || !isCollapsed) ? (
                <>
                  <span className="text-base font-semibold text-color-primary truncate">ARC Agent</span>
                  <button onClick={toggleSidebar} className="icon-btn" aria-label="Collapse sidebar">
                    <PanelLeftClose size={20} />
                  </button>
                </>
              ) : (
                <button onClick={toggleSidebar} className="icon-btn" aria-label="Expand sidebar">
                  <Box size={24} />
                </button>
              )}
            </div>
            <nav className="sidebar-nav" style={{ alignItems: mounted && isCollapsed ? 'center' : 'stretch' }}>
              <Link
                href="/triage"
                data-tour="nav-triage"
                className={`nav-item ${pathname.startsWith('/triage') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Email Triage"
              >
                <Inbox size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Email Triage</span>}
              </Link>
              <Link
                href="/intelligence"
                data-tour="nav-intelligence"
                className={`nav-item ${pathname.startsWith('/intelligence') ? 'active' : ''}${mounted && isCollapsed ? ' is-collapsed' : ''}`}
                style={{ position: 'relative', justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Competitor Intelligence"
              >
                <LineChart size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Competitor Intelligence</span>}
                <ScrapeNavDot />
              </Link>
              <Link
                href="/setup"
                data-tour="nav-setup"
                className={`nav-item ${pathname.startsWith('/setup') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Setup"
              >
                <Box size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Setup</span>}
              </Link>
              <Link
                href="/pipeline"
                data-tour="nav-pipeline"
                className={`nav-item ${pathname.startsWith('/pipeline') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Pipeline & CRM"
              >
                <Kanban size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Pipeline & CRM</span>}
              </Link>
              <Link
                href="/meetings"
                data-tour="nav-meetings"
                className={`nav-item ${pathname.startsWith('/meetings') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Meetings"
              >
                <Calendar size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Meetings</span>}
              </Link>
              <Link
                href="/deliverables"
                data-tour="nav-deliverables"
                className={`nav-item ${pathname.startsWith('/deliverables') ? 'active' : ''}`}
                style={{ justifyContent: mounted && isCollapsed ? 'center' : 'flex-start', padding: mounted && isCollapsed ? '10px 0' : '10px 24px', width: mounted && isCollapsed ? '44px' : 'auto', borderRadius: mounted && isCollapsed ? '8px' : '0' }}
                title="Deliverables"
              >
                <FileText size={16} strokeWidth={2} />
                {(!mounted || !isCollapsed) && <span className="text-sm">Deliverables</span>}
              </Link>
            </nav>
            <SidebarFooter mounted={mounted} isCollapsed={isCollapsed} />
          </aside>

          <main className="main-wrapper">
            <header className="top-bar" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <h1 className="text-2xl font-semibold text-color-primary">{getPageTitle()}</h1>
              <div style={{ display: 'flex', alignItems: 'center', gap: '16px', marginRight: '16px' }}>
                <ActivityPill />
                <HelpButton />
                <div data-tour="notifications">
                  <NotificationCenter />
                </div>
              </div>
            </header>
            <div className="content-area" style={{ padding: fullBleed ? '0' : '32px', overflow: fullBleed ? 'hidden' : 'auto' }}>
              <div className="content-container" style={{ maxWidth: fullBleed ? '100%' : '800px', height: fullBleed ? '100%' : 'auto' }}>
                {children}
              </div>
            </div>
          </main>
        </div>
        </TourProvider>
        </ActivityProvider>
        </ConfirmProvider>
        </ToastProvider>
        </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
