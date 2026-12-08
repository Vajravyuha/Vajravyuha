"""Train and evaluate the Heimdall models on the supplied dataset.

Usage:
    python -m heimdall.train --data data/prepared_dataset.csv --outdir artifacts

What this does:

1. Loads data/prepared_dataset.csv (no sample/family identifier column exists,
   so the split is stratified by label only; see eval/leakage_report.py).
2. Trains a RandomForest (200 trees, class_weight balanced), a logistic
   regression baseline and a HistGradientBoosting challenger on the exact
   same stratified 80/20 split (random_state=42) used by the original build.
3. Calibrates the RandomForest with CalibratedClassifierCV (isotonic, 5-fold).
4. Chooses the alert threshold from a precision-recall curve computed on
   out-of-fold calibrated probabilities of the *training* split
   (cross_val_predict, 3 folds).  The held-out 588 rows are never used to
   pick the threshold; they are reported only.
5. Saves the calibrated model, the L2-reference training matrix used for the
   nearest-training-row uncertainty check, and SHA-256 pins of both in
   model_metadata.json.  heimdall.predict refuses to load the model when the
   digests do not match.

Preprocessing goes through heimdall.features, the same function used live.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import cross_val_predict, train_test_split

from heimdall.features import LABEL_COLUMN, build_feature_row, feature_names_from_csv
from heimdall.integrity import MODEL_FILENAME, METADATA_FILENAME, REFERENCE_FILENAME, sha256_file
from heimdall.uncertainty import l2_normalize_rows, loo_similarity_summary, similarity_threshold_from_loo
from heimdall.verdict import utc_timestamp

MODEL_VERSION = "heimdall-rf-2.0"
LABELS = ["CLEAN", "INFECTED"]
INFECTED_INDEX = LABELS.index("INFECTED")
RANDOM_STATE = 42
TEST_SIZE = 0.2
CALIBRATION_METHOD = "isotonic"
CALIBRATION_CV = 5
THRESHOLD_CV = 3  # outer folds for out-of-fold probability estimation on train
UNKNOWN_FEATURE_SHARE_THRESHOLD = 0.05
CLEAR_MARGIN_POINTS = 2.0  # challengers must win by this much (accuracy and macro-F1) to displace RF


def load_dataset(path: Path) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Read the CSV, returning feature order, raw count matrix, and labels."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        if LABEL_COLUMN not in header:
            raise ValueError(f"{path} has no {LABEL_COLUMN!r} column")
        names = feature_names_from_csv(header)
        label_index = header.index(LABEL_COLUMN)
        rows = []
        labels = []
        indices = [header.index(name) for name in names]
        for line_number, row in enumerate(reader, start=2):
            if len(row) != len(header):
                raise ValueError(f"Row {line_number} has {len(row)} fields, expected {len(header)}")
            rows.append([float(row[index]) for index in indices])
            labels.append(row[label_index].strip())
    unknown = sorted(set(labels) - set(LABELS))
    if unknown:
        raise ValueError(f"Unexpected labels: {unknown}")
    return names, np.asarray(rows, dtype=np.float64), np.asarray(labels)


def prepare_matrix(raw: np.ndarray, names: list[str]) -> np.ndarray:
    """Apply the shared preprocessing row by row (training path)."""
    return np.vstack(
        [build_feature_row(dict(zip(names, row)), names) for row in raw]
    )


def write_heldout_csv(
    path: Path, names: list[str], raw: np.ndarray, labels: np.ndarray
) -> None:
    """Persist the exact held-out split used for the equivalence check."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(names + [LABEL_COLUMN])
        for row, label in zip(raw, labels):
            writer.writerow([int(value) for value in row] + [label])


def _counts_scores(model, x: np.ndarray) -> np.ndarray:
    probabilities = model.predict_proba(x)
    return probabilities[:, list(model.classes_).index("INFECTED")]


def binary_metrics(y_true: np.ndarray, scores: np.ndarray, threshold: float) -> dict[str, object]:
    """Classification metrics at a probability threshold."""
    y_binary = (np.asarray(y_true) == "INFECTED").astype(int)
    predictions = (scores >= threshold).astype(int)
    tp = int(((predictions == 1) & (y_binary == 1)).sum())
    fp = int(((predictions == 1) & (y_binary == 0)).sum())
    fn = int(((predictions == 0) & (y_binary == 1)).sum())
    tn = int(((predictions == 0) & (y_binary == 0)).sum())
    matrix = np.array([[tn, fp], [fn, tp]])
    return {
        "threshold": float(threshold),
        "accuracy": float(accuracy_score(y_binary, predictions)),
        "macro_f1": float(f1_score(y_binary, predictions, average="macro")),
        "infected_precision": float(precision_score(y_binary, predictions, zero_division=0)),
        "infected_recall": float(recall_score(y_binary, predictions, zero_division=0)),
        "infected_f1": float(f1_score(y_binary, predictions, zero_division=0)),
        "false_alarm_rate_clean": float(fp / (fp + tn)) if (fp + tn) else 0.0,
        "confusion_matrix": {
            "labels": LABELS,
            "rows_actual_columns_predicted": matrix.tolist(),
        },
        "classification_report": classification_report(
            y_binary, predictions, labels=[0, 1], target_names=LABELS, output_dict=True,
            zero_division=0,
        ),
    }


