const Database = require('better-sqlite3');
const { STATUS } = require('../domain/states');
const { parseFindings } = require('../utils/findings');

const COLUMN_NAMES = Object.freeze({
  appName: 'app_name',
  environment: 'environment',
  commitSha: 'commit_sha',
  repoUrl: 'repo_url',
  branch: 'branch',
  requestedBy: 'requested_by',
  status: 'status',
  image: 'image',
  imageId: 'image_id',
  scanImageRef: 'scan_image_ref',
  port: 'port',
  containerId: 'container_id',
  reason: 'reason',
  containerPort: 'container_port',
  healthPath: 'health_path',
  criticalCount: 'critical_count',
  highCount: 'high_count',
  mediumCount: 'medium_count',
  lowCount: 'low_count',
  restartCount: 'restart_count',
  findings: 'findings',
  createdAt: 'created_at',
  updatedAt: 'updated_at'
});

// Convert a database row to the camel-case shape used by Core services.
function mapRow(row) {
  if (!row) return null;
  return {
    id: row.id,
    appName: row.app_name,
    environment: row.environment,
    commitSha: row.commit_sha,
    repoUrl: row.repo_url,
    branch: row.branch,
    requestedBy: row.requested_by,
    status: row.status,
    image: row.image,
    imageId: row.image_id,
    scanImageRef: row.scan_image_ref,
    port: row.port,
    containerPort: row.container_port,
    healthPath: row.health_path,
    containerId: row.container_id,
    reason: row.reason,
    criticalCount: row.critical_count,
    highCount: row.high_count,
    mediumCount: row.medium_count,
    lowCount: row.low_count,
    restartCount: row.restart_count,
    findings: parseFindings(row.findings),
    createdAt: row.created_at,
    updatedAt: row.updated_at
  };
}

