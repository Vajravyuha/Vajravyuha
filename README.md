NEXUS — Vajravyuha
Secure. Deploy. Monitor.
NEXUS is a secure, automated deployment platform designed to simplify the deployment of containerized applications while integrating security into the deployment lifecycle.
Built as part of the Vajravyuha ecosystem, NEXUS connects application source code, container orchestration, and security validation through Atlas, its integrated security scanning service.
The platform enables developers to deploy applications through a unified interface, monitor deployment health, and track deployment history—all while incorporating security checks before applications are brought online.
Key Features
Automated Deployments — Streamline application deployment through a centralized platform.
Containerization — Package and run applications using Docker containers.
Atlas Security Integration — Integrate security scanning into the deployment workflow.
Deployment Orchestration — Manage the application deployment lifecycle.
Health Monitoring — Perform application health checks and monitor deployment status.
Deployment History — Track deployment records and their outcomes.
Web Dashboard — Interact with deployments through a dedicated frontend interface.
Architecture
NEXUS consists of three primary components:
Component Description
NEXUS Core Handles deployment requests, orchestration, Docker integration, and deployment state management.
Atlas Provides security scanning and validation as part of the deployment process.
Frontend Provides a web-based interface for initiating deployments and monitoring their status.
Deployment Workflow
A user submits an application deployment request through the frontend.
NEXUS Core validates the request.
The application is prepared for containerization.
Atlas performs security validation.
NEXUS proceeds with deployment based on the security result.
The deployed application is health-checked.
Deployment status and history are made available through the dashboard.
Technology Stack
Backend: Node.js, Express.js
Frontend: React, Vite
Containerization: Docker
Security Service: Atlas (Java, Spring Boot, Trivy)
Databases: SQLite (Core), PostgreSQL (Atlas)
Project Structure
text
Vajravyuha/
├── core/ # NEXUS Core deployment service
├── frontend/ # Web dashboard
├── Vajravyuha-atlas-security/ # Atlas security service
├── heimdall/ # Heimdall (experimental, advisory) eBPF observer
├── tests/ # Heimdall Python test suite
├── eval/ # Heimdall evaluation harnesses
├── data/ # Recorded syscall dataset (130 runs) + summary
├── results/ # Measured evaluation reports
├── tools/ # Maintenance utilities
├── .gitignore
└── README.md
Getting Started
This section runs the full stack on one machine: PostgreSQL (Docker), Atlas, Core, and the Frontend.
Ports
Service Port Notes
Atlas 9000 Security scanning service
Core API 8080 Used by the frontend; keep private
Core proxy 3000 Serves the deployed applications
Frontend 5173 Web dashboard
PostgreSQL 5432 Atlas database; bound to localhost only
Prerequisites
Docker (Docker Desktop or any Docker engine) running
Node.js 20.6+ (Core uses --env-file)
Java 21 (Atlas uses the bundled Maven wrapper, so Maven is not required)
Trivy on your PATH (trivy --version)
Git
pack CLI (Cloud Native Buildpacks), needed to deploy repositories that have no Dockerfile
15–20 GB of free disk space. Buildpack builds pull large images and caches; a full disk can crash Docker and corrupt the database volume
Step 1 — Generate secrets
You need three secrets. Generate them once and keep them stable.
bash
openssl rand -hex 32 # ATLAS*SERVICE_TOKEN (same value in Core and Atlas)
openssl rand -hex 32 # CORE_API_KEY
openssl rand -base64 32 # ATLAS_ENCRYPTION_KEY (must be base64 of 32 bytes)
Keep ATLAS_ENCRYPTION_KEY safe and unchanged. If you lose or change it, secrets already stored in the Atlas vault can no longer be decrypted.
.env files hold secrets and are git-ignored. Never commit them.
Step 2 — Start PostgreSQL (Docker)
Run this once:
bash
docker run -d --name atlas-pg -p 127.0.0.1:5432:5432 \
 -e POSTGRES_USER=atlasuser \
 -e POSTGRES_PASSWORD=atlaspass \
 -e POSTGRES_DB=atlasdb \
 -v atlas-pg-data:/var/lib/postgresql/data \
 --restart unless-stopped \
 postgres:16
