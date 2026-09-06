"use client";

import React, { createContext, useContext, useState, useCallback } from 'react';
import { AlertCircle } from 'lucide-react';

const ToastContext = createContext(null);

export const ToastProvider = ({ children }) => {
  const [toast, setToast] = useState({ visible: false, message: '', type: 'success' });

  const showToast = useCallback((message, type = 'success') => {
    setToast({ visible: true, message, type });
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
          backgroundColor: '#1a1f36',
          padding: '12px 24px',
          borderRadius: '8px',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          zIndex: 50,
          color: '#ffffff'
        }}>
          {toast.type === 'error' && <AlertCircle size={16} color="#EF4444" />}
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
