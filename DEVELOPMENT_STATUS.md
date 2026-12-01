# MineGuard Nexus — Development Status & Completion Audit

**Last Updated:** 2026-12-01  
**Status:** **All 15 Implementation Phases Complete & Verified** (Modular Monolith: FastAPI + React/TypeScript + Neon PostgreSQL + Pretrained YOLOv8n ONNX; Cloud push ready via Render Blueprint + Vercel SPA)

---

## 1. Completed Modules

### Backend (`backend/app/`)
- **Core Configuration & Database** (`app/core/config.py`, `app/core/database.py`): Pydantic settings with `postgres://` and `postgresql://` -> `postgresql+psycopg://` normalization, SQLAlchemy 2.0 `DeclarativeBase`, pooling settings (`pool_pre_ping=True`, `pool_size`, `max_overflow`, `pool_recycle`).
- **Security & RBAC** (`app/core/security.py`, `app/core/rbac.py`, `app/api/deps.py`): Argon2id password hashing (`argon2-cffi`), password strength policy, JWT access + refresh tokens (`PyJWT`), sliding-window rate limiter for auth endpoints, 7 system roles (`super_admin`, `mine_manager`, `safety_officer`, `environmental_officer`, `compliance_officer`, `site_supervisor`, `worker`), and 35 granular permissions.
- **ORM Models & Schema Migration** (`app/models/*.py`, `migrations/versions/d6885df4ba5a_initial_schema.py`): 29 application tables across auth/RBAC, organization, incidents, AI detection events, environmental monitoring, compliance, inspections, corrective actions, attachments, notifications, audit logs, and system settings.
- **API Routers** (`app/api/routes/`):
  - `auth.py`: `/auth/register` (strictly `worker` role), `/auth/login`, `/auth/refresh` (rotation + revocation), `/auth/logout`, `/auth/me`, `/auth/public-mines`.
  - `dashboard.py`: `/dashboard/overview` (KPIs, 7-day trends, department metrics, environmental snapshot, priority alerts, Super Admin `mine_id` drill-down, `data_scope` separation, and explicit `data_breakdown` real-vs-demo telemetry).
  - `incidents.py`: `/incidents` list (search/mine/category/status/severity filters), create (13 mining categories + staged attachments), get/patch (granular edit vs investigate RBAC + closed immutability), assign (same-mine check), transition, with history timeline, attachments, and linked corrective actions.
  - `corrective_actions.py`: `/corrective-actions` list (search/mine/source/priority/status/overdue filters), create (same-mine dept/assignee/incident/compliance checks), progress, verify (**separation of duties enforced**: executor & evidence submitter blocked from self-verifying), escalate-overdue with audit logging.
  - `compliance.py`: `/compliance/requirements`, `/compliance/records` (with search/mine/status filters + linked corrective actions), evidence listing & submission with officer notifications, review with same-mine CA auto-creation.
  - `inspections.py`: `/inspections` schedule (with custom checklists + cross-mine checks), list (search/mine/category/status filters), checklist patch with remarks, findings with photo attachments & CA generation, and immutable completion with notifications.
  - `environmental.py`: `/environmental/sensors` (`GET/POST/PATCH`), `/readings` (with mine/parameter/sensor/alert filters), `/thresholds` (`GET/POST/PUT`, mine-specific override priority + dual min/max bounds), `/readings/ingest`, `/simulate-cycle` (explicitly marked `is_simulated=True` across all 13 mining parameters).
  - `ai_monitoring.py`: `/ai-monitoring/model-info`, `/events` (with search/mine/review/violation/confidence filters + linked incident metadata), `/events/{id}`, `/analyze` (image & video with confidence override + SHA-256 deduplication), `/events/{id}/review` (honest category inference + optional assignee + double-escalation prevention).
  - `workforce.py`: `/workforce` list (with `mine_id`/`department_id`/`shift`/`status`/`search` filters), create, and `PATCH /workforce/{worker_id}` with field-level privacy filtering by role and optional 1:1 portal `user_id` linking.
  - `notifications.py`, `notification_service.py` & `websocket/manager.py`: `/notifications` (unread/priority/event_type filters + total), `/notifications/{id}/read`, `/notifications/read-all`, strict mine-scoped recipient resolution, and authenticated WebSocket `/api/v1/ws/notifications` with handshake & `ping`/`pong` keepalive.
  - `reports.py`: `/reports/analytics`, `/reports/export/csv` (all 4 datasets with `Is Demo`/`Is Simulated` columns and CSV formula neutralization), `/reports/export/pdf` (`fpdf2` updated to `XPos`/`YPos` with zero deprecation warnings), all supporting `mine_id`, `date_from`, `date_to`, `data_scope`, and explicit `real_vs_demo` breakdown.
  - `audit.py`: `/audit/logs` (read-only immutable trail with `entity_type`, `action`, `search`, `mine_id`, `date_from`/`date_to` filters, actor mine metadata, and `available_entity_types`).
  - `admin.py`: `/admin/mines` (`GET/POST/PATCH`), `/departments` (`GET/POST/PATCH`), `/locations` (`GET/POST/PATCH`), `/roles`, `/assignable-users`, `/users` (`GET/POST/PATCH`), `/settings` (`GET/PUT`).
  - `files.py`: `/files/upload`, `/files/{id}/download`, `/files/ai-media/{folder}/{filename}` (local disk storage via `StorageService`).
