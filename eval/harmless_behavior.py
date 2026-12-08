#!/usr/bin/env python3
"""HARMLESS fake behavior used as a scan target.  No real malware.

Creates a temporary directory and repeatedly reads files, renames them,
deletes and recreates them, and spawns short child processes.  Scan it with:

    heimdall scan -- python3 eval/harmless_behavior.py --rounds 25 --files 30
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=25)
    parser.add_argument("--files", type=int, default=30)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="heimdall-harmless-") as directory:
        root = Path(directory)
        paths = []
        for index in range(args.files):
            path = root / f"file_{index}.txt"
            path.write_text(f"harmless content {index}\n", encoding="utf-8")
            paths.append(path)

        for round_number in range(args.rounds):
            for index, path in enumerate(paths):
                content = path.read_text(encoding="utf-8")  # read
                renamed = path.with_name(f"file_{index}_r{round_number}.txt")
                path.rename(renamed)  # rename
                renamed.write_text(content + "x", encoding="utf-8")
                paths[index] = renamed
            victim = paths[round_number % len(paths)]
            victim.unlink()  # delete
            victim.write_text("recreated\n", encoding="utf-8")  # recreate

            child = subprocess.Popen(
                [sys.executable, "-c", "pass"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            child.wait()

        print(f"Completed {args.rounds} harmless rounds over {args.files} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
