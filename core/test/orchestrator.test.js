const test = require('node:test');
const assert = require('node:assert/strict');
const { STATUS, IN_PROGRESS } = require('../src/domain/states');
const { createOrchestrator } = require('../src/services/orchestrator');

// Create a small in-memory deployment store for service-level tests.
function makeStore(overrides = {}) {
  let row = {
    id: 'dep_abcdef',
    appName: 'sample-app',
    environment: 'test',
    commitSha: 'a1b2c3d',
    requestedBy: 'test-suite',
    status: STATUS.PENDING,
    image: null,
    imageId: null,
    scanImageRef: null,
    port: null,
    containerId: null,
    reason: null,
    criticalCount: null,
    highCount: null,
    mediumCount: null,
    lowCount: null,
    restartCount: 0,
    repoUrl: null,
    branch: null,
    ...overrides
  };
  return {
    getDeployment: () => ({ ...row }),
    updateDeployment: (id, changes) => {
      assert.equal(id, row.id);
      row = { ...row, ...changes };
      return { ...row };
    }
  };
}

// Create fake Docker and Atlas adapters with optional test overrides.
function makeDependencies(overrides = {}) {
  const calls = { build: 0, imageId: 0, run: 0, stop: 0, secrets: 0, env: null };
  const store = overrides.store || makeStore();
  const dockerRunner = {
    async buildImage() { calls.build += 1; },
    async getImageId() { calls.imageId += 1; return 'sha256:immutable-image-id'; },
    async pushImage() { return `${'a'.repeat(64)}`; },
    async runContainer(options) {
      calls.run += 1;
      calls.env = options.env;
      if (overrides.runContainer) return overrides.runContainer(options);
      return 'container-123';
    },
    async stop() { calls.stop += 1; },
    async inspect() { return { running: true }; },
    async getEnvironment() { return []; },
    async getLogs() { return []; },
    ...overrides.dockerRunner
  };
  const atlasClient = {
    async scan() { return { verdict: 'PASSED' }; },
    async getSecrets() {
      calls.secrets += 1;
      return { ok: true, secrets: {} };
    },
    ...overrides.atlasClient
  };
  const proxy = { markHealthy() {}, forget() {} };
  // Git is never called unless a test deploys from a repository URL.
  const gitService = overrides.gitService || {
    async cloneRepo() { throw new Error('cloneRepo must not be called in this test'); },
    async removeWorkspace() { return true; }
  };
  const orchestrator = createOrchestrator({
    store,
    dockerRunner,
    atlasClient,
    gitService,
    config: { registryEnabled: false },
    healthCheck: async () => true,
    findPort: async () => 4001,
    healthTimeoutMs: 0,
    healthPollIntervalMs: 1,
    sleep: async () => {},
    proxy,
    ...(overrides.buildpackRunner ? { buildpackRunner: overrides.buildpackRunner } : {}),
    ...(overrides.healthCheck ? { healthCheck: overrides.healthCheck } : {}),
    ...overrides.orchestratorOptions
  });
  return { store, dockerRunner, atlasClient, orchestrator, calls };
}

// Verify a successful scan builds and starts the immutable image as RUNNING.
test('PASSED scan leads to RUNNING', async () => {
  const { store, orchestrator, calls } = makeDependencies();
  await orchestrator.runPipeline('dep_abcdef', { envVars: { GREETING: 'hello' } });
  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.RUNNING);
  assert.equal(row.image, 'vajravyuha/sample-app:dep_abcdef');
  assert.equal(row.imageId, 'sha256:immutable-image-id');
  assert.equal(row.port, 4001);
  assert.equal(row.containerId, 'container-123');
  assert.equal(calls.build, 1);
  assert.equal(calls.imageId, 2);
  assert.equal(calls.run, 1);
  assert.equal(calls.env.GREETING, 'hello');
});

// Verify a BLOCKED verdict is stored and never starts a container.
test('BLOCKED scan stops before container start', async () => {
  const { store, orchestrator, calls } = makeDependencies({
    atlasClient: {
      async scan() {
        return {
          verdict: 'BLOCKED',
          counts: { criticalCount: 1, highCount: 2, mediumCount: 3, lowCount: 5 },
          message: 'Policy blocked this deployment'
        };
      }
    }
  });
  await orchestrator.runPipeline('dep_abcdef');
  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.BLOCKED);
  assert.equal(row.criticalCount, 1);
  assert.equal(row.lowCount, 5);
  assert.equal(calls.run, 0);
});

