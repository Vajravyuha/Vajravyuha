#!/usr/bin/env python3
"""Honest evaluation of the Heimdall held-out split.

What it measures (all on the SAME stratified 80/20 split used by heimdall.train,
random_state=42):

1. For every held-out row, the cosine similarity to its nearest training row
   (rows L2-normalised after the shared heimdall.features preprocessing).
   Reports the distribution and the share of rows at >= 0.999, >= 0.99, >= 0.98.
2. Held-out accuracy separately for rows that have a near-twin in training and
   rows that do not (near-twin threshold reported for 0.999 / 0.99 / 0.98).
   A near-twin is NOT proof of leakage — the same malware sample can produce
   genuinely near-identical syscall counts — but a near-twin means the
   held-out accuracy overstates how well the model generalises to unseen
   samples, and must be read that way.
3. Sample/family identifier handling.  If the CSV carries a sample or family
   identifier column, a grouped split (no group in both train and test) is run
   and its metrics are reported.  The supplied prepared_dataset.csv has NO such
   column (only raw syscall-count columns and `label`), so the grouped split is
   NOT run and that fact is stated in the report.  Use --group-column to point
   at one if your CSV has it.
4. Model comparison on the identical split: RandomForest vs LogisticRegression
   vs HistGradientBoosting (all class_weight=balanced).  RandomForest is kept
   unless a challenger beats it by a clear margin (>= 2 percentage points on
   held-out accuracy AND macro-F1); the rule is evaluated and printed.

Usage:
    python eval/leakage_report.py [--data data/prepared_dataset.csv]
                                  [--artifacts artifacts]
                                  [--group-column NAME]
                                  [--out results/leakage_report.md]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import GroupShuffleSplit, train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from heimdall import train as train_module  # noqa: E402
from heimdall.features import build_feature_row  # noqa: E402
from heimdall.uncertainty import l2_normalize_rows  # noqa: E402

IDENTIFIER_CANDIDATES = (
    "sample_id", "sample", "family_id", "family", "family_name", "malware_family",
    "file_name", "filename", "file", "path", "sha256", "sha1", "md5", "hash",
    "id", "uid", "uuid", "program_id", "run_id",
)
NEAR_TWIN_THRESHOLDS = (0.999, 0.99, 0.98)
CLEAR_MARGIN_POINTS = 2.0
RANDOM_STATE = 42


def max_cosine_to_train(test_rows: np.ndarray, train_rows: np.ndarray) -> np.ndarray:
    normed_train = l2_normalize_rows(train_rows)
    normed_test = l2_normalize_rows(test_rows)
    best = np.full(normed_test.shape[0], -1.0, dtype=np.float64)
    block = 512
    for start in range(0, normed_test.shape[0], block):
        stop = min(start + block, normed_test.shape[0])
        sims = normed_test[start:stop] @ normed_train.T
        best[start:stop] = sims.max(axis=1)
    return best


def strata_metrics(
    y_true: np.ndarray,
    predictions: np.ndarray,
    near_twin: np.ndarray,
) -> list[tuple[str, int, float | None]]:
    """Accuracy overall / with near-twin / without near-twin."""
    out: list[tuple[str, int, float | None]] = []
    for label, mask in (
        ("all held-out rows", np.ones(len(y_true), dtype=bool)),
        ("rows WITH a near-twin", near_twin),
        ("rows WITHOUT a near-twin", ~near_twin),
    ):
        count = int(mask.sum())
        accuracy = float(accuracy_score(y_true[mask], predictions[mask])) if count else None
        out.append((label, count, accuracy))
    return out


def evaluate_at_0_5(y_true, model, x_test) -> dict[str, object]:
    predictions = model.predict(x_test)
    return {
        "accuracy": float(accuracy_score(y_true, predictions)),
        "macro_f1": float(f1_score(y_true, predictions, average="macro")),
        "confusion_matrix": confusion_matrix(y_true, predictions, labels=["CLEAN", "INFECTED"]).tolist(),
    }


def find_identifier_column(header: list[str], group_column: str | None) -> str | None:
    if group_column:
        if group_column not in header:
            raise ValueError(f"--group-column {group_column!r} is not a column in the CSV")
        return group_column
    exact = [name for name in header if name.lower() in IDENTIFIER_CANDIDATES]
    return exact[0] if exact else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "prepared_dataset.csv")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--group-column", default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "leakage_report.md")
    args = parser.parse_args()

    with args.data.open(newline="", encoding="utf-8") as handle:
        header = next(csv.reader(handle))

    names, raw, labels = train_module.load_dataset(args.data)
    x_train_raw, x_test_raw, y_train, y_test = train_test_split(
        raw, labels, test_size=0.2, random_state=RANDOM_STATE, stratify=labels
    )
    x_train = train_module.prepare_matrix(x_train_raw, names)
    x_test = train_module.prepare_matrix(x_test_raw, names)
    x_test_df = pd.DataFrame(x_test, columns=names)
    x_train_df = pd.DataFrame(x_train, columns=names)

    sims = max_cosine_to_train(x_test, x_train)
    sim_stats = {
        "min": float(sims.min()),
        "p1": float(np.percentile(sims, 1)),
        "p5": float(np.percentile(sims, 5)),
        "p50": float(np.percentile(sims, 50)),
        "p95": float(np.percentile(sims, 95)),
        "p99": float(np.percentile(sims, 99)),
        "max": float(sims.max()),
    }
    shares = {t: float((sims >= t).mean()) for t in NEAR_TWIN_THRESHOLDS}
    counts = {t: int((sims >= t).sum()) for t in NEAR_TWIN_THRESHOLDS}

    forest = RandomForestClassifier(
        n_estimators=200, class_weight="balanced", random_state=RANDOM_STATE, n_jobs=-1
    )
    baseline = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=RANDOM_STATE)
    challenger = HistGradientBoostingClassifier(class_weight="balanced", random_state=RANDOM_STATE)
    forest.fit(x_train_df, y_train)
    baseline.fit(x_train_df, y_train)
    challenger.fit(x_train_df, y_train)

    model_metrics = {
        "random_forest": evaluate_at_0_5(y_test, forest, x_test_df),
        "logistic_regression": evaluate_at_0_5(y_test, baseline, x_test_df),
        "hist_gradient_boosting": evaluate_at_0_5(y_test, challenger, x_test_df),
    }
    forest_predictions = forest.predict(x_test_df)

    strata: dict[float, list[tuple[str, int, float | None]]] = {
        t: strata_metrics(y_test, forest_predictions, sims >= t) for t in NEAR_TWIN_THRESHOLDS
    }

    calibrated_metrics = None
    metadata_path = args.artifacts / "model_metadata.json"
    if metadata_path.is_file():
        try:
            from heimdall.predict import load_bundle  # integrity check included

            model, metadata = load_bundle(args.artifacts)
            calibrated_metrics = metadata.get("metrics", {}).get(
                "calibrated_selected_at_chosen_threshold"
            )
        except Exception as error:  # report honestly, never fabricate
            calibrated_metrics = {"error": f"{type(error).__name__}: {error}"}

    # Sample/family identifier handling (grouped split only if one exists).
    identifier = find_identifier_column(header, args.group_column)
    grouped_metrics = None
    if identifier is None:
        grouped_note = (
            "No sample/family identifier column exists in the supplied CSV "
            "(checked: all plausible identifier names; only raw syscall-count "
            "columns and `label` are present). A grouped split was therefore "
            "NOT run. Held-out rows may share a malware sample or behavior "
            "family with training rows; the headline held-out accuracy must "
            "not be read as detection of unseen samples."
        )
    else:
        with args.data.open(newline="", encoding="utf-8") as handle:
            group_values = np.array(
                [row[identifier] for row in csv.DictReader(handle)]
            )
        splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=RANDOM_STATE)
        train_idx, test_idx = next(splitter.split(raw, labels, groups=group_values))
        x_train_g = train_module.prepare_matrix(raw[train_idx], names)
        x_test_g = train_module.prepare_matrix(raw[test_idx], names)
        grouped_forest = RandomForestClassifier(
            n_estimators=200, class_weight="balanced",
            random_state=RANDOM_STATE, n_jobs=-1,
        )
        grouped_forest.fit(pd.DataFrame(x_train_g, columns=names), labels[train_idx])
        grouped_metrics = evaluate_at_0_5(
            labels[test_idx], grouped_forest, pd.DataFrame(x_test_g, columns=names)
        )
        grouped_metrics["group_column"] = identifier
        grouped_metrics["n_groups"] = int(len(set(group_values)))
        grouped_note = (
            f"Grouped split on column {identifier!r}: train and test share no "
            f"group ({grouped_metrics['n_groups']} groups). Treat this number "
            "as the honest generalisation estimate."
        )

    # Model selection under the clear-margin rule.
    hgb = model_metrics["hist_gradient_boosting"]
    lr = model_metrics["logistic_regression"]
    rf = model_metrics["random_forest"]
    challenger_wins = (
        100 * (hgb["accuracy"] - rf["accuracy"]) >= CLEAR_MARGIN_POINTS
        and 100 * (hgb["macro_f1"] - rf["macro_f1"]) >= CLEAR_MARGIN_POINTS
    )
    lr_wins = (
        100 * (lr["accuracy"] - rf["accuracy"]) >= CLEAR_MARGIN_POINTS
        and 100 * (lr["macro_f1"] - rf["macro_f1"]) >= CLEAR_MARGIN_POINTS
    )
    if challenger_wins:
        selection = "hist_gradient_boosting wins by the clear-margin rule; switching is justified"
    elif lr_wins:
        selection = "logistic_regression wins by the clear-margin rule; switching is justified"
    else:
        selection = "random_forest kept: no challenger beat it by >= 2 points on accuracy AND macro-F1"

    lines = [
        "# Heimdall leakage / generalisation report",
        "",
        f"Data: `{args.data}` ({len(raw)} rows, {len(names)} features).",
        f"Split: stratified 80/20, random_state={RANDOM_STATE} "
        f"({len(y_train)} train / {len(y_test)} held-out).",
        "",
        "## Cosine similarity to nearest training row (after shared preprocessing)",
        "",
        f"- min={sim_stats['min']:.6f}  p1={sim_stats['p1']:.6f}  p5={sim_stats['p5']:.6f}  "
        f"median={sim_stats['p50']:.6f}  p95={sim_stats['p95']:.6f}  p99={sim_stats['p99']:.6f}  "
        f"max={sim_stats['max']:.6f}",
        "",
        "| Threshold | Held-out rows at or above | Share |",
        "|---|---|---|",
    ]
    for t in NEAR_TWIN_THRESHOLDS:
        lines.append(f"| >= {t:.3f} | {counts[t]} / {len(y_test)} | {shares[t] * 100:.2f}% |")

    lines += ["", "## Held-out accuracy with vs without a near-twin (RandomForest, 0.5)", ""]
    for t in NEAR_TWIN_THRESHOLDS:
        lines.append(f"### Near-twin threshold >= {t:.3f}")
        lines.append("")
        lines.append("| Stratum | Rows | Accuracy |")
        lines.append("|---|---|---|")
        for label, count, accuracy in strata[t]:
            shown = f"{accuracy:.6f}" if accuracy is not None else "n/a (0 rows)"
            lines.append(f"| {label} | {count} | {shown} |")
        lines.append("")

    lines += [
        "A near-twin is **not proof of leakage** (the same sample can legitimately",
        "produce near-identical syscall counts; labels are per program run, not",
        "per sample). It does mean the held-out score overstates generalisation",
        "to unseen samples, and it must not be quoted as a clean estimate.",
        "",
        "## Sample / family identifier handling",
        "",
        grouped_note,
    ]
    if grouped_metrics is not None:
        lines += [
            "",
            f"- Grouped-split accuracy: {grouped_metrics['accuracy']:.6f} "
            f"(macro-F1 {grouped_metrics['macro_f1']:.6f})",
            f"- Group column: `{grouped_metrics['group_column']}`; groups: {grouped_metrics['n_groups']}",
        ]

    lines += [
        "",
        "## Model comparison (identical split, uncalibrated, threshold 0.5)",
        "",
        "| Model | Accuracy | Macro-F1 | Confusion [[CLEAN→CLEAN, CLEAN→INFECTED], [INFECTED→CLEAN, INFECTED→INFECTED]] |",
        "|---|---|---|---|",
    ]
    for name, metrics in model_metrics.items():
        matrix = metrics["confusion_matrix"]
        lines.append(
            f"| {name} | {metrics['accuracy']:.6f} | {metrics['macro_f1']:.6f} | "
            f"{json.dumps(matrix)} |"
        )
    lines += ["", f"**Selection:** {selection}.", ""]

    if calibrated_metrics is not None:
        lines += ["", "## Calibrated selected model (from artifacts)", ""]
        if "error" in calibrated_metrics:
            lines.append(f"Could not load the saved artifacts: {calibrated_metrics['error']}")
        else:
            lines.append(
                f"- Threshold: {calibrated_metrics['threshold']:.6f}; "
                f"accuracy {calibrated_metrics['accuracy']:.6f}; "
                f"macro-F1 {calibrated_metrics['macro_f1']:.6f}; "
                f"INFECTED recall {calibrated_metrics['infected_recall']:.4f}; "
                f"false-alarm rate {calibrated_metrics['false_alarm_rate_clean']:.4f}"
            )
    lines.append("")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    print(f"Nearest-training-row cosine: min={sim_stats['min']:.4f} median={sim_stats['p50']:.4f} max={sim_stats['max']:.4f}")
    for t in NEAR_TWIN_THRESHOLDS:
        print(f"  >= {t}: {counts[t]}/{len(y_test)} rows ({shares[t] * 100:.2f}%)")
    print(f"Model selection: {selection}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
