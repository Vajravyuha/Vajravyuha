import React, { useEffect, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';

const BOOT_KEY = 'nexus:booted';
const CHIPS = [
  { name: 'CORE', delay: 0.65 },
  { name: 'ATLAS', delay: 0.85 },
  { name: 'HEIMDALL', delay: 1.05 },
];

// First-visit-per-session boot ceremony: logo stroke draws in, the grid breathes,
// the three status chips light up in sequence. Skipped instantly on any input or
// when reduced motion is requested; never shows twice per session.
export default function BootSequence() {
  const reducedMotion = useReducedMotion();
  const [visible, setVisible] = useState(() => {
    try { return sessionStorage.getItem(BOOT_KEY) !== '1'; } catch { return false; }
  });

  useEffect(() => {
    if (!visible) return undefined;
    if (reducedMotion) {
      // Reduced motion: no ceremony — a simple quick fade handled by CSS class.
      try { sessionStorage.setItem(BOOT_KEY, '1'); } catch { /* ignore */ }
      setVisible(false);
      return undefined;
    }
    const finish = () => {
      try { sessionStorage.setItem(BOOT_KEY, '1'); } catch { /* ignore */ }
      setVisible(false);
    };
    const timer = window.setTimeout(finish, 1850);
    const skip = () => finish();
    window.addEventListener('pointerdown', skip, { once: true });
    window.addEventListener('keydown', skip, { once: true });
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('pointerdown', skip);
      window.removeEventListener('keydown', skip);
    };
  }, [visible, reducedMotion]);

  if (!visible) return null;

  return (
    <div className="boot-overlay" role="presentation">
      <div className="boot-grid" aria-hidden="true" />
      <div className="boot-core">
        <motion.div className="boot-halo" aria-hidden="true" initial={{ opacity: 0, scale: 0.55 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }} style={{ position: 'absolute', top: 44, left: '50%', x: '-50%', y: '-50%' }}/>
        <svg className="boot-mark" viewBox="0 0 96 96" width="88" height="88" fill="none" aria-hidden="true">
          <motion.path
            d="M48 6 L84 19 V45 C84 66 69 83 48 92 C27 83 12 66 12 45 V19 Z"
            stroke="url(#boot-gradient)"
            strokeWidth="2.4"
            strokeLinejoin="round"
            initial={{ pathLength: 0, opacity: 0 }}
            animate={{ pathLength: 1, opacity: 1 }}
            transition={{ duration: 0.85, ease: [0.22, 1, 0.36, 1] }}
          />
          <motion.path
            d="M33 49.5 L44 60.5 L65 38.5"
            stroke="#35D07F"
            strokeWidth="3.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            initial={{ pathLength: 0, opacity: 0 }}
            animate={{ pathLength: 1, opacity: 1 }}
            transition={{ delay: 0.55, duration: 0.45, ease: 'easeOut' }}
          />
          <defs>
            <linearGradient id="boot-gradient" x1="12" y1="6" x2="84" y2="92">
              <stop offset="0" stopColor="#A78BFA" />
              <stop offset="0.5" stopColor="#E879F9" />
              <stop offset="1" stopColor="#7C3AED" stopOpacity="0.3" />
            </linearGradient>
          </defs>
        </svg>
        <div className="boot-word" aria-hidden="true">
          {'NEXUS'.split('').map((letter, index) => (
            <motion.span
              key={index}
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.28 + index * 0.07, duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
            >
              {letter}
            </motion.span>
          ))}
        </div>
        <div className="boot-tag">
          <motion.span
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.62, duration: 0.4 }}
          >
            YGGDRASIL PROTOCOL
          </motion.span>
        </div>
        <div className="boot-chips">
          {CHIPS.map(({ name, delay }) => (
            <motion.span
              key={name}
              className="boot-chip"
              initial={{ opacity: 0.18 }}
              animate={{ opacity: [0.18, 1, 0.55, 1] }}
              transition={{ delay, duration: 0.55, times: [0, 0.35, 0.7, 1] }}
            >
              <i /> {name}
            </motion.span>
          ))}
        </div>
        <div className="boot-rail" aria-hidden="true"><motion.span initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: 1.35, ease: 'easeInOut' }} /></div>
        <div className="boot-rune-strip" aria-hidden="true">ᚠ ᚢ ᚦ ᚨ ᚱ ᚲ · ᚷ ᚹ ᚺ ᚾ ᛁ ᛋ · ᛏ ᛒ ᛖ ᛗ ᛚ ᛟ</div>
      </div>
      <span className="boot-skip">any key or click to skip</span>
    </div>
  );
}
