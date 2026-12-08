"""eBPF syscall counter for one command and all of its child processes.

The command is started inside a fresh cgroup (cgroup v2), so every child it
spawns inherits the same cgroup and is counted.  A BCC tracepoint on
``raw_syscalls:sys_enter`` filters on that cgroup id and counts by syscall
number.  Syscall numbers are mapped to names with the table for the host
architecture (x86_64 or aarch64 — Kali ARM64 included) selected at runtime by
:mod:`heimdall.syscalls`.

This module imports BCC lazily so unit tests and the offline mocked path work
on machines without eBPF support.

Least privilege (see HEIMDALL.md for the full discussion)
---------------------------------------------------------

The collector needs exactly this, and no more:

* cgroup v2 mounted at /sys/fs/cgroup with a subtree the caller can write to
  (create/remove one directory per scan). Root works; for non-root use
  systemd's Delegate=yes or `chown` the delegated subtree to the uid.
* CAP_BPF + CAP_PERFMON on kernels >= 5.8 to load/attach the tracepoint
  program and read the map. On older kernels, CAP_SYS_ADMIN is required
  instead (the capability split did not exist). Many BCC builds also want
  read access to /sys/kernel/debug/tracing (debugfs/tracefs) — mount it
  read-only if your kernel exposes it.
* Read access to the kernel headers / BTF for the running kernel (via
  /lib/modules/$(uname -r)/build or /usr/src) so BCC can compile the
  program. These are filesystem requirements, not extra capabilities.
* NO network namespace, NO NET_ADMIN, NO SYS_PTRACE, NO DAC_READ_SEARCH,
  NO MKNOD, NO_SYS_ADMIN beyond the cgroup case above on modern kernels.

In Docker, insist on ``--cap-drop ALL`` and add only the capabilities above
(plus CAP_SYS_ADMIN on kernels without the CAP_BPF split). Do not use
``--privileged`` for production scans; the documented Docker command keeps it
only as the known-good fallback for kernels/configurations where the
capability split cannot be used.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from heimdall import syscalls

LOGGER = logging.getLogger("heimdall.collector")
DEFAULT_CGROUP_ROOT = Path("/sys/fs/cgroup")

BPF_TEXT = r"""
#include <uapi/linux/ptrace.h>

BPF_TABLE("array", u32, u64, target_cgroup, 1);
BPF_HASH(syscall_counts, u32, u64);

