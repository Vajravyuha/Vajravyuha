import React, { useEffect, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import { useReveal } from '../hooks/useReveal';
import { AtlasEmblem } from './Emblems';

const SEVERITIES = [
  { key: 'criticalCount', label: 'Critical', token: 'critical' },
  { key: 'highCount', label: 'High', token: 'high' },
  { key: 'mediumCount', label: 'Medium', token: 'medium' },
  { key: 'lowCount', label: 'Low', token: 'low' },
];

function useCount(target, active) {
  const [value, setValue] = useState(0);
  const reducedMotion = useReducedMotion();
  useEffect(() => {
    if (!active || target == null) { setValue(0); return undefined; }
    if (reducedMotion) { setValue(target); return undefined; }
    const start = performance.now();
    const frame = (now) => { const p = Math.min(1, (now - start) / 650); setValue(Math.round(target * (1 - (1 - p) ** 3))); if (p < 1) requestAnimationFrame(frame); };
    const id = requestAnimationFrame(frame); return () => cancelAnimationFrame(id);
  }, [target, active, reducedMotion]);
  return value;
}

function SectionHeading({ label, index }) { return <div className="section-heading"><span className="eyebrow">{label}</span><span className="heading-index">{index}</span></div>; }

function SeverityCell({ token, count, blocked, pulseKey }) {
  const shown = useCount(count, true);
  return (
    <div className={`atlas-severity atlas-${token}`}>
      <motion.span
        key={pulseKey}
        className="atlas-severity-count"
        animate={blocked && count > 0 && pulseKey ? { scale: [1, 1.42, 1] } : undefined}
        transition={{ duration: 0.62, ease: 'easeOut' }}
      >
        {count == null ? '—' : shown}
      </motion.span>
      <span className="atlas-severity-label">{token}</span>
    </div>
  );
}

// Atlas gate panel: verdict, count-up severities, a stacked severity bar that
// grows with a spring, and the capped findings table Atlas returns. All Atlas
// data is displayed as reported — nothing is fabricated client-side.
export default function AtlasPanel({ deployment }) {
  const { ref, visible } = useReveal();
  const counts = SEVERITIES.map(({ key }) => deployment[key]);
  const present = counts.some((n) => n != null);
  const total = counts.reduce((sum, n) => sum + (Number(n) || 0), 0);
  const blocked = deployment.status === 'BLOCKED' || Number(deployment.criticalCount) > 0;
  const findings = Array.isArray(deployment.findings) ? deployment.findings : null;
  const reducedMotion = useReducedMotion();
  const [pulseKey] = useState(() => (blocked ? Date.now() : 0));

  if (!present) {
    return (
      <section className="subsection atlas-pending realm-atlas" data-realm="atlas" ref={ref}>
        <SectionHeading label="Atlas — the Load-Bearer" index="03"/>
        <p className="quiet-copy">Scan results will appear when Atlas completes its review. The gate holds until then.</p>
      </section>
    );
  }

  return (
    <section className="subsection atlas-panel realm-atlas" data-realm="atlas" ref={ref}>
      <SectionHeading label="Atlas — the Load-Bearer" index="03"/>
      <div className="realm-tagline atlas-tagline">The gate that holds the sky</div>

      <div className={`atlas-verdict ${blocked ? 'atlas-verdict-blocked' : 'atlas-verdict-passed'}`} role="status" aria-live="polite">
        <AtlasEmblem className="atlas-plate" size={96}/>
        <svg className="atlas-verdict-shield" viewBox="0 0 48 48" width="46" height="46" fill="none" aria-hidden="true">
          <motion.path
            d="M24 4 40 11v12c0 10.4-6.4 17.6-16 22-9.6-4.4-16-11.6-16-22V11L24 4Z"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinejoin="round"
            initial={reducedMotion ? false : { pathLength: 0, opacity: 0.25 }}
            animate={{ pathLength: 1, opacity: 1 }}
            transition={{ type: 'spring', stiffness: 130, damping: 22 }}
          />
          {blocked
            ? <motion.path d="M19.5 15.5 24.2 21l-3.4 4.6 3.8 4.9" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" initial={reducedMotion ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.3, duration: 0.4 }}/>
            : <motion.path d="M17 24.2l5.2 5L31.5 19" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" initial={reducedMotion ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ delay: 0.28, duration: 0.4 }}/>}
        </svg>
        <div className="atlas-verdict-copy">
          <strong>{blocked ? 'BLOCKED — scan gate held' : 'PASSED — no critical findings'}</strong>
          <span>{blocked ? `${Number(deployment.criticalCount) || 0} critical finding${Number(deployment.criticalCount) === 1 ? '' : 's'}. No container was started.` : 'The image passed the deployment gate.'}</span>
        </div>
      </div>

      <div className="atlas-severity-row" aria-label="Findings by severity">
        {SEVERITIES.map(({ token }, index) => (
          <SeverityCell key={token} token={token} count={counts[index] == null ? null : Number(counts[index])} blocked={blocked} pulseKey={pulseKey}/>
        ))}
      </div>

      <div className="atlas-bar" role="img" aria-label={`Severity distribution across ${total} finding${total === 1 ? '' : 's'}`}>
        {SEVERITIES.map(({ token }, index) => {
          const value = Number(counts[index]) || 0;
          const widthPct = total > 0 ? (value / total) * 100 : 0;
          return (
            <motion.div
              key={token}
              className={`atlas-bar-segment atlas-seg-${token}`}
              initial={reducedMotion ? false : { flexGrow: 0.0001, opacity: 0.3 }}
              animate={{ flexGrow: visible ? Math.max(widthPct, 0.0001) : 0.0001, opacity: visible ? 1 : 0.3 }}
              transition={{ type: 'spring', stiffness: 120, damping: 22, delay: 0.12 + index * 0.08 }}
              style={{ flexBasis: 0 }}
            />
          );
        })}
        {total === 0 && <div className="atlas-bar-empty">0 findings</div>}
      </div>
      <div className="atlas-bar-legend" aria-hidden="true">
        {SEVERITIES.map(({ token }) => <span key={token}><i className={`atlas-legend-dot atlas-seg-${token}`}/>{token}</span>)}
      </div>

      {findings && findings.length > 0 && (
        <div className="atlas-findings">
          <span className="atlas-findings-label">Findings <em>top {findings.length} · most severe first</em></span>
          <div className="atlas-findings-scroll">
            <table className="atlas-table">
              <thead><tr><th>ID</th><th>Package</th><th>Severity</th><th>Fixed in</th></tr></thead>
              <tbody>
                {findings.map((finding, index) => (
                  <motion.tr
                    key={`${finding.id || finding.package}-${index}`}
                    initial={reducedMotion ? false : { opacity: 0, y: 10 }}
                    animate={{ opacity: visible ? 1 : 0, y: visible ? 0 : 10 }}
                    transition={{ delay: 0.15 + index * 0.05, duration: 0.32, ease: 'easeOut' }}
                  >
                    <td className="mono atlas-finding-id" title={finding.id}>{finding.id || '—'}</td>
                    <td className="atlas-finding-package" title={finding.package}>{finding.package || '—'}</td>
                    <td><span className={`atlas-pill atlas-pill-${String(finding.severity || 'UNKNOWN').toLowerCase()}`}>{finding.severity || 'UNKNOWN'}</span></td>
                    <td className="mono">{finding.fixedVersion || '—'}</td>
                  </motion.tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {findings && findings.length === 0 && blocked && (
        <p className="atlas-note">Atlas reported critical counts above but did not include finding detail for this build.</p>
      )}
    </section>
  );
}
