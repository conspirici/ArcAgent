"use client";

/*
 * Animated drop-in replacements for the lucide-react icons this app uses:
 * import from '../components/icons' instead of 'lucide-react', same names,
 * same props. Geometry is copied from the installed lucide-react (so icons
 * look identical at rest); the hover animations are ported from, or written
 * in the style of, lucide-animated (https://lucide-animated.com, MIT).
 *
 * Convention: most animations are one-shot keyframes that start and end on
 * the resting shape, with no "normal" counterpart. Once triggered they
 * always finish cleanly, even if the pointer leaves halfway, instead of
 * snapping or rewinding. Pairs (normal/animate) are used only where a
 * state should hold while hovered (e.g. the download arrow dipping).
 */
import { motion } from 'motion/react';
import { createAnimatedIcon } from './createAnimatedIcon';

// Spinners already animate continuously; they don't need a hover state.
export { Loader, Loader2 } from 'lucide-react';

const EASE = [0.4, 0, 0.2, 1];
const BACK_OUT = [0.34, 1.56, 0.64, 1];

const draw = (delay = 0, duration = 0.4) => ({
  animate: {
    pathLength: [0, 1],
    opacity: [0, 1],
    transition: { duration, delay, ease: 'easeOut', opacity: { duration: 0.1, delay } },
  },
});
const nudge = (axis, distance, duration = 0.45, delay = 0) => ({
  animate: { [axis]: [0, distance, 0], transition: { duration, delay, ease: 'easeInOut' } },
});
const shake = { animate: { x: [0, -1.5, 1.5, -1.5, 1.5, 0], transition: { duration: 0.45, ease: 'easeInOut' } } };
const wobble = (deg = 10, duration = 0.5) => ({
  animate: { rotate: [0, -deg, deg, -deg * 0.6, deg * 0.4, 0], transition: { duration, ease: 'easeInOut' } },
});
const spinOnce = (deg, duration = 0.6) => ({
  animate: { rotate: [0, deg], transition: { duration, ease: BACK_OUT } },
});
const pop = (delay = 0, peak = 1.25) => ({
  animate: { scale: [1, peak, 1], transition: { duration: 0.4, delay, ease: 'easeOut' } },
});

const FILE_OUTLINE = 'M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z';
const PENCIL = 'M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z';
const TRAY = 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4';
const BOX = 'M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z';

// ---- Actions ----------------------------------------------------------------

export const RefreshCw = createAnimatedIcon('RefreshCw', () => (
  <>
    <path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8" />
    <path d="M21 3v5h-5" />
    <path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16" />
    <path d="M8 16H3v5" />
  </>
), { variants: spinOnce(180) });

export const RotateCw = createAnimatedIcon('RotateCw', () => (
  <>
    <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
    <path d="M21 3v5h-5" />
  </>
), { variants: spinOnce(360, 0.7) });

export const Plus = createAnimatedIcon('Plus', () => (
  <>
    <path d="M5 12h14" />
    <path d="M12 5v14" />
  </>
), { variants: spinOnce(90, 0.45) });

export const X = createAnimatedIcon('X', () => (
  <>
    <motion.path d="M18 6 6 18" variants={draw(0, 0.3)} />
    <motion.path d="m6 6 12 12" variants={draw(0.15, 0.3)} />
  </>
));

export const Check = createAnimatedIcon('Check', () => (
  // Same shape as lucide's "M20 6 9 17l-5-5", drawn from the short end.
  <motion.path
    d="M4 12l5 5L20 6"
    variants={{
      animate: {
        pathLength: [0, 1], opacity: [0, 1], scale: [0.6, 1],
        transition: { duration: 0.4, ease: 'easeOut', opacity: { duration: 0.1 } },
      },
    }}
  />
));

export const Trash2 = createAnimatedIcon('Trash2', () => (
  <>
    {/* Lid hinges open from its left end, then settles. */}
    <motion.g
      style={{ originX: '0%', originY: '100%' }}
      variants={{
        animate: {
          y: [0, -1.5, -1.5, 0], rotate: [0, -14, -14, 0],
          transition: { duration: 0.75, times: [0, 0.3, 0.65, 1], ease: 'easeInOut' },
        },
      }}
    >
      <path d="M3 6h18" />
      <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
    </motion.g>
    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" />
    <motion.path d="M10 11v6" variants={nudge('y', 1, 0.5, 0.1)} />
    <motion.path d="M14 11v6" variants={nudge('y', 1, 0.5, 0.18)} />
  </>
));

