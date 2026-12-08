import React, { useEffect, useMemo, useState } from 'react';
import { useReducedMotion } from 'framer-motion';
import { Icon } from './Icons';

// Human-readable copy for Core build/run failure reasons. Falls back to the
// raw reason code when a reason is not recognised — never invents detail.
const FAILURE_COPY = {
  NO_BUILDPACK_MATCH: { title: 'No buildpack matched', detail: 'Core could not detect a supported runtime for this repository.', hint: 'Add a Dockerfile, or use a supported buildpack language (Node, Go, Python, Java).' },
  BUILD_TIMEOUT: { title: 'Build timed out', detail: 'The image build exceeded the configured time limit.', hint: 'Slim the build context, cache dependencies, or raise the build timeout.' },
  BUILD_FAILED: { title: 'Image build failed', detail: 'The Docker/Buildpack build exited with an error.', hint: 'Read the build logs above — the failing step and stderr are shown there.' },
  CLONE_FAILED: { title: 'Repository clone failed', detail: 'Core could not clone the repository.', hint: 'Check the URL and that the repository is reachable from the build host.' },
  NO_DOCKERFILE: { title: 'No Dockerfile found', detail: 'The repository has no Dockerfile and no buildpack matched.', hint: 'Commit a Dockerfile or a supported buildpack layout.' },
  APP_EXITED: { title: 'Container exited after start', detail: 'The container process terminated moments after it was launched.', hint: 'Verify the start command, entrypoint and required environment variables.' },
  NOT_LISTENING: { title: 'Nothing is listening', detail: 'The container started but no process bound to the expected port.', hint: 'Bind your server to 0.0.0.0 and the port Nexus assigns ($PORT).' },
  HEALTH_CHECK_FAILED: { title: 'Health check never passed', detail: '<healthPath> did not return 2xx inside the startup window.', hint: 'Make the health endpoint cheap, fast and dependency-free — or leave the health path empty and Nexus will only check the port accepts connections.' },
  IMAGE_NOT_FOUND: { title: 'Built image not found', detail: 'The image produced by the build could not be resolved for start.', hint: 'Retry the deployment; if it repeats, inspect the build log for push errors.' },
};

export function failureCopy(reason) {
  if (!reason) return { title: 'Deployment failed', detail: 'Core reported a failure without a reason code.', hint: 'Inspect the logs below for the failing step.' };
  return FAILURE_COPY[reason] || { title: String(reason).replace(/_/g, ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase()), detail: `Core reported reason “${reason}”.`, hint: 'Inspect the logs below for the failing step.' };
}

// Terminal-style failure readout: types itself out once, like a tail of the
// failing stage. Full text is available to screen readers via aria-label.
export default function FailurePanel({ reason, healthPath }) {
  const reducedMotion = useReducedMotion();
  const copy = failureCopy(reason);
  const lines = useMemo(() => ([
    `$ nexus deploy --tail`,
    `reason=${reason || 'UNKNOWN'}`,
    copy.detail,
    `hint: ${copy.hint}`,
  ]), [reason, copy]);
  const fullText = lines.join('\n');
  const [shown, setShown] = useState(() => (reducedMotion ? fullText.length : 0));

  useEffect(() => {
    if (reducedMotion) { setShown(fullText.length); return undefined; }
    setShown(0);
    const perTick = Math.max(2, Math.ceil(fullText.length / 70)); // ~70 frames ≈ 1.1 s
    const timer = window.setInterval(() => {
      setShown((count) => {
        const next = count + perTick;
        if (next >= fullText.length) { window.clearInterval(timer); return fullText.length; }
        return next;
      });
    }, 16);
    return () => window.clearInterval(timer);
  }, [fullText, reducedMotion]);

  const visibleText = fullText.slice(0, shown);
  const done = shown >= fullText.length;

  return (
    <section className="subsection failure-panel" aria-labelledby="failure-panel-title">
      <div className="section-heading"><span className="eyebrow danger-eyebrow">Failure analysis</span><span className="heading-index">!</span></div>
      <div className="failure-head">
        <span className="failure-icon" aria-hidden="true"><Icon name="broken-shield" size={20}/></span>
        <div>
          <h3 id="failure-panel-title" className="failure-title">{copy.title}</h3>
          <p className="failure-detail">{reason === 'HEALTH_CHECK_FAILED' && healthPath ? copy.detail.replace('<healthPath>', healthPath) : copy.detail}</p>
        </div>
      </div>
      <div className="failure-terminal" role="group" aria-label={`Failure output for reason ${reason || 'unknown'}`}>
        <div className="terminal-chrome" aria-hidden="true"><i className="chrome-dot dot-red"/><i className="chrome-dot dot-amber"/><i className="chrome-dot dot-green"/><span className="terminal-title">nexus — build output</span></div>
        <pre className="terminal-body" aria-hidden="true">{visibleText}<span className={`terminal-caret ${done ? 'is-done' : ''}`}/></pre>
      </div>
      <p className="failure-hint"><span className="failure-hint-key">hint</span>{copy.hint}</p>
    </section>
  );
}
