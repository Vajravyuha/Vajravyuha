import React, { useEffect, useMemo, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { coreClient } from '../api/coreClient';
import { mockApi } from '../api/mock';
import { mocked } from '../lib/mode';
import { relativeTime } from '../lib/format';
import { useReveal } from '../hooks/useReveal';
import { Icon } from './Icons';
import { HeimdallEmblem } from './Emblems';

const api = mocked ? mockApi : coreClient;

const verdictTone = { CLEAN: 'hx-clean', INFECTED: 'hx-infected', UNCERTAIN: 'hx-uncertain' };

// Catmull-Rom → cubic Bézier smoothing for the telemetry sparkline.
function smoothPath(points) {
  if (points.length < 2) return '';
  let path = `M ${points[0].x.toFixed(2)} ${points[0].y.toFixed(2)}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[Math.max(0, i - 1)], p1 = points[i], p2 = points[i + 1], p3 = points[Math.min(points.length - 1, i + 2)];
    const c1x = p1.x + (p2.x - p0.x) / 6, c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6, c2y = p2.y - (p3.y - p1.y) / 6;
    path += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`;
  }
  return path;
}

function Sparkline({ telemetry }) {
  const width = 520, height = 96, pad = 6;
  const { line, area } = useMemo(() => {
    if (telemetry.length < 2) return { line: '', area: '' };
    const rates = telemetry.map((snap) => Number(snap.syscallRate) || 0);
    const max = Math.max(...rates, 1);
    const min = Math.min(...rates);
    const span = Math.max(1, max - min);
    const step = (width - pad * 2) / (rates.length - 1);
    const points = rates.map((rate, i) => ({ x: pad + i * step, y: height - pad - ((rate - min) / span) * (height - pad * 2) }));
    const linePath = smoothPath(points);
    return { line: linePath, area: `${linePath} L ${points[points.length - 1].x.toFixed(2)} ${height - 2} L ${points[0].x.toFixed(2)} ${height - 2} Z` };
  }, [telemetry]);
  if (!line) return null;
  return (
    <svg className="hx-spark" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Syscall rate, last telemetry windows">
      <defs>
        <linearGradient id="hx-area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#A78BFA" stopOpacity=".4"/>
          <stop offset="1" stopColor="#A78BFA" stopOpacity=".02"/>
        </linearGradient>
        <linearGradient id="hx-line" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#8FE3FF"/>
          <stop offset=".55" stopColor="#A78BFA"/>
          <stop offset="1" stopColor="#E879F9"/>
        </linearGradient>
      </defs>
      <motion.path initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.9 }} className="hx-spark-area" d={area} fill="url(#hx-area)"/>
      <motion.path key={line} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.45 }} className="hx-spark-line" d={line} fill="none" stroke="url(#hx-line)" strokeWidth="2" strokeLinecap="round" vectorEffect="non-scaling-stroke"/>
    </svg>
  );
}

function IdleRadar() {
  return (
    <div className="hx-radar" aria-hidden="true">
      <svg viewBox="0 0 120 120" width="110" height="110">
        <circle cx="60" cy="60" r="52" className="hx-radar-ring"/>
        <circle cx="60" cy="60" r="35" className="hx-radar-ring"/>
        <circle cx="60" cy="60" r="18" className="hx-radar-ring"/>
        <g className="hx-radar-sweep"><path d="M60 60 L60 8 A52 52 0 0 1 96 27 Z" className="hx-radar-wedge"/><line x1="60" y1="60" x2="60" y2="8" className="hx-radar-beam"/></g>
        <circle cx="60" cy="60" r="3" className="hx-radar-dot"/>
      </svg>
      <div className="hx-radar-copy"><strong>WATCHER IDLE</strong><span>No syscall telemetry — the deployment is not being observed yet.</span></div>
    </div>
  );
}