export const Pencil = createAnimatedIcon('Pencil', () => (
  <motion.g style={{ originX: '0%', originY: '100%' }} variants={wobble(9, 0.55)}>
    <path d={PENCIL} />
    <path d="m15 5 4 4" />
  </motion.g>
));
export const Edit2 = Pencil;

export const PenLine = createAnimatedIcon('PenLine', () => (
  <>
    <motion.path d="M13 21h8" variants={draw(0.1, 0.4)} />
    <motion.path d={PENCIL} style={{ originX: '0%', originY: '100%' }} variants={wobble(8, 0.55)} />
  </>
));
export const Edit3 = PenLine;

export const Send = createAnimatedIcon('Send', () => (
  // Flies off to the top-right and swoops back in from the bottom-left.
  <motion.g
    variants={{
      animate: {
        x: [0, 14, -12, 0], y: [0, -14, 12, 0], opacity: [1, 0, 0, 1],
        transition: { duration: 0.8, times: [0, 0.38, 0.4, 1], ease: 'easeInOut' },
      },
    }}
  >
    <path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z" />
    <path d="m21.854 2.147-10.94 10.939" />
  </motion.g>
));

export const Download = createAnimatedIcon('Download', () => (
  <>
    <path d={TRAY} />
    <motion.g
      variants={{
        normal: { y: 0 },
        animate: { y: 2, transition: { type: 'spring', stiffness: 220, damping: 10 } },
      }}
    >
      <path d="M12 15V3" />
      <path d="m7 10 5 5 5-5" />
    </motion.g>
  </>
));

export const Upload = createAnimatedIcon('Upload', () => (
  <>
    <path d={TRAY} />
    <motion.g
      variants={{
        normal: { y: 0 },
        animate: { y: -2, transition: { type: 'spring', stiffness: 220, damping: 10 } },
      }}
    >
      <path d="M12 3v12" />
      <path d="m17 8-5-5-5 5" />
    </motion.g>
  </>
));

export const ExternalLink = createAnimatedIcon('ExternalLink', () => (
  <>
    <motion.g
      variants={{
        animate: { x: [0, 2, 0], y: [0, -2, 0], transition: { duration: 0.5, ease: 'easeInOut' } },
      }}
    >
      <path d="M15 3h6v6" />
      <path d="M10 14 21 3" />
    </motion.g>
    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
  </>
));

export const Archive = createAnimatedIcon('Archive', () => (
  <>
    <motion.rect
      width="20" height="5" x="2" y="3" rx="1"
      variants={{
        normal: { y: 0, transition: { type: 'spring', stiffness: 200, damping: 25 } },
        animate: { y: -1.5, transition: { type: 'spring', stiffness: 200, damping: 25 } },
      }}
    />
    <motion.path
      d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"
      variants={{
        normal: { d: 'M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8' },
        animate: { d: 'M4 11v9a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V11' },
      }}
    />
    <motion.path
      d="M10 12h4"
      variants={{ normal: { d: 'M10 12h4' }, animate: { d: 'M10 15h4' } }}
    />
  </>
));

export const Pause = createAnimatedIcon('Pause', () => (
  <>
    <motion.rect
      x="5" y="3" width="5" height="18" rx="1"
      variants={{ animate: { y: [0, 2, 0, 0], transition: { duration: 0.5, times: [0, 0.2, 0.5, 1] } } }}
    />
    <motion.rect
      x="14" y="3" width="5" height="18" rx="1"
      variants={{ animate: { y: [0, 0, 2, 0], transition: { duration: 0.5, times: [0, 0.2, 0.5, 1] } } }}
    />
  </>
));

export const LogIn = createAnimatedIcon('LogIn', () => (
  <>
    <motion.g variants={nudge('x', 3, 0.4)}>
      <path d="m10 17 5-5-5-5" />
      <path d="M15 12H3" />
    </motion.g>
    <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
  </>
));

export const Share2 = createAnimatedIcon('Share2', () => (
  <>
    <motion.circle cx="6" cy="12" r="3" variants={pop(0)} />
    <motion.circle cx="18" cy="5" r="3" variants={pop(0.12)} />
    <motion.circle cx="18" cy="19" r="3" variants={pop(0.12)} />
    <motion.line x1="8.59" x2="15.42" y1="13.51" y2="17.49" variants={draw(0.05, 0.3)} />
    <motion.line x1="8.59" x2="15.41" y1="10.49" y2="6.51" variants={draw(0.05, 0.3)} />
  </>
));

