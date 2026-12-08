#!/usr/bin/env bash
# Heimdall setup for a real Linux host (cgroup v2 + eBPF privileges required).
# Least privilege: this script does not require you to run Heimdall itself as
# full root on modern kernels - see the capabilities section in HEIMDALL.md.
set -euo pipefail

cd "$(dirname "$0")"

echo "Installing apt packages (needs sudo/root)..."
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip python3-bpfcc bpfcc-tools linux-libc-dev strace

echo "Creating .venv with --system-site-packages so python3-bpfcc is visible..."
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install --no-deps -e .

echo
echo "Training deterministically from data/prepared_dataset.csv (fixed seeds)..."
.venv/bin/python -m heimdall.train --data data/prepared_dataset.csv --outdir artifacts

echo
echo "Ready. Example advisory scan (never blocks anything):"
echo "  HEIMDALL_LOG_PATH=logs/verdicts.jsonl .venv/bin/heimdall scan -- python3 eval/harmless_behavior.py --rounds 5"
echo
echo "Measured false-alarm rates on this machine: HEIMDALL.md (see eval/measure_false_alarms.py)"
