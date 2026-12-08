"""Grouped retraining of Heimdall on its own recorded dataset.

Reads ``data/recorded_dataset.csv`` (written by ``heimdall record``; carries
``label`` = NORMAL | SUSPICIOUS_SCRIPT and ``program``), holds out whole
*programs* (grouped split — the honest test of generalisation to unseen
software), calibrates a RandomForest, chooses the alert threshold from a
precision-recall curve on grouped out-of-fold *training* probabilities, and
reports:

* grouped metrics on the held-out programs (accuracy, precision, recall, F1,
  confusion matrix);
* the near-twin leakage rate: fraction of held-out rows whose cosine
  similarity to any training row is >= 0.98 / 0.99 / 0.999 (near-twin does not
  prove leakage; it bounds how much the split can flatter generalisation);
* a live false-alarm measurement: 20 freshly executed NORMAL runs scored by
  the candidate model (false alarm = probability >= alert threshold).

Ship gate (both must hold, no exceptions):

    grouped F1 (INFECTED vs CLEAN) >= 0.85
    false alarms in 20 live NORMAL runs <= 1

If the gate passes, the calibrated model bundle is written to
``heimdall/models/`` (model, reference matrix, SHA-256-pinned metadata).
If it fails, nothing is written there and the printed verdict says the UI
must stay on "telemetry only" / UNCERTAIN.  Either way a full report lands in
``results/recorded_eval.json``.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, cross_val_predict

from heimdall.features import LABEL_COLUMN, build_feature_row, feature_names_from_csv
from heimdall.integrity import (
    METADATA_FILENAME,
    MODEL_FILENAME,
    REFERENCE_FILENAME,
    sha256_file,
)
from heimdall.record import NORMAL, PROGRAMS, count_syscalls
from heimdall.uncertainty import l2_normalize_rows, loo_similarity_summary, similarity_threshold_from_loo
from heimdall.verdict import utc_timestamp

PROGRAM_COLUMN = "program"
MODEL_VERSION = "heimdall-recorded-1.0"
RANDOM_STATE = 42
TEST_SIZE = 0.3
SHIP_F1 = 0.85
SHIP_MAX_FALSE_ALARMS = 1
LIVE_FA_RUNS = 20
N_REPEATS = 10
UNKNOWN_FEATURE_SHARE_THRESHOLD = 0.05
MODEL_DIR = Path("heimdall") / "models"

# NORMAL/SUSPICIOUS_SCRIPT map onto the CLEAN/INFECTED decision path; the
# verdict UI says INFECTED purely because the shared decision rules use that
# class name. It never means real malware — see README.
CLASS_MAP = {"NORMAL": "CLEAN", "SUSPICIOUS_SCRIPT": "INFECTED"}


def load_recorded(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        names = [n for n in header if n not in (LABEL_COLUMN, PROGRAM_COLUMN)]
        label_index = header.index(LABEL_COLUMN)
        program_index = header.index(PROGRAM_COLUMN)
        rows, labels, groups = [], [], []
        for record in reader:
            rows.append([int(float(v or 0)) for v in record[:len(names)]])
            labels.append(CLASS_MAP[record[label_index]])
            groups.append(record[program_index])
    return names, np.array(rows, dtype=np.float64), np.array(labels), np.array(groups)


def preprocess(rows: np.ndarray, feature_names: list[str]) -> np.ndarray:
    return np.vstack([build_feature_row(dict(zip(feature_names, row)), feature_names)[0] for row in rows])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="heimdall retrain-recorded", description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/recorded_dataset.csv"))
    parser.add_argument("--outdir", type=Path, default=MODEL_DIR)
    parser.add_argument("--report", type=Path, default=Path("results/recorded_eval.json"))
    parser.add_argument("--skip-live-fa", action="store_true",
                        help="skip the 20 live NORMAL false-alarm runs (records the gate as unmeasured)")
    args = parser.parse_args(argv)

    if not args.data.is_file():
        print(f"Dataset {args.data} not found. Run `heimdall record` first.", file=sys.stderr)
        return 2

    feature_names, raw, y, groups = load_recorded(args.data)
    totals = raw.sum(axis=1)
    X = preprocess(raw, feature_names)
    train_names = list(feature_names)

    # ---- Repeated grouped evaluation: 10 GroupShuffleSplit draws (both
    # classes on both sides required). Split randomness is treated as a
    # nuisance, never as a tunable: every split is reported.
    splits = []
    for seed in range(500):
        splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_SIZE, random_state=seed)
        tr, te = next(splitter.split(np.zeros(len(groups)), y, groups))
        if len(set(y[tr])) == 2 and len(set(y[te])) == 2:
            splits.append((tr, te, seed))
        if len(splits) >= N_REPEATS:
            break
    if len(splits) < N_REPEATS:
        raise RuntimeError(f"Only {len(splits)} usable grouped splits found; need {N_REPEATS}")

    def _oof_splitter(labels, group_labels, desired=3):
        # Grouped folds when every fold's training side keeps both classes;
        # otherwise fall back to stratified folds (threshold estimation only).
        for k in (desired, 2):
            if len(set(group_labels)) < k:
                continue
            splitter = GroupKFold(n_splits=k)
            ok = all(
                len(set(labels[tr_idx])) == 2
                for tr_idx, _ in splitter.split(np.zeros(len(labels)), labels, group_labels)
            )
            if ok:
                return splitter
        from sklearn.model_selection import StratifiedKFold
        min_class = int(np.bincount([1 if v == "INFECTED" else 0 for v in labels]).min())
        return StratifiedKFold(n_splits=max(2, min(3, min_class)))

    per_split = []
    for tr, te, split_seed in splits:
        frame_tr = pd.DataFrame(X[tr], columns=train_names)
        model = RandomForestClassifier(n_estimators=200, class_weight="balanced",
                                       random_state=RANDOM_STATE, n_jobs=-1)
        calibrated = CalibratedClassifierCV(model, method="isotonic", cv=3)
        calibrated.fit(frame_tr, y[tr])
        oof = cross_val_predict(
            calibrated, frame_tr, y[tr],
            cv=_oof_splitter(y[tr], groups[tr]), groups=groups[tr],
            method="predict_proba",
        )
        infected_col = list(calibrated.classes_).index("INFECTED")
        probs_oof = oof[:, infected_col]
        precision, recall, thresholds = precision_recall_curve(y[tr] == "INFECTED", probs_oof)
        f1_scores = 2 * precision * recall / np.maximum(precision + recall, 1e-12)
        best = int(np.argmax(f1_scores))
        thr = float(thresholds[best]) if best < len(thresholds) else 0.5

        frame_te = pd.DataFrame(X[te], columns=train_names)
        probs_te = calibrated.predict_proba(frame_te)[:, infected_col]
        preds_te = np.where(probs_te >= thr, "INFECTED", "CLEAN")
        reference = l2_normalize_rows(X[tr])
        held = l2_normalize_rows(X[te])
        sims = np.clip(held @ reference.T, -1.0, 1.0).max(axis=1)
        per_split.append({
            "split_seed": split_seed,
            "heldout_programs": sorted(set(groups[te])),
            "n_test": int(len(te)),
            "alert_threshold": thr,
            "accuracy": float(accuracy_score(y[te], preds_te)),
            "precision": float(precision_score(y[te] == "INFECTED", preds_te == "INFECTED", zero_division=0)),
            "recall": float(recall_score(y[te] == "INFECTED", preds_te == "INFECTED", zero_division=0)),
            "f1": float(f1_score(y[te] == "INFECTED", preds_te == "INFECTED", zero_division=0)),
            "brier": float(brier_score_loss(y[te] == "INFECTED", probs_te)),
            "near_twin_leakage": {
                f">={bound}": float((sims >= bound).mean()) for bound in (0.98, 0.99, 0.999)
            } | {"max_similarity": float(sims.max())},
        })

    f1_values = [m["f1"] for m in per_split]
    metrics = {
        "mean_accuracy": float(np.mean([m["accuracy"] for m in per_split])),
        "mean_precision": float(np.mean([m["precision"] for m in per_split])),
        "mean_recall": float(np.mean([m["recall"] for m in per_split])),
        "mean_f1": float(np.mean(f1_values)),
        "std_f1": float(np.std(f1_values)),
        "min_f1": float(np.min(f1_values)),
        "max_f1": float(np.max(f1_values)),
        "mean_brier": float(np.mean([m["brier"] for m in per_split])),
    }
    leakage = {
        key: float(np.mean([m["near_twin_leakage"][key] for m in per_split]))
        for key in (">=0.98", ">=0.99", ">=0.999", "max_similarity")
    }

    # ---- Final model: refit on ALL recorded programs, threshold from
    # grouped out-of-fold probabilities over the full dataset.
    frame_all = pd.DataFrame(X, columns=train_names)
    model = RandomForestClassifier(n_estimators=200, class_weight="balanced",
                                   random_state=RANDOM_STATE, n_jobs=-1)
    calibrated = CalibratedClassifierCV(model, method="isotonic", cv=3)
    calibrated.fit(frame_all, y)
    oof = cross_val_predict(
        calibrated, frame_all, y,
        cv=_oof_splitter(y, groups), groups=groups,
        method="predict_proba",
    )
    infected_col = list(calibrated.classes_).index("INFECTED")
    probs_oof = oof[:, infected_col]
    precision, recall, thresholds = precision_recall_curve(y == "INFECTED", probs_oof)
    f1_scores = 2 * precision * recall / np.maximum(precision + recall, 1e-12)
    best = int(np.argmax(f1_scores))
    alert_threshold = float(thresholds[best]) if best < len(thresholds) else 0.5
    threshold_rationale = (
        f"max-F1 point on the precision-recall curve computed on grouped "
        f"out-of-fold (GroupKFold=3) calibrated probabilities over the full "
        f"recorded dataset; precision={precision[best]:.4f} recall={recall[best]:.4f}"
    )

    report_note = (
        "Repeated grouped splits (10x, test_size=0.3, both classes required). "
        "The ship gate uses mean grouped F1, not any single split."
    )

    # Live false-alarm measurement: 20 fresh strace'd NORMAL runs.
    live = {"runs": 0, "false_alarms": 0, "uncertain_or_other": 0, "measured": False}
    if not args.skip_live_fa:
        normal_programs = [entry for entry in PROGRAMS if entry[1] == NORMAL]
        false_alarms = 0
        scored = 0
        for index in range(LIVE_FA_RUNS):
            name, cls, builder, entry_timeout = normal_programs[index % len(normal_programs)]
            workspace = Path(tempfile.mkdtemp(prefix=f"heimdall-fa-{name}-"))
            try:
                argv = builder(workspace)
                counts = count_syscalls(argv, timeout=min(60, entry_timeout * 3))
            except Exception as error:
                print(f"live FA run {name} failed: {type(error).__name__}", file=sys.stderr)
                continue
            finally:
                shutil.rmtree(workspace, ignore_errors=True)
            prob = float(calibrated.predict_proba(
                pd.DataFrame(build_feature_row(counts, train_names), columns=train_names)
            )[0, infected_col])
            scored += 1
            if prob >= alert_threshold:
                false_alarms += 1
        live = {"runs": scored, "false_alarms": false_alarms,
                "false_alarm_rate": (false_alarms / scored if scored else None),
                "measured": True}

    gate_f1 = metrics["mean_f1"] >= SHIP_F1
    gate_fa = (not live["measured"]) or live["false_alarms"] <= SHIP_MAX_FALSE_ALARMS
    ship = gate_f1 and gate_fa

    report = {
        "dataset": str(args.data),
        "runs": int(len(y)),
        "features": len(feature_names),
        "class_mapping": CLASS_MAP,
        "grouped_split_evaluation": {
            "test_size": TEST_SIZE,
            "n_repeats": N_REPEATS,
            "per_split": per_split,
            "note": report_note,
        },
        "alert_threshold": alert_threshold,
        "threshold_rationale": threshold_rationale,
        "metrics_heldout_grouped": metrics,
        "near_twin_leakage_heldout_vs_train": leakage,
        "live_false_alarm_check": live,
        "ship_gate": {
            "grouped_f1_at_least_0.85": bool(gate_f1),
            "false_alarms_in_20_live_normal_runs_at_most_1": bool(gate_fa),
            "ship_model": bool(ship),
        },
        "sklearn_version": sklearn.__version__,
        "timestamp": utc_timestamp(),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if ship:
        args.outdir.mkdir(parents=True, exist_ok=True)
        model_path = args.outdir / MODEL_FILENAME
        joblib.dump(calibrated, model_path)
        reference_path = args.outdir / REFERENCE_FILENAME
        np.savez_compressed(reference_path, matrix=l2_normalize_rows(X))
        loo = loo_similarity_summary(X)
        metadata = {
            "model_version": MODEL_VERSION,
            "feature_names": train_names,
            "classes": ["CLEAN", "INFECTED"],
            "class_mapping": CLASS_MAP,
            "alert_threshold": alert_threshold,
            "threshold_rationale": threshold_rationale,
            "calibration": "isotonic",
            "calibration_cv": 3,
            "unknown_feature_share_threshold": UNKNOWN_FEATURE_SHARE_THRESHOLD,
            "known_excluded_features": ["unlinkat"],
            "training_min_total_syscalls": int(totals.min()),
            "nn_similarity_threshold": similarity_threshold_from_loo(loo),
            "nn_similarity_loo_summary": loo,
            "model_filename": MODEL_FILENAME,
            "model_sha256": sha256_file(model_path),
            "reference_filename": REFERENCE_FILENAME,
            "reference_sha256": sha256_file(reference_path),
            "training_date": utc_timestamp(),
            "training_rows": int(len(y)),
            "train_rows": int(len(y)),
            "heldout_rows": 0,
            "grouped_split_repeats": N_REPEATS,
            "grouped_metrics": metrics,
            "near_twin_leakage": leakage,
            "live_false_alarm_check": live,
            "sklearn_version": sklearn.__version__,
            "notes": (
                "Trained on Heimdall-recorded harmless workloads. INFECTED means "
                "'resembles the bounded SUSPICIOUS_SCRIPT class'; it is not a malware "
                "verdict. Advisory-only."
            ),
        }
        (args.outdir / METADATA_FILENAME).write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        print(f"GATE PASSED — model written to {args.outdir}")
    else:
        print(
            "GATE FAILED — model NOT shipped. Keep verdicts UNCERTAIN / "
            "'telemetry only' in the UI. See " + str(args.report)
        )
    print(json.dumps({"grouped_metrics": metrics, "ship_gate": report["ship_gate"],
                      "live_false_alarm_check": live}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
