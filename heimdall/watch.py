"""``heimdall watch``: observe RUNNING deployments and report advisory telemetry.

Watch is a *separate, privileged root process*.  Core never spawns it, and it
never changes a deployment's status.  It polls Core's deployment API, finds
each RUNNING deployment's container by its ``deployId`` Docker label, resolves
the container's cgroup v2 directory, attaches the same BCC
``raw_syscalls:sys_enter`` counter used by ``heimdall scan`` (restricted to
that one cgroup), and pushes:

* one telemetry snapshot every ``WATCH_INTERVAL_SECONDS`` (default 2 s):
  syscalls in the interval, per-second rate, cumulative total, and the top 10
  syscalls by count since observation started;
* one final verdict after ``WATCH_WINDOW_SECONDS`` (default 45 s), produced
  with the exact same decision rules as ``heimdall scan``.

Configuration is via environment variables only (never CLI flags, so secrets
cannot leak via ``ps``):

    CORE_URL               Core API base URL     (default http://127.0.0.1:8080)
    CORE_API_KEY           Core API key          (required)
    WATCH_WINDOW_SECONDS   observation window    (default 45, 5..3600)
    WATCH_INTERVAL_SECONDS snapshot interval     (default 2, 1..60)
    WATCH_POLL_SECONDS     poll interval         (default 5, 1..300)
    HEIMDALL_ARTIFACTS     model bundle directory(default "artifacts")
    DOCKER_SOCKET          Docker socket path    (default /var/run/docker.sock)

Secrets are never logged: the API key lives only in memory and is sent as the
``X-API-Key`` header; exception messages from urllib never contain headers.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from collections.abc import Mapping
from typing import Any

from heimdall import collector
from heimdall.decision import decide
from heimdall.predict import alert_threshold, infected_probability, load_bundle, load_reference
from heimdall.verdict import utc_timestamp
from heimdall import syscalls

LOGGER = logging.getLogger("heimdall.watch")

DEFAULT_CORE_URL = "http://127.0.0.1:8080"
DEFAULT_WINDOW_SECONDS = 45
DEFAULT_INTERVAL_SECONDS = 2
DEFAULT_POLL_SECONDS = 5
DEFAULT_DOCKER_SOCKET = "/var/run/docker.sock"
SNAPSHOT_TOP_SYSCALLS = 10


class WatchError(RuntimeError):
    """Raised when watch cannot observe deployments (a setup problem)."""


# ---------------------------------------------------------------- config ---

def _env_int(env: dict[str, str], name: str, default: int, minimum: int, maximum: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise WatchError(f"{name} must be an integer, got {raw!r}") from None
    if not minimum <= value <= maximum:
        raise WatchError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


class WatchConfig:
    """Configuration read exclusively from the given environment mapping."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        env = os.environ if env is None else env
        self.core_url = (env.get("CORE_URL") or DEFAULT_CORE_URL).rstrip("/")
        if not self.core_url.startswith(("http://", "https://")):
            raise WatchError("CORE_URL must be an absolute http(s) URL")
        self.core_api_key = (env.get("CORE_API_KEY") or "").strip()
        if not self.core_api_key:
            raise WatchError("CORE_API_KEY must be set in the environment")
        self.window_seconds = _env_int(env, "WATCH_WINDOW_SECONDS", DEFAULT_WINDOW_SECONDS, 5, 3600)
        self.interval_seconds = _env_int(env, "WATCH_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS, 1, 60)
        self.poll_seconds = _env_int(env, "WATCH_POLL_SECONDS", DEFAULT_POLL_SECONDS, 1, 300)
        self.artifacts_dir = Path(env.get("HEIMDALL_ARTIFACTS") or "artifacts")
        self.docker_socket = env.get("DOCKER_SOCKET") or DEFAULT_DOCKER_SOCKET


# ------------------------------------------------------------ Core client ---

class CoreClient:
    """Minimal HTTP client for Core's API. The API key is never logged."""

    def __init__(self, base_url: str, api_key: str, timeout: float = 5.0) -> None:
        self._base = base_url
        self._key = api_key
        self._timeout = timeout

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"{self._base}{path}",
            data=data,
            method=method,
            headers={
                "X-API-Key": self._key,
                **({"Content-Type": "application/json"} if data is not None else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload) if payload else None
        except urllib.error.HTTPError as error:
            raise WatchError(f"Core {method} {path} returned HTTP {error.code}") from None
        except urllib.error.URLError as error:
            raise WatchError(f"Core {method} {path} failed: {error.reason}") from None

    def list_deployments(self) -> list[dict]:
        result = self._request("GET", "/deployments?limit=100")
        return result if isinstance(result, list) else []

    def push_telemetry(self, deployment_id: str, snapshot: dict) -> None:
        self._request("POST", f"/deployments/{deployment_id}/heimdall/telemetry", snapshot)

    def push_verdict(self, deployment_id: str, verdict: dict) -> None:
        self._request("POST", f"/deployments/{deployment_id}/heimdall/verdict", verdict)


# ------------------------------------------------------- docker discovery ---

class _UnixHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that dials a unix domain socket (the Docker Engine API)."""

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        super().__init__("docker", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._socket_path)


def _docker_get(socket_path: str, path: str) -> Any:
    if not Path(socket_path).exists():
        raise WatchError(
            f"Docker socket {socket_path} not found. Heimdall watch needs Docker "
            "access to resolve container cgroups; it does not manage containers itself."
        )
    connection = _UnixHTTPConnection(socket_path, timeout=5.0)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read().decode("utf-8")
        if response.status != 200:
            raise WatchError(f"Docker API GET {path} returned HTTP {response.status}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def find_container_for_deployment(deployment_id: str, docker_socket: str = DEFAULT_DOCKER_SOCKET) -> str:
    """Return the id of the container carrying the ``deployId=<id>`` label."""
    filters = urllib.parse.quote(json.dumps({"label": [f"deployId={deployment_id}"]}))
    result = _docker_get(docker_socket, f"/containers/json?filters={filters}")
    if not isinstance(result, list) or not result:
        raise WatchError(f"No container found with label deployId={deployment_id}")
    return str(result[0]["Id"])


_CGROUP_CANDIDATES = (
    "system.slice/docker-{cid}.scope",
    "docker/{cid}",
    "system.slice/docker-{cid12}.scope",
    "docker/{cid12}",
)


def resolve_cgroup_path(container_id: str, root: Path = Path("/sys/fs/cgroup")) -> Path:
    """Locate a container's cgroup v2 directory (systemd or cgroupfs layout)."""
    short = container_id[:12]
    root = Path(root)
    for candidate in _CGROUP_CANDIDATES:
        path = root / candidate.format(cid=container_id, cid12=short)
        if path.is_dir():
            return path
    # Delegated/user.slice layouts: bounded walk for a directory mentioning the id.
    checked = 0
    for directory in root.rglob("*"):
        checked += 1
        if checked > 20000:
            break
        if not directory.is_dir():
            continue
        name = directory.name
        if name in (f"docker-{container_id}.scope", f"docker-{short}.scope", container_id, short):
            return directory
    raise WatchError(f"Could not resolve the cgroup for container {short} under {root}")


# ------------------------------------------------------------------ watch ---

def _name(number: int, names: Mapping[int, str] | None = None) -> str:
    table = names if names is not None else syscalls.current_names()
    return table.get(int(number), f"syscall_{int(number)}")


def _delta_names(
    raw: dict,
    baseline: dict,
    names: Mapping[int, str] | None = None,
) -> dict[str, int]:
    """Per-syscall-name deltas between two raw {number: count} maps."""
    counts: dict[str, int] = {}
    for number, value in raw.items():
        delta = int(value) - int(baseline.get(number, 0))
        if delta > 0:
            name = _name(int(number), names)
            counts[name] = counts.get(name, 0) + delta
    return counts


def _top(counts: dict[str, int], limit: int = SNAPSHOT_TOP_SYSCALLS) -> list[dict]:
    ordered = sorted(counts.items(), key=lambda item: (-int(item[1]), item[0]))
    return [{"name": name, "count": int(count)} for name, count in ordered[:limit]]


def observe_deployment(
    deployment_id: str,
    *,
    core: CoreClient,
    config: WatchConfig,
    attach_counter_fn=None,
    read_counts_fn=None,
    cgroup_path_fn=None,
    container_id_fn=None,
    sleep_fn=time.sleep,
    now_fn=time.time,
) -> dict:
    """Observe one deployment for the configured window; push telemetry + verdict.

    All collaborators are injectable for tests.  Returns the final verdict dict
    that was pushed to Core.  Raises WatchError on setup problems.
    """
    attach_counter_fn = attach_counter_fn or collector.attach_counter
    read_counts_fn = read_counts_fn or collector.read_counts
    container_id_fn = container_id_fn or (
        lambda: find_container_for_deployment(deployment_id, config.docker_socket)
    )

    # Fail fast on host setup problems before touching the network further.
    root = collector.require_cgroup_v2()

    container_id = container_id_fn()
    cgroup_path = (cgroup_path_fn or resolve_cgroup_path)(container_id, root)
    cgroup_id = collector.cgroup_id(cgroup_path)
    LOGGER.info("heimdall.watch_attach deploy=%s cgroup=%s", deployment_id, cgroup_path)

    bpf = attach_counter_fn(cgroup_id)
    baseline = read_counts_fn(bpf)
    snapshots: list[dict] = []
    last_raw = baseline
    try:
        previous_total = int(sum(baseline.values()))
        previous_at = now_fn()
        deadline = previous_at + config.window_seconds
        while now_fn() < deadline:
            sleep_fn(config.interval_seconds)
            raw = read_counts_fn(bpf)
            total = int(sum(raw.values()))
            now = now_fn()
            elapsed = max(now - previous_at, 1e-3)
            # The raw counter can dip below the previous read (reset/miss);
            # Core's telemetry schema requires non-negative, positive-window values.
            delta_window = max(0, total - previous_total)
            cumulative = _delta_names(raw, baseline)
            snapshot = {
                "timestamp": utc_timestamp(),
                "windowSeconds": round(elapsed, 3),
                "totalSyscalls": int(delta_window),
                "syscallRate": round(delta_window / elapsed, 3),
                "cumulativeTotalSyscalls": int(max(0, sum(cumulative.values()))),
                "topSyscalls": _top(cumulative),
            }
            core.push_telemetry(deployment_id, snapshot)
            snapshots.append(snapshot)
            previous_total = total
            previous_at = now
            last_raw = raw
    finally:
        # Score the window BEFORE detaching the counter.
        final_counts = _delta_names(last_raw, baseline)
        try:
            bpf.cleanup()
        except Exception as error:  # best effort; never mask the verdict
            LOGGER.warning("heimdall.watch_cleanup_failed type=%s", type(error).__name__)

    return _finalize_verdict(
        deployment_id,
        core=core,
        config=config,
        counts=final_counts,
        snapshots=len(snapshots),
    )


def _finalize_verdict(deployment_id: str, *, core: CoreClient, config: WatchConfig, counts: dict, snapshots: int) -> dict:
    """Score the observed window and push the final advisory verdict."""
    total = int(sum(counts.values()))
    try:
        model, metadata = load_bundle(config.artifacts_dir)
        reference = load_reference(config.artifacts_dir)
        threshold, rationale = alert_threshold(metadata)
    except Exception as error:
        # Ship gate not met (or artifacts missing): advisory telemetry only.
        LOGGER.warning(
            "heimdall.watch_model_unavailable type=%s detail=%s; verdicts stay UNCERTAIN",
            type(error).__name__,
            error,
        )
        verdict = {
            "timestamp": utc_timestamp(),
            "verdict": "UNCERTAIN",
            "reason": (
                "model bundle not available/shipped (ship gate not met); "
                "telemetry-only mode"
            ),
            "infectedProbability": None,
            "thresholdUsed": None,
            "totalSyscalls": total,
            "modelVersion": "unavailable",
            "experimental": True,
            "advisory": True,
            "windowSeconds": config.window_seconds,
            "uncertaintyChecksFired": ["model_not_shipped"],
        }
        core.push_verdict(deployment_id, verdict)
        return verdict

    probability = None if total < 5000 else infected_probability(model, counts)
    decision = decide(
        counts=counts,
        total_syscalls=total,
        probability=probability,
        feature_names=list(metadata.get("feature_names") or getattr(model, "feature_names_in_", [])),
        metadata=metadata,
        reference=reference,
        alert_threshold=threshold,
    )
    verdict_value = decision["verdict"]
    reason = _reason_for(verdict_value, decision)
    if verdict_value == "INSUFFICIENT_DATA":
        # The external contract has three values; map the floor to UNCERTAIN.
        verdict_value = "UNCERTAIN"

    verdict = {
        "timestamp": utc_timestamp(),
        "verdict": verdict_value,
        "reason": reason,
        "infectedProbability": decision["infected_probability"],
        "thresholdUsed": decision["alert_threshold"],
        "totalSyscalls": total,
        "modelVersion": str(metadata.get("model_version")),
        "experimental": True,
        "advisory": True,
        "windowSeconds": config.window_seconds,
        "uncertaintyChecksFired": list(decision["uncertainty_checks_fired"]),
    }
    core.push_verdict(deployment_id, verdict)
    LOGGER.info(
        "heimdall.watch_verdict deploy=%s verdict=%s total_syscalls=%s snapshots=%s",
        deployment_id, verdict["verdict"], total, snapshots,
    )
    return verdict


def _reason_for(verdict: str, decision: dict) -> str:
    fired = list(decision.get("uncertainty_checks_fired") or [])
    if verdict == "UNCERTAIN" and fired:
        return "uncertainty check(s) fired: " + ", ".join(fired)
    if verdict == "INSUFFICIENT_DATA":
        return "too few syscalls observed in the window"
    if verdict == "UNCERTAIN":
        return "uncertainty check fired"
    return "calibrated probability versus alert threshold"


def run_forever(config: WatchConfig, *, sleep_fn=time.sleep, max_loops: int | None = None) -> int:
    """Poll Core and observe each RUNNING deployment, one window at a time."""
    core = CoreClient(config.core_url, config.core_api_key)
    loops = 0
    while max_loops is None or loops < max_loops:
        loops += 1
        try:
            deployments = core.list_deployments()
        except WatchError as error:
            LOGGER.error("heimdall.watch_poll_failed %s", error)
            sleep_fn(config.poll_seconds)
            continue
        running = [d for d in deployments if d.get("status") == "RUNNING" and d.get("id")]
        for deployment in running:
            try:
                observe_deployment(deployment["id"], core=core, config=config, sleep_fn=sleep_fn)
            except WatchError as error:
                LOGGER.error("heimdall.watch_observe_failed deploy=%s %s", deployment["id"], error)
            except Exception as error:
                LOGGER.error(
                    "heimdall.watch_unexpected deploy=%s type=%s",
                    deployment["id"],
                    type(error).__name__,
                )
        sleep_fn(config.poll_seconds)
    return 0
