# MineGuard Nexus — Demonstration Environment Operations Guide

This guide documents safe, repeatable procedures for provisioning, verifying, rotating credentials for, disabling, and cleaning up the **MineGuard Nexus** 3-mine, 7-role demonstration environment across local development and **Neon PostgreSQL / Render / Vercel** deployments.

> **Security First:**
> - Demonstration seeding **never** runs automatically on application startup or inside Alembic migrations.
> - In production (`ENVIRONMENT=production`), demo seeding is blocked unless `ENABLE_DEMO_SEED=true` is explicitly set during the CLI command.
> - Unique cryptographically random Argon2id passwords are generated per demo role via Python's `secrets` module — **never** hardcoded in source code and **never** exposed through any public API.
> - Real operational mines, operational records, global thresholds, and real Super Administrator accounts are **never** overwritten or deleted by demo commands.

---

## 1. Demonstration Organizational Scope

Seeding creates a realistic simulated coal-mining governance dataset flagged with `is_demo=True` / `is_simulated=True` and explicit `DEMO` identifiers:

| Entity | Count | Details |
| --- | --- | --- |
| Mines | 3 | `DEMO-DHN-001` (Dhanbad Central Coal Mine), `DEMO-BKR-002` (Bokaro Open Cast Mine), `DEMO-JHR-003` (Jharia Underground Mine) |
| Departments | 21 | 7 per mine (`OPS`, `SAF`, `ENV`, `CMP`, `MNT`, `HR`, `EMG`) |
| Operational Locations | 18 | 6 zones per mine (underground seams, opencast benches, conveyors, loading, processing, ventilation, maintenance, storage, assembly) |
| Demonstration Accounts | 7 | One account per RBAC role under `@mineguard.demo` |
| Workforce Profiles | 18 | Linked profile for `worker@mineguard.demo` plus 17 field personnel across all 3 mines |
| Environmental Sensors & Readings | 15 / 180 | 13 online + 2 offline sensors, 33 mine-scoped thresholds, normal/warning/critical time-series breaches |
| Simulated AI Safety Alerts | 26 | `source_type="demo_simulation"` clearly distinguished from uploaded media analysis |
| Safety Incidents & Worker Hazards | 32 | 16 worker-submitted hazard reports + 16 AI, environmental, safety, and cross-mine incidents across all 8 lifecycle stages |
| Compliance Requirements & Records | 21 / 25 | Simulated DGMS / CMR 2017 / Mines Act / MoEFCC / CPCB filings (`compliant`, `pending_evidence`, `under_review`, `non_compliant`, `expired`) |
| Inspections & Findings | 16 / 22 | Scheduled, in-progress, and completed audits with checklists and linked corrective actions |
| Corrective Actions | 24 | Assigned to supervisor, worker, and officers with separation of duties (`verified_by != assigned_to`) |
| Notifications & Audit Logs | 42 / 56 | Role-targeted notifications (6 per role) and chronological immutable audit history |

### Seven Demonstration Accounts

| Role Code | Role Name | Email | Operational Scope |
| --- | --- | --- | --- |
| `super_admin` | Super Administrator | `admin@mineguard.demo` | All 3 mines, users, roles, audit trail, settings |
| `mine_manager` | Mine Manager | `manager@mineguard.demo` | `DEMO-DHN-001` — Mine governance & approvals |
| `safety_officer` | Safety Officer | `safety@mineguard.demo` | `DEMO-DHN-001` — AI alerts, incidents, safety inspections |
| `environmental_officer` | Environmental Officer | `environment@mineguard.demo` | `DEMO-DHN-001` — Gas/dust telemetry, thresholds, env alerts |
| `compliance_officer` | Compliance Officer | `compliance@mineguard.demo` | `DEMO-DHN-001` — Statutory registers, inspections, CAs |
| `site_supervisor` | Site Supervisor | `supervisor@mineguard.demo` | `DEMO-DHN-001` (`DHN-UG-S3`) — Field tasks, hazard triage, assigned inspections |
| `worker` | Mine Worker | `worker@mineguard.demo` | `DEMO-DHN-001` (`DHN-UG-S3`) — Personal profile, hazard reporting, personal tasks |

---

## 2. Synchronize RBAC & Verify Migrations First

Before seeding a target database (local dev or Neon PostgreSQL), verify schema parity and synchronize the 7 roles and 35 permissions:

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m app.cli seed-rbac
```

> `seed-rbac` is always safe in production and creates zero mines or user accounts.

---

## 3. Idempotent Demonstration Seeding (Development or Controlled Production)

Never place generated credential files inside the Git repository. Write them to an outside protected local folder (or password manager) and delete the file after secure handover.

### Option A: Auto-generate 7 unique strong Argon2id passwords (Recommended)

```powershell
cd backend
$env:ENABLE_DEMO_SEED = "true"
.\.venv\Scripts\python.exe -m app.cli seed-demo `
  --demo-users `
  --generate-passwords `
  --credentials-out "$env:USERPROFILE\mineguard_demo_credentials.txt"
Remove-Item Env:ENABLE_DEMO_SEED
```

### Option B: Supply per-role passwords via environment variables

Set all 7 environment variables in your current shell session (do not save in `.env` or Git):
- `MINEGUARD_DEMO_PW_ADMIN`
- `MINEGUARD_DEMO_PW_MANAGER`
- `MINEGUARD_DEMO_PW_SAFETY`
- `MINEGUARD_DEMO_PW_ENVIRONMENT`
- `MINEGUARD_DEMO_PW_COMPLIANCE`
- `MINEGUARD_DEMO_PW_SUPERVISOR`
- `MINEGUARD_DEMO_PW_WORKER`