- **CLI & Demo Seeding Safety** (`app/cli.py`, `app/core/seed.py`, `app/core/config.py`): `init-superadmin`, `seed-rbac` (production-safe), guarded `seed` (`DEMO_MODE=true` or `--confirm-demo-mode`, production-blocked unless `DEMO_MODE=true`), and `cleanup-demo` (`--dry-run` / `--yes`, FK-safe demo-only removal).

### Frontend (`frontend/src/`)
- **Entrypoints & Auth Shell**: `src/main.tsx`, `src/App.tsx`, `src/vite-env.d.ts`, `src/api/client.ts` (Axios + JWT refresh queue), `src/contexts/AuthContext.tsx`, `src/layouts/PortalLayout.tsx` (UX4G/GIGW 3.0-inspired navigation shell + WebSocket notification drawer).
- **Implemented & API-Wired Pages**:
  - `LoginPage.tsx` (`/auth/login`)
  - `RegisterPage.tsx` (`/auth/register`, `/auth/public-mines`)
  - `DashboardPage.tsx` (`/dashboard/overview`)
  - `IncidentsPage.tsx` (`/incidents`, `/files/upload`, `/files/{id}/download`, `/corrective-actions`, `/admin/mines`, `/admin/departments`, `/admin/locations`, `/admin/assignable-users`)
  - `AIMonitoringPage.tsx` (`/ai-monitoring/model-info`, `/ai-monitoring/events`, `/ai-monitoring/analyze`, `/ai-monitoring/events/{id}/review`, `/files/ai-media/*`)
  - `CorrectiveActionsPage.tsx` (`/corrective-actions`, `/files/upload`)
  - `CompliancePage.tsx` (`/compliance/requirements`, `/compliance/records`, `/files/upload`)
  - `InspectionsPage.tsx` (`/inspections`)
  - `EnvironmentalPage.tsx` (`/environmental/sensors`, `/readings`, `/thresholds`, `/simulate-cycle`, `/readings/ingest`)
  - `WorkforcePage.tsx` (`/workforce` create/edit/filter, `/admin/mines`, `/admin/departments`, `/admin/locations`, gated `/admin/users` linking)
  - `AdminPage.tsx` (6-tab Super Admin console: Mines, Departments, Locations/Zones, Users & Roles, RBAC Matrix, System Settings)
  - `AuditPage.tsx` (immutable read-only audit ledger with actor/action/entity/mine/date filters, pagination, and expandable JSON state diffs)
  - `ReportsPage.tsx` (`/reports/analytics`, all 4 CSV exports + Governance PDF via `getApiUrl()`, real-vs-demo data separation panel, 4 Recharts charts, mine/date/data-scope filters)

---

## 2. Incomplete Modules

- **Neon Operational Data Seeding**: Neon PostgreSQL schema (`d6885df4ba5a`), RBAC (`7` roles, `35` permissions), Super Admin account, browser login, 7-role RBAC audit, and guarded `DEMO-DHN-001` demo seeder + `cleanup-demo` tooling are complete; Neon operational database intentionally remains clean (`DEMO_MODE=false`) unless the administrator opts in.
- **Minor Backend Notes**:
  - `app/models/monitoring.py` is an unused/duplicate legacy file (`sensors`/`sensor_readings` with integer PKs) superseded by `app/models/environmental.py`. Its broken import (`from .base import Base`) was fixed to `from app.core.database import Base` so package imports succeed, while keeping the file intact.

---

## 3. Database Status

- **Provider & Connectivity**: **Connected to Neon PostgreSQL (`neondb`)** via SQLAlchemy (`postgresql+psycopg`, `psycopg` driver).
  - **PostgreSQL Version**: `PostgreSQL 18.7 (3190d2f) on aarch64-unknown-linux-gnu, compiled by gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0, 64-bit`.
  - **SSL Verification**: Active (`pgconn.ssl_in_use = True`, `sslmode=require`, `channel_binding=require`).