// Open SQLite and expose the small set of deployment-store operations Core needs.
function createStore(dbPath) {
  const database = new Database(dbPath);
  database.pragma('journal_mode = WAL');
  database.pragma('foreign_keys = ON');
  database.exec(`
    CREATE TABLE IF NOT EXISTS deployments (
      id TEXT PRIMARY KEY,
      app_name TEXT NOT NULL,
      environment TEXT NOT NULL,
      commit_sha TEXT NOT NULL,
      repo_url TEXT,
      branch TEXT,
      requested_by TEXT NOT NULL DEFAULT 'core',
      status TEXT NOT NULL CHECK (status IN (
        '${STATUS.PENDING}', '${STATUS.BUILDING}', '${STATUS.SCANNING}',
        '${STATUS.STARTING}', '${STATUS.RUNNING}', '${STATUS.BLOCKED}',
        '${STATUS.FAILED}', '${STATUS.STOPPED}'
      )),
      image TEXT,
      image_id TEXT,
      scan_image_ref TEXT,
      port INTEGER,
      container_port INTEGER,
      container_id TEXT,
      reason TEXT,
      critical_count INTEGER,
      high_count INTEGER,
      medium_count INTEGER,
      low_count INTEGER,
      restart_count INTEGER NOT NULL DEFAULT 0,
      findings TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS deployments_status_created_idx
      ON deployments(status, created_at);
    CREATE TABLE IF NOT EXISTS heimdall_verdicts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      deployment_id TEXT NOT NULL REFERENCES deployments(id),
      timestamp TEXT NOT NULL,
      verdict TEXT NOT NULL CHECK (verdict IN ('CLEAN', 'INFECTED', 'UNCERTAIN')),
      reason TEXT NOT NULL,
      infected_probability REAL,
      threshold_used REAL,
      total_syscalls INTEGER NOT NULL DEFAULT 0,
      model_version TEXT NOT NULL,
      experimental INTEGER NOT NULL CHECK (experimental = 1),
      advisory INTEGER NOT NULL CHECK (advisory = 1),
      window_seconds REAL,
      uncertainty_checks_fired TEXT NOT NULL DEFAULT '[]',
      created_at TEXT NOT NULL,
      UNIQUE (deployment_id, timestamp)
    );
    CREATE INDEX IF NOT EXISTS heimdall_verdicts_deployment_idx
      ON heimdall_verdicts(deployment_id, id DESC);
  `);

  // Add the repository columns to a core.db file that was created by an older Core.
  const existingColumns = new Set(
    database.prepare('PRAGMA table_info(deployments)').all().map((column) => column.name)
  );
  if (!existingColumns.has(COLUMN_NAMES.repoUrl)) {
    database.exec(`ALTER TABLE deployments ADD COLUMN ${COLUMN_NAMES.repoUrl} TEXT`);
  }
  if (!existingColumns.has(COLUMN_NAMES.branch)) {
    database.exec(`ALTER TABLE deployments ADD COLUMN ${COLUMN_NAMES.branch} TEXT`);
  }
  if (!existingColumns.has(COLUMN_NAMES.findings)) {
    database.exec(`ALTER TABLE deployments ADD COLUMN ${COLUMN_NAMES.findings} TEXT`);
  }
  if (!existingColumns.has(COLUMN_NAMES.containerPort)) {
    database.exec(`ALTER TABLE deployments ADD COLUMN ${COLUMN_NAMES.containerPort} INTEGER`);
  }
  if (!existingColumns.has(COLUMN_NAMES.healthPath)) {
    database.exec(`ALTER TABLE deployments ADD COLUMN ${COLUMN_NAMES.healthPath} TEXT`);
  }

  const insert = database.prepare(`
    INSERT INTO deployments (
      id, app_name, environment, commit_sha, repo_url, branch, requested_by, status,
      container_port, health_path, restart_count, created_at, updated_at
    ) VALUES (
      @id, @appName, @environment, @commitSha, @repoUrl, @branch, @requestedBy, @status,
      @containerPort, @healthPath, 0, @createdAt, @updatedAt
    )
  `);
  const selectById = database.prepare('SELECT * FROM deployments WHERE id = ?');
  const selectRunning = database.prepare(
    "SELECT * FROM deployments WHERE status = 'RUNNING' ORDER BY created_at DESC, rowid DESC LIMIT 1"
  );
  const selectInProgress = database.prepare(
    "SELECT * FROM deployments WHERE status IN ('PENDING', 'BUILDING', 'SCANNING', 'STARTING', 'RUNNING')"
  );
  const selectByStatus = database.prepare('SELECT * FROM deployments WHERE status = ?');
  const selectRecent = database.prepare(
    'SELECT * FROM deployments ORDER BY created_at DESC, rowid DESC LIMIT ?'
  );

  // Insert a new deployment in PENDING before its pipeline is started.
  function createDeployment(deployment) {
    const now = new Date().toISOString();
    insert.run({
      id: deployment.id,
      appName: deployment.appName,
      environment: deployment.environment,
      commitSha: deployment.commitSha || '',
      repoUrl: deployment.repoUrl || null,
      branch: deployment.branch || null,
      containerPort: deployment.containerPort || null,
      healthPath: deployment.healthPath || null,
      requestedBy: deployment.requestedBy || 'core',
      status: STATUS.PENDING,
      createdAt: now,
      updatedAt: now
    });
    return getDeployment(deployment.id);
  }

  // Read one deployment by ID without exposing any request environment variables.
  function getDeployment(id) {
    return mapRow(selectById.get(id));
  }

  // Update only known deployment columns and always refresh updated_at.
  function updateDeployment(id, changes) {
    const entries = Object.entries(changes || {})
      .filter(([key]) => key !== 'id' && key !== 'createdAt' && COLUMN_NAMES[key]);
    const values = new Map(entries);
    values.set('updatedAt', new Date().toISOString());
    const assignments = [...values.keys()]
      .map((key) => `${COLUMN_NAMES[key]} = @${key}`)
      .join(', ');
    const parameters = Object.fromEntries(values);
    parameters.id = id;
    database.prepare(`UPDATE deployments SET ${assignments} WHERE id = @id`).run(parameters);
    return getDeployment(id);
  }

  // Return the most recently created deployment that is currently RUNNING.
  function getLatestRunningDeployment() {
    return mapRow(selectRunning.get());
  }

  // Return deployments that need boot recovery or supervisor checks.
  function getInProgressDeployments() {
    return selectInProgress.all().map(mapRow);
  }

  // Return all deployments with one status for supervisor processing.
  function getDeploymentsByStatus(status) {
    return selectByStatus.all(status).map(mapRow);
  }

  // Return the newest deployments first, without ever exposing request environment values.
  function listDeployments(limit = 20) {
    const requested = Number(limit);
    const safeLimit = Number.isInteger(requested) ? Math.min(Math.max(requested, 1), 100) : 20;
    return selectRecent.all(safeLimit).map(mapRow);
  }

  const insertVerdict = database.prepare(`
    INSERT INTO heimdall_verdicts (
      deployment_id, timestamp, verdict, reason, infected_probability, threshold_used,
      total_syscalls, model_version, experimental, advisory, window_seconds,
      uncertainty_checks_fired, created_at
    ) VALUES (
      @deploymentId, @timestamp, @verdict, @reason, @infectedProbability, @thresholdUsed,
      @totalSyscalls, @modelVersion, 1, 1, @windowSeconds,
      @uncertaintyChecksFired, @createdAt
    )
    ON CONFLICT (deployment_id, timestamp) DO NOTHING
  `);
  const selectLatestVerdict = database.prepare(
    'SELECT * FROM heimdall_verdicts WHERE deployment_id = ? ORDER BY timestamp DESC, id DESC LIMIT 1'
  );

  // Convert a verdict row to the camel-case shape used by the API.
  function mapVerdictRow(row) {
    if (!row) return null;
    let fired = [];
    try {
      const parsed = JSON.parse(row.uncertainty_checks_fired || '[]');
      if (Array.isArray(parsed)) fired = parsed.filter((entry) => typeof entry === 'string');
    } catch {
      fired = [];
    }
    return {
      deploymentId: row.deployment_id,
      timestamp: row.timestamp,
      verdict: row.verdict,
      reason: row.reason,
      infectedProbability: row.infected_probability,
      thresholdUsed: row.threshold_used,
      totalSyscalls: row.total_syscalls,
      modelVersion: row.model_version,
      experimental: true,
      advisory: true,
      windowSeconds: row.window_seconds,
      uncertaintyChecksFired: fired,
      createdAt: row.created_at
    };
  }

  // Insert a verdict idempotently on (deployment_id, timestamp).
  // Returns { inserted: boolean }.
  function insertHeimdallVerdict(verdict) {
    const result = insertVerdict.run({
      deploymentId: verdict.deploymentId,
      timestamp: verdict.timestamp,
      verdict: verdict.verdict,
      reason: verdict.reason,
      infectedProbability: verdict.infectedProbability ?? null,
      thresholdUsed: verdict.thresholdUsed ?? null,
      totalSyscalls: verdict.totalSyscalls,
      modelVersion: verdict.modelVersion,
      windowSeconds: verdict.windowSeconds ?? null,
      uncertaintyChecksFired: JSON.stringify(Array.isArray(verdict.uncertaintyChecksFired)
        ? verdict.uncertaintyChecksFired.map(String).slice(0, 10)
        : []),
      createdAt: new Date().toISOString()
    });
    return { inserted: result.changes === 1 };
  }

  // Return the most recent verdict for one deployment, or null.
  function getLatestHeimdallVerdict(deploymentId) {
    return mapVerdictRow(selectLatestVerdict.get(deploymentId));
  }

  // Close the SQLite connection during a graceful Core shutdown.
  function close() {
    database.close();
  }

  return {
    createDeployment,
    getDeployment,
    updateDeployment,
    getLatestRunningDeployment,
    getInProgressDeployments,
    getDeploymentsByStatus,
    listDeployments,
    insertHeimdallVerdict,
    getLatestHeimdallVerdict,
    close
  };
}

module.exports = { createStore };