Then run:

```powershell
cd backend
$env:ENABLE_DEMO_SEED = "true"
.\.venv\Scripts\python.exe -m app.cli seed-demo --demo-users
Remove-Item Env:ENABLE_DEMO_SEED
```

### Verify Seeded Dataset Integrity

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli verify-demo
```

Expected exit code: `0`, with `"verified": true`, `"deficits": {}`, and all 7 accounts listed as `"present": true` and `"status": "active"`.

---

## 4. Controlled "Try Demo Account" Login Panel (6 Non-Privileged Roles)

The `/login` page queries `GET /api/v1/auth/demo-config` and authenticates one-click role logins through `POST /api/v1/auth/demo-login`:

- **Default Production Setting (`ENABLE_DEMO_LOGIN_PANEL=false`):** `GET /api/v1/auth/demo-config` returns `{"enabled": false, "label": null, "notice": null, "accounts": []}` and `POST /api/v1/auth/demo-login` returns `403 Forbidden`. No demonstration panel appears on `/login`.
- **Demonstration Setting (`ENABLE_DEMO_LOGIN_PANEL=true` on Render):** Displays the mandatory `DEMO ENVIRONMENT` notice and 6 role cards (**Mine Manager**, **Safety Officer**, **Environmental Officer**, **Compliance Officer**, **Site Supervisor**, **Worker**).
  - Clicking **Login as [Role]** authenticates via `POST /api/v1/auth/demo-login`, issuing standard JWT access & refresh tokens with full RBAC, strict demo-mine isolation, and `demo_user_login` audit logging.
  - **Super Administrator (`admin@mineguard.demo`) is strictly excluded** from both `demo-config` and `demo-login` (`403 Forbidden`) and remains private via standard email/password login.
  - No passwords, hashes, or secrets are ever exposed in frontend code, public APIs, or logs.
  - Revert `ENABLE_DEMO_LOGIN_PANEL=false` on Render once live demonstrations conclude.

---

## 5. Password Rotation, Disabling & Safe Cleanup

### Rotate All 7 Demo Passwords (Revokes Active Demo Refresh Tokens)

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli rotate-demo-passwords `
  --credentials-out "$env:USERPROFILE\mineguard_demo_credentials_rotated.txt"
```

### Temporarily Disable / Re-enable Demo Accounts (Preserves Audit History & Real Accounts)

```powershell
# Disable all @mineguard.demo accounts & revoke their sessions
.\.venv\Scripts\python.exe -m app.cli disable-demo-users

# Re-enable when preparing for the next demonstration
.\.venv\Scripts\python.exe -m app.cli enable-demo-users
```

### Safely Remove All Demonstration Data (Preserves Real Mines, Records & Real Super Admin)

Always preview with `--dry-run` first:

```powershell
.\.venv\Scripts\python.exe -m app.cli cleanup-demo --dry-run
.\.venv\Scripts\python.exe -m app.cli cleanup-demo --yes
```

---

## 6. Guided End-to-End Live Demonstration Script (Workflows A–D)

1. **Workflow A — AI Safety Violation:**
   - Sign in as **Safety Officer** (`safety@mineguard.demo`) → open **AI Safety Vision** → confirm a pending simulated alert → escalate to Incident assigned to **Site Supervisor**.
   - Create a linked Corrective Action assigned to `supervisor@mineguard.demo`.
   - Sign in as **Site Supervisor** (`supervisor@mineguard.demo`) → open **Corrective Actions** → attach completion evidence & submit (`evidence_submitted`).
   - Sign in as **Safety Officer** → independently verify & close the CA, mark Incident `resolved`.
   - Sign in as **Mine Manager** (`manager@mineguard.demo`) → close Incident & review **Immutable Audit Trail**.
2. **Workflow B — Worker Hazard Report:**
   - Sign in as **Mine Worker** (`worker@mineguard.demo`) → click **Report Hazard / Unsafe Condition** → submit a high/critical roof or conveyor hazard.
   - Sign in as **Site Supervisor** → check Notification Bell → transition hazard `reported → under_review`.
   - Sign in as **Safety Officer** → investigate, assign remediation CA → verify & resolve; verify **Mine Worker** sees updated status and notifications.
3. **Workflow C — Environmental Violation:**
   - Sign in as **Environmental Officer** (`environment@mineguard.demo`) → open **Environmental Sensors** → click **Simulate Breach** (or ingest a critical CH4 reading) → click **Acknowledge Alert**, **Create Env Incident**, and **Assign Remediation CA**.
   - Complete remediation as **Site Supervisor**, verify as **Environmental Officer**, and review audit logs as **Mine Manager** / **Compliance Officer**.
4. **Workflow D — Compliance Inspection:**
   - Sign in as **Compliance Officer** (`compliance@mineguard.demo`) → open **Inspections** → schedule a statutory inspection assigned to **Site Supervisor**.
   - Sign in as **Site Supervisor** → update checklist items, log a finding, and complete the inspection.
   - Sign in as **Compliance Officer** → assign Corrective Action → after Supervisor submits evidence, independently verify CA & update the statutory requirement to `compliant` under **Statutory Compliance**.
5. **Platform Governance & Isolation Check:**
   - Sign in as **Super Administrator** (`admin@mineguard.demo`) → inspect all 3 mines side-by-side on the Platform Command Dashboard, drill down into Bokaro and Jharia mines, and view the cross-mine Audit Trail.

For core deployment instructions on Neon, Render, and Vercel, see [DEPLOYMENT_GUIDE.md](./DEPLOYMENT_GUIDE.md).
