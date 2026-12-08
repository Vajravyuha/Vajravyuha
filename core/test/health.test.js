const test = require('node:test');
const assert = require('node:assert/strict');
const { checkHealth, diagnoseHealth, tcpProbe } = require('../src/services/health');
const { normalizeHealthPath } = require('../src/services/orchestrator');
const { deployRequestSchema } = require('../src/api/schemas');

// A fake fetch that returns a fixed status code.
function fakeFetch(status) {
  return async () => ({ ok: status >= 200 && status < 300, status });
}

// A fake fetch that always throws (connection refused semantics).
const failingFetch = async () => { throw new Error('connect ECONNREFUSED'); };

test('checkHealth returns true only for 2xx-3xx responses (HTTP mode)', async () => {
  assert.equal(await checkHealth(4001, { fetchImpl: fakeFetch(200), healthPath: '/health' }), true);
  assert.equal(await checkHealth(4001, { fetchImpl: fakeFetch(204), healthPath: '/health' }), true);
  assert.equal(await checkHealth(4001, { fetchImpl: fakeFetch(500), healthPath: '/health' }), false);
  assert.equal(await checkHealth(4001, { fetchImpl: failingFetch, healthPath: '/health' }), false);
});

test('checkHealth with no healthPath falls back to a TCP port probe', async () => {
  const open = async () => 'open';
  const refused = async () => 'refused';
  const boom = async () => { throw new Error('boom'); };
  // Railway/Vercel-style: healthy when the port accepts connections, 2xx or not.
  assert.equal(await checkHealth(4001, { tcpCheck: open }), true);
  assert.equal(await checkHealth(4001, { tcpCheck: refused }), false);
  assert.equal(await checkHealth(4001, { tcpCheck: boom }), false);
});

test('checkHealth uses the provided healthPath', async () => {
  const seen = [];
  const fetchImpl = async (url) => { seen.push(url); return { ok: true, status: 200 }; };
  await checkHealth(4100, { fetchImpl, healthPath: '/readyz' });
  assert.equal(seen[0], 'http://127.0.0.1:4100/readyz');
});

test('diagnoseHealth reports APP_EXITED when the container is not running', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    inspect: async () => ({ running: false, state: 'exited' }),
    tcpCheck: async () => 'refused',
    fetchImpl: fakeFetch(200)
  });
  assert.equal(result.reason, 'APP_EXITED');
  assert.match(result.detail, /exited/);
});

test('diagnoseHealth reports NOT_LISTENING when TCP is refused', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    inspect: async () => ({ running: true, state: 'running' }),
    tcpCheck: async () => 'refused'
  });
  assert.equal(result.reason, 'NOT_LISTENING');
  assert.match(result.detail, /4001/);
});

test('diagnoseHealth reports HEALTH_CHECK_FAILED with the status code and path', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    healthPath: '/readyz',
    inspect: async () => ({ running: true, state: 'running' }),
    tcpCheck: async () => 'open',
    fetchImpl: fakeFetch(503)
  });
  assert.equal(result.reason, 'HEALTH_CHECK_FAILED');
  assert.match(result.detail, /503/);
  assert.match(result.detail, /\/readyz/);
});

test('diagnoseHealth reports healthy when everything is fine', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    inspect: async () => ({ running: true, state: 'running' }),
    tcpCheck: async () => 'open',
    fetchImpl: fakeFetch(200)
  });
  assert.equal(result.reason, null);
});

test('diagnoseHealth reports healthy for an open port with no health path', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    inspect: async () => ({ running: true, state: 'running' }),
    tcpCheck: async () => 'open'
  });
  assert.equal(result.reason, null);
  assert.match(result.detail, /TCP port accepting connections/);
});

test('diagnoseHealth with no health path still reports NOT_LISTENING', async () => {
  const result = await diagnoseHealth({
    port: 4001,
    containerId: 'c-1',
    inspect: async () => ({ running: true, state: 'running' }),
    tcpCheck: async () => 'refused'
  });
  assert.equal(result.reason, 'NOT_LISTENING');
});

test('tcpProbe resolves refused for a closed port', async () => {
  // Port 1 on localhost is effectively always closed.
  const result = await tcpProbe(1, '127.0.0.1', 500);
  assert.notEqual(result, 'open');
});

test('normalizeHealthPath defaults to port-probe mode and accepts valid paths', () => {
  assert.equal(normalizeHealthPath(undefined), '');
  assert.equal(normalizeHealthPath(''), '');
  assert.equal(normalizeHealthPath('/readyz'), '/readyz');
  assert.equal(normalizeHealthPath('/api/v1/healthz'), '/api/v1/healthz');
});

test('normalizeHealthPath rejects traversal, queries and bare paths', () => {
  for (const bad of ['health', '/health?x=1', '/health#frag', '/../etc/passwd', '/a/../b']) {
    assert.throws(() => normalizeHealthPath(bad), (error) => error.reason === 'INVALID_HEALTH_PATH');
  }
});

test('deployRequestSchema accepts a valid healthPath and rejects bad ones', () => {
  const base = { appName: 'app', environment: 'test', commitSha: 'a1b2c3d' };
  const ok = deployRequestSchema.safeParse({ ...base, healthPath: '/readyz' });
  assert.equal(ok.success, true);

  for (const bad of ['readyz', '/health?x=1', '/../escape', '/a/../b']) {
    const parsed = deployRequestSchema.safeParse({ ...base, healthPath: bad });
    assert.equal(parsed.success, false, `expected rejection for ${bad}`);
  }
});

test('deployRequestSchema accepts containerPort and rejects bad ones', () => {
  const base = { appName: 'app', environment: 'test', commitSha: 'a1b2c3d' };
  for (const good of [1, 3000, 8080, 65535]) {
    const parsed = deployRequestSchema.safeParse({ ...base, containerPort: good });
    assert.equal(parsed.success, true, `expected acceptance for ${good}`);
    assert.equal(parsed.data.containerPort, good);
  }
  for (const bad of [0, -1, 65536, 1.5, '8080', true]) {
    const parsed = deployRequestSchema.safeParse({ ...base, containerPort: bad });
    assert.equal(parsed.success, false, `expected rejection for ${bad}`);
  }
  // Optional: absent stays valid and undefined.
  const absent = deployRequestSchema.safeParse(base);
  assert.equal(absent.success, true);
  assert.equal(absent.data.containerPort, undefined);
});

test('deployRequestSchema remains strict about unknown fields', () => {
  const parsed = deployRequestSchema.safeParse({ appName: 'app', environment: 'test', commitSha: 'a1b2c3d', hacker: 'x' });
  assert.equal(parsed.success, false);
});