// Radial advisory gauge. Honest by construction: without a shipped model
// there is no reading, and the gauge says so.
function VerdictGauge({ verdict }) {
  const shipped = verdict && verdict.modelVersion && verdict.modelVersion !== 'unavailable';
  const p = shipped && verdict.infectedProbability != null ? Number(verdict.infectedProbability) : null;
  const angle = p == null ? null : -90 + p * 180; // -90 (clean) .. +90 (infected)
  const label = p == null ? 'NO READING' : String(verdict.verdict || 'UNCERTAIN');
  return (
    <div className="hx-gauge" role="img" aria-label={p == null ? 'Advisory gauge: no probability reading — model not shipped' : `Advisory gauge: p(infected) ${p.toFixed(3)}, verdict ${label}`}>
      <svg viewBox="0 0 140 84" width="150" height="90">
        <defs>
          <linearGradient id="hx-gauge-gradient" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#FF5F6D"/>
            <stop offset=".25" stopColor="#FFE066"/>
            <stop offset=".45" stopColor="#3DF08B"/>
            <stop offset=".68" stopColor="#3FD6FF"/>
            <stop offset=".85" stopColor="#5B8CFF"/>
            <stop offset="1" stopColor="#A855F7"/>
          </linearGradient>
        </defs>
        <path d="M 14 74 A 56 56 0 0 1 126 74" className="hx-gauge-track"/>
        <path d="M 14 74 A 56 56 0 0 1 126 74" className="hx-gauge-arc" pathLength="100" style={{ strokeDasharray: 100, strokeDashoffset: p == null ? 100 : 100 - p * 100 }}/>
        {angle == null
          ? <line x1="70" y1="74" x2="70" y2="26" className="hx-gauge-needle hx-needle-idle"/>
          : <line x1="70" y1="74" x2="70" y2="26" className="hx-gauge-needle" style={{ transform: `rotate(${angle}deg)` }}/>}
        <circle cx="70" cy="74" r="4.5" className="hx-gauge-hub"/>
      </svg>
      <div className="hx-gauge-readout"><span className="hx-gauge-value">{p == null ? '—' : p.toFixed(3)}</span><span className={`hx-gauge-label ${p == null ? 'hx-gauge-label-quiet' : ''}`}>{label}</span></div>
    </div>
  );
}