- **Alembic Configuration & Revision**:
  - Updated `backend/alembic.ini` to use `script_location = %(here)s/migrations` and `prepend_sys_path = %(here)s` so Alembic runs cleanly from the repository root.
  - Applied `alembic -c backend/alembic.ini upgrade head` against Neon (`PostgresqlImpl`) with exit code `0`.
  - **Current Alembic Revision**: `d6885df4ba5a` (`head`, `initial_schema`), confirmed via `alembic current` and `SELECT version_num FROM alembic_version`.
- **Tables Created in Neon (`30` total in `public` schema)**:
  - **29 application tables** (exact match against SQLAlchemy `app.models` with `0` missing tables, `0` unexpected tables, and `0` column mismatches): `ai_detection_events`, `alert_thresholds`, `attachments`, `audit_logs`, `compliance_evidence`, `compliance_records`, `compliance_requirements`, `corrective_action_evidence`, `corrective_actions`, `departments`, `environmental_readings`, `environmental_sensors`, `incident_assignments`, `incident_history`, `incidents`, `inspection_checklists`, `inspection_findings`, `inspections`, `mine_locations`, `mines`, `notifications`, `permissions`, `refresh_tokens`, `role_permissions`, `roles`, `system_settings`, `user_roles`, `users`, `workers`.
  - **1 Alembic tracking table**: `alembic_version`.
- **Transactional Read/Write Verification**: Passed — executed a read, temporary insert, and read-back on `system_settings` inside a transaction and rolled back (`0` rows persisted).
- **Local SQLite Preservation**: Confirmed untouched — `backend/mineguard_dev.db` SHA-256 hash remained identical before and after migration (`C58274683958B75E543FA63217620AC3740C459CDCDE26F849C08F7806079F3C`).

---

## 4. Backend Status

- **Python Virtual Environment**: `backend/.venv` (Python 3.13.15) has all dependencies from `requirements.txt` satisfied (`fastapi`, `uvicorn`, `sqlalchemy`, `alembic`, `psycopg[binary]`, `argon2-cffi`, `PyJWT`, `fpdf2`, `opencv-python-headless`, `ultralytics`, `pytest`, `httpx`).
- **Import Health**: All 49 Python modules under `backend/app` import cleanly (`0` failures) after fixing `app/models/monitoring.py`.
- **CLI Hardening (`app/cli.py`)**: Removed plaintext `--password` CLI flag (with `allow_abbrev=False`), enforced Pydantic `EmailStr` validation & lowercase normalization prior to DB access, and added pre-insert `employee_code` uniqueness validation. Super Admin initialized on Neon (`active`, `super_admin`, Argon2id `$argon2id$` hash) and verified via API and browser login.
- **7-Role RBAC & Security Audit Fixes Applied**:
  - `files.py`: Added `ai_monitoring:view` + mine scoping to `GET /files/ai-media/{folder}/{filename}` and entity-permission + mine scoping to `GET /files/{attachment_id}/download` (closed IDOR / unauthorized media download).
  - `incidents.py`: Added `incidents:view` dependency and `incidents:assign` guard for transitions to `assigned` (closed `worker` transition bypass); fixed `site_supervisor` scope check when `mine_id is None`.
  - `admin.py`: Closed `?mine_id=<other>` cross-mine bypass on `GET /admin/departments` and `GET /admin/locations`; restricted `GET /admin/assignable-users` to roles with assignment/management permissions (blocking `worker` and `site_supervisor`); blocked empty `role_codes=[]` and Super Admin self-lockout on `PATCH /admin/users/{user_id}`.
  - `ai_monitoring.py`, `corrective_actions.py`, `compliance.py`, `inspections.py`, `environmental.py`: Enforced mine scoping (`mine_id == ctx.user.mine_id`) across write, review, verify, evidence, checklist, threshold, and ingest endpoints for non-Super-Admin roles.
  - `audit.py` & `dashboard.py`: Scoped `AuditLog` queries by actor `mine_id` for non-Super-Admin roles and gated `environmental_snapshot` behind `environmental:view` (preventing `compliance_officer` telemetry exposure).
- **Phase 1 — Operational Configuration Backend (`admin.py`, `workforce.py`, `auth.py`, `schemas/org.py`)**:
  - Added `PATCH /admin/mines/{mine_id}`, `PATCH /admin/departments/{department_id}`, `PATCH /admin/locations/{location_id}`, and `PATCH /workforce/{worker_id}` with full audit logging (`mine_updated`, `department_updated`, `location_updated`, `worker_updated`).
  - Added strict FK existence, cross-mine consistency (`department.mine_id == mine_id`, `location.mine_id == mine_id`), and `409 Conflict` duplicate checks on mine codes, per-mine department/location codes, `employee_code`, and 1:1 `workers.user_id` links.
  - Enforced required `mine_id` and matching `department_id` for all non-`super_admin` operational user accounts while keeping `User` login accounts and `Worker` profiles cleanly separated (optional `user_id` link on `Worker`).
  - Added `mine_id`, `department_id`, `shift`, and `status` filters on `GET /workforce` (with cross-mine `403` enforcement) and cross-mine department validation on `POST /auth/register`.
