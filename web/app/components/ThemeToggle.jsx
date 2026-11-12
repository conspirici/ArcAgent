"use client";

import React from 'react';
import { Sun, Moon } from './icons';
import { useTheme } from './ThemeProvider';

export default function ThemeToggle({ collapsed = false }) {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === 'dark';

  return (
    <button
      className="theme-toggle"
      onClick={toggleTheme}
      aria-label={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
      title={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
      style={collapsed ? { padding: '4px' } : undefined}
    >
      <span className={`theme-toggle-track${isDark ? ' is-dark' : ''}`}>
        <span className={`theme-toggle-knob${isDark ? ' is-dark' : ''}`}>
          {isDark
            ? <Moon key="moon" size={10} strokeWidth={2.5} className="icon-pop-in" />
            : <Sun key="sun" size={10} strokeWidth={2.5} className="icon-pop-in" />}
        </span>
      </span>
      {!collapsed && (
        <span className="text-xs font-semibold" style={{ paddingRight: '6px' }}>
          {isDark ? 'Dark' : 'Light'}
        </span>
      )}
    </button>
  );
}