// Verify an Atlas ERROR stores its code and never starts a container.
test('Atlas ERROR gives FAILED', async () => {
  const { store, orchestrator, calls } = makeDependencies({
    atlasClient: { async scan() { return { verdict: 'ERROR', code: 'IMAGE_UNSCANNABLE' }; } }
  });
  await orchestrator.runPipeline('dep_abcdef');
  assert.equal(store.getDeployment('dep_abcdef').status, STATUS.FAILED);
  assert.equal(store.getDeployment('dep_abcdef').reason, 'IMAGE_UNSCANNABLE');
  assert.equal(calls.run, 0);
});

// Verify a thrown build error becomes a redacted FAILED reason rather than a stuck status.
test('exceptions become FAILED and redact request environment values', async () => {
  const privateValue = 'failure-message-secret-value';
  const { store, orchestrator } = makeDependencies({
    dockerRunner: {
      async buildImage() { throw new Error(`build failed: ${privateValue}`); }
    }
  });
  await orchestrator.runPipeline('dep_abcdef', { envVars: { PRIVATE_SETTING: privateValue } });
  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.FAILED);
  assert.equal(row.reason.includes(privateValue), false);
  assert.equal(IN_PROGRESS.includes(row.status), false);
});

// Verify a secrets lookup failure blocks container creation with the required reason prefix.
test('useSecrets failure gives FAILED and never starts the container', async () => {
  const { store, orchestrator, calls } = makeDependencies({
    atlasClient: {
      async getSecrets() {
        calls.secrets += 1;
        return { ok: false, code: 'APPLICATION_NOT_FOUND', message: 'Not found' };
      }
    }
  });
  await orchestrator.runPipeline('dep_abcdef', { useSecrets: true });
  assert.equal(store.getDeployment('dep_abcdef').status, STATUS.FAILED);
  assert.equal(store.getDeployment('dep_abcdef').reason, 'SECRETS_APPLICATION_NOT_FOUND');
  assert.equal(calls.run, 0);
});

// Verify the pipeline never calls Atlas secrets when useSecrets is false.
test('useSecrets false never calls getSecrets', async () => {
  const { store, orchestrator, calls } = makeDependencies();
  await orchestrator.runPipeline('dep_abcdef', { useSecrets: false });
  assert.equal(store.getDeployment('dep_abcdef').status, STATUS.RUNNING);
  assert.equal(calls.secrets, 0);
});

// Verify Atlas secrets override same-named envVars and are not persisted in the row or logs.
test('secrets win env clashes and are redacted from reasons and console output', async () => {
  const secretValue = 'private-atlas-secret-value';
  const original = {
    info: console.info,
    warn: console.warn,
    error: console.error,
    log: console.log
  };
  const captured = [];
  console.info = (...args) => captured.push(args.join(' '));
  console.warn = (...args) => captured.push(args.join(' '));
  console.error = (...args) => captured.push(args.join(' '));
  console.log = (...args) => captured.push(args.join(' '));

  try {
    const { store, orchestrator, calls } = makeDependencies({
      atlasClient: {
        async getSecrets() {
          calls.secrets += 1;
          return { ok: true, secrets: { COLLISION: secretValue, DATABASE_PASSWORD: secretValue } };
        }
      },
      dockerRunner: {
        async runContainer(options) {
          calls.run += 1;
          calls.env = options.env;
          throw new Error(`container failure: ${secretValue}`);
        }
      }
    });
    await orchestrator.runPipeline('dep_abcdef', {
      useSecrets: true,
      envVars: { COLLISION: 'non-secret-value', VISIBLE_SETTING: 'hello' }
    });
    assert.equal(calls.env.COLLISION, secretValue);
    assert.equal(calls.env.VISIBLE_SETTING, 'hello');
    assert.equal(store.getDeployment('dep_abcdef').status, STATUS.FAILED);
    assert.equal(JSON.stringify(store.getDeployment('dep_abcdef')).includes(secretValue), false);
    assert.equal(captured.join('\n').includes(secretValue), false);
  } finally {
    console.info = original.info;
    console.warn = original.warn;
    console.error = original.error;
    console.log = original.log;
  }
});

