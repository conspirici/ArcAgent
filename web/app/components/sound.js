"use client";

/*
 * UI sounds, synthesized with the Web Audio API (no audio files to ship or
 * license). Kept short and quiet on purpose: they confirm, they don't
 * announce. Use playSound(name) for one of SOUNDS' keys; the ToastProvider
 * already plays "success"/"error" for every toast, so most call sites need
 * nothing extra.
 *
 * The on/off preference lives in localStorage (per browser) and defaults
 * to on. Browsers only allow audio after the person has interacted with
 * the page, so sounds before the first click/keypress are skipped silently.
 */

const STORAGE_KEY = 'arcagent:sound';
const MASTER_VOLUME = 0.55;
const MIN_REPEAT_MS = 90; // the same sound firing twice in a row plays once

let context = null;
let master = null;
let enabled = true;
const lastPlayed = {};
const listeners = new Set();

try {
  enabled = typeof window === 'undefined' || window.localStorage.getItem(STORAGE_KEY) !== 'off';
} catch {
  enabled = true;
}

export const isSoundEnabled = () => enabled;

export function setSoundEnabled(value) {
  enabled = Boolean(value);
  try { window.localStorage.setItem(STORAGE_KEY, enabled ? 'on' : 'off'); } catch { /* private mode */ }
  listeners.forEach((fn) => fn(enabled));
}

export function subscribeSound(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

const userHasInteracted = () => navigator.userActivation?.hasBeenActive ?? Boolean(context);

function audio() {
  if (typeof window === 'undefined') return null;
  if (!context) {
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!AudioContext) return null;
    context = new AudioContext();
    const compressor = context.createDynamicsCompressor();
    master = context.createGain();
    master.gain.value = MASTER_VOLUME;
    master.connect(compressor).connect(context.destination);
  }
  if (context.state === 'suspended') context.resume().catch(() => {});
  return context;
}

// A single enveloped oscillator: quick attack, exponential decay.
function tone(ac, { freq, to, type = 'sine', at = 0, duration = 0.15, gain = 0.15, attack = 0.006 }) {
  const t0 = ac.currentTime + at;
  const osc = ac.createOscillator();
  const env = ac.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t0);
  if (to) osc.frequency.exponentialRampToValueAtTime(to, t0 + duration);
  env.gain.setValueAtTime(0.0001, t0);
  env.gain.exponentialRampToValueAtTime(gain, t0 + attack);
  env.gain.exponentialRampToValueAtTime(0.0001, t0 + duration);
  osc.connect(env).connect(master);
  osc.start(t0);
  osc.stop(t0 + duration + 0.05);
}

// Filtered noise burst, for airy/percussive textures.
function noise(ac, { at = 0, duration = 0.25, gain = 0.1, type = 'bandpass', from = 800, to = 800, q = 1 }) {
  const t0 = ac.currentTime + at;
  const length = Math.ceil(ac.sampleRate * duration);
  const buffer = ac.createBuffer(1, length, ac.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i += 1) data[i] = Math.random() * 2 - 1;
  const source = ac.createBufferSource();
  source.buffer = buffer;
  const filter = ac.createBiquadFilter();
  filter.type = type;
  filter.Q.value = q;
  filter.frequency.setValueAtTime(from, t0);
  filter.frequency.exponentialRampToValueAtTime(to, t0 + duration);
  const env = ac.createGain();
  env.gain.setValueAtTime(0.0001, t0);
  env.gain.exponentialRampToValueAtTime(gain, t0 + duration * 0.3);
  env.gain.exponentialRampToValueAtTime(0.0001, t0 + duration);
  source.connect(filter).connect(env).connect(master);
  source.start(t0);
  source.stop(t0 + duration + 0.05);
}

const SOUNDS = {
  // Rising fifth with a faint octave shimmer: "done".
  success: (ac) => {
    tone(ac, { freq: 659.25, duration: 0.18, gain: 0.12 });
    tone(ac, { freq: 987.77, at: 0.07, duration: 0.3, gain: 0.1 });
    tone(ac, { freq: 1975.5, at: 0.07, duration: 0.22, gain: 0.015 });
  },
  // Two soft, low descending taps: "that didn't work", without a buzzer.
  error: (ac) => {
    tone(ac, { freq: 311.13, type: 'triangle', duration: 0.14, gain: 0.14 });
    tone(ac, { freq: 233.08, type: 'triangle', at: 0.11, duration: 0.24, gain: 0.14 });
  },
  // Two bell-like pings for something new arriving.
  notify: (ac) => {
    tone(ac, { freq: 1046.5, duration: 0.6, gain: 0.08 });
    tone(ac, { freq: 2887, duration: 0.2, gain: 0.012 });
    tone(ac, { freq: 1568, at: 0.12, duration: 0.7, gain: 0.07 });
    tone(ac, { freq: 4328, at: 0.12, duration: 0.18, gain: 0.01 });
  },
  // Rising airy whoosh: an email leaving.
  send: (ac) => {
    noise(ac, { duration: 0.32, gain: 0.16, from: 500, to: 3500, q: 0.9 });
    tone(ac, { freq: 700, to: 1400, at: 0.12, duration: 0.18, gain: 0.03 });
  },
  // Soft falling "thunk": something removed.
  delete: (ac) => {
    tone(ac, { freq: 240, to: 80, duration: 0.18, gain: 0.16 });
    noise(ac, { duration: 0.08, gain: 0.05, type: 'lowpass', from: 1200, to: 300 });
  },
  // Tiny click, for toggles.
  tap: (ac) => {
    tone(ac, { freq: 1400, to: 900, duration: 0.05, gain: 0.05 });
  },
};

export function playSound(name) {
  if (!enabled || typeof window === 'undefined' || !SOUNDS[name] || !userHasInteracted()) return;
  const now = performance.now();
  if (now - (lastPlayed[name] || 0) < MIN_REPEAT_MS) return;
  lastPlayed[name] = now;
  try {
    const ac = audio();
    if (ac) SOUNDS[name](ac);
  } catch {
    // Sound is a nicety; never let it break the action that triggered it.
  }
}
