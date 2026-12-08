#!/usr/bin/env python3
"""Live false-alarm test: scan ordinary programs with the real eBPF collector.

Nothing is killed or blocked.  Each command is run once, its verdict is
appended to results/false_alarms.jsonl, and a summary is printed.  This
script requires root/eBPF privileges and cgroup v2; it cannot run in a
restricted sandbox.

Server workloads: run with a fixed observation window and loopback traffic
(e.g. `timeout 30 <server>` plus a `curl` loop from another shell, or have the
server exit after N requests). A bounded python3 `http.server` example is
included below; replace it with your real server workload before showing
verdicts to anyone. For an offline proxy measurement (strace-based) see
`eval/measure_false_alarms.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from heimdall.cli import scan

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = [
    ["git", "--version"],
    [sys.executable, "-c", "print('normal python run')"],
    ["gcc", "--version"],
    ["apt-get", "update"],
    # Bounded server workload: serves for 15s then exits. Generate loopback
    # traffic while it runs (e.g. `for i in $(seq 1 200); do curl -sf -o
    # /dev/null http://127.0.0.1:8137/; done`) before trusting the result.
    ["timeout", "-s", "TERM", "15", sys.executable, "-m", "http.server", "8137"],
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "results" / "false_alarms_live.jsonl"
    )
    parser.add_argument("--no-adapters", action="store_true")
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    results = []
    for command in COMMANDS:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "command": " ".join(command),
        }
        try:
            verdict = scan(
                command,
                artifacts_dir=args.artifacts,
                deliver=not args.no_adapters,
            )
            record.update(
                verdict=verdict["verdict"],
                infected_probability=verdict["infected_probability"],
                total_syscalls=verdict["total_syscalls"],
                uncertainty_checks_fired=verdict["uncertainty_checks_fired"],
            )
        except Exception as error:
            record.update(verdict="ERROR", error=f"{type(error).__name__}: {error}")
        results.append(record)
        print(json.dumps(record, sort_keys=True), flush=True)
        with args.output.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")

    scored = [r for r in results if r["verdict"] in {"CLEAN", "INFECTED"}]
    false_alarms = sum(1 for r in scored if r["verdict"] == "INFECTED")
    summary = {
        "commands": len(results),
        "scored": len(scored),
        "clean": sum(1 for r in scored if r["verdict"] == "CLEAN"),
        "infected": false_alarms,
        "uncertain": sum(1 for r in results if r["verdict"] == "UNCERTAIN"),
        "insufficient_data": sum(1 for r in results if r["verdict"] == "INSUFFICIENT_DATA"),
        "errors": sum(1 for r in results if r["verdict"] == "ERROR"),
        "false_alarm_rate_of_scored": (
            false_alarms / len(scored) if scored else None
        ),
    }
    print("SUMMARY " + json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
