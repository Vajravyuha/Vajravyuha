const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createStore } = require('../src/store/db');
const { STATUS } = require('../src/domain/states');

// Create a temporary SQLite store holding one RUNNING deployment.
function makeStoreWithRunningDeployment() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vajravyuha-heimdall-db-'));
  const dbPath = path.join(directory, 'core.db');
  const store = createStore(dbPath);
  store.createDeployment({
    id: 'dep_heimdall1',
    appName: 'sample-app',
    environment: 'test',
    commitSha: 'a1b2c3d',
    requestedBy: 'test-suite'
  });
  store.updateDeployment('dep_heimdall1', { status: STATUS.RUNNING, port: 4001 });
  return { store, directory };
}

function verdict(timestamp, overrides = {}) {
  return {
    deploymentId: 'dep_heimdall1',
    timestamp,
    verdict: 'UNCERTAIN',
    reason: 'model bundle not available/shipped; telemetry-only mode',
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

test('heimdall_verdicts table is created and verdicts round-trip', () => {
  const { store } = makeStoreWithRunningDeployment();
  try {
    const first = store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z'));
    assert.equal(first.inserted, true);
    const latest = store.getLatestHeimdallVerdict('dep_heimdall1');
    assert.equal(latest.verdict, 'UNCERTAIN');
    assert.equal(latest.modelVersion, 'unavailable');
    assert.deepEqual(latest.uncertaintyChecksFired, ['model_not_shipped']);
    assert.equal(latest.experimental, true);
    assert.equal(latest.advisory, true);
  } finally {
    store.close();
  }
});

test('duplicate deployment+timestamp verdict is absorbed idempotently', () => {
  const { store } = makeStoreWithRunningDeployment();
  try {
    assert.equal(store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z')).inserted, true);
    assert.equal(store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z', { reason: 'changed text' })).inserted, false);
    // The original row is retained, not overwritten.
    assert.equal(store.getLatestHeimdallVerdict('dep_heimdall1').reason, verdict('2026-11-28T10:41:35Z').reason);
  } finally {
    store.close();
  }
});

test('latest verdict wins by timestamp; INFECTED leaves deployment RUNNING', () => {
  const { store } = makeStoreWithRunningDeployment();
  try {
    store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z', { verdict: 'UNCERTAIN' }));
    store.insertHeimdallVerdict(verdict('2026-11-28T10:42:35Z', {
      verdict: 'INFECTED',
      reason: 'calibrated probability versus alert threshold',
      infectedProbability: 0.99,
      thresholdUsed: 0.8
    }));
    const latest = store.getLatestHeimdallVerdict('dep_heimdall1');
    assert.equal(latest.verdict, 'INFECTED');
    assert.equal(latest.infectedProbability, 0.99);
    // Heimdall never touches deployment status.
    assert.equal(store.getDeployment('dep_heimdall1').status, STATUS.RUNNING);
  } finally {
    store.close();
  }
});

test('verdict for an unknown deployment fails the foreign key constraint', () => {
  const { store } = makeStoreWithRunningDeployment();
  try {
    assert.throws(() => store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z', {
      deploymentId: 'dep_does_not_exist'
    })));
  } finally {
    store.close();
  }
});

test('a legacy core.db without heimdall_verdicts is migrated on open', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vajravyuha-heimdall-legacy-'));
  const dbPath = path.join(directory, 'core.db');
  // Pre-create a minimal deployments table (no heimdall_verdicts) to simulate an old core.db.
  const Database = require('better-sqlite3');
  const database = new Database(dbPath);
  database.exec(`
    CREATE TABLE deployments (
      id TEXT PRIMARY KEY,
      app_name TEXT NOT NULL,
      environment TEXT NOT NULL,
      commit_sha TEXT NOT NULL,
      requested_by TEXT NOT NULL DEFAULT 'core',
      status TEXT NOT NULL,
      restart_count INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
  `);
  database.close();

  const store = createStore(dbPath);
  try {
    store.createDeployment({
      id: 'dep_after_migration',
      appName: 'sample-app',
      environment: 'test',
      commitSha: 'a1b2c3d',
      requestedBy: 'test-suite'
    });
    assert.equal(store.insertHeimdallVerdict(verdict('2026-11-28T10:41:35Z', {
      deploymentId: 'dep_after_migration'
    })).inserted, true);
  } finally {
    store.close();
  }
});
