# MineGuard Nexus

### *Intelligence. Accountability. Safer Mining.*

**MineGuard Nexus** is an AI-assisted smart governance, safety, environmental monitoring, regulatory compliance, and incident accountability platform built for coal-mining operations.

> **Disclosure & Design Note:** The interface draws inspiration from Indian public-sector accessibility and usability principles (UX4G, GIGW 3.0, WCAG 2.1 AA) with realistic coal-mining governance terminology (DGMS, CMR 2017, Mines Act 1952, CPCB/MoEFCC references). MineGuard Nexus is an independent software platform and does **not** claim official government affiliation, endorsement, or certification.

---

## 1. Architecture & Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** (`frontend/`) | React 18, TypeScript, Vite 7, Tailwind CSS, Radix/Shadcn UI, React Router 7, TanStack Query, Axios, Recharts, Lucide React, ESLint 9 |
| **Backend** (`backend/`) | Python 3.12+/3.13, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic, `psycopg` v3, `fpdf2` |
| **Database** | **Neon PostgreSQL** (`neondb`, SSL `require`, Alembic head `d6885df4ba5a`, 29 application tables + `alembic_version`) |
| **Authentication & Security** | Argon2id (`argon2-cffi`), JWT access & rotating refresh tokens (`PyJWT`) with replay reuse detection, backend-enforced 7-role / 35-permission RBAC, per-IP sliding-window rate limiting, HTTP security headers, magic-byte upload validation |
| **AI Vision Engine** | OpenCV DNN (`yolov8n.onnx` pretrained ONNX model) + optional custom PPE ONNX/Ultralytics weights (`AI_PPE_MODEL_PATH`, `AI_PPE_CLASSES`) with mandatory human-in-the-loop officer review |
| **Real-Time Updates** | Authenticated FastAPI WebSockets (`/api/v1/ws/notifications`) with `ping`/`pong` keepalive & exponential client reconnect backoff |
| **Production Hosting** | Docker + Render (`render.yaml`, `backend/Dockerfile`) for backend API/WebSockets; Vercel (`frontend/vercel.json`) for frontend SPA |

---

## 2. Seven Application Roles & Governance Controls

All permissions are enforced server-side in FastAPI (`app/api/deps.py`) with strict mine-level isolation (`mine_id`) for non-Super-Admin roles:

1. **`super_admin`** — Platform-wide configuration: mines, departments, mine locations/zones, users & multi-role assignments, system settings, cross-mine oversight, and immutable audit trail.
2. **`mine_manager`** — Mine-level governance dashboard, operational performance, incident oversight, corrective action verification, compliance & inspection oversight, workforce view, reports/exports, and mine-scoped audit trail.
3. **`safety_officer`** — AI vision uploads & human-in-the-loop review/escalation, incident investigation/assignment/verification, corrective action creation & independent verification, safety inspections, and reports.
4. **`environmental_officer`** — Environmental sensor registration, threshold management (mine-scoped), reading ingestion & simulation cycles, environmental incident investigation, remediation corrective actions, and reports.
5. **`compliance_officer`** — Statutory requirement catalog, mine compliance assignments, evidence repository review, non-compliance corrective action creation, audit/compliance reporting (telemetry restricted where `environmental:view` is not granted).
6. **`site_supervisor`** — Assigned incidents & corrective actions, progress updates, field evidence submission, and privacy-filtered workforce view (`contact_number` and `medical_fitness_status` restricted).
7. **`worker`** — Incident/hazard reporting, personal incident tracking, assigned safety notifications, and personal worker profile view.

### Key Governance & Security Safeguards
- **Separation of Duties:** In `POST /api/v1/corrective-actions/{id}/verify`, both the assigned executor (`assigned_to`) and any evidence submitter (`evidence_items[].submitted_by`) are strictly blocked (`403 Forbidden`) from self-verifying the same corrective action.
- **User vs. Worker Separation:** Operational login accounts (`users`) and workforce profiles (`workers`) are distinct entities; field workers do not require login credentials, with optional 1:1 portal account linking (`workers.user_id`).
- **Immutable Audit Trail:** Every sensitive authentication, RBAC, configuration, workflow, and cleanup event writes to `audit_logs` with `GET /api/v1/audit/logs` strictly read-only (no `PUT`/`PATCH`/`DELETE` routes).
- **Refresh Token Replay Defense:** Reusing an already-rotated/revoked refresh token immediately revokes all active refresh tokens for that user and logs `refresh_token_reuse_detected`.
- **Upload Hardening:** Enforces MIME allowlists, binary magic-byte signature verification (JPEG, PNG, WebP, PDF, MP4/MOV, WebM, DOCX/XLSX, text/CSV), entity-type allowlists, file size limits, and `Path.is_relative_to()` path-traversal protection.

