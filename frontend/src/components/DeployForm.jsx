import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { appError, healthPathError, portError, repoError, repoName, repoOwnerRepo } from '../lib/validate';
import { Icon } from './Icons';
import { YggdrasilEmblem } from './Emblems';
import { useReveal } from '../hooks/useReveal';
import { useSpotlight } from '../hooks/useSpotlight';

const emptyEnv = () => [{ key: '', value: '' }];

export default function DeployForm({ onDeploy, loading, error, onClearError, initialValues }) {
  const [repoUrl, setRepoUrl] = useState(initialValues?.repoUrl || '');
  const [branch, setBranch] = useState(initialValues?.branch || 'main');
  const [appName, setAppName] = useState(initialValues?.appName || '');
  const [nameEdited, setNameEdited] = useState(Boolean(initialValues?.appName));
  const [environment, setEnvironment] = useState(initialValues?.environment || 'development');
  const [requestedBy, setRequestedBy] = useState('console');
  const [healthPath, setHealthPath] = useState('');
  const [containerPort, setContainerPort] = useState('');
  const [envVars, setEnvVars] = useState(emptyEnv);
  const [useSecrets, setUseSecrets] = useState(false);
  const [touched, setTouched] = useState(false);
  const [shake, setShake] = useState(0);
  const { ref: revealRef, visible } = useReveal();
  const spotlight = useSpotlight();
  const reducedMotion = useReducedMotion();
  const submitRef = useRef(null);

  useEffect(() => {
    if (!initialValues) return;
    setRepoUrl(initialValues.repoUrl || ''); setBranch(initialValues.branch || 'main'); setAppName(initialValues.appName || '');
    setNameEdited(Boolean(initialValues.appName)); setEnvironment(initialValues.environment || 'development'); setTouched(false);
  }, [initialValues]);

  const repoValidation = repoError(repoUrl);
  const nameValidation = appError(appName);
  const healthValidation = healthPathError(healthPath);
  const portValidation = portError(containerPort);
  const repoMessage = (touched || repoUrl) ? repoValidation : '';
  const nameMessage = (touched || appName) ? nameValidation : '';
  const healthMessage = healthPath ? healthValidation : '';
  const portMessage = containerPort ? portValidation : '';
  const canSubmit = !loading && !repoValidation && !nameValidation && !healthValidation && !portValidation;
  const repoChip = repoOwnerRepo(repoUrl);

  const changeRepo = (value) => { setRepoUrl(value); if (!nameEdited) setAppName(repoName(value)); onClearError(); };
  const setEnv = (index, key, value) => setEnvVars((rows) => rows.map((row, i) => i === index ? { ...row, [key]: value } : row));

  const submit = (event) => {
    event.preventDefault(); setTouched(true);
    if (!canSubmit) { setShake((count) => count + 1); return; }
    const filtered = Object.fromEntries(envVars.filter((row) => row.key.trim()).map((row) => [row.key.trim(), row.value]));
    const payload = { repoUrl: repoUrl.trim(), branch: branch.trim() || 'main', appName, environment, requestedBy: requestedBy.trim() || 'console', envVars: filtered, useSecrets };
    const path = healthPath.trim();
    if (path) payload.healthPath = path;
    const port = containerPort.trim();
    if (port) payload.containerPort = Number(port);
    onDeploy(payload);
  };

  // Magnetic hover: the button leans toward the pointer without layout thrash.
  const onMagnetMove = (event) => {
    if (reducedMotion || event.pointerType === 'touch' || !submitRef.current) return;
    const rect = submitRef.current.getBoundingClientRect();
    const dx = (event.clientX - (rect.left + rect.width / 2)) / rect.width;
    const dy = (event.clientY - (rect.top + rect.height / 2)) / rect.height;
    submitRef.current.style.transform = `translate(${dx * 7}px, ${dy * 5}px)`;
  };
  const onMagnetLeave = () => { if (submitRef.current) submitRef.current.style.transform = ''; };

  return <section ref={(el) => { revealRef.current = el; spotlight.ref.current = el; }} onPointerMove={spotlight.onPointerMove} onPointerLeave={spotlight.onPointerLeave} className={`panel panel-tilt deploy-panel realm-core reveal ${visible ? 'is-visible' : ''}`} data-realm="core" aria-labelledby="deploy-title">
    <span className="realm-beam" aria-hidden="true"/>
    <div className="panel-heading"><div><div className="eyebrow">Yggdrasil Core <span className="heading-index">01</span></div><h1 id="deploy-title">Deploy from repository</h1><div className="realm-tagline">Name the vessel — Atlas will judge it</div></div><span className="panel-mark"><YggdrasilEmblem size={26}/></span></div>
    <hr className="section-divider" role="presentation"/>
    <p className="panel-intro">Submit a source repository. Nexus builds and security-scans the image before it can run.</p>
    <form onSubmit={submit} noValidate>
      <div className="float-field">
        <input id="repo-url" className="mono-input float-input" value={repoUrl} onChange={(e) => changeRepo(e.target.value)} onBlur={() => setTouched(true)} placeholder=" " autoComplete="url" inputMode="url" aria-invalid={Boolean(repoMessage)} aria-describedby={repoMessage ? 'repo-error' : 'repo-hint'} spellCheck={false}/>
        <label className="float-label" htmlFor="repo-url">Repository URL<span className="required-mark">Required</span></label>
        <span className="float-hint" id="repo-hint">https://github.com/owner/repository</span>
      </div>
      {repoMessage && <p className="field-error" id="repo-error">{repoMessage}</p>}
      <AnimatePresence>
        {repoChip && !repoMessage && (
          <motion.div
            key={`${repoChip.owner}/${repoChip.repo}`}
            className="repo-chip mono"
            initial={{ opacity: 0, y: 8, scale: 0.92 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.96, transition: { duration: 0.16 } }}
            transition={{ type: 'spring', stiffness: 480, damping: 30 }}
          >
            <span className="repo-chip-owner">{repoChip.owner}</span>
            <span className="repo-chip-slash">/</span>
            <span className="repo-chip-repo">{repoChip.repo}</span>
            <span className="repo-chip-badge">src</span>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="form-grid two-up">
        <div className="float-field float-compact">
          <input id="branch" className="float-input" value={branch} onChange={(e) => setBranch(e.target.value)} placeholder=" " autoComplete="off" spellCheck={false}/>
          <label className="float-label" htmlFor="branch">Branch</label>
        </div>
        <div className="float-field float-compact">
          <input id="app-name" className="float-input" value={appName} onChange={(e) => { setAppName(e.target.value); setNameEdited(true); }} onBlur={() => setTouched(true)} placeholder=" " aria-invalid={Boolean(nameMessage)} aria-describedby={nameMessage ? 'name-error' : undefined} autoComplete="off" spellCheck={false}/>
          <label className="float-label" htmlFor="app-name">Application name</label>
        </div>
      </div>
      {nameMessage && <p className="field-error" id="name-error">{nameMessage}</p>}

      <div className="float-field float-compact float-health">
        <input id="health-path" className="mono-input float-input" value={healthPath} onChange={(e) => setHealthPath(e.target.value)} placeholder=" " aria-invalid={Boolean(healthValidation)} aria-describedby={healthValidation ? 'health-error' : 'health-hint'} autoComplete="off" spellCheck={false}/>
        <label className="float-label" htmlFor="health-path">Health path <span className="optional-mark">Optional</span></label>
        <span className="float-hint" id="health-hint">Leave empty to pass when the container port accepts connections — or set a path like /healthz to require HTTP 2xx</span>
      </div>
      {healthMessage && <p className="field-error" id="health-error">{healthMessage}</p>}

      <div className="float-field float-compact float-port">
        <input id="container-port" className="mono-input float-input" inputMode="numeric" value={containerPort} onChange={(e) => setContainerPort(e.target.value)} placeholder=" " aria-invalid={Boolean(portValidation)} aria-describedby={portValidation ? 'port-error' : 'port-hint'} autoComplete="off" spellCheck={false}/>
        <label className="float-label" htmlFor="container-port">Container port <span className="optional-mark">Optional</span></label>
        <span className="float-hint" id="port-hint">Port your app listens on inside the container — defaults to 3000</span>
      </div>
      {portMessage && <p className="field-error" id="port-error">{portMessage}</p>}

      <fieldset className="segmented-field"><legend className="field-label">Environment</legend><div className="segmented-control" role="group" aria-label="Deployment environment">{['development', 'staging', 'production'].map((item) => <button type="button" key={item} className={environment === item ? 'selected' : ''} aria-pressed={environment === item} onClick={() => setEnvironment(item)}>{environment === item && <motion.span layoutId="environment-pill" className="segmented-pill" transition={{ type: 'spring', stiffness: 480, damping: 38 }} aria-hidden="true"/>}<span className="segmented-pill-label">{item}</span></button>)}</div></fieldset>
      <div className="form-grid two-up compact-gap"><div><label className="field-label" htmlFor="requested-by">Requested by</label><input id="requested-by" value={requestedBy} onChange={(e) => setRequestedBy(e.target.value)} /></div><div className="secret-toggle-row"><div><span className="field-label">Atlas secrets</span><span className="field-hint">Use secrets stored in Atlas</span></div><button type="button" role="switch" aria-checked={useSecrets} className={`switch ${useSecrets ? 'on' : ''}`} onClick={() => setUseSecrets((value) => !value)} aria-label="Use secrets stored in Atlas"><span /></button></div></div>
      <div className="env-heading"><div><span className="field-label">Environment variables</span><span className="field-hint">Not for secrets</span></div><button type="button" className="text-button" onClick={() => setEnvVars((rows) => [...rows, { key: '', value: '' }])}><Icon name="plus" size={14}/> Add row</button></div>
      <div className="env-list">{envVars.map((row, index) => <div className="env-row" key={index}><input aria-label={`Variable ${index + 1} key`} value={row.key} onChange={(e) => setEnv(index, 'key', e.target.value)} placeholder="KEY" autoComplete="off"/><span className="env-equals">=</span><input aria-label={`Variable ${index + 1} value`} value={row.value} onChange={(e) => setEnv(index, 'value', e.target.value)} placeholder="value" autoComplete="off"/><button type="button" className="remove-row" aria-label="Remove variable" disabled={envVars.length === 1} onClick={() => setEnvVars((rows) => rows.filter((_, i) => i !== index))}>×</button></div>)}</div>
      {error && <div className="form-error" role="alert">{error}</div>}
      <div className="deploy-submit">
        <motion.div
          key={shake}
          animate={shake ? { x: [0, -9, 9, -6, 6, 0] } : { x: 0 }}
          transition={{ duration: 0.38 }}
          className="submit-magnet"
          onPointerMove={onMagnetMove}
          onPointerLeave={onMagnetLeave}
        >
          <button ref={submitRef} className={`button primary deploy-button ${loading ? 'is-loading' : ''}`} type="submit" disabled={loading} aria-disabled={!canSubmit} aria-busy={loading}>
            <span className="submit-face" aria-hidden={loading}>
              <Icon name="shield" size={16}/> Deploy
            </span>
            <span className="submit-ring" aria-hidden={!loading}>
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" aria-hidden="true">
                <circle className="ring-track" cx="12" cy="12" r="9.2" stroke="rgba(7, 18, 12, .32)" strokeWidth="2.4"/>
                <circle className="ring-arc" cx="12" cy="12" r="9.2" stroke="#07120C" strokeWidth="2.4" strokeLinecap="round" strokeDasharray="20 38"/>
              </svg>
            </span>
          </button>
        </motion.div>
        <span className="submit-note">Atlas scan required before start</span>
      </div>
    </form>
  </section>;
}