TRACEPOINT_PROBE(raw_syscalls, sys_enter) {
    u32 key = 0;
    u64 *wanted = target_cgroup.lookup(&key);
    if (!wanted || *wanted == 0) return 0;

    u64 current_cgroup = bpf_get_current_cgroup_id();
    if (current_cgroup != *wanted) return 0;

    u32 nr = (u32)args->nr;
    u64 zero_value = 0;
    u64 *count = syscall_counts.lookup_or_init(&nr, &zero_value);
    if (count) __sync_add_and_fetch(count, 1);
    return 0;
}
"""


class CollectorError(RuntimeError):
    """Raised when eBPF/cgroup setup is unavailable or fails."""


@dataclass(frozen=True)
class CollectionResult:
    """Counts for one completed run, already mapped to syscall names."""

    counts: dict[str, int]
    total_syscalls: int
    returncode: int
    cgroup: str


def require_cgroup_v2(root: Path = DEFAULT_CGROUP_ROOT) -> Path:
    """Return the cgroup v2 mount root, or explain why it is missing."""
    root = Path(root)
    if not root.is_dir():
        raise CollectorError(f"Cgroup mount {root} does not exist")
    if not (root / "cgroup.controllers").is_file():
        raise CollectorError(
            f"Cgroup v2 mount not found at {root} (cgroup.controllers missing). "
            "Run with cgroup v2 and mount /sys/fs/cgroup."
        )
    return root


def create_cgroup(root: Path = DEFAULT_CGROUP_ROOT) -> Path:
    """Create a unique cgroup for one scan and return its directory."""
    root = require_cgroup_v2(root)
    path = root / f"heimdall-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    path.mkdir()
    return path


def cgroup_id(path: Path) -> int:
    """The cgroup v2 id used by bpf_get_current_cgroup_id is its inode."""
    return os.stat(path).st_ino


def _join_cgroup(procs_path: str) -> None:
    """preexec_fn: put the child into its cgroup before it execs anything.

    Raw os calls avoid using buffered Python state after fork.
    """
    descriptor = os.open(procs_path, os.O_WRONLY)
    try:
        os.write(descriptor, str(os.getpid()).encode("ascii"))
    finally:
        os.close(descriptor)


def launch_in_cgroup(
    command: Sequence[str], cgroup: Path, *, stdout=None, stderr=None
) -> subprocess.Popen:
    """Start ``command`` inside ``cgroup`` before its first instruction runs."""
    procs_path = str(cgroup / "cgroup.procs")
    return subprocess.Popen(
        list(command),
        stdout=stdout,
        stderr=stderr,
        preexec_fn=lambda: _join_cgroup(procs_path),
    )


def attach_counter(cgroup: int) -> object:
    """Load the BCC program and restrict counting to one cgroup id."""
    try:
        from bcc import BPF  # provided by apt package python3-bpfcc
    except ImportError as error:
        raise CollectorError(
            "BCC (python3-bpfcc) is not importable. Install it with apt and "
            "create the venv with --system-site-packages."
        ) from error

    try:
        bpf = BPF(text=BPF_TEXT)
    except Exception as error:
        raise CollectorError(f"Could not compile/attach the eBPF program: {error}") from error

    try:
        bpf["target_cgroup"][ctypes.c_uint32(0)] = ctypes.c_uint64(int(cgroup))
    except Exception as error:
        raise CollectorError(f"Could not set the target cgroup id: {error}") from error
    return bpf


def read_counts(bpf: object) -> dict[int, int]:
    """Read the kernel counter map into a plain Python dict."""
    return {
        int(key.value): int(value.value)
        for key, value in bpf["syscall_counts"].items()
    }


def collect(
    command: Sequence[str],
    *,
    cgroup_root: Path = DEFAULT_CGROUP_ROOT,
    syscall_names: Mapping[int, str] | None = None,
    names_mapper=None,
    stdout=None,
    stderr=None,
) -> CollectionResult:
    """Run one command, count its syscalls, and stop when the command exits.

    ``syscall_names`` and ``names_mapper`` are injectable for tests; the
    production path uses the auto-detected architecture table (x86_64 or
    aarch64/Kali ARM64) from :mod:`heimdall.syscalls`.
    """
    if not command:
        raise ValueError("command must not be empty")

    if syscall_names is not None:
        if names_mapper is not None:
            raise ValueError("Pass either syscall_names or names_mapper, not both")
        names_mapper = lambda raw: {  # noqa: E731 - small local adapter for tests
            syscall_names.get(number, f"syscall_{number}"): int(count)
            for number, count in raw.items()
        }
    names_mapper = names_mapper or syscalls.map_counts
    cgroup = create_cgroup(cgroup_root)
    bpf = None
    process = None

    try:
        bpf = attach_counter(cgroup_id(cgroup))
        process = launch_in_cgroup(command, cgroup, stdout=stdout, stderr=stderr)
        returncode = process.wait()
        raw = read_counts(bpf)
        counts = names_mapper(raw)
        return CollectionResult(
            counts=dict(counts),
            total_syscalls=sum(int(value) for value in raw.values()),
            returncode=int(returncode),
            cgroup=str(cgroup),
        )
    finally:
        if bpf is not None:
            try:
                bpf.cleanup()
            except Exception as error:  # never mask the scan result
                LOGGER.warning("eBPF cleanup failed: %s", type(error).__name__)
        try:
            cgroup.rmdir()
        except OSError as error:
            LOGGER.warning("Cgroup cleanup failed: %s", error.strerror)