- **Phase 3 — Incident Management (`incidents.py`, `files.py`, `corrective_actions.py`, `schemas/operations.py`, `IncidentsPage.tsx`)**:
  - Expanded incident categories to 13 coal-mining categories (`ppe_violation`, `unsafe_working_conditions`, `equipment_failure`, `fire_hazard`, `gas_exposure`, `roof_fall_risk`, `electrical_hazard`, `worker_injury`, `unauthorized_access`, `equipment_hazard`, `environmental_violation`, `worker_reported`, `other`) and expanded notifications (`environmental_officer` notified for `gas_exposure` & `environmental_violation`).
  - Added batch-loaded `attachments` and `linked_corrective_actions` to `IncidentOut`, pre-create attachment staging (`attachment_ids`), direct incident evidence upload with mine/role/closed guards + `evidence_attached` history tracking in `files.py`, and cross-mine validation on incident departments, locations, assignees, and linked corrective actions.
  - Refined `PATCH /incidents/{incident_id}` so `incidents:investigate` roles (e.g., `environmental_officer`) can save investigation notes without requiring `incidents:edit`, and enforced immutability on `closed` incidents.
  - Upgraded `IncidentsPage.tsx` with KPI summary cards, cascading mine/department/location creation + file attachments, authenticated blob download, investigation notes & resolution editor, inline "+ Create CA" panel, permission+state-filtered transitions, category/mine filters, and pagination.
- **Phase 4 — AI PPE & Safety Monitoring (`detector.py`, `ai_monitoring.py`, `config.py`, `schemas/operations.py`, `AIMonitoringPage.tsx`)**:
  - Upgraded `SafetyVisionDetector._infer_bgr_onnx()` to support custom ONNX PPE classes via `AI_PPE_CLASSES` or sidecar `.classes.txt`/`.classes.json` when `AI_PPE_MODEL_PATH` is configured, plus per-request confidence threshold filtering (`0.10`–`0.95`) and color-coded bounding boxes.
  - Removed hardcoded `category="ppe_violation"` on AI incident escalation; added truthful `infer_incident_category_from_detections()` (`fire_hazard`, `ppe_violation`, `equipment_hazard`, `unsafe_working_conditions`), officer category/severity/title/assignee overrides on review, and double-escalation protection.
  - Added deterministic SHA-256 upload deduplication (`AI_DEDUP_WINDOW_SECONDS`), `GET /ai-monitoring/events/{id}`, event search/mine/review/violation/confidence filters, cross-mine `location_id` validation, and linked incident metadata (`linked_incident_id`, `linked_incident_number`, `linked_incident_status`, `linked_assignee_name`).
  - Upgraded `AIMonitoringPage.tsx` with KPI cards, annotated/original evidence toggle, confidence cutoff control, dedup feedback, filter bar, linked incident cards, and full escalation controls.
- **Phase 5 — Environmental Monitoring (`environmental.py`, `schemas/operations.py`, `EnvironmentalPage.tsx`)**:
  - Expanded supported parameters to `pm2_5`, `pm10`, `co`, `carbon_monoxide`, `co2`, `methane`, `oxygen`, `temperature`, `humidity`, `noise`, `water_quality`, `dust`, and `air_quality`.
  - Added `POST /environmental/sensors`, `PATCH /environmental/sensors/{sensor_id}`, and `POST /environmental/thresholds` with cross-mine `403`, location consistency `400`, duplicate `409`, bound-sanity validation, and global-vs-mine-specific override priority in `_evaluate_alert_level()`.
  - Upgraded `EnvironmentalPage.tsx` with KPI summary strip, sensor registration panel, threshold create & edit (`PUT /environmental/thresholds/{id}`) workflows, Recharts threshold `ReferenceLine` overlays, `SIMULATED` vs `Field / IoT` badges, and inline **"Assign Remediation CA"** escalation on warning/critical sensors.
