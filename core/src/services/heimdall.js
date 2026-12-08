// In-memory ring buffer for Heimdall telemetry snapshots.
// Verdicts are persisted in SQLite (see src/store/db.js); raw telemetry is
// deliberately ephemeral — only the last N snapshots per deployment are kept,
// and they are lost on Core restart. Heimdall is advisory; this store never
// influences deployment status.
const MAX_SNAPSHOTS_PER_DEPLOYMENT = 60;

// Create the in-memory telemetry service.
function createHeimdallService({ maxSnapshots = MAX_SNAPSHOTS_PER_DEPLOYMENT } = {}) {
  const snapshotsByDeployment = new Map();

  // Append a snapshot, evicting the oldest when the cap is reached.
  // Returns the number of snapshots retained for this deployment.
  function pushTelemetry(deploymentId, snapshot) {
    const list = snapshotsByDeployment.get(deploymentId) || [];
    list.push({ ...snapshot, receivedAt: new Date().toISOString() });
    while (list.length > maxSnapshots) list.shift();
    snapshotsByDeployment.set(deploymentId, list);
    return list.length;
  }

  // Return a copy of the retained snapshots, oldest first.
  function getTelemetry(deploymentId) {
    return [...(snapshotsByDeployment.get(deploymentId) || [])];
  }

  // Remove telemetry for one deployment (used in tests; Core never deletes rows otherwise).
  function clearTelemetry(deploymentId) {
    snapshotsByDeployment.delete(deploymentId);
  }

  return { pushTelemetry, getTelemetry, clearTelemetry, maxSnapshots };
}

module.exports = { createHeimdallService, MAX_SNAPSHOTS_PER_DEPLOYMENT };
