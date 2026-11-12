"use client";

import React, { useEffect } from 'react';
import { HelpCircle } from './icons';
import { useTour } from './Tour';

// Drop into any page's header: shows a small "Take a tour" button, and
// silently runs the same tour once automatically the first time a user
// lands on that page (tourKey must be unique per page, e.g. "triage").
export function PageTourButton({ steps, tourKey, label = 'Take a tour', compact = false }) {
  const { startTour, startTourOnce, hasSeenTour } = useTour();

  useEffect(() => {
    // The global welcome tour takes priority on a user's very first visit —
    // don't also auto-fire a page tour on top of it before they've seen it.
    if (!hasSeenTour('welcome')) return;
    const t = setTimeout(() => startTourOnce(steps, tourKey), 700);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tourKey]);

  if (compact) {
    return (
      <button onClick={() => startTour(steps, tourKey)} className="icon-btn" aria-label={label} title={label}>
        <HelpCircle size={16} />
      </button>
    );
  }

  return (
    <button
      onClick={() => startTour(steps, tourKey)}
      className="btn-outline text-sm font-semibold"
      style={{ padding: '7px 14px', fontSize: '12px' }}
    >
      <HelpCircle size={14} /> {label}
    </button>
  );
}
