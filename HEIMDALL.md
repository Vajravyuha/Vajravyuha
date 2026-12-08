# Heimdall — advisory, experimental Linux behavior detector

**Status: EXPERIMENTAL. Advisory only. It never blocks, stops, kills, or
changes the status of a Core deployment — or anything else. A verdict is a
hint for a human operator, not a control signal. Do not wire it into any
enforcement path, and do not show it to end users until the gaps listed in
"Known gaps and what must happen before anyone relies on this" are closed.**

Heimdall watches one command with eBPF, counts its system calls, scores the
counts with a trained model, and prints **one versioned JSON verdict**.
Verdicts are always labelled `experimental: true` and `advisory: true` in the
JSON itself.

## Step 0 findings (read before this build)

- **Core** is a Node.js deployment engine (on the repo's `main` and
  `core-deployment` branches). It builds a Docker image, calls Atlas for a
  vulnerability verdict, starts a container only after `PASSED`, supervises it,
  and proxies traffic. Its HTTP API uses the `X-API-Key` header.
- **Atlas** is the Java Spring Boot service on the `atlas-security` branch:
  Trivy image scanning plus an encrypted secrets vault. Its protected
  endpoints use `Authorization: Bearer <service token>`.
- Neither service had any API, queue, file path, CLI, or function call for a
  Heimdall runtime verdict. The webhook adapters below therefore target
  **operator-configured URLs**; they do not claim to call an existing
  endpoint. The chosen header conventions match each service's own inbound
  authentication, as verified in `core/src/api/routes.js` and
  `AtlasAuthInterceptor.java`.

## Live watch path (NEXUS phase C/D)

A separate document, `heimdall/README.md`, covers the live runtime path added
later: `heimdall watch` (observe a deployment's cgroup, stream advisory
telemetry + a verdict to Core), `heimdall record` (bounded, harmless local
recording harness) and `heimdall retrain-recorded` (grouped-split retraining
behind the documented ship gate). The Core side of that contract is implemented
in this repository (`POST/GET` routes under `/deployments/:id/heimdall/*`,
`heimdall_verdicts` SQLite table, EXPERIMENTAL / ADVISORY UI panel) and is
documented in `core/docs/contracts/heimdall.md`. **The retrained model has not
cleared the ship gate; it is not shipped; the UI stays telemetry-only.**

## Layout

```
heimdall/             Python package
  features.py           shared preprocessing (drop unlinkat -> log1p -> row-normalize)
  syscalls.py           number -> name tables, x86_64 + aarch64 (generated);
                          selected at runtime from platform.machine()
  collector.py          BCC tracepoint counter inside a fresh cgroup v2 (least privilege)
  decision.py           CLEAN / INFECTED / UNCERTAIN / INSUFFICIENT_DATA rules
  uncertainty.py        nearest-training-row cosine helpers (also used by training)
  integrity.py          SHA-256 pinning of the model + reference artifacts
  verdict.py            verdict build/validate/log (schema v2)
  cli.py                `heimdall scan -- <command>`
  train.py              split, RF/LR/HistGradientBoosting comparison, isotonic calibration,
                        PR-curve alert threshold, artifact + SHA-256 pinning
  predict.py            integrity-verified loading, batch CSV scoring
  schema/verdict.schema.json   JSON Schema (v2) for every verdict
  adapters/           thin Core (X-API-Key) and Atlas (Bearer) webhook adapters
tests/              61 unit, decision, integrity, adapter contract and mocked-scan tests
eval/
  harmless_behavior.py    harmless file-churn/filename target
  false_alarms.py         live eBPF false-alarm harness (needs privileges)
  measure_false_alarms.py strace -c -f offline proxy measurement (normal + server)
  leakage_report.py       near-duplicate leakage + model comparison report
data/               supplied prepared_dataset.csv + regenerated heldout_test.csv (byte-identical)
artifacts/          train_reference.npz (committed); model + metadata built by `heimdall.train` (gitignored)
results/            measured logs and reports
tools/              regenerate syscall table from unistd_64.h
Dockerfile, .dockerignore, setup.sh, requirements.txt, pyproject.toml
```

## Data flow

