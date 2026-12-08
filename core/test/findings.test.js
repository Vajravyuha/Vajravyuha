const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const Database = require('better-sqlite3');
const { createStore } = require('../src/store/db');
const { createAtlasClient } = require('../src/adapters/atlasClient');
const { toDeploymentResponse, toDeploymentSummary } = require('../src/api/schemas');
const { normalizeFindings, parseFindings, serializeFindings } = require('../src/utils/findings');
const { createOrchestrator } = require('../src/services/orchestrator');
const { STATUS } = require('../src/domain/states');

// Build a fetch stub that returns a fixed JSON body and records the request.
function atlasFetch(status, body) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, options });
    return {
      status,
      json: async () => body
    };
  };
  return { fetchImpl, calls };
}

const SCAN_URL = 'http://atlas.test/api/v1/scans';
const BASE_SCAN_BODY = {
  deployId: 'dep_abc123',
  appName: 'sample-app',
  environment: 'test',
  commitSha: 'a1b2c3d',
  requestedBy: 'core'
};

async function scanWith(body) {
  const { fetchImpl } = atlasFetch(200, body);
  const client = createAtlasClient({ url: 'http://atlas.test', token: 'token', fetchImpl });
  return client.scan({ deployId: 'dep_abc123', appName: 'sample-app', environment: 'test', image: 'img:tag', commitSha: 'a1b2c3d' });
}

test('PASSED scan passes sanitized findings through', async () => {
  const result = await scanWith({
    ...BASE_SCAN_BODY,
    status: 'PASSED',
    criticalCount: 0,
    findings: [
      { id: 'CVE-2024-0001', package: 'openssl', severity: 'low', fixedVersion: '3.0.13' },
      { id: 'CVE-2024-0002', package: 'zlib', severity: 'MEDIUM', fixedVersion: '1.3.1' }
    ]
  });
  assert.equal(result.verdict, 'PASSED');
  assert.equal(result.findings.length, 2);
  assert.equal(result.findings[0].severity, 'MEDIUM'); // most severe first after normalization
  assert.equal(result.findings[1].severity, 'LOW');
});

test('BLOCKED scan passes findings through with counts untouched', async () => {
  const result = await scanWith({
    ...BASE_SCAN_BODY,
    status: 'BLOCKED',
    criticalCount: 2,
    highCount: 1,
    mediumCount: 0,
    lowCount: 3,
    message: 'blocked',
    findings: [{ id: 'CVE-1', package: 'pkg', severity: 'CRITICAL', fixedVersion: '2.0' }]
  });
  assert.equal(result.verdict, 'BLOCKED');
  assert.equal(result.counts.criticalCount, 2);
  assert.equal(result.findings.length, 1);
  assert.equal(result.findings[0].id, 'CVE-1');
});

test('old-style Atlas response without findings is tolerated', async () => {
  const passed = await scanWith({ ...BASE_SCAN_BODY, status: 'PASSED', criticalCount: 0 });
  assert.equal(passed.verdict, 'PASSED');
  assert.deepEqual(passed.findings, []);

  const blocked = await scanWith({
    ...BASE_SCAN_BODY,
    status: 'BLOCKED',
    criticalCount: 1,
    highCount: 0,
    mediumCount: 0,
    lowCount: 0
  });
  assert.equal(blocked.verdict, 'BLOCKED');
  assert.deepEqual(blocked.findings, []);
});

test('malformed findings are dropped, bounded and re-sorted', async () => {
  const tooMany = [];
  for (let i = 0; i < 15; i += 1) {
    tooMany.push({ id: `CVE-${String(i).padStart(4, '0')}`, package: `pkg${i}`, severity: 'LOW', fixedVersion: '1.0' });
  }
  tooMany.push({ id: 'CVE-CRIT', package: 'pkgcrit', severity: 'CRITICAL', fixedVersion: '' });
  const result = await scanWith({
    ...BASE_SCAN_BODY,
    status: 'PASSED',
    criticalCount: 0,
    findings: [
      ...tooMany,
      'not-an-object',
      { severity: 'HIGH' },              // no id and no package: dropped
      { id: 'CVE-NOSEV', package: 'x' }  // missing severity: UNKNOWN
    ]
  });
  assert.equal(result.findings.length, 10);
  assert.equal(result.findings[0].severity, 'CRITICAL');
  const unknown = result.findings.find((f) => f.id === 'CVE-NOSEV');
  if (unknown) assert.equal(unknown.severity, 'UNKNOWN');
});

test('findings that are not an array normalize to empty', () => {
  assert.deepEqual(normalizeFindings('nope'), []);
  assert.deepEqual(normalizeFindings(42), []);
  assert.deepEqual(normalizeFindings(null), []);
  assert.deepEqual(normalizeFindings({ id: 'x' }), []);
});

test('findings round-trip through serialize/parse', () => {
  const findings = [{ id: 'CVE-1', package: 'pkg', severity: 'HIGH', fixedVersion: '1.2.3' }];
  const stored = serializeFindings(findings);
  assert.deepEqual(parseFindings(stored), findings);
  assert.equal(parseFindings('not json'), null);
  assert.equal(parseFindings(null), null);
});

