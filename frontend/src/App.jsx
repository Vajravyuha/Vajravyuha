import React, { useCallback, useEffect, useRef, useState } from 'react';
import { LayoutGroup } from 'framer-motion';
import { coreClient } from './api/coreClient';
import { mockApi } from './api/mock';
import { mocked } from './lib/mode';
import DemoPanel from './components/DemoPanel';
import { publishToast } from './lib/toastBus';
import BackdropCanvas from './components/BackdropCanvas';
import BootSequence from './components/BootSequence';
import DeployForm from './components/DeployForm';
import HealthChip from './components/HealthChip';
import History from './components/History';
import LiveDeployment from './components/LiveDeployment';
import Toasts from './components/Toasts';
import { Icon } from './components/Icons';
import { YggdrasilEmblem } from './components/Emblems';
import RuneMarquee from './components/RuneMarquee';
import { useHealth } from './hooks/useHealth';
import { usePolling } from './hooks/usePolling';

const api = mocked ? mockApi : coreClient;
const terminal = new Set(['BLOCKED', 'FAILED', 'STOPPED']);
const ongoing = new Set(['PENDING', 'BUILDING', 'SCANNING', 'STARTING']);
function readSelection() { try { return localStorage.getItem('nexus.selectedDeployment') || ''; } catch { return ''; } }
function saveSelection(id) { try { if (id) localStorage.setItem('nexus.selectedDeployment', id); else localStorage.removeItem('nexus.selectedDeployment'); } catch { /* Storage can be disabled. */ } }