```
  command (heimdall scan -- <command>)
        |
        v
  fresh cgroup v2  ---> child processes inherit it
        |
        v
  BCC tracepoint raw_syscalls:sys_enter  --(cgroup id filter)-->  {number: count}
        |
        v
  syscall table (x86_64 unistd_64.h / aarch64 asm-generic)  ---->  {name: count}
        |
        v
  heimdall/features.py: drop unlinkat -> log1p -> divide by row sum
        |
        v
  calibrated RandomForest (isotonic, 5-fold) ---> P(INFECTED)
        |
        +--> total_syscalls < 5000                      ---> INSUFFICIENT_DATA
        +--> uncertainty checks (a)/(b)/(c) fire          ---> UNCERTAIN (which check is reported)
        +--> P >= calibrated threshold (0.524)            ---> INFECTED
        +--> otherwise                                    ---> CLEAN
        |
        v
  build verdict -> JSON Schema validation (schema v2)
        |
        +----> local JSONL log (always, written first)
        +----> stdout: exactly one JSON object
        +----> Core webhook (best effort) ---> Atlas webhook (best effort)
```

## Setup

### On a Linux host (cgroup v2, eBPF privileges)

```sh
./setup.sh
# The script installs python3-bpfcc with apt, creates .venv with
# --system-site-packages, installs the pinned Python packages, and trains
# deterministically from data/prepared_dataset.csv.
```

Run a scan:

```sh
HEIMDALL_LOG_PATH=logs/verdicts.jsonl \
  .venv/bin/heimdall scan -- python3 eval/harmless_behavior.py --rounds 25 --files 30
```

The command after `--` is the program being observed. Its own stdout/stderr
are inherited; Heimdall's verdict goes to stdout as one JSON object and its
own operational logs go to stderr. Exit code is 0 for any completed scan
including INFECTED/UNCERTAIN verdicts; non-zero means Heimdall itself failed.

### Docker

```sh
docker build -t heimdall:latest .
docker run --rm \
  --cap-drop ALL --cap-add CAP_BPF --cap-add CAP_PERFMON --cap-add CAP_SYS_ADMIN \
  -v /sys/kernel/debug:/sys/kernel/debug:ro \
  -v /lib/modules:/lib/modules:ro \
  -v "$PWD/logs:/opt/heimdall/logs" \
  heimdall:latest scan -- python3 eval/harmless_behavior.py --rounds 25 --files 30
```

`CAP_SYS_ADMIN` is needed on kernels without the CAP_BPF/CAP_PERFMON split
(< 5.8) and for BCC's debugfs access on some builds; drop it if your kernel
(>= 5.8, debugfs not required) allows the tracepoint attach with only
CAP_BPF + CAP_PERFMON. The build runs training at image build time (fixed
seeds) so the image is self-contained and its SHA-256 pins are fresh.
**The Docker image has not been built or run in the authoring sandbox
(no docker daemon); the Dockerfile is provided as a starting point, not as a
tested artifact.** The previous `--privileged` recipe is a last-resort
fallback, not the recommendation.

### Least privilege (exact capabilities)

The collector needs exactly this and no more:

| Requirement | Why |
|---|---|
| cgroup v2, writable subtree the caller may create/remove one directory in | fresh per-scan cgroup; install as root or delegate a subtree (`chown` to the uid, or systemd `Delegate=yes`) |
| `CAP_BPF` + `CAP_PERFMON` (kernel >= 5.8) | load/attach the tracepoint program; read the counter map |
| `CAP_SYS_ADMIN` (only if kernel < 5.8 or your BCC build requires debugfs) | legacy capability for the same operations |
| read access to `/sys/kernel/debug` (mount read-only if present) | BCC's tracing helpers on some kernels |
| read access to kernel headers/BTF for the running kernel (`/lib/modules/$(uname -r)/build` or `/usr/src`) | BCC compiles the probe at attach time; filesystem requirement, not a capability |

It does **not** need: network, `NET_ADMIN`, `SYS_PTRACE`, `DAC_READ_SEARCH`,
`MKNOD`, `SYS_MODULE`, host PID namespace, or host IPC. Do not run it above
this set. A non-root deployment is possible only with cgroup delegation plus
the eBPF capabilities — unprivileged eBPF (`kernel.unprivileged_bpf_disabled=0`)
is **not** recommended and not required.

## Verdict JSON (schema v2)

```json
{
  "schema_version": "2.0",
  "timestamp": "2026-11-28T10:06:12Z",
  "command": "python3 eval/harmless_behavior.py --rounds 25",
  "verdict": "UNCERTAIN",
  "infected_probability": 0.3654,
  "threshold_used": 0.523735,
  "threshold_rationale": "max F1 on 3-fold out-of-fold calibrated probabilities ...",
  "top_syscalls": [{"name": "read", "count": 12345}],
  "total_syscalls": 32990,
  "model_version": "heimdall-rf-2.0",
  "experimental": true,
  "advisory": true,
  "uncertainty_checks_fired": ["nearest_training_row_too_far"],
  "uncertainty_checks_skipped": [],
  "nearest_training_similarity": 0.7501,
  "unknown_feature_share": 0.0
}
```

Every verdict is checked against `heimdall/schema/verdict.schema.json` before
it is printed, logged, or delivered. `infected_probability` is `null` only for
`INSUFFICIENT_DATA`. `top_syscalls` has at most five entries. `verdict` is one
of `CLEAN`, `INFECTED`, `UNCERTAIN`, `INSUFFICIENT_DATA`. **Breaking change
from v1:** seven new fields; `schema_version` is now `"2.0"`; the verdict enum
gained `UNCERTAIN`; `experimental` and `advisory` are required `true`.

## Three-way verdict: how UNCERTAIN is decided

Probability alone is not sufficient — measured on this build's calibrated
model, only **1 of 588** held-out rows has a top probability below 0.7 (2 of
588 below 0.9; predicted probabilities sit at 0.0/1.0 for nearly every row).
The original brief reported 5 of 588 for the uncalibrated build; both
measurements say the same thing. UNCERTAIN therefore comes from three checks
that do not depend on the classifier:

- **(a) `total_below_training_min`** — the run made fewer syscalls than the
  smallest run in training (**14,389**). The model is extrapolating.
- **(b) `nearest_training_row_too_far`** — the run's cosine similarity to its
  nearest training row (after shared preprocessing, L2-normalised) is below
  **0.9828**, the **5th percentile of the training data's own leave-one-out
  nearest-neighbour distribution** (LOO: min 0.826, p1 0.968, p5 0.9828,
  p50 0.9985). A live row farther from its nearest neighbour than 95% of
  training rows are from theirs is treated as atypical.
- **(c) `unknown_feature_share`** — more than **5%** of the raw live syscalls
  are names the model has no feature for (including `syscall_<nr>` from
  unknown numbers; the deliberately excluded `unlinkat` is treated as known).

Precedence: `total_syscalls < 5000` → `INSUFFICIENT_DATA` (no probability).
Then any fired check → `UNCERTAIN` (the fired check names are in
`uncertainty_checks_fired`; `uncertainty_checks_skipped` lists checks that
could not run, e.g. when the reference matrix is absent). Otherwise
`INFECTED` if P >= the calibrated alert threshold, else `CLEAN`.

### Alert threshold (not 0.5)

Probabilities are calibrated with `CalibratedClassifierCV(isotonic, cv=5)`.
The alert threshold was chosen from a **precision-recall curve computed on
out-of-fold calibrated probabilities of the training split**
(`cross_val_predict`, 3 outer folds), maximising F1: **0.523735**
(training OOF max F1 = 0.9960, precision 0.9947, recall 0.9973; F1 at the 0.5
default was 0.9953). The 588-row held-out set was **not** used to choose the
threshold. `threshold_used` and the full rationale are recorded in every
verdict. Reported for contrast: held-out Brier score 0.001945, log loss
0.010000. Calibration helps calibration curves; it does not fix overconfidence
in rank order — which is why UNCERTAIN is check-based.

## Safety