// ---- Navigation & layout ----------------------------------------------------

export const ArrowRight = createAnimatedIcon('ArrowRight', () => (
  <>
    <motion.path
      d="M5 12h14"
      variants={{ animate: { d: ['M5 12h14', 'M5 12h9', 'M5 12h14'], transition: { duration: 0.4 } } }}
    />
    <motion.path d="m12 5 7 7-7 7" variants={nudge('x', -3, 0.4)} />
  </>
));

export const ArrowLeft = createAnimatedIcon('ArrowLeft', () => (
  <>
    <motion.path d="m12 19-7-7 7-7" variants={nudge('x', 3, 0.4)} />
    <motion.path
      d="M19 12H5"
      variants={{ animate: { d: ['M19 12H5', 'M19 12H10', 'M19 12H5'], transition: { duration: 0.4 } } }}
    />
  </>
));

export const ChevronDown = createAnimatedIcon('ChevronDown', () => (
  <motion.path
    d="m6 9 6 6 6-6"
    variants={{ animate: { y: [0, 2, 0], transition: { duration: 0.5, times: [0, 0.4, 1] } } }}
  />
));

export const PanelLeftOpen = createAnimatedIcon('PanelLeftOpen', () => (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" />
    <path d="M9 3v18" />
    <motion.path d="m14 9 3 3-3 3" variants={nudge('x', 1.5, 0.5)} />
  </>
));

export const PanelLeftClose = createAnimatedIcon('PanelLeftClose', () => (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" />
    <path d="M9 3v18" />
    <motion.path d="m16 15-3-3 3-3" variants={nudge('x', -1.5, 0.5)} />
  </>
));

export const Inbox = createAnimatedIcon('Inbox', () => (
  <>
    {/* Something lands in the tray. */}
    <motion.polyline points="22 12 16 12 14 15 10 15 8 12 2 12" variants={nudge('y', 2, 0.5)} />
    <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" />
  </>
));

export const LineChart = createAnimatedIcon('LineChart', () => (
  <>
    <path d="M3 3v16a2 2 0 0 0 2 2h16" />
    {/* Same shape as lucide's "m19 9-5 5-4-4-3 3", drawn left to right. */}
    <motion.path d="M7 13l3-3 4 4 5-5" variants={draw(0.05, 0.5)} />
  </>
));

export const Box = createAnimatedIcon('Box', () => (
  <>
    <motion.path d={BOX} variants={draw(0, 0.45)} />
    <motion.path d="m3.3 7 8.7 5 8.7-5" variants={draw(0.1, 0.35)} />
    <motion.path d="M12 22V12" variants={draw(0.2, 0.3)} />
  </>
));

export const Kanban = createAnimatedIcon('Kanban', () => (
  <>
    {[['M5 3v14', 0], ['M12 3v8', 0.08], ['M19 3v18', 0.16]].map(([d, delay]) => (
      <motion.path
        key={d}
        d={d}
        style={{ originY: '0%' }}
        variants={{ animate: { scaleY: [1, 0.45, 1], transition: { duration: 0.55, delay, ease: 'easeInOut' } } }}
      />
    ))}
  </>
));

export const Calendar = createAnimatedIcon('Calendar', () => (
  <>
    <motion.path d="M8 2v3" variants={nudge('y', -1.5, 0.4)} />
    <motion.path d="M16 2v3" variants={nudge('y', -1.5, 0.4, 0.1)} />
    <rect x="3" y="3" width="18" height="18" rx="2" />
    <path d="M3 9h18" />
  </>
), { variants: wobble(5, 0.55) });

export const UserCircle2 = createAnimatedIcon('UserCircle2', () => (
  <>
    <motion.path d="M17.925 20.056a6 6 0 0 0-11.851.001" variants={nudge('y', 0.6, 0.5, 0.05)} />
    <motion.circle cx="12" cy="11" r="4" variants={nudge('y', -1.5, 0.5)} />
    <circle cx="12" cy="12" r="10" />
  </>
));