---

## 3. Modules Implemented

### Frontend Portal (`frontend/src/pages/`)
- `LoginPage.tsx` & `RegisterPage.tsx` — Authenticated login (with session refresh) and non-privileged `worker` self-registration.
- `DashboardPage.tsx` — Role-aware KPIs, 7-day incident trends, environmental snapshot, department performance, Super Admin mine drill-down, and real-vs-demo dataset selector.
- `IncidentsPage.tsx` — Full 13-category coal-mining incident lifecycle, staged/direct evidence attachments, investigation notes, inline corrective action creation, and permission-filtered status transitions.
- `AIMonitoringPage.tsx` — Image/video upload, confidence cutoff, annotated/original preview toggle, honest COCO vs. PPE capability disclosure, deduplication notices, and human-in-the-loop incident escalation.
- `CorrectiveActionsPage.tsx` — Multi-facet filtering, progress & evidence submission with authenticated downloads, independent verification with separation-of-duties notice, and overdue escalation.
- `InspectionsPage.tsx` — Custom checklist builder, Pass/Fail/N/A remarks, photo-backed violation findings with inline CA creation, and immutable completion.
- `EnvironmentalPage.tsx` — 13 mining parameters (`methane`, `carbon_monoxide`, `co`, `co2`, `oxygen`, `pm2_5`, `pm10`, `dust`, `temperature`, `humidity`, `noise`, `water_quality`, `air_quality`), sensor registration, dual min/max thresholds with Recharts `ReferenceLine` overlays, `SIMULATED` vs. `Field / IoT` badges, and remediation CA escalation.
- `CompliancePage.tsx` — Statutory requirement catalog, mine compliance assignments, evidence repository with authenticated downloads, review status updates, and linked CAs.
- `WorkforcePage.tsx` — Worker registration/editing, cascading mine/department/location selectors, safety training expiry tracking, medical fitness badges, privacy-aware masking, and optional 1:1 portal account linking.
- `ReportsPage.tsx` — Real-vs-demo data separation summary, mine/date/dataset filters, 4 Recharts breakdowns, Inspections & Environmental alert cards, 4 CSV downloads (with `Is Demo`/`Is Simulated` columns and formula neutralization), and Governance PDF export.
- `AuditPage.tsx` — Immutable read-only audit ledger with actor/action/entity/mine/date filters, pagination, and expandable Previous/New/Metadata JSON diff inspector.
- `AdminPage.tsx` — 6-tab Super Admin console (Mines, Departments, Locations/Zones, Users & Roles, RBAC Matrix Reference, System Settings).

---

## 4. Local Development Setup

### Prerequisites
- Python 3.12+ (verified on Python 3.13.15)
- Node.js 20+ and npm
- A Neon PostgreSQL connection string (with `?sslmode=require`)

### 1. Configure Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env
```
Edit `backend/.env` and set at minimum:
- `DATABASE_URL` — your Neon PostgreSQL URL (`postgresql://...?sslmode=require`; automatically normalized to `postgresql+psycopg://`)
- `JWT_SECRET_KEY` — random cryptographic string (at least 32 characters)

### 2. Apply Migrations & Initialize Super Admin
```powershell
cd backend
.\.venv\Scripts\alembic.exe -c alembic.ini upgrade head
.\.venv\Scripts\python.exe -m app.cli seed-rbac
.\.venv\Scripts\python.exe -m app.cli init-superadmin --email admin@your-org.com --name "Primary Administrator"
```
*(Passwords are prompted interactively via `getpass` or loaded via `--password-env <ENV_VAR>`. Plaintext `--password` flags are intentionally rejected.)*

### 3. Start Backend Server
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Health check: `GET http://127.0.0.1:8000/health`

### 4. Start Frontend Portal
```powershell
cd frontend
npm install
npm run dev
```
Open `http://127.0.0.1:5173`. Vite proxies `/api` and WebSocket `/api/v1/ws/notifications` directly to `http://127.0.0.1:8000`.

---

## 5. Demonstration Data (`DEMO_MODE`) & Safe Cleanup

Demo seeding is **never** run automatically on startup, is refused when `DEMO_MODE=false` without explicit opt-in, and is blocked in `ENVIRONMENT=production` unless `DEMO_MODE=true`.