// Verify logs redact Docker environment names and values and return only the last one hundred lines.
test('getLogs redacts container environment values', async () => {
  const secretValue = 'log-only-secret-value';
  const { store, orchestrator, dockerRunner } = makeDependencies();
  store.updateDeployment('dep_abcdef', { containerId: 'container-123' });
  dockerRunner.getEnvironment = async () => [`PASSWORD=${secretValue}`];
  dockerRunner.getLogs = async () => [
    ...Array.from({ length: 104 }, (_, index) => `line-${index}`),
    `PASSWORD=${secretValue}`
  ];
  const lines = await orchestrator.getLogs('dep_abcdef');
  assert.equal(lines.length, 100);
  assert.equal(lines.at(-1), '[REDACTED]=[REDACTED]');
  assert.equal(lines.join('\\n').includes(secretValue), false);
});

// Verify a changed tag after scanning fails before any container is created.
test('mutable tag changes after scan fail closed', async () => {
  let imageIdCall = 0;
  const { store, orchestrator, calls } = makeDependencies({
    dockerRunner: {
      async getImageId() {
        imageIdCall += 1;
        return imageIdCall === 1 ? 'sha256:first' : 'sha256:changed';
      }
    }
  });
  await orchestrator.runPipeline('dep_abcdef');
  assert.equal(store.getDeployment('dep_abcdef').status, STATUS.FAILED);
  assert.equal(store.getDeployment('dep_abcdef').reason, 'IMAGE_CHANGED_AFTER_SCAN');
  assert.equal(calls.run, 0);
});

// Create a fake git service that records calls and returns one checkout directory.
function makeFakeGit({ sha = 'f00dbabe1234567890abcdef1234567890abcdef', fail = null, hasDockerfile = true } = {}) {
  const calls = { clone: [], removed: [] };
  return {
    calls,
    async cloneRepo(repoUrl, branch, deployId) {
      calls.clone.push({ repoUrl, branch, deployId });
      if (fail) throw fail;
      return { dir: `/tmp/workspaces/${deployId}`, commitSha: sha, hasDockerfile };
    },
    async removeWorkspace(deployId) {
      calls.removed.push(deployId);
      return true;
    }
  };
}

// Verify a repository deployment clones, builds the checkout and sends the cloned SHA to Atlas.
test('repository deployment builds the clone and scans the cloned SHA', async () => {
  const sha = 'f00dbabe1234567890abcdef1234567890abcdef';
  const git = makeFakeGit({ sha });
  const built = [];
  let scannedSha = null;
  const { store, orchestrator, calls } = makeDependencies({
    store: makeStore({ repoUrl: 'https://github.com/example/app.git', branch: 'main', commitSha: '' }),
    gitService: git,
    dockerRunner: {
      async buildImage(directory, tag) {
        calls.build += 1;
        built.push({ directory, tag });
      }
    },
    atlasClient: {
      async scan(request) {
        scannedSha = request.commitSha;
        return { verdict: 'PASSED' };
      }
    }
  });

  await orchestrator.runPipeline('dep_abcdef', {
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main'
  });

  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.RUNNING);
  assert.equal(row.commitSha, sha);
  assert.equal(scannedSha, sha);
  assert.deepEqual(git.calls.clone, [{
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main',
    deployId: 'dep_abcdef'
  }]);
  assert.equal(built.length, 1);
  assert.equal(built[0].directory, '/tmp/workspaces/dep_abcdef');
  assert.deepEqual(git.calls.removed, ['dep_abcdef']);
});

// Verify a clone failure ends FAILED with the reason, removes the workspace and never builds.
test('clone failure ends FAILED and removes the workspace', async () => {
  const failure = Object.assign(new Error('fatal: repository not found'), { reason: 'CLONE_FAILED' });
  const git = makeFakeGit({ fail: failure });
  const { store, orchestrator, calls } = makeDependencies({
    store: makeStore({ repoUrl: 'https://github.com/example/app.git', branch: 'main', commitSha: '' }),
    gitService: git
  });

  await orchestrator.runPipeline('dep_abcdef', {
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main'
  });

  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.FAILED);
  assert.equal(row.reason, 'CLONE_FAILED');
  assert.equal(calls.build, 0);
  assert.equal(calls.run, 0);
  assert.equal(IN_PROGRESS.includes(row.status), false);
  assert.deepEqual(git.calls.removed, ['dep_abcdef']);
});

