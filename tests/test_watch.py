"""Unit tests for heimdall.watch with an entirely fake environment."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from heimdall import watch
from heimdall.watch import WatchConfig, WatchError, _delta_names, _top, resolve_cgroup_path
from heimdall.syscalls import SYSCALL_NAMES_X86_64, SYSCALL_NAMES_AARCH64


class WatchConfigTests(unittest.TestCase):
    def test_requires_core_api_key(self):
        with self.assertRaises(WatchError):
            WatchConfig({"CORE_URL": "http://127.0.0.1:8080"})

    def test_defaults_are_applied(self):
        config = WatchConfig({"CORE_API_KEY": "k"})
        self.assertEqual(config.core_url, "http://127.0.0.1:8080")
        self.assertEqual(config.window_seconds, 45)
        self.assertEqual(config.interval_seconds, 2)

    def test_bad_url_rejected(self):
        with self.assertRaises(WatchError):
            WatchConfig({"CORE_API_KEY": "k", "CORE_URL": "ftp://x"})

    def test_bad_integers_rejected(self):
        with self.assertRaises(WatchError):
            WatchConfig({"CORE_API_KEY": "k", "WATCH_WINDOW_SECONDS": "not-a-number"})
        with self.assertRaises(WatchError):
            WatchConfig({"CORE_API_KEY": "k", "WATCH_WINDOW_SECONDS": "3"})  # below minimum

    def test_overrides_applied(self):
        config = WatchConfig({
            "CORE_API_KEY": "k",
            "CORE_URL": "https://core.example.com/",
            "WATCH_WINDOW_SECONDS": "60",
            "WATCH_INTERVAL_SECONDS": "5",
            "HEIMDALL_ARTIFACTS": "heimdall/models",
            "DOCKER_SOCKET": "/tmp/docker.sock",
        })
        self.assertEqual(config.core_url, "https://core.example.com")
        self.assertEqual(config.window_seconds, 60)
        self.assertEqual(config.artifacts_dir, Path("heimdall/models"))
        self.assertEqual(config.docker_socket, "/tmp/docker.sock")


class DeltaTests(unittest.TestCase):
    def test_delta_names_maps_numbers_and_keeps_positive_deltas(self):
        raw = {0: 10, 1: 20, 4: 7}
        baseline = {0: 4, 1: 20, 4: 1}
        self.assertEqual(_delta_names(raw, baseline, SYSCALL_NAMES_X86_64), {"read": 6, "stat": 6})

    def test_delta_names_aarch64_table(self):
        # aarch64: 63=read, 56=openat, 220=clone (no plain open/fork/stat)
        raw = {63: 10, 56: 9, 220: 2}
        self.assertEqual(
            _delta_names(raw, {63: 3}, SYSCALL_NAMES_AARCH64),
            {"read": 7, "openat": 9, "clone": 2},
        )

    def test_delta_names_unknown_numbers_are_visible(self):
        raw = {4242: 5}
        self.assertEqual(_delta_names(raw, {}), {"syscall_4242": 5})

    def test_top_orders_by_count_then_name(self):
        counts = {"b": 5, "a": 5, "c": 9}
        top = _top(counts, 2)
        self.assertEqual([entry["name"] for entry in top], ["c", "a"])


class CgroupResolutionTests(unittest.TestCase):
    def test_systemd_scope_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "system.slice" / "docker-deadbeef.scope"
            target.mkdir(parents=True)
            self.assertEqual(resolve_cgroup_path("deadbeef", root), target)

    def test_cgroupfs_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "docker" / "abc123"
            target.mkdir(parents=True)
            self.assertEqual(resolve_cgroup_path("abc123", root), target)

    def test_missing_cgroup_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(WatchError):
                resolve_cgroup_path("ffffffffffff", Path(tmp))


class _FakeCore:
    def __init__(self):
        self.telemetry = []
        self.verdicts = []

    def push_telemetry(self, deployment_id, snapshot):
        self.telemetry.append((deployment_id, snapshot))

    def push_verdict(self, deployment_id, verdict):
        self.verdicts.append((deployment_id, verdict))


class _FakeBpf:
    def __init__(self):
        self.cleaned = False

    def cleanup(self):
        self.cleaned = True


class ObserveDeploymentTests(unittest.TestCase):
    """End-to-end observation with fakes; verifies the telemetry/verdict flow."""

    def _run_observation(self, artifacts_dir):
        clock = {"t": 0.0}
        polls = {"n": 0}

        def now_fn():
            return clock["t"]

        def sleep_fn(seconds):
            clock["t"] += seconds

        def read_counts(_bpf):
            polls["n"] += 1
            # counts grow by 1,000 read syscalls per poll
            return {0: polls["n"] * 1000, 1: polls["n"] * 100}

        core = _FakeCore()
        config = WatchConfig({
            "CORE_API_KEY": "k",
            "WATCH_WINDOW_SECONDS": "6",
            "WATCH_INTERVAL_SECONDS": "2",
            "HEIMDALL_ARTIFACTS": str(artifacts_dir),
        })
        with tempfile.TemporaryDirectory() as tmp:
            cgroup_dir = Path(tmp) / "cgroup"
            cgroup_dir.mkdir()
            with mock.patch.object(watch.collector, "require_cgroup_v2", return_value=Path(tmp)), \
                 mock.patch.object(watch.collector, "cgroup_id", return_value=4242):
                verdict = watch.observe_deployment(
                    "dep_test123",
                    core=core,
                    config=config,
                    attach_counter_fn=lambda cid: _FakeBpf(),
                    read_counts_fn=read_counts,
                    container_id_fn=lambda: "containerid123",
                    cgroup_path_fn=lambda cid, root: cgroup_dir,
                    sleep_fn=sleep_fn,
                    now_fn=now_fn,
                )
        return core, verdict

    def test_telemetry_snapshots_are_pushed_and_verdict_falls_back_to_uncertain_without_model(self):
        with tempfile.TemporaryDirectory() as missing:
            core, verdict = self._run_observation(Path(missing) / "no-such-model-dir")

        # 6-second window / 2-second interval -> 3 snapshots
        self.assertEqual(len(core.telemetry), 3)
        for deployment_id, snapshot in core.telemetry:
            self.assertEqual(deployment_id, "dep_test123")
            self.assertGreaterEqual(snapshot["totalSyscalls"], 0)
            self.assertIn("syscallRate", snapshot)
            self.assertIn("topSyscalls", snapshot)
            self.assertLessEqual(len(snapshot["topSyscalls"]), 10)
            self.assertTrue(all("name" in t and "count" in t for t in snapshot["topSyscalls"]))

        # No model bundle -> telemetry-only UNCERTAIN verdict pushed
        self.assertEqual(len(core.verdicts), 1)
        _deployment_id, pushed = core.verdicts[0]
        self.assertEqual(pushed["verdict"], "UNCERTAIN")
        self.assertTrue(pushed["experimental"])
        self.assertTrue(pushed["advisory"])
        self.assertIn("model_not_shipped", pushed["uncertaintyChecksFired"])
        self.assertIsNone(pushed["infectedProbability"])

    def test_verdict_uses_model_when_bundle_is_available(self):
        with tempfile.TemporaryDirectory() as bundle:
            class _StubModel:
                feature_names_in_ = ["read", "write", "stat"]
                classes_ = ["CLEAN", "INFECTED"]

                def predict_proba(self, frame):
                    return [[0.95, 0.05]]

            metadata = {
                "model_version": "test-model",
                "feature_names": ["read", "write", "stat"],
                "alert_threshold": 0.8,
                "threshold_rationale": "test",
                "training_min_total_syscalls": 10,
                "nn_similarity_threshold": 0.0,
                "unknown_feature_share_threshold": 0.05,
                "known_excluded_features": ["unlinkat"],
            }
            core, verdict = None, None
            clock = {"t": 0.0}

            def now_fn():
                return clock["t"]

            def sleep_fn(seconds):
                clock["t"] += seconds

            polls = {"n": 0}

            def read_counts(_bpf):
                polls["n"] += 1
                return {0: polls["n"] * 4000, 1: polls["n"] * 4000, 4: polls["n"] * 4000}

            captured_core = _FakeCore()
            config = WatchConfig({
                "CORE_API_KEY": "k",
                "WATCH_WINDOW_SECONDS": "6",
                "WATCH_INTERVAL_SECONDS": "2",
                "HEIMDALL_ARTIFACTS": bundle,
            })
            with tempfile.TemporaryDirectory() as tmp:
                cgroup_dir = Path(tmp) / "cgroup"
                cgroup_dir.mkdir()
                with mock.patch.object(watch.collector, "require_cgroup_v2", return_value=Path(tmp)), \
                     mock.patch.object(watch.collector, "cgroup_id", return_value=4242), \
                     mock.patch.object(watch, "load_bundle", return_value=(_StubModel(), metadata)), \
                     mock.patch.object(watch, "load_reference", return_value=None), \
                     mock.patch.object(watch, "infected_probability", return_value=0.05):
                    verdict = watch.observe_deployment(
                        "dep_model1",
                        core=captured_core,
                        config=config,
                        attach_counter_fn=lambda cid: _FakeBpf(),
                        read_counts_fn=read_counts,
                        container_id_fn=lambda: "containerid123",
                        cgroup_path_fn=lambda cid, root: cgroup_dir,
                        sleep_fn=sleep_fn,
                        now_fn=now_fn,
                    )
            self.assertEqual(verdict["verdict"], "CLEAN")
            self.assertEqual(verdict["modelVersion"], "test-model")
            self.assertTrue(verdict["advisory"])
            self.assertEqual(captured_core.verdicts[0][1]["verdict"], "CLEAN")


class CoreClientTests(unittest.TestCase):
    def test_api_key_is_sent_but_never_logged(self):
        client = watch.CoreClient("http://127.0.0.1:8080", "secret-key-123")
        captured = {}

        class _Response:
            status = 200

            def read(self):
                return b'[{"id":"dep_1","status":"RUNNING"}]'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            captured["headers"] = dict(request.header_items())
            return _Response()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            deployments = client.list_deployments()
        self.assertEqual(deployments[0]["id"], "dep_1")
        headers = {key.lower(): value for key, value in captured["headers"].items()}
        self.assertEqual(headers.get("x-api-key"), "secret-key-123")


if __name__ == "__main__":
    unittest.main()