### Seed the `DEMO-DHN-001` Demonstration Dataset (Optional)
Seeds the **Dhanbad Demonstration Coal Mine [DEMO]** (`DEMO-DHN-001`) with 5 departments, 6 locations, 10 mine-scoped thresholds, 10 `[SIMULATED]` sensors + 120 time-series readings, 6 `DEMO-*` compliance requirements, 6 operational demo accounts (`@demo.mineguard.example.com`), 10 workers, 24 incidents, 16 clearly labelled demo AI events, 15 corrective actions, 6 compliance records, 6 inspections, and 6 notifications — all idempotent and permanently flagged `is_demo=True` / `is_simulated=True`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli seed --demo-users --confirm-demo-mode
```
*(Pass `--include-demo-superadmin` only if you also want a separate `superadmin@demo.mineguard.example.com` account. Your real Super Admin account is never modified or overwritten.)*

### Safely Remove All Demo Data (`cleanup-demo`)
Preview exact demo counts without deleting anything:
```powershell
.\.venv\Scripts\python.exe -m app.cli cleanup-demo --dry-run
```
Execute FK-safe removal of ONLY demo-flagged records and unreferenced demo users (real operational mines, users, Super Admin credentials, global thresholds, and immutable audit logs remain 100% untouched):
```powershell
.\.venv\Scripts\python.exe -m app.cli cleanup-demo --yes
```

---

## 6. AI Vision & Environmental Telemetry Transparency

### AI Vision Capabilities & Limitations
- **Model Weights Provisioning (`backend/weights/`):** Binary model files (`*.onnx`, `*.pt`, `*.pth`, `*.safetensors`) are intentionally excluded from Git (see [backend/weights/README.md](./backend/weights/README.md) and [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)). For ephemeral deployments (e.g., Render Free tier), configure `AI_MODEL_URL` (HTTPS) + exact `AI_MODEL_SHA256` so `backend/start.sh` downloads and checksum-verifies the ONNX model at startup. If weights are unavailable or incompatible, `GET /api/v1/ai-monitoring/model-info` reports `"model_available": false` and `POST /api/v1/ai-monitoring/analyze` returns HTTP `503 Service Unavailable` instead of fabricating detections.
- **Verified PPE Model (`VoxDroid/ppe-guard` `v2.0.1` — `ppe-yolo26s.onnx`):** OpenCV DNN ONNX inference (no PyTorch in production) detecting 10 exact classes: `Hardhat`, `Mask`, `NO-Hardhat`, `NO-Mask`, `NO-Safety Vest`, `Person`, `Safety Cone`, `Safety Vest`, `machinery`, and `vehicle`. **Does NOT detect gloves, safety boots/shoes, or safety goggles**—unsupported PPE categories are explicitly disabled in Safety Vision rules, and respiratory mask checks default to opt-in (`AI_DEFAULT_REQUIRED_PPE=helmet,vest`) to avoid noisy alerts where masks are not required.
- **AGPL-3.0 Licensing Disclosure:** `ppe-yolo26s.onnx` (and baseline `yolov8n.onnx`) carry **GNU AGPL-3.0** weights licensing from Ultralytics (with the Roboflow Construction Site Safety training dataset under **CC BY 4.0** and `VoxDroid/ppe-guard` code under **MIT**). Review [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md) for AGPL-3.0 Section 13 network-service source-sharing and Ultralytics Enterprise license obligations before closed-source commercial deployment.
- **Human-in-the-Loop Governance:** AI detections never silently close or fabricate PPE incidents — authorized safety officers review detections, choose the true incident category, and explicitly escalate to an incident.

### Environmental Telemetry Disclosure
- Readings generated by `/api/v1/environmental/simulate-cycle` or demo seeding are permanently flagged `is_simulated=True` and badged **`SIMULATED`** across Dashboard, Environmental Console, Reports, and CSV exports.
- Real field readings ingested via `POST /api/v1/environmental/readings/ingest` with `is_simulated=false` are badged **`Field / IoT`** and separated cleanly in analytics via `data_scope=operational`.

---

## 7. API Overview (`/api/v1`)

| Prefix | Capabilities |
| --- | --- |
| `/health` | Service status, environment, `demo_mode`, and live PostgreSQL connectivity check |
| `/api/v1/auth/*` | Login, worker self-registration, rotating refresh tokens, logout, `/me`, public mines |
| `/api/v1/dashboard/overview` | Role-scoped KPIs, trends, department metrics, mine drill-down & real-vs-demo breakdown |
| `/api/v1/incidents/*` | CRUD, assignment, status transitions, history, attachments, linked CAs |
| `/api/v1/ai-monitoring/*` | Model info, image/video ONNX analysis with SHA-256 dedup, event list/detail, officer review & escalation |
| `/api/v1/environmental/*` | Sensor CRUD, thresholds (`GET/POST/PUT`), reading ingestion, simulation cycle |
| `/api/v1/compliance/*` | Statutory requirements, mine compliance records, evidence submission & review |
| `/api/v1/inspections/*` | Schedule, checklist updates, photo-backed violation findings, immutable completion |
| `/api/v1/corrective-actions/*` | Create, progress/evidence submission, separation-of-duties verification, overdue escalation |
| `/api/v1/workforce/*` | Filterable worker directory, create/update with role-based privacy filtering & 1:1 user linking |
| `/api/v1/notifications/*` & `/api/v1/ws/notifications` | Notification listing/filters, read markers, and authenticated real-time WebSocket stream |
| `/api/v1/reports/*` | Real-vs-demo analytics summary, 4 CSV dataset exports, and Governance PDF report |
| `/api/v1/audit/logs` | Immutable read-only audit ledger with actor/action/entity/mine/date filters |
| `/api/v1/admin/*` | Super Admin mines, departments, locations, users/roles, RBAC reference, and system settings |
| `/api/v1/files/*` | Validated evidence uploads, authorized attachment downloads, and mine-scoped AI media serving |

---

## 8. Testing & Verification Report

Run backend tests (`50` tests across `13` modules in isolated SQLite temp DBs — zero mutation of Neon or `mineguard_dev.db`):
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests/ -v
```
Run frontend static analysis & production bundle build:
```powershell
cd frontend
npm run lint
npm run build
```

### Verified Baseline Summary
- **Backend automated suite (`pytest tests/ -v`)**: **50/50 passed** (`0` failures, `0` `fpdf2` deprecation warnings) across:
  - `test_cli_superadmin.py`, `test_rbac_seven_roles.py`, `test_operational_config.py`
  - `test_incidents_workflow.py`, `test_ai_monitoring.py`, `test_environmental_monitoring.py`
  - `test_compliance_inspections.py`, `test_corrective_actions.py`, `test_notifications_realtime.py`
  - `test_audit_analytics.py`, `test_demo_seed_safety.py`, `test_security_hardening.py`, `test_production_readiness.py`
- **Live Neon 7-Role RBAC Matrix (transactional rollback)**: **91/91 checks passed** (`0` rows persisted).
- **Real YOLOv8n ONNX Inference (`test_bus.jpg`)**: Verified live OpenCV DNN detection (`4 person`, `1 bus`), confidence cutoff, and deduplication.
- **Frontend ESLint (`npm run lint`)**: **0 errors, 0 warnings**.
- **Frontend Production Build (`npm run build`)**: **0 TypeScript/Vite errors**; Rollup vendor chunk splitting active (largest chunk `323.37 kB`, zero bundle warnings).
- **Live Deployment Smoke Checks (`backend/scripts/smoke_test_deploy.py`)**: **12/12 checks passed** against live Neon-backed FastAPI + frontend; `vite preview` dist bundle verified (`200 OK`).

---

## 9. Production Deployment

See [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md) for full Render (Docker via [render.yaml](./render.yaml)) + Vercel ([frontend/vercel.json](./frontend/vercel.json)) + Neon PostgreSQL deployment instructions and post-deploy smoke verification.

---

## 10. Copyright & Third-Party Notices

Copyright © 2026 MineGuard Nexus. All rights reserved. No permission is granted to use, copy, modify or distribute this project without prior written authorization.

### Third-Party Components & Model Licensing
- Open-source runtime dependencies declared in `backend/requirements.txt`, `backend/requirements-prod.txt`, and `frontend/package.json` remain governed by their respective upstream licenses.
- AI model binary weights (`*.onnx`, `*.pt`, `*.pth`, `*.safetensors`) are excluded from this repository. Any optional third-party pretrained weights or optional packages (such as `VoxDroid/ppe-guard` `v2.0.1` `ppe-yolo26s.onnx` or Ultralytics YOLOv8 / `ultralytics`, whose trained weights are licensed under **GNU AGPL-3.0** unless covered by an Ultralytics Enterprise license) must be provisioned and operated in compliance with their upstream license terms (see [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md) and [backend/weights/README.md](./backend/weights/README.md)).


# MineGuard-Nexus
AI-Based Smart Governance and Compliance Monitoring System for Coal Mines