export default function App() {
  const health = useHealth();
  const [deployments, setDeployments] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [selectedId, setSelectedId] = useState(readSelection);
  const [deployment, setDeployment] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [deployLoading, setDeployLoading] = useState(false);
  const [formError, setFormError] = useState('');
  const [stopLoading, setStopLoading] = useState(false);
  const [initialValues, setInitialValues] = useState(null);
  const [heimdallStatus, setHeimdallStatus] = useState(null); // null | 'up' | 'down'
  const previousStatus = useRef('');
  const historyController = useRef(null);
  const lastAnnounced = useRef('');

  const refreshHistory = useCallback(async (signal) => {
    setHistoryLoading(true);
    try {
      const result = await api.listDeployments(signal);
      const list = Array.isArray(result) ? result : [];
      setDeployments(list); setHistoryError('');
      if (list.length && (!selectedId || !list.some((item) => item.id === selectedId))) { setSelectedId(list[0].id); saveSelection(list[0].id); }
      if (!list.length && selectedId) { setSelectedId(''); saveSelection(''); }
    } catch (error) {
      if (error.name !== 'AbortError') setHistoryError(error.message);
    } finally { setHistoryLoading(false); }
  }, [selectedId]);
  useEffect(() => { const controller = new AbortController(); refreshHistory(controller.signal); return () => { controller.abort(); historyController.current?.abort(); }; }, [refreshHistory]);
  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'hidden') return;
      controller.abort();
      const next = new AbortController(); historyController.current = next;
      refreshHistory(next.signal);
    }, 15000);
    historyController.current = controller;
    return () => { window.clearInterval(timer); controller.abort(); historyController.current?.abort(); };
  }, [refreshHistory]);

  useEffect(() => {
    saveSelection(selectedId);
    if (!selectedId) { setDeployment(null); setDetailError(''); setDetailLoading(false); previousStatus.current = ''; setHeimdallStatus(null); lastAnnounced.current = ''; return undefined; }
    setDeployment(null); setDetailLoading(true); setDetailError(''); previousStatus.current = ''; setHeimdallStatus(null); lastAnnounced.current = '';
    const controller = new AbortController();
    api.getDeployment(selectedId, controller.signal).then((next) => { setDeployment(next); setDetailError(''); previousStatus.current = next.status; }).catch((error) => { if (error.name !== 'AbortError') setDetailError(error.message); }).finally(() => setDetailLoading(false));
    return () => controller.abort();
  }, [selectedId]);

  const announceStatus = useCallback((nextStatus, when) => {
  if (!nextStatus || when === '') return;
  const tone = nextStatus === 'RUNNING' ? 'success' : nextStatus === 'BLOCKED' || nextStatus === 'FAILED' ? 'danger' : 'info';
  publishToast({ title: `Deployment ${nextStatus.toLowerCase()}`, body: deployment?.appName ? `${deployment.appName} · ${nextStatus}` : nextStatus, tone });
}, [deployment?.appName]);

  const pollingInterval = deployment && ongoing.has(deployment.status) ? 2000 : deployment?.status === 'RUNNING' ? 5000 : 0;
  const pollDetail = useCallback(async (signal) => {
    if (!selectedId) return;
    try {
      const next = await api.getDeployment(selectedId, signal);
      setDeployment(next);
      setDetailError('');
      if (previousStatus.current && previousStatus.current !== next.status) announceStatus(next.status, previousStatus.current);
      if (terminal.has(next.status) && previousStatus.current !== next.status) refreshHistory();
      previousStatus.current = next.status;
    } catch (error) { if (error.name !== 'AbortError') setDetailError(error.message); }
  }, [selectedId, refreshHistory, announceStatus]);
  usePolling(pollDetail, pollingInterval, Boolean(selectedId), [selectedId, pollingInterval, pollDetail]);

  const deploy = async (payload) => {
    setDeployLoading(true); setFormError('');
    try {
      const result = await api.createDeployment(payload);
      if (!result?.id) throw new Error('Core accepted the request but did not return a deployment ID.');
      setSelectedId(result.id); saveSelection(result.id); setInitialValues(null); refreshHistory();
      publishToast({ title: 'Deployment queued', body: payload.appName ? `${payload.appName} · ${payload.environment}` : 'Request accepted by Core', tone: 'success' });
    } catch (error) { setFormError(error.message); }
    finally { setDeployLoading(false); }
  };
  const stop = async (id) => {
    setStopLoading(true);
    try { await api.stopDeployment(id); publishToast({ title: 'Stop requested', body: id, tone: 'warn' }); await pollDetail(new AbortController().signal); await refreshHistory(); }
    catch (error) { setDetailError(error.message); }
    finally { setStopLoading(false); }
  };
  const redeploy = (item) => {
    setInitialValues({ repoUrl: item.repoUrl || '', branch: item.branch || 'main', appName: item.appName || '', environment: item.environment || 'development' });
    setFormError('');
    document.getElementById('deploy-title')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  const select = (id) => { if (id !== selectedId) { setSelectedId(id); setDetailLoading(true); } };
  const announceRef = useRef(null);
  useEffect(() => {
    const status = deployment?.status;
    if (status && status !== lastAnnounced.current) {
      lastAnnounced.current = status;
      if (announceRef.current) announceRef.current.textContent = `Deployment ${deployment.appName || deployment.id}: ${status}`;
    }
  }, [deployment?.status, deployment?.appName, deployment?.id]);

const statusText = deployment ? `${deployment.appName || deployment.id} · ${deployment.status}` : 'No deployment selected';
  return <div className="app-shell">
    <div className="noise" aria-hidden="true" />
    <a className="skip-link" href="#deploy-title">Skip to deploy form</a>
    <BootSequence />
    <BackdropCanvas />
    <Toasts />
    {mocked && <DemoPanel />}
    <span className="sr-only" aria-live="polite" role="status" ref={announceRef} />
    <header className="topbar">
      <a className="brand" href="#top" aria-label="Nexus home"><span className="brand-emblem"><YggdrasilEmblem size={30}/></span><span className="brand-lockup"><span className="brand-word">NEXUS</span><span className="brand-sub">Yggdrasil Protocol</span></span></a>
      <div className="topbar-context"><span className="topbar-environment"><span className="context-dot"/>Self-hosted</span><span className="clearance">CLEARANCE // OPERATOR</span>{mocked && <span className="demo-badge" title="Every value on this screen is simulated by the demo backend">DEMO DATA</span>}</div>
      <div className="health-group"><HealthChip name="CORE" state={health.core} checkedAt={health.checkedAt} error={health.error}/><HealthChip name="ATLAS" state={health.atlas} checkedAt={health.checkedAt}/><HealthChip name="HEIMDALL" state={heimdallStatus === 'up' ? true : heimdallStatus === 'down' ? false : null} checkedAt={deployment ? health.checkedAt : null} error={heimdallStatus === 'down' ? 'advisory feed unavailable' : ''}/></div>
    </header>
    <RuneMarquee />
    <main id="top" className="main-content">
      <div className="page-kicker"><span className="kicker-dot" aria-hidden="true"/><span>Yggdrasil Protocol</span><hr className="kicker-rule"/><span>Deployment Control Plane</span><span className="kicker-rune" aria-hidden="true">ᛝ</span></div>
      <LayoutGroup><div className="work-grid"><DeployForm onDeploy={deploy} loading={deployLoading} error={formError} onClearError={() => setFormError('')} initialValues={initialValues}/><LiveDeployment key={selectedId || 'empty'} deployment={deployment} loading={detailLoading} error={detailError} onStop={stop} onRedeploy={redeploy} stopLoading={stopLoading} onHeimdallStatus={setHeimdallStatus}/></div>
      <History deployments={deployments} selectedId={selectedId} loading={historyLoading} error={historyError} onSelect={select} onRetry={() => refreshHistory()}/>
      </LayoutGroup>
    </main>
    <footer className="footer"><span><YggdrasilEmblem size={13}/> Nexus <span className="footer-separator">᛫</span> Deploys pass through Atlas <span className="footer-rune" aria-hidden="true">ᛝ</span></span><span className="footer-live" aria-live="polite"><i className={`status-dot ${deployment?.status === 'RUNNING' ? 'dot-good' : ''}`}/>{statusText}</span></footer>
  </div>;
}
