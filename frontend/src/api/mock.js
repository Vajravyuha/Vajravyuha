// Demo backend — active ONLY when VITE_USE_MOCK=true. Every payload produced
// here is simulated; the UI marks it with a DEMO DATA badge whenever `mocked`
// is true. Heimdall data is telemetry-only in demo too: probabilities are
// never simulated, the model has not cleared the ship gate.
//
// Scenario selection (demo only): press D in the console and pick one, or set
// window.__nexusScenario = '<id>' in devtools. Scenarios:
//   success | blocked | failed-build | build-timeout | no-buildpack |
//   app-exited | not-listening | health-check
const records = new Map();
const createdOrder = [];
const now = () => new Date().toISOString();
const scenario = () => {
  try { return window.__nexusScenario || 'success'; } catch { return 'success'; }
};
export const SCENARIOS = [
  { id: 'success', label: 'Clean deploy — scan passes, app runs', outcome: 'normal' },
  { id: 'blocked', label: 'Atlas blocks — critical findings', outcome: 'blocked' },
  { id: 'failed-build', label: 'Build fails — BUILD_FAILED', outcome: 'failed-build' },
  { id: 'build-timeout', label: 'Build exceeds time limit — BUILD_TIMEOUT', outcome: 'build-timeout' },
  { id: 'no-buildpack', label: 'No Dockerfile & no buildpack match', outcome: 'no-buildpack' },
  { id: 'app-exited', label: 'Container exits after start — APP_EXITED', outcome: 'app-exited' },
  { id: 'not-listening', label: 'Nothing binds the port — NOT_LISTENING', outcome: 'not-listening' },
  { id: 'health-check', label: 'Health probe never passes — HEALTH_CHECK_FAILED', outcome: 'health-check' },
];
const OUTCOME_REASON = {
  'failed-build': 'BUILD_FAILED',
  'build-timeout': 'BUILD_TIMEOUT',
  'no-buildpack': 'NO_BUILDPACK_MATCH',
  'app-exited': 'APP_EXITED',
  'not-listening': 'NOT_LISTENING',
  'health-check': 'HEALTH_CHECK_FAILED',
};
const FAIL_AT = {
  'failed-build': 4300, 'build-timeout': 9000, 'no-buildpack': 2500,
  'app-exited': 11500, 'not-listening': 12500, 'health-check': 14000,
};
const rand = (min, max) => min + Math.random() * (max - min);

function stateAt(record) {
  if (record.stopped) return 'STOPPED';
  const age = Date.now() - record.startedAt;
  if (record.outcome === 'blocked') return age >= 8500 ? 'BLOCKED' : age >= 6000 ? 'SCANNING' : age >= 2500 ? 'BUILDING' : 'PENDING';
  if (record.outcome in OUTCOME_REASON) {
    const failAt = FAIL_AT[record.outcome];
    if (age >= failAt) return 'FAILED';
    if (age >= 9000 && ['app-exited', 'not-listening', 'health-check'].includes(record.outcome)) return 'STARTING';
    if (age >= 5500 && ['app-exited', 'not-listening', 'health-check'].includes(record.outcome)) return 'SCANNING';
    if (age >= 2200) return 'BUILDING';
    return 'PENDING';
  }
  if (age >= 11500) return 'RUNNING';
  if (age >= 8500) return 'STARTING';
  if (age >= 5500) return 'SCANNING';
  if (age >= 2200) return 'BUILDING';
  return 'PENDING';
}

const BLOCKED_FINDINGS = [
  { id: 'CVE-2026-31842', package: 'openssl@3.0.13-1', severity: 'CRITICAL', fixedVersion: '3.0.16-1' },
  { id: 'CVE-2026-27410', package: 'libxml2@2.9.14+dfsg-1.3', severity: 'CRITICAL', fixedVersion: '2.9.14+dfsg-1.3+deb12u1' },
  { id: 'CVE-2026-22191', package: 'curl@7.88.1-10+deb12u4', severity: 'HIGH', fixedVersion: '8.5.0-6' },
  { id: 'CVE-2025-59501', package: 'zlib1g@1.2.13.dfsg-1', severity: 'HIGH', fixedVersion: '1.3.1-1' },
  { id: 'CVE-2026-0917', package: 'expat@2.5.0-1', severity: 'HIGH', fixedVersion: '2.6.2-2' },
  { id: 'CVE-2025-48924', package: 'libpng16-16@1.6.39-1', severity: 'MEDIUM', fixedVersion: '1.6.43-2' },
  { id: 'CVE-2025-45542', package: 'libexpat1@2.5.0-1', severity: 'MEDIUM', fixedVersion: '2.6.2-2' },
  { id: 'CVE-2024-53020', package: 'libc6@2.36-9+deb12u7', severity: 'LOW', fixedVersion: '2.36-9+deb12u9' },
];

