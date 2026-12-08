import React, { useCallback, useEffect, useRef, useState } from 'react';
import { coreClient } from '../api/coreClient';
import { mockApi } from '../api/mock';
import { motion } from 'framer-motion';
import { compact, exactTime, relativeTime, shortSha } from '../lib/format';
import { useReveal } from '../hooks/useReveal';
import { useSpotlight } from '../hooks/useSpotlight';
import { Icon } from './Icons';
import { EmptyRadar, ErrorState, LoadingLines } from './EmptyState';
import { HeimdallEmblem } from './Emblems';
import AtlasPanel from './AtlasPanel';
import FailurePanel from './FailurePanel';
import HeimdallPanel from './HeimdallPanel';
import Pipeline from './Pipeline';

function SectionHeading({ label, index }) { return <div className="section-heading"><span className="eyebrow">{label}</span><span className="heading-index">{index}</span></div>; }
function Facts({ deployment }) {
  const { ref, visible } = useReveal();
  const facts = [
    ['Image', deployment.image || '—', true], ['Port', deployment.port == null ? '—' : String(deployment.port), true], ['Restarts', deployment.restartCount ?? '—', true],
    ['Created', relativeTime(deployment.createdAt), false, deployment.createdAt], ['Updated', relativeTime(deployment.updatedAt), false, deployment.updatedAt],
    ...(deployment.reason ? [['Reason', deployment.reason, true]] : []),
  ];
  return <section className={`subsection reveal ${visible ? 'is-visible' : ''}`} ref={ref}><SectionHeading label="Deployment facts" index="05"/><dl className="facts-grid">{facts.map(([label, value, mono, time]) => <div className="fact" key={label}><dt>{label}</dt><dd className={mono ? 'mono' : ''} title={time ? exactTime(time) : String(value)}>{value}</dd></div>)}</dl></section>;
}
function LogViewer({ id, status }) {
  const [lines, setLines] = useState(null);
  const [error, setError] = useState('');
  const [wrap, setWrap] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const pane = useRef(null);
  const requestController = useRef(null);
  const { ref, visible } = useReveal();
  const refresh = useCallback(async (signal) => {
    const controller = signal ? null : new AbortController();
    if (controller) { requestController.current?.abort(); requestController.current = controller; }
    const requestSignal = signal || controller.signal;
    setRefreshing(true);
    try { const result = await (import.meta.env.VITE_USE_MOCK === 'true' ? mockApi.getLogs(id) : coreClient.getLogs(id, requestSignal)); setLines(result); setError(''); }
    catch (e) { if (e.name !== 'AbortError') { setError(e.message); setLines([]); } }
    finally { setRefreshing(false); }
  }, [id]);
  useEffect(() => { const controller = new AbortController(); requestController.current = controller; refresh(controller.signal); return () => { controller.abort(); requestController.current?.abort(); }; }, [refresh]);
  useEffect(() => { if (!['RUNNING', 'STARTING'].includes(status)) return undefined; const timer = setInterval(() => { if (document.visibilityState !== 'hidden') refresh(); }, 5000); return () => clearInterval(timer); }, [status, refresh]);
  useEffect(() => { if (autoScroll && pane.current) pane.current.scrollTop = pane.current.scrollHeight; }, [lines, autoScroll]);
  return <section className={`subsection log-section reveal ${visible ? 'is-visible' : ''}`} ref={ref}>
    <div className="section-heading log-heading"><span className="eyebrow">Runtime logs</span><div className="log-controls"><button type="button" className="icon-button" aria-label="Refresh logs" onClick={() => refresh()} disabled={refreshing}><Icon name="refresh" size={15}/></button><label className="check-toggle"><input type="checkbox" checked={wrap} onChange={(e) => setWrap(e.target.checked)}/> Wrap</label><label className="check-toggle"><input type="checkbox" checked={autoScroll} onChange={(e) => setAutoScroll(e.target.checked)}/> Auto-scroll</label></div></div>
    <div className={`log-pane ${wrap ? 'wrap' : ''}`} ref={pane} role="log" aria-live="polite" aria-label="Deployment logs">
      {error ? <div className="log-message error-text">{error}</div> : lines === null ? <div className="log-message">Loading logs…</div> : lines.length ? lines.map((line, index) => <div className="log-line" key={`${index}-${line}`}><span className="line-number">{String(index + 1).padStart(2, '0')}</span><span>{line}</span></div>) : <div className="log-message">No log lines are available yet.</div>}
    </div><p className="log-footnote">Secrets are never shown here.</p>
  </section>;
}
export default function LiveDeployment({ deployment, loading, error, onStop, onRedeploy, stopLoading, onHeimdallStatus }) {
  const [confirmStop, setConfirmStop] = useState(false);
  const [copied, setCopied] = useState(false);
  const spotlight = useSpotlight();
  useEffect(() => { setConfirmStop(false); setCopied(false); }, [deployment?.id]);
  const copyId = async () => { try { await navigator.clipboard.writeText(deployment.id); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { setCopied(false); } };
  useEffect(() => {
    if (!onHeimdallStatus) return undefined;
    if (loading) { onHeimdallStatus(null); return undefined; }
    if (error) { onHeimdallStatus('down'); return undefined; }
    if (!deployment) { onHeimdallStatus(null); return undefined; }
    return undefined;
  }, [loading, error, deployment, onHeimdallStatus]);
  if (loading) return <section ref={spotlight.ref} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave} className="panel panel-tilt live-panel state-panel realm-heimdall" data-realm="heimdall"><span className="realm-beam" aria-hidden="true"/><div className="eyebrow">Heimdall&rsquo;s Watch <span className="heading-index">02 · Live deployment</span></div><LoadingLines label="Loading deployment details"/></section>;
  if (error) return <section ref={spotlight.ref} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave} className="panel panel-tilt live-panel state-panel realm-heimdall" data-realm="heimdall"><span className="realm-beam" aria-hidden="true"/><div className="eyebrow">Heimdall&rsquo;s Watch <span className="heading-index">02 · Live deployment</span></div><ErrorState title="Deployment details unavailable" body={error}/></section>;
  if (!deployment) return <section ref={spotlight.ref} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave} className="panel panel-tilt live-panel state-panel realm-heimdall" data-realm="heimdall"><span className="realm-beam" aria-hidden="true"/><div className="eyebrow">Heimdall&rsquo;s Watch <span className="heading-index">02</span></div><EmptyRadar/></section>;
  const running = deployment.status === 'RUNNING';
  const stopped = deployment.status === 'STOPPED';
  const repoTitle = `${deployment.repoUrl || ''} · ${deployment.branch || ''}`;
  const proxy = (import.meta.env.VITE_PROXY_URL || 'http://localhost:3000').replace(/\/$/, '');
  const statusLower = deployment.status.toLowerCase();
  return <section className={`panel panel-tilt live-panel realm-heimdall status-${statusLower}`} data-realm="heimdall" ref={spotlight.ref} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave}>
    <motion.span layoutId="history-selected" className="live-select-strip" aria-hidden="true"/>
    <header className="deployment-header"><div className="deploy-title-row"><div className="deployment-identity"><span className="realm-beam" aria-hidden="true"/><div className="eyebrow">Heimdall&rsquo;s Watch <span className="heading-index">02 · Live deployment</span></div><div className="deployment-title"><span className="mono deployment-id">{deployment.id}</span><button className="icon-button copy-button" onClick={copyId} aria-label="Copy deployment ID" title="Copy deployment ID"><Icon name={copied ? 'check' : 'copy'} size={15}/>{copied && <span className="copy-feedback">Copied</span>}</button><span className="app-name">{deployment.appName || 'Unnamed app'}</span><span className="environment-tag" data-env={deployment.environment || 'development'}>{deployment.environment || 'development'}</span></div></div><span className={`status-label status-${statusLower}`}><i className="status-dot"/>{deployment.status}</span></div>
      <div className="deployment-meta"><span title={repoTitle} className="repo-value mono">{compact(deployment.repoUrl, 48)} <span className="meta-separator">/</span> {deployment.branch || 'main'}</span><span className="commit-value mono" title={deployment.commitSha || 'Commit unavailable'}>commit {shortSha(deployment.commitSha)}</span></div>
    </header>
    <Pipeline key={deployment.id} deployment={deployment}/>
    {deployment.status === 'FAILED' && <FailurePanel reason={deployment.reason} healthPath={deployment.healthPath}/>}
    <AtlasPanel deployment={deployment}/>
    <HeimdallPanel key={`heimdall-${deployment.id}`} deployment={deployment} onHeimdallStatus={onHeimdallStatus}/>
    <Facts deployment={deployment}/>
    <div className="action-row"><div className="action-buttons">{running && <a className="button open-button" href={proxy} target="_blank" rel="noreferrer"><Icon name="external" size={15}/> Open app</a>}{running && (confirmStop ? <><button className="button danger-button" onClick={() => onStop(deployment.id)} disabled={stopLoading}>{stopLoading ? 'Stopping…' : 'Confirm stop'}</button><button className="button secondary" onClick={() => setConfirmStop(false)}>Cancel</button></> : <button className="button secondary" onClick={() => setConfirmStop(true)}><Icon name="stop" size={14}/> Stop</button>)}{!running && !stopped && <button className="button secondary" onClick={() => onRedeploy(deployment)}><Icon name="refresh" size={14}/> Redeploy</button>}{stopped && <button className="button secondary" onClick={() => onRedeploy(deployment)}><Icon name="refresh" size={14}/> Redeploy</button>}</div><span className="action-status">{running ? 'Serving latest running deployment' : stopped ? 'Stopped' : 'Scan gate enforced'}</span></div>
    <LogViewer key={`logs-${deployment.id}`} id={deployment.id} status={deployment.status}/>
  </section>;
}