- **Phase 6 — Compliance & Inspections (`compliance.py`, `inspections.py`, `schemas/operations.py`, `CompliancePage.tsx`, `InspectionsPage.tsx`)**:
  - Hardened `compliance.py` & `inspections.py` with cross-mine department/location/officer/inspector/assignee checks, search/mine/category/status query filters, batch-loaded `linked_corrective_actions` on compliance records, `photo_filename` & linked CA metadata on inspection findings, notifications on evidence submission & inspection completion, and completed-inspection immutability (`400`).
  - Upgraded `CompliancePage.tsx` with KPI summary strip, separate requirement catalog & mine-assignment forms, full submitted evidence repository (`GET /compliance/records/{id}/evidence`) with authenticated blob downloads, linked CA display, and review date/expiry/CA assignee controls.
  - Upgraded `InspectionsPage.tsx` with KPI summary strip, cascading mine/department/location scheduling + custom checklist builder, Pass/Fail/N/A checklist remarks, photo-backed violation findings with inline CA generation, and summary notes on finalization.
- **Phase 7 — Corrective Action Management (`corrective_actions.py`, `schemas/operations.py`, `CorrectiveActionsPage.tsx`)**:
  - Enforced strict **separation of duties** (`403 Forbidden`) in `POST /corrective-actions/{action_id}/verify` blocking both the assigned executor (`assigned_to`) and any evidence submitter (`evidence_items[].submitted_by`) from self-verifying the same action, and required `evidence_submitted` prior to approval/closure.
  - Added search/mine/source/priority/status/overdue query filters, `incident_number` & `verifier_name` serialization, same-mine department & compliance record validation, and audit logging on overdue escalations.
  - Upgraded `CorrectiveActionsPage.tsx` with KPI summary strip, multi-facet filters & pagination, authenticated blob downloads for evidence files, separation-of-duties notice banner in verification panel, and explicit escalation result feedback.
- **Phase 8 — Notifications & Real-Time Updates (`notifications.py`, `notification_service.py`, `client.ts`, `PortalLayout.tsx`, `AIMonitoringPage.tsx`)**:
  - Fixed `find_users_by_roles_and_mine()` so unscoped non-`super_admin` operational accounts never receive another mine's operational alerts.
  - Added `priority` & `event_type` filters + `total` count on `GET /notifications` and added connected handshake + `ping`/`pong` keepalive handling on `/ws/notifications`.
  - Added `getApiUrl()` and `getWebSocketUrl()` in `client.ts` (ready for split Vercel + Render deployment) and upgraded `PortalLayout.tsx` with exponential WebSocket reconnect backoff, live status badge (`Live`/`Sync`), notification deduplication, All/Unread/Priority filters, click-to-navigate + auto-mark-read, Escape/outside-click dismissal, and live React Query cache invalidation.
- **Phase 9 — Audit & Analytics (`audit.py`, `reports.py`, `dashboard.py`, `AuditPage.tsx`, `ReportsPage.tsx`, `DashboardPage.tsx`, `App.tsx`)**:
  - Upgraded `GET /audit/logs` with `search`, `mine_id` (with cross-mine `403`), `date_from`/`date_to` validation, actor mine metadata (`actor_mine_id`, `actor_mine_name`), and `available_entity_types` while maintaining strict append-only immutability.
  - Built full `AuditPage.tsx` (KPI summary strip, multi-facet filters, paginated audit ledger, expandable JSON Previous/New/Metadata state diff panels) and wired `/audit` in `App.tsx` (removing the final `PendingModuleNotice` placeholder).
  - Upgraded `GET /reports/analytics`, `GET /reports/export/csv`, `GET /reports/export/pdf`, and `GET /dashboard/overview` with `mine_id` drill-down (cross-mine `403`), `date_from`/`date_to`, `data_scope` (`all`/`operational`/`demo`), explicit `real_vs_demo` / `data_breakdown` transparency, `Is Demo`/`Is Simulated` CSV columns with formula-injection protection, and migrated `fpdf2` to `XPos`/`YPos` (eliminating all 47 `ln=True` deprecation warnings).
  - Upgraded `ReportsPage.tsx` (all 4 CSV downloads + Governance PDF via `getApiUrl()`, real-vs-demo separation panel, KPI cards, 4 Recharts charts, Inspections & Environmental summaries) and `DashboardPage.tsx` (Super Admin mine filter, dataset scope selector, demo-data transparency banner, and `DEMO` incident pills).
