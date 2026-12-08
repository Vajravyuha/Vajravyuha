# Heimdall — live eBPF Syscall Telemetry (ADVISORY ONLY)

> **Every Heimdall output is advisory.** It never blocks, kills, restarts, or changes a deployment. The verdict UI is always labelled **EXPERIMENTAL / ADVISORY**. "INFECTED" never means "known malware" — it means "this run's syscall profile resembles Heimdall's bounded `SUSPICIOUS_SCRIPT` training class".

This document covers the live path added in the NEXUS work: `heimdall watch`, `heimdall record`, `heimdall retrain-recorded`. The earlier offline model built on the ADFA-style dataset is documented in `HEIMDALL.md` (root) and `SELF_CHECK.md`; the two never share artifacts.

## Flow

```
Core API ──GET /deployments (X-API-Key)──> heimdall watch (root, separate process)
                                               │
                        for each RUNNING deployment:
                          1. find container via Docker API, filter Labels.deployId == <deployment id>
                          2. resolve its cgroup v2 directory (systemd scope or cgroupfs)
                          3. attach BCC tracepoint raw_syscalls:sys_enter filtered to that cgroup id
                          4. every 2 s  → POST /deployments/:id/heimdall/telemetry
                             (total syscalls in window, per-second rate, cumulative total,
                              top 10 syscalls by count since observation started)
                          5. after 45 s → POST /deployments/:id/heimdall/verdict
                             (advisory verdict via the same decision rules as `heimdall scan`,
                              or UNCERTAIN / telemetry-only when the model gate was not met)
Core stores telemetry in memory (last 60 snapshots) and verdicts in the
heimdall_verdicts table; Core never changes the deployment status.
```

**Status of the Core side: implemented.** `POST /deployments/:id/heimdall/telemetry`,
`POST /deployments/:id/heimdall/verdict` (idempotent on deployment + timestamp,
16 KB body limit, strict schemas) and `GET /deployments/:id/heimdall` are live in
`core/src/api/routes.js`; the full contract is in `core/docs/contracts/heimdall.md`,
the `heimdall_verdicts` schema migration runs at Core boot, and the UI shows an
EXPERIMENTAL / ADVISORY panel (telemetry-only while the gate is unmet).
`node scripts/heimdall-e2e.js` in `core/` replays this exact loop against a throwaway
store with a faked collector (no Docker, no eBPF) — it was verified end to end.

Core does **not** spawn Heimdall. Run it yourself, as root, alongside Core:

```bash
sudo env CORE_URL=http://127.0.0.1:8080 \
         CORE_API_KEY=<core-api-key> \
         WATCH_WINDOW_SECONDS=45 WATCH_INTERVAL_SECONDS=2 \
         HEIMDALL_ARTIFACTS=heimdall/models \
         python3 -m heimdall watch
```

Configuration is **environment-only** (never CLI flags, so the key cannot leak via `ps`):

| Variable | Default | Meaning |
|---|---|---|
| `CORE_URL` | `http://127.0.0.1:8080` | Core API base URL |
| `CORE_API_KEY` | — (required) | Sent as `X-API-Key`; never logged |
| `WATCH_WINDOW_SECONDS` | `45` | Observation window per deployment per pass (5–3600) |
| `WATCH_INTERVAL_SECONDS` | `2` | Snapshot interval (1–60) |
| `WATCH_POLL_SECONDS` | `5` | Core poll interval between deployment lists |
| `HEIMDALL_ARTIFACTS` | `artifacts` | Model bundle dir (use `heimdall/models` when shipped) |
| `DOCKER_SOCKET` | `/var/run/docker.sock` | Docker Engine API socket |

Host requirements for the live path: cgroup **v2** (`/sys/fs/cgroup/cgroup.controllers` present — watch fails fast with a clear message otherwise), BCC (`python3-bpfcc`, plus kernel headers or BTF at `/sys/kernel/btf/vmlinux`), read access to the Docker socket, and `CAP_BPF`/`CAP_PERFMON` (or root). Containers stop/kill themselves out from under the counter — the verdict is computed from what was observed, never from control actions.