function snapshot(record) {
  const status = stateAt(record);
  record.status = status;
  record.updatedAt = status === 'RUNNING' ? new Date(record.startedAt + 11500).toISOString() : now();
  const scanned = ['SCANNING', 'STARTING', 'RUNNING', 'BLOCKED'].includes(status) || (status === 'FAILED' && ['app-exited', 'not-listening', 'health-check'].includes(record.outcome));
  const findings = record.outcome === 'blocked' && scanned ? BLOCKED_FINDINGS : scanned ? [] : null;
  return {
    id: record.id, appName: record.appName, environment: record.environment, repoUrl: record.repoUrl, branch: record.branch,
    commitSha: record.commitSha, requestedBy: record.requestedBy, status,
    image: status === 'RUNNING' ? `ghcr.io/${record.appName}:latest` : null,
    port: status === 'RUNNING' ? 3000 : null,
    reason: status === 'FAILED' ? OUTCOME_REASON[record.outcome] : null,
    healthPath: record.healthPath || null, containerPort: record.containerPort || null,
    buildStrategy: record.outcome === 'no-buildpack' ? undefined : record.buildStrategy,
    criticalCount: record.outcome === 'blocked' && scanned ? 2 : scanned ? 0 : null,
    highCount: record.outcome === 'blocked' && scanned ? 3 : scanned ? 0 : null,
    mediumCount: record.outcome === 'blocked' && scanned ? 2 : scanned ? 0 : null,
    lowCount: record.outcome === 'blocked' && scanned ? 1 : scanned ? 0 : null,
    findings,
    restartCount: 0, createdAt: record.createdAt, updatedAt: record.updatedAt
  };
}