// Heimdall advisory panel: EXPERIMENTAL / ADVISORY, telemetry-only while the
// ship gate is unmet. Never renders as a deployment control signal.
export default function HeimdallPanel({ deployment, onHeimdallStatus }) {
  const { ref, visible } = useReveal();
  const reducedMotion = useReducedMotion();
  const [state, setState] = useState({ status: 'loading', payload: null, error: '' });
  const deploymentId = deployment?.id || '';
  const active = deployment?.status === 'RUNNING' || deployment?.status === 'STARTING';

  useEffect(() => {
    setState({ status: 'loading', payload: null, error: '' });
    if (!deploymentId) return undefined;
    const controller = new AbortController();
    let interval = null;
    const load = () => {
      api.getHeimdall(deploymentId, controller.signal)
        .then((payload) => setState({ status: 'ready', payload, error: '' }))
        .catch((error) => { if (error.name !== 'AbortError') setState({ status: 'error', payload: null, error: error.message }); });
    };
    load();
    if (active) interval = window.setInterval(() => { if (document.visibilityState !== 'hidden') load(); }, 5000);
    return () => { window.clearInterval(interval); controller.abort(); };
  }, [deploymentId, active]);

  useEffect(() => {
    if (!onHeimdallStatus) return undefined;
    onHeimdallStatus(state.status === 'ready' ? 'up' : state.status === 'error' ? 'down' : null);
    return undefined;
  }, [state.status, onHeimdallStatus]);

  const payload = state.payload;
  const verdict = payload?.verdict || null;
  const telemetry = Array.isArray(payload?.telemetry) ? payload.telemetry : [];
  const latest = telemetry.length ? telemetry[telemetry.length - 1] : null;
  const shipped = verdict && verdict.modelVersion && verdict.modelVersion !== 'unavailable';
  const topSyscalls = latest && Array.isArray(latest.topSyscalls) ? [...latest.topSyscalls].slice(0, 10).sort((a, b) => b.count - a.count) : [];
  const maxTop = topSyscalls.reduce((max, entry) => Math.max(max, entry.count), 0);

  return (
    <section className={`subsection hx-panel realm-heimdall reveal ${visible ? 'is-visible' : ''}`} ref={ref} aria-label="Heimdall advisory telemetry (experimental)">
      <HeimdallEmblem className="hx-plate" size={110}/>
      <div className="section-heading">
        <span className="eyebrow">Heimdall <span className="heading-index">04 · Watcher of the Bifröst</span></span>
      </div>
      <div className="hx-badge-row">
        <span className="hx-badge" title="Heimdall is advisory only. It never changes deployment state.">EXPERIMENTAL / ADVISORY</span>
        <span className="hx-badge hx-badge-quiet">not a control signal</span>
        {!shipped && <span className="hx-badge hx-badge-info">TELEMETRY ONLY</span>}
        {mocked && <span className="hx-badge hx-badge-demo">DEMO DATA</span>}
      </div>

      {state.status === 'loading' && <p className="quiet-copy">Loading advisory telemetry…</p>}
      {state.status === 'error' && <p className="quiet-copy hx-unavailable">Heimdall telemetry unavailable. Advisory data is optional and this never marks a deployment unhealthy.</p>}

      {state.status === 'ready' && (
        <>
          <div className="hx-grid">
            <div className="hx-left">
              <div className="hx-spark-head">
                <span className="hx-section-label">Syscall rate</span>
                <span className="hx-live">{active && <><i/>LIVE · {latest ? `${Number(latest.syscallRate).toFixed(0)}/s` : ''}</>}</span>
              </div>
              {telemetry.length >= 2 ? <Sparkline telemetry={telemetry}/> : <IdleRadar/>}
              <div className="hx-telemetry mono">
                <span>snapshots retained: {telemetry.length}/60</span>
                <span>window: {latest?.windowSeconds ?? '—'}s</span>
                <span>cumulative: {latest?.cumulativeTotalSyscalls ?? verdict?.totalSyscalls ?? 0}</span>
              </div>
              {topSyscalls.length > 0 && (
                <div className="hx-top">
                  <span className="hx-section-label">Top syscalls · latest window</span>
                  <ol className="hx-top-list">
                    {topSyscalls.map((entry, rank) => (
                      <motion.li layout key={entry.name} transition={{ type: 'spring', stiffness: 420, damping: 34 }} className="hx-top-row">
                        <span className="hx-top-rank mono">{String(rank + 1).padStart(2, '0')}</span>
                        <code className="hx-top-name">{entry.name}</code>
                        <span className="hx-top-bar" aria-hidden="true"><motion.span animate={{ width: `${maxTop ? (entry.count / maxTop) * 100 : 0}%` }} transition={{ type: 'spring', stiffness: 240, damping: 30 }}/></span>
                        <span className="hx-top-count mono">{entry.count}</span>
                      </motion.li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
            <div className="hx-right">
              <VerdictGauge verdict={verdict}/>
              {verdict ? (
                <div className={`hx-verdict ${verdictTone[verdict.verdict] || 'hx-uncertain'}`} aria-live="polite">
                  <div className="hx-verdict-head"><strong>{verdict.verdict}</strong><span className="mono hx-model">{shipped ? `model ${verdict.modelVersion}` : 'telemetry only'}</span></div>
                  <p className="hx-reason">{verdict.reason}</p>
                  <div className="hx-meta mono">
                    {verdict.infectedProbability != null && <span>p(infected) {Number(verdict.infectedProbability).toFixed(3)}</span>}
                    {verdict.thresholdUsed != null && <span>threshold {Number(verdict.thresholdUsed).toFixed(3)}</span>}
                    <span>{verdict.totalSyscalls} syscalls</span>
                    <span title={verdict.timestamp}>{relativeTime(verdict.timestamp)}</span>
                  </div>
                  {Array.isArray(verdict.uncertaintyChecksFired) && verdict.uncertaintyChecksFired.length > 0 && (
                    <div className="hx-checks">Checks: {verdict.uncertaintyChecksFired.map((check) => <code key={check}>{check}</code>)}</div>
                  )}
                </div>
              ) : (
                <p className="quiet-copy">No verdict recorded yet. Heimdall is running in <strong>telemetry-only</strong> mode: the retrained model did not clear the ship gate, so no probabilities are produced.</p>
              )}
            </div>
          </div>
          <p className="log-footnote">EXPERIMENTAL / ADVISORY — Heimdall output is telemetry and advisory information only, never a control signal. INFECTED is a statistical resemblance signal, not a malware detection. An INFECTED verdict does not stop, block, or quarantine anything.{mocked ? ' Demonstration payload — DEMO DATA.' : ''}</p>
        </>
      )}
    </section>
  );
}