### Kali Linux on ARM64 (arm64 SBCs, Raspberry Pi, arm64 VMs)

Heimdall runs on **x86_64** and **aarch64**; the syscall number→name table is selected at runtime from `platform.machine()` (`heimdall/syscalls.py`). On your Kali ARM64 box:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-bpfcc bpfcc-tools strace build-essential
ls -l /sys/kernel/btf/vmlinux     # BTF: Kali ARM kernels usually ship it; BCC prefers it.
                                  # If missing, try linux-headers-$(uname -r) — but Kali ARM
                                  # kernels often have no header package, so rely on BTF.
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install --no-deps -e .
sudo .venv/bin/python -m heimdall watch
```

- `heimdall record` and `heimdall retrain-recorded` work on aarch64 as-is (`strace -f -c` prints syscall *names*; profiles are compared by name). Note there is no `open`/`fork`/`vfork`/`pipe`/`epoll_wait`/`lstat`/`stat` on arm64 — those features read 0, and `exit_group`-heavy workloads look identical in name space. The suspicious registry (`loopback_port_scan`, `rapid_local_connect`, churn scripts) is pure Python and arch-agnostic.
- The **recorded dataset and the ship gate were produced on x86_64**. The failed gate (0.739 < 0.85) is an x86_64 result. Before making any gate claim on arm64, re-record and retrain natively — arm64 syscall profiles are *not* bit-compatible with the x86_64 dataset:
  ```bash
  python3 -m heimdall record --reps 5 --out data/recorded_dataset_aarch64.csv
  python3 -m heimdall retrain-recorded --data data/recorded_dataset_aarch64.csv \
      --outdir heimdall/models_aarch64 --report results/recorded_eval_aarch64.json
  ```
  `heimdall/models/` intentionally does not exist until a gate passes on *some* architecture; an arm64-trained bundle would be written to `heimdall/models_aarch64/` instead and must be pointed at with `HEIMDALL_ARTIFACTS`.
- The aarch64 table is anchored by unit tests only (read=63, write=64, openat=56, clone=220, execve=221; see `tests/test_syscalls.py`) — **no aarch64 machine was available to the authors; the eBPF path has not been executed on arm64 yet.** On Kali, watch failing fast on missing BCC/BTF/cgroup-v2 is the expected, safe failure mode.
- `strace` is fully functional on arm64, so the offline proxy (`eval/measure_false_alarms.py`) and `record` are the best ways to validate your host before any live run.
- Docker on arm64: `docker build` pulls arm64 base images automatically; the `Dockerfile` is architecture-neutral but was never built on arm64 either — treat it as untested there until you build it.

## Recording Heimdall's own dataset

```bash
python3 -m heimdall record --reps 5 --out data/recorded_dataset.csv
```

`record` runs a fixed registry of **26 harmless local programs** (true, ls, cat, wc, sha256sum, sort/tar/find/gcc, git status, Python one-liners, an in-process loopback HTTP self-request, …) plus **bounded suspicious scripts** confined to a fresh temp dir per run and 127.0.0.1-only networking (file/rename/read/stat churn, a 256-port loopback connect scan, 200 rapid in-process loopback connections, fork/exec with a cap, spawn with a cap). No real malware, no external network, nothing outside temp dirs. Syscalls are counted with `strace -f -c` (unprivileged); the live watch path uses the BCC `sys_enter` counter instead. **Counting caveat:** `strace -c` tallies traced syscalls per process tree, eBPF `sys_enter` counts every entry — totals are not bit-identical; training and live scoring share the same preprocessing (`heimdall.features.build_feature_row`), only the collection mechanism differs. Each run's row carries its `program` name, enabling grouped evaluation.

**How the current dataset was recorded (exact protocol, 2026-11-28):**

- Command: `python3 -m heimdall record --reps 5 --out data/recorded_dataset.csv` (run on the NEXUS build machine; summary written to `data/recorded_dataset.csv.summary.json`, `started_at: 2026-11-28T10:46:29Z`, **130 runs recorded, 0 failed**).
- 5 repetitions per program × 26 programs = 130 rows: **90 NORMAL (18 programs)** — `cat_file, compiled_hello, date, find_usr_bin, gcc_compile, git_status, git_version, id, ls_bin, python_hello, python_http_self, python_json, sha256sum, sort_file, tar_create, true, uname, wc_file` — and **40 SUSPICIOUS_SCRIPT (8 programs)** — `file_churn, fork_exec_churn, loopback_port_scan, rapid_local_connect, read_churn, rename_churn, spawn_cap, stat_churn`.
- Counting: each run executes under `strace -f -q -c -o <tmpfile> -- <argv>`; the `% time / calls` table is parsed by `heimdall.record.parse_strace_summary` into a `{syscall: calls}` dict (unknown table lines are skipped; a run producing no summary raises). Suspicious runs get a fresh temp directory per run and are bounded (timeouts, capped loops, 127.0.0.1-only sockets); nothing escapes the temp dir and no external host is contacted.
- Features: raw `{syscall: calls}` → drop `unlinkat` (present in the CSV, excluded from the model) → `log1p(count)` → divide by the row sum (L1-normalize to a syscall-frequency profile). Binary/program identity is discarded; only the profile is scored.
- File layout: `data/recorded_dataset.csv` — 76 columns = **74 features** (every syscall observed ≥ once across the dataset, minus `unlinkat`) + `label` (`NORMAL`/`SUSPICIOUS_SCRIPT`) + `program` (group label used for grouped splits). 130 rows, no row was discarded.
- `label` is the training target; `program` is the grouping column — grouped evaluation holds out *program families*, not individual rows (see below).
- The dataset is derived from local, harmless workloads only. It is intentionally small; draw no generalization conclusion beyond these two behavior families.

Artifacts kept: `data/recorded_dataset.csv`, `data/recorded_dataset.csv.summary.json`, `results/recorded_eval_iter1.json`, `results/recorded_eval_iter2.json`, `results/recorded_eval.json`.

## Retraining with the pre-registered ship gate

```bash
python3 -m heimdall retrain-recorded --data data/recorded_dataset.csv
```

Protocol (fixed in advance, no per-result tuning):

- **10 repeated grouped splits** (GroupShuffleSplit, test_size=0.3, both classes required on both sides; seeds 0..… in order). The gate uses the **mean grouped F1**, never a single split.
- RandomForest (200 trees, balanced) → isotonic calibration (cv=3).
- Alert threshold = **max-F1 point of the precision–recall curve** on grouped out-of-fold (GroupKFold) calibrated probabilities of **training programs only**.
- Reports near-twin leakage (held-out rows vs training rows at cosine ≥ 0.98 / 0.99 / 0.999) and a **live false-alarm check**: 20 freshly executed NORMAL programs scored by the final model.
- Ship gate (both required): **mean grouped F1 ≥ 0.85** and **≤ 1 false alarm in 20 live NORMAL runs**. Ships to `heimdall/models/` only then; otherwise nothing is written and Core/UI must remain UNCERTAIN / telemetry-only. (`--skip-live-fa` records the false-alarm half of the gate as *unmeasured*; it never weakens the F1 half.)

## Measuring the ship gate on a Linux host with root

Everything below was **not executed** on the NEXUS build machine (no root, no BCC, no Docker daemon). Run it on a Linux host (Debian/Ubuntu shown) that has root and cgroup v2.

### 0. Prerequisites

```bash
cat /sys/fs/cgroup/cgroup.controllers       # must exist -> cgroup v2
sudo apt-get update
sudo apt-get install -y python3-bpfcc bpfcc-tools strace
# kernel headers or BTF:
ls /sys/kernel/btf/vmlinux                  # if present, no header package needed
sudo apt-get install -y linux-headers-$(uname -r)   # only if BTF is absent
python3 -c "import bcc; print('bcc ok', bcc.__version__)"
```

### 1. Re-record (or reuse) the dataset — any user, no root needed

```bash
python3 -m heimdall record --reps 5 --out data/recorded_dataset.csv
cat data/recorded_dataset.csv.summary.json   # expect 130 runs, 0 failures
```

`strace` works unprivileged; this step alone reproduces the CSV.

### 2. Retrain with the pre-registered gate — no root needed

```bash
python3 -m heimdall retrain-recorded --data data/recorded_dataset.csv
cat results/recorded_eval.json | python3 -m json.tool | sed -n '1,40p'
```

This prints and records: the 10 grouped-split F1s, the chosen alert threshold, near-twin leakage, the **strace-based** 20-fresh-NORMAL-run false-alarm check (runs automatically unless `--skip-live-fa`), and the final `ship_gate` verdict. A model is written to `heimdall/models/` **only** when both halves pass; otherwise nothing is written and the report says `GATE FAILED`.

### 3. The live false-alarm criterion (eBPF, root required) — NOT measured here

This is the criterion the NEXUS run could not measure. Two honest measurements exist; only the first is automated:

**(a) `eval/false_alarms.py` — automated, eBPF, root required.** It `heimdall scan`s a fixed list of NORMAL commands with the real BCC collector, appends verdicts to `results/false_alarms_live.jsonl`, and prints a summary. Caveats you must know before trusting it as the gate criterion: it ships with **5 built-in commands** (extend `COMMANDS` in `eval/false_alarms.py` to 20 NORMAL workloads you actually care about — e.g. your CI build, your git operations, your test suite — before claiming the gate), it defaults to the offline `artifacts/` bundle (pass `--artifacts heimdall/models` once one exists), one built-in entry (`apt-get update`) needs network access, and it is a point-in-time probe, not a soak test.

```bash
sudo python3 eval/false_alarms.py --artifacts heimdall/models --no-adapters
cat results/false_alarms_live.jsonl
```

**(b) `heimdall watch` against real deployments — manual soak.** Start Core (with Docker) and let a NORMAL workload run, then watch for false alarms across windows:

```bash
# terminal 1: Core + proxy (see core/README.md); deploy a known-NORMAL app
cd core && npm start
# terminal 2: the watcher, as root
sudo env CORE_URL=http://127.0.0.1:8080 \
         CORE_API_KEY=<core-api-key> \
         HEIMDALL_ARTIFACTS=heimdall/models \
         python3 -m heimdall watch
