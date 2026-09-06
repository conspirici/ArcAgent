"use client";

import React from 'react';
import { Loader2 } from 'lucide-react';

export const Button = ({ 
  children, 
  variant = 'solid', 
  isLoading = false, 
  isError = false, 
  loadingText, 
  errorText,
  onClick, 
  disabled, 
  className = '',
  ...props 
}) => {
  const isSolid = variant === 'solid';
  const isOutline = variant === 'outline';
  const isDisabled = disabled || isLoading;

  const baseStyles = {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: '8px',
    cursor: isDisabled ? 'not-allowed' : 'pointer',
    opacity: isDisabled && !isLoading ? 0.7 : 1,
    transition: 'all 150ms ease',
    textDecoration: 'none',
  };

  const solidStyles = {
    ...baseStyles,
    backgroundColor: 'var(--accent-color)',
    color: '#fff',
    border: 'none',
    borderRadius: '4px',
    padding: '12px 24px',
  };

  const outlineStyles = {
    ...baseStyles,
    backgroundColor: '#fff',
    color: 'var(--text-primary)',
    border: '1px solid var(--border-color)',
    borderRadius: '4px',
    padding: '10px 20px',
  };

  const linkStyles = {
    ...baseStyles,
    backgroundColor: 'transparent',
    color: 'var(--accent-color)',
    border: 'none',
    padding: '0',
  };

  const appliedStyles = isSolid ? solidStyles : (isOutline ? outlineStyles : linkStyles);

  return (
    <div className="flex-col gap-1" style={{ alignItems: 'flex-start' }}>
      <button 
        className={`text-sm font-semibold ${isError ? 'shake-animation' : ''} ${className}`}
        style={appliedStyles}
        onClick={onClick}
        disabled={isDisabled}
        {...props}
      >
        {isLoading && <Loader2 size={16} className="spin-animation" />}
        {isLoading && loadingText ? loadingText : children}
      </button>
      {isError && errorText && (
        <span className="text-xs font-regular text-color-error" style={{ marginTop: '4px' }}>
          {errorText}
        </span>
      )}
      <style>{`
        .shake-animation {
          animation: shake 400ms ease-in-out;
        }
        @keyframes shake {
          0%, 100% { transform: translateX(0); }
          20%, 60% { transform: translateX(-4px); }
          40%, 80% { transform: translateX(4px); }
        }
        .spin-animation {
          animation: spin 1s linear infinite;
        }
        @keyframes spin {
          100% { transform: rotate(360deg); }
        }
        button:not(:disabled):hover {
          opacity: 0.9;
        }
      `}</style>
    </div>
  );
};
