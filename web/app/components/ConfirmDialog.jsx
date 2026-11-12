"use client";

import React, { createContext, useCallback, useContext, useRef, useState } from 'react';
import Modal from './Modal';
import { Button } from './Button';

const ConfirmContext = createContext(null);

/**
 * In-app replacement for window.confirm():
 *
 *   const confirm = useConfirm();
 *   if (!(await confirm({
 *     title: 'Delete this store?',
 *     message: 'All its products and history are removed. This cannot be undone.',
 *     confirmLabel: 'Delete store',
 *     tone: 'danger',
 *     details: [['Store', 'Allbirds']],   // optional label/value summary
 *   }))) return;
 *
 * Resolves true on confirm; false on Cancel, Escape, the close button or a
 * backdrop click. Destructive ("danger") dialogs focus Cancel first, so a
 * stray Enter never deletes anything.
 */
export function ConfirmProvider({ children }) {
  const [request, setRequest] = useState(null);
  const resolveRef = useRef(null);

  const confirm = useCallback((options) => new Promise((resolve) => {
    resolveRef.current?.(false); // a newer request supersedes an open one
    resolveRef.current = resolve;
    setRequest(options);
  }), []);

  const settle = (result) => {
    resolveRef.current?.(result);
    resolveRef.current = null;
    setRequest(null);
  };

  const danger = request?.tone === 'danger';

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Modal isOpen={Boolean(request)} onClose={() => settle(false)} title={request?.title} width="440px">
        {request?.message && <p className="confirm-message">{request.message}</p>}
        {request?.details?.length > 0 && (
          <dl className="confirm-details">
            {request.details.map(([label, value]) => (
              <React.Fragment key={label}>
                <dt>{label}</dt>
                <dd>{value || '—'}</dd>
              </React.Fragment>
            ))}
          </dl>
        )}
        <div className="confirm-actions">
          <Button variant="outline" onClick={() => settle(false)} data-autofocus={danger ? true : undefined}>
            {request?.cancelLabel || 'Cancel'}
          </Button>
          <Button variant={danger ? 'danger' : 'solid'} onClick={() => settle(true)} data-autofocus={danger ? undefined : true}>
            {request?.confirmLabel || 'Confirm'}
          </Button>
        </div>
      </Modal>
    </ConfirmContext.Provider>
  );
}

export function useConfirm() {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error('useConfirm must be used within ConfirmProvider');
  return confirm;
}