- **joblib files are pickles.** Heimdall pins `model_sha256` (and
  `reference_sha256` for the nearest-training-row reference matrix) in
  `model_metadata.json`, computed over the files written at train time, and
  **refuses to load the model when the digest does not match**
  (`ModelIntegrityError`) — before any unpickling happens. This detects
  corruption and post-training tampering of the artifact on disk. It is not a
  signature: an attacker who can rewrite both the model and the metadata
  defeats it. For deployments, sign the metadata or fetch artifacts from an
  authenticated store.
- **Least privilege** for the collector is specified above; the eBPF path
  never runs with more than the listed capabilities.
- Credentials for the webhook adapters come **only** from environment
  variables; they are never logged or committed. The local JSONL verdict log
  is written **before** any delivery attempt; webhook failure never changes a
  verdict or the exit code; 4xx responses are not retried, 5xx/network are
  (max 2 retries, 2s default timeout capped at 5s); a non-HTTPS remote URL
  logs a warning; URLs with embedded credentials are refused.

## Training and evaluation commands

```sh
.venv/bin/python -m heimdall.train --data data/prepared_dataset.csv --outdir artifacts
.venv/bin/python -m heimdall.predict --csv data/heldout_test.csv --artifacts artifacts
.venv/bin/python -m unittest discover -s tests -v
python3 eval/leakage_report.py          # writes results/leakage_report.md
python3 eval/measure_false_alarms.py    # strace-based proxy; writes results/false_alarms.{md,jsonl}
.venv/bin/python eval/false_alarms.py --no-adapters   # needs real eBPF privileges
```

## Measured results

Full detail: `results/leakage_report.md`, `results/false_alarms.md`,
`results/heldout_predictions.csv`, `results/false_alarms.jsonl`,
`results/evaluation_report.md` (legacy).

| Measurement | Value (this build, 2026-11-28) |
|---|---|
| Dataset rows | 2,937 (2,000 CLEAN, 937 INFECTED) |
| Syscalls per run | min 14,389; median 25,969; max 62,508,485 |
| Features after dropping `unlinkat` | 215 |
| Split | stratified 80/20, `random_state=42` → 2,349 train / 588 held-out (byte-identical to the supplied `heldout_test.csv`) |
| RandomForest held-out accuracy (uncalibrated, 0.5) | 0.996599 (confusion CLEAN 399/1 FA; INFECTED 187/1 FN) |
| **Calibrated RandomForest @ chosen threshold 0.523735** | **0.998299** (confusion [[399, 1], [0, 188]]); macro-F1 0.998048; INFECTED recall 1.0; false-alarm rate 0.0025 (1/400) |
| Logistic regression baseline (0.5) | 0.738095 ([[272, 128], [26, 162]]) |
| HistGradientBoosting challenger (0.5) | 0.998299 ([[399, 1], [0, 188]]) — beats RF by 0.17 points only; clear-margin rule (≥ 2.0 points accuracy AND macro-F1) not met; **RandomForest kept** |
| Calibration | isotonic, cv=5; Brier 0.001945; log loss 0.010000 |
| Tests | 61 passed |

### Honest evaluation: leakage and generalization

From `eval/leakage_report.py` on the identical split:

| Near-twin threshold (cosine to nearest training row) | Held-out rows at/above | Share |
|---|---|---|
| ≥ 0.999 | 225 / 588 | **38.27%** |
| ≥ 0.990 | 528 / 588 | **89.80%** |
| ≥ 0.980 | 561 / 588 | **95.41%** |

Held-out accuracy with vs without a near-twin (RandomForest, 0.5):

| Threshold | Rows with near-twin (acc) | Rows without (acc) |
|---|---|---|
| ≥ 0.999 | 225 (1.0000) | 363 (0.9945) |
| ≥ 0.990 | 528 (0.9981) | 60 (0.9833) |
| ≥ 0.980 | 561 (0.9964) | 27 (1.0000) |

A **near-twin is not proof of leakage** — the same malware sample can
legitimately produce near-identical syscall counts, and labels here are per
program run, not per sample. It does mean the held-out score overstates
generalization to unseen samples, and must not be quoted as a clean estimate
of detection on new samples. The remaining accuracy on rows without near-twins
is computed on very few rows (60 and 27) and is not meaningful evidence of
generalization either.