# UI: http://localhost:5173 -> select the deployment -> "Heimdall runtime telemetry" panel
```

For the false-alarm criterion specifically: run **at least 20 observation windows of NORMAL deployments** and count verdicts; more than 1 `INFECTED` in 20 runs violates the gate. (With the gate currently unmet there is no model, so every verdict is UNCERTAIN — meaning today this measures "does the pipeline stay quiet", not the model.)

### 4. Verify a shipped bundle before believing any verdict

```bash
python3 -c "from heimdall.integrity import verify_bundle; from pathlib import Path; verify_bundle(Path('heimdall/models')); print('bundle integrity OK')"
```

This is the same SHA-256-pinned load path `heimdall watch` uses; a tampered model or metadata refuses to load.

### Reading the gate

- Both halves required. F1 half is deterministic given the dataset and seeds 0–9; the current measured value is **0.739 ± 0.336 (min 0.0, max 1.0)** → fails.
- False-alarm half as measured by the retrain harness (20 fresh strace'd NORMAL runs, see step 2): **0/20** — but that is a strace proxy, not the eBPF live path; the eBPF half (steps 3a/3b) was never executed here and must be treated as **unmeasured**, not as 0/20.
- If both pass on your host: the model lands in `heimdall/models/`, `heimdall watch` picks it up (`HEIMDALL_ARTIFACTS=heimdall/models`), verdicts stop being UNCERTAIN, and the UI panel must then be flipped from "telemetry only" to show advisory probabilities — without ever becoming a gate or an action.

## Measured results (honest)

Three iterations were run; all artifacts are kept: `results/recorded_eval_iter1.json`, `results/recorded_eval_iter2.json`, `results/recorded_eval.json` (final protocol).

| Iteration | Protocol | Result |
|---|---|---|
| 1 | Single grouped split (seed 0), no new program | F1 0.667 (precision 1.0, recall 0.5); live FA 0/20 |
| 2 | Single grouped split (seed 0) after adding `fork_exec_churn` | split re-drawn; threshold collapsed to 0.096; F1 0.286; live FA 5/20 — schedule luck, rejected as unrepresentative |
| 3 (final) | **10 repeated grouped splits**, final model refit on all data | **mean F1 0.739 ± 0.336 (min 0.0, max 1.0)**; accuracy 0.862; precision 0.688; recall 0.833; Brier 0.085; mean near-twin leakage ≥0.98: 0.25 held-out rows; strace-based 20-fresh-NORMAL-run check **0/20** (see below) |

**Ship gate: FAILED (mean F1 0.739 < 0.85). The model is NOT shipped.** `heimdall/models/` intentionally does not exist. `heimdall watch` therefore pushes telemetry and reports `UNCERTAIN` verdicts with reason "model bundle not available/shipped (ship gate not met); telemetry-only mode" and `modelVersion: "unavailable"`. The UI labels the panel **EXPERIMENTAL / ADVISORY — telemetry only**.

Note on the false-alarm half of the gate: the 0/20 figure above comes from the retrain harness, which freshly executes 20 NORMAL registry programs under `strace` and scores them — a live execution, but **not** the eBPF/BCC path and not a deployment container. The eBPF live false-alarm criterion was **not measured** on this machine (no root, no BCC, no Docker daemon). Treat that half of the gate as unmeasured, not as satisfied.

Per-split detail (seeds 0–9): F1 0.286, 0.889, 0.857, 0.857, 1.000, 1.000, 0.500, 1.000, 0.000, 1.000. The variance *is* the finding: with 26 programs and 2 behavior families, grouped generalization is real but fragile, and several held-out behavior families are missed entirely (spawn/fork-heavy classes are hardest for this feature set).

## What was and was not verified

- ✅ Dataset recorded end-to-end (130/130 runs, 0 failures) with the bounded registry above.
- ✅ Grouped-split retraining runs deterministically; tests pin the pipeline (`tests/test_train_recorded.py`, including a separable synthetic gate-pass and an unlearnable gate-fail).
- ✅ False-alarm check executed for real under `strace` (20 fresh NORMAL runs, 0 alarms at the chosen threshold) — though the model did not meet the F1 gate. This is a proxy: **the live eBPF false-alarm criterion was NOT measured** (no root/BCC/Docker on this machine).
- ❌ **Live eBPF collection was never executed here** (no root/BCC on this machine; watch fails fast with a clear message). The BCC counter code path is unit-tested with fakes only; the `heimdall scan` eBPF path has the same property (see HEIMDALL.md).
- ❌ `heimdall watch` has never observed a real deployment container (no Docker daemon on this machine). Container→cgroup resolution is unit-tested against synthetic directory layouts only.
- ❌ INFECTED-class recall on genuinely novel suspicious behavior is **unmeasurable here** (no real malware, by design). Do not read the gate result as a detection claim.

## Limits

- INFECTED ≠ malware. The suspicious class is bounded, harmless, local behavior patterns.
- Grouped F1 0.739 means ~1 in 4 held-out suspicious program families is missed; mean near-twin leakage ≥0.98 is 0.25 of held-out rows — the random split overstates generalization further (see iter1 vs iter3 spread).
- The 2026-11 ADFA-LD result in HEIMDALL.md (≈6.6% detection / ≈9.9% FA under its own protocol) is unaffected by and uncomparable to this dataset.
- Heimdall is advisory; an INFECTED verdict leaves the deployment RUNNING. Nothing in Core/frontend treats a verdict as a control signal.
- aarch64 (Kali ARM64) uses the kernel `scripts/syscall.tbl` (ABI=common,64) table, selected at runtime; it has no `open`/`fork`/`vfork`/`pipe`/`epoll_wait`/`lstat`/`stat`. The recorded dataset and the ship gate are x86_64 measurements; arm64 needs native re-recording/retraining before any gate claim. No live arm64 run has been performed by the authors.
- Model integrity: when a model *is* shipped later (`heimdall/models/`), loading requires SHA-256 pins in `model_metadata.json` (`heimdall.integrity.verify_bundle`); a mismatch refuses to load.