export const mockApi = {
  async health() { return { ok: true, atlas: 'up' }; },
  async listDeployments() { return createdOrder.map((id) => snapshot(records.get(id))).reverse(); },
  async getDeployment(id) { const record = records.get(id); if (!record) throw new Error('Deployment not found (HTTP 404)'); return snapshot(record); },
  async createDeployment(payload) {
    const id = `dep_${Math.random().toString(36).slice(2, 8)}`;
    const active = scenario();
    // Explicit legacy keywords still win, then the scenario picker choice.
    const outcome = payload.repoUrl.includes('vulnerable') ? 'blocked'
      : payload.repoUrl.includes('missing') ? 'failed-build'
      : OUTCOME_REASON[active] ? active
      : active === 'blocked' ? 'blocked' : 'normal';
    records.set(id, { ...payload, id, commitSha: Math.random().toString(16).slice(2, 10), status: 'PENDING', createdAt: now(), updatedAt: now(), startedAt: Date.now(), outcome, requestedBy: payload.requestedBy || 'console', buildStrategy: Math.random() < 0.7 ? 'Dockerfile' : 'Buildpack' });
    createdOrder.push(id);
    return { id };
  },
  async stopDeployment(id) { const record = records.get(id); if (record) { record.status = 'STOPPED'; record.stopped = true; record.updatedAt = now(); record.outcome = 'stopped'; record.startedAt = Date.now() - 20000; } return { ok: true }; },
  // Heimdall demo telemetry: rich but always telemetry-only. The model is not
  // shipped (ship gate unmet), so probabilities are never simulated.
  async getHeimdall(id) {
    const d = records.get(id); if (!d) throw new Error('Deployment not found (HTTP 404)');
    const status = stateAt(d);
    const running = status === 'RUNNING' || status === 'STARTING';
    const t = Date.now();
    const total = telemetryBase(t);
    const telemetry = running ? Array.from({ length: 14 }, (_, i) => {
      const at = t - (13 - i) * 2000;
      const rate = Math.round(420 + 140 * Math.sin(at / 9000) + rand(-35, 35));
      const totals = 4200 + i * 610 + Math.round(Math.sin(i * 1.7) * 120);
      return {
        timestamp: new Date(at).toISOString(),
        windowSeconds: 2,
        totalSyscalls: Math.round(rate * 2),
        syscallRate: rate,
        cumulativeTotalSyscalls: totals,
        topSyscalls: TOP_SYSCALLS.map(([name, count], rank) => ({ name, count: Math.max(1, Math.round(count * (0.55 + i * 0.045) * rand(0.85, 1.15))) })),
        receivedAt: new Date(at + 50).toISOString()
      };
    }) : [];
    return {
      deploymentId: id,
      verdict: {
        deploymentId: id,
        timestamp: new Date(t).toISOString(),
        verdict: 'UNCERTAIN',
        reason: 'model bundle not available/shipped (ship gate not met); telemetry-only mode',
        infectedProbability: null,
        thresholdUsed: null,
        totalSyscalls: telemetry.reduce((sum, snap) => sum + snap.totalSyscalls, 0),
        modelVersion: 'unavailable',
        experimental: true,
        advisory: true,
        windowSeconds: 60,
        uncertaintyChecksFired: ['model_not_shipped'],
        createdAt: new Date(t).toISOString()
      },
      telemetry,
      experimental: true,
      advisory: true,
      disclaimer: 'EXPERIMENTAL / ADVISORY - Heimdall output is telemetry and advisory information only. It is not a control signal, and INFECTED does not mean malware was detected.'
    };
  },
  async getLogs(id) {
    const d = records.get(id); if (!d) return [];
    if (d.stopped) return [`${new Date(d.createdAt).toISOString()} deployment stopped by console`];
    const status = stateAt(d);
    const lines = [`${d.createdAt} deployment accepted: ${d.appName}`, `${new Date(d.startedAt + 1200).toISOString()} cloning repository ${d.repoUrl}`, `${new Date(d.startedAt + 2400).toISOString()} build context ready (strategy: ${d.buildStrategy || 'Dockerfile'})`];
    if (['SCANNING', 'STARTING', 'RUNNING', 'BLOCKED'].includes(status)) lines.push(`${new Date(d.startedAt + 5500).toISOString()} Atlas scan complete: ${d.outcome === 'blocked' ? 'critical findings detected — deploy blocked' : 'no critical findings'}`);
    if (['STARTING', 'RUNNING'].includes(status)) lines.push(`${new Date(d.startedAt + 8500).toISOString()} starting container on port 3000`);
    if (status === 'RUNNING') lines.push(`${new Date(d.startedAt + 11500).toISOString()} deployment is live`);
    if (status === 'BLOCKED') lines.push(`${new Date(d.startedAt + 8500).toISOString()} scan gate blocked the deploy — no container started`);
    if (status === 'FAILED') {
      const reason = OUTCOME_REASON[d.outcome];
      const detail = {
        BUILD_FAILED: 'build failed with exit code 1', BUILD_TIMEOUT: 'build exceeded 600s time limit', NO_BUILDPACK_MATCH: 'no buildpack matched and no Dockerfile was found',
        APP_EXITED: 'container exited 3s after start (exit code 137)', NOT_LISTENING: 'no process listening on port 3000 after 30s', HEALTH_CHECK_FAILED: 'GET /health returned 503 after 30s',
      }[reason] || 'deployment failed';
      lines.push(`${new Date(d.startedAt + FAIL_AT[d.outcome]).toISOString()} ${reason}: ${detail}`);
    }
    return lines;
  },
};

const TOP_SYSCALLS = [
  ['read', 210], ['write', 150], ['mmap', 128], ['futex', 96], ['epoll_wait', 74],
  ['openat', 61], ['close', 52], ['clone', 34], ['rt_sigaction', 22], ['poll', 17],
];
const telemetryBase = (t) => 4000 + Math.floor(t / 60000);
