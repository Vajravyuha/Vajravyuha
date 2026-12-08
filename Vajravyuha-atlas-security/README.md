# Vajravyuha

Self-hostable backend deployment platform with security built in (formerly Nexus).

## Layers

| Layer | What it does | Status |
|---|---|---|
| Core | Deployment engine: supervisor, proxy, container runner, API | In progress |
| Atlas | CVE gating and secrets vault | In progress |
| Heimdall | eBPF-based runtime anomaly detection | Planned |
| Shadow | Covert-channel detection | Planned |
| Platform | GitHub webhooks, canary deployments | Planned |

## Atlas — Security Layer

Atlas provides container image vulnerability scanning and secure application secret management for Vajravyuha.

### Prerequisites

- Java 21
- PostgreSQL
- Trivy vulnerability scanner

### Configuration

Configure the following environment variables before starting Atlas.

| Variable | Purpose |
|---|---|
| `ATLAS_SERVICE_TOKEN` | Authenticates requests to Atlas |
| `ATLAS_DB_PASSWORD` | PostgreSQL database password |
| `ATLAS_ENCRYPTION_KEY` | Key used to encrypt and decrypt application secrets |
| `ATLAS_MAX_CRITICAL_VULNERABILITIES` | Max CRITICAL CVEs tolerated for a `PASSED` verdict. **Default `0`** (any critical blocks). Set deliberately; accepted scans are logged as WARNING with an "Accepted with risk" message |

**Security:** Keep credentials and encryption keys private. Never commit their actual values to GitHub. The encryption key must remain stable because stored secrets depend on it for decryption.

### Deployment gate tolerance (opt-in risk acceptance)

By default Atlas blocks a deployment on **any** CRITICAL vulnerability (`criticalCount > 0` → `BLOCKED`). Setting `ATLAS_MAX_CRITICAL_VULNERABILITIES=N` (e.g. `10`) tolerates up to N criticals and returns `PASSED` — the response `message` will then read `Accepted with risk: N critical vulnerabilities within the configured tolerance of ...` and a WARNING is logged. **This does not make an old/dirty image clean** — e.g. the 239-CRITICAL debian-9 example stays blocked unless you raise the limit above 239, which defeats the purpose. Prefer fixing/replacing the base image; use `.trivyignore` for genuinely unfixable CVEs (`trivy image --ignore-unfixed` / `.trivyignore` support) before resorting to a blanket tolerance. Keep or widen `highCount` reporting — highs never block either way.

### Gate hygiene: `--ignore-unfixed` and operator `.trivyignore`

By default Atlas now passes `--ignore-unfixed` to Trivy: only vulnerabilities **with an available fix** count toward `criticalCount` (opt out with `ATLAS_TRIVY_IGNORE_UNFIXED=false`). This removes unfixable-CVE noise while still blocking criticals that a base-image bump would fix.

`ATLAS_TRIVY_IGNORE_FILE=/path/to/.trivyignore` adds Trivy's `--ignorefile` (one CVE per line, optional `# exp:YYYY-MM-DD` expiry — keep these reviewed and dated; see `trivyignore.example`). The file is operator-owned; a `.trivyignore` inside the scanned repository is deliberately **not** honored, because the party shipping the image must never control the gate that judges it. If the variable is set but the file is missing/unreadable, the scan fails fast instead of silently gating differently.

Both flags filter inside Trivy itself, so Atlas's counts and findings list are post-filter: suppressed vulnerabilities do **not** appear in `criticalCount` or the findings table. The audit trail is the operator's ignore file (one reviewed, dated CVE per line) plus CI running a raw `trivy image --format json` if you want the unfiltered view. Note the interplay: old, unmaintained base images have mostly **fixable** criticals — `--ignore-unfixed` does not rescue them; rebuilding on current bases does.

### API Endpoints

All endpoints require a valid Bearer service token.

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/scans` | Scan a container image for vulnerabilities |
| `PUT` | `/api/v1/applications/{appName}/secrets` | Store or update application secrets |
| `GET` | `/api/v1/applications/{appName}/secrets` | Retrieve stored application secrets |

Refer to [`openapi.yaml`](openapi.yaml) for request schemas, response formats, and error details.

### Running Atlas Locally

1. Install the prerequisites listed above.
2. Start PostgreSQL and create/configure the Atlas database.
3. Set the required environment variables.
4. Ensure the Trivy executable path is configured for your environment.
5. From the project root, run:

   ```powershell
   .\mvnw.cmd spring-boot:run
   ```

### Running Tests

From the project root, run:

```powershell
.\mvnw.cmd clean test
```