import { useCallback, useRef } from 'react';
import { useReducedMotion } from 'framer-motion';

// One rAF-throttled pointer handler per panel: writes --spot-* (cursor
// spotlight position) and --tilt-* (very subtle 3D lean, only for panels
// carrying the .panel-tilt class). transform/opacity are the only things
// animated; no layout reads beyond the rect per frame.
export function useSpotlight() {
  const ref = useRef(null);
  const frame = useRef(0);
  const pending = useRef(null);
  const reducedMotion = useReducedMotion();

  const flush = useCallback(() => {
    frame.current = 0;
    const event = pending.current;
    const panel = ref.current;
    if (!event || !panel) return;
    const rect = panel.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width;
    const y = (event.clientY - rect.top) / rect.height;
    panel.style.setProperty('--spot-x', `${(x * 100).toFixed(2)}%`);
    panel.style.setProperty('--spot-y', `${(y * 100).toFixed(2)}%`);
    panel.style.setProperty('--spot-opacity', '1');
    if (!reducedMotion && panel.classList.contains('panel-tilt')) {
      panel.style.setProperty('--tilt-x', `${((0.5 - y) * 3.2).toFixed(2)}deg`);
      panel.style.setProperty('--tilt-y', `${((x - 0.5) * 4.2).toFixed(2)}deg`);
    }
  }, [reducedMotion]);

  const onPointerMove = useCallback((event) => {
    if (event.pointerType === 'touch') return;
    pending.current = event;
    if (!frame.current) frame.current = window.requestAnimationFrame(flush);
  }, [flush]);

  const onPointerLeave = useCallback(() => {
    pending.current = null;
    const panel = ref.current;
    if (!panel) return;
    panel.style.setProperty('--spot-opacity', '0');
    panel.style.setProperty('--tilt-x', '0deg');
    panel.style.setProperty('--tilt-y', '0deg');
  }, []);

  return { ref, onPointerMove, onPointerLeave };
}