- **Phases 10 & 11 — Realistic Simulated Demo Data & Demo Data Safety (`config.py`, `main.py`, `seed.py`, `cli.py`, `AdminPage.tsx`, `EnvironmentalPage.tsx`, `AIMonitoringPage.tsx`, `PortalLayout.tsx`)**:
  - Added `DEMO_MODE: bool = False` in `config.py` (exposed as `demo_mode` on `GET /health`); demo seeding is never automatic on startup, blocked when `DEMO_MODE=false` without explicit opt-in, and strictly blocked in `ENVIRONMENT=production` unless `DEMO_MODE=true`.
  - Overhauled `seed_demo_data()` for **100% idempotency** (fixing the previous `already_seeded` bug) and built the cohesive **`DEMO-DHN-001` ("Dhanbad Demonstration Coal Mine [DEMO]")** dataset: 5 departments, 6 locations, 10 mine-scoped regulatory thresholds (never polluting global thresholds), 10 simulated sensors with 120 time-series readings, 6 `DEMO-*` compliance requirements, 6 operational demo role accounts (`@demo.mineguard.example.com`, RFC-2606 valid for `EmailStr` login; plus opt-in `--include-demo-superadmin` without touching the real Super Admin), 10 realistic workers, 24 incidents across all lifecycle stages, 16 clearly labelled demo AI events, 15 corrective actions obeying separation of duties, 6 compliance records, 6 inspections, and 6 notifications.
  - Added production-safe `seed-rbac` CLI command and FK-safe `cleanup-demo` (`--dry-run` / `--yes`) that removes ONLY demo-flagged records and unreferenced demo users while preserving 100% of real operational records, global thresholds, audit logs, and real Super Admin credentials.
  - Completed permanent UI `DEMO` badge coverage across `AdminPage.tsx`, `EnvironmentalPage.tsx`, `AIMonitoringPage.tsx`, and top-bar `Demo Account` pill in `PortalLayout.tsx`.
