const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const express = require('express');
const { createRoutes } = require('../src/api/routes');

// Start an Express app on a temporary loopback port for HTTP route tests.
async function startTestServer(router) {
  const app = express();
  app.use('/', router);
  const server = http.createServer(app);
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  return { server, baseUrl: `http://127.0.0.1:${server.address().port}` };
}

// Close a test HTTP server after a route assertion completes.
async function closeTestServer(server) {
  await new Promise((resolve) => server.close(resolve));
}

// Route dependencies with an in-memory heimdall verdict store.
function routeDependencies(overrides = {}) {
  const rows = new Map();
  const verdicts = [];
  rows.set('dep_run1', {
    id: 'dep_run1',
    appName: 'sample-app',
    environment: 'test',
    commitSha: 'a1b2c3d',
    status: 'RUNNING',
    restartCount: 0,
    port: 4001,
    reason: null,
    createdAt: '2026-01-01T00:00:00.000Z',
    updatedAt: '2026-01-01T00:00:00.000Z'
  });
  const store = {
    createDeployment(row) { rows.set(row.id, row); return rows.get(row.id); },
    getDeployment(id) { return rows.get(id) || null; },
    listDeployments(limit = 20) { return [...rows.values()].slice(0, Math.min(limit, 100)); },
    insertHeimdallVerdict(verdict) {
      const key = `${verdict.deploymentId} ${verdict.timestamp}`;
      const exists = verdicts.some((entry) => `${entry.deploymentId} ${entry.timestamp}` === key);
      if (exists) return { inserted: false };
      verdicts.push({ ...verdict, createdAt: new Date().toISOString(), experimental: true, advisory: true });
      return { inserted: true };
    },
    getLatestHeimdallVerdict(deploymentId) {
      const matches = verdicts
        .filter((entry) => entry.deploymentId === deploymentId)
        .sort((a, b) => b.timestamp.localeCompare(a.timestamp));
      return matches[0] || null;
    }
  };
  const config = {
    coreApiKey: 'test-api-key',
    allowedApps: null,
    frontendOrigin: 'http://localhost:5173',
    ...(overrides.config || {})
  };
  const orchestrator = {
    async runPipeline() {},
    async stop(id) {
      const row = rows.get(id);
      row.status = 'STOPPED';
      return row;
    },
    async getLogs() { return []; },
    async createDeployment() { return { allowed: true, id: 'dep_run1' }; }
  };
  const atlasClient = {
    async checkStatus() { return true; },
    async putSecrets(appName, secrets) {
      return { ok: true, secretCount: Object.keys(secrets).length };
    }
  };
  return { store, orchestrator, atlasClient, config, rows, verdicts };
}

const KEY = { 'X-API-Key': 'test-api-key' };
const JSON_HEADERS = { ...KEY, 'Content-Type': 'application/json' };

function validTelemetry(overrides = {}) {
  return {
    timestamp: '2026-11-28T10:40:50Z',
    windowSeconds: 2,
    totalSyscalls: 1234,
    syscallRate: 617,
    cumulativeTotalSyscalls: 5678,
    topSyscalls: [
      { name: 'read', count: 500 },
      { name: 'mmap', count: 300 }
    ],
    ...overrides
  };
}

function validVerdict(overrides = {}) {
  return {
    timestamp: '2026-11-28T10:41:35Z',
    verdict: 'UNCERTAIN',
    reason: 'model bundle not available/shipped (ship gate not met); telemetry-only mode',
    infectedProbability: null,
    thresholdUsed: null,
    totalSyscalls: 0,
    modelVersion: 'unavailable',
    experimental: true,
    advisory: true,
    windowSeconds: 45,
    uncertaintyChecksFired: ['model_not_shipped'],
    ...overrides
  };
}

// --- bad key ---
test('heimdall endpoints reject a missing or wrong API key', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    for (const url of ['/deployments/dep_run1/heimdall/telemetry', '/deployments/dep_run1/heimdall/verdict']) {
      const noKey = await fetch(`${baseUrl}${url}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      assert.equal(noKey.status, 401);
      const wrongKey = await fetch(`${baseUrl}${url}`, { method: 'POST', headers: { ...JSON_HEADERS, 'X-API-Key': 'wrong' }, body: '{}' });
      assert.equal(wrongKey.status, 401);
    }
    const getRes = await fetch(`${baseUrl}/deployments/dep_run1/heimdall`);
    assert.equal(getRes.status, 401);
  } finally {
    await closeTestServer(server);
  }
});

// --- bad schema ---
test('telemetry rejects unknown fields, bad enums and bad shapes', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const cases = [
      { ...validTelemetry(), hacker: 'x' },
      { ...validTelemetry(), totalSyscalls: -1 },
      { ...validTelemetry(), syscallRate: 'fast' },
      { ...validTelemetry(), topSyscalls: [{ name: 'not a syscall!', count: 1 }] },
      { ...validTelemetry(), topSyscalls: Array.from({ length: 11 }, (_, i) => ({ name: `s${i}`, count: i })) },
      { ...validTelemetry(), timestamp: 'not-a-date' },
      { ...validTelemetry(), windowSeconds: 0 }
    ];
    for (const body of cases) {
      const response = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/telemetry`, {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(body)
      });
      assert.equal(response.status, 400, JSON.stringify(body));
      const payload = await response.json();
      assert.equal(payload.error, 'INVALID_REQUEST');
    }
  } finally {
    await closeTestServer(server);
  }
});

