// Manual integration smoke (not part of `npm test`):
//   Core heimdall routes + real temporary SQLite store, driven by
//   `heimdall watch` (python) with injected fake collector collaborators.
//   No Docker, no eBPF, loopback only. Exits non-zero on failure.
//   Run: node scripts/heimdall-e2e.js
// Real Core heimdall routes + real SQLite store on a temp port,
// driven by heimdall watch (python) with injected fake collector collaborators.
// No Docker, no eBPF, no network beyond loopback.
const http = require('node:http');
const express = require('express');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFile } = require('node:child_process');
const { createRoutes } = require('/home/user/nexus/core/src/api/routes');
const { createStore } = require('/home/user/nexus/core/src/store/db');

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'heimdall-e2e-'));
  const store = createStore(path.join(dir, 'core.db'));
  store.createDeployment({ id: 'dep_e2e1', appName: 'e2e-app', environment: 'test', commitSha: 'cafe1234', requestedBy: 'smoke' });
  store.updateDeployment('dep_e2e1', { status: 'RUNNING', port: 4999 });
  const config = { coreApiKey: 'e2e-key', allowedApps: null, frontendOrigin: 'http://localhost:5173', port: 0, proxyPort: 0, apiHost: '127.0.0.1' };
  const orchestrator = { async stop() { return null; }, async getLogs() { return []; } };
  const atlasClient = { async checkStatus() { return true; }, async putSecrets() { return { ok: true }; } };
  const app = express();
  app.use('/', createRoutes({ store, orchestrator, atlasClient, config }));
  const server = http.createServer(app);
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  console.log(`core-under-test listening on 127.0.0.1:${port}`);

  const py = `
import json, sys, time
from pathlib import Path
from heimdall.watch import WatchConfig, CoreClient, observe_deployment

class FakeClock:
    def __init__(self): self.t = time.time()
    def __call__(self): return self.t
    def advance(self, s): self.t += s

clock = FakeClock()

class FakeBpf:
    def cleanup(self): pass

# Fake counter stream: baseline zeros, then growing counts.
_state = {"extra": 0}
def fake_attach(cgroup_id):
    return FakeBpf()
def fake_read(bpf):
    _state["extra"] += 120
    return {0: _state["extra"], 9: _state["extra"] // 2, 1: 10}  # read, mmap, write
def fake_cgroup_path(container_id, root=None):
    return Path("/fake/cgroup/scope")
def fake_sleep(seconds):
    clock.advance(seconds)

import heimdall.collector as collector
collector.require_cgroup_v2 = lambda: Path("/fake")
collector.cgroup_id = lambda path: 12345

env = {
    "CORE_URL": f"http://127.0.0.1:${port}",
    "CORE_API_KEY": "e2e-key",
    "WATCH_WINDOW_SECONDS": "5",
    "WATCH_INTERVAL_SECONDS": "1",
    "HEIMDALL_ARTIFACTS": "/nonexistent-artifacts-dir",  # gate unmet -> telemetry-only
}
cfg = WatchConfig(env)
client = CoreClient(cfg.core_url, cfg.core_api_key)
verdict = observe_deployment(
    "dep_e2e1",
    core=client,
    config=cfg,
    attach_counter_fn=fake_attach,
    read_counts_fn=fake_read,
    cgroup_path_fn=fake_cgroup_path,
    container_id_fn=lambda: "a" * 64,
    sleep_fn=fake_sleep,
    now_fn=clock,
)
print("VERDICT:", json.dumps(verdict, indent=2))
print("LIST_BEFORE:", json.dumps(client.list_deployments())[:200])
`;
  const pythonOut = await new Promise((resolve, reject) => {
    execFile('python3', ['-c', py], { cwd: '/home/user/nexus', encoding: 'utf8', timeout: 60000 }, (error, stdout, stderr) => {
      if (error) { console.error('watch failed:', stdout, stderr); reject(error); } else resolve(stdout);
    });
  });
  console.log(pythonOut);

  const getRes = await fetch(`http://127.0.0.1:${port}/deployments/dep_e2e1/heimdall`, { headers: { 'X-API-Key': 'e2e-key' } });
  const payload = await getRes.json();
  console.log('GET /deployments/dep_e2e1/heimdall ->', getRes.status);
  console.log('  verdict:', payload.verdict && `${payload.verdict.verdict} (${payload.verdict.modelVersion})`);
  console.log('  snapshots retained:', payload.telemetry.length);
  console.log('  snapshot[0]:', JSON.stringify(payload.telemetry[0]));
  console.log('  disclaimer:', payload.disclaimer.slice(0, 60));
  const depRes = await fetch(`http://127.0.0.1:${port}/deployments/dep_e2e1`, { headers: { 'X-API-Key': 'e2e-key' } });
  const dep = await depRes.json();
  console.log('  deployment status after INFECTED-capable flow:', dep.status);

  store.close(); server.close(); process.exit(0);
})().catch((e) => { console.error('E2E FAILED:', e); process.exit(1); });