// Recreate an older core.db that predates the findings column, then migrate.
function createLegacyDatabase(dbPath) {
  const database = new Database(dbPath);
  database.exec(`
    CREATE TABLE deployments (
      id TEXT PRIMARY KEY,
      app_name TEXT NOT NULL,
      environment TEXT NOT NULL,
      commit_sha TEXT NOT NULL,
      repo_url TEXT,
      branch TEXT,
      requested_by TEXT NOT NULL DEFAULT 'core',
      status TEXT NOT NULL CHECK (status IN (
        'PENDING', 'BUILDING', 'SCANNING', 'STARTING', 'RUNNING',
        'BLOCKED', 'FAILED', 'STOPPED'
      )),
      image TEXT,
      image_id TEXT,
      scan_image_ref TEXT,
      port INTEGER,
      container_id TEXT,
      reason TEXT,
      critical_count INTEGER,
      high_count INTEGER,
      medium_count INTEGER,
      low_count INTEGER,
      restart_count INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
  `);
  database.prepare(`
    INSERT INTO deployments (
      id, app_name, environment, commit_sha, requested_by, status,
      restart_count, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).run('dep_legacy', 'sample-app', 'test', 'a1b2c3d', 'test-suite', 'RUNNING',
    0, '2026-01-01T00:00:00.000Z', '2026-01-01T00:00:00.000Z');
  database.close();
}

test('store migrates a legacy core.db by adding the findings column', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vajravyuha-db-'));
  const dbPath = path.join(directory, 'core.db');
  createLegacyDatabase(dbPath);

  const store = createStore(dbPath);
  try {
    const row = store.getDeployment('dep_legacy');
    assert.equal(row.id, 'dep_legacy');
    assert.equal(row.findings, null); // old rows have no findings

    const updated = store.updateDeployment('dep_legacy', {
      findings: serializeFindings([{ id: 'CVE-9', package: 'pkg', severity: 'LOW', fixedVersion: '1.0' }])
    });
    assert.deepEqual(updated.findings, [{ id: 'CVE-9', package: 'pkg', severity: 'LOW', fixedVersion: '1.0' }]);
  } finally {
    store.close();
  }
});

test('toDeploymentResponse and toDeploymentSummary expose parsed findings', () => {
  const row = {
    id: 'dep_x', appName: 'app', environment: 'test', commitSha: 'abc1234',
    repoUrl: null, branch: null, requestedBy: 'core', status: 'BLOCKED',
    image: null, port: null, reason: 'blocked',
    criticalCount: 1, highCount: 0, mediumCount: 0, lowCount: 0, restartCount: 0,
    findings: [{ id: 'CVE-1', package: 'pkg', severity: 'CRITICAL', fixedVersion: '2.0' }],
    createdAt: '2026-01-01T00:00:00.000Z', updatedAt: '2026-01-01T00:00:00.000Z'
  };
  assert.deepEqual(toDeploymentResponse(row).findings, row.findings);
  assert.deepEqual(toDeploymentSummary(row).findings, row.findings);

  const legacy = { ...row, findings: null };
  assert.equal(toDeploymentResponse(legacy).findings, null);
  assert.equal(toDeploymentSummary(legacy).findings, null);
});

test('orchestrator persists Atlas findings on the deployment row', async () => {
  let row = {
    id: 'dep_abcdef', appName: 'sample-app', environment: 'test', commitSha: 'a1b2c3d',
    requestedBy: 'test-suite', status: STATUS.PENDING, image: null, imageId: null,
    scanImageRef: null, port: null, containerId: null, reason: null,
    criticalCount: null, highCount: null, mediumCount: null, lowCount: null,
    restartCount: 0, repoUrl: null, branch: null, findings: null
  };
  const store = {
    getDeployment: () => ({ ...row }),
    updateDeployment: (id, changes) => {
      const parsed = { ...changes };
      if (typeof parsed.findings === 'string') parsed.findings = JSON.parse(parsed.findings);
      row = { ...row, ...parsed };
      return { ...row };
    }
  };
  const orchestrator = createOrchestrator({
    store,
    dockerRunner: {
      async buildImage() {},
      async getImageId() { return 'sha256:id'; },
      async runContainer() { return 'container-1'; },
      async stop() {},
      async inspect() { return { running: true }; },
      async getEnvironment() { return []; },
      async getLogs() { return []; }
    },
    atlasClient: {
      async scan() {
        return {
          verdict: 'BLOCKED',
          counts: { criticalCount: 1, highCount: 0, mediumCount: 0, lowCount: 0 },
          message: 'blocked',
          findings: [{ id: 'CVE-1', package: 'pkg', severity: 'CRITICAL', fixedVersion: '2.0' }]
        };
      },
      async getSecrets() { return { ok: true, secrets: {} }; }
    },
    config: { registryEnabled: false },
    healthCheck: async () => true,
    findPort: async () => 4001,
    healthTimeoutMs: 0,
    healthPollIntervalMs: 1,
    sleep: async () => {},
    proxy: { markHealthy() {}, forget() {} }
  });

  await orchestrator.runPipeline('dep_abcdef', {});
  assert.equal(row.status, STATUS.BLOCKED);
  assert.deepEqual(row.findings, [{ id: 'CVE-1', package: 'pkg', severity: 'CRITICAL', fixedVersion: '2.0' }]);
});
