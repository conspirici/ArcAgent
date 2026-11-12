"use client";

import React, { useEffect, useState } from 'react';
import { Volume2, VolumeX } from './icons';
import { isSoundEnabled, playSound, setSoundEnabled, subscribeSound } from './sound';

export default function SoundToggle({ collapsed = false }) {
  // The preference lives in localStorage, which the server can't read:
  // render "on" first, then sync after mount to avoid a hydration mismatch.
  const [enabled, setEnabled] = useState(true);
  const [toggled, setToggled] = useState(false);

  useEffect(() => {
    setEnabled(isSoundEnabled());
    return subscribeSound(setEnabled);
  }, []);

  const toggle = () => {
    const next = !enabled;
    setSoundEnabled(next);
    setToggled(true);
    if (next) playSound('tap');
  };

  const label = enabled ? 'Mute interface sounds' : 'Turn interface sounds on';
  const Icon = enabled ? Volume2 : VolumeX;

  return (
    <button
      className="theme-toggle"
      onClick={toggle}
      aria-label={label}
      aria-pressed={enabled}
      title={label}
      style={collapsed ? { padding: '4px' } : undefined}
    >
      <span className="sound-toggle-icon">
        {/* Remounts on change so the new icon plays once as feedback. */}
        <Icon key={String(enabled)} size={12} strokeWidth={2.5} playOnMount={toggled} />
      </span>
      {!collapsed && (
        <span className="text-xs font-semibold" style={{ paddingRight: '6px' }}>
          {enabled ? 'Sound' : 'Muted'}
        </span>
      )}
    </button>
  );
}
