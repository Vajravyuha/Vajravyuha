"""``heimdall scan -- <command>``: collect, score, validate, log, alert.

Heimdall never kills, blocks, or restarts anything.  A non-zero exit code is
only used for Heimdall's own setup/runtime errors, never for an INFECTED or
UNCERTAIN verdict.  Every verdict is labelled ``experimental`` and
``advisory``; it is information for an operator, not a control signal.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from heimdall import collector
from heimdall.decision import DEFAULT_MIN_SYSCALLS, decide
from heimdall.predict import alert_threshold, infected_probability, load_bundle, load_reference
from heimdall.verdict import (
    append_verdict_log,
    build_verdict,
    render_verdict,
    validate_verdict,
)

LOGGER = logging.getLogger("heimdall.cli")


def scan(
    command: Sequence[str],
    *,
    artifacts_dir: str | Path = Path("artifacts"),
    threshold: float | None = None,
    min_syscalls: int = DEFAULT_MIN_SYSCALLS,
    log_path: str | Path | None = None,
    collect_fn=None,
    deliver: bool = True,
) -> dict:
    """Run one scan.  ``collect_fn`` is injectable for mocked-count tests."""
    artifacts_dir = Path(artifacts_dir)
    model, metadata = load_bundle(artifacts_dir)  # integrity check happens first
    reference = load_reference(artifacts_dir)
    if reference is None:
        LOGGER.warning(
            "heimdall.reference_missing path=%s reason=nearest_training_row_too_far_check_will_be_skipped",
            artifacts_dir / "train_reference.npz",
        )

    result = (collect_fn or collector.collect)(command)
    total = int(result.total_syscalls)

    threshold_value, threshold_rationale = (
        (float(threshold), "--threshold command line override")
        if threshold is not None
        else alert_threshold(metadata)
    )

    if total < min_syscalls:
        probability = None
    else:
        probability = infected_probability(model, result.counts)

    decision = decide(
        counts=result.counts,
        total_syscalls=total,
        probability=probability,
        feature_names=list(metadata.get("feature_names") or getattr(model, "feature_names_in_", [])),
        metadata=metadata,
        reference=reference,
        min_syscalls=min_syscalls,
        alert_threshold=threshold_value,
    )

    verdict = build_verdict(
        command=command,
        counts=result.counts,
        total_syscalls=total,
        verdict=decision["verdict"],
        infected_probability=decision["infected_probability"],
        threshold_used=decision["alert_threshold"],
        threshold_rationale=threshold_rationale,
        model_version=metadata["model_version"],
        uncertainty_checks_fired=decision["uncertainty_checks_fired"],
        uncertainty_checks_skipped=decision["uncertainty_checks_skipped"],
        nearest_training_similarity=decision["nearest_training_similarity"],
        unknown_feature_share=decision["unknown_feature_share"],
    )
    validate_verdict(verdict)

    destination = log_path or os.environ.get("HEIMDALL_LOG_PATH", "logs/verdicts.jsonl")
    append_verdict_log(destination, verdict)

    if deliver:
        from heimdall.adapters import deliver_to_atlas, deliver_to_core

        for name, delivery in (
            ("core", deliver_to_core),
            ("atlas", deliver_to_atlas),
        ):
            try:
                delivery(verdict)
            except Exception as error:  # a bad adapter cannot fail the scan
                LOGGER.error(
                    "heimdall.delivery_error target=%s type=%s", name, type(error).__name__
                )

    return verdict


def _watch_main(argv: list[str]) -> int:
    """Entry point for ``heimdall watch``; all config comes from the environment."""
    import argparse

    from heimdall import watch as watch_module

    parser = argparse.ArgumentParser(prog="heimdall watch", description=watch_module.__doc__)
    parser.add_argument(
        "--max-loops",
        type=int,
        default=None,
        help="stop after N poll iterations (default: run forever)",
    )
    args = parser.parse_args(argv)
    try:
        config = watch_module.WatchConfig(os.environ)
    except watch_module.WatchError as error:
        LOGGER.error("heimdall.watch_config %s", error)
        return 1
    return watch_module.run_forever(config, max_loops=args.max_loops)


def _record_main(argv: list[str]) -> int:
    from heimdall import record as record_module

    return record_module.main(argv)


def _retrain_recorded_main(argv: list[str]) -> int:
    from heimdall.train_recorded import main as retrain_main

    return retrain_main(argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="heimdall", description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Override the calibrated alert threshold from the model metadata "
        "(default: use the threshold chosen on the precision-recall curve at train time).",
    )
    parser.add_argument("--min-syscalls", type=int, default=DEFAULT_MIN_SYSCALLS)
    parser.add_argument("--log-path", type=Path)
    parser.add_argument("--no-adapters", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    if arguments and arguments[0] == "record":
        return _record_main(arguments[1:])
    if arguments and arguments[0] == "watch":
        return _watch_main(arguments[1:])
    if arguments and arguments[0] == "retrain-recorded":
        return _retrain_recorded_main(arguments[1:])

    if not arguments or arguments[0] != "scan" or "--" not in arguments:
        print(
            "usage: heimdall scan -- <command>\n"
            "       heimdall record [--out data/recorded_dataset.csv] [--reps N] [--list]\n"
            "       heimdall watch [--max-loops N]   (configure via environment)\n"
            "       heimdall retrain-recorded [--data data/recorded_dataset.csv]",
            file=sys.stderr,
        )
        return 2

    separator = arguments.index("--")
    options = build_parser().parse_args(arguments[1:separator])
    command = arguments[separator + 1 :]
    if not command:
        print("usage: heimdall scan -- <command>", file=sys.stderr)
        return 2

    try:
        verdict = scan(
            command,
            artifacts_dir=options.artifacts,
            threshold=options.threshold,
            min_syscalls=options.min_syscalls,
            log_path=options.log_path,
            deliver=not options.no_adapters,
        )
    except Exception as error:
        LOGGER.error("heimdall.scan_failed type=%s detail=%s", type(error).__name__, error)
        return 1

    print(render_verdict(verdict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
