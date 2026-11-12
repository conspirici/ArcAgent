"use client";

import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react';
import { usePathname } from 'next/navigation';
import { X, ArrowLeft, ArrowRight } from './icons';

const TourContext = createContext(null);

const SEEN_KEY_PREFIX = 'arcagent_tour_seen_';

function hasSeenTour(tourKey) {
  try {
    return localStorage.getItem(SEEN_KEY_PREFIX + tourKey) === 'true';
  } catch {
    return false;
  }
}

function markTourSeen(tourKey) {
  try {
    localStorage.setItem(SEEN_KEY_PREFIX + tourKey, 'true');
  } catch {
    // localStorage unavailable (private mode, etc.) — tour just replays every time, harmless.
  }
}

export const TourProvider = ({ children }) => {
  const [tour, setTour] = useState(null); // { key, steps }
  const [stepIndex, setStepIndex] = useState(0);
  const pathname = usePathname();

  // Leaving the page a per-page tour was targeting would leave the overlay
  // pointing at elements that no longer exist — just close it.
  const startPathname = useRef(pathname);
  useEffect(() => {
    if (tour && pathname !== startPathname.current) {
      setTour(null);
    }
  }, [pathname, tour]);

  const startTour = useCallback((steps, key) => {
    if (!steps || steps.length === 0) return;
    startPathname.current = pathname;
    setTour({ key, steps });
    setStepIndex(0);
    if (key) markTourSeen(key);
  }, [pathname]);

  const startTourOnce = useCallback((steps, key) => {
    if (!hasSeenTour(key)) startTour(steps, key);
  }, [startTour]);

  const stopTour = useCallback(() => setTour(null), []);

  const next = useCallback(() => {
    setStepIndex(i => {
      if (!tour) return i;
      if (i + 1 >= tour.steps.length) {
        setTour(null);
        return i;
      }
      return i + 1;
    });
  }, [tour]);

  const prev = useCallback(() => setStepIndex(i => Math.max(0, i - 1)), []);

  const value = { startTour, startTourOnce, stopTour, hasSeenTour };

  return (
    <TourContext.Provider value={value}>
      {children}
      {tour && (
        <TourOverlay
          step={tour.steps[stepIndex]}
          stepIndex={stepIndex}
          totalSteps={tour.steps.length}
          onNext={next}
          onPrev={prev}
          onClose={stopTour}
        />
      )}
    </TourContext.Provider>
  );
};

export const useTour = () => {
  const ctx = useContext(TourContext);
  if (!ctx) throw new Error('useTour must be used within TourProvider');
  return ctx;
};

const PAD = 3;

function TourOverlay({ step, stepIndex, totalSteps, onNext, onPrev, onClose }) {
  const [rect, setRect] = useState(null);
  const [radius, setRadius] = useState('8px');
  const cardRef = useRef(null);

  useEffect(() => {
    const measure = () => {
      const el = step?.target ? document.querySelector(step.target) : null;
      if (el) {
        el.scrollIntoView({ block: 'center', behavior: 'smooth' });
        setRect(el.getBoundingClientRect());
        // Matches the highlight ring to the element's own shape (pill-shaped
        // tabs, rounded buttons, etc.) instead of a generic fixed radius.
        const computed = window.getComputedStyle(el).borderRadius;
        setRadius(computed && computed !== '0px' ? computed : '8px');
      } else {
        setRect(null);
      }
    };
    measure();
    // A short delay covers the scrollIntoView animation settling before we
    // take the rect used to actually paint the highlight.
    const t = setTimeout(measure, 300);
    window.addEventListener('resize', measure);
    window.addEventListener('scroll', measure, true);
    return () => {
      clearTimeout(t);
      window.removeEventListener('resize', measure);
      window.removeEventListener('scroll', measure, true);
    };
  }, [step]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowRight') onNext();
      if (e.key === 'ArrowLeft') onPrev();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onNext, onPrev, onClose]);

  const cardStyle = { position: 'fixed', zIndex: 2001, width: '320px', maxWidth: 'calc(100vw - 32px)' };
  if (rect) {
    const spaceBelow = window.innerHeight - rect.bottom;
    const putBelow = spaceBelow > 200 || spaceBelow > rect.top;
    const top = putBelow ? Math.min(rect.bottom + 16, window.innerHeight - 16) : undefined;
    const bottom = putBelow ? undefined : Math.min(window.innerHeight - rect.top + 16, window.innerHeight - 16);
    const left = Math.min(Math.max(rect.left, 16), window.innerWidth - 336);
    Object.assign(cardStyle, { top, bottom, left });
  } else {
    Object.assign(cardStyle, { top: '50%', left: '50%', transform: 'translate(-50%, -50%)' });
  }

  return (
    <>
      {/* A faint scrim, just enough to pull focus — not a hard spotlight cutout. */}
      <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.12)', zIndex: 2000, pointerEvents: 'none' }} />
      {rect && (
        <div
          style={{
            position: 'fixed',
            top: rect.top - PAD,
            left: rect.left - PAD,
            width: rect.width + PAD * 2,
            height: rect.height + PAD * 2,
            borderRadius: radius,
            boxShadow: '0 0 0 3px color-mix(in srgb, var(--accent-color) 65%, transparent), 0 2px 10px var(--shadow-color-strong)',
            backgroundColor: 'color-mix(in srgb, var(--accent-color) 6%, transparent)',
            pointerEvents: 'none',
            zIndex: 2000,
            transition: 'top 200ms ease, left 200ms ease, width 200ms ease, height 200ms ease',
          }}
        />
      )}
      <div
        ref={cardRef}
        style={{
          ...cardStyle,
          backgroundColor: 'var(--bg-secondary)',
          border: '1px solid var(--border-color)',
          borderRadius: '12px',
          boxShadow: '0 20px 48px var(--shadow-color-strong)',
          padding: '18px 20px',
          animation: 'modalScaleIn 200ms cubic-bezier(0.2, 0.8, 0.2, 1)',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '12px', marginBottom: '8px' }}>
          <h4 style={{ margin: 0, fontSize: '15px', fontWeight: 600, color: 'var(--text-primary)' }}>{step.title}</h4>
          <button onClick={onClose} className="icon-btn icon-btn-round" aria-label="Close tour" style={{ width: '24px', height: '24px', flexShrink: 0 }}>
            <X size={14} />
          </button>
        </div>
        <p style={{ margin: '0 0 16px', fontSize: '13px', lineHeight: 1.5, color: 'var(--text-secondary)' }}>{step.body}</p>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span className="text-xs text-color-tertiary">{stepIndex + 1} of {totalSteps}</span>
          <div style={{ display: 'flex', gap: '8px' }}>
            {stepIndex > 0 && (
              <button onClick={onPrev} className="icon-btn" aria-label="Previous" style={{ width: '28px', height: '28px' }}>
                <ArrowLeft size={14} />
              </button>
            )}
            <button onClick={onNext} className="btn-primary text-sm font-semibold" style={{ padding: '6px 14px' }}>
              {stepIndex + 1 >= totalSteps ? 'Done' : 'Next'}
              {stepIndex + 1 < totalSteps && <ArrowRight size={14} />}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
