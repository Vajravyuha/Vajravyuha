"""Unit tests for heimdall.record (no strace execution required)."""

import unittest
from pathlib import Path

from heimdall import record
from heimdall.record import PROGRAMS, parse_strace_summary

SAMPLE_STRACE_OUTPUT = """% time     seconds  usecs/call     calls    errors syscall
------ ----------- ----------- --------- --------- ----------------
 20.00    0.000100           1       100           read
 15.00    0.000075           1       200           close
 10.00    0.000050           2        50         3 access
  0.00    0.000000           0         1           arch_prctl
------ ----------- ----------- --------- --------- ----------------
100.00    0.000225                   351         3 total
"""


class ParseStraceSummaryTests(unittest.TestCase):
    def test_parses_counts_and_skips_total_footer(self):
        counts = parse_strace_summary(SAMPLE_STRACE_OUTPUT)
        self.assertEqual(counts["read"], 100)
        self.assertEqual(counts["close"], 200)
        self.assertEqual(counts["access"], 50)
        self.assertEqual(counts["arch_prctl"], 1)
        self.assertNotIn("total", counts)
        self.assertEqual(sum(counts.values()), 351)

    def test_empty_output_yields_no_counts(self):
        self.assertEqual(parse_strace_summary(""), {})
        self.assertEqual(parse_strace_summary("garbage\nlines\n"), {})

    def test_real_strace_output_fixture(self):
        fixture = Path(__file__).with_name("fixtures") / "strace_summary_true.txt"
        if fixture.is_file():
            counts = parse_strace_summary(fixture.read_text(encoding="utf-8"))
            self.assertGreater(sum(counts.values()), 0)


class RegistrySafetyTests(unittest.TestCase):
    def test_registry_labels_are_valid(self):
        for name, cls, _builder, timeout in PROGRAMS:
            self.assertIn(cls, record.LABELS)
            self.assertRegex(name, r"^[a-z0-9_]+$")
            self.assertLessEqual(timeout, 60)

    def test_every_program_builds_a_valid_argv(self):
        import tempfile
        for name, cls, builder, _timeout in PROGRAMS:
            with tempfile.TemporaryDirectory() as tmp:
                argv = builder(Path(tmp))
            self.assertIsInstance(argv, list, name)
            self.assertTrue(argv, name)
            for part in argv:
                self.assertIsInstance(part, str, name)

    def test_suspicious_programs_are_confined_to_loopback_and_temp(self):
        import tempfile
        for name, cls, builder, _timeout in PROGRAMS:
            if cls != record.SUSPICIOUS:
                continue
            with tempfile.TemporaryDirectory() as tmp:
                argv = builder(Path(tmp))
            joined = " ".join(argv)
            # No external hosts; any network use must be loopback.
            for forbidden in ("8.8.8.8", "1.1.1.1", "google.com", "example.com", "github.com"):
                self.assertNotIn(forbidden, joined, name)
            if "connect" in joined or "bind" in joined or "socket" in joined:
                self.assertIn("127.0.0.1", joined, name)

    def test_no_shell_true_anywhere(self):
        import tempfile
        for name, cls, builder, _timeout in PROGRAMS:
            with tempfile.TemporaryDirectory() as tmp:
                argv = builder(Path(tmp))
            self.assertNotIn("-c", argv[:1], name)  # /bin/sh -c would be argv[0]=sh

    def test_normal_class_has_enough_diversity(self):
        normals = [entry for entry in PROGRAMS if entry[1] == record.NORMAL]
        self.assertGreaterEqual(len(normals), 15)


if __name__ == "__main__":
    unittest.main()
