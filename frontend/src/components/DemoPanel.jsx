import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { SCENARIOS } from '../api/mock';
import { publishToast } from '../lib/toastBus';

// Demo-only scenario picker. Mounted solely when VITE_USE_MOCK=true — the
// real console never shows it and real mode never fabricates Heimdall data.
export default function DemoPanel() {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(() => { try { return window.__nexusScenario || 'success'; } catch { return 'success'; } });

  useEffect(() => {
    const onKey = (event) => {
      const tag = event.target?.tagName;
      const editing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || event.target?.isContentEditable;
      const meta = event.metaKey || event.ctrlKey || event.altKey;
      if (editing || meta) return;
      if (event.key === 'd' || event.key === 'D') { event.preventDefault(); setOpen((value) => !value); return; }
      if (event.key === 'Escape') { setOpen(false); return; }
      const index = Number.parseInt(event.key, 10) - 1;
      if (open && index >= 0 && index < SCENARIOS.length) { event.preventDefault(); choose(SCENARIOS[index].id); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const choose = (id) => {
    try { window.__nexusScenario = id; } catch { /* ignore */ }
    setActive(id);
    const scenario = SCENARIOS.find((item) => item.id === id);
    publishToast({ title: 'Demo scenario set', body: scenario ? scenario.label : id, tone: 'info' });
  };

  return (
    <>
      <button type="button" className="demo-fab mono" onClick={() => setOpen((value) => !value)} aria-expanded={open} aria-controls="demo-picker" title="Demo mode — press D">
        DEMO <kbd>D</kbd>
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            id="demo-picker"
            className="demo-picker"
            role="dialog"
            aria-label="Demo scenario picker"
            initial={{ opacity: 0, y: -8, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98, transition: { duration: 0.15 } }}
            transition={{ type: 'spring', stiffness: 420, damping: 32 }}
          >
            <div className="demo-picker-head"><span>DEMO SCENARIOS</span><span className="demo-picker-sub">applies to the next deploy</span></div>
            <ol className="demo-picker-list">
              {SCENARIOS.map((scenario, index) => (
                <li key={scenario.id}>
                  <button type="button" className={`demo-scenario ${active === scenario.id ? 'is-active' : ''}`} onClick={() => choose(scenario.id)} aria-pressed={active === scenario.id}>
                    <kbd>{index + 1}</kbd>
                    <span>{scenario.label}</span>
                    {active === scenario.id && <span className="demo-scenario-check">●</span>}
                  </button>
                </li>
              ))}
            </ol>
            <p className="demo-picker-note">Simulated locally by the demo backend. <strong>DEMO DATA</strong> — never real Heimdall readings.</p>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
