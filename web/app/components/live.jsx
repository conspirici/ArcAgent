"use client";

import React, { useEffect, useRef, useState } from 'react';
import { animate } from 'motion/react';

const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** A number that counts from its previous value to the new one. */
export function AnimatedNumber({ value, duration = 0.6 }) {
  const [display, setDisplay] = useState(value);
  const previous = useRef(value);

  useEffect(() => {
    const from = previous.current;
    previous.current = value;
    if (from === value || typeof value !== 'number' || typeof from !== 'number' || reducedMotion()) {
      setDisplay(value);
      return undefined;
    }
    const controls = animate(from, value, {
      duration,
      ease: 'easeOut',
      onUpdate: (v) => setDisplay(Math.round(v)),
    });
    return () => controls.stop();
  }, [value, duration]);

  return <>{display}</>;
}

/**
 * Returns a key that changes each time `value` goes up (not on first
 * render, not on decreases). Put it on a badge as key + "count-bump" class
 * so the badge pops when something new lands in it.
 */
export function useBump(value) {
  const previous = useRef(value);
  const [bumps, setBumps] = useState(0);
  useEffect(() => {
    if (typeof value === 'number' && typeof previous.current === 'number' && value > previous.current) {
      setBumps((n) => n + 1);
    }
    previous.current = value;
  }, [value]);
  return bumps;
}

/** A badge whose count pops when it increases. */
export function CountBadge({ count, className = '', style }) {
  const bump = useBump(count);
  return (
    <span key={bump} className={`${className}${bump ? ' count-bump' : ''}`} style={style}>
      {count}
    </span>
  );
}

const relative = (date) => {
  const seconds = Math.max(0, (Date.now() - date.getTime()) / 1000);
  if (seconds < 45) return 'just now';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
};

/** "3 min ago" that keeps itself current; the exact time is in the tooltip. */
export function RelativeTime({ iso }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 30_000);
    return () => clearInterval(timer);
  }, []);
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return <time dateTime={iso} title={date.toLocaleString()}>{relative(date)}</time>;
}
