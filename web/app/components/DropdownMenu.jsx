"use client";

import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

const EDGE_GAP = 8;
const OFFSET = 6;
// Below this much room under the button, a menu is too cramped to use.
const MIN_USABLE_HEIGHT = 160;

/**
 * A button that opens a small menu of actions. The menu renders in a portal
 * with fixed positioning, so no scroll container or `overflow: hidden`
 * parent (tables, cards) can clip it. On open it measures itself: it opens
 * below the button (scrolling inside itself if tall) and flips above only
 * when there's no usable room below; it's right- or left-aligned to stay
 * inside the main content area (so it never slides under the
 * sidebar). Closes on outside click, Escape, scroll/resize, or choosing an
 * item.
 *
 *   <DropdownMenu
 *     trigger={({ open, toggle }) => <Button onClick={toggle} aria-expanded={open}>Export</Button>}
 *     items={[{ label, hint, icon, onSelect, tone: 'danger', disabled }]}
 *   />
 */
export default function DropdownMenu({ trigger, items, minWidth = 240 }) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState(null);
  const rootRef = useRef(null);
  const menuRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (e) => {
      if (rootRef.current?.contains(e.target) || menuRef.current?.contains(e.target)) return;
      setOpen(false);
    };
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    // A fixed-position menu would drift from its button on scroll; close it.
    const onScroll = (e) => { if (!menuRef.current?.contains(e.target)) setOpen(false); };
    const onResize = () => setOpen(false);
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onResize);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) {
      setPosition(null);
      return;
    }
    if (!menuRef.current || !rootRef.current) return;
    const anchor = rootRef.current.getBoundingClientRect();
    const { offsetWidth: width, offsetHeight: height } = menuRef.current;
    const area = rootRef.current.closest('.main-wrapper')?.getBoundingClientRect();
    const minLeft = (area?.left ?? 0) + EDGE_GAP;
    const maxRight = Math.min(area?.right ?? window.innerWidth, window.innerWidth) - EDGE_GAP;

    // Horizontal: right-align with the button by default (menus usually sit
    // at the end of a toolbar), else left-align, else clamp into view.
    let left = anchor.right - width;
    if (left < minLeft) left = anchor.left;
    left = Math.max(minLeft, Math.min(left, maxRight - width));

    // Vertical: always below the button when there's reasonable room (a tall
    // menu scrolls inside itself rather than jumping above); flip up only
    // when the button is so close to the bottom that below is unusable.
    const spaceBelow = window.innerHeight - anchor.bottom - OFFSET - EDGE_GAP;
    const spaceAbove = anchor.top - OFFSET - EDGE_GAP;
    const openBelow = height <= spaceBelow || spaceBelow >= MIN_USABLE_HEIGHT || spaceBelow >= spaceAbove;
    const maxHeight = Math.max(openBelow ? spaceBelow : spaceAbove, 0);
    const top = openBelow ? anchor.bottom + OFFSET : anchor.top - OFFSET - Math.min(height, maxHeight);

    setPosition({
      top,
      left,
      maxHeight: height > maxHeight ? maxHeight : undefined,
      origin: `${openBelow ? 'top' : 'bottom'} ${left === anchor.left ? 'left' : 'right'}`,
    });
  }, [open]);

  const toggle = () => setOpen((o) => !o);

  const menu = open && (
    <div
      ref={menuRef}
      role="menu"
      className="menu-popover"
      style={{
        position: 'fixed',
        top: position?.top ?? 0,
        left: position?.left ?? 0,
        right: 'auto',
        marginTop: 0,
        minWidth,
        maxHeight: position?.maxHeight,
        overflowY: position?.maxHeight ? 'auto' : undefined,
        zIndex: 1100,
        transformOrigin: position?.origin,
        // Measured on first paint; hidden until placed to avoid a jump.
        visibility: position ? 'visible' : 'hidden',
      }}
    >
      {items.filter(Boolean).map((item) => (
        <button
          key={item.label}
          type="button"
          role="menuitem"
          className={`menu-item${item.tone === 'danger' ? ' is-danger' : ''}`}
          disabled={item.disabled}
          onClick={(e) => {
            e.stopPropagation();
            setOpen(false);
            item.onSelect();
          }}
        >
          {item.icon}
          <span>
            <span className="menu-item-title">{item.label}</span>
            {item.hint && <span className="menu-item-hint">{item.hint}</span>}
          </span>
        </button>
      ))}
    </div>
  );

  return (
    <div ref={rootRef} style={{ position: 'relative', display: 'inline-flex' }}>
      {trigger({ open, toggle })}
      {menu && createPortal(menu, document.body)}
    </div>
  );
}
