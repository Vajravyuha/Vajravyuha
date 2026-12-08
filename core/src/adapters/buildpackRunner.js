const path = require('node:path');
const fs = require('node:fs');
const { execFile } = require('node:child_process');

// Cloud Native Buildpacks builder used for repositories without a Dockerfile.
const BUILDER_IMAGE = 'paketobuildpacks/builder-jammy-base';

const DEFAULT_BUILD_TIMEOUT_MS = 10 * 60 * 1000;
const MAX_OUTPUT_BYTES = 128 * 1024; // keep the last 128 KB of pack output

// Build an Error that carries the short failure reason stored on the deployment.
function createBuildpackError(reason, message) {
  const error = new Error(message);
  error.reason = reason;
  error.code = reason;
  return error;
}

// Keep only the tail of a long output so logs and error messages stay bounded.
function cappedTail(text, maxBytes = MAX_OUTPUT_BYTES) {
  const buffer = Buffer.from(String(text || ''), 'utf8');
  if (buffer.length <= maxBytes) return buffer.toString('utf8');
  return buffer.subarray(buffer.length - maxBytes).toString('utf8');
}

// First non-empty line of text, shortened, for storage as a deployment reason.
function firstLine(text, maxLength = 300) {
  if (typeof text !== 'string') return '';
  const line = text.split(/\r?\n/).map((l) => l.trim()).find((l) => l.length > 0) || '';
  return line.slice(0, maxLength);
}

// Patterns in pack's output that mean "no buildpack wanted this source".
const NO_BUILDPACK_PATTERNS = [
  /no buildpacks? (participated|matched|detected)/i,
  /no buildpack/i,
  /unable to (detect|determine)/i,
  /could not detect/i,
  /no matching buildpacks?/i,
  /failed to detect/i,
  /detect the language/i,
  /unsupported (application|project|language)/i
];

// Classify a failed pack invocation into a stable machine-readable reason.
function classifyBuildpackFailure({ error, stderr, stdout, timedOut }) {
  if (timedOut) return 'BUILD_TIMEOUT';
  const combined = `${stderr || ''}\n${stdout || ''}`;
  if (NO_BUILDPACK_PATTERNS.some((pattern) => pattern.test(combined))) {
    return 'NO_BUILDPACK_MATCH';
  }
  return 'BUILD_FAILED';
}

// Build a minimal environment for the pack child process: no Core secrets.
function buildMinimalEnv() {
  const env = {
    PATH: process.env.PATH || '/usr/bin:/bin',
    HOME: process.env.HOME || '/tmp'
  };
  if (process.env.DOCKER_HOST) env.DOCKER_HOST = process.env.DOCKER_HOST;
  return env;
}

// Resolve the timeout from the environment, clamped to a sane range.
function resolveTimeout(raw) {
  const parsed = Number(raw);
  if (!Number.isFinite(parsed) || parsed <= 0) return DEFAULT_BUILD_TIMEOUT_MS;
  return Math.min(Math.max(Math.floor(parsed), 1000), 60 * 60 * 1000);
}

// Create the buildpack adapter with an injectable execFile for tests.
function createBuildpackRunner({
  execFile: execFileImpl = execFile,
  timeoutMs = resolveTimeout(process.env.BUILD_TIMEOUT_MS),
  maxOutputBytes = MAX_OUTPUT_BYTES,
  logger = console
} = {}) {
  // Build an OCI image from a source directory using Paketo buildpacks.
  async function buildImage(directory, tag) {
    if (!fs.existsSync(directory)) {
      throw createBuildpackError('BUILD_FAILED', `Build context does not exist: ${directory}`);
    }
    const args = ['build', tag, '--path', directory, '--builder', BUILDER_IMAGE];
    return new Promise((resolve, reject) => {
      execFileImpl(
        'pack',
        args,
        {
          env: buildMinimalEnv(),
          timeout: timeoutMs,
          maxBuffer: 4 * 1024 * 1024
        },
        (error, stdout, stderr) => {
          const cappedStdout = cappedTail(stdout, maxOutputBytes);
          const cappedStderr = cappedTail(stderr, maxOutputBytes);
          if (!error) {
            logger.info(`pack build succeeded for ${tag}`);
            resolve({ strategy: 'buildpack', output: cappedTail(`${cappedStdout}\n${cappedStderr}`, maxOutputBytes) });
            return;
          }
          const timedOut = Boolean(
            error.killed === true || error.signal === 'SIGTERM' || error.code === 'ETIMEDOUT'
          );
          const reason = classifyBuildpackFailure({ error, stderr: cappedStderr, stdout: cappedStdout, timedOut });
          const detail = firstLine(cappedStderr || cappedStdout || error.message || 'pack build failed');
          const message = timedOut
            ? `pack build timed out after ${Math.round(timeoutMs / 1000)} seconds`
            : `pack build failed (${reason}): ${detail || 'no output'}`;
          reject(createBuildpackError(reason, message));
        }
      );
    });
  }

  return { buildImage, BUILDER_IMAGE, DEFAULT_BUILD_TIMEOUT_MS };
}

module.exports = {
  createBuildpackRunner,
  classifyBuildpackFailure,
  cappedTail,
  buildMinimalEnv,
  BUILDER_IMAGE,
  DEFAULT_BUILD_TIMEOUT_MS,
  MAX_OUTPUT_BYTES
};