**Sample/family identifier:** the supplied CSV has none (only raw syscall
counts and `label`; all plausible identifier column names were checked).
**A grouped split was therefore NOT run.** Held-out rows may share a sample or
family with training rows — which is exactly what the cosine numbers above
suggest. If you can export a sample/family column, re-run
`eval/leakage_report.py --group-column <name>` before trusting any number in
this file.

The ADFA-LD external test remains **not reproduced**; as reported by the user
it detected about **6.6%** of attacks with about **9.9%** false alarms. Treat
that as the standing generalization verdict, not as a footnote.

### Measured false-alarm rates (normal programs and server workloads)

Harness: `eval/measure_false_alarms.py`, using `strace -c -f` (an offline,
independent proxy for the eBPF collector — this authoring sandbox has no
eBPF privileges). One run per workload, loopback traffic only, 2026-11-28:

| Workload | Kind | total syscalls | Verdict | P(INFECTED) | Checks fired |
|---|---|---|---|---|---|
| `git_version` | normal | 74 | INSUFFICIENT_DATA | — | — |
| `harmless_file_churn` | normal | 32,990 | **UNCERTAIN** | 0.365 | nearest_training_row_too_far |
| `gcc_compile_generated` | normal | 1,141 | INSUFFICIENT_DATA | — | — |
| `usr_tree_walk` | normal | 61,079 | **UNCERTAIN** | 0.458 | nearest_training_row_too_far |
| `python_stdlib_import_churn` | normal | 1,899 | INSUFFICIENT_DATA | — | — |
| `python_sha256_usr_bin` | normal | 8,281 | **UNCERTAIN** (P 0.576 > 0.524 — would otherwise be INFECTED) | 0.576 | total_below_training_min, nearest_training_row_too_far |
| `node_http_static_3000_requests` | server | 42,036 | **UNCERTAIN** | 0.542 | nearest_training_row_too_far |
| `python_http_static_400_requests` | server | 17,261 | **UNCERTAIN** (P 0.722 — would otherwise be INFECTED) | 0.722 | nearest_training_row_too_far |
| `nginx_static_3000_requests` | server | 45,245 | **UNCERTAIN** (P 0.854 — would otherwise be INFECTED) | 0.854 | nearest_training_row_too_far |

**Normal workloads:** 0 of 6 scored (3 INSUFFICIENT_DATA, 3 UNCERTAIN);
false-alarm rate among scored: **not computable**.
**Server workloads:** 0 of 3 scored (3 UNCERTAIN); false-alarm rate among
scored: **not computable**. The two python/nginx servers and the
sha256 workload would have been labelled INFECTED by the calibrated
probability alone; only the uncertainty checks prevented that.

Read this correctly:

1. The training data is whole ADFA-style program runs, not real Linux
   workloads, and it is a tight near-duplicate cluster (training LOO p50 =
   0.9985). Every real workload measured sits at cosine 0.59–0.75 from its
   nearest training row, far below the LOO-derived check-(b) threshold
   (0.9828). Check (b) therefore fires on ~everything real. That is the safe
   failure direction, but it means **the current model cannot issue a
   confident CLEAN on any real program or server we measured, including
   ordinary build tooling and web servers — and it would emit INFECTED-like
   probabilities on them if check (b) did not fire.**
2. Short commands mostly make < 5,000 syscalls and correctly score
   INSUFFICIENT_DATA; servers cross the floor with enough requests but are
   real long-running processes, i.e. out of scope for this training data.
3. `unknown_feature_share` was ≈ 0 for every measured workload; strace and the
   tracepoint model agree on the feature names seen in practice.
4. These are single runs, strace-proxy counts (not the eBPF path), small
   hand-picked workloads, loopback-only servers. They size the problem; they
   do not certify the detector for deployment.

**Before any verdict from this build is shown to anyone**, re-derive the
check-(b) threshold on a dataset of representative whole runs (including
servers), or disable check (b) with an explicit, documented decision; re-run
the false-alarm measurement on eBPF counts; and only then re-read this table.

## Known gaps and what must happen before anyone relies on this

1. Near-duplicate leakage (above): no identifiers, 38% of held-out rows have a
   ≥ 0.999 near-twin; generalization unknown, external test failed.