- **Phase 12 — Testing & Security Hardening (`main.py`, `auth.py`, `deps.py`, `files.py`, `storage_service.py`, `frontend/eslint.config.js`)**:
  - Added HTTP security headers middleware (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Cache-Control: no-store` on `/auth/*`, and `Strict-Transport-Security` in production); fixed `http_exception_handler` so `WWW-Authenticate` and `Retry-After` headers are preserved; tightened CORS `allow_headers` and added `expose_headers=["Content-Disposition"]` for cross-origin CSV/PDF downloads; disabled `/docs` & `/redoc` when `ENVIRONMENT=production`.
  - Added refresh token reuse/replay detection in `POST /auth/refresh` (revoking all active user sessions and logging `refresh_token_reuse_detected`), added `rate_limit_auth` to `/auth/refresh`, updated `rate_limit_auth` to key on `get_client_ip(request)` (`X-Forwarded-For` aware) with bounded bucket cleanup and `Retry-After`.
  - Fixed sibling-directory prefix path traversal bypass in `StorageService` using `Path.is_relative_to()`, added magic-byte signature validation for JPEG/PNG/WebP/PDF/MP4/WebM/Office/Text uploads, and restricted `POST /files/upload` `entity_type` to an explicit allowlist.
  - Created `frontend/eslint.config.js` (ESLint v9 flat config) and resolved all 12 warnings (`useMemo` dependency stability across 7 pages), bringing `npm.cmd run lint` to **0 errors, 0 warnings**.
- **Phase 13 — Production Readiness (`backend/Dockerfile`, `backend/start.sh`, `backend/.dockerignore`, `backend/requirements-prod.txt`, `render.yaml`, `frontend/vercel.json`, `backend/.env.example`, `frontend/.env.example`, `ErrorBoundary.tsx`, `vite.config.ts`)**:
  - Created lean, non-root `backend/Dockerfile` (`python:3.12-slim` + `requirements-prod.txt` running OpenCV DNN YOLOv8n ONNX without heavy PyTorch wheels + `/health` `HEALTHCHECK`), hardened `backend/.dockerignore`, and `backend/start.sh` (`--proxy-headers`, optional `RUN_MIGRATIONS_ON_STARTUP`, never auto-seeding demo data).
  - Created Render Blueprint (`render.yaml`, enforcing `ENVIRONMENT=production`, `DEMO_MODE=false`, `ENABLE_API_DOCS=false`) and Vercel SPA config (`frontend/vercel.json`, SPA rewrites + security headers + immutable asset caching), plus complete zero-secret `backend/.env.example` & `frontend/.env.example` templates and updated `.gitignore`.
  - Added React `ErrorBoundary.tsx` wrapping `<App />` in `main.tsx` and Rollup vendor `manualChunks` splitting in `vite.config.ts`.
- **Phase 14 — Deployment Preparation & Smoke Verification (`backend/scripts/smoke_test_deploy.py`, `DEPLOYMENT_GUIDE.md`)**:
  - Created reusable live deployment smoke-test script (`backend/scripts/smoke_test_deploy.py`) validating `/health`, Neon PostgreSQL connectivity, HTTP security headers, CORS `Access-Control-Allow-Origin` & `Content-Disposition` exposure, unauthenticated `401` boundaries, frontend SPA routes, and optional env-var-driven authenticated Super Admin session lifecycle checks.
  - Verified **12/12 live smoke checks PASS** against live Neon-backed FastAPI (`127.0.0.1:8000`) + frontend (`127.0.0.1:5173`), and verified compiled `frontend/dist` SPA delivery via `vite preview` (`200 OK` on `/`, `/login`, `/audit`).
  - Wrote end-to-end [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md) for GitHub push → Render Docker Blueprint → Vercel SPA → Neon PostgreSQL. *(Note: local machine does not have `.git`, `docker`, `render`, or `vercel` CLI configured yet, so live cloud push awaits user GitHub/Render/Vercel account authorization.)*
- **Phase 15 — Final Documentation (`README.md`, `DEPLOYMENT_GUIDE.md`, `DEVELOPMENT_STATUS.md`)**:
  - Authored comprehensive [README.md](./README.md) covering architecture, 7-role RBAC & security safeguards, complete module inventory, local setup, Neon migrations, Super Admin CLI, guarded `DEMO_MODE` seeding & `cleanup-demo`, honest COCO vs. PPE AI and simulated telemetry disclosures, API overview, testing report, and production deployment handoff.
  - Confirmed local development SQLite file (`backend/mineguard_dev.db`) remained byte-for-byte untouched across all 15 phases (SHA-256 `C58274683958B75E543FA63217620AC3740C459CDCDE26F849C08F7806079F3C`).
- **Automated Test Suite (`backend/tests/`)**: 13 test modules (`47/47 passed` in isolated DB, `0` `fpdf2` warnings) plus live transactional 7-role RBAC matrix verification on Neon PostgreSQL (`91/91` checks passed, rolled back with `0` persistent rows).

---

## 5. Frontend Status

- **Fixes Applied During Audit**:
  - Created missing `frontend/src/main.tsx` and `frontend/src/App.tsx` wiring `QueryClientProvider`, `AuthProvider`, `PortalLayout`, `LoginPage`, `RegisterPage`, and all 9 operational pages.
  - Created `frontend/src/vite-env.d.ts` for Vite `import.meta.env` types.
  - Updated `frontend/vite.config.ts` to remove `@types/node` dependency (`alias: { '@': '/src' }`) and enable `ws: true` on the `/api` proxy so `/api/v1/ws/notifications` upgrades properly in development.
  - Replaced native Rollup with official WebAssembly Rollup (`"rollup": "npm:@rollup/wasm-node@^4.43.0"` + `"overrides": { "rollup": "$rollup" }`) in `frontend/package.json` to resolve the Windows Application Control block on `rollup.win32-x64-msvc.node` without untrusted binaries or policy changes (`0` npm vulnerabilities).
  - Wrapped `.gov-card`, `.gov-btn-*`, `.gov-input`, and `.gov-label` inside `@layer components` in `frontend/src/index.css` so Tailwind utilities (`bg-navy-900`, `pl-9`) override component defaults cleanly.
  - Aligned `IncidentsPage.tsx` status-transition options with exact backend transition permissions and gated `DashboardPage.tsx` Environmental Console link by `environmental:view`.
  - Removed unused `React` default imports in 7 page files (`AIMonitoringPage.tsx`, `CompliancePage.tsx`, `CorrectiveActionsPage.tsx`, `EnvironmentalPage.tsx`, `IncidentsPage.tsx`, `InspectionsPage.tsx`, `WorkforcePage.tsx`).
- **Phase 2 — Admin & Workforce Frontend (`AdminPage.tsx`, `WorkforcePage.tsx`, `StatusBadge.tsx`, `types/index.ts`, `App.tsx`)**:
  - Built full 6-tab Super Admin console in `AdminPage.tsx` wired to `/admin/mines`, `/admin/departments`, `/admin/locations`, `/admin/users`, `/admin/roles`, and `/admin/settings` (create, edit, activate/deactivate, cascading mine -> department -> location selection, multi-role assignment, operational mine+department enforcement, JSON setting editor, and RBAC matrix reference); replaced `/admin` placeholder in `App.tsx`.
  - Upgraded `WorkforcePage.tsx` with KPI summary strip, multi-facet filtering (search, mine, cascading department, shift, status), full worker registration and inline edit panels (`POST /workforce`, `PATCH /workforce/{id}`), safety training expiry indicators, medical fitness badges (`fit`, `restricted`, `pending`, `unfit`), role-aware privacy banners, and permission-gated optional 1:1 portal account linking (`admin:users`).
  - Enhanced `PATCH /workforce/{id}`, `PATCH /admin/locations/{id}`, and `PATCH /admin/users/{id}` with Pydantic `model_fields_set` handling so explicit `null` payloads cleanly clear optional links/zones, plus defensive mine-scope checks in `workforce.py`.
- **TypeScript & Production Build**: `npm.cmd run build` (`tsc -b && vite build`) passes cleanly (`0` errors, built in `6.00s`).
- **Dev Server & Browser Verification**: Vite dev server (`http://127.0.0.1:5173`), `/api` proxy to FastAPI (`http://127.0.0.1:8000`), CORS preflight, and Super Admin browser login all verified.

---

## 6. AI Status

- **Active Weights**: `backend/weights/yolov8n.onnx` (12,836,352 bytes), loaded via OpenCV DNN (`cv2.dnn.readNetFromONNX`). `AI_PPE_MODEL_PATH` is unset (`ppe_model_configured: False`).
- **Inference Verification**: Tested `SafetyVisionDetector.analyze_image()` on `backend/storage/test_bus.jpg`. Inference succeeded and detected 5 objects across COCO monitored classes: 4 `person` detections (confidence `0.8902`, `0.8833`, `0.8784`, `0.4363`) and 1 `bus` detection (`0.8434`), and wrote an annotated preview image under `backend/storage/ai_annotated/`.
- **COCO vs PPE Distinction**: The active `yolov8n.onnx` model is **general COCO object detection** restricted to `person`, `bicycle`, `car`, `motorcycle`, `bus`, `train`, and `truck`. It **does NOT detect safety helmets, high-visibility vests, fire, or smoke**. Both `/ai-monitoring/model-info` and `AIMonitoringPage.tsx` accurately disclose this limitation and enforce human-in-the-loop officer review.

---

## 7. Test Results

| Check | Result | Notes |
| --- | --- | --- |
| Backend recursive Python import check (49 modules) | **PASS** | `49/49` imported after fixing `app/models/monitoring.py` |
| Alembic PostgreSQL DDL generation (`upgrade head --sql`) | **PASS** | Exited `0` from repo root after `alembic.ini` fix; 30 tables (`29` app + `alembic_version`) |
| Live Neon PostgreSQL connectivity & SSL verification | **PASS** | Connected to `neondb` (PostgreSQL 18.7), `pgconn.ssl_in_use = True` (`sslmode=require`, `channel_binding=require`) |
| Live Neon `alembic upgrade head` & schema check | **PASS** | Revision `d6885df4ba5a (head)`; 29 app tables + `alembic_version` (`0` missing/unexpected/column mismatches) |
| Neon transactional read/write test (with rollback) | **PASS** | Read, temp insert, read-back, and rollback cleanup verified (`0` rows persisted); SQLite hash unchanged |
| FastAPI `uvicorn` startup & `GET /health` (Neon) | **PASS** | HTTP 200 (`status: ok`, `database_connected: true`, `database_mode: postgresql`) |
| Super Admin CLI & Neon auth verification | **PASS** | `active` + `super_admin` + Argon2id hash verified; JWT + `/admin/*` + browser login verified |
| Backend CLI, 7-Role RBAC & Phases 1–13 (`pytest tests/`) | **PASS** | `47/47` passed (`0` `fpdf2` warnings; includes Docker, Render, Vercel & `.env.example` production readiness checks) |
| Live Neon 7-Role RBAC matrix (transactional rollback) | **PASS** | `91/91` role-endpoint checks passed on Neon (`0` persistent rows; Super Admin untouched) |
| YOLOv8n ONNX inference (`test_bus.jpg`) | **PASS** | Real OpenCV DNN inference detected 4 `person` + 1 `bus`, dedup & confidence cutoff verified |
| Frontend production build (`tsc -b && vite build`) | **PASS** | `0` errors; Rollup vendor chunk splitting active (all chunks <= 324 kB, zero warnings) + `ErrorBoundary` wired |
| Live deployment smoke test (`smoke_test_deploy.py`) | **PASS** | `12/12` checks passed against live Neon-connected FastAPI + frontend; `vite preview` dist SPA verified (`200 OK`) |
| Frontend dev server, Vite proxy, CORS & Login page | **PASS** | HTTP 200 on `/login`, `0` console/network errors, CORS & `/api` proxy verified |
| Frontend ESLint (`npm.cmd run lint`) | **PASS** | `eslint.config.js` configured (ESLint 9 flat config); **0 errors, 0 warnings** |

---

## 8. Post-Handoff Operator Actions (Cloud Deployment)

All 15 engineering phases are complete and verified locally against live Neon PostgreSQL. To publish to public cloud URLs:
1. Initialize Git and push to a private GitHub repository (confirming `.env` and `*.db` are ignored).
2. Connect the repository to **Render** (`render.yaml` Docker Blueprint) and **Vercel** (`frontend/` root with `vercel.json` and `VITE_API_BASE_URL`), following [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md).
3. Run `backend/scripts/smoke_test_deploy.py --backend <render-url> --frontend <vercel-url>` to confirm live cloud health, Neon connectivity, security headers, CORS, RBAC, and SPA routing.
