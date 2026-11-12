"use client";

import React, { createContext, useContext, useState, useCallback } from 'react';
import { AlertCircle, CheckCircle2 } from './icons';
import { playSound } from './sound';

const ToastContext = createContext(null);

export const ToastProvider = ({ children }) => {
  const [toast, setToast] = useState({ visible: false, message: '', type: 'success' });

  // options.sound: a sound name from ./sound, or false for silence. Defaults
  // to the toast type ("success" / "error"). Progress messages ("Generating
  // draft...") should pass false; they aren't outcomes.
  const showToast = useCallback((message, type = 'success', options = {}) => {
    const sound = options.sound === undefined ? type : options.sound;
    if (sound) playSound(sound);
    setToast({ visible: true, message, type, id: Date.now() });
    setTimeout(() => {
      setToast(prev => prev.message === message ? { visible: false, message: '', type: 'success' } : prev);
    }, 3000);
  }, []);

  return (
    <ToastContext.Provider value={showToast}>
      {children}
      {toast.visible && (
        <div style={{
          position: 'fixed',
          bottom: '24px',
          left: '50%',
          transform: 'translateX(-50%) translateY(0)',
          animation: 'slideUp 200ms ease-out',
          backgroundColor: 'var(--accent-color)',
          padding: '12px 24px',
          borderRadius: '8px',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          zIndex: 50,
          boxShadow: '0 12px 28px var(--shadow-color-strong)',
          color: 'var(--accent-contrast)'
        }}>
          {toast.type === 'error'
            ? <AlertCircle key={toast.id} size={16} color="var(--error-color)" playOnMount />
            : <CheckCircle2 key={toast.id} size={16} playOnMount />}
          <span className="text-sm font-regular">{toast.message}</span>
          <style>{`
            @keyframes slideUp {
              from { transform: translateX(-50%) translateY(100%); }
              to { transform: translateX(-50%) translateY(0); }
            }
          `}</style>
        </div>
      )}
    </ToastContext.Provider>
  );
};

export const useToast = () => {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast must be used within ToastProvider");
  return context;
};
