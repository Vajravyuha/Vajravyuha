import React, { useEffect, useRef } from 'react';
import { useReducedMotion } from 'framer-motion';

// Ambient particle network: drifting nodes joined by faint links, gently
// attracted by the cursor. Pure canvas, no assets. Pauses when the tab is
// hidden or reduced motion is requested; devicePixelRatio capped at 1.5.
export default function BackdropCanvas() {
  const canvasRef = useRef(null);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    if (reducedMotion) return undefined;
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const context = canvas.getContext('2d', { alpha: true });
    if (!context) return undefined;

    let width = 0;
    let height = 0;
    let particles = [];
    let rafId = null;
    let running = true;
    const pointer = { x: -1000, y: -1000, active: false };

    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    let stars = [];
    let meteors = [];
    let nextMeteorAt = performance.now() + 1600;

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      const target = Math.max(22, Math.min(40, Math.floor((width * height) / 46000)));
      particles = Array.from({ length: target }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.36,
        vy: (Math.random() - 0.5) * 0.36,
        r: 0.9 + Math.random() * 1.5,
        hue: Math.random() < 0.55 ? 265 : (Math.random() < 0.5 ? 190 : 320), // violet / cyan / magenta
      }));
      // static starfield with twinkle phase
      stars = Array.from({ length: Math.floor((width * height) / 16000) }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        r: 0.4 + Math.random() * 1.15,
        phase: Math.random() * Math.PI * 2,
        speed: 0.5 + Math.random() * 1.1,
        tint: Math.random() < 0.12 ? (Math.random() < 0.5 ? '255, 214, 150' : '185, 168, 255') : '235, 232, 255',
      }));
      meteors = [];
    };

    const step = (now) => {
      if (!running) return;
      context.clearRect(0, 0, width, height);

      // starfield twinkle
      for (const star of stars) {
        const t = (now || performance.now()) * 0.001 * star.speed + star.phase;
        const alpha = 0.32 + 0.5 * (0.5 + 0.5 * Math.sin(t));
        context.fillStyle = `rgba(${star.tint}, ${alpha.toFixed(3)})`;
        context.beginPath();
        context.arc(star.x, star.y, star.r, 0, Math.PI * 2);
        context.fill();
      }

      // meteors — brief Bifröst streaks
      const clock = now || performance.now();
      if (clock > nextMeteorAt && meteors.length < 2) {
        const fromLeft = Math.random() < 0.5;
        meteors.push({
          x: fromLeft ? -40 : width + 40,
          y: Math.random() * height * 0.42,
          vx: (fromLeft ? 1 : -1) * (5.2 + Math.random() * 3.4),
          vy: 2 + Math.random() * 1.4,
          life: 1,
        });
        nextMeteorAt = clock + 5200 + Math.random() * 7500;
      }
      meteors = meteors.filter((m) => m.life > 0);
      for (const m of meteors) {
        m.x += m.vx; m.y += m.vy; m.life -= 0.012;
        const tail = 74 * m.life;
        const grad = context.createLinearGradient(m.x, m.y, m.x - m.vx * (tail / 5), m.y - m.vy * (tail / 5));
        grad.addColorStop(0, `rgba(232, 121, 249, ${(0.85 * m.life).toFixed(3)})`);
        grad.addColorStop(0.45, `rgba(167, 139, 250, ${(0.5 * m.life).toFixed(3)})`);
        grad.addColorStop(1, 'rgba(124, 58, 237, 0)');
        context.strokeStyle = grad;
        context.lineWidth = 1.6;
        context.beginPath();
        context.moveTo(m.x, m.y);
        context.lineTo(m.x - m.vx * (tail / 5), m.y - m.vy * (tail / 5));
        context.stroke();
      }

      for (const p of particles) {
        if (pointer.active) {
          const dx = pointer.x - p.x;
          const dy = pointer.y - p.y;
          const dist = Math.hypot(dx, dy);
          if (dist > 1 && dist < 180) {
            p.vx += (dx / dist) * 0.008;
            p.vy += (dy / dist) * 0.008;
          }
        }
        p.vx = Math.max(-0.55, Math.min(0.55, p.vx * 0.995));
        p.vy = Math.max(-0.55, Math.min(0.55, p.vy * 0.995));
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < -20) p.x = width + 20; else if (p.x > width + 20) p.x = -20;
        if (p.y < -20) p.y = height + 20; else if (p.y > height + 20) p.y = -20;
      }

      // links
      for (let i = 0; i < particles.length; i += 1) {
        const a = particles[i];
        for (let j = i + 1; j < particles.length; j += 1) {
          const b = particles[j];
          const dist = Math.hypot(a.x - b.x, a.y - b.y);
          if (dist < 118) {
            const alpha = (1 - dist / 118) * 0.14;
            context.strokeStyle = `hsla(${Math.round((a.hue + b.hue) / 2)}, 70%, 62%, ${alpha})`;
            context.lineWidth = 1;
            context.beginPath();
            context.moveTo(a.x, a.y);
            context.lineTo(b.x, b.y);
            context.stroke();
          }
        }
      }
      // nodes
      for (const p of particles) {
        context.fillStyle = `hsla(${p.hue}, 75%, 66%, 0.55)`;
        context.beginPath();
        context.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        context.fill();
      }
      rafId = window.requestAnimationFrame(step);
    };

    const onPointerMove = (event) => {
      if (event.pointerType === 'touch') return;
      pointer.x = event.clientX;
      pointer.y = event.clientY;
      pointer.active = true;
    };
    const onPointerLeave = () => { pointer.active = false; };
    const onVisibility = () => {
      running = document.visibilityState !== 'hidden';
      if (running && rafId === null) rafId = window.requestAnimationFrame(step);
      if (!running && rafId !== null) { window.cancelAnimationFrame(rafId); rafId = null; }
    };

    resize();
    rafId = window.requestAnimationFrame(step);
    window.addEventListener('resize', resize, { passive: true });
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    document.documentElement.addEventListener('pointerleave', onPointerLeave);
    document.addEventListener('visibilitychange', onVisibility);

    return () => {
      running = false;
      if (rafId !== null) window.cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      window.removeEventListener('pointermove', onPointerMove);
      document.documentElement.removeEventListener('pointerleave', onPointerLeave);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [reducedMotion]);

  if (reducedMotion) return null;
  return <canvas ref={canvasRef} className="backdrop-canvas" aria-hidden="true" />;
}
