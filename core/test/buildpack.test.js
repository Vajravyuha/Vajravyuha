const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const {
  createBuildpackRunner,
  classifyBuildpackFailure,
  cappedTail,
  buildMinimalEnv,
  BUILDER_IMAGE
} = require('../src/adapters/buildpackRunner');

// Build a fake execFile that records invocations and delegates to a handler.
function makeFakeExecFile(handler) {
  const calls = [];
  const execFile = (file, args, options, callback) => {
    calls.push({ file, args, options });
    Promise.resolve()
      .then(() => handler({ file, args, options }))
      .then(
        (result = {}) => callback(null, result.stdout || '', result.stderr || ''),
        (error) => callback(error, error && error.stdout ? error.stdout : '', error && error.stderr ? error.stderr : '')
      );
  };
  return { execFile, calls };
}

async function makeContextDir() {
  return fs.mkdtemp(path.join(os.tmpdir(), 'vajravyuha-pack-'));
}

// Verify the pack command line is exactly what Phase A specced.
test('buildImage invokes pack with --path, --builder and the repo directory', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => ({ stdout: 'Successfully built image' }));
  const runner = createBuildpackRunner({ execFile: fake.execFile });

  const result = await runner.buildImage(dir, 'vajravyuha/app:dep_1');
  assert.equal(result.strategy, 'buildpack');
  assert.equal(fake.calls.length, 1);
  assert.equal(fake.calls[0].file, 'pack');
  assert.deepEqual(fake.calls[0].args, [
    'build', 'vajravyuha/app:dep_1',
    '--path', dir,
    '--builder', BUILDER_IMAGE
  ]);
  assert.equal(BUILDER_IMAGE, 'paketobuildpacks/builder-jammy-base');
});

// Verify the child environment carries no secrets, only PATH/HOME/DOCKER_HOST.
test('buildImage passes a minimal environment to pack', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => ({}));
  const runner = createBuildpackRunner({ execFile: fake.execFile });

  process.env.CORE_API_KEY = 'secret-core-key';
  process.env.ATLAS_SERVICE_TOKEN = 'secret-atlas-token';
  process.env.DOCKER_HOST = 'unix:///custom.sock';
  try {
    await runner.buildImage(dir, 'tag');
  } finally {
    delete process.env.CORE_API_KEY;
    delete process.env.ATLAS_SERVICE_TOKEN;
    delete process.env.DOCKER_HOST;
  }
  const env = fake.calls[0].options.env;
  assert.equal(env.PATH, process.env.PATH);
  assert.equal(env.DOCKER_HOST, 'unix:///custom.sock');
  assert.equal(env.CORE_API_KEY, undefined);
  assert.equal(env.ATLAS_SERVICE_TOKEN, undefined);
});

// Verify the default timeout is 10 minutes and honors BUILD_TIMEOUT_MS otherwise.
test('buildImage uses a 10 minute default timeout and respects BUILD_TIMEOUT_MS', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => ({}));
  const runner = createBuildpackRunner({ execFile: fake.execFile });
  await runner.buildImage(dir, 'tag');
  assert.equal(fake.calls[0].options.timeout, 10 * 60 * 1000);

  const fake2 = makeFakeExecFile(async () => ({}));
  const custom = createBuildpackRunner({ execFile: fake2.execFile, timeoutMs: 1234 });
  await custom.buildImage(dir, 'tag');
  assert.equal(fake2.calls[0].options.timeout, 1234);
});

// A "no buildpack matched" failure maps to NO_BUILDPACK_MATCH.
test('pack detection failure maps to NO_BUILDPACK_MATCH', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => {
    const error = new Error('pack build failed');
    error.stderr = 'ERROR: No buildpacks participated in the build';
    throw error;
  });
  const runner = createBuildpackRunner({ execFile: fake.execFile });
  await assert.rejects(
    () => runner.buildImage(dir, 'tag'),
    (error) => error.reason === 'NO_BUILDPACK_MATCH'
  );
});

// A killed pack invocation maps to BUILD_TIMEOUT.
test('killed pack invocation maps to BUILD_TIMEOUT', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => {
    const error = new Error('pack build timed out');
    error.killed = true;
    error.signal = 'SIGTERM';
    throw error;
  });
  const runner = createBuildpackRunner({ execFile: fake.execFile });
  await assert.rejects(
    () => runner.buildImage(dir, 'tag'),
    (error) => error.reason === 'BUILD_TIMEOUT' && /timed out/i.test(error.message)
  );
});

// A generic pack failure maps to BUILD_FAILED and keeps the detail line.
test('generic pack failure maps to BUILD_FAILED with detail', async () => {
  const dir = await makeContextDir();
  const fake = makeFakeExecFile(async () => {
    const error = new Error('pack build failed');
    error.stderr = 'ERROR: buildpack build failed to run \nmore detail';
    throw error;
  });
  const runner = createBuildpackRunner({ execFile: fake.execFile });
  await assert.rejects(
    () => runner.buildImage(dir, 'tag'),
    (error) => error.reason === 'BUILD_FAILED' && /buildpack build failed/.test(error.message)
  );
});

// Long output is capped so logs and error messages stay bounded.
test('cappedTail keeps only the last bytes', () => {
  const big = 'x'.repeat(1024) + 'END';
  const capped = cappedTail(big, 16);
  assert.equal(capped.length, 16);
  assert.ok(capped.endsWith('END'));
});

// The classifier recognizes common buildpack detection phrasings.
test('classifyBuildpackFailure recognizes no-match phrasings', () => {
  for (const stderr of [
    'No buildpacks participated',
    'unable to detect the language',
    'could not detect an application',
    'failed to detect supported application'
  ]) {
    assert.equal(classifyBuildpackFailure({ stderr, stdout: '', timedOut: false }), 'NO_BUILDPACK_MATCH');
  }
  assert.equal(classifyBuildpackFailure({ stderr: 'compile error', stdout: '', timedOut: false }), 'BUILD_FAILED');
  assert.equal(classifyBuildpackFailure({ stderr: '', stdout: '', timedOut: true }), 'BUILD_TIMEOUT');
});

// buildMinimalEnv never forwards Core secrets.
test('buildMinimalEnv copies only PATH, HOME and DOCKER_HOST', () => {
  process.env.CORE_API_KEY = 'x';
  const env = buildMinimalEnv();
  assert.deepEqual(Object.keys(env).sort(), ['DOCKER_HOST', 'HOME', 'PATH'].filter((k) => env[k] !== undefined).sort());
  assert.equal(env.CORE_API_KEY, undefined);
  delete process.env.CORE_API_KEY;
});
