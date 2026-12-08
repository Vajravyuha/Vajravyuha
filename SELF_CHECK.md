# Plain-language module notes + interview self-checks (v2 build)

## heimdall/features.py
**What it does:** one function turns a dictionary of syscall names and counts
into the exact float row the model expects. It drops `unlinkat`, takes
`log1p` of each count, then divides by the row's total so runs of different
lengths are comparable. Missing syscalls are zero. Training and live scanning
both call it, so they cannot accidentally use different math.

1. Why do we divide each row by its own sum after `log1p`?
2. What happens to a syscall name that is in the CSV but missing from a live run?
3. Where does the fixed feature order come from at serving time?

## heimdall/train.py, heimdall/predict.py and heimdall/integrity.py
**What they do:** training reads the CSV, makes a fixed stratified 80/20
split, trains RandomForest + LogisticRegression + HistGradientBoosting,
calibrates the selected model (isotonic, cv=5), picks the alert threshold on
out-of-fold training probabilities (max F1 on a precision-recall curve, never
the 0.5 default), saves the model plus SHA-256 pins. Prediction verifies the
pins before unpickling and applies the same shared preprocessing.

1. What split settings make the evaluation repeatable?
2. Why is the alert threshold not 0.5, and what curve is used to choose it?
3. Why does `load_bundle` hash the model file before unpickling it? What does that NOT protect against?
4. Why keep RandomForest? Under what rule would a challenger replace it?
5. What is the leave-one-out distribution used for, and which percentile became the check-(b) threshold?

## heimdall/decision.py and heimdall/uncertainty.py
**What they do:** the three-way decision logic and the cosine
nearest-training-row math. `decide()` applies: 5,000-call floor ->
INSUFFICIENT_DATA; any of the three checks -> UNCERTAIN (with the fired
check(s) reported); otherwise INFECTED/CLEAN at the calibrated threshold.
Check (b) compares the live row against `artifacts/train_reference.npz`.

1. Why is UNCERTAIN not derived from the probability?
2. What exactly does check (c) count, and why is `unlinkat` treated as known?
3. If the reference matrix is missing at scan time, what happens to check (b) — fired or skipped?
4. What does the 5th percentile of the training LOO nearest-neighbour distribution represent?

## heimdall/verdict.py and the schema (v2)
**What they do:** `cli.py` runs collection, scoring, the three-way decision,
verdict building, schema validation, local JSONL logging, then prints one
JSON object. v2 adds `experimental: true`, `advisory: true`,
`threshold_rationale`, `uncertainty_checks_fired/skipped`,
`nearest_training_similarity`, `unknown_feature_share`; `verdict` gains
`UNCERTAIN`; `infected_probability` may be `null` only for INSUFFICIENT_DATA.

1. Why is a run with fewer than 5,000 syscalls not given a CLEAN verdict?
2. Why is the local log written before webhook delivery?
3. Does an `INFECTED` verdict produce a non-zero exit code? Why or why not?
4. What do `experimental` and `advisory` assert, and where must that label appear (verdict JSON now; UI only if Phase 2 is approved)?

## heimdall/adapters/
**What they do:** two thin outbound webhooks. Core's uses `X-API-Key`;
Atlas's uses `Authorization: Bearer`. Both read URL and credential from
environment variables, validate the verdict before sending, use short
timeouts and capped retries, warn on insecure remote URLs, and refuse URLs
with embedded credentials. Neither is required for standalone use.

1. Where do the URL and credential come from?
2. What happens if Core is down but Atlas is up?
3. Why is an invalid verdict never sent?
4. What is retried, and what is not?

## eval/leakage_report.py and eval/measure_false_alarms.py
**What they do:** leakage_report.py computes each held-out row's cosine
similarity to its nearest training row, the shares at >= 0.999/0.99/0.98,
accuracy with vs without a near-twin, and model comparison. It cannot run a
grouped split on the supplied data (no sample/family identifier column) and
says so. measure_false_alarms.py runs ordinary programs and loopback servers
under `strace -c -f` (offline proxy for eBPF) and scores them.

1. Why is a near-twin not proof of leakage, and what does it imply about the 0.998 held-out accuracy?
2. Why is every measured real-world workload far below the LOO check-(b) threshold?
3. Why must the false-alarm rate be measured on servers, not only ordinary programs, before showing a verdict to anyone?

## README (HEIMDALL.md) and the honest numbers
**What they do:** document setup, the least-privilege capability matrix, the
exact Docker run, the three-way verdict, all measured results, what could
not be run, and the limitations.

1. Why is the headline held-out accuracy NOT an estimate of detection on unseen samples?
2. Which check fires on every measured real workload, and why?
3. Heimdall's verdict is advisory: name three things it must never do.
4. Why did HistGradientBoosting winning by 0.17 points not change the saved model?
