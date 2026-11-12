"use client";

import React, { useEffect, useId, useRef } from 'react';
import { X } from './icons';

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Accessible dialog: Escape and a click on the backdrop close it, focus
 * moves into it on open (to [data-autofocus], an autoFocus field, or the
 * first control in the body) and returns to where it was on close, and Tab
 * stays inside while it's open. Long content scrolls inside the card.
 *
 * variant="drawer" slides in from the right as a full-height side panel
 * that does NOT block the page: the list behind stays usable, a click
 * anywhere outside the panel closes it, and elements marked
 * data-drawer-trigger (e.g. the rows that open it) are left to handle their
 * own clicks, so clicking another row switches the panel directly.
 */
export default function Modal({ isOpen, onClose, title, children, width, variant }) {
  const cardRef = useRef(null);
  const bodyRef = useRef(null);
  const titleId = useId();
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  // A drag that starts inside the card (e.g. selecting text) and ends on
  // the backdrop must not close the dialog.
  const pressStartedOnBackdrop = useRef(false);
  const isDrawer = variant === 'drawer';

  // Drawer: close on a press anywhere outside it. Presses inside other
  // floating UI (menus, dialogs, toasts) or on a drawer trigger don't count.
  useEffect(() => {
    if (!isOpen || !isDrawer) return undefined;
    const onPointerDown = (e) => {
      const target = e.target;
      if (!(target instanceof Element)) return;
      if (cardRef.current?.contains(target)) return;
      if (target.closest('[data-drawer-trigger], [role="menu"], .modal-card, [role="alert"], [role="status"]')) return;
      onCloseRef.current?.();
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [isOpen, isDrawer]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const card = cardRef.current;
    const previouslyFocused = document.activeElement;
    if (card && !card.contains(document.activeElement)) {
      const target = card.querySelector('[data-autofocus]') || bodyRef.current?.querySelector(FOCUSABLE) || card;
      target.focus();
    }

    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onCloseRef.current?.();
        return;
      }
      // A drawer is non-modal: Tab may leave it for the page behind.
      if (e.key !== 'Tab' || !card || isDrawer) return;
      const focusable = [...card.querySelectorAll(FOCUSABLE)];
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previouslyFocused instanceof HTMLElement && document.contains(previouslyFocused)) previouslyFocused.focus();
    };
  }, [isOpen, isDrawer]);

  if (!isOpen) return null;

  return (
    <div
      className={`modal-backdrop${isDrawer ? ' is-drawer' : ''}`}
      onMouseDown={(e) => { pressStartedOnBackdrop.current = e.target === e.currentTarget; }}
      onClick={(e) => {
        if (pressStartedOnBackdrop.current && e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        ref={cardRef}
        className={`modal-card${isDrawer ? ' is-drawer' : ''}`}
        role="dialog"
        aria-modal={isDrawer ? 'false' : 'true'}
        aria-labelledby={titleId}
        tabIndex={-1}
        style={width ? { maxWidth: width } : undefined}
      >
        <div className="modal-header">
          <h3 id={titleId} className="modal-title">{title}</h3>
          <button onClick={onClose} className="icon-btn icon-btn-round" aria-label="Close" style={{ width: '28px', height: '28px' }}>
            <X size={18} />
          </button>
        </div>
        <div ref={bodyRef} className="modal-body">
          {children}
        </div>
      </div>
    </div>
  );
}