export const HelpCircle = createAnimatedIcon('HelpCircle', () => (
  <>
    <circle cx="12" cy="12" r="10" />
    <motion.g variants={wobble(10, 0.5)}>
      <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
      <path d="M12 17h.01" />
    </motion.g>
  </>
));

export const Sun = createAnimatedIcon('Sun', () => (
  <>
    <circle cx="12" cy="12" r="4" />
    {[
      'M12 2v2', 'm19.07 4.93-1.41 1.41', 'M20 12h2', 'm17.66 17.66 1.41 1.41',
      'M12 20v2', 'm6.34 17.66-1.41 1.41', 'M2 12h2', 'm4.93 4.93 1.41 1.41',
    ].map((d, i) => (
      <motion.path
        key={d}
        d={d}
        variants={{ animate: { opacity: [0, 1], transition: { delay: i * 0.07, duration: 0.25 } } }}
      />
    ))}
  </>
), { variants: spinOnce(45, 0.7) });

export const Moon = createAnimatedIcon('Moon', () => (
  <path d="M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.617.46.402.803a6 6 0 0 0 8.268 8.268c.344-.215.825-.004.803.401" />
), { variants: wobble(12, 1) });

// ---- Content & data -----------------------------------------------------------

export const FileText = createAnimatedIcon('FileText', () => (
  <>
    <path d={FILE_OUTLINE} />
    <path d="M14 2v5a1 1 0 0 0 1 1h5" />
    <motion.path d="M8 9h2" variants={draw(0.1, 0.25)} />
    <motion.path d="M8 13h8" variants={draw(0.2, 0.3)} />
    <motion.path d="M8 17h8" variants={draw(0.3, 0.3)} />
  </>
), { variants: { animate: { scale: [1, 1.06, 1], transition: { duration: 0.6, ease: 'easeInOut' } } } });

export const FileSpreadsheet = createAnimatedIcon('FileSpreadsheet', () => (
  <>
    <path d={FILE_OUTLINE} />
    <path d="M14 2v5a1 1 0 0 0 1 1h5" />
    {['M8 13h2', 'M14 13h2', 'M8 17h2', 'M14 17h2'].map((d, i) => (
      <motion.path key={d} d={d} variants={draw(0.08 * i, 0.2)} />
    ))}
  </>
));

export const Sheet = createAnimatedIcon('Sheet', () => (
  <>
    <rect width="18" height="18" x="3" y="3" rx="2" ry="2" />
    <motion.line x1="3" x2="21" y1="9" y2="9" variants={draw(0, 0.3)} />
    <motion.line x1="3" x2="21" y1="15" y2="15" variants={draw(0.08, 0.3)} />
    <motion.line x1="9" x2="9" y1="9" y2="21" variants={draw(0.16, 0.25)} />
    <motion.line x1="15" x2="15" y1="9" y2="21" variants={draw(0.24, 0.25)} />
  </>
));

export const Package = createAnimatedIcon('Package', () => (
  <>
    <path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z" />
    <path d="M12 22V12" />
    <polyline points="3.29 7 12 12 20.71 7" />
    <motion.path d="m7.5 4.27 9 5.15" variants={draw(0.1, 0.35)} />
  </>
), { variants: nudge('y', -2, 0.5) });

export const Mail = createAnimatedIcon('Mail', () => (
  <>
    <rect x="2" y="4" width="20" height="16" rx="2" />
    {/* Flap flips open and closes again. */}
    <motion.path
      d="m22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7"
      style={{ originY: '0%' }}
      variants={{ animate: { scaleY: [1, -0.5, 1], transition: { duration: 0.7, ease: 'easeInOut' } } }}
    />
  </>
));

export const Sparkles = createAnimatedIcon('Sparkles', () => (
  <>
    <motion.path
      d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z"
      variants={{ animate: { scale: [1, 0.82, 1.08, 1], rotate: [0, 0, 8, 0], transition: { duration: 0.7, ease: 'easeInOut' } } }}
    />
    <motion.g variants={{ animate: { opacity: [1, 0, 1], scale: [1, 0.4, 1], transition: { duration: 0.6, delay: 0.15 } } }}>
      <path d="M20 2v4" />
      <path d="M22 4h-4" />
    </motion.g>
    <motion.circle
      cx="4" cy="20" r="2"
      variants={{ animate: { opacity: [1, 0, 1], scale: [1, 0.4, 1], transition: { duration: 0.6, delay: 0.3 } } }}
    />
  </>
));

