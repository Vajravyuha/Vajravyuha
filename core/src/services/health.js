// Check an application's health and return false for every failure.
//
// Two probe modes, chosen per deployment:
//   - healthPath set   -> HTTP GET http://127.0.0.1:<port><healthPath>, healthy on 2xx/3xx (fetch's `ok`).
//   - healthPath empty -> Railway/Vercel-style TCP probe: healthy when the
//                         container port accepts connections. No HTTP endpoint required.
const net = require('node:net');

// Probe whether anything is listening on 127.0.0.1:<port> without sending data.
function tcpProbe(port, host = '127.0.0.1', timeoutMs = 1000) {
  return new Promise((resolve) => {
    const socket = net.connect({ port, host });
    const finish = (result) => {
      socket.destroy();
      resolve(result);
    };
    socket.setTimeout(timeoutMs);
    socket.once('connect', () => finish('open'));
    socket.once('timeout', () => finish('timeout'));
    socket.once('error', (error) => finish(error && error.code === 'ECONNREFUSED' ? 'refused' : 'error'));
  });
}

async function checkHealth(port, { fetchImpl = globalThis.fetch, timeoutMs = 1000, healthPath = '', tcpCheck = tcpProbe } = {}) {
  if (!healthPath) {
    try {
      return (await tcpCheck(port)) === 'open';
    } catch {
      return false;
    }
  }
  try {
    const response = await fetchImpl(`http://127.0.0.1:${port}${healthPath}`, {
      method: 'GET',
      signal: AbortSignal.timeout(timeoutMs)
    });
    return response.ok;
  } catch {
    return false;
  }
}

// Describe the probe mode for humans: used in details and failure reasons.
function probeDescription(healthPath) {
  return healthPath ? `GET ${healthPath}` : 'TCP port probe';
}

// Diagnose WHY the health check failed so the deployment reason is actionable.
// Returns one of:
//   { reason: 'APP_EXITED', detail: 'container is not running (state=<state>)' }
//   { reason: 'NOT_LISTENING', detail: 'no TCP listener on 127.0.0.1:<port> (<refused|timeout|error>)' }
//   { reason: 'HEALTH_CHECK_FAILED', detail: 'GET <path> returned <status>' | 'GET <path> did not respond' }
//   { reason: null, detail: 'healthy' | 'healthy (TCP port accepting connections; no health path configured)' }
async function diagnoseHealth({
  port,
  containerId,
  healthPath = '',
  inspect,
  fetchImpl = globalThis.fetch,
  tcpCheck = tcpProbe,
  timeoutMs = 1000
}) {
  let inspected = null;
  try {
    if (typeof inspect === 'function') inspected = await inspect(containerId);
  } catch {
    inspected = null; // fall through to the network probes
  }
  if (inspected && inspected.running === false) {
    return {
      reason: 'APP_EXITED',
      detail: `container is not running (state=${inspected.state || 'unknown'})`
    };
  }
  const tcp = await tcpCheck(port);
  if (tcp !== 'open') {
    return {
      reason: 'NOT_LISTENING',
      detail: `no TCP listener on 127.0.0.1:${port} (${tcp})`
    };
  }
  if (!healthPath) {
    return {
      reason: null,
      detail: 'healthy (TCP port accepting connections; no health path configured)'
    };
  }
  try {
    const response = await fetchImpl(`http://127.0.0.1:${port}${healthPath}`, {
      method: 'GET',
      signal: AbortSignal.timeout(timeoutMs)
    });
    if (response.ok) return { reason: null, detail: 'healthy' };
    return {
      reason: 'HEALTH_CHECK_FAILED',
      detail: `GET ${healthPath} returned ${response.status}`
    };
  } catch {
    return {
      reason: 'HEALTH_CHECK_FAILED',
      detail: `GET ${healthPath} did not respond`
    };
  }
}

module.exports = { checkHealth, tcpProbe, diagnoseHealth, probeDescription };
