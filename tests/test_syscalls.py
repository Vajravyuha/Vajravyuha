"""Architecture-aware tests for heimdall.syscalls.

Both tables are always present; detection follows platform.machine().
The recorded dataset (data/recorded_dataset.csv, data/prepared_dataset.csv) is
x86_64-collected, so its header is validated against the x86_64 table only.
"""

import csv
import re
import unittest
from pathlib import Path

from heimdall import syscalls
from heimdall.syscalls import (
    ARCHITECTURE_TABLES,
    SYSCALL_NAMES,
    SYSCALL_NAMES_AARCH64,
    SYSCALL_NAMES_X86_64,
    SYSCALL_NUMBERS,
    UnsupportedArchitectureError,
    detect_architecture,
    map_counts,
    table_for_machine,
)

CORE_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")  # Core's zod ingest contract


class DetectionTests(unittest.TestCase):
    def test_common_machine_strings(self):
        self.assertEqual(detect_architecture("x86_64"), "x86_64")
        self.assertEqual(detect_architecture("AMD64"), "x86_64")
        self.assertEqual(detect_architecture("aarch64"), "aarch64")
        self.assertEqual(detect_architecture("arm64"), "aarch64")  # e.g. Kali on ARM

    def test_unsupported_architectures_fail_fast(self):
        with self.assertRaises(UnsupportedArchitectureError):
            detect_architecture("riscv64")
        with self.assertRaises(UnsupportedArchitectureError):
            detect_architecture("armv7l")  # 32-bit ARM is NOT aarch64
        with self.assertRaises(UnsupportedArchitectureError):
            detect_architecture("")

    def test_module_binding_matches_machine(self):
        self.assertIs(SYSCALL_NAMES, ARCHITECTURE_TABLES[detect_architecture()])

    def test_tables_are_always_available(self):
        self.assertEqual(set(ARCHITECTURE_TABLES), {"x86_64", "aarch64"})
        self.assertEqual(table_for_machine("arm64"), SYSCALL_NAMES_AARCH64)


class TableShapeTests(unittest.TestCase):
    def test_every_name_matches_the_core_ingest_contract(self):
        for arch, table in ARCHITECTURE_TABLES.items():
            for number, name in table.items():
                self.assertRegex(name, CORE_NAME_RE, f"{arch}[{number}] = {name!r}")

    def test_names_are_unique_per_table(self):
        for arch, table in ARCHITECTURE_TABLES.items():
            values = list(table.values())
            self.assertEqual(len(values), len(set(values)), arch)


class X86_64AnchorTests(unittest.TestCase):
    def test_anchor_numbers(self):
        # unistd_64.h: 0=read, 1=write, 2=open. (32-bit would be 2=fork.)
        self.assertEqual(SYSCALL_NAMES_X86_64[0], "read")
        self.assertEqual(SYSCALL_NAMES_X86_64[1], "write")
        self.assertEqual(SYSCALL_NAMES_X86_64[2], "open")
        self.assertNotEqual(SYSCALL_NAMES_X86_64[2], "fork")

    def test_dataset_columns_are_all_in_the_x86_64_table(self):
        # Both recorded datasets were produced on x86_64; validate against that table.
        names = set(SYSCALL_NAMES_X86_64.values())
        for csv_name in ("prepared_dataset.csv", "recorded_dataset.csv"):
            csv_path = Path(__file__).resolve().parents[1] / "data" / csv_name
            with csv_path.open(newline="", encoding="utf-8") as handle:
                header = next(csv.reader(handle))
            missing = sorted(set(header) - {"label", "program"} - names)
            self.assertEqual(missing, [], csv_name)


class Aarch64AnchorTests(unittest.TestCase):
    def test_anchor_numbers(self):
        # kernel scripts/syscall.tbl (ABI=common,64): the asm-generic table arm64 uses.
        self.assertEqual(SYSCALL_NAMES_AARCH64[63], "read")
        self.assertEqual(SYSCALL_NAMES_AARCH64[64], "write")
        self.assertEqual(SYSCALL_NAMES_AARCH64[56], "openat")
        self.assertEqual(SYSCALL_NAMES_AARCH64[57], "close")
        self.assertEqual(SYSCALL_NAMES_AARCH64[220], "clone")
        self.assertEqual(SYSCALL_NAMES_AARCH64[221], "execve")
        self.assertEqual(SYSCALL_NAMES_AARCH64[222], "mmap")
        self.assertEqual(SYSCALL_NAMES_AARCH64[93], "exit")
        self.assertEqual(SYSCALL_NAMES_AARCH64[94], "exit_group")
        self.assertEqual(SYSCALL_NAMES_AARCH64[98], "futex")
        self.assertEqual(SYSCALL_NAMES_AARCH64[79], "newfstatat")
        self.assertEqual(SYSCALL_NAMES_AARCH64[80], "fstat")

    def test_aarch64_has_no_legacy_calls(self):
        values = set(SYSCALL_NAMES_AARCH64.values())
        for absent in ("open", "fork", "vfork", "pipe", "epoll_wait", "lstat", "stat", "getrlimit"):
            self.assertNotIn(absent, values, absent)

    def test_aarch64_time64_rows_are_32bit_only(self):
        # 403..423 are time32/time64 rows for 32-bit ABIs; arm64 uses the 64-bit variants.
        for number in range(403, 424):
            self.assertNotIn(number, SYSCALL_NAMES_AARCH64)


class MapCountsTests(unittest.TestCase):
    def test_inverse_uses_the_current_platform(self):
        expected = {"x86_64": 0, "aarch64": 63}[detect_architecture()]
        self.assertEqual(SYSCALL_NUMBERS["read"], expected)

    def test_unknown_numbers_stay_visible(self):
        self.assertEqual(map_counts({0: 3, 99999: 4}, SYSCALL_NAMES_X86_64),
                         {"read": 3, "syscall_99999": 4})
        self.assertEqual(map_counts({63: 2, 99999: 1}, SYSCALL_NAMES_AARCH64),
                         {"read": 2, "syscall_99999": 1})

    def test_same_numbers_mean_different_things_per_arch(self):
        # Number 0 is read on x86_64 but io_setup on aarch64 — never mix tables.
        self.assertEqual(SYSCALL_NAMES_X86_64[0], "read")
        self.assertEqual(SYSCALL_NAMES_AARCH64[0], "io_setup")


if __name__ == "__main__":
    unittest.main()
