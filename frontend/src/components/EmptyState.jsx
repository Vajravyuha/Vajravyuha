import React from 'react';
import { YggdrasilEmblem, HeimdallEmblem } from './Emblems';

// Small animated SVG illustrations for empty / loading / error surfaces.
// Pure SVG + CSS keyframes — no image assets, transform/opacity only.

export function EmptyState({ title = 'The ledger is unwritten', body = 'Submit a repository to open the first deployment record. Nexus will build it, Atlas will judge it, and only then may it run.' }) {
  return (
    <div className="empty-illustration" role="status">
      <YggdrasilEmblem size={118} className="il-tree"/>
      <h2>{title}</h2>
      <p>{body}</p>
    </div>
  );
}

export function LoadingLines({ label = 'Loading' }) {
  return (
    <div className="loading-lines" role="status" aria-label={label}>
      <span className="loading-line line-a"/>
      <span className="loading-line line-b"/>
      <span className="loading-line line-c"/>
      <span className="loading-line line-d"/>
    </div>
  );
}

export function ErrorState({ title = 'Something went wrong', body, action }) {
  return (
    <div className="empty-illustration error-illustration" role="alert">
      <svg viewBox="0 0 160 96" width="132" height="80" fill="none" role="img" aria-label="Unavailable">
        <path d="M80 10 146 84H14Z" className="il-triangle"/>
        <path d="M80 38v22" className="il-bang"/>
        <circle cx="80" cy="71" r="2.4" className="il-bang-dot"/>
      </svg>
      <h2>{title}</h2>
      {body && <p>{body}</p>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

// Radar sweep shown while no deployment is selected (live panel empty state).
export function EmptyRadar({ title = 'The Bifröst stands quiet', body = 'Submit a repository and the Watcher will follow its build and security scan here. Past deployments wait in the chronicle below.' }) {
  return (
    <div className="empty-illustration" role="status">
      <svg viewBox="0 0 160 120" width="186" height="140" fill="none" role="img" aria-label="Radar awaiting target">
        <circle cx="80" cy="56" r="46" className="il-ring"/>
        <circle cx="80" cy="56" r="30" className="il-ring"/>
        <circle cx="80" cy="56" r="15" className="il-ring"/>
        <g className="il-sweep"><path d="M80 56 80 10 A46 46 0 0 1 116 30 Z" className="il-wedge"/><line x1="80" y1="56" x2="80" y2="10" className="il-beam"/></g>
        <circle cx="80" cy="56" r="2.6" className="il-center"/>
      </svg>
      <HeimdallEmblem size={34} className="il-eye"/>
      <h2>{title}</h2>
      <p>{body}</p>
      <div className="empty-readouts" aria-hidden="true">
        <span className="empty-readout">ATLAS GATE<b>ARMED</b></span>
        <span className="empty-readout">SCANNER<b>IDLE</b></span>
        <span className="empty-readout">HEIMDALL<b>ADVISORY</b></span>
      </div>
    </div>
  );
}