test('verdict rejects unknown fields, bad enums and missing fields', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const cases = [
      { ...validVerdict(), hacker: 'x' },
      { ...validVerdict(), verdict: 'DOOMED' },
      { ...validVerdict(), experimental: false },
      { ...validVerdict(), advisory: false },
      { ...validVerdict(), infectedProbability: 1.5 },
      { ...validVerdict(), reason: '' },
      (() => { const { timestamp, ...rest } = validVerdict(); return rest; })()
    ];
    for (const body of cases) {
      const response = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(body)
      });
      assert.equal(response.status, 400, JSON.stringify(body));
    }
  } finally {
    await closeTestServer(server);
  }
});

// --- unknown deployment ---
test('heimdall endpoints return 404 for an unknown deployment', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const telemetry = await fetch(`${baseUrl}/deployments/dep_missing/heimdall/telemetry`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validTelemetry())
    });
    assert.equal(telemetry.status, 404);
    const verdict = await fetch(`${baseUrl}/deployments/dep_missing/heimdall/verdict`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validVerdict())
    });
    assert.equal(verdict.status, 404);
    const getRes = await fetch(`${baseUrl}/deployments/dep_missing/heimdall`, { headers: KEY });
    assert.equal(getRes.status, 404);
  } finally {
    await closeTestServer(server);
  }
});

// --- duplicate verdict ------------------------------------
test('posting the same verdict twice is idempotent on deployment+timestamp', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const first = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validVerdict())
    });
    assert.equal(first.status, 200);
    assert.deepEqual(await first.json().then((b) => [b.stored, b.duplicate]), [true, false]);

    const second = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validVerdict())
    });
    assert.equal(second.status, 200);
    assert.deepEqual(await second.json().then((b) => [b.stored, b.duplicate]), [false, true]);
    assert.equal(deps.verdicts.length, 1);

    // a different timestamp is stored separately
    const third = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validVerdict({ timestamp: '2026-11-28T10:42:35Z' }))
    });
    assert.equal(third.status, 200);
    assert.equal(deps.verdicts.length, 2);
  } finally {
    await closeTestServer(server);
  }
});

// --- INFECTED verdict leaves the deployment RUNNING ---
test('an INFECTED verdict leaves the deployment RUNNING', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const response = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(validVerdict({ verdict: 'INFECTED', infectedProbability: 0.99, reason: 'calibrated probability versus alert threshold' }))
    });
    assert.equal(response.status, 200);
    assert.equal(deps.rows.get('dep_run1').status, 'RUNNING');

    const getRes = await fetch(`${baseUrl}/deployments/dep_run1/heimdall`, { headers: KEY });
    const payload = await getRes.json();
    assert.equal(payload.verdict.verdict, 'INFECTED');
    assert.equal(payload.experimental, true);
    assert.equal(payload.advisory, true);
  } finally {
    await closeTestServer(server);
  }
});

// --- telemetry ring buffer caps at 60 and GET returns latest verdict first ---
test('telemetry is capped at 60 snapshots and GET returns them with the latest verdict', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    for (let i = 0; i < 65; i += 1) {
      const response = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/telemetry`, {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify(validTelemetry({
          timestamp: `2026-11-28T10:40:${String(i % 60).padStart(2, '0')}Z`,
          totalSyscalls: i
        }))
      });
      assert.equal(response.status, 202);
    }
    await fetch(`${baseUrl}/deployments/dep_run1/heimdall/verdict`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(validVerdict())
    });
    const getRes = await fetch(`${baseUrl}/deployments/dep_run1/heimdall`, { headers: KEY });
    const payload = await getRes.json();
    assert.equal(payload.telemetry.length, 60);
    assert.equal(payload.telemetry[payload.telemetry.length - 1].totalSyscalls, 64);
    assert.equal(payload.verdict.verdict, 'UNCERTAIN');
    assert.match(payload.disclaimer, /EXPERIMENTAL/);
  } finally {
    await closeTestServer(server);
  }
});

// --- small body limit ---
test('heimdall telemetry rejects bodies larger than 16kb', async () => {
  const deps = routeDependencies();
  const router = createRoutes(deps);
  const { server, baseUrl } = await startTestServer(router);
  try {
    const big = validTelemetry({
      reason: undefined,
      // flood the body with a large (but schema-shaped) payload via topSyscalls name padding is rejected by regex,
      // so simply send a large unknown JSON document:
      padding: 'x'.repeat(20 * 1024)
    });
    const response = await fetch(`${baseUrl}/deployments/dep_run1/heimdall/telemetry`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(big)
    });
    assert.equal(response.status, 413);
  } finally {
    await closeTestServer(server);
  }
});
