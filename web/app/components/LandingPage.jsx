"use client";

import React from 'react';
import { Inbox, LineChart, Kanban, Box, Mail, Sparkles, CheckCircle2, Share2, ArrowRight, LogIn, Calendar, FileText, AlertCircle, Loader } from './icons';

const FEATURES = [
  {
    icon: Inbox,
    title: 'Email Triage & Drafts',
    body: 'Every inbound email is read, classified, and drafted a reply automatically — you just review and approve.',
  },
  {
    icon: LineChart,
    title: 'Competitor Intelligence',
    body: 'Tracks competitor pricing and stock on a schedule, so nobody has to check their sites by hand.',
  },
  {
    icon: Kanban,
    title: 'Pipeline & CRM',
    body: 'Leads and clients move through tracked stages, with automatic alerts the moment something stalls.',
  },
  {
    icon: Calendar,
    title: 'Meetings',
    body: 'Prep briefs land in your inbox before every meeting, and post-meeting notes are scanned for follow-ups automatically.',
  },
  {
    icon: FileText,
    title: 'Deliverables',
    body: 'Client onboarding documents generate themselves as each client moves through the pipeline — no manual drafting.',
  },
  {
    icon: Box,
    title: 'Setup & Contacts',
    body: 'Manage your full contact list by hand, or import a batch straight from a spreadsheet.',
  },
];

const FLOW_STEPS = [
  { icon: Mail, label: 'An email arrives' },
  { icon: Sparkles, label: 'AI reads and classifies it' },
  { icon: CheckCircle2, label: 'You approve the next step' },
  { icon: Share2, label: 'Synced to ClickUp, Sheets & Calendar' },
];

export default function LandingPage({ onLogin, signingIn = false, error = null }) {
  return (
    <div className="landing-page">
      <header className="landing-nav">
        <div className="landing-brand">
          <div className="landing-brand-icon"><Box size={18} /></div>
          <span className="text-base font-semibold text-color-primary">ARC Agent</span>
        </div>
        <button onClick={onLogin} disabled={signingIn} className="btn-outline text-sm font-semibold">
          Sign In
        </button>
      </header>

      <main>
        <section className="landing-hero">
          <span className="badge badge-neutral">Internal tool · ARC Inc</span>
          <h1 className="landing-title">Your operations, running themselves.</h1>
          <p className="landing-subtitle">
            ARC Agent watches your inbox, tracks competitor pricing, and keeps every lead moving
            through the pipeline — automatically, with a human always in the loop before anything
            actually goes out.
          </p>
          <button onClick={onLogin} disabled={signingIn} className="btn-primary landing-cta">
            {signingIn ? <Loader size={16} className="spin-animation" /> : <LogIn size={16} />}
            {signingIn ? 'Waiting for Google…' : 'Sign in with Google'}
          </button>
          {error && (
            <p role="alert" className="landing-error">
              <AlertCircle size={16} playOnMount /> {error}
            </p>
          )}
        </section>

        <section className="landing-section">
          <h2 className="landing-section-title">What it does</h2>
          <div className="landing-feature-grid">
            {FEATURES.map(f => (
              <div className="landing-feature-card" key={f.title}>
                <div className="landing-feature-icon"><f.icon size={20} /></div>
                <h3 className="text-sm font-semibold text-color-primary" style={{ margin: 0 }}>{f.title}</h3>
                <p className="text-sm text-color-secondary" style={{ margin: 0, lineHeight: 1.5 }}>{f.body}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="landing-section">
          <h2 className="landing-section-title">How it works</h2>
          <div className="landing-flow">
            {FLOW_STEPS.map((step, i) => (
              <React.Fragment key={step.label}>
                <div className="landing-flow-step">
                  <div className="landing-flow-icon"><step.icon size={18} /></div>
                  <span className="text-xs text-color-secondary">{step.label}</span>
                </div>
                {i < FLOW_STEPS.length - 1 && <ArrowRight size={16} className="landing-flow-arrow" />}
              </React.Fragment>
            ))}
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <span className="text-xs text-color-tertiary">ARC Agent — internal tool for ARC Inc. Restricted access.</span>
      </footer>
    </div>
  );
}