2. Check (b) fires on 100% of measured real workloads (servers included) —
   the threshold is not deployable as-is.
3. No live eBPF run has been performed in the authoring sandbox (unprivileged,
   no BCC, missing `/sys/kernel/debug` and `/lib/modules`).
4. The training set is not representative of servers; expect false alarms
   there, and treat the measured counts above as the minimum evidence.
5. x86_64 and aarch64 (Kali ARM64) supported; whole-run counts only (no
   order, no arguments); evasion by padding; no waiting for grandchildren;
   5,000-call floor.
6. The Docker image is untested (no daemon in the authoring sandbox).

## What was and was not run

**Ran:** training from the supplied CSV (no pretrained model existed);
deterministic split reproduction (byte-identical `heldout_test.csv`);
60+ unit/integration tests (61 passed); batch prediction on the 588-row
held-out set with the full decision rules; cosine-similarity leakage analysis;
RF vs LR vs HistGradientBoosting comparison; isotonic calibration and PR-curve
threshold selection; SHA-256 pin generation and tamper-refusal tests; adapter
contract tests against a local fake HTTP server; the strace-proxy false-alarm
measurement above; the ADFA-LD external test was **not** re-run.

**Not run:** any live eBPF collection or a real end-to-end `heimdall scan`
(sandbox is unprivileged); the Docker build/run; the grouped split (no sample
or family identifier exists in the data); any measurement on a real production
server under traffic beyond the loopback probes above.

Version note: `requirements.txt` pins scikit-learn==1.9.1 (exists on PyPI and
is the intended deployment version), but the measurements in this file were
produced with the system scikit-learn **1.6.1** / numpy 2.3.5 / pandas 2.2.3
on Python 3.13. The code is compatible with both (the
`CalibratedClassifierCV(estimator=...)` keyword is valid in >= 1.2), but
re-run `heimdall.train` and the false-alarm measurement under the pinned
requirements before quoting numbers in front of anyone, and expect ±1 row
differences in confusion matrices across versions.

## Phase 2 (gated)

Phase 2 is specified in the build brief but is **not started** and must not
start until Phase-1 tests pass (they do — 61/61) **and the repo owner
explicitly approves it**: a Core endpoint to receive verdicts (`X-API-Key`
like other Core routes), a small table to store them per deployment, a
read-only display in the UI, and observation of a deployment's container for a
fixed window via its cgroup after it goes healthy. If approved, the display
must carry the same `experimental — advisory` label as the verdict JSON.
Heimdall must remain non-blocking for Core in any design.

## Limitations

- **One dataset.** The model is fitted to one prepared dataset; real program
  behavior outside it is unverified until the live false-alarm test runs.
- **Near-duplicate leakage.** No sample-ID column; the 0.998 held-out
  accuracy may be inflated and is not an estimate of detection on new samples.
- **Generalization failure.** ~6.6% detection / ~9.9% false alarms on
  ADFA-LD (as reported by the user). Must not be presented as a win.
- **Check (b) as shipped flags all real workloads measured**; see above.
- **x86_64 and aarch64 (Kali ARM64).** x86_64 names come from `unistd_64.h`;
  aarch64 names from the kernel `scripts/syscall.tbl` (ABI=common,64 — the
  asm-generic table). The 32-bit tables are deliberately not used. Other
  architectures fail fast with `UnsupportedArchitectureError`. The recorded
  dataset and all gate measurements were produced on x86_64; aarch64 results
  require re-recording and retraining natively (see heimdall/README.md).
- **Evasion by padding.** An attacker can mix harmless high-count syscalls
  into a run to change the normalized feature vector.
- **Whole-run counts only.** Heimdall counts names, not call order or
  arguments, and only scores after the command exits. Children that outlive
  the parent command are not waited for.
- **Five-thousand-call floor.** Short runs return `INSUFFICIENT_DATA` because
  training rows contained at least 14,389 calls.
- **Alert only.** No verdict triggers a kill, block, or deployment change.
- **No real malware** is included anywhere in this bundle; `eval/` uses only
  ordinary programs and a harmless file-churn script.

## SELF_CHECK

See `SELF_CHECK.md` for plain-language module notes and interview
self-checks (updated for this build).