// Verify a repository without a Dockerfile goes through the buildpack path and reaches RUNNING.
test('repository without Dockerfile is built with buildpacks', async () => {
  const git = makeFakeGit({ sha: 'b'.repeat(40), hasDockerfile: false });
  const buildpackCalls = [];
  const { store, orchestrator, calls } = makeDependencies({
    store: makeStore({ repoUrl: 'https://github.com/example/app.git', branch: 'main', commitSha: '' }),
    gitService: git,
    buildpackRunner: {
      async buildImage(directory, tag) {
        buildpackCalls.push({ directory, tag });
        return { strategy: 'buildpack' };
      }
    }
  });

  await orchestrator.runPipeline('dep_abcdef', {
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main'
  });

  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.RUNNING);
  assert.equal(calls.build, 0, 'docker build path must not run');
  assert.equal(buildpackCalls.length, 1);
  assert.equal(buildpackCalls[0].tag, 'vajravyuha/sample-app:dep_abcdef');
});

// Verify a buildpack failure is stored with the buildpack reason and removes the image tag.
test('buildpack failure ends FAILED with NO_BUILDPACK_MATCH and removes the image', async () => {
  const git = makeFakeGit({ sha: 'c'.repeat(40), hasDockerfile: false });
  const removed = [];
  const failure = Object.assign(new Error('no buildpack matched'), { reason: 'NO_BUILDPACK_MATCH' });
  const { store, orchestrator, calls } = makeDependencies({
    store: makeStore({ repoUrl: 'https://github.com/example/app.git', branch: 'main', commitSha: '' }),
    gitService: git,
    buildpackRunner: { async buildImage() { throw failure; } },
    dockerRunner: {
      async removeImage(tag) { removed.push(tag); return true; }
    }
  });

  await orchestrator.runPipeline('dep_abcdef', {
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main'
  });

  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.FAILED);
  assert.equal(row.reason, 'NO_BUILDPACK_MATCH');
  assert.equal(calls.build, 0);
  assert.deepEqual(removed, ['vajravyuha/sample-app:dep_abcdef']);
});

// Verify the container environment always carries PORT=3000.
test('runContainer environment always carries PORT=3000', async () => {
  const { calls, orchestrator } = makeDependencies();
  await orchestrator.runPipeline('dep_abcdef', { envVars: { GREETING: 'hi' } });
  assert.equal(calls.env.PORT, '3000');
  assert.equal(calls.env.GREETING, 'hi');
});

// Verify a configurable containerPort flows into PORT and reaches runContainer.
test('containerPort from the deployment is used for PORT and runContainer', async () => {
  let captured = null;
  const { calls, orchestrator } = makeDependencies({
    store: makeStore({ containerPort: 8080 }),
    runContainer: async (options) => { captured = options; return 'container-123'; }
  });
  await orchestrator.runPipeline('dep_abcdef', {});
  assert.equal(calls.env.PORT, '8080');
  assert.equal(captured.containerPort, 8080);
});

// Verify the default stays 3000 when no port is requested.
test('containerPort defaults to 3000', async () => {
  let captured = null;
  const { calls, orchestrator } = makeDependencies({
    runContainer: async (options) => { captured = options; return 'container-123'; }
  });
  await orchestrator.runPipeline('dep_abcdef', {});
  assert.equal(calls.env.PORT, '3000');
  assert.equal(captured.containerPort, 3000);
});

// Verify a build failure still removes the cloned workspace.
test('a failed build still removes the workspace', async () => {
  const git = makeFakeGit();
  const { store, orchestrator } = makeDependencies({
    store: makeStore({ repoUrl: 'https://github.com/example/app.git', branch: 'main', commitSha: '' }),
    gitService: git,
    dockerRunner: {
      async buildImage() { throw new Error('Docker build failed'); }
    }
  });

  await orchestrator.runPipeline('dep_abcdef', {
    repoUrl: 'https://github.com/example/app.git',
    branch: 'main'
  });

  assert.equal(store.getDeployment('dep_abcdef').status, STATUS.FAILED);
  assert.deepEqual(git.calls.removed, ['dep_abcdef']);
});

// Verify a failed health check distinguishes APP_EXITED from other failures.
test('health failure with a stopped container is APP_EXITED', async () => {
  const { store, orchestrator } = makeDependencies({
    healthCheck: async () => false,
    dockerRunner: {
      async inspect() { return { running: false, state: 'exited', id: 'container-123', labels: {} }; }
    }
  });
  await orchestrator.runPipeline('dep_abcdef', {});
  const row = store.getDeployment('dep_abcdef');
  assert.equal(row.status, STATUS.FAILED);
  assert.match(row.reason, /^APP_EXITED/);
});
