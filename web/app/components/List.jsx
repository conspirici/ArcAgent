"use client";

import React, { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from './Button';

export const ListContainer = ({ 
  children, 
  emptyText, 
  isLoading, 
  isEmpty, 
  currentPage,
  totalPages,
  onPageChange,
  onLoadAll
}) => {
  if (isLoading && isEmpty) {
    return (
      <div className="flex-col gap-4">
        {[1, 2, 3, 4].map(i => (
          <div key={i} style={{ padding: '16px 0', borderBottom: '1px solid var(--border-color)', display: 'flex', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', flex: 1 }}>
              <div style={{ width: '300px', height: '16px', backgroundColor: 'var(--bg-tertiary)', borderRadius: '4px', animation: 'pulse 2s infinite' }} />
              <div style={{ width: '120px', height: '14px', backgroundColor: 'var(--bg-tertiary)', borderRadius: '4px', animation: 'pulse 2s infinite' }} />
            </div>
            <div style={{ width: '60px', height: '16px', backgroundColor: 'var(--bg-tertiary)', borderRadius: '4px', animation: 'pulse 2s infinite' }} />
          </div>
        ))}
        <style>{`@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }`}</style>
      </div>
    );
  }

  if (isEmpty) {
    return (
      <div style={{ textAlign: 'center', padding: '64px 0' }}>
        <p className="text-base font-regular text-color-secondary">{emptyText}</p>
      </div>
    );
  }

  return (
    <div className="list-container" role="list">
      {children}
      
      {totalPages > 1 && (
        <div style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginTop: '24px',
          paddingTop: '16px',
          borderTop: '1px solid var(--border-color)'
        }}>
          <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
            <Button 
              variant="outline" 
              disabled={currentPage <= 1 || isLoading}
              onClick={() => onPageChange(currentPage - 1)}
            >
              Previous
            </Button>
            <span className="text-sm font-regular text-color-secondary">
              Page {currentPage} of {totalPages}
            </span>
            <Button 
              variant="outline" 
              disabled={currentPage >= totalPages || isLoading}
              onClick={() => onPageChange(currentPage + 1)}
            >
              Next
            </Button>
          </div>
          {onLoadAll && (
            <Button variant="link" onClick={onLoadAll} disabled={isLoading}>
              Load All Remaining
            </Button>
          )}
        </div>
      )}
    </div>
  );
};

export const ListRow = ({ 
  renderHeader, 
  children, 
  id, 
  isRemoving = false 
}) => {
  const [isExpanded, setIsExpanded] = useState(false);

  return (
    <div 
      className="list-row"
      style={{
        height: isRemoving ? '0px' : 'auto',
        opacity: isRemoving ? 0 : 1,
        overflow: 'hidden',
        transition: 'height 300ms ease, opacity 300ms ease, background-color 150ms ease'
      }}
    >
      <div 
        className="list-row-header" 
        onClick={() => setIsExpanded(!isExpanded)}
        aria-expanded={isExpanded}
        aria-controls={`content-${id}`}
        tabIndex={0}
        role="button"
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setIsExpanded(!isExpanded);
          }
        }}
      >
        {renderHeader()}
      </div>

      {isExpanded && (
        <div id={`content-${id}`} className="list-row-expanded">
          {children}
        </div>
      )}
    </div>
  );
};
