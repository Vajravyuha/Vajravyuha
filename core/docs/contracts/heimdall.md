# Heimdall ↔ Core Contract (ADVISORY)

Heimdall is **experimental and advisory**. Its verdicts never change a deployment's
status: an `INFECTED` verdict leaves the deployment `RUNNING`. Core stores Heimdall
telemetry in memory and verdicts in SQLite. Heimdall is a separate, privileged root
process — Core never spawns it.

Authentication: every endpoint requires `X-API-Key`, like every other Core route.
`Content-Type: application/json` is required for POST bodies. The two POST endpoints
reject bodies larger than **16 KB** with HTTP 413; all other Core routes keep the
global 1 MB limit. Unknown JSON fields are rejected (`400 INVALID_REQUEST`).

## POST /deployments/:id/heimdall/telemetry

Records one snapshot. Kept in memory only; the last **60** snapshots per deployment
are retained (oldest evicted); all telemetry is lost on Core restart.

Request body (strict):

| Field | Type | Notes |
|---|---|---|
| `timestamp` | string, ISO-8601 with timezone | e.g. `2026-11-28T10:40:50Z` |
| `windowSeconds` | number, 0 < x ≤ 600 | length of the observation window |
| `totalSyscalls` | integer ≥ 0 | syscalls in this window |
| `syscallRate` | number ≥ 0 | syscalls per second |
| `cumulativeTotalSyscalls` | integer ≥ 0 | syscalls since observation started |
| `topSyscalls` | array ≤ 10 of `{name, count}` | `name` matches `^[A-Za-z0-9_]{1,64}$` |

Responses:
- `202 { stored: true, deploymentId, snapshots }`
- `400 INVALID_REQUEST` (schema violation)
- `401 UNAUTHORIZED`, `404 NOT_FOUND`, `413`

## POST /deployments/:id/heimdall/verdict

Persists the final advisory verdict for the observation window. Idempotent on
`(deploymentId, timestamp)`: posting the same deployment + timestamp twice stores
once; the second call returns `200` with `duplicate: true` and changes nothing.

Request body (strict):

| Field | Type | Notes |
|---|---|---|
| `timestamp` | string, ISO-8601 with timezone | unique per deployment together with id |
| `verdict` | string enum: `CLEAN` \| `INFECTED` \| `UNCERTAIN` | |
| `reason` | string, 1–500 chars | e.g. `uncertainty check(s) fired: nearest_training_row_too_far`; the ship-gate failure reason is `model bundle not available/shipped (ship gate not met); telemetry-only mode` |
| `infectedProbability` | number 0–1 \| null | null in telemetry-only mode or below the syscall floor |
| `thresholdUsed` | number 0–1 \| null | null when no model is available |
| `totalSyscalls` | integer ≥ 0 | |
| `modelVersion` | string, 1–100 chars | `"unavailable"` in telemetry-only mode |
| `experimental` | literal `true` | required |
| `advisory` | literal `true` | required |
| `windowSeconds` | number, 0 < x ≤ 3600 | |
| `uncertaintyChecksFired` | string[] ≤ 10, optional (defaults `[]`) | includes `model_not_shipped` in telemetry-only mode |

Responses:
- `200 { stored: bool, duplicate: bool, verdict: {…}, experimental: true, advisory: true }`
  (`stored: false, duplicate: true` when the same deployment+timestamp already existed)
- `400 INVALID_REQUEST`, `401 UNAUTHORIZED`, `404 NOT_FOUND`, `413`, `501 HEIMDALL_STORE_UNAVAILABLE`

Persistence: table `heimdall_verdicts` (migration runs automatically at Core boot).
`UNIQUE(deployment_id, timestamp)` backs idempotency. `verdict` is constrained to the
three enum values; `experimental` and `advisory` are pinned to `1` (true).

## GET /deployments/:id/heimdall

Returns the latest verdict and the retained telemetry snapshots.

Response `200`:

```json
{
  "deploymentId": "dep_abc123",
  "verdict": {
    "deploymentId": "dep_abc123",
    "timestamp": "2026-11-28T10:41:35Z",
    "verdict": "UNCERTAIN",
    "reason": "model bundle not available/shipped (ship gate not met); telemetry-only mode",
    "infectedProbability": null,
    "thresholdUsed": null,
    "totalSyscalls": 0,
    "modelVersion": "unavailable",
    "experimental": true,
    "advisory": true,
    "windowSeconds": 45,
    "uncertaintyChecksFired": ["model_not_shipped"],
    "createdAt": "2026-11-28T10:41:36.000Z"
  },
  "telemetry": [ { "timestamp": "…", "windowSeconds": 2, "totalSyscalls": 1234, "syscallRate": 617.0, "cumulativeTotalSyscalls": 1234, "topSyscalls": [{ "name": "read", "count": 300 }], "receivedAt": "…" } ],
  "experimental": true,
  "advisory": true,
  "disclaimer": "EXPERIMENTAL / ADVISORY — …"
}
```

`verdict` is `null` when no verdict has been stored yet. Snapshots are ordered
oldest → newest and capped at 60 entries.

## Semantics and limits

- Advisory-only: no route in this contract reads the verdict to make a decision.
  Deployment status is never derived from Heimdall data.
- Telemetry is best-effort and ephemeral (memory, 60-entry cap, lost on restart).
- Verdicts are durable; duplicates are absorbed silently (idempotent retries from
  Heimdall after a network error are safe).
- `INFECTED` is a statistical resemblance signal to a bounded training class,
  not a detection of malware. UIs must keep the EXPERIMENTAL / ADVISORY label and
  must present UNCERTAIN and telemetry-only states honestly.
