import React from 'react';
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion';
import { compact, relativeTime, shortSha } from '../lib/format';
import { mocked } from '../lib/mode';
import { useReveal } from '../hooks/useReveal';
import { useSpotlight } from '../hooks/useSpotlight';
import { EmptyState, LoadingLines, ErrorState } from './EmptyState';

const statuses = ['PENDING', 'BUILDING', 'SCANNING', 'STARTING', 'RUNNING', 'BLOCKED', 'FAILED', 'STOPPED'];
const AVATAR_GRADIENTS = [['#46CCFF', '#2FE092'], ['#8B5CF6', '#46CCFF'], ['#F0B952', '#EE8A45'], ['#2FE092', '#0EA5E9'], ['#F0515B', '#8B5CF6']];
function avatarStyle(name) {
  const key = String(name || 'app');
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
  const [a, b] = AVATAR_GRADIENTS[hash % AVATAR_GRADIENTS.length];
  return { background: `linear-gradient(140deg, ${a}, ${b})` };
}

export default function History({ deployments, selectedId, loading, error, onSelect, onRetry }) {
  const { ref, visible } = useReveal();
  const spotlight = useSpotlight();
  const reducedMotion = useReducedMotion();
  const counts = statuses.reduce((acc, status) => ({ ...acc, [status]: deployments.filter((d) => d.status === status).length }), {});
  return (
    <section className={`panel panel-tilt history-panel realm-nyx reveal ${visible ? 'is-visible' : ''}`} data-realm="nyx" ref={(el) => { ref.current = el; spotlight.ref.current = el; }} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave}>
      <span className="realm-beam" aria-hidden="true"/>
      <div className="history-top">
        <div><div className="eyebrow">Deployment chronicle <span className="heading-index">05</span></div><h2>Recent deployments{mocked && <span className="demo-badge history-demo">DEMO DATA</span>}</h2></div>
        <span className="history-window">Latest 20</span>
      </div>
      <div className="summary-strip" aria-label="Deployment counts by status">
        {statuses.filter((status) => counts[status] > 0).map((status) => <span className={`summary-item status-${status.toLowerCase()}`} key={status}><i className="status-dot history-dot"/><span>{status.toLowerCase()}</span><b className="mono">{counts[status]}</b></span>)}
        {!deployments.length && <span className="summary-empty">No deployment counts yet</span>}
      </div>
      {error ? (
        <ErrorState title="History unavailable" body={error} action={<button className="button secondary" onClick={onRetry}>Retry</button>}/>
      ) : loading && !deployments.length ? (
        <LoadingLines label="Loading recent deployments"/>
      ) : !deployments.length ? (
        <>
          <EmptyState/>
          <div className="history-ghost" aria-hidden="true">
            {[0, 1, 2].map((row) => <div className="ghost-row" key={row}><span className="ghost-cell w-20"/><span className="ghost-cell w-32"/><span className="ghost-cell w-16"/><span className="ghost-cell w-40"/></div>)}
          </div>
        </>
      ) : (
        <div className="history-table-wrap">
          <table>
            <thead><tr><th>Status</th><th>Application</th><th>Environment</th><th>Repository</th><th>Commit</th><th>Age</th></tr></thead>
            <tbody>
              <AnimatePresence initial={false}>
                {deployments.map((item) => {
                  const selected = selectedId === item.id;
                  const status = (item.status || 'pending').toLowerCase();
                  return (
                    <motion.tr
                      layout={!reducedMotion}
                      key={item.id}
                      className={selected ? 'selected' : ''}
                      onClick={() => onSelect(item.id)}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(item.id); } }}
                      tabIndex={0}
                      aria-selected={selected}
                      initial={reducedMotion ? false : { opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      transition={{ type: 'spring', stiffness: 320, damping: 32 }}
                    >
                      <td data-label="Status">
                        <span className={`history-status status-${status}`}>
                          {selected && <motion.span layoutId="history-selected" className="history-pill-glow" aria-hidden="true"/>}
                          <i className="status-dot history-dot"/>{item.status || 'UNKNOWN'}
                        </span>
                      </td>
                      <td data-label="Application" className="history-app"><span className="history-app-cell"><span className="history-avatar" style={avatarStyle(item.appName)}>{String(item.appName || 'U').slice(0, 1).toUpperCase()}</span>{item.appName || 'Unnamed app'}</span></td>
                      <td data-label="Environment"><span className="environment-tag" data-env={item.environment || 'development'}>{item.environment || '—'}</span></td>
                      <td data-label="Repository" className="mono history-repo" title={item.repoUrl}>{compact(item.repoUrl, 42)}</td>
                      <td data-label="Commit" className="mono">{shortSha(item.commitSha)}</td>
                      <td data-label="Age" title={item.createdAt ? new Date(item.createdAt).toLocaleString() : ''}>{relativeTime(item.createdAt)}</td>
                    </motion.tr>
                  );
                })}
              </AnimatePresence>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
