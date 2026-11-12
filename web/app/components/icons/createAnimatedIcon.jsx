"use client";

import { forwardRef, useImperativeHandle, useLayoutEffect, useRef } from 'react';
import { motion, useAnimationControls } from 'motion/react';

// Hovering (or keyboard-focusing, or tapping) the nearest interactive
// ancestor plays the icon's animation, so a whole button/link/menu item is
// the hover target, not just the 14px glyph inside it. Standalone icons
// fall back to hovering the icon itself. Add data-icon-trigger to any other
// element (e.g. a card) to make it the trigger instead.
const TRIGGER_SELECTOR = [
  'button', 'a[href]', '[role="button"]', '[role="menuitem"]', '[role="tab"]',
  'label', 'summary', '[data-icon-trigger]',
].join(', ');

const prefersReducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

const isDisabled = (el) => el.disabled === true || el.getAttribute('aria-disabled') === 'true';

// Motion throws if controls are started while the icon is unmounting, e.g.
// a focused button removed from the DOM fires focusout mid-teardown. An
// icon animation is never worth crashing the page over.
function play(controls, label) {
  try {
    controls.start(label);
  } catch {
    // Unmounting; nothing left to animate.
  }
}

function useIconTrigger(svgRef, controls, playOnMount) {
  // Layout effect, not useEffect: its cleanup runs before React detaches the
  // DOM node, so listeners are gone before removal can fire focusout.
  useLayoutEffect(() => {
    const svg = svgRef.current;
    if (!svg) return undefined;
    const target = svg.parentElement?.closest(TRIGGER_SELECTOR) || svg;
    let tapTimer;

    const start = () => {
      if (prefersReducedMotion() || isDisabled(target)) return;
      clearTimeout(tapTimer);
      play(controls, 'animate');
    };
    const stop = () => {
      clearTimeout(tapTimer);
      play(controls, 'normal');
    };
    const onPointerEnter = (e) => { if (e.pointerType === 'mouse') start(); };
    const onPointerLeave = (e) => { if (e.pointerType === 'mouse') stop(); };
    // Touch has no hover: play once per tap instead.
    const onPointerDown = (e) => {
      if (e.pointerType === 'mouse') return;
      start();
      tapTimer = setTimeout(stop, 900);
    };
    const onFocusIn = (e) => { if (e.target === target && target.matches(':focus-visible')) start(); };
    const onFocusOut = (e) => { if (e.target === target) stop(); };

    target.addEventListener('pointerenter', onPointerEnter);
    target.addEventListener('pointerleave', onPointerLeave);
    target.addEventListener('pointerdown', onPointerDown);
    target.addEventListener('focusin', onFocusIn);
    target.addEventListener('focusout', onFocusOut);
    if (playOnMount && !prefersReducedMotion()) play(controls, 'animate');

    return () => {
      clearTimeout(tapTimer);
      target.removeEventListener('pointerenter', onPointerEnter);
      target.removeEventListener('pointerleave', onPointerLeave);
      target.removeEventListener('pointerdown', onPointerDown);
      target.removeEventListener('focusin', onFocusIn);
      target.removeEventListener('focusout', onFocusOut);
    };
  }, [svgRef, controls, playOnMount]);
}

/**
 * Builds a lucide-react-compatible icon (size, color, strokeWidth,
 * className, style, ...svg props) whose parts animate between the "normal"
 * and "animate" variants. `render` returns the SVG children; any
 * motion.* child with `variants` inherits the state from the root svg.
 * `svg` optionally animates the whole glyph ({ variants, transition }).
 *
 * The ref exposes { startAnimation, stopAnimation } for code-driven
 * animation; `playOnMount` plays it once on appear (e.g. a success check).
 */
export function createAnimatedIcon(displayName, render, svg = {}) {
  const Icon = forwardRef(function AnimatedIcon(
    { size = 24, color = 'currentColor', strokeWidth = 2, className, style, playOnMount = false, ...rest },
    ref,
  ) {
    const controls = useAnimationControls();
    const svgRef = useRef(null);

    useImperativeHandle(ref, () => ({
      startAnimation: () => play(controls, 'animate'),
      stopAnimation: () => play(controls, 'normal'),
    }), [controls]);
    useIconTrigger(svgRef, controls, playOnMount);

    return (
      <motion.svg
        ref={svgRef}
        xmlns="http://www.w3.org/2000/svg"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className ? `lucide anim-icon ${className}` : 'lucide anim-icon'}
        style={style}
        aria-hidden={rest['aria-label'] ? undefined : true}
        initial="normal"
        animate={controls}
        variants={svg.variants}
        transition={svg.transition}
        {...rest}
      >
        {render()}
      </motion.svg>
    );
  });
  Icon.displayName = displayName;
  return Icon;
}
