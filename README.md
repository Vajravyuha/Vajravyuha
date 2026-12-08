# NEXUS — Vajravyuha

### Secure. Deploy. Monitor.

NEXUS is a secure, automated deployment platform designed to simplify the deployment of containerized applications while integrating security into the deployment lifecycle.

Built as part of the Vajravyuha ecosystem, NEXUS connects application source code, container orchestration, and security validation through **Atlas**, its integrated security scanning service.

The platform enables developers to deploy applications through a unified interface, monitor deployment health, and track deployment history—all while incorporating security checks before applications are brought online.

## Key Features

- **Automated Deployments** — Streamline application deployment through a centralized platform.
- **Containerization** — Package and run applications using Docker containers.
- **Atlas Security Integration** — Integrate security scanning into the deployment workflow.
- **Deployment Orchestration** — Manage the application deployment lifecycle.
- **Health Monitoring** — Perform application health checks and monitor deployment status.
- **Deployment History** — Track deployment records and their outcomes.
- **Web Dashboard** — Interact with deployments through a dedicated frontend interface.

## Architecture

NEXUS consists of three primary components:

| Component | Description |
|---|---|
| **NEXUS Core** | Handles deployment requests, orchestration, Docker integration, and deployment state management. |
| **Atlas** | Provides security scanning and validation as part of the deployment process. |
| **Frontend** | Provides a web-based interface for initiating deployments and monitoring their status. |

## Deployment Workflow

1. A user submits an application deployment request through the frontend.
2. NEXUS Core validates the request.
3. The application is prepared for containerization.
4. Atlas performs security validation.
5. NEXUS proceeds with deployment based on the security result.
6. The deployed application is health-checked.
7. Deployment status and history are made available through the dashboard.

## Technology Stack

- **Backend:** Node.js, Express.js
- **Frontend:** React, Vite
- **Containerization:** Docker
- **Security Service:** Atlas
- **Database:** SQLite
- **Security Service Backend:** Java, Spring Boot

## Project Structure

```text
NEXUS_AI/
├── core/                       # NEXUS Core deployment service
├── frontend/                   # Web dashboard
├── Vajravyuha-atlas-security/  # Atlas security service
├── heimdall/                   # Heimdall (experimental, advisory) eBPF observer
├── tests/                      # Heimdall Python test suite
├── eval/                       # Heimdall evaluation harnesses
├── data/                       # Recorded syscall dataset (130 runs) + summary
├── results/                    # Measured evaluation reports
├── tools/                      # Maintenance utilities
├── .gitignore
└── README.md
```

## Heimdall (experimental, advisory)

NEXUS also contains **Heimdall**, an experimental eBPF syscall-telemetry observer for
running deployments. It is **advisory only** — it never blocks, stops, or changes a
deployment. Its retrained model **did not clear the pre-registered ship gate**
(mean grouped F1 **0.739** vs required **≥ 0.85**; the live eBPF false-alarm criterion
was **not measured** on the build machine), so the model is **not shipped** and the UI
shows Heimdall as **EXPERIMENTAL / ADVISORY — telemetry only**.

The Core↔Heimdall HTTP contract (`POST/GET /deployments/:id/heimdall/*`) is documented in
`core/docs/contracts/heimdall.md`. The full record → retrain → gate protocol, the honest
measured results, and the exact commands to measure the ship gate on a Linux host with
root (`heimdall record`, `heimdall retrain-recorded`, `heimdall watch`, the live
false-alarm test) are in `heimdall/README.md`. The earlier offline model is documented in
`HEIMDALL.md`. Heimdall's collector and tables support **x86_64 and aarch64** (Kali Linux
on ARM64 included); architecture is selected at runtime, and arm64 has a dedicated
measured-once-honest section in `heimdall/README.md` (the recorded gate results remain x86_64).

## Vision

NEXUS aims to make secure application deployment more accessible by bringing deployment automation, container orchestration, and security validation into a single workflow.

**NEXUS — Deployment with security at its core.**