def evaluate_frozen(y_true: np.ndarray, model, x_test: np.ndarray) -> dict[str, object]:
    scores = _counts_scores(model, x_test)
    predictions = model.predict(x_test)
    matrix = confusion_matrix(y_true, predictions, labels=LABELS)
    return {
        "accuracy": float(accuracy_score(y_true, predictions)),
        "macro_f1": float(f1_score(y_true == "INFECTED", predictions == "INFECTED", average="macro")),
        "confusion_matrix": {
            "labels": LABELS,
            "rows_actual_columns_predicted": matrix.tolist(),
        },
        "classification_report": classification_report(
            y_true, predictions, labels=LABELS, output_dict=True, zero_division=0
        ),
    }


def clear_margin_win(challenger: dict, reference: dict) -> bool:
    """True only if the challenger beats the reference by >= CLEAR_MARGIN_POINTS.

    Measured on held-out accuracy and macro-F1; both must improve.
    """
    accuracy_gain = 100.0 * (challenger["accuracy"] - reference["accuracy"])
    f1_gain = 100.0 * (challenger["macro_f1"] - reference["macro_f1"])
    return accuracy_gain >= CLEAR_MARGIN_POINTS and f1_gain >= CLEAR_MARGIN_POINTS


def select_alert_threshold(
    calibrated_estimator_factory, x_train: pd.DataFrame, y_train: np.ndarray
) -> dict[str, object]:
    """Pick the alert threshold by maximising F1 on out-of-fold probabilities.

    The probabilities come from cross_val_predict over a fresh
    CalibratedClassifierCV(cv=THRESHOLD_CV) fitted on the training split, so
    the held-out test set is never consulted.  Ties break toward the lower
    threshold (more sensitive).
    """
    oof_probabilities = cross_val_predict(
        calibrated_estimator_factory(),
        x_train,
        y_train,
        cv=THRESHOLD_CV,
        method="predict_proba",
    )[:, INFECTED_INDEX]
    binary_truth = (np.asarray(y_train) == "INFECTED").astype(int)
    precision, recall, thresholds = precision_recall_curve(binary_truth, oof_probabilities)
    if len(thresholds) == 0:
        return {
            "alert_threshold": 0.5,
            "max_f1": 0.0,
            "precision_at_threshold": 1.0,
            "recall_at_threshold": 0.0,
            "f1_at_0.5": 0.0,
            "selection": "degenerate: no thresholds on the PR curve; using 0.5",
        }
    f1_values = (
        2 * precision[:-1] * recall[:-1] / np.maximum(precision[:-1] + recall[:-1], 1e-12)
    )
    best = int(np.argmax(f1_values))
    chosen = float(thresholds[best])
    at_half = int(np.argmin(np.abs(thresholds - 0.5)))
    f1_at_half = float(f1_values[at_half])
    return {
        "alert_threshold": chosen,
        "max_f1": float(f1_values[best]),
        "precision_at_threshold": float(precision[best]),
        "recall_at_threshold": float(recall[best]),
        "f1_at_0.5": f1_at_half,
        "oof_probability_min": float(oof_probabilities.min()),
        "oof_probability_median": float(np.median(oof_probabilities)),
        "oof_probability_max": float(oof_probabilities.max()),
        "n_below_0.7_top_probability": int((oof_probabilities < 0.7).sum()),
        "selection": (
            f"max F1 on {THRESHOLD_CV}-fold out-of-fold calibrated probabilities "
            f"(CalibratedClassifierCV isotonic, inner cv={CALIBRATION_CV}) over the "
            f"training split only; held-out set not used"
        ),
    }


def train(data_path: Path, outdir: Path) -> dict[str, object]:
    """Run the full training/evaluation flow and save model + metadata."""
    outdir.mkdir(parents=True, exist_ok=True)
    names, raw, labels = load_dataset(data_path)
    counts_per_run = raw.sum(axis=1)
    training_min_total = int(counts_per_run.min())

    x_train_raw, x_test_raw, y_train, y_test = train_test_split(
        raw, labels, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=labels
    )
    # A DataFrame gives sklearn the feature names, so the saved model carries
    # feature_names_in_ in the exact training order.
    x_train = pd.DataFrame(prepare_matrix(x_train_raw, names), columns=names)
    x_test = pd.DataFrame(prepare_matrix(x_test_raw, names), columns=names)

    forest = RandomForestClassifier(
        n_estimators=200,
        class_weight="balanced",
        random_state=RANDOM_STATE,
        n_jobs=-1,
    )
    baseline = LogisticRegression(
        max_iter=1000,
        class_weight="balanced",
        random_state=RANDOM_STATE,
    )
    challenger = HistGradientBoostingClassifier(
        class_weight="balanced",
        random_state=RANDOM_STATE,
    )
    forest.fit(x_train, y_train)
    baseline.fit(x_train, y_train)
    challenger.fit(x_train, y_train)

    forest_metrics = evaluate_frozen(y_test, forest, x_test)
    baseline_metrics = evaluate_frozen(y_test, baseline, x_test)
    challenger_metrics = evaluate_frozen(y_test, challenger, x_test)

    print(f"Dataset: {len(raw)} rows, {int(np.sum(labels == 'CLEAN'))} CLEAN, "
          f"{int(np.sum(labels == 'INFECTED'))} INFECTED")
    print(f"Syscalls per run: min={training_min_total}, "
          f"median={float(np.median(counts_per_run)):.0f}, max={int(counts_per_run.max())}")
    print(f"Train rows: {len(y_train)}; held-out rows: {len(y_test)}; "
          f"random_state={RANDOM_STATE}; features={len(names)}")
    for title, metrics in (
        ("RandomForest", forest_metrics),
        ("LogisticRegression", baseline_metrics),
        ("HistGradientBoosting", challenger_metrics),
    ):
        print(f"\n=== {title} (uncalibrated, threshold 0.5) ===")
        print(f"Accuracy: {metrics['accuracy']:.6f}  macro-F1: {metrics['macro_f1']:.6f}")
        print("Confusion matrix (rows actual CLEAN/INFECTED, columns predicted):")
        print(np.asarray(metrics["confusion_matrix"]["rows_actual_columns_predicted"]))

    uncalibrated = {
        "random_forest": forest_metrics,
        "logistic_regression": baseline_metrics,
        "hist_gradient_boosting": challenger_metrics,
    }
    selected = "random_forest"  # keep RandomForest unless a challenger wins clearly
    for name in ("hist_gradient_boosting", "logistic_regression"):
        if clear_margin_win(uncalibrated[name], uncalibrated["random_forest"]):
            selected = name
            break
    print(f"\nModel selection: {selected} "
          f"(clear-margin rule: >= {CLEAR_MARGIN_POINTS} pts accuracy and macro-F1 "
          f"over RandomForest on the held-out split)")

    base_specs = {
        "random_forest": lambda: RandomForestClassifier(
            n_estimators=200, class_weight="balanced",
            random_state=RANDOM_STATE, n_jobs=-1,
        ),
        "logistic_regression": lambda: LogisticRegression(
            max_iter=1000, class_weight="balanced", random_state=RANDOM_STATE,
        ),
        "hist_gradient_boosting": lambda: HistGradientBoostingClassifier(
            class_weight="balanced", random_state=RANDOM_STATE,
        ),
    }

    def factory() -> CalibratedClassifierCV:
        return CalibratedClassifierCV(
            estimator=base_specs[selected](),
            method=CALIBRATION_METHOD,
            cv=CALIBRATION_CV,
        )

    print(f"Calibrating the selected model ({selected}; isotonic, cv={CALIBRATION_CV})...")
    calibrated = factory()
    calibrated.fit(x_train, y_train)

    print("Selecting the alert threshold on out-of-fold training probabilities...")
    threshold_report = select_alert_threshold(factory, x_train, y_train)
    alert_threshold = float(threshold_report["alert_threshold"])

    calibrated_at_chosen = binary_metrics(y_test, _counts_scores(calibrated, x_test), alert_threshold)
    calibrated_at_half = binary_metrics(y_test, _counts_scores(calibrated, x_test), 0.5)
    calibrated_brier = float(
        brier_score_loss((y_test == "INFECTED").astype(int), _counts_scores(calibrated, x_test))
    )
    calibrated_log_loss = float(
        log_loss(y_test, calibrated.predict_proba(x_test), labels=LABELS)
    )

    print("\n=== Calibrated selected model ===")
    print(f"Alert threshold chosen: {alert_threshold:.6f}")
    print(f"  max F1 on training out-of-fold probabilities: {threshold_report['max_f1']:.4f} "
          f"(precision={threshold_report['precision_at_threshold']:.4f}, "
          f"recall={threshold_report['recall_at_threshold']:.4f}; F1 at 0.5 was "
          f"{threshold_report['f1_at_0.5']:.4f})")
    for label, metrics in (("chosen threshold", calibrated_at_chosen), ("0.5 reference", calibrated_at_half)):
        print(f"Held-out metrics @ {label} ({metrics['threshold']:.4f}): "
              f"accuracy={metrics['accuracy']:.6f} macro-F1={metrics['macro_f1']:.6f} "
              f"infected-recall={metrics['infected_recall']:.4f} "
              f"false-alarm-rate={metrics['false_alarm_rate_clean']:.4f}")
        print(np.asarray(metrics["confusion_matrix"]["rows_actual_columns_predicted"]))
    print(f"Brier score: {calibrated_brier:.6f}; log loss: {calibrated_log_loss:.6f}")

    model_path = outdir / MODEL_FILENAME
    joblib.dump(calibrated, model_path)
    model_sha256 = sha256_file(model_path)

    preprocessed = x_train.to_numpy(dtype=np.float32)
    reference_path = outdir / REFERENCE_FILENAME
    np.savez_compressed(reference_path, matrix=l2_normalize_rows(preprocessed))
    reference_sha256 = sha256_file(reference_path)
    loo = loo_similarity_summary(preprocessed)
    nn_threshold = similarity_threshold_from_loo(loo)

    metadata = {
        "model_version": MODEL_VERSION,
        "feature_names": names,
        "n_features": len(names),
        "classes": list(calibrated.classes_),
        "estimator": f"CalibratedClassifierCV({selected}, isotonic, cv={CALIBRATION_CV})",
        "selected_model": selected,
        "calibration": {
            "method": CALIBRATION_METHOD,
            "cv": CALIBRATION_CV,
            "base_estimator": selected,
        },
        "alert_threshold": alert_threshold,
        "threshold_rationale": (
            f"{threshold_report['selection']}; threshold = {alert_threshold:.6f} "
            f"(training OOF max F1 = {threshold_report['max_f1']:.4f}). "
            "Not the 0.5 default. The 588-row held-out set was not used to choose it."
        ),
        "threshold_selection": threshold_report,
        "training_min_total_syscalls": training_min_total,
        "nn_similarity_threshold": float(nn_threshold),
        "nn_similarity_method": (
            "cosine similarity to nearest training row after shared preprocessing; "
            f"threshold = {loo['percentile_used']}th percentile of the training "
            "leave-one-out nearest-neighbour distribution (a live row farther from "
            "its nearest neighbour than 95% of training rows is treated as atypical)"
        ),
        "loo_similarity_summary": loo,
        "unknown_feature_share_threshold": UNKNOWN_FEATURE_SHARE_THRESHOLD,
        "known_excluded_features": ["unlinkat"],
        "model_filename": MODEL_FILENAME,
        "model_sha256": model_sha256,
        "reference_filename": REFERENCE_FILENAME,
        "reference_sha256": reference_sha256,
        "sklearn_version": sklearn.__version__,
        "training_date": utc_timestamp(),
        "training_rows": int(len(raw)),
        "train_rows": int(len(y_train)),
        "heldout_rows": int(len(y_test)),
        "random_state": RANDOM_STATE,
        "test_size": TEST_SIZE,
        "baseline": "LogisticRegression(max_iter=1000, class_weight=balanced)",
        "challenger": "HistGradientBoostingClassifier(class_weight=balanced, random_state=42)",
        "clear_margin_rule": (
            f"a challenger displaces RandomForest only if it improves held-out accuracy "
            f"and macro-F1 by >= {CLEAR_MARGIN_POINTS} percentage points each"
        ),
        "metrics": {
            "random_forest": forest_metrics,
            "logistic_regression": baseline_metrics,
            "hist_gradient_boosting": challenger_metrics,
            "calibrated_selected_at_chosen_threshold": calibrated_at_chosen,
            "calibrated_selected_at_0.5": calibrated_at_half,
            "calibrated_selected_brier": calibrated_brier,
            "calibrated_selected_log_loss": calibrated_log_loss,
        },
    }
    (outdir / METADATA_FILENAME).write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    heldout_path = outdir.parent / "data" / "heldout_test.csv"
    write_heldout_csv(heldout_path, names, x_test_raw, y_test)
    print(f"\nSaved {model_path}, {outdir / METADATA_FILENAME}, {reference_path}, {heldout_path}")
    print(f"Model SHA-256: {model_sha256}")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/prepared_dataset.csv"))
    parser.add_argument("--outdir", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    train(args.data, args.outdir)


if __name__ == "__main__":
    main()
