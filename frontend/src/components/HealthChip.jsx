import React from 'react';

// Instrument chip: pulsing LED + smooth colour transitions. State machine:
// true (up, green) | false (down, red) | null/undefined (checking, amber).
export default function HealthChip({ name, state, checkedAt, error }) {
  const status = state === true ? 'up' : state === false ? 'down' : 'checking';
  const title = `${name}: ${status}${checkedAt ? ` · checked ${checkedAt.toLocaleTimeString()}` : ''}${error ? ` · ${error}` : ''}`;
  return (
    <span className={`health-chip health-${status}`} title={title} aria-label={title} role="status">
      <span className="health-led" aria-hidden="true" />
      <span className="health-name">{name}</span>
      <span className="health-state">{status === 'checking' ? 'CHECKING' : status === 'up' ? 'UP' : 'DOWN'}</span>
    </span>
  );
}