export const TrendingUp = createAnimatedIcon('TrendingUp', () => (
  <>
    {/* Same shape as lucide's "m22 7-8.5 8.5-5-5L2 17", drawn left to right. */}
    <motion.path d="M2 17l6.5-6.5 5 5L22 7" variants={draw(0, 0.45)} />
    <motion.path d="M16 7h6v6" variants={draw(0.35, 0.25)} />
  </>
));

export const TrendingDown = createAnimatedIcon('TrendingDown', () => (
  <>
    <motion.path d="M2 7l6.5 6.5 5-5L22 17" variants={draw(0, 0.45)} />
    <motion.path d="M16 17h6v-6" variants={draw(0.35, 0.25)} />
  </>
));

// ---- Status -----------------------------------------------------------------------

export const CheckCircle2 = createAnimatedIcon('CheckCircle2', () => (
  <>
    <circle cx="12" cy="12" r="10" />
    {/* Same shape as lucide's "m16 9-5.5 5.5L8 12", drawn from the short end. */}
    <motion.path d="M8 12l2.5 2.5L16 9" variants={draw(0.05, 0.4)} />
  </>
));

export const Clock = createAnimatedIcon('Clock', () => (
  <>
    <circle cx="12" cy="12" r="10" />
    {/* lucide draws both hands as one path ("M12 6v6l4 2"); split so each can turn. */}
    <motion.path
      d="M12 6v6"
      style={{ originX: '50%', originY: '100%' }}
      variants={{ animate: { rotate: [0, 360], transition: { duration: 0.8, ease: EASE } } }}
    />
    <motion.path
      d="M12 12l4 2"
      style={{ originX: '0%', originY: '0%' }}
      variants={{
        normal: { rotate: 0, transition: { duration: 0.4, ease: EASE } },
        animate: { rotate: 30, transition: { duration: 0.8, ease: EASE } },
      }}
    />
  </>
));

export const AlertCircle = createAnimatedIcon('AlertCircle', () => (
  <>
    <circle cx="12" cy="12" r="10" />
    <line x1="12" x2="12" y1="8" y2="12" />
    <line x1="12" x2="12.01" y1="16" y2="16" />
  </>
), { variants: shake });

export const AlertTriangle = createAnimatedIcon('AlertTriangle', () => (
  <>
    <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3" />
    <path d="M12 9v4" />
    <path d="M12 17h.01" />
  </>
), { variants: shake });

export const Bell = createAnimatedIcon('Bell', () => (
  // Swings from the top, clapper lagging slightly behind.
  <motion.g style={{ originY: '0%' }} variants={wobble(14, 0.7)}>
    <path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326" />
    <motion.path
      d="M10.268 21a2 2 0 0 0 3.464 0"
      variants={{ animate: { x: [0, -1.5, 1.5, -1, 0], transition: { duration: 0.7, delay: 0.05 } } }}
    />
  </motion.g>
));

const SPEAKER = 'M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z';

export const Volume2 = createAnimatedIcon('Volume2', () => (
  <>
    <path d={SPEAKER} />
    {/* Waves ripple outward. */}
    <motion.path
      d="M16 9a5 5 0 0 1 0 6"
      variants={{ animate: { opacity: [1, 0.2, 1], x: [0, 1, 0], transition: { duration: 0.6, ease: 'easeInOut' } } }}
    />
    <motion.path
      d="M19.364 18.364a9 9 0 0 0 0-12.728"
      variants={{ animate: { opacity: [1, 0.2, 1], x: [0, 1, 0], transition: { duration: 0.6, delay: 0.12, ease: 'easeInOut' } } }}
    />
  </>
));

export const VolumeX = createAnimatedIcon('VolumeX', () => (
  <>
    <path d={SPEAKER} />
    <motion.path d="m16.5 14.5 5-5" variants={draw(0, 0.25)} />
    <motion.path d="m16.5 9.5 5 5" variants={draw(0.12, 0.25)} />
  </>
), { variants: shake });

export const Ellipsis = createAnimatedIcon('Ellipsis', () => (
  <>
    {[5, 12, 19].map((cx, i) => (
      <motion.circle key={cx} cx={cx} cy="12" r="1" variants={nudge('y', -2, 0.4, i * 0.08)} />
    ))}
  </>
));
export const MoreHorizontal = Ellipsis;
