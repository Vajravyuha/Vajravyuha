#!/usr/bin/env python3
"""Measure false alarms on ordinary programs and on server workloads.

Why strace: this sandbox has no eBPF support and is unprivileged for BCC, so
the live collector cannot run here.  ``strace -c -f`` gives an independent,
offline count of syscall-name totals per traced run (names match the active
architecture's table in heimdall.syscalls — x86_64 or aarch64).  It is a documented proxy for the eBPF
path, not the production collector: strace adds ptrace overhead, counts are
taken per traced process tree, and a few exotic syscalls may appear under
names that are not in the active table (those count as "unknown features",
which is exactly what the unknown-feature-share uncertainty check is for).

Short commands (e.g. ``git --version``) make far fewer than the 5,000-call
floor and correctly score INSUFFICIENT_DATA; they are reported but not counted
toward the false-alarm rate.

Usage:
    python eval/measure_false_alarms.py [--artifacts artifacts]
        [--out results/false_alarms.jsonl] [--summary results/false_alarms.md]

Requires: strace (apt-get install strace).  Server workloads use only local
loopback traffic.  Nothing is killed, blocked or restarted except the traced
server processes themselves, which are stopped with their documented stop
mechanism after a fixed work window.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from heimdall.decision import decide  # noqa: E402
from heimdall.predict import alert_threshold, infected_probability, load_bundle, load_reference  # noqa: E402
from heimdall.syscalls import SYSCALL_NUMBERS  # noqa: E402
from heimdall.verdict import build_verdict, validate_verdict  # noqa: E402

SUMMARY_LINE = re.compile(
    r"^\s*[\d.]+\s+[\d.]+\s+[\d.]+\s+(\d+)\s+(?:\d+)?\s*([a-z_0-9]+)\s*$"
)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def parse_strace_summary(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = SUMMARY_LINE.match(line)
        if not match:
            continue
        calls, name = int(match.group(1)), match.group(2)
        # The strace -c footer line ends in the literal token "total"; without
        # this skip it would be counted as a pseudo-syscall (~double totals).
        if name in {"syscall", "total"} or calls == 0:
            continue
        counts[name] = counts.get(name, 0) + calls
    return counts


def wait_for_port(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def run_traced(argv: list[str], log_path: Path, timeout: float = 120.0) -> int:
    return subprocess.run(
        ["strace", "-c", "-f", "-o", str(log_path), *argv],
        timeout=timeout,
    ).returncode


def score(command: list[str], counts: dict[str, int], model, metadata, reference) -> dict:
    total = int(sum(counts.values()))
    threshold_value, threshold_rationale = alert_threshold(metadata)
    probability = None if total < 5000 else infected_probability(model, counts)
    decision = decide(
        counts=counts,
        total_syscalls=total,
        probability=probability,
        feature_names=list(metadata.get("feature_names") or list(model.feature_names_in_)),
        metadata=metadata,
        reference=reference,
        alert_threshold=threshold_value,
    )
    verdict = build_verdict(
        command=command,
        counts=counts,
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
    return verdict


def normal_workloads() -> list[dict]:
    big_c = Path(tempfile.gettempdir()) / "heimdall_false_alarm_target.c"
    big_c.write_text(
        "\n".join(
            f"volatile long heimdall_fn_{i}(long x) {{ return x * {i} + {i % 7}; }}"
            for i in range(4000)
        )
        + "\nint main(void){ long s = 0; for (long i = 0; i < 4000; i++) s += heimdall_fn_0(i); return (int)s; }\n",
        encoding="utf-8",
    )
    return [
        {"id": "git_version", "argv": ["git", "--version"], "kind": "normal"},
        {
            "id": "harmless_file_churn",
            "argv": [sys.executable, str(ROOT / "eval" / "harmless_behavior.py"),
                     "--rounds", "25", "--files", "30"],
            "kind": "normal",
        },
        {
            "id": "gcc_compile_generated",
            "argv": ["gcc", "-O2", "-c", str(big_c), "-o", str(big_c) + ".o"],
            "kind": "normal",
        },
        {
            "id": "usr_tree_walk",
            "argv": ["sh", "-c", "find /usr -type f -print | head -40000 > /dev/null"],
            "kind": "normal",
        },
        {"id": "python_stdlib_import_churn", "argv": [
            sys.executable, "-c",
            "import json, csv, hashlib, pathlib, re, sqlite3, xml.etree.ElementTree, http.server;"
            "print('stdlib import churn ok')",
        ], "kind": "normal"},
        {"id": "python_sha256_usr_bin", "argv": [
            sys.executable, "-c",
            "import hashlib, glob\n"
            "n = 0\n"
            "for f in glob.glob('/usr/bin/*'):\n"
            "    try:\n"
            "        hashlib.sha256(open(f, 'rb').read()).hexdigest()\n"
            "        n += 1\n"
            "    except OSError:\n"
            "        pass\n"
            "print('hashed', n, 'files')",
        ], "kind": "normal"},
    ]


def server_workloads() -> list[dict]:
    port_node = free_port()
    port_py = free_port()
    port_nginx = free_port()
    tmp = Path(tempfile.mkdtemp(prefix="heimdall-nginx-"))
    (tmp / "index.html").write_text("heimdall false-alarm probe\n" + "x" * 1024, encoding="utf-8")
    nginx_conf = tmp / "nginx.conf"
    nginx_conf.write_text(
        f"pid {tmp}/nginx.pid;\n"
        f"error_log {tmp}/error.log;\n"
        f"events {{ worker_connections 64; }}\n"
        f"http {{\n"
        f"  access_log {tmp}/access.log;\n"
        f"  client_body_temp_path {tmp}/body;\n"
        f"  proxy_temp_path {tmp}/proxy;\n"
        f"  fastcgi_temp_path {tmp}/fastcgi;\n"
        f"  uwsgi_temp_path {tmp}/uwsgi;\n"
        f"  scgi_temp_path {tmp}/scgi;\n"
        f"  server {{ listen 127.0.0.1:{port_nginx}; root {tmp}; }}\n"
        f"}}\n",
        encoding="utf-8",
    )
    node_server = (
        "const http=require('http'); let n=0;"
        "const s=http.createServer((q,r)=>{r.end(Buffer.alloc(1024,65));"
        "if(++n>=3000){s.close();setImmediate(()=>process.exit(0));}});"
        f"s.listen({port_node},'127.0.0.1');"
    )
    return [
        {
            "id": "node_http_static_3000_requests",
            "kind": "server",
            "port": port_node,
            "argv": ["node", "-e", node_server],
            "hammer": f"for i in $(seq 1 3000); do curl -sf -o /dev/null http://127.0.0.1:{port_node}/; done",
        },
        {
            "id": "python_http_static_400_requests",
            "kind": "server",
            "port": port_py,
            "argv": ["timeout", "-s", "TERM", "40", sys.executable, "-m", "http.server",
                     str(port_py), "--directory", str(tmp)],
            "hammer": f"for i in $(seq 1 400); do curl -sf -o /dev/null http://127.0.0.1:{port_py}/index.html; done",
        },
        {
            "id": "nginx_static_3000_requests",
            "kind": "server",
            "port": port_nginx,
            "argv": ["/usr/sbin/nginx", "-c", str(nginx_conf)],
            "hammer": f"for i in $(seq 1 3000); do curl -sf -o /dev/null http://127.0.0.1:{port_nginx}/index.html; done",
            "stop": ["/usr/sbin/nginx", "-c", str(nginx_conf), "-s", "stop"],
        },
    ]


def run_server_workload(workload: dict, log_path: Path) -> None:
    proc = subprocess.Popen(
        ["strace", "-c", "-f", "-o", str(log_path), *workload["argv"]],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    port = workload.get("port")
    if port and not wait_for_port(port):
        proc.kill()
        proc.wait()
        raise RuntimeError(f"server for {workload['id']} did not start listening")
    if workload.get("hammer"):
        subprocess.run(["bash", "-c", workload["hammer"]], timeout=120, check=False)
    if workload.get("stop"):  # nginx daemonises; stop it gracefully
        time.sleep(0.5)
        subprocess.run(workload["stop"], timeout=30, check=False)
    proc.wait(timeout=60)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "false_alarms.jsonl")
    parser.add_argument("--summary", type=Path, default=ROOT / "results" / "false_alarms.md")
    args = parser.parse_args()

    if shutil.which("strace") is None:
        print("strace not found; install it with apt-get install strace", file=sys.stderr)
        return 2

    model, metadata = load_bundle(args.artifacts)
    reference = load_reference(args.artifacts)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []

    for workload in normal_workloads() + server_workloads():
        log_path = Path(tempfile.mkstemp(prefix="heimdall-strace-", suffix=".log")[1])
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "id": workload["id"],
            "kind": workload["kind"],
        }
        try:
            if workload["kind"] == "server":
                run_server_workload(workload, log_path)
            else:
                run_traced(workload["argv"], log_path, timeout=120)
            counts = parse_strace_summary(log_path)
            if not counts:
                raise RuntimeError("strace summary did not parse; see raw log (kept for debugging)")
            verdict = score(workload["argv"], counts, model, metadata, reference)
            record.update(
                verdict=verdict["verdict"],
                infected_probability=verdict["infected_probability"],
                threshold_used=verdict["threshold_used"],
                total_syscalls=verdict["total_syscalls"],
                uncertainty_checks_fired=verdict["uncertainty_checks_fired"],
                nearest_training_similarity=verdict["nearest_training_similarity"],
                unknown_feature_share=verdict["unknown_feature_share"],
                distinct_syscall_names=len(counts),
                returncode=0,
            )
        except Exception as error:
            record.update(verdict="ERROR", error=f"{type(error).__name__}: {error}")
        finally:
            try:
                log_path.unlink()
            except OSError:
                pass
        records.append(record)
        print(json.dumps(record, sort_keys=True), flush=True)
        with args.out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")

    def rate(rows: list[dict]) -> dict:
        scored = [r for r in rows if r["verdict"] in {"CLEAN", "INFECTED"}]
        alarms = [r for r in scored if r["verdict"] == "INFECTED"]
        return {
            "workloads": len(rows),
            "scored": len(scored),
            "clean": sum(1 for r in scored if r["verdict"] == "CLEAN"),
            "infected": len(alarms),
            "uncertain": sum(1 for r in rows if r["verdict"] == "UNCERTAIN"),
            "insufficient_data": sum(1 for r in rows if r["verdict"] == "INSUFFICIENT_DATA"),
            "errors": sum(1 for r in rows if r["verdict"] == "ERROR"),
            "false_alarm_rate_of_scored": (len(alarms) / len(scored)) if scored else None,
        }

    summary = {
        "normal": rate([r for r in records if r["kind"] == "normal"]),
        "server": rate([r for r in records if r["kind"] == "server"]),
        "harness": "strace -c -f (offline proxy for the eBPF collector; see module docstring)",
    }
    print("SUMMARY " + json.dumps(summary, sort_keys=True))

    lines = [
        "# Measured false-alarm rates (normal programs vs server workloads)",
        "",
        f"Collected: {datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')}",
        "Harness: `strace -c -f` (offline proxy for the eBPF collector; no eBPF "
        "available in the measurement sandbox). Loopback traffic only. One run per workload.",
        "",
        "| Workload | Kind | total_syscalls | Verdict | P(INFECTED) | Checks fired | Unknown-feature share |",
        "|---|---|---|---|---|---|---|",
    ]
    for record in records:
        if record["verdict"] == "ERROR":
            lines.append(f"| `{record['id']}` | {record['kind']} | n/a | ERROR ({record['error']}) | | | |")
            continue
        prob = record["infected_probability"]
        lines.append(
            f"| `{record['id']}` | {record['kind']} | {record['total_syscalls']} | "
            f"{record['verdict']} | {'null' if prob is None else f'{prob:.6f}'} | "
            f"{','.join(record['uncertainty_checks_fired']) or '-'} | "
            f"{'null' if record.get('unknown_feature_share') is None else format(record['unknown_feature_share'], '.4f')} |"
        )
    for kind in ("normal", "server"):
        s = summary[kind]
        rate_str = (
            f"{s['false_alarm_rate_of_scored'] * 100:.1f}%"
            if s["false_alarm_rate_of_scored"] is not None
            else "n/a (nothing scored)"
        )
        lines += [
            "",
            f"**{kind.title()} workloads:** {s['scored']} of {s['workloads']} scored "
            f"(>= 5,000 syscalls); {s['clean']} CLEAN, {s['infected']} INFECTED, "
            f"{s['uncertain']} UNCERTAIN, {s['insufficient_data']} INSUFFICIENT_DATA; "
            f"false-alarm rate among scored = {rate_str}.",
        ]
    lines += [
        "",
        "Caveats: one run per workload; strace counts are a proxy for the eBPF",
        "tracepoint counts (strace follows execve/fork trees, adds overhead, and",
        "does not see io_uring submission paths the same way); loopback-only server",
        "load is not representative of production traffic; normal-program coverage",
        "is small and hand-picked. These numbers size the problem; they do not",
        "certify the detector for deployment. Do not act on a verdict from this build.",
        "",
    ]
    args.summary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
