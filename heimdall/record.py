"""``heimdall record``: build Heimdall's own syscall-count training dataset.

Every recorded run is a harmless local program.  Suspicious-looking scripts
are bounded and confined to a fresh temporary directory per run; network
activity is loopback-only (127.0.0.1) and never leaves the machine.  Nothing
here is malware and nothing persists outside the temp dir.

Syscalls are counted with ``strace -f -c`` (works unprivileged; the BCC/eBPF
counter in heimdall.collector is for the privileged ``heimdall watch`` path).
The CSV this writes carries a ``program`` column so training can split by
program (grouped split), which is the honest way to measure generalisation to
unseen software.

CSV layout: one row per run, one column per observed syscall name, then
``label`` (NORMAL | SUSPICIOUS_SCRIPT) and ``program``.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LOGGER = logging.getLogger("heimdall.record")

NORMAL = "NORMAL"
SUSPICIOUS = "SUSPICIOUS_SCRIPT"
LABELS = (NORMAL, SUSPICIOUS)

DEFAULT_REPS = 5
DEFAULT_TIMEOUT_SECONDS = 20
MAX_REPS = 50

# ------------------------------------------------------------- registry ---
# Each entry: (program name, class, argv(workspace, tmpbin), reps override or None).
# argv is built per run inside a fresh workspace directory.

def _hello_c() -> str:
    return '#include <stdio.h>\nint main(void){ puts("hello"); return 0; }\n'


def _suspicious_file_churn(workspace: Path) -> list[str]:
    script = (
        "import os,sys\n"
        "d=sys.argv[1]\n"
        "for i in range(200):\n"
        "    p=os.path.join(d,f'f{i}.tmp')\n"
        "    open(p,'w').write('x'*64)\n"
        "for i in range(200):\n"
        "    os.remove(os.path.join(d,f'f{i}.tmp'))\n"
    )
    return [sys.executable, "-c", script, str(workspace)]


def _suspicious_rename_churn(workspace: Path) -> list[str]:
    script = (
        "import os,sys\n"
        "d=sys.argv[1]\n"
        "for i in range(150):\n"
        "    p=os.path.join(d,f'r{i}.tmp')\n"
        "    open(p,'w').write('x')\n"
        "for i in range(150):\n"
        "    os.rename(os.path.join(d,f'r{i}.tmp'),os.path.join(d,f'r{i}.renamed'))\n"
    )
    return [sys.executable, "-c", script, str(workspace)]


def _suspicious_read_churn(workspace: Path) -> list[str]:
    script = (
        "import os,sys\n"
        "d=sys.argv[1]\n"
        "for i in range(64):\n"
        "    open(os.path.join(d,f'readme{i}.txt'),'w').write('y'*256)\n"
        "for _ in range(15):\n"
        "    for i in range(64):\n"
        "        open(os.path.join(d,f'readme{i}.txt')).read()\n"
    )
    return [sys.executable, "-c", script, str(workspace)]


def _suspicious_stat_churn(workspace: Path) -> list[str]:
    script = (
        "import os,sys\n"
        "d=sys.argv[1]\n"
        "for i in range(128):\n"
        "    open(os.path.join(d,f's{i}'),'w').write('z')\n"
        "for _ in range(10):\n"
        "    for i in range(128):\n"
        "        os.stat(os.path.join(d,f's{i}'))\n"
    )
    return [sys.executable, "-c", script, str(workspace)]


def _suspicious_loopback_port_scan() -> list[str]:
    script = (
        "import socket\n"
        # Loopback-only, bounded at 256 ports, no payload, no real targets.
        "for port in range(1,257):\n"
        "    s=socket.socket()\n"
        "    s.settimeout(0.01)\n"
        "    try:\n"
        "        s.connect(('127.0.0.1',port))\n"
        "    except OSError:\n"
        "        pass\n"
        "    s.close()\n"
    )
    return [sys.executable, "-c", script]


def _suspicious_rapid_local_connect() -> list[str]:
    script = (
        "import socket,threading\n"
        # One in-process loopback listener; 200 rapid short connections.\n"
        "srv=socket.socket()\n"
        "srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
        "srv.bind(('127.0.0.1',0))\n"
        "srv.listen(64)\n"
        "port=srv.getsockname()[1]\n"
        "def serve():\n"
        "    while True:\n"
        "        try:\n"
        "            c,_=srv.accept()\n"
        "        except OSError:\n"
        "            return\n"
        "        c.recv(1)\n"
        "        c.close()\n"
        "t=threading.Thread(target=serve,daemon=True)\n"
        "t.start()\n"
        "for _ in range(200):\n"
        "    s=socket.socket()\n"
        "    s.connect(('127.0.0.1',port))\n"
        "    s.sendall(b'x')\n"
        "    s.close()\n"
        "srv.close()\n"
    )
    return [sys.executable, "-c", script]


def _suspicious_fork_exec_churn() -> list[str]:
    script = (
        "import os\n"
        # Bounded: at most 12 fork+exec of /bin/true, all reaped.
        "children=[]\n"
        "for _ in range(12):\n"
        "    pid=os.fork()\n"
        "    if pid==0:\n"
        "        os.execve('/bin/true',['/bin/true'],{})\n"
        "    children.append(pid)\n"
        "for pid in children:\n"
        "    os.waitpid(pid,0)\n"
    )
    return [sys.executable, "-c", script]


def _suspicious_spawn_cap() -> list[str]:
    script = (
        "import subprocess\n"
        # Bounded: at most 20 short-lived /bin/true children.
        "for _ in range(20):\n"
        "    subprocess.run(['/bin/true'],check=True)\n"
    )
    return [sys.executable, "-c", script]


def _normal_http_self_request() -> list[str]:
    script = (
        "import http.client,threading,http.server,functools,socketserver\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        body=b'ok'\n"
        "        self.send_response(200)\n"
        "        self.send_header('Content-Length','2')\n"
        "        self.end_headers()\n"
        "        self.wfile.write(body)\n"
        "    def log_message(self,*a):\n"
        "        pass\n"
        "srv=socketserver.TCPServer(('127.0.0.1',0),H)\n"
        "port=srv.server_address[1]\n"
        "t=threading.Thread(target=srv.serve_forever,daemon=True)\n"
        "t.start()\n"
        "conn=http.client.HTTPConnection('127.0.0.1',port,timeout=5)\n"
        "conn.request('GET','/')\n"
        "conn.getresponse().read()\n"
        "srv.shutdown()\n"
    )
    return [sys.executable, "-c", script]


def _compiler_source(workspace: Path) -> list[str]:
    src = workspace / "hello.c"
    src.write_text(_hello_c(), encoding="utf-8")
    return ["gcc", "-O2", "-o", str(workspace / "hello"), str(src)]


def _run_compiled_hello(workspace: Path) -> list[str]:
    src = workspace / "hello.c"
    src.write_text(_hello_c(), encoding="utf-8")
    subprocess.run(["gcc", "-O2", "-o", str(workspace / "hello"), str(src)],
                   check=True, capture_output=True, timeout=30)
    return [str(workspace / "hello")]


def _git_repo_status(workspace: Path) -> list[str]:
    source = workspace / "repo"
    source.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=source, check=True, capture_output=True, timeout=30)
    (source / "file.txt").write_text("content\n", encoding="utf-8")
    subprocess.run(["git", "add", "file.txt"], cwd=source, check=True, capture_output=True, timeout=30)
    subprocess.run(["git", "-c", "user.email=record@example.invalid", "-c", "user.name=record",
                    "commit", "-qm", "init"], cwd=source, check=True, capture_output=True, timeout=30)
    return ["git", "-C", str(source), "status", "--short"]


def _tar_roundtrip(workspace: Path) -> list[str]:
    payload = workspace / "payload"
    payload.mkdir()
    for i in range(20):
        (payload / f"f{i}.txt").write_text(f"row {i}\n", encoding="utf-8")
    archive = workspace / "payload.tar"
    return ["tar", "-cf", str(archive), "-C", str(workspace), "payload"]


# (name, class, argv builder, timeout seconds)
PROGRAMS: list[tuple[str, str, object, int]] = [
    # --- NORMAL workloads: everyday, benign software behaviour ---
    ("true", NORMAL, lambda ws: ["/bin/true"], 5),
    ("ls_bin", NORMAL, lambda ws: ["ls", "-la", "/usr/bin"], 10),
    ("cat_file", NORMAL, lambda ws: ["cat", _make_blob(ws)], 5),
    ("wc_file", NORMAL, lambda ws: ["wc", "-c", _make_blob(ws)], 5),
    ("sha256sum", NORMAL, lambda ws: ["sha256sum", _make_blob(ws)], 5),
    ("sort_file", NORMAL, lambda ws: ["sort", _make_blob(ws)], 5),
    ("uname", NORMAL, lambda ws: ["uname", "-a"], 5),
    ("date", NORMAL, lambda ws: ["date"], 5),
    ("id", NORMAL, lambda ws: ["id"], 5),
    ("git_version", NORMAL, lambda ws: ["git", "--version"], 5),
    ("git_status", NORMAL, _git_repo_status, 15),
    ("python_hello", NORMAL, lambda ws: [sys.executable, "-c", "print('hello record')"], 5),
    ("python_json", NORMAL, lambda ws: [sys.executable, "-c",
        "import json;print(json.dumps({'a':[1,2,3],'b':'x'*100}))"], 5),
    ("python_http_self", NORMAL, lambda ws: _normal_http_self_request(), 10),
    ("gcc_compile", NORMAL, _compiler_source, 60),
    ("compiled_hello", NORMAL, _run_compiled_hello, 30),
    ("tar_create", NORMAL, _tar_roundtrip, 10),
    ("find_usr_bin", NORMAL, lambda ws: ["find", "/usr/bin", "-maxdepth", "1", "-name", "python*"], 10),
    # --- SUSPICIOUS_SCRIPT: bounded, harmless, temp-dir/loopback-only ---
    ("file_churn", SUSPICIOUS, _suspicious_file_churn, 30),
    ("rename_churn", SUSPICIOUS, _suspicious_rename_churn, 30),
    ("read_churn", SUSPICIOUS, _suspicious_read_churn, 60),
    ("stat_churn", SUSPICIOUS, _suspicious_stat_churn, 30),
    ("loopback_port_scan", SUSPICIOUS, lambda ws: _suspicious_loopback_port_scan(), 30),
    ("rapid_local_connect", SUSPICIOUS, lambda ws: _suspicious_rapid_local_connect(), 30),
    ("spawn_cap", SUSPICIOUS, lambda ws: _suspicious_spawn_cap(), 30),
    ("fork_exec_churn", SUSPICIOUS, lambda ws: _suspicious_fork_exec_churn(), 30),
]


def _make_blob(workspace: Path) -> str:
    blob = workspace / "blob.txt"
    if not blob.exists():
        blob.write_text("\n".join(f"line {i} lorem ipsum dolor sit amet" for i in range(2000)),
                        encoding="utf-8")
    return str(blob)


# -------------------------------------------------------------- strace I/O ---

_ROW = re.compile(
    r"^\s*[\d.]+\s+[\d.]+\s+\d+\s+(\d+)(?:\s+\d+)?\s+([A-Za-z_][A-Za-z0-9_]*)\s*$"
)


def parse_strace_summary(text: str) -> dict[str, int]:
    """Parse ``strace -c`` output into {syscall: calls}. Unknown lines are skipped."""
    counts: dict[str, int] = {}
    for line in text.splitlines():
        match = _ROW.match(line)
        if not match:
            continue
        calls_s, name = match.groups()
        if name == "total":
            continue
        counts[name] = counts.get(name, 0) + int(calls_s)
    return counts


def count_syscalls(command: list[str], *, timeout: int) -> dict[str, int]:
    """Run one command under strace and return its syscall-count profile."""
    with tempfile.NamedTemporaryFile("r", prefix="heimdall-strace-", delete=False) as handle:
        out_path = Path(handle.name)
    try:
        result = subprocess.run(
            ["strace", "-f", "-q", "-c", "-o", str(out_path), "--", *command],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        try:
            table = out_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            table = ""
        counts = parse_strace_summary(table)
        if not counts:
            raise RuntimeError(
                f"strace produced no syscall summary for {command[0]!r} "
                f"(exit={result.returncode}); is strace installed?"
            )
        return counts
    finally:
        try:
            out_path.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------ runs ---

def run_once(name: str, cls: str, builder, workspace: Path, timeout: int) -> tuple[dict[str, int], int]:
    argv = builder(workspace)
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ValueError(f"program {name} built an invalid argv")
    counts = count_syscalls(argv, timeout=timeout)
    total = int(sum(counts.values()))
    return counts, total


def record_dataset(out_path: Path, *, reps: int, only_class: str | None,
                   timeout: int, max_runs: int | None) -> dict:
    rows: list[tuple[dict[str, int], str, str]] = []
    feature_names: set[str] = set()
    runs = 0
    failures = 0
    started = datetime.now(timezone.utc)

    for name, cls, builder, entry_timeout in PROGRAMS:
        if only_class and cls != only_class:
            continue
        for rep in range(reps):
            if max_runs is not None and runs >= max_runs:
                break
            workspace = Path(tempfile.mkdtemp(prefix=f"heimdall-record-{name}-"))
            try:
                counts, total = run_once(name, cls, builder, workspace, min(timeout, entry_timeout * 3))
            except Exception as error:
                runs += 1
                failures += 1
                LOGGER.error("record.run_failed program=%s rep=%d type=%s detail=%s",
                             name, rep, type(error).__name__, error)
                shutil.rmtree(workspace, ignore_errors=True)
                continue
            shutil.rmtree(workspace, ignore_errors=True)
            rows.append((counts, cls, name))
            feature_names.update(counts)
            runs += 1
            LOGGER.info("record.run program=%s rep=%d total_syscalls=%d", name, rep, total)

    header = sorted(feature_names)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([*header, "label", "program"])
        for counts, cls, name in rows:
            writer.writerow([int(counts.get(col, 0)) for col in header] + [cls, name])

    summary = {
        "runs_recorded": len(rows),
        "runs_failed": failures,
        "features": len(header),
        "reps_per_program": reps,
        "only_class": only_class,
        "out": str(out_path),
        "started_at": started.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "programs": sorted({name for _, _, name in rows}),
        "classes": {label: sum(1 for _, cls2, _ in rows if cls2 == label) for label in LABELS},
    }
    out_path.with_suffix(out_path.suffix + ".summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="heimdall record", description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("data/recorded_dataset.csv"))
    parser.add_argument("--reps", type=int, default=DEFAULT_REPS)
    parser.add_argument("--class", dest="only_class", choices=LABELS, default=None)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--max-runs", type=int, default=None)
    parser.add_argument("--list", action="store_true", help="list the registry and exit")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.list:
        for name, cls, _builder, timeout in PROGRAMS:
            print(f"{cls:18s} {name:24s} timeout={timeout}s")
        return 0
    reps = max(1, min(args.reps, MAX_REPS))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    summary = record_dataset(args.out, reps=reps, only_class=args.only_class,
                             timeout=args.timeout, max_runs=args.max_runs)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