Verify:
bash
docker exec -it atlas-pg psql -U atlasuser -d atlasdb -c "select 1;"
atlaspass is a development-only password. Use a strong one for anything beyond your own machine.
Next time, don't run docker run again. Use docker start atlas-pg if it isn't already running. To reset the database completely:
bash
docker rm -f atlas-pg && docker volume rm atlas-pg-data
Step 3 — Start Atlas (port 9000)
Atlas reads its config from environment variables. The database tables are created automatically on first start (Flyway migrations).
bash
cd Vajravyuha-atlas-security
cp src/main/resources/application.example.properties src/main/resources/application.properties
Create Vajravyuha-atlas-security/.env:
env
ATLAS_SERVICE_TOKEN=<same value you will use in core/.env>
ATLAS_DB_PASSWORD=atlaspass
ATLAS_ENCRYPTION_KEY=<base64 value from Step 1>
SERVER_PORT=9000
Optional overrides if your database differs from the defaults (atlasdb / atlasuser on localhost:5432):
env
ATLAS_DB_URL=jdbc:postgresql://localhost:5432/atlasdb
ATLAS_DB_USERNAME=atlasuser
Load the file and start Atlas:
bash
set -a; source .env; set +a
./mvnw spring-boot:run
Wait for Started AtlasApplication in the log.
Step 4 — Start Core (API 8080, proxy 3000)
bash
cd core
cp .env.example .env
npm install
Edit core/.env:
env
API_HOST=127.0.0.1
PORT=8080
PROXY_PORT=3000
ATLAS_URL=http://127.0.0.1:9000
ATLAS_SERVICE_TOKEN=<identical to Atlas>
CORE_API_KEY=<value from Step 1>
FRONTEND_ORIGIN=http://localhost:5173
DB_PATH=core.db
See core/.env.example for the full list of options (build timeout, registry settings, allowed apps). Then start Core:
bash
node --env-file=.env src/server.js
You should see the API listening on 127.0.0.1:8080 and the proxy on 3000.
npm start runs node src/server.js, which does not load .env by itself. Use the command above, or change the start script in core/package.json to node --env-file=.env src/server.js.
Step 5 — Start the Frontend (port 5173)
bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
In .env.local, point the frontend at Core (http://127.0.0.1:8080) and set any API key variable listed in .env.example to Core's CORE_API_KEY. Open http://localhost:5173. The status badges at the top should show CORE UP and ATLAS UP.
Step 6 — Deploy your first application
Open the dashboard and choose Deploy from repository.
Enter a public repository URL, branch, and application name. Add a health path if your app does not serve /health.
Select an environment and (optionally) add environment variables or enable Atlas secrets.
Submit and watch the pipeline: Pending → Building → Scanning → Starting → Running.
Notes:
Repositories with a Dockerfile are built with Docker. Repositories without one use buildpacks.
Atlas scans the image before it is allowed to run. If the scan gate fails, the deployment is blocked.
Core checks the container's health endpoint (default /health) before marking it running.
Deployed applications are served through the Core proxy on port 3000, not the API port.
For a first test, use a small app with a Dockerfile (see core/samples/).
Running on Windows (PowerShell)
Docker, Core, and the frontend commands are the same. The differences are line continuation and loading .env for Atlas.
powershell
docker run -d --name atlas-pg -p 127.0.0.1:5432:5432 `  -e POSTGRES_USER=atlasuser`
-e POSTGRES_PASSWORD=atlaspass `  -e POSTGRES_DB=atlasdb`
-v atlas-pg-data:/var/lib/postgresql/data `  --restart unless-stopped`
postgres:16
powershell
cd Vajravyuha-atlas-security
Get-Content .env | ForEach-Object {
if ($* -match '^\s*([^#=]+)=(.*)$') {
    [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim('"'), 'Process')
}
}
.\mvnw.cmd spring-boot:run
Troubleshooting
Symptom Likely cause and fix
connect ENOENT .../docker.sock Core cannot find Docker. Start Docker, and run echo $DOCKER_HOST. If it points at a runtime you no longer use, unset DOCKER_HOST and remove it from your shell profile.
Atlas: Connection refused to PostgreSQL The database container is stopped. Run docker start atlas-pg.
Atlas: password authentication failed ATLAS_DB_PASSWORD does not match the password the container was created with.
Atlas: Could not resolve placeholder A required variable is missing. Reload your .env (set -a; source .env; set +a).
Atlas or Postgres: Input/output error The disk filled up and Docker crashed. Free space, restart Docker, and recreate the database if the volume is corrupted.
Core gets 401 from Atlas ATLAS_SERVICE_TOKEN differs between core/.env and the Atlas environment.
Browser CORS error FRONTEND_ORIGIN in core/.env must match the frontend URL exactly (http://localhost:5173).
Build fails or Docker disconnects mid-build Low disk space or memory. Run docker system prune -af, free disk space, and give Docker 4 GB+ of memory.
Security notes
Never expose Core's API (8080), Atlas (9000), or PostgreSQL (5432) directly to the internet. They control containers on the host and hold secrets.
Use long random values for CORE_API_KEY and ATLAS_SERVICE_TOKEN.
To share a demo, expose only the frontend and the Core proxy behind HTTPS (for example through a tunnel or a reverse proxy).
Heimdall (experimental, advisory)
NEXUS also contains Heimdall, an experimental eBPF syscall-telemetry observer for running deployments. It is advisory only — it never blocks, stops, or changes a deployment. Its retrained model did not clear the pre-registered ship gate (mean grouped F1 0.739 vs required ≥ 0.85; the live eBPF false-alarm criterion was not measured on the build machine), so the model is not shipped and the UI shows Heimdall as EXPERIMENTAL / ADVISORY — telemetry only.
The Core↔Heimdall HTTP contract (POST/GET /deployments/:id/heimdall/\*) is documented in core/docs/contracts/heimdall.md. The full record → retrain → gate protocol, the honest measured results, and the exact commands to measure the ship gate on a Linux host with root (heimdall record, heimdall retrain-recorded, heimdall watch, the live false-alarm test) are in heimdall/README.md. The earlier offline model is documented in HEIMDALL.md. Heimdall's collector and tables support x86_64 and aarch64 (Kali Linux on ARM64 included); architecture is selected at runtime, and arm64 has a dedicated measured-once-honest section in heimdall/README.md (the recorded gate results remain x86_64).
Vision
NEXUS aims to make secure application deployment more accessible by bringing deployment automation, container orchestration, and security validation into a single workflow.
NEXUS — Deployment with security at its core.
