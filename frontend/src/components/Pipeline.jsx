import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { duration } from '../lib/format';
import { Icon } from './Icons';

const STAGES = ['PENDING', 'BUILDING', 'SCANNING', 'STARTING', 'RUNNING'];
const stageFor = (deployment) => {
  if (!deployment) return -1;
  const status = deployment.status;
  if (status === 'PENDING') return 0;
  if (status === 'BUILDING') return 1;
  if (status === 'SCANNING' || status === 'BLOCKED') return 2;
  if (status === 'STARTING') return 3;
  if (status === 'RUNNING') return 4;
  if (status === 'FAILED') {
    if (['CLONE_FAILED', 'NO_DOCKERFILE', 'BUILD_FAILED', 'BUILD_TIMEOUT', 'NO_BUILDPACK_MATCH'].includes(deployment.reason)) return 1;
    if (deployment.reason === 'IMAGE_NOT_FOUND') return 3;
    return 2;
  }
  if (status === 'STOPPED') return 4;
  return -1;
};

// One small particle burst, fired once when a deployment reaches RUNNING.
function ParticleBurst({ originKey }) {
  const particles = useMemo(() => Array.from({ length: 14 }, (_, index) => {
    const angle = (index / 14) * Math.PI * 2 + Math.random() * 0.4;
    const distance = 26 + Math.random() * 30;
    return { id: index, dx: Math.cos(angle) * distance, dy: Math.sin(angle) * distance, size: 2 + Math.random() * 2.4 };
  }), [originKey]);
  return (
    <div className="pipe-burst" aria-hidden="true">
      {particles.map((particle) => (
        <motion.span
          key={`${originKey}-${particle.id}`}
          className="pipe-burst-particle"
          style={{ width: particle.size, height: particle.size }}
          initial={{ x: 0, y: 0, opacity: 1 }}
          animate={{ x: particle.dx, y: particle.dy, opacity: 0 }}
          transition={{ duration: 0.9, ease: 'easeOut' }}
        />
      ))}
    </div>
  );
}

// The bridge: five nodes on an SVG path with energy flowing along it.
// Status is announced once, politely; animation is transform/opacity only.
export default function Pipeline({ deployment }) {
  const reducedMotion = useReducedMotion();
  const active = stageFor(deployment);
  const prev = useRef({ stage: active, at: Date.now() });
  const [durations, setDurations] = useState({});
  useEffect(() => {
    if (prev.current.stage !== active) {
      const elapsed = Math.max(0, Date.now() - prev.current.at);
      if (prev.current.stage >= 0) setDurations((current) => ({ ...current, [prev.current.stage]: elapsed }));
      prev.current = { stage: active, at: Date.now() };
    }
  }, [active]);

  const status = deployment.status;
  const terminal = ['BLOCKED', 'FAILED', 'STOPPED'].includes(status);
  const progress = active < 0 ? 0 : status === 'RUNNING' || status === 'STOPPED' ? 100 : (active / (STAGES.length - 1)) * 100;
  const buildStrategy = deployment.buildStrategy;

  return (
    <section className="subsection pipeline" aria-label={`Deployment pipeline, status ${status}`}>
      <div className="section-heading">
        <span className="eyebrow">Deployment pipeline <span className="heading-index">the five trials</span></span>
        <AnimatePresence>
          {buildStrategy && (
            <motion.span
              key={buildStrategy}
              className="build-strategy-chip mono"
              initial={{ opacity: 0, y: -8, scale: 0.85 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ type: 'spring', stiffness: 380, damping: 24 }}
            >
              {buildStrategy === 'dockerfile' || buildStrategy === 'Dockerfile' ? 'DOCKERFILE' : 'BUILDPACK'}
            </motion.span>
          )}
        </AnimatePresence>
      </div>

      <div className={`pipe-bridge ${status === 'RUNNING' ? 'is-running' : ''} ${status === 'BLOCKED' ? 'is-blocked' : ''} ${status === 'FAILED' ? 'is-failed' : ''}`}>
        <svg className="pipe-svg" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id="bifrost-gradient" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#FF5F6D"/>
              <stop offset=".16" stopColor="#FF9F4D"/>
              <stop offset=".32" stopColor="#FFE066"/>
              <stop offset=".47" stopColor="#3DF08B"/>
              <stop offset=".63" stopColor="#3FD6FF"/>
              <stop offset=".78" stopColor="#5B8CFF"/>
              <stop offset=".93" stopColor="#A855F7"/>
            </linearGradient>
          </defs>
          <path className="pipe-track" d="M 4 12 H 96" pathLength="100" vectorEffect="non-scaling-stroke"/>
          <path className="pipe-glowline" d="M 4 12 H 96" pathLength="100" vectorEffect="non-scaling-stroke" style={{ strokeDasharray: 100, strokeDashoffset: 100 - progress }}/>
          <path
            className="pipe-progress"
            d="M 4 12 H 96"
            pathLength="100"
            vectorEffect="non-scaling-stroke"
            style={{ strokeDasharray: 100, strokeDashoffset: 100 - progress }}
          />
          {!terminal && status !== 'RUNNING' && !reducedMotion && (
            <path className="pipe-pulse" d="M 4 12 H 96" pathLength="100" vectorEffect="non-scaling-stroke"/>
          )}
          {!terminal && status !== 'RUNNING' && <path className="pipe-energy" d="M 4 12 H 96" pathLength="100" vectorEffect="non-scaling-stroke" strokeDasharray="4 8"/>}
        </svg>
        <ol className="pipe-nodes">
          {STAGES.map((stage, index) => {
            const done = index < active || status === 'RUNNING' || (status === 'STOPPED' && index <= active);
            const current = index === active && !terminal;
            const stopped = status === 'STOPPED' && index === active;
            const blocked = status === 'BLOCKED' && index === active;
            const failed = status === 'FAILED' && index === active;
            const notReached = (terminal && index > active);
            return (
              <li key={stage} className={`pipe-step ${done ? 'done' : ''} ${current ? 'current' : ''} ${stopped ? 'stopped' : ''} ${blocked ? 'blocked' : ''} ${failed ? 'failed' : ''} ${notReached ? 'not-reached' : ''}`} aria-current={current ? 'step' : undefined}>
                <div className="pipe-node-wrap">
                  {current && <span className="pipe-node-ring" aria-hidden="true"/>}
                  {blocked && <span className="pipe-node-ring ring-blocked" aria-hidden="true"/>}
                  <div className="pipe-node">
                    <AnimatePresence mode="wait" initial={false}>
                      {done && !stopped ? (
                        <motion.span key="check" initial={{ scale: 0.4, opacity: 0, rotate: -30 }} animate={{ scale: 1, opacity: 1, rotate: 0 }} exit={{ scale: 0.4, opacity: 0 }} transition={{ type: 'spring', stiffness: 520, damping: 26 }} className="pipe-node-glyph">
                          <Icon name="check" size={15}/>
                        </motion.span>
                      ) : blocked ? (
                        <motion.span key="blocked" initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ opacity: 0 }} transition={{ type: 'spring', stiffness: 420, damping: 20 }} className="pipe-node-glyph">
                          <Icon name="broken-shield" size={15}/>
                        </motion.span>
                      ) : failed ? (
                        <motion.span key="failed" className="pipe-node-glyph pipe-crack">
                          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" aria-hidden="true">
                            <motion.path d="M7 4 10.4 9 7.8 13.4 11.6 20" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.45, ease: 'easeOut' }}/>
                          </svg>
                        </motion.span>
                      ) : stopped ? (
                        <motion.span key="stopped" initial={{ scale: 0.4, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} className="pipe-node-glyph">
                          <Icon name="stop" size={13}/>
                        </motion.span>
                      ) : (
                        <motion.span key="number" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, scale: 0.5 }} className="pipe-node-number">
                          {String(index + 1).padStart(2, '0')}
                        </motion.span>
                      )}
                    </AnimatePresence>
                  </div>
                  {status === 'RUNNING' && index === STAGES.length - 1 && <ParticleBurst originKey={deployment.id || 'running'}/>}
                </div>
                <div className="pipe-label">
                  <span className="pipe-name">{stage}</span>
                  <span className="pipe-sub">{current ? status.toLowerCase() : done && !stopped ? 'complete' : stopped ? 'stopped' : blocked ? 'blocked' : failed ? 'failed' : ''}</span>
                  <span className="pipe-time mono">{durations[index] != null ? duration(durations[index]) : current ? 'active' : ''}</span>
                </div>
              </li>
            );
          })}
        </ol>
      </div>

      {status === 'RUNNING' && <div className="pipe-sweep" aria-hidden="true"><span/></div>}
      {status === 'BLOCKED' && <p className="pipe-note danger-text">Blocked at scan. No container was started.</p>}
      {status === 'FAILED' && <p className="pipe-note danger-text">Stopped at {deployment.reason === 'IMAGE_NOT_FOUND' || deployment?.reason === 'NOT_LISTENING' || deployment?.reason === 'APP_EXITED' || deployment?.reason === 'HEALTH_CHECK_FAILED' ? 'start' : ['CLONE_FAILED', 'NO_DOCKERFILE', 'BUILD_FAILED', 'BUILD_TIMEOUT', 'NO_BUILDPACK_MATCH'].includes(deployment.reason) ? 'build' : 'scan'}. {deployment.reason || 'Deployment failed'}.</p>}
      {status === 'STOPPED' && <p className="pipe-note">Deployment stopped by request.</p>}
    </section>
  );
}
