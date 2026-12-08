#!/usr/bin/env python3
"""Regenerate heimdall/syscalls.py (both architecture tables).

Sources (architecture selection is done at RUNTIME by heimdall.syscalls — this
file only embeds the tables):

* x86_64: ``/usr/include/x86_64-linux-gnu/asm/unistd_64.h`` (linux-libc-dev).
  The 32-bit unistd_32.h table is intentionally NOT used.
* aarch64 (Kali ARM64, Raspberry Pi OS, …): the Linux kernel's
  ``scripts/syscall.tbl`` — the authoritative list for the asm-generic ABI
  that arm64 uses. Rows whose ABI column is ``common`` or ``64`` are included;
  ``32`` and ``time32`` rows are 32-bit only. The table below was generated
  from torvalds/linux @ 7cd8495c0f16275c4f9abe1cef09a7b5fcd6d046
  (master as of 2026-11-28). Syscall numbers never change; newer rows simply
  never fire on older kernels. Fetch a pinned copy with:

      curl -fsSL -o syscall.tbl \\
        https://raw.githubusercontent.com/torvalds/linux/7cd8495c0f16275c4f9abe1cef09a7b5fcd6d046/scripts/syscall.tbl

Usage:

    python3 tools/generate_syscalls.py \\
        --x86_64-header /usr/include/x86_64-linux-gnu/asm/unistd_64.h \\
        --aarch64-tbl syscall.tbl
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

DEFAULT_HEADER = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
DEFAULT_TBL = Path("syscall.tbl")
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "heimdall" / "syscalls.py"
TOP_COMMENT = '"""Syscall number -> name tables, x86_64 and aarch64 (generated file).'
LINUX_TBL_SOURCE = (
    "torvalds/linux @ 7cd8495c0f16275c4f9abe1cef09a7b5fcd6d046, "
    "scripts/syscall.tbl (ABI=common,64), fetched 2026-11-28"
)

AARCH64_ABI_KEEP = {"common", "64"}


def read_x86_64(header: Path) -> dict[int, str]:
    table: dict[int, str] = {}
    define = re.compile(r"^#define\s+__NR_([A-Za-z0-9_]+)\s+(\d+)\s*$")
    for line in header.read_text(encoding="utf-8").splitlines():
        match = define.match(line)
        if not match:
            continue
        name, number = match.group(1), int(match.group(2))
        if name == "syscalls":  # sentinel, not a real syscall
            continue
        if number in table:
            raise ValueError(f"Duplicate syscall number {number} in {header}")
        table[number] = name
    if not table:
        raise ValueError(f"No __NR_ definitions found in {header}")
    return table


def read_aarch64(tbl: Path) -> dict[int, str]:
    table: dict[int, str] = {}
    for raw in tbl.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip("\n")
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        try:
            number = int(parts[0])
        except ValueError:
            continue
        abi, name = parts[1].strip(), parts[2].strip()
        if abi not in AARCH64_ABI_KEEP:
            continue
        if number in table:
            raise ValueError(f"Duplicate syscall number {number} in {tbl}")
        table[number] = name
    if not table:
        raise ValueError(f"No ABI=common/64 rows found in {tbl}")
    return table


def render_table(var: str, table: dict[int, str]) -> list[str]:
    lines = [f"{var}: dict[int, str] = {{"]
    for number in sorted(table):
        lines.append(f"    {number}: {table[number]!r},")
    lines.append("}")
    return lines


def render(x86_64: dict[int, str], aarch64: dict[int, str], header: Path, tbl: Path) -> str:
    lines = [
        TOP_COMMENT,
        "",
        f"x86_64 table generated from {header} by tools/generate_syscalls.py.",
        f"aarch64 table generated from {tbl} ({LINUX_TBL_SOURCE}) by tools/generate_syscalls.py.",
        "",
        "Architecture selection happens at runtime: ``SYSCALL_NAMES`` and",
        "``SYSCALL_NUMBERS`` bind to the current platform (platform.machine()),",
        "while SYSCALL_NAMES_X86_64 / SYSCALL_NAMES_AARCH64 are always available.",
        "Nothing in here is trusted blindly — tests/test_syscalls.py pins anchor",
        "numbers for both architectures.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import functools",
        "import platform",
        "from collections.abc import Mapping",
        "",
        *render_table("SYSCALL_NAMES_X86_64", x86_64),
        "",
        "",
        *render_table("SYSCALL_NAMES_AARCH64", aarch64),
        "",
        "ARCHITECTURE_TABLES: dict[str, dict[int, str]] = {",
        "    'x86_64': SYSCALL_NAMES_X86_64,",
        "    'aarch64': SYSCALL_NAMES_AARCH64,",
        "}",
        "",
        "_MACHINE_ALIASES = {",
        "    'x86_64': 'x86_64',",
        "    'amd64': 'x86_64',",
        "    'aarch64': 'aarch64',",
        "    'arm64': 'aarch64',",
        "}",
        "",
        "",
        "class UnsupportedArchitectureError(RuntimeError):",
        '    """Raised when Heimdall is run on an architecture with no table."""',
        "",
        "",
        "def detect_architecture(machine: str | None = None) -> str:",
        '    """Return the canonical architecture name (x86_64 | aarch64)."""',
        "    raw = (platform.machine() if machine is None else machine).strip().lower()",
        "    arch = _MACHINE_ALIASES.get(raw)",
        "    if arch is None:",
        "        raise UnsupportedArchitectureError(",
        "            f'Heimdall has no syscall table for machine {raw!r}. '",
        "            'Supported: x86_64 (amd64) and aarch64 (arm64, e.g. Kali on ARM).'",
        "        )",
        "    return arch",
        "",
        "",
        "def table_for_machine(machine: str | None = None) -> dict[int, str]:",
        '    """Return the number -> name table for ``machine`` (current platform by default)."""',
        "    return ARCHITECTURE_TABLES[detect_architecture(machine)]",
        "",
        "",
        "@functools.lru_cache(maxsize=None)",
        "def current_names() -> dict[int, str]:",
        '    """Number -> name table for the machine Heimdall is running on."""',
        "    return table_for_machine()",
        "",
        "# Backwards-compatible bindings, resolved for the platform at import time.",
        "SYSCALL_NAMES: dict[int, str] = current_names()",
        "SYSCALL_NUMBERS: dict[str, int] = {name: number for number, name in SYSCALL_NAMES.items()}",
        "",
        "",
        "def map_counts(",
        "    counts_by_number: Mapping[int, int],",
        "    names: Mapping[int, str] | None = None,",
        ") -> dict[str, int]:",
        '    """Map raw syscall numbers to names; unknown numbers stay visible."""',
        "    table = names if names is not None else current_names()",
        "    mapped: dict[str, int] = {}",
        "    for number, count in counts_by_number.items():",
        "        name = table.get(int(number), f'syscall_{int(number)}')",
        "        mapped[name] = mapped.get(name, 0) + int(count)",
        "    return mapped",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--x86_64-header", type=Path, default=DEFAULT_HEADER)
    parser.add_argument("--aarch64-tbl", type=Path, default=DEFAULT_TBL)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    x86_64 = read_x86_64(args.x86_64_header)
    aarch64 = read_aarch64(args.aarch64_tbl)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(x86_64, aarch64, args.x86_64_header, args.aarch64_tbl), encoding="utf-8")
    print(f"Wrote {len(x86_64)} x86_64 + {len(aarch64)} aarch64 syscalls to {args.output}")


if __name__ == "__main__":
    main()
