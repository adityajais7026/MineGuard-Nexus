"""Database seeding, verification, credential rotation, and safe cleanup for MineGuard Nexus.

Safety guarantees:
- Demo seeding is NEVER executed automatically on app startup or inside Alembic migrations.
- Demo seeding requires ENABLE_DEMO_SEED=true (or DEMO_MODE=true / explicit allow_demo outside production).
- In production (ENVIRONMENT=production), demo seeding is strictly blocked unless ENABLE_DEMO_SEED=true.
- Every demo record is permanently flagged (is_demo=True / is_simulated=True) and uses explicit
  DEMO identifiers plus the @mineguard.demo domain.
- Real operational records and existing real user/Super Admin credentials are NEVER overwritten or deleted.
- All seed operations are 100% idempotent and wrapped in database transactions.
- Unique strong per-role passwords are generated via Python's `secrets` module (never hardcoded in source).
"""

from datetime import date, datetime, timedelta, timezone
import random
import secrets
import string
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import hash_password, validate_password_strength
from app.models import (
    AIDetectionEvent,
    AlertThreshold,
    Attachment,
    AuditLog,
    ComplianceEvidence,
    ComplianceRecord,
    ComplianceRequirement,
    CorrectiveAction,
    CorrectiveActionEvidence,
    Department,
    EnvironmentalReading,
    EnvironmentalSensor,
    Incident,
    IncidentAssignment,
    IncidentHistory,
    Inspection,
    InspectionChecklist,
    InspectionFinding,
    Mine,
    MineLocation,
    Notification,
    Permission,
    RefreshToken,
    Role,
    SystemSetting,
    User,
    UserRole,
    Worker,
)
from app.services.audit_service import record_audit_log

DEMO_MINE_CODE = "DEMO-DHN-001"
DEMO_MINE_CODES = ("DEMO-DHN-001", "DEMO-BKR-002", "DEMO-JHR-003")
DEMO_EMAIL_DOMAIN = "mineguard.demo"
LEGACY_DEMO_EMAIL_DOMAIN = "demo.mineguard.example.com"
DEMO_EMP_PREFIX = "DEMO-EMP-"
DEMO_REQ_PREFIX = "DEMO-"

DEMO_ROLE_DIRECTORY: tuple[dict[str, str], ...] = (
    {
        "role": "super_admin",
        "label": "Super Administrator",
        "email": f"admin@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Rajiv Nandan [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}001",
        "env_var": "MINEGUARD_DEMO_PW_ADMIN",
        "scope": "Platform-wide governance across all 3 demonstration mines",
    },
    {
        "role": "mine_manager",
        "label": "Mine Manager",
        "email": f"manager@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Rajeshwar Prasad [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}002",
        "env_var": "MINEGUARD_DEMO_PW_MANAGER",
        "scope": "Dhanbad Central Coal Mine — Mining Operations & Governance",
    },
    {
        "role": "safety_officer",
        "label": "Safety Officer",
        "email": f"safety@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Ananya Deshmukh [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}003",
        "env_var": "MINEGUARD_DEMO_PW_SAFETY",
        "scope": "Dhanbad Central Coal Mine — Safety & Health",
    },
    {
        "role": "environmental_officer",
        "label": "Environmental Officer",
        "email": f"environment@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Vikramjit Sen [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}004",
        "env_var": "MINEGUARD_DEMO_PW_ENVIRONMENT",
        "scope": "Dhanbad Central Coal Mine — Environmental Management",
    },
    {
        "role": "compliance_officer",
        "label": "Compliance Officer",
        "email": f"compliance@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Meera Krishnan [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}005",
        "env_var": "MINEGUARD_DEMO_PW_COMPLIANCE",
        "scope": "Dhanbad Central Coal Mine — Compliance & Regulatory Affairs",
    },
    {
        "role": "site_supervisor",
        "label": "Site Supervisor",
        "email": f"supervisor@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Suresh Yadav [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}006",
        "env_var": "MINEGUARD_DEMO_PW_SUPERVISOR",
        "scope": "Dhanbad Central Coal Mine — Seam III Underground Panel",
    },
    {
        "role": "worker",
        "label": "Mine Worker",
        "email": f"worker@{DEMO_EMAIL_DOMAIN}",
        "full_name": "Manoj Kumar Mahto [DEMO]",
        "employee_code": f"{DEMO_EMP_PREFIX}007",
        "env_var": "MINEGUARD_DEMO_PW_WORKER",
        "scope": "Dhanbad Central Coal Mine — Seam III Underground Panel",
    },
)


def generate_strong_demo_password(length: int = 16) -> str:
    """Generate a cryptographically random strong password meeting all complexity rules."""
    length = max(14, length)
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    symbols = "!@#$%^&*-_=+"
    all_chars = upper + lower + digits + symbols
    chars = [
        secrets.choice(upper),
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(digits),
        secrets.choice(symbols),
        secrets.choice(symbols),
    ] + [secrets.choice(all_chars) for _ in range(length - 8)]
    secrets.SystemRandom().shuffle(chars)
    pwd = "".join(chars)
    assert validate_password_strength(pwd) is None
    return pwd


def generate_unique_demo_passwords() -> dict[str, str]:
    """Generate a unique strong random password for each of the 7 demonstration roles."""
    return {entry["role"]: generate_strong_demo_password() for entry in DEMO_ROLE_DIRECTORY}


def seed_rbac(db: Session) -> dict[str, Role]:
    """Ensure all 7 system roles and 35 permissions exist and are mapped. Safe in all environments."""
    perm_map: dict[str, Permission] = {}
    for pdef in PERMISSION_DEFINITIONS:
        perm = db.scalar(select(Permission).where(Permission.code == pdef["code"]))
        if perm is None:
            perm = Permission(
                code=pdef["code"],
                name=pdef["name"],
                module=pdef["module"],
                description=pdef["name"],
            )
            db.add(perm)
            db.flush()
        perm_map[pdef["code"]] = perm

    role_map: dict[str, Role] = {}
    for rdef in ROLE_DEFINITIONS:
        role = db.scalar(select(Role).where(Role.code == rdef["code"]))
        if role is None:
            role = Role(
                code=rdef["code"],
                name=rdef["name"],
                description=rdef["description"],
                is_system=True,
            )
            db.add(role)
            db.flush()

        target_codes = ROLE_PERMISSION_MAP.get(rdef["code"], set())
        role.permissions = [perm_map[code] for code in target_codes if code in perm_map]
        role_map[rdef["code"]] = role

    db.commit()
    return role_map


def _assert_demo_seeding_allowed(allow_demo: bool = False) -> None:
    settings = get_settings()
    env = (settings.ENVIRONMENT or "development").strip().lower()
    enable_seed = bool(getattr(settings, "ENABLE_DEMO_SEED", False))
    demo_mode = bool(getattr(settings, "DEMO_MODE", False))

    if env == "production":
        if not (enable_seed or demo_mode):
            raise RuntimeError(
                "Demo data seeding is strictly blocked when ENVIRONMENT=production unless "
                "ENABLE_DEMO_SEED=true is explicitly set."
            )
        return

    if not (enable_seed or demo_mode or allow_demo):
        raise RuntimeError(
            "Demo data seeding is disabled (ENABLE_DEMO_SEED=false and DEMO_MODE=false). "
            "Set ENABLE_DEMO_SEED=true or pass --confirm-demo-seed explicitly."
        )


def _eval_demo_alert(value: float, th: AlertThreshold) -> str:
    if th.critical_max is not None and value >= th.critical_max:
        return "critical"
    if th.critical_min is not None and value <= th.critical_min:
        return "critical"
    if th.warning_max is not None and value >= th.warning_max:
        return "warning"
    if th.warning_min is not None and value <= th.warning_min:
        return "warning"
    return "normal"


def seed_demo_data(
    db: Session,
    include_demo_users: bool = False,
    demo_password: str | None = None,
    demo_passwords: dict[str, str] | None = None,
    generate_passwords: bool = False,
    include_demo_superadmin: bool = True,
    allow_demo: bool = False,
) -> dict[str, Any]:
    """Idempotently seed the complete 3-mine, 7-role MineGuard Nexus demonstration environment."""
    _assert_demo_seeding_allowed(allow_demo=allow_demo)
    role_map = seed_rbac(db)

    created: dict[str, int] = {
        "mines": 0,
        "departments": 0,
        "locations": 0,
        "thresholds": 0,
        "sensors": 0,
        "readings": 0,
        "compliance_requirements": 0,
        "demo_users": 0,
        "workers": 0,
        "compliance_records": 0,
        "incidents": 0,
        "worker_hazard_reports": 0,
        "ai_events": 0,
        "corrective_actions": 0,
        "inspections": 0,
        "inspection_findings": 0,
        "notifications": 0,
        "audit_logs": 0,
    }

    now = datetime.now(timezone.utc)
    today = date.today()

    # 1. Three Realistic Demonstration Mines
    mine_specs = [
        ("DEMO-DHN-001", "Dhanbad Central Coal Mine [DEMO]", "mixed", "Jharkhand", "Dhanbad", "DEMO-DGMS-JH-2026-001"),
        ("DEMO-BKR-002", "Bokaro Open Cast Mine [DEMO]", "opencast", "Jharkhand", "Bokaro", "DEMO-DGMS-JH-2026-002"),
        ("DEMO-JHR-003", "Jharia Underground Mine [DEMO]", "underground", "Jharkhand", "Dhanbad", "DEMO-DGMS-JH-2026-003"),
    ]
    mines: dict[str, Mine] = {}
    for code, name, mtype, state, dist, lic in mine_specs:
        m = db.scalar(select(Mine).where(Mine.code == code))
        if m is None:
            m = Mine(
                code=code,
                name=name,
                mine_type=mtype,
                state=state,
                district=dist,
                license_number=lic,
                status="active",
                is_demo=True,
            )
            db.add(m)
            db.flush()
            created["mines"] += 1
        mines[code] = m

    m_dhn = mines["DEMO-DHN-001"]
    m_bkr = mines["DEMO-BKR-002"]
    m_jhr = mines["DEMO-JHR-003"]

    # 2. Twenty-One Departments (7 core departments across each of the 3 mines)
    dept_templates = [
        ("OPS", "Mining Operations", "Active coal extraction, haulage, drilling, and shift production"),
        ("SAF", "Safety and Health", "Mine safety enforcement, PPE compliance, hazard investigation, and health checks"),
        ("ENV", "Environmental Management", "Gas telemetry, ventilation air quality, dust suppression, and effluent monitoring"),
        ("CMP", "Compliance and Regulatory Affairs", "DGMS, CMR 2017, Mines Act 1952, MoEFCC, and CPCB statutory registers"),
        ("MNT", "Maintenance", "Belt conveyors, flameproof switchgear, pumping stations, and heavy machinery maintenance"),
        ("HR", "Human Resources", "Workforce scheduling, statutory safety training validity, and medical fitness registers"),
        ("EMG", "Emergency Response", "Mine rescue station readiness, evacuation drills, and assembly-point control"),
    ]
    depts: dict[tuple[str, str], Department] = {}
    for m_code, mine_obj in mines.items():
        for d_code, d_name, d_desc in dept_templates:
            dept = db.scalar(
                select(Department).where(Department.mine_id == mine_obj.id, Department.code == d_code)
            )
            if dept is None:
                dept = Department(
                    mine_id=mine_obj.id,
                    code=d_code,
                    name=d_name,
                    description=d_desc,
                    is_active=True,
                )
                db.add(dept)
                db.flush()
                created["departments"] += 1
            depts[(m_code, d_code)] = dept

    # 3. Eighteen Operational Locations (6 per mine covering all 9 mining zone types)
    loc_specs = [
        # Dhanbad Central Coal Mine
        ("DEMO-DHN-001", "DHN-UG-S3", "Seam III Underground Mining Panel", "OPS", "underground", 240, "high"),
        ("DEMO-DHN-001", "DHN-CONV-02", "Main Belt Conveyor Drift Section B", "MNT", "conveyor", 185, "high"),
        ("DEMO-DHN-001", "DHN-VENT-B", "Return Airway Ventilation Gallery B", "ENV", "ventilation", 220, "high"),
        ("DEMO-DHN-001", "DHN-LOAD-01", "Coal Loading & Unloading Bay", "OPS", "loading", 0, "medium"),
        ("DEMO-DHN-001", "DHN-MAINT-1", "Equipment Maintenance Workshop", "MNT", "maintenance", 0, "medium"),
        ("DEMO-DHN-001", "DHN-ASM-01", "North Portal Emergency Assembly Point", "EMG", "emergency_assembly", 0, "low"),
        # Bokaro Open Cast Mine
        ("DEMO-BKR-002", "BKR-OC-B4", "Open-Cast Excavation Bench B4", "OPS", "opencast", 45, "high"),
        ("DEMO-BKR-002", "BKR-PROC-01", "Coal Washery & Processing Plant", "OPS", "processing", 0, "high"),
        ("DEMO-BKR-002", "BKR-LOAD-02", "Railway Siding Loading & Unloading Yard", "OPS", "loading", 0, "medium"),
        ("DEMO-BKR-002", "BKR-CONV-01", "Overland Conveyor Belt Section C", "MNT", "conveyor", 0, "medium"),
        ("DEMO-BKR-002", "BKR-STOR-01", "Magazine & Reagent Storage Area", "SAF", "storage", 0, "high"),
        ("DEMO-BKR-002", "BKR-ASM-01", "East Gate Emergency Assembly Point", "EMG", "emergency_assembly", 0, "low"),
        # Jharia Underground Mine
        ("DEMO-JHR-003", "JHR-UG-S5", "Seam V Deep Underground Working Face", "OPS", "underground", 310, "high"),
        ("DEMO-JHR-003", "JHR-VENT-A", "Main Ventilation Fan & Airway Shaft A", "ENV", "ventilation", 265, "high"),
        ("DEMO-JHR-003", "JHR-CONV-03", "Incline Trunk Conveyor Belt Section 3", "MNT", "conveyor", 210, "high"),
        ("DEMO-JHR-003", "JHR-MAINT-2", "Underground Switchgear Maintenance Zone", "MNT", "maintenance", 230, "high"),
        ("DEMO-JHR-003", "JHR-STOR-02", "Timber Props & Self-Rescuer Storage Area", "SAF", "storage", 0, "medium"),
        ("DEMO-JHR-003", "JHR-ASM-01", "Pithead Emergency Assembly Point", "EMG", "emergency_assembly", 0, "low"),
    ]
    locs: dict[str, MineLocation] = {}
    for m_code, l_code, l_name, d_code, ztype, depth_m, risk in loc_specs:
        mine_obj = mines[m_code]
        loc = db.scalar(
            select(MineLocation).where(MineLocation.mine_id == mine_obj.id, MineLocation.code == l_code)
        )
        if loc is None:
            loc = MineLocation(
                mine_id=mine_obj.id,
                department_id=depts[(m_code, d_code)].id,
                code=l_code,
                name=l_name,
                zone_type=ztype,
                depth_level_m=depth_m,
                risk_classification=risk,
                is_active=True,
            )
            db.add(loc)
            db.flush()
            created["locations"] += 1
        locs[l_code] = loc

    # 4. Demo Notice System Setting (never overwrites real operational settings)
    if db.scalar(select(SystemSetting).where(SystemSetting.key == "demo_environment_notice")) is None:
        db.add(
            SystemSetting(
                key="demo_environment_notice",
                value_json={
                    "mine_codes": list(DEMO_MINE_CODES),
                    "banner": "MineGuard Nexus — Simulated Coal-Mining Governance Demonstration Environment",
                    "disclaimer": "All records flagged [DEMO] or [SIMULATED] are synthetic demonstration data.",
                },
                description="Demonstration environment disclosure metadata",
            )
        )

    # 5. Mine-Scoped Regulatory Alert Thresholds across all 3 Demo Mines (global thresholds untouched)
    threshold_templates = [
        ("methane", "% v/v", None, 0.75, None, 1.25, "CMR 2017 Reg. 153 / 176 (Simulated Demo Reference)"),
        ("carbon_monoxide", "ppm", None, 25.0, None, 50.0, "CMR 2017 / DGMS CO Exposure (Simulated Demo Reference)"),
        ("oxygen", "% v/v", 19.5, None, 19.0, None, "CMR 2017 Reg. 153 Minimum O2 (Simulated Demo Reference)"),
        ("temperature", "degC", None, 30.5, None, 33.5, "CMR 2017 Thermal Stress (Simulated Demo Reference)"),
        ("humidity", "% RH", None, 85.0, None, 95.0, "Underground Ventilation Comfort (Simulated Demo Reference)"),
        ("dust", "mg/m3", None, 1.5, None, 2.0, "CMR 2017 Reg. 143 Respirable Dust (Simulated Demo Reference)"),
        ("pm2_5", "ug/m3", None, 60.0, None, 90.0, "CPCB NAAQS PM2.5 24h (Simulated Demo Reference)"),
        ("pm10", "ug/m3", None, 100.0, None, 150.0, "CPCB NAAQS PM10 24h (Simulated Demo Reference)"),
        ("air_quality", "AQI", None, 150.0, None, 250.0, "Ambient Mine Air Quality Index (Simulated Demo Reference)"),
        ("noise", "dB(A)", None, 85.0, None, 90.0, "DGMS Occupational Noise Limit (Simulated Demo Reference)"),
        ("water_quality", "pH", 6.5, 8.5, 5.5, 9.0, "CPCB Sump Discharge Effluent pH (Simulated Demo Reference)"),
    ]
    th_map: dict[tuple[str, str], AlertThreshold] = {}
    for m_code, mine_obj in mines.items():
        for param, unit, wmin, wmax, cmin, cmax, ref in threshold_templates:
            th = db.scalar(
                select(AlertThreshold).where(
                    AlertThreshold.mine_id == mine_obj.id,
                    AlertThreshold.parameter_type == param,
                )
            )
            if th is None:
                th = AlertThreshold(
                    parameter_type=param,
                    mine_id=mine_obj.id,
                    unit=unit,
                    warning_min=wmin,
                    warning_max=wmax,
                    critical_min=cmin,
                    critical_max=cmax,
                    regulatory_reference=ref,
                    is_active=True,
                )
                db.add(th)
                db.flush()
                created["thresholds"] += 1
            th_map[(m_code, param)] = th

    # 6. Fifteen Simulated Environmental Sensors + 180 Time-Series Readings across all 3 mines
    # Scenarios: normal, warning, critical breaches, repeated breaches, resolved alerts, and 2 offline sensors
    sensor_specs = [
        # Dhanbad Central Coal Mine (7 sensors — including critical, repeated warning, resolved, offline)
        ("SIM-DHN-CH4-01", "Seam III Methane Monitor [SIMULATED]", "methane", "% v/v", "DEMO-DHN-001", "DHN-UG-S3", "online", "critical_spike", (0.42, 0.72), 1.38),
        ("SIM-DHN-CO-01", "Return Airway B CO Sensor [SIMULATED]", "carbon_monoxide", "ppm", "DEMO-DHN-001", "DHN-VENT-B", "online", "repeated_warning", (14.0, 22.0), 34.5),
        ("SIM-DHN-DUST-01", "Conveyor Drift Respirable Dust [SIMULATED]", "dust", "mg/m3", "DEMO-DHN-001", "DHN-CONV-02", "online", "critical_spike", (1.05, 1.45), 2.28),
        ("SIM-DHN-PM25-01", "Loading Bay PM2.5 Monitor [SIMULATED]", "pm2_5", "ug/m3", "DEMO-DHN-001", "DHN-LOAD-01", "online", "resolved_alert", (38.0, 54.0), 76.0),
        ("SIM-DHN-PM10-01", "Loading Bay PM10 Monitor [SIMULATED]", "pm10", "ug/m3", "DEMO-DHN-001", "DHN-LOAD-01", "online", "warning_latest", (72.0, 96.0), 124.0),
        ("SIM-DHN-TMP-01", "Seam III Thermal & Humidity Probe [SIMULATED]", "temperature", "degC", "DEMO-DHN-001", "DHN-UG-S3", "online", "normal", (27.4, 29.8), None),
        ("SIM-DHN-HUM-01", "Workshop Humidity Sensor [SIMULATED]", "humidity", "% RH", "DEMO-DHN-001", "DHN-MAINT-1", "offline", "normal", (66.0, 79.0), None),
        # Bokaro Open Cast Mine (4 sensors — including offline, warning, critical PM10)
        ("SIM-BKR-AQI-01", "Bench B4 Ambient AQI Station [SIMULATED]", "air_quality", "AQI", "DEMO-BKR-002", "BKR-OC-B4", "online", "warning_latest", (95.0, 142.0), 178.0),
        ("SIM-BKR-PM10-01", "Processing Plant PM10 Monitor [SIMULATED]", "pm10", "ug/m3", "DEMO-BKR-002", "BKR-PROC-01", "online", "critical_spike", (82.0, 118.0), 168.0),
        ("SIM-BKR-NOI-01", "Washery Noise Dosimeter [SIMULATED]", "noise", "dB(A)", "DEMO-BKR-002", "BKR-PROC-01", "online", "repeated_warning", (76.0, 83.0), 87.5),
        ("SIM-BKR-WTR-01", "Siding Sump Discharge pH Probe [SIMULATED]", "water_quality", "pH", "DEMO-BKR-002", "BKR-LOAD-02", "offline", "normal", (6.8, 7.9), None),
        # Jharia Underground Mine (4 sensors — including critical methane, low O2 warning, high temp)
        ("SIM-JHR-CH4-01", "Seam V Deep Methane Monitor [SIMULATED]", "methane", "% v/v", "DEMO-JHR-003", "JHR-UG-S5", "online", "repeated_warning", (0.50, 0.70), 0.96),
        ("SIM-JHR-O2-01", "Ventilation Shaft A Oxygen Sensor [SIMULATED]", "oxygen", "% v/v", "DEMO-JHR-003", "JHR-VENT-A", "online", "low_warning", (19.8, 20.6), 19.25),
        ("SIM-JHR-CO-01", "Switchgear Bay CO Detector [SIMULATED]", "carbon_monoxide", "ppm", "DEMO-JHR-003", "JHR-MAINT-2", "online", "resolved_alert", (8.0, 18.0), 32.0),
        ("SIM-JHR-TMP-01", "Seam V Thermal Monitor [SIMULATED]", "temperature", "degC", "DEMO-JHR-003", "JHR-UG-S5", "online", "warning_latest", (28.5, 30.2), 31.8),
    ]
    rng = random.Random(202606)
    sensors: dict[str, EnvironmentalSensor] = {}
    for scode, sname, param, unit, m_code, l_code, s_status, pattern, (low, high), spike_val in sensor_specs:
        sensor = db.scalar(select(EnvironmentalSensor).where(EnvironmentalSensor.sensor_code == scode))
        if sensor is None:
            sensor = EnvironmentalSensor(
                sensor_code=scode,
                name=sname,
                parameter_type=param,
                unit=unit,
                mine_id=mines[m_code].id,
                location_id=locs[l_code].id,
                data_source="simulated",
                status=s_status,
                is_demo=True,
            )
            db.add(sensor)
            db.flush()
            created["sensors"] += 1
        sensors[scode] = sensor

        existing_cnt = db.scalar(
            select(func.count(EnvironmentalReading.id)).where(EnvironmentalReading.sensor_id == sensor.id)
        ) or 0
        if existing_cnt == 0:
            th = th_map[(m_code, param)]
            for step in range(12):
                # Offline sensors stopped reporting 14 hours ago
                offset_hrs = (11 - step) * 4 + (14 if s_status == "offline" else 0)
                ts = now - timedelta(hours=offset_hrs)
                note = "[SIMULATED] Baseline demonstration telemetry"
                if pattern == "critical_spike" and step in (9, 11):
                    val = spike_val
                    note = "[SIMULATED] Critical threshold breach scenario for environmental response"
                elif pattern == "repeated_warning" and step in (6, 8, 10, 11):
                    val = round(spike_val + rng.uniform(-0.8, 0.8), 2) if spike_val > 5 else spike_val
                    note = "[SIMULATED] Repeated threshold exceedance pattern"
                elif pattern == "resolved_alert" and step == 7:
                    val = spike_val
                    note = "[SIMULATED] Prior exceedance — resolved after ventilation adjustment"
                elif pattern == "warning_latest" and step == 11:
                    val = spike_val
                    note = "[SIMULATED] Active warning threshold exceedance"
                elif pattern == "low_warning" and step in (10, 11):
                    val = spike_val
                    note = "[SIMULATED] Low oxygen warning scenario"
                else:
                    val = round(rng.uniform(low, high), 2)
                alert = _eval_demo_alert(val, th)
                db.add(
                    EnvironmentalReading(
                        sensor_id=sensor.id,
                        mine_id=mines[m_code].id,
                        location_id=locs[l_code].id,
                        parameter_type=param,
                        value=val,
                        unit=unit,
                        alert_level=alert,
                        is_simulated=True,
                        source_protocol="simulator",
                        notes=note,
                        recorded_at=ts,
                    )
                )
                sensor.last_reading_at = ts
                created["readings"] += 1

    # 7. Twenty-One Simulated Statutory Compliance Requirements (DEMO-REQ-001..021)
    req_specs = [
        ("DEMO-REQ-001", "Daily Underground Ventilation & Gas Testing Log [SIMULATED]", "Ventilation & Gas Safety", "CMR 2017 Reg. 153 & 169 (Simulated)", "Daily measurements of air quantity, methane, CO, and oxygen in working panels.", "daily"),
        ("DEMO-REQ-002", "Respirable Airborne Coal Dust Gravimetric Survey [SIMULATED]", "Occupational Health & Dust", "CMR 2017 Reg. 143 (Simulated)", "Monthly gravimetric airborne dust sampling at faces and transfer points.", "monthly"),
        ("DEMO-REQ-003", "Notice of Accidents & Dangerous Occurrences Register [SIMULATED]", "Incident & Statutory Reporting", "Mines Act 1952 Sec. 23 (Simulated)", "Maintenance of reportable accident/occurrence investigation and statutory notices.", "continuous"),
        ("DEMO-REQ-004", "Underground PPE, Helmet & Cap-Lamp Issue Audit [SIMULATED]", "Workforce PPE Compliance", "CMR 2017 Safety Gear Standards (Simulated)", "Weekly audit of helmet, vest, boot, self-rescuer, and cap-lamp issuance.", "weekly"),
        ("DEMO-REQ-005", "Ambient Air Quality (PM2.5/PM10) Return [SIMULATED]", "Environmental Clearance", "CPCB / MoEFCC EC Condition (Simulated)", "Quarterly ambient particulate monitoring around opencast & portal perimeters.", "quarterly"),
        ("DEMO-REQ-006", "Mine Sump Water Effluent Quality Analysis [SIMULATED]", "Water & Effluent", "CPCB Mine Discharge Norms (Simulated)", "Monthly pH, TSS, and oil-grease laboratory test report for mine discharge water.", "monthly"),
        ("DEMO-REQ-007", "Flameproof Electrical Switchgear Insulation Audit [SIMULATED]", "Electrical Safety", "CEA Safety Regulations (Simulated)", "Monthly earth-leakage relay and flameproof enclosure integrity certificate.", "monthly"),
        ("DEMO-REQ-008", "Strata Control & Roof Bolting Anchorage Pull Test [SIMULATED]", "Strata Control", "CMR 2017 Reg. 123 (Simulated)", "Periodic anchorage pull-testing of resin roof bolts in active underground panels.", "monthly"),
        ("DEMO-REQ-009", "Main & Auxiliary Ventilation Fan Performance Log [SIMULATED]", "Ventilation & Gas Safety", "CMR 2017 Reg. 156 (Simulated)", "Weekly fan pressure, RPM, and standby power switchover verification log.", "weekly"),
        ("DEMO-REQ-010", "Belt Conveyor Fire-Detection & Pull-Cord Testing [SIMULATED]", "Fire & Conveyor Safety", "DGMS Technical Circular (Simulated)", "Fortnightly testing of conveyor pull-cord emergency stops and deluge sprays.", "biweekly"),
        ("DEMO-REQ-011", "Mine Rescue Apparatus & Self-Rescuer Servicing [SIMULATED]", "Emergency Preparedness", "Mines Rescue Rules 1985 (Simulated)", "Monthly inspection of breathing apparatus cylinders and self-rescuer seals.", "monthly"),
        ("DEMO-REQ-012", "Emergency Evacuation Drill & Assembly Log [SIMULATED]", "Emergency Preparedness", "CMR 2017 Reg. 252 (Simulated)", "Quarterly emergency mock evacuation drill and muster roll verification.", "quarterly"),
        ("DEMO-REQ-013", "Periodic Medical Examination (PME) Fitness Register [SIMULATED]", "Occupational Health", "Mines Rules 1955 Rule 29B (Simulated)", "Tracking periodic medical examinations and lung-function screening for workers.", "annual"),
        ("DEMO-REQ-014", "Vocational Safety Training & Refresher Validity [SIMULATED]", "Training & Competency", "Mines Vocational Training Rules 1966 (Simulated)", "Verification of initial and refresher safety training certificates before deployment.", "quarterly"),
        ("DEMO-REQ-015", "Explosives Magazine Stock & Shotfiring Register [SIMULATED]", "Blasting & Explosives", "Explosives Rules 2008 / CMR 2017 (Simulated)", "Daily reconciliation of detonator/explosive issue, return, and misfire logs.", "daily"),
        ("DEMO-REQ-016", "Opencast Bench Geometry & Slope Stability Audit [SIMULATED]", "Opencast Geotechnical", "CMR 2017 Reg. 106 (Simulated)", "Monthly inspection of bench height, width, haul road gradient, and berm height.", "monthly"),
        ("DEMO-REQ-017", "Heavy Earth Moving Machinery (HEMM) Brake & Audio-Visual Alarm Check [SIMULATED]", "Equipment Safety", "DGMS HEMM Safety Guidelines (Simulated)", "Weekly verification of dumper reverse alarms, blind-spot mirrors, and fire systems.", "weekly"),
        ("DEMO-REQ-018", "Workplace Occupational Noise Mapping Survey [SIMULATED]", "Occupational Health", "DGMS Noise Exposure Circular (Simulated)", "Half-yearly noise contour mapping in washery, compressor, and conveyor zones.", "semiannual"),
        ("DEMO-REQ-019", "Winding Rope & Man-Riding Shaft Inspection Log [SIMULATED]", "Shaft & Haulage", "CMR 2017 Reg. 84 (Simulated)", "Daily visual and weekly non-destructive testing of shaft winding ropes and cages.", "weekly"),
        ("DEMO-REQ-020", "Hazardous Waste Oil & Battery Disposal Manifest [SIMULATED]", "Environmental Clearance", "Hazardous Waste Management Rules (Simulated)", "Quarterly authorized recycler manifest for used hydraulic oil and lead-acid batteries.", "quarterly"),
        ("DEMO-REQ-021", "Annual Safety Management Plan (SMP) Risk Review [SIMULATED]", "Governance & Risk", "CMR 2017 Reg. 104 (Simulated)", "Annual participatory review of principal hazard management plans across departments.", "annual"),
    ]
    reqs: dict[str, ComplianceRequirement] = {}
    for code, title, cat, auth_ref, desc, freq in req_specs:
        req = db.scalar(select(ComplianceRequirement).where(ComplianceRequirement.code == code))
        if req is None:
            req = ComplianceRequirement(
                code=code,
                title=title,
                regulatory_category=cat,
                authority_reference=auth_ref,
                description=desc,
                frequency=freq,
                is_active=True,
            )
            db.add(req)
            db.flush()
            created["compliance_requirements"] += 1
        reqs[code] = req

    provisioned_credentials: dict[str, dict[str, str]] = {}

    # 8. Seven Pre-Registered Demo Accounts & Connected Cross-Role Operational Dataset
    if include_demo_users:
        resolved_passwords: dict[str, str] = {}
        if demo_passwords:
            for entry in DEMO_ROLE_DIRECTORY:
                r = entry["role"]
                if r == "super_admin" and not include_demo_superadmin:
                    continue
                pw = demo_passwords.get(r)
                if not pw:
                    raise ValueError(f"Missing password in demo_passwords for role '{r}'.")
                err = validate_password_strength(pw)
                if err:
                    raise ValueError(f"Weak password for role '{r}': {err}")
                resolved_passwords[r] = pw
        elif generate_passwords:
            resolved_passwords = generate_unique_demo_passwords()
        elif demo_password:
            err = validate_password_strength(demo_password)
            if err:
                raise ValueError(f"Weak demo_password: {err}")
            for entry in DEMO_ROLE_DIRECTORY:
                if entry["role"] == "super_admin" and not include_demo_superadmin:
                    continue
                resolved_passwords[entry["role"]] = demo_password
        else:
            raise ValueError(
                "Provide demo_passwords, demo_password, or generate_passwords=True when include_demo_users=True."
            )

        assignment_map: dict[str, tuple[Any, Any, Any]] = {
            "super_admin": (None, None, None),
            "mine_manager": (m_dhn.id, depts[("DEMO-DHN-001", "OPS")].id, None),
            "safety_officer": (m_dhn.id, depts[("DEMO-DHN-001", "SAF")].id, locs["DHN-UG-S3"].id),
            "environmental_officer": (m_dhn.id, depts[("DEMO-DHN-001", "ENV")].id, locs["DHN-VENT-B"].id),
            "compliance_officer": (m_dhn.id, depts[("DEMO-DHN-001", "CMP")].id, None),
            "site_supervisor": (m_dhn.id, depts[("DEMO-DHN-001", "OPS")].id, locs["DHN-UG-S3"].id),
            "worker": (m_dhn.id, depts[("DEMO-DHN-001", "OPS")].id, locs["DHN-UG-S3"].id),
        }

        demo_users: dict[str, User] = {}
        for entry in DEMO_ROLE_DIRECTORY:
            role_code = entry["role"]
            if role_code == "super_admin" and not include_demo_superadmin:
                continue
            email = entry["email"]
            m_id, d_id, l_id = assignment_map[role_code]
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                raw_pw = resolved_passwords[role_code]
                u = User(
                    email=email,
                    password_hash=hash_password(raw_pw),
                    full_name=entry["full_name"],
                    employee_code=entry["employee_code"],
                    status="active",
                    is_verified=True,
                    mine_id=m_id,
                    department_id=d_id,
                    assigned_location_id=l_id,
                )
                db.add(u)
                db.flush()
                db.add(UserRole(user_id=u.id, role_id=role_map[role_code].id))
                db.flush()
                created["demo_users"] += 1
                provisioned_credentials[role_code] = {
                    "email": email,
                    "password": raw_pw,
                    "role": role_code,
                    "employee_code": entry["employee_code"],
                }
            demo_users[role_code] = u

        u_adm = demo_users.get("super_admin") or demo_users["mine_manager"]
        u_mgr = demo_users["mine_manager"]
        u_saf = demo_users["safety_officer"]
        u_env = demo_users["environmental_officer"]
        u_cmp = demo_users["compliance_officer"]
        u_sup = demo_users["site_supervisor"]
        u_wrk = demo_users["worker"]

        # 8a. Eighteen Workforce Profiles (1 linked to worker@mineguard.demo + 17 additional field workers)
        worker_specs = [
            # Dhanbad Central (10 workers)
            ("DEMO-WRK-001", "Manoj Kumar Mahto [DEMO]", "Coal Face Loader", "day", u_wrk.id, "DEMO-DHN-001", "OPS", "DHN-UG-S3", 180, "fit", "active"),
            ("DEMO-WRK-002", "Rameshwar Oraon [DEMO]", "Roof Bolter Operator", "day", None, "DEMO-DHN-001", "OPS", "DHN-UG-S3", 140, "fit", "active"),
            ("DEMO-WRK-003", "Dinesh Bauri [DEMO]", "Conveyor Patrol Attendant", "evening", None, "DEMO-DHN-001", "MNT", "DHN-CONV-02", 18, "fit", "active"),
            ("DEMO-WRK-004", "Savitri Devi [DEMO]", "Ventilation Door Attendant", "day", None, "DEMO-DHN-001", "ENV", "DHN-VENT-B", 220, "fit", "active"),
            ("DEMO-WRK-005", "Prakash Mahato [DEMO]", "Loading Bay Signalman", "night", None, "DEMO-DHN-001", "OPS", "DHN-LOAD-01", 95, "fit", "active"),
            ("DEMO-WRK-006", "Santosh Kumar Singh [DEMO]", "Underground Electrician", "day", None, "DEMO-DHN-001", "MNT", "DHN-MAINT-1", 160, "fit", "active"),
            ("DEMO-WRK-007", "Birsa Munda [DEMO]", "Mine Rescue Technician", "evening", None, "DEMO-DHN-001", "EMG", "DHN-ASM-01", 310, "fit", "active"),
            ("DEMO-WRK-008", "Deepak Hembram [DEMO]", "Shotfirer Helper", "night", None, "DEMO-DHN-001", "OPS", "DHN-UG-S3", 110, "fit", "active"),
            ("DEMO-WRK-009", "Subhash Chander [DEMO]", "Main Sump Pump Operator", "evening", None, "DEMO-DHN-001", "MNT", "DHN-MAINT-1", -6, "restricted", "on_leave"),
            ("DEMO-WRK-010", "Kamla Kumari [DEMO]", "Safety Lamp Room Technician", "day", None, "DEMO-DHN-001", "SAF", "DHN-ASM-01", 25, "pending", "active"),
            # Bokaro Open Cast (4 workers)
            ("DEMO-WRK-011", "Kailash Paswan [DEMO]", "HEMM Dumper Operator", "day", None, "DEMO-BKR-002", "OPS", "BKR-OC-B4", 12, "fit", "active"),
            ("DEMO-WRK-012", "Ajay Kumar Saw [DEMO]", "Washery Crusher Operator", "evening", None, "DEMO-BKR-002", "OPS", "BKR-PROC-01", 150, "fit", "active"),
            ("DEMO-WRK-013", "Mithilesh Ravidas [DEMO]", "Siding Weighbridge Loader", "day", None, "DEMO-BKR-002", "OPS", "BKR-LOAD-02", 85, "fit", "active"),
            ("DEMO-WRK-014", "Sunita Tudu [DEMO]", "Magazine Security Guard", "night", None, "DEMO-BKR-002", "SAF", "BKR-STOR-01", 200, "fit", "active"),
            # Jharia Underground (4 workers)
            ("DEMO-WRK-015", "Harishankar Nonia [DEMO]", "Continuous Miner Operator", "day", None, "DEMO-JHR-003", "OPS", "JHR-UG-S5", 175, "fit", "active"),
            ("DEMO-WRK-016", "Babloo Ansari [DEMO]", "Auxiliary Fan Technician", "evening", None, "DEMO-JHR-003", "ENV", "JHR-VENT-A", 65, "fit", "active"),
            ("DEMO-WRK-017", "Nandlal Rajwar [DEMO]", "Switchgear Maintenance Fitter", "day", None, "DEMO-JHR-003", "MNT", "JHR-MAINT-2", -3, "pending", "active"),
            ("DEMO-WRK-018", "Geeta Hansda [DEMO]", "Self-Rescuer Issue Clerk", "day", None, "DEMO-JHR-003", "SAF", "JHR-STOR-02", 240, "fit", "active"),
        ]
        for emp_id, name, desig, shift, uid, m_code, d_code, l_code, train_days, med, wstatus in worker_specs:
            if db.scalar(select(Worker).where(Worker.employee_id == emp_id)) is None:
                db.add(
                    Worker(
                        user_id=uid,
                        employee_id=emp_id,
                        full_name=name,
                        designation=desig,
                        shift=shift,
                        mine_id=mines[m_code].id,
                        department_id=depts[(m_code, d_code)].id,
                        location_id=locs[l_code].id,
                        contact_number="+91-90000-00000",
                        emergency_contact="Demo Mine Control Room (+91-90000-00001)",
                        safety_training_valid_until=today + timedelta(days=train_days),
                        medical_fitness_status=med,
                        status=wstatus,
                        is_demo=True,
                    )
                )
                created["workers"] += 1
        db.flush()

        # 8b. Twenty-Five Simulated Compliance Records across all 3 mines (varied scenarios)
        comp_specs = [
            # Dhanbad Central (15 records)
            ("DEMO-REQ-001", "DEMO-DHN-001", "ENV", u_env, u_cmp, "compliant", -1, 6, 30, "[SIMULATED] Daily ventilation & gas registers verified satisfactory.", True),
            ("DEMO-REQ-002", "DEMO-DHN-001", "ENV", u_env, None, "pending_evidence", None, 3, 12, "[SIMULATED] Gravimetric dust lab sheet awaiting upload for Drift B.", False),
            ("DEMO-REQ-003", "DEMO-DHN-001", "CMP", u_cmp, u_mgr, "under_review", -2, 4, 40, "[SIMULATED] Quarterly occurrence register pending final management sign-off.", True),
            ("DEMO-REQ-004", "DEMO-DHN-001", "SAF", u_saf, u_cmp, "non_compliant", -1, 2, 7, "[SIMULATED] Shift PPE audit identified missing chin straps and worn vests.", True),
            ("DEMO-REQ-005", "DEMO-DHN-001", "ENV", u_env, u_cmp, "compliant", -4, 25, 85, "[SIMULATED] Ambient PM2.5/PM10 quarterly report verified.", True),
            ("DEMO-REQ-006", "DEMO-DHN-001", "ENV", u_env, u_cmp, "compliant", -6, 22, 50, "[SIMULATED] Mine discharge water pH and TSS within simulated limits.", True),
            ("DEMO-REQ-007", "DEMO-DHN-001", "MNT", u_saf, u_cmp, "expired", -36, -4, -3, "[SIMULATED] Monthly flameproof switchgear certificate overdue for renewal.", False),
            ("DEMO-REQ-008", "DEMO-DHN-001", "OPS", u_sup, u_cmp, "under_review", -3, 5, 25, "[SIMULATED] Seam III roof bolt anchorage pull-test sheet under review.", True),
            ("DEMO-REQ-009", "DEMO-DHN-001", "ENV", u_env, u_cmp, "compliant", -2, 5, 28, "[SIMULATED] Main fan standby switchover log verified compliant.", True),
            ("DEMO-REQ-010", "DEMO-DHN-001", "MNT", u_sup, u_cmp, "non_compliant", -2, 1, 5, "[SIMULATED] Conveyor Drift B pull-cord switch failed fortnightly test.", True),
            ("DEMO-REQ-011", "DEMO-DHN-001", "EMG", u_saf, u_cmp, "compliant", -5, 24, 55, "[SIMULATED] Breathing apparatus and self-rescuer seals verified.", True),
            ("DEMO-REQ-012", "DEMO-DHN-001", "EMG", u_saf, None, "pending_evidence", None, 2, 9, "[SIMULATED] Mock evacuation drill muster roll evidence missing.", False),
            ("DEMO-REQ-013", "DEMO-DHN-001", "HR", u_mgr, u_cmp, "expired", -45, -7, -5, "[SIMULATED] PME medical fitness renewal overdue for 2 shift operators.", False),
            ("DEMO-REQ-014", "DEMO-DHN-001", "HR", u_mgr, u_cmp, "compliant", -8, 40, 120, "[SIMULATED] Refresher safety training roster compliant for active crews.", True),
            ("DEMO-REQ-021", "DEMO-DHN-001", "CMP", u_cmp, u_mgr, "under_review", -5, 10, 60, "[SIMULATED] Annual Safety Management Plan review draft submitted.", True),
            # Bokaro Open Cast (5 records)
            ("DEMO-REQ-005", "DEMO-BKR-002", "ENV", u_adm, u_adm, "non_compliant", -2, 3, 14, "[SIMULATED] Washery PM10 exceeded simulated threshold during dry shift.", True),
            ("DEMO-REQ-015", "DEMO-BKR-002", "SAF", u_adm, u_adm, "compliant", -1, 7, 30, "[SIMULATED] Magazine daily explosive reconciliation verified.", True),
            ("DEMO-REQ-016", "DEMO-BKR-002", "OPS", u_adm, None, "pending_evidence", None, 4, 18, "[SIMULATED] Bench B4 geotechnical berm survey upload pending.", False),
            ("DEMO-REQ-017", "DEMO-BKR-002", "MNT", u_adm, u_adm, "expired", -32, -2, -1, "[SIMULATED] HEMM dumper reverse-alarm weekly audit overdue.", False),
            ("DEMO-REQ-018", "DEMO-BKR-002", "ENV", u_adm, u_adm, "under_review", -3, 12, 70, "[SIMULATED] Washery noise contour mapping report awaiting verification.", True),
            # Jharia Underground (5 records)
            ("DEMO-REQ-001", "DEMO-JHR-003", "ENV", u_adm, u_adm, "under_review", -1, 4, 20, "[SIMULATED] Seam V elevated methane shift log under review.", True),
            ("DEMO-REQ-007", "DEMO-JHR-003", "MNT", u_adm, u_adm, "non_compliant", -2, 2, 10, "[SIMULATED] Switchgear earth-leakage relay response delayed on Bay 2.", True),
            ("DEMO-REQ-008", "DEMO-JHR-003", "OPS", u_adm, u_adm, "compliant", -4, 26, 45, "[SIMULATED] Seam V roof bolting pull-test verified satisfactory.", True),
            ("DEMO-REQ-019", "DEMO-JHR-003", "MNT", u_adm, u_adm, "compliant", -3, 4, 25, "[SIMULATED] Shaft winding rope NDT log verified compliant.", True),
            ("DEMO-REQ-020", "DEMO-JHR-003", "ENV", u_adm, None, "pending_evidence", None, 6, 30, "[SIMULATED] Quarterly used oil disposal manifest pending upload.", False),
        ]
        comp_records: dict[tuple[str, str], ComplianceRecord] = {}
        for req_code, m_code, d_code, resp_u, rev_u, cstatus, last_d, next_d, exp_d, remarks, add_ev in comp_specs:
            req = reqs[req_code]
            mine_obj = mines[m_code]
            rec = db.scalar(
                select(ComplianceRecord).where(
                    ComplianceRecord.requirement_id == req.id,
                    ComplianceRecord.mine_id == mine_obj.id,
                )
            )
            if rec is None:
                rec = ComplianceRecord(
                    requirement_id=req.id,
                    mine_id=mine_obj.id,
                    department_id=depts[(m_code, d_code)].id,
                    responsible_officer_id=resp_u.id,
                    reviewed_by=rev_u.id if rev_u else None,
                    status=cstatus,
                    last_review_date=(today + timedelta(days=last_d)) if last_d is not None else None,
                    next_review_date=(today + timedelta(days=next_d)) if next_d is not None else None,
                    expiry_date=(today + timedelta(days=exp_d)) if exp_d is not None else None,
                    remarks=remarks,
                    is_demo=True,
                )
                db.add(rec)
                db.flush()
                if add_ev:
                    db.add(
                        ComplianceEvidence(
                            compliance_record_id=rec.id,
                            submitted_by=resp_u.id,
                            title=f"[SIMULATED] Compliance Register Extract — {req_code} ({m_code})",
                            notes="Simulated evidence record for statutory compliance demonstration.",
                        )
                    )
                created["compliance_records"] += 1
            comp_records[(m_code, req_code)] = rec
        db.flush()

        # 8c. Thirty-Two Realistic Incidents (16 Worker Hazard Reports + 16 Safety/AI/Env/Cross-Mine Incidents)
        incident_specs = [
            # --- 16 Worker-Submitted Hazard Reports (Dhanbad Central, reported_by=u_wrk) ---
            ("INC-DEMO-001", "Loose roof bolt bearing plate near Seam III Junction 4", "roof_fall_risk", "critical", "urgent", "action_required", "DEMO-DHN-001", "OPS", "DHN-UG-S3", u_wrk, u_sup, None, 0.2),
            ("INC-DEMO-002", "Worker reported frayed conveyor belt edge rubbing steel frame", "equipment_failure", "high", "high", "under_review", "DEMO-DHN-001", "MNT", "DHN-CONV-02", u_wrk, u_sup, None, 0.4),
            ("INC-DEMO-003", "Missing reflective safety vests at Loading Bay shift handover", "ppe_violation", "medium", "medium", "reported", "DEMO-DHN-001", "SAF", "DHN-LOAD-01", u_wrk, None, None, 0.6),
            ("INC-DEMO-004", "Overheated return idler emitting rubber smell on Drift B", "fire_hazard", "critical", "urgent", "pending_verification", "DEMO-DHN-001", "MNT", "DHN-CONV-02", u_wrk, u_sup, None, 0.9),
            ("INC-DEMO-005", "Water accumulation creating slip hazard on Seam III walkway", "unsafe_working_conditions", "medium", "medium", "assigned", "DEMO-DHN-001", "OPS", "DHN-UG-S3", u_wrk, u_sup, None, 1.1),
            ("INC-DEMO-006", "Damaged helmet chin strap issued from shift store", "ppe_violation", "low", "low", "closed", "DEMO-DHN-001", "SAF", "DHN-ASM-01", u_wrk, u_sup, u_saf, 1.5),
            ("INC-DEMO-007", "Cracked insulation sleeve on trailing drill cable in Panel 3", "electrical_hazard", "high", "high", "investigation", "DEMO-DHN-001", "MNT", "DHN-UG-S3", u_wrk, u_saf, None, 1.8),
            ("INC-DEMO-008", "Emergency assembly gate partially blocked by spare pallets", "unsafe_working_conditions", "high", "high", "action_required", "DEMO-DHN-001", "EMG", "DHN-ASM-01", u_wrk, u_sup, None, 2.0),
            ("INC-DEMO-009", "Minor hand abrasion while uncoupling haulage tub latch", "worker_injury", "medium", "high", "resolved", "DEMO-DHN-001", "SAF", "DHN-LOAD-01", u_wrk, u_saf, u_mgr, 2.4),
            ("INC-DEMO-010", "Conveyor pull-cord emergency stop sluggish near Transfer 2", "equipment_hazard", "high", "high", "resolved", "DEMO-DHN-001", "MNT", "DHN-CONV-02", u_wrk, u_sup, u_saf, 2.9),
            ("INC-DEMO-011", "Faint sulfur/exhaust odor reported near Ventilation Gallery B", "gas_exposure", "high", "high", "investigation", "DEMO-DHN-001", "ENV", "DHN-VENT-B", u_wrk, u_env, None, 3.2),
            ("INC-DEMO-012", "Defective cap-lamp battery clip failing mid-shift", "worker_reported", "low", "medium", "closed", "DEMO-DHN-001", "SAF", "DHN-UG-S3", u_wrk, u_sup, u_saf, 3.6),
            ("INC-DEMO-013", "Missing protective gloves for wire-rope rigging crew", "ppe_violation", "medium", "medium", "resolved", "DEMO-DHN-001", "SAF", "DHN-MAINT-1", u_wrk, u_sup, u_saf, 4.1),
            ("INC-DEMO-014", "Workshop overhead hoist limit switch sticking intermittently", "equipment_failure", "high", "high", "reported", "DEMO-DHN-001", "MNT", "DHN-MAINT-1", u_wrk, None, None, 4.5),
            ("INC-DEMO-015", "Loose steel grating cover over drainage sump at Loading Bay", "unsafe_working_conditions", "medium", "medium", "closed", "DEMO-DHN-001", "OPS", "DHN-LOAD-01", u_wrk, u_sup, u_mgr, 5.2),
            ("INC-DEMO-016", "Dust suppression water spray nozzle clogged at Transfer Chute", "environmental_violation", "medium", "high", "pending_verification", "DEMO-DHN-001", "ENV", "DHN-CONV-02", u_wrk, u_sup, None, 5.6),
            # --- 8 Additional Safety, AI & Environmental Incidents (Dhanbad Central) ---
            ("INC-DEMO-017", "Simulated critical CH4 spike (1.38%) in Seam III Panel", "gas_exposure", "critical", "urgent", "investigation", "DEMO-DHN-001", "ENV", "DHN-UG-S3", u_env, u_saf, None, 0.3),
            ("INC-DEMO-018", "Simulated AI alert confirmed: Worker without helmet at Conveyor Drift", "ppe_violation", "high", "high", "action_required", "DEMO-DHN-001", "SAF", "DHN-CONV-02", u_saf, u_sup, None, 0.7),
            ("INC-DEMO-019", "Simulated AI alert confirmed: Unsafe proximity to loader truck", "equipment_hazard", "critical", "urgent", "assigned", "DEMO-DHN-001", "SAF", "DHN-LOAD-01", u_saf, u_sup, None, 1.2),
            ("INC-DEMO-020", "Respirable coal dust critical breach (2.28 mg/m3) on Drift B", "environmental_violation", "critical", "urgent", "action_required", "DEMO-DHN-001", "ENV", "DHN-CONV-02", u_env, u_sup, None, 1.4),
            ("INC-DEMO-021", "Unauthorized entry into barricaded switchgear maintenance bay", "unauthorized_access", "high", "high", "under_review", "DEMO-DHN-001", "SAF", "DHN-MAINT-1", u_saf, u_sup, None, 2.2),
            ("INC-DEMO-022", "Simulated AI fire/smoke haze alert investigated at Workshop", "fire_hazard", "high", "high", "resolved", "DEMO-DHN-001", "EMG", "DHN-MAINT-1", u_saf, u_sup, u_saf, 3.8),
            ("INC-DEMO-023", "Broken ventilation brattice curtain in Return Airway Gallery B", "unsafe_working_conditions", "high", "high", "closed", "DEMO-DHN-001", "ENV", "DHN-VENT-B", u_env, u_sup, u_env, 4.9),
            ("INC-DEMO-024", "Repeated CO warning (34.5 ppm) near auxiliary fan intake", "gas_exposure", "high", "high", "pending_verification", "DEMO-DHN-001", "ENV", "DHN-VENT-B", u_env, u_sup, None, 5.9),
            # --- 4 Cross-Mine Incidents (Bokaro Open Cast Mine) ---
            ("INC-DEMO-025", "Bokaro Bench B4 dumper blind-spot near-miss reported", "equipment_hazard", "critical", "urgent", "investigation", "DEMO-BKR-002", "OPS", "BKR-OC-B4", u_adm, u_adm, None, 0.5),
            ("INC-DEMO-026", "Bokaro Washery PM10 particulate exceedance (168 ug/m3)", "environmental_violation", "high", "high", "action_required", "DEMO-BKR-002", "ENV", "BKR-PROC-01", u_adm, u_adm, None, 1.6),
            ("INC-DEMO-027", "Unauthorized vehicle parked near Bokaro Magazine Storage perimeter", "unauthorized_access", "critical", "urgent", "under_review", "DEMO-BKR-002", "SAF", "BKR-STOR-01", u_adm, None, None, 2.6),
            ("INC-DEMO-028", "Bokaro Overland Conveyor guard bolt sheared during shift", "equipment_failure", "medium", "medium", "closed", "DEMO-BKR-002", "MNT", "BKR-CONV-01", u_adm, u_adm, u_adm, 4.4),
            # --- 4 Cross-Mine Incidents (Jharia Underground Mine) ---
            ("INC-DEMO-029", "Jharia Seam V repeated methane elevation (0.96%) during cutting", "gas_exposure", "critical", "urgent", "action_required", "DEMO-JHR-003", "ENV", "JHR-UG-S5", u_adm, u_adm, None, 0.8),
            ("INC-DEMO-030", "Jharia Shaft A oxygen dip (19.25%) triggered ventilation check", "gas_exposure", "high", "high", "investigation", "DEMO-JHR-003", "ENV", "JHR-VENT-A", u_adm, u_adm, None, 1.9),
            ("INC-DEMO-031", "Jharia Underground Switchgear earth-leakage fault trip", "electrical_hazard", "high", "high", "resolved", "DEMO-JHR-003", "MNT", "JHR-MAINT-2", u_adm, u_adm, u_adm, 3.4),
            ("INC-DEMO-032", "Jharia Seam V side-wall spalling noticed near support arch", "roof_fall_risk", "high", "high", "closed", "DEMO-JHR-003", "OPS", "JHR-UG-S5", u_adm, u_adm, u_adm, 5.8),
        ]
        incidents: dict[str, Incident] = {}
        for inc_no, title, cat, sev, prio, istatus, m_code, d_code, l_code, rep_u, asg_u, ver_u, days_ago in incident_specs:
            inc = db.scalar(select(Incident).where(Incident.incident_number == inc_no))
            if inc is None:
                rep_ts = now - timedelta(days=days_ago)
                res_ts = (rep_ts + timedelta(hours=7)) if istatus in {"resolved", "closed"} else None
                cls_ts = (rep_ts + timedelta(hours=13)) if istatus == "closed" else None
                inc = Incident(
                    incident_number=inc_no,
                    title=title,
                    description=f"[DEMO] Simulated coal-mining safety record at {locs[l_code].name} ({mines[m_code].name}).",
                    category=cat,
                    severity=sev,
                    priority=prio,
                    status=istatus,
                    mine_id=mines[m_code].id,
                    department_id=depts[(m_code, d_code)].id,
                    location_id=locs[l_code].id,
                    reported_by=rep_u.id,
                    assigned_to=asg_u.id if asg_u else None,
                    verified_by=ver_u.id if ver_u else None,
                    investigation_notes=(
                        "[DEMO] Field investigation completed; root cause and controls logged."
                        if istatus not in {"reported", "under_review"}
                        else None
                    ),
                    resolution_summary=(
                        "[DEMO] Controls verified in field and shift personnel briefed."
                        if istatus in {"resolved", "closed"}
                        else None
                    ),
                    reported_at=rep_ts,
                    resolved_at=res_ts,
                    closed_at=cls_ts,
                    is_demo=True,
                )
                db.add(inc)
                db.flush()
                db.add(
                    IncidentHistory(
                        incident_id=inc.id,
                        changed_by=rep_u.id,
                        previous_status=None,
                        new_status="reported",
                        action="incident_reported",
                        notes="[DEMO] Initial hazard/incident report logged.",
                    )
                )
                if asg_u:
                    db.add(
                        IncidentAssignment(
                            incident_id=inc.id,
                            assigned_to=asg_u.id,
                            assigned_by=(u_saf if m_code == "DEMO-DHN-001" else u_adm).id,
                            assignment_role="supervisor" if asg_u.id == u_sup.id else "investigator",
                            notes="[DEMO] Assigned for field verification and remediation.",
                        )
                    )
                if istatus != "reported":
                    db.add(
                        IncidentHistory(
                            incident_id=inc.id,
                            changed_by=(ver_u or (u_saf if m_code == "DEMO-DHN-001" else u_adm)).id,
                            previous_status="reported",
                            new_status=istatus,
                            action=f"status_{istatus}",
                            notes=f"[DEMO] Lifecycle updated to {istatus}.",
                        )
                    )
                created["incidents"] += 1
                if rep_u.id == u_wrk.id:
                    created["worker_hazard_reports"] += 1
            incidents[inc_no] = inc
        db.flush()

        # 8d. Twenty-Six Clearly Labelled Simulated AI Safety Alerts (AI-DEMO-001..026)
        ai_specs = [
            # Dhanbad Central (18 alerts covering all 7 required PPE/hazard scenarios)
            ("AI-DEMO-001", "DEMO-DHN-001", "DHN-CONV-02", "CAM-DHN-CONV-02", ["person", "no_helmet"], True, "[SIMULATED DEMO] Worker detected without safety helmet near Conveyor Drift B", 0.93, "confirmed_violation", "INC-DEMO-018"),
            ("AI-DEMO-002", "DEMO-DHN-001", "DHN-LOAD-01", "CAM-DHN-LOAD-01", ["person", "no_vest"], True, "[SIMULATED DEMO] Worker detected without high-visibility safety vest at Loading Bay", 0.90, "pending_review", None),
            ("AI-DEMO-003", "DEMO-DHN-001", "DHN-LOAD-01", "CAM-DHN-LOAD-02", ["person", "truck"], True, "[SIMULATED DEMO] Unsafe pedestrian proximity to heavy coal loader truck", 0.95, "confirmed_violation", "INC-DEMO-019"),
            ("AI-DEMO-004", "DEMO-DHN-001", "DHN-ASM-01", "CAM-DHN-GATE-01", ["person", "obstruction"], True, "[SIMULATED DEMO] Obstructed emergency assembly access pathway detected", 0.87, "pending_review", None),
            ("AI-DEMO-005", "DEMO-DHN-001", "DHN-MAINT-1", "CAM-DHN-WRK-01", ["smoke", "fire"], True, "[SIMULATED DEMO] Potential thermal smoke / fire plume detected in Maintenance Workshop", 0.89, "confirmed_violation", "INC-DEMO-022"),
            ("AI-DEMO-006", "DEMO-DHN-001", "DHN-MAINT-1", "CAM-DHN-SWG-01", ["person"], True, "[SIMULATED DEMO] Restricted-area access violation inside barricaded electrical bay", 0.91, "confirmed_violation", "INC-DEMO-021"),
            ("AI-DEMO-007", "DEMO-DHN-001", "DHN-UG-S3", "CAM-DHN-S3-01", ["person", "no_gloves", "no_boots"], True, "[SIMULATED DEMO] Missing protective equipment (gloves/safety boots) at Seam III entry", 0.84, "pending_review", None),
            ("AI-DEMO-008", "DEMO-DHN-001", "DHN-CONV-02", "CAM-DHN-CONV-01", ["person", "no_helmet"], True, "[SIMULATED DEMO] Personnel without hard hat near belt transfer point", 0.88, "pending_review", None),
            ("AI-DEMO-009", "DEMO-DHN-001", "DHN-LOAD-01", "CAM-DHN-LOAD-01", ["person", "no_vest"], True, "[SIMULATED DEMO] Contractor entering loading dock without reflective vest", 0.86, "pending_review", None),
            ("AI-DEMO-010", "DEMO-DHN-001", "DHN-CONV-02", "CAM-DHN-CONV-03", ["smoke"], True, "[SIMULATED DEMO] Potential friction haze / smoke alert on belt return idler", 0.82, "pending_review", None),
            ("AI-DEMO-011", "DEMO-DHN-001", "DHN-UG-S3", "CAM-DHN-S3-02", ["person"], False, "[SIMULATED DEMO] Shift crew inspection — PPE verified compliant by officer", 0.91, "verified_safe", None),
            ("AI-DEMO-012", "DEMO-DHN-001", "DHN-VENT-B", "CAM-DHN-VENT-01", ["person"], True, "[SIMULATED DEMO] Unscheduled entry near Return Airway ventilation door", 0.79, "pending_review", None),
            ("AI-DEMO-013", "DEMO-DHN-001", "DHN-ASM-01", "CAM-DHN-GATE-01", ["person"], False, "[SIMULATED DEMO] Routine emergency drill muster — verified safe", 0.85, "verified_safe", None),
            ("AI-DEMO-014", "DEMO-DHN-001", "DHN-LOAD-01", "CAM-DHN-LOAD-02", ["truck"], False, "[SIMULATED DEMO] Escorted coal haulage vehicle passage verified safe", 0.88, "verified_safe", None),
            ("AI-DEMO-015", "DEMO-DHN-001", "DHN-MAINT-1", "CAM-DHN-WRK-01", ["person", "no_helmet"], True, "[SIMULATED DEMO] Low-light shadow false positive dismissed on review", 0.56, "dismissed", None),
            ("AI-DEMO-016", "DEMO-DHN-001", "DHN-UG-S3", "CAM-DHN-S3-01", ["person", "no_ppe"], True, "[SIMULATED DEMO] Missing self-rescuer belt harness check requested", 0.83, "pending_review", None),
            ("AI-DEMO-017", "DEMO-DHN-001", "DHN-CONV-02", "CAM-DHN-CONV-02", ["person", "truck"], True, "[SIMULATED DEMO] Utility tractor approaching maintenance technician on drift", 0.87, "pending_review", None),
            ("AI-DEMO-018", "DEMO-DHN-001", "DHN-VENT-B", "CAM-DHN-VENT-01", ["person"], False, "[SIMULATED DEMO] Scheduled environmental patrol verified safe", 0.77, "verified_safe", None),
            # Bokaro Open Cast (4 alerts)
            ("AI-DEMO-019", "DEMO-BKR-002", "BKR-OC-B4", "CAM-BKR-B4-01", ["person", "truck"], True, "[SIMULATED DEMO] Pedestrian inside heavy dumper swing zone on Bench B4", 0.94, "confirmed_violation", "INC-DEMO-025"),
            ("AI-DEMO-020", "DEMO-BKR-002", "BKR-STOR-01", "CAM-BKR-MAG-01", ["car", "person"], True, "[SIMULATED DEMO] Restricted-area perimeter intrusion near Magazine Storage", 0.92, "confirmed_violation", "INC-DEMO-027"),
            ("AI-DEMO-021", "DEMO-BKR-002", "BKR-PROC-01", "CAM-BKR-WSH-01", ["person", "no_helmet"], True, "[SIMULATED DEMO] Worker without helmet at Washery crusher platform", 0.86, "pending_review", None),
            ("AI-DEMO-022", "DEMO-BKR-002", "BKR-ASM-01", "CAM-BKR-GATE-01", ["person", "no_vest"], True, "[SIMULATED DEMO] Visitor lacking reflective safety vest at East Gate", 0.81, "pending_review", None),
            # Jharia Underground (4 alerts)
            ("AI-DEMO-023", "DEMO-JHR-003", "JHR-UG-S5", "CAM-JHR-S5-01", ["person", "no_helmet"], True, "[SIMULATED DEMO] Missing helmet alert at Seam V intake portal", 0.89, "pending_review", None),
            ("AI-DEMO-024", "DEMO-JHR-003", "JHR-CONV-03", "CAM-JHR-CNV-03", ["smoke"], True, "[SIMULATED DEMO] Potential conveyor belt overheating smoke alert", 0.85, "pending_review", None),
            ("AI-DEMO-025", "DEMO-JHR-003", "JHR-MAINT-2", "CAM-JHR-SWG-02", ["person"], True, "[SIMULATED DEMO] Lone worker detected in high-voltage switchgear bay", 0.88, "pending_review", None),
            ("AI-DEMO-026", "DEMO-JHR-003", "JHR-STOR-02", "CAM-JHR-DEP-02", ["person"], False, "[SIMULATED DEMO] Authorized lamp & self-rescuer check verified safe", 0.79, "verified_safe", None),
        ]
        for idx, (ev_code, m_code, l_code, cam, classes, vflag, summary, conf, rstatus, link_inc_no) in enumerate(ai_specs):
            ev = db.scalar(select(AIDetectionEvent).where(AIDetectionEvent.event_code == ev_code))
            if ev is None:
                det_ts = now - timedelta(hours=(26 - idx) * 4)
                uploader = u_saf if m_code == "DEMO-DHN-001" else u_adm
                ev = AIDetectionEvent(
                    event_code=ev_code,
                    source_type="demo_simulation",
                    camera_label=cam,
                    model_name="yolov8n.onnx [SIMULATED DEMO ALERT]",
                    model_version="demo-sim-v2",
                    media_path=f"demo/{ev_code.lower()}.jpg",
                    annotated_media_path=None,
                    mine_id=mines[m_code].id,
                    location_id=locs[l_code].id,
                    uploaded_by=uploader.id,
                    reviewed_by=(uploader.id if rstatus != "pending_review" else None),
                    detections_json=[
                        {"class_name": c, "confidence": conf, "bbox": {"x1": 90, "y1": 70, "x2": 310, "y2": 400}, "simulated": True}
                        for c in classes
                    ],
                    detected_classes=classes,
                    violation_flag=vflag,
                    violation_summary=summary,
                    max_confidence=conf,
                    review_status=rstatus,
                    review_notes=("[DEMO] Reviewed by Safety Officer." if rstatus != "pending_review" else None),
                    detected_at=det_ts,
                    reviewed_at=(det_ts + timedelta(hours=1) if rstatus != "pending_review" else None),
                    is_demo=True,
                )
                db.add(ev)
                db.flush()
                if link_inc_no and link_inc_no in incidents and incidents[link_inc_no].ai_detection_event_id is None:
                    incidents[link_inc_no].ai_detection_event_id = ev.id
                created["ai_events"] += 1
        db.flush()

        # 8e. Twenty-Four Corrective Actions (including tasks assigned to worker & supervisor, obeying separation of duties)
        ca_specs = [
            # Dhanbad Central — Supervisor & Worker assigned tasks
            ("CA-DEMO-001", "Install auxiliary 1.8m resin roof bolts at Seam III Junction 4", "incident", "INC-DEMO-001", None, "DEMO-DHN-001", "OPS", u_sup, u_saf, None, "urgent", "in_progress", 1),
            ("CA-DEMO-002", "Increase auxiliary booster fan airflow in Seam III NW", "environmental", "INC-DEMO-017", None, "DEMO-DHN-001", "ENV", u_sup, u_env, None, "urgent", "in_progress", -1),  # overdue
            ("CA-DEMO-003", "Replace damaged hard-hat chin straps & vests at Shift Store", "compliance", None, ("DEMO-DHN-001", "DEMO-REQ-004"), "DEMO-DHN-001", "SAF", u_sup, u_cmp, None, "high", "assigned", 2),
            ("CA-DEMO-004", "Replace seized return idler roller on Belt Conveyor Drift B", "incident", "INC-DEMO-004", None, "DEMO-DHN-001", "MNT", u_sup, u_saf, None, "urgent", "evidence_submitted", 1),
            ("CA-DEMO-005", "Clear pallet obstruction from North Portal Emergency Assembly Gate", "incident", "INC-DEMO-008", None, "DEMO-DHN-001", "EMG", u_wrk, u_sup, None, "high", "in_progress", 1),
            ("CA-DEMO-006", "Restore clogged water-mist dust suppression sprays at Transfer Chute", "environmental", "INC-DEMO-020", None, "DEMO-DHN-001", "ENV", u_sup, u_env, None, "urgent", "in_progress", -2),  # overdue
            ("CA-DEMO-007", "Re-calibrate & test Conveyor Drift B emergency pull-cord switch", "compliance", "INC-DEMO-010", ("DEMO-DHN-001", "DEMO-REQ-010"), "DEMO-DHN-001", "MNT", u_sup, u_cmp, u_cmp, "high", "verified", -2),
            ("CA-DEMO-008", "Complete overdue flameproof switchgear earth-leakage re-certification", "compliance", None, ("DEMO-DHN-001", "DEMO-REQ-007"), "DEMO-DHN-001", "MNT", u_sup, u_cmp, None, "urgent", "assigned", -1),  # overdue
            ("CA-DEMO-009", "Inspect & re-insulate trailing drill cable sleeve in Panel 3", "incident", "INC-DEMO-007", None, "DEMO-DHN-001", "MNT", u_sup, u_saf, None, "high", "assigned", 2),
            ("CA-DEMO-010", "Enforce hard-hat checkpoint & briefing at Conveyor Drift B", "ai_detection", "INC-DEMO-018", None, "DEMO-DHN-001", "SAF", u_sup, u_saf, None, "high", "in_progress", 1),
            ("CA-DEMO-011", "Paint pedestrian separation lane & speed humps at Loading Bay", "ai_detection", "INC-DEMO-019", None, "DEMO-DHN-001", "OPS", u_sup, u_saf, None, "urgent", "assigned", 2),
            ("CA-DEMO-012", "Drain standing water & install anti-slip mats on Seam III walkway", "incident", "INC-DEMO-005", None, "DEMO-DHN-001", "OPS", u_wrk, u_sup, None, "medium", "assigned", 2),
            ("CA-DEMO-013", "Clean & test transfer chute spray manifold filter screen", "incident", "INC-DEMO-016", None, "DEMO-DHN-001", "ENV", u_wrk, u_env, None, "medium", "evidence_submitted", 1),
            ("CA-DEMO-014", "Verify spare safety gloves inventory & sign PPE issue register", "incident", "INC-DEMO-013", None, "DEMO-DHN-001", "SAF", u_wrk, u_saf, u_saf, "medium", "verified", -3),
            ("CA-DEMO-015", "Repair CO dilution damper & verify Return Airway Gallery B", "environmental", "INC-DEMO-024", None, "DEMO-DHN-001", "ENV", u_sup, u_env, None, "high", "evidence_submitted", 1),
            ("CA-DEMO-016", "Install interlocked warning beacon at Switchgear Bay entrance", "ai_detection", "INC-DEMO-021", None, "DEMO-DHN-001", "SAF", u_sup, u_saf, None, "high", "assigned", 3),
            ("CA-DEMO-017", "Service Workshop fire extinguishers & hot-work permit signage", "incident", "INC-DEMO-022", None, "DEMO-DHN-001", "EMG", u_sup, u_saf, u_mgr, "high", "closed", -4),
            ("CA-DEMO-018", "Upload quarterly emergency evacuation drill muster roll evidence", "compliance", None, ("DEMO-DHN-001", "DEMO-REQ-012"), "DEMO-DHN-001", "EMG", u_saf, u_cmp, None, "medium", "assigned", 2),
            # Bokaro Open Cast (3 CAs)
            ("CA-DEMO-019", "Install blind-spot convex mirrors & wheel-chock station at Bench B4", "ai_detection", "INC-DEMO-025", None, "DEMO-BKR-002", "OPS", u_adm, u_adm, None, "urgent", "in_progress", 1),
            ("CA-DEMO-020", "Deploy water-cannon fogger at Bokaro Washery primary crusher", "environmental", "INC-DEMO-026", ("DEMO-BKR-002", "DEMO-REQ-005"), "DEMO-BKR-002", "ENV", u_adm, u_adm, None, "high", "assigned", 2),
            ("CA-DEMO-021", "Reinforce Bokaro Magazine exclusion boom barrier & access log", "inspection", "INC-DEMO-027", None, "DEMO-BKR-002", "SAF", u_adm, u_adm, None, "urgent", "assigned", -1),  # overdue
            # Jharia Underground (3 CAs)
            ("CA-DEMO-022", "Adjust Seam V auxiliary ducting & continuous methane monitor alarm", "environmental", "INC-DEMO-029", None, "DEMO-JHR-003", "ENV", u_adm, u_adm, None, "urgent", "in_progress", 1),
            ("CA-DEMO-023", "Replace delayed earth-leakage relay on Jharia Switchgear Bay 2", "compliance", "INC-DEMO-031", ("DEMO-JHR-003", "DEMO-REQ-007"), "DEMO-JHR-003", "MNT", u_adm, u_adm, None, "high", "evidence_submitted", 1),
            ("CA-DEMO-024", "Scale loose side-wall ribs & install wire mesh in Jharia Seam V", "inspection", "INC-DEMO-032", None, "DEMO-JHR-003", "OPS", u_adm, u_adm, None, "high", "closed", -5),
        ]
        cas: dict[str, CorrectiveAction] = {}
        for ca_code, title, src, inc_no, comp_key, m_code, d_code, asg_u, crt_u, ver_u, prio, cstatus, due_days in ca_specs:
            ca = db.scalar(select(CorrectiveAction).where(CorrectiveAction.action_code == ca_code))
            if ca is None:
                due_ts = now + timedelta(days=due_days)
                ca = CorrectiveAction(
                    action_code=ca_code,
                    title=title,
                    description=f"[DEMO] Remediation action tracked in {mines[m_code].name}.",
                    source_type=src,
                    incident_id=incidents[inc_no].id if inc_no else None,
                    compliance_record_id=comp_records[comp_key].id if comp_key else None,
                    mine_id=mines[m_code].id,
                    department_id=depts[(m_code, d_code)].id,
                    assigned_to=asg_u.id,
                    created_by=crt_u.id,
                    verified_by=ver_u.id if ver_u else None,
                    priority=prio,
                    status=cstatus,
                    due_date=due_ts,
                    completed_at=(now - timedelta(days=1) if cstatus in {"evidence_submitted", "verified", "closed"} else None),
                    verified_at=(now - timedelta(hours=10) if cstatus in {"verified", "closed"} else None),
                    verification_notes=("[DEMO] Independently verified compliant on site." if ver_u else None),
                    is_demo=True,
                )
                db.add(ca)
                db.flush()
                if cstatus in {"evidence_submitted", "verified", "closed"}:
                    db.add(
                        CorrectiveActionEvidence(
                            corrective_action_id=ca.id,
                            submitted_by=asg_u.id,
                            notes="[DEMO] Field work completed, safety inspection passed, and evidence logged.",
                        )
                    )
                created["corrective_actions"] += 1
            cas[ca_code] = ca
        db.flush()

        # 8f. Sixteen Safety & Compliance Inspections + Checklists + Twenty-Two Findings
        insp_specs = [
            # Dhanbad Central (10 inspections — including supervisor-assigned scheduled/in-progress!)
            ("INSP-DEMO-001", "Weekly Shift PPE & Cap-Lamp Compliance Audit", "ppe_compliance", "DEMO-DHN-001", "SAF", "DHN-LOAD-01", u_sup, 1, "scheduled", None, []),
            ("INSP-DEMO-002", "Seam III Strata Control & Roof Bolting Daily Check", "workplace_safety", "DEMO-DHN-001", "OPS", "DHN-UG-S3", u_sup, 0, "in_progress", None, [
                ("Loose resin bolt plate at Junction 4", "Bearing plate showed 8mm gap during torque test.", "critical", True, "CA-DEMO-001"),
                ("Slippery drainage channel near crosscut", "Standing water along pedestrian travelway.", "medium", True, "CA-DEMO-012"),
            ]),
            ("INSP-DEMO-003", "Return Airway B Ventilation & CO Monitoring Audit", "environmental_inspection", "DEMO-DHN-001", "ENV", "DHN-VENT-B", u_env, -1, "completed", "violations_found", [
                ("CO dilution damper alignment drift", "Damper blade restricted airflow by ~18%.", "high", True, "CA-DEMO-015"),
                ("Brattice curtain tear near bend", "Minor airflow short-circuit noted and patched.", "medium", False, None),
            ]),
            ("INSP-DEMO-004", "Belt Conveyor Drift B Guarding & Pull-Cord Inspection", "equipment_safety", "DEMO-DHN-001", "MNT", "DHN-CONV-02", u_saf, -2, "completed", "violations_found", [
                ("Seized return idler overheating", "Bearing temperature exceeded 95 degC on IR gun.", "critical", True, "CA-DEMO-004"),
                ("Pull-cord tension slack near Transfer 2", "Required recalibration to trigger within 15cm pull.", "high", True, "CA-DEMO-007"),
            ]),
            ("INSP-DEMO-005", "Statutory Electrical Flameproof Switchgear Audit", "operational_compliance", "DEMO-DHN-001", "CMP", "DHN-MAINT-1", u_sup, 2, "scheduled", None, [
                ("Expired monthly earth-leakage test sticker", "Relay certificate lapsed 3 days ago.", "high", True, "CA-DEMO-008"),
            ]),
            ("INSP-DEMO-006", "North Portal Emergency Egress & Rescue Readiness Walk", "workplace_safety", "DEMO-DHN-001", "EMG", "DHN-ASM-01", u_saf, -1, "completed", "minor_observations", [
                ("Pallet stack encroaching assembly gate", "Reduced clear muster pathway width below 2m.", "high", True, "CA-DEMO-005"),
            ]),
            ("INSP-DEMO-007", "Loading Bay Heavy Vehicle & Pedestrian Traffic Audit", "workplace_safety", "DEMO-DHN-001", "OPS", "DHN-LOAD-01", u_saf, -3, "completed", "violations_found", [
                ("Faded pedestrian crossing markings", "Pedestrians shared loader reversing lane.", "high", True, "CA-DEMO-011"),
                ("Missing reflective vest on shift contractor", "Issued replacement high-vis vest immediately.", "medium", True, "CA-DEMO-003"),
            ]),
            ("INSP-DEMO-008", "Transfer Chute Respirable Dust & Mist Spray Audit", "environmental_inspection", "DEMO-DHN-001", "ENV", "DHN-CONV-02", u_env, -2, "completed", "violations_found", [
                ("Clogged mist spray nozzles at chute", "Caused localized respirable dust spike above 2.0 mg/m3.", "critical", True, "CA-DEMO-006"),
                ("Manifold strainer sediment buildup", "Requires weekly flush schedule.", "medium", True, "CA-DEMO-013"),
            ]),
            ("INSP-DEMO-009", "Maintenance Workshop Fire & Hot-Work Compliance Check", "operational_compliance", "DEMO-DHN-001", "MNT", "DHN-MAINT-1", u_saf, -5, "completed", "satisfactory", [
                ("Extinguisher inspection tag updated", "All 6 ABC extinguishers verified pressurized.", "low", False, "CA-DEMO-017"),
            ]),
            ("INSP-DEMO-010", "Seam III Shift Handover & Self-Rescuer Spot Check", "ppe_compliance", "DEMO-DHN-001", "SAF", "DHN-UG-S3", u_sup, 3, "scheduled", None, []),
            # Bokaro Open Cast (3 inspections)
            ("INSP-DEMO-011", "Bokaro Bench B4 Slope, Berm & HEMM Safety Audit", "equipment_safety", "DEMO-BKR-002", "OPS", "BKR-OC-B4", u_adm, -1, "completed", "violations_found", [
                ("Blind-spot visibility gap at Bench B4 turn", "Install convex mirrors and wheel-chock bay.", "high", True, "CA-DEMO-019"),
                ("Haul road berm height low by 0.2m on Curve 2", "Re-grade safety berm to wheel-radius norm.", "medium", True, None),
            ]),
            ("INSP-DEMO-012", "Bokaro Washery Dust Suppression & Noise Audit", "environmental_inspection", "DEMO-BKR-002", "ENV", "BKR-PROC-01", u_adm, -2, "completed", "violations_found", [
                ("Primary crusher PM10 exceedance", "Fogger pump pressure below spec.", "high", True, "CA-DEMO-020"),
                ("Ear-muff signage faded near screen deck", "Replace high-noise zone signage.", "low", False, None),
            ]),
            ("INSP-DEMO-013", "Bokaro Magazine Security & Explosives Compliance Check", "operational_compliance", "DEMO-BKR-002", "SAF", "BKR-STOR-01", u_adm, 1, "in_progress", None, [
                ("Boom barrier latch worn at outer perimeter", "Reinforce perimeter vehicle access lock.", "high", True, "CA-DEMO-021"),
            ]),
            # Jharia Underground (3 inspections)
            ("INSP-DEMO-014", "Jharia Seam V Methane & Auxiliary Ventilation Audit", "environmental_inspection", "DEMO-JHR-003", "ENV", "JHR-UG-S5", u_adm, -1, "completed", "critical_halt", [
                ("Auxiliary ventilation duct leak at Joint 6", "Reduced face dilution airflow during cutting.", "critical", True, "CA-DEMO-022"),
                ("Continuous CH4 alarm calibration check", "Verified sensor accuracy within 0.05%.", "low", False, None),
            ]),
            ("INSP-DEMO-015", "Jharia Switchgear Bay Flameproof & Relay Audit", "equipment_safety", "DEMO-JHR-003", "MNT", "JHR-MAINT-2", u_adm, -3, "completed", "violations_found", [
                ("Earth-leakage trip relay lag on Bay 2", "Tripped at 180ms vs 100ms target.", "high", True, "CA-DEMO-023"),
            ]),
            ("INSP-DEMO-016", "Jharia Seam V Strata & Self-Rescuer Depot Inspection", "workplace_safety", "DEMO-JHR-003", "OPS", "JHR-STOR-02", u_adm, -4, "completed", "minor_observations", [
                ("Minor rib spalling near arch #14", "Scaled loose coal and bolted mesh.", "high", True, "CA-DEMO-024"),
            ]),
        ]
        inspections_map: dict[str, Inspection] = {}
        for insp_code, title, cat, m_code, d_code, l_code, insp_u, sched_days, ista, overall, findings_list in insp_specs:
            insp = db.scalar(select(Inspection).where(Inspection.inspection_code == insp_code))
            if insp is None:
                sched_ts = now + timedelta(days=sched_days)
                insp = Inspection(
                    inspection_code=insp_code,
                    title=title,
                    category=cat,
                    mine_id=mines[m_code].id,
                    department_id=depts[(m_code, d_code)].id,
                    location_id=locs[l_code].id,
                    inspector_id=insp_u.id,
                    scheduled_at=sched_ts,
                    completed_at=(sched_ts + timedelta(hours=3) if ista == "completed" else None),
                    status=ista,
                    overall_result=overall,
                    summary_notes=("[DEMO] Inspection finalized with findings recorded." if ista == "completed" else None),
                    is_demo=True,
                )
                db.add(insp)
                db.flush()
                db.add_all([
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Verify mandatory PPE (helmet, high-vis vest, safety boots, cap-lamp)",
                        sort_order=1,
                        status="pass" if ista == "completed" else "pending",
                    ),
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Inspect gas monitor calibration, ventilation doors, and egress routes",
                        sort_order=2,
                        status=("fail" if overall in {"violations_found", "critical_halt"} else ("pass" if ista == "completed" else "pending")),
                        remarks=("Finding escalated for corrective action." if overall in {"violations_found", "critical_halt"} else None),
                    ),
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Verify statutory logbooks and shift supervisor handover entries",
                        sort_order=3,
                        status="pass" if ista == "completed" else "pending",
                    ),
                ])
                for f_title, f_desc, f_sev, f_viol, f_ca_code in findings_list:
                    db.add(
                        InspectionFinding(
                            inspection_id=insp.id,
                            title=f"[DEMO] {f_title}",
                            description=f_desc,
                            severity=f_sev,
                            is_violation=f_viol,
                            corrective_action_id=cas[f_ca_code].id if f_ca_code and f_ca_code in cas else None,
                        )
                    )
                    created["inspection_findings"] += 1
                created["inspections"] += 1
            inspections_map[insp_code] = insp
        db.flush()

        # 8g. Forty-Two Cross-Role Notifications distributed across all 7 demo accounts
        notif_specs = [
            # Super Admin (6)
            (u_adm, "environmental_threshold_violation", "critical", "[SIMULATED] Critical PM10 Breach at Bokaro Washery", "SIM-BKR-PM10-01 recorded 168 ug/m3.", "environmental_sensor", str(sensors["SIM-BKR-PM10-01"].id)),
            (u_adm, "new_safety_incident", "critical", "Cross-Mine Critical Alert: INC-DEMO-025 (Bokaro)", "Bench B4 dumper blind-spot near-miss reported.", "incident", str(incidents["INC-DEMO-025"].id)),
            (u_adm, "new_safety_incident", "critical", "Cross-Mine Critical Alert: INC-DEMO-029 (Jharia)", "Seam V repeated methane elevation (0.96%).", "incident", str(incidents["INC-DEMO-029"].id)),
            (u_adm, "compliance_review_due", "high", "Overdue Compliance: DEMO-REQ-017 (Bokaro)", "HEMM dumper weekly audit expired.", "compliance_record", str(comp_records[("DEMO-BKR-002", "DEMO-REQ-017")].id)),
            (u_adm, "corrective_action_overdue", "urgent", "Overdue Action Across Mines: CA-DEMO-021", "Bokaro Magazine exclusion boom barrier overdue.", "corrective_action", str(cas["CA-DEMO-021"].id)),
            (u_adm, "ai_safety_alert", "high", "[SIMULATED] AI Perimeter Alert: AI-DEMO-020", "Vehicle intrusion near Bokaro Magazine Storage.", "ai_detection_event", str(incidents["INC-DEMO-027"].ai_detection_event_id or "")),
            # Mine Manager (6)
            (u_mgr, "new_safety_incident", "critical", "Critical Hazard Reported: INC-DEMO-001", "Loose roof bolt bearing plate at Seam III Junction 4.", "incident", str(incidents["INC-DEMO-001"].id)),
            (u_mgr, "environmental_threshold_violation", "critical", "[SIMULATED] Critical CH4 Spike: SIM-DHN-CH4-01", "Seam III Methane Monitor recorded 1.38 % v/v.", "environmental_sensor", str(sensors["SIM-DHN-CH4-01"].id)),
            (u_mgr, "corrective_action_overdue", "urgent", "Overdue Remediation Escalation: CA-DEMO-002", "Booster fan airflow remediation past due date.", "corrective_action", str(cas["CA-DEMO-002"].id)),
            (u_mgr, "corrective_action_evidence_submitted", "medium", "Awaiting Verification: CA-DEMO-004", "Supervisor submitted repair evidence for seized conveyor idler.", "corrective_action", str(cas["CA-DEMO-004"].id)),
            (u_mgr, "compliance_review_due", "high", "Statutory Deadline Lapsed: DEMO-REQ-013", "PME medical fitness renewal overdue for 2 operators.", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-013")].id)),
            (u_mgr, "inspection_completed", "high", "Inspection Violations Found: INSP-DEMO-004", "Conveyor Drift B inspection logged 2 critical/high violations.", "inspection", str(inspections_map["INSP-DEMO-004"].id)),
            # Safety Officer (6)
            (u_saf, "ai_safety_alert", "high", "[SIMULATED] AI Alert Pending Review: AI-DEMO-002", "Worker detected without safety vest at Loading Bay.", "ai_detection_event", str(incidents["INC-DEMO-018"].ai_detection_event_id or "")),
            (u_saf, "ai_safety_alert", "critical", "[SIMULATED] AI Smoke Alert: AI-DEMO-010", "Potential belt friction haze on Conveyor Drift B.", "ai_detection_event", str(incidents["INC-DEMO-022"].ai_detection_event_id or "")),
            (u_saf, "new_safety_incident", "critical", "Worker Escalated Roof Risk: INC-DEMO-001", "Seam III Junction 4 roof bolt bearing plate loose.", "incident", str(incidents["INC-DEMO-001"].id)),
            (u_saf, "new_safety_incident", "high", "Electrical Hazard Reported: INC-DEMO-007", "Cracked trailing drill cable insulation in Panel 3.", "incident", str(incidents["INC-DEMO-007"].id)),
            (u_saf, "corrective_action_evidence_submitted", "high", "Verify Action Completion: CA-DEMO-004", "Seized conveyor idler replacement ready for verification.", "corrective_action", str(cas["CA-DEMO-004"].id)),
            (u_saf, "corrective_action_assigned", "medium", "Compliance Evidence Assigned: CA-DEMO-018", "Upload mock evacuation drill muster roll.", "corrective_action", str(cas["CA-DEMO-018"].id)),
            # Environmental Officer (6)
            (u_env, "environmental_threshold_violation", "critical", "[SIMULATED] Critical CH4 Breach: SIM-DHN-CH4-01", "Seam III recorded 1.38 % v/v methane.", "environmental_sensor", str(sensors["SIM-DHN-CH4-01"].id)),
            (u_env, "environmental_threshold_violation", "critical", "[SIMULATED] Critical Dust Breach: SIM-DHN-DUST-01", "Conveyor Drift B recorded 2.28 mg/m3 respirable dust.", "environmental_sensor", str(sensors["SIM-DHN-DUST-01"].id)),
            (u_env, "environmental_threshold_violation", "high", "[SIMULATED] Repeated CO Warning: SIM-DHN-CO-01", "Return Airway B CO exceeded 25 ppm repeatedly.", "environmental_sensor", str(sensors["SIM-DHN-CO-01"].id)),
            (u_env, "environmental_sensor_offline", "medium", "[SIMULATED] Sensor Offline: SIM-DHN-HUM-01", "Workshop humidity probe has not reported in >14h.", "environmental_sensor", str(sensors["SIM-DHN-HUM-01"].id)),
            (u_env, "new_safety_incident", "high", "Gas Odor Reported by Worker: INC-DEMO-011", "Investigate sulfur/exhaust odor in Ventilation Gallery B.", "incident", str(incidents["INC-DEMO-011"].id)),
            (u_env, "corrective_action_evidence_submitted", "medium", "Verify Environmental Action: CA-DEMO-015", "CO dilution damper adjustment evidence submitted.", "corrective_action", str(cas["CA-DEMO-015"].id)),
            # Compliance Officer (6)
            (u_cmp, "compliance_review_due", "critical", "Expired Certificate: DEMO-REQ-007", "Flameproof switchgear earth-leakage certificate expired.", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-007")].id)),
            (u_cmp, "compliance_evidence_submitted", "medium", "Evidence Ready for Review: DEMO-REQ-008", "Roof bolt anchorage pull-test sheet uploaded.", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-008")].id)),
            (u_cmp, "compliance_review_due", "high", "Missing Evidence: DEMO-REQ-002", "Monthly gravimetric coal dust lab sheet overdue.", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-002")].id)),
            (u_cmp, "compliance_review_due", "high", "Non-Compliant Status: DEMO-REQ-004", "Shift PPE issue audit failed; CA-DEMO-003 active.", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-004")].id)),
            (u_cmp, "inspection_completed", "medium", "Inspection Finalized: INSP-DEMO-008", "Dust suppression audit completed with 2 findings.", "inspection", str(inspections_map["INSP-DEMO-008"].id)),
            (u_cmp, "corrective_action_overdue", "urgent", "Compliance CA Overdue: CA-DEMO-008", "Flameproof switchgear re-certification past due.", "corrective_action", str(cas["CA-DEMO-008"].id)),
            # Site Supervisor (6)
            (u_sup, "new_safety_incident", "high", "Worker Hazard Submitted: INC-DEMO-002", "Frayed conveyor belt edge reported by Manoj Kumar Mahto.", "incident", str(incidents["INC-DEMO-002"].id)),
            (u_sup, "new_safety_incident", "medium", "Worker Hazard Submitted: INC-DEMO-003", "Missing reflective vests reported at Loading Bay.", "incident", str(incidents["INC-DEMO-003"].id)),
            (u_sup, "corrective_action_assigned", "urgent", "Action Assigned: CA-DEMO-001", "Install auxiliary resin roof bolts at Seam III Junction 4.", "corrective_action", str(cas["CA-DEMO-001"].id)),
            (u_sup, "corrective_action_overdue", "urgent", "Overdue Action Reminder: CA-DEMO-006", "Restore clogged water-mist spray nozzles on Drift B.", "corrective_action", str(cas["CA-DEMO-006"].id)),
            (u_sup, "upcoming_inspection", "medium", "Inspection Assigned: INSP-DEMO-001", "Weekly Shift PPE & Cap-Lamp Audit scheduled at Loading Bay.", "inspection", str(inspections_map["INSP-DEMO-001"].id)),
            (u_sup, "upcoming_inspection", "high", "Compliance Inspection Assigned: INSP-DEMO-005", "Flameproof switchgear audit scheduled at Maintenance Workshop.", "inspection", str(inspections_map["INSP-DEMO-005"].id)),
            # Mine Worker (6)
            (u_wrk, "incident_updated", "high", "Hazard Update: INC-DEMO-001", "Your Seam III roof bolt report is escalated to Action Required.", "incident", str(incidents["INC-DEMO-001"].id)),
            (u_wrk, "incident_updated", "medium", "Hazard Under Review: INC-DEMO-002", "Site Supervisor is reviewing your conveyor belt report.", "incident", str(incidents["INC-DEMO-002"].id)),
            (u_wrk, "incident_resolution", "medium", "Hazard Resolved: INC-DEMO-010", "Conveyor pull-cord switch recalibrated and verified.", "incident", str(incidents["INC-DEMO-010"].id)),
            (u_wrk, "corrective_action_assigned", "high", "Task Assigned: CA-DEMO-005", "Clear pallet obstruction from North Portal Emergency Assembly Gate.", "corrective_action", str(cas["CA-DEMO-005"].id)),
            (u_wrk, "corrective_action_assigned", "medium", "Task Assigned: CA-DEMO-012", "Drain standing water and place anti-slip mats on Seam III walkway.", "corrective_action", str(cas["CA-DEMO-012"].id)),
            (u_wrk, "safety_instruction", "medium", "Shift Safety Briefing: Seam III CH4 Watch", "Carry calibrated personal gas detector and maintain PPE at all times.", "incident", str(incidents["INC-DEMO-017"].id)),
        ]
        for recipient, ev_type, prio, ntitle, nmsg, etype, eid in notif_specs:
            existing_n = db.scalar(
                select(Notification).where(
                    Notification.user_id == recipient.id,
                    Notification.title == ntitle,
                )
            )
            if existing_n is None:
                db.add(
                    Notification(
                        user_id=recipient.id,
                        event_type=ev_type,
                        priority=prio,
                        title=ntitle,
                        message=nmsg,
                        entity_type=etype,
                        entity_id=eid,
                    )
                )
                created["notifications"] += 1

        # 8h. Fifty-Six Chronological Idempotent Demo Audit Events (distributed across 14 days & all 7 roles)
        audit_blueprints = [
            (u_adm, "mine_created", "mine", str(m_dhn.id), {"code": "DEMO-DHN-001"}),
            (u_adm, "mine_created", "mine", str(m_bkr.id), {"code": "DEMO-BKR-002"}),
            (u_adm, "mine_created", "mine", str(m_jhr.id), {"code": "DEMO-JHR-003"}),
            (u_adm, "department_created", "department", str(depts[("DEMO-DHN-001", "OPS")].id), {"code": "OPS"}),
            (u_adm, "department_created", "department", str(depts[("DEMO-DHN-001", "SAF")].id), {"code": "SAF"}),
            (u_adm, "department_created", "department", str(depts[("DEMO-DHN-001", "ENV")].id), {"code": "ENV"}),
            (u_adm, "department_created", "department", str(depts[("DEMO-DHN-001", "CMP")].id), {"code": "CMP"}),
            (u_adm, "location_created", "mine_location", str(locs["DHN-UG-S3"].id), {"code": "DHN-UG-S3"}),
            (u_adm, "location_created", "mine_location", str(locs["BKR-OC-B4"].id), {"code": "BKR-OC-B4"}),
            (u_adm, "location_created", "mine_location", str(locs["JHR-UG-S5"].id), {"code": "JHR-UG-S5"}),
            (u_adm, "user_created", "user", str(u_mgr.id), {"role": "mine_manager"}),
            (u_adm, "user_created", "user", str(u_saf.id), {"role": "safety_officer"}),
            (u_adm, "user_created", "user", str(u_env.id), {"role": "environmental_officer"}),
            (u_adm, "user_created", "user", str(u_cmp.id), {"role": "compliance_officer"}),
            (u_adm, "user_created", "user", str(u_sup.id), {"role": "site_supervisor"}),
            (u_adm, "user_created", "user", str(u_wrk.id), {"role": "worker"}),
            (u_wrk, "user_login", "user", str(u_wrk.id), {"role": "worker"}),
            (u_sup, "user_login", "user", str(u_sup.id), {"role": "site_supervisor"}),
            (u_saf, "user_login", "user", str(u_saf.id), {"role": "safety_officer"}),
            (u_env, "user_login", "user", str(u_env.id), {"role": "environmental_officer"}),
            (u_cmp, "user_login", "user", str(u_cmp.id), {"role": "compliance_officer"}),
            (u_mgr, "user_login", "user", str(u_mgr.id), {"role": "mine_manager"}),
            (u_wrk, "incident_created", "incident", str(incidents["INC-DEMO-001"].id), {"incident_number": "INC-DEMO-001"}),
            (u_wrk, "incident_created", "incident", str(incidents["INC-DEMO-002"].id), {"incident_number": "INC-DEMO-002"}),
            (u_wrk, "incident_created", "incident", str(incidents["INC-DEMO-004"].id), {"incident_number": "INC-DEMO-004"}),
            (u_wrk, "incident_created", "incident", str(incidents["INC-DEMO-008"].id), {"incident_number": "INC-DEMO-008"}),
            (u_saf, "incident_assigned", "incident", str(incidents["INC-DEMO-001"].id), {"assigned_to": str(u_sup.id)}),
            (u_saf, "incident_status_transition", "incident", str(incidents["INC-DEMO-001"].id), {"status": "action_required"}),
            (u_saf, "incident_status_transition", "incident", str(incidents["INC-DEMO-010"].id), {"status": "resolved"}),
            (u_mgr, "incident_status_transition", "incident", str(incidents["INC-DEMO-015"].id), {"status": "closed"}),
            (u_saf, "ai_detection_reviewed", "ai_detection_event", "AI-DEMO-001", {"review_status": "confirmed_violation"}),
            (u_saf, "ai_detection_reviewed", "ai_detection_event", "AI-DEMO-003", {"review_status": "confirmed_violation"}),
            (u_saf, "ai_detection_reviewed", "ai_detection_event", "AI-DEMO-005", {"review_status": "confirmed_violation"}),
            (u_saf, "ai_detection_reviewed", "ai_detection_event", "AI-DEMO-011", {"review_status": "verified_safe"}),
            (u_saf, "ai_detection_reviewed", "ai_detection_event", "AI-DEMO-015", {"review_status": "dismissed"}),
            (u_env, "environmental_reading_ingested", "environmental_reading", str(sensors["SIM-DHN-CH4-01"].id), {"alert_level": "critical"}),
            (u_env, "environmental_reading_ingested", "environmental_reading", str(sensors["SIM-DHN-DUST-01"].id), {"alert_level": "critical"}),
            (u_env, "environmental_reading_ingested", "environmental_reading", str(sensors["SIM-DHN-CO-01"].id), {"alert_level": "warning"}),
            (u_env, "environmental_alert_acknowledged", "environmental_sensor", str(sensors["SIM-DHN-PM25-01"].id), {"status": "resolved"}),
            (u_cmp, "compliance_record_reviewed", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-001")].id), {"status": "compliant"}),
            (u_cmp, "compliance_record_reviewed", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-004")].id), {"status": "non_compliant"}),
            (u_cmp, "compliance_record_reviewed", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-010")].id), {"status": "non_compliant"}),
            (u_env, "compliance_evidence_submitted", "compliance_record", str(comp_records[("DEMO-DHN-001", "DEMO-REQ-005")].id), {"code": "DEMO-REQ-005"}),
            (u_cmp, "inspection_scheduled", "inspection", str(inspections_map["INSP-DEMO-001"].id), {"code": "INSP-DEMO-001"}),
            (u_cmp, "inspection_scheduled", "inspection", str(inspections_map["INSP-DEMO-005"].id), {"code": "INSP-DEMO-005"}),
            (u_saf, "inspection_finding_recorded", "inspection", str(inspections_map["INSP-DEMO-004"].id), {"code": "INSP-DEMO-004"}),
            (u_env, "inspection_completed", "inspection", str(inspections_map["INSP-DEMO-003"].id), {"overall_result": "violations_found"}),
            (u_saf, "inspection_completed", "inspection", str(inspections_map["INSP-DEMO-004"].id), {"overall_result": "violations_found"}),
            (u_saf, "corrective_action_created", "corrective_action", str(cas["CA-DEMO-001"].id), {"code": "CA-DEMO-001"}),
            (u_env, "corrective_action_created", "corrective_action", str(cas["CA-DEMO-002"].id), {"code": "CA-DEMO-002"}),
            (u_cmp, "corrective_action_created", "corrective_action", str(cas["CA-DEMO-003"].id), {"code": "CA-DEMO-003"}),
            (u_sup, "corrective_action_progress", "corrective_action", str(cas["CA-DEMO-004"].id), {"status": "evidence_submitted"}),
            (u_wrk, "corrective_action_progress", "corrective_action", str(cas["CA-DEMO-013"].id), {"status": "evidence_submitted"}),
            (u_cmp, "corrective_action_verified", "corrective_action", str(cas["CA-DEMO-007"].id), {"status": "verified"}),
            (u_saf, "corrective_action_verified", "corrective_action", str(cas["CA-DEMO-014"].id), {"status": "verified"}),
            (u_mgr, "corrective_action_verified", "corrective_action", str(cas["CA-DEMO-017"].id), {"status": "closed"}),
        ]
        existing_demo_audits = db.scalar(
            select(func.count(AuditLog.id)).where(AuditLog.ip_address == "demo-seed")
        ) or 0
        if existing_demo_audits == 0:
            for idx, (actor, act, etype, eid, state_dict) in enumerate(audit_blueprints):
                db.add(
                    AuditLog(
                        user_id=actor.id,
                        action=act,
                        entity_type=etype,
                        entity_id=eid,
                        new_state=state_dict,
                        metadata_json={"is_demo": True, "demo_seq": idx + 1},
                        ip_address="demo-seed",
                        created_at=now - timedelta(hours=(len(audit_blueprints) - idx) * 5),
                    )
                )
                created["audit_logs"] += 1

    any_created = any(v > 0 for v in created.values())
    if any_created:
        record_audit_log(
            db,
            user_id=None,
            action="demo_data_seeded",
            entity_type="mine",
            entity_id=str(m_dhn.id),
            new_state={"mine_codes": list(DEMO_MINE_CODES), "include_demo_users": include_demo_users, "created": created},
            metadata={"via": "seed_demo_data"},
        )
    db.commit()

    result: dict[str, Any] = {
        "status": "seeded" if any_created else "already_seeded",
        "mine_code": m_dhn.code,
        "mine_codes": list(DEMO_MINE_CODES),
        "mine_id": str(m_dhn.id),
        "created": created,
    }
    if provisioned_credentials:
        result["provisioned_credentials"] = provisioned_credentials
    return result


def _demo_user_predicate():
    return or_(
        User.email.ilike(f"%@{DEMO_EMAIL_DOMAIN}"),
        User.email.ilike(f"%@{LEGACY_DEMO_EMAIL_DOMAIN}"),
        User.employee_code.ilike(f"{DEMO_EMP_PREFIX}%"),
    )


def verify_demo_data(db: Session) -> dict[str, Any]:
    """Inspect database and verify counts, demo account role/mine assignments, and minimum targets."""
    demo_mine_ids = list(db.scalars(select(Mine.id).where(Mine.is_demo.is_(True))).all())
    demo_users = list(db.scalars(select(User).where(_demo_user_predicate())).all())
    demo_user_ids = [u.id for u in demo_users]

    worker_user = db.scalar(select(User).where(User.email == f"worker@{DEMO_EMAIL_DOMAIN}"))

    counts = {
        "mines": len(demo_mine_ids),
        "departments": (
            db.scalar(select(func.count(Department.id)).where(Department.mine_id.in_(demo_mine_ids)))
            if demo_mine_ids
            else 0
        ) or 0,
        "locations": (
            db.scalar(select(func.count(MineLocation.id)).where(MineLocation.mine_id.in_(demo_mine_ids)))
            if demo_mine_ids
            else 0
        ) or 0,
        "demo_users": len(demo_users),
        "workers": db.scalar(select(func.count(Worker.id)).where(Worker.is_demo.is_(True))) or 0,
        "environmental_sensors": db.scalar(select(func.count(EnvironmentalSensor.id)).where(EnvironmentalSensor.is_demo.is_(True))) or 0,
        "environmental_readings": (
            db.scalar(select(func.count(EnvironmentalReading.id)).where(EnvironmentalReading.mine_id.in_(demo_mine_ids)))
            if demo_mine_ids
            else 0
        ) or 0,
        "ai_events": db.scalar(select(func.count(AIDetectionEvent.id)).where(AIDetectionEvent.is_demo.is_(True))) or 0,
        "incidents": db.scalar(select(func.count(Incident.id)).where(Incident.is_demo.is_(True))) or 0,
        "worker_hazard_reports": (
            db.scalar(
                select(func.count(Incident.id)).where(
                    Incident.is_demo.is_(True),
                    Incident.reported_by == worker_user.id,
                )
            )
            if worker_user
            else 0
        ) or 0,
        "inspections": db.scalar(select(func.count(Inspection.id)).where(Inspection.is_demo.is_(True))) or 0,
        "inspection_findings": (
            db.scalar(
                select(func.count(InspectionFinding.id))
                .join(Inspection, Inspection.id == InspectionFinding.inspection_id)
                .where(Inspection.is_demo.is_(True))
            )
        ) or 0,
        "compliance_requirements": db.scalar(
            select(func.count(ComplianceRequirement.id)).where(ComplianceRequirement.code.ilike(f"{DEMO_REQ_PREFIX}%"))
        ) or 0,
        "compliance_records": db.scalar(select(func.count(ComplianceRecord.id)).where(ComplianceRecord.is_demo.is_(True))) or 0,
        "corrective_actions": db.scalar(select(func.count(CorrectiveAction.id)).where(CorrectiveAction.is_demo.is_(True))) or 0,
        "notifications": (
            db.scalar(select(func.count(Notification.id)).where(Notification.user_id.in_(demo_user_ids)))
            if demo_user_ids
            else 0
        ) or 0,
        "audit_logs": db.scalar(select(func.count(AuditLog.id)).where(AuditLog.ip_address == "demo-seed")) or 0,
    }

    minimums = {
        "mines": 3,
        "departments": 15,
        "locations": 15,
        "demo_users": 7,
        "workers": 15,
        "environmental_sensors": 12,
        "environmental_readings": 150,
        "ai_events": 25,
        "incidents": 30,
        "worker_hazard_reports": 15,
        "inspections": 15,
        "inspection_findings": 20,
        "compliance_requirements": 20,
        "corrective_actions": 20,
        "notifications": 35,
        "audit_logs": 50,
    }
    deficits = {k: {"actual": counts[k], "minimum": m} for k, m in minimums.items() if counts[k] < m}

    account_checks = []
    for entry in DEMO_ROLE_DIRECTORY:
        u = db.scalar(select(User).where(User.email == entry["email"]))
        if u is None:
            account_checks.append({"email": entry["email"], "role": entry["role"], "present": False})
            continue
        roles = sorted(
            db.scalars(select(Role.code).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == u.id)).all()
        )
        account_checks.append(
            {
                "email": u.email,
                "expected_role": entry["role"],
                "actual_roles": roles,
                "status": u.status,
                "mine_assigned": u.mine_id is not None,
                "department_assigned": u.department_id is not None,
                "present": True,
            }
        )

    all_accounts_ok = all(
        c.get("present")
        and c.get("expected_role") in c.get("actual_roles", [])
        and (c["expected_role"] == "super_admin" or (c["mine_assigned"] and c["department_assigned"]))
        for c in account_checks
    )

    return {
        "verified": (len(deficits) == 0 and all_accounts_ok),
        "counts": counts,
        "deficits": deficits,
        "accounts": account_checks,
    }


def rotate_demo_passwords(db: Session, custom_passwords: dict[str, str] | None = None) -> dict[str, dict[str, str]]:
    """Rotate Argon2id passwords for all existing @mineguard.demo accounts and revoke active refresh tokens."""
    now = datetime.now(timezone.utc)
    rotated: dict[str, dict[str, str]] = {}
    for entry in DEMO_ROLE_DIRECTORY:
        u = db.scalar(select(User).where(User.email == entry["email"]))
        if u is None:
            continue
        new_pw = (custom_passwords or {}).get(entry["role"]) or generate_strong_demo_password()
        err = validate_password_strength(new_pw)
        if err:
            raise ValueError(f"Weak password for '{entry['email']}': {err}")
        u.password_hash = hash_password(new_pw)

        active_tokens = db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == u.id, RefreshToken.is_revoked.is_(False))
        ).all()
        for tok in active_tokens:
            tok.is_revoked = True
            tok.revoked_at = now

        rotated[entry["role"]] = {
            "email": u.email,
            "password": new_pw,
            "role": entry["role"],
            "status": u.status,
        }

    if rotated:
        record_audit_log(
            db,
            user_id=None,
            action="demo_passwords_rotated",
            entity_type="user",
            entity_id="demo_accounts",
            new_state={"rotated_emails": [v["email"] for v in rotated.values()]},
            metadata={"via": "rotate_demo_passwords"},
        )
    db.commit()
    return rotated


def set_demo_users_status(db: Session, active: bool) -> dict[str, Any]:
    """Enable or disable all demo accounts without touching real users or deleting audit history."""
    now = datetime.now(timezone.utc)
    target_status = "active" if active else "inactive"
    demo_users = list(db.scalars(select(User).where(_demo_user_predicate())).all())
    affected: list[str] = []
    for u in demo_users:
        u.status = target_status
        affected.append(u.email)
        if not active:
            active_tokens = db.scalars(
                select(RefreshToken).where(RefreshToken.user_id == u.id, RefreshToken.is_revoked.is_(False))
            ).all()
            for tok in active_tokens:
                tok.is_revoked = True
                tok.revoked_at = now

    if affected:
        record_audit_log(
            db,
            user_id=None,
            action="demo_users_enabled" if active else "demo_users_disabled",
            entity_type="user",
            entity_id="demo_accounts",
            new_state={"status": target_status, "count": len(affected), "emails": affected},
            metadata={"via": "set_demo_users_status"},
        )
    db.commit()
    return {"status": target_status, "count": len(affected), "emails": affected}


def cleanup_demo_data(db: Session, dry_run: bool = False) -> dict[str, Any]:
    """Safely remove ONLY demonstration records and demo users without touching real operational data."""
    demo_mine_ids = list(db.scalars(select(Mine.id).where(Mine.is_demo.is_(True))).all())
    demo_user_ids = list(db.scalars(select(User.id).where(_demo_user_predicate())).all())

    inc_cond = or_(Incident.is_demo.is_(True), Incident.mine_id.in_(demo_mine_ids)) if demo_mine_ids else Incident.is_demo.is_(True)
    ca_cond = or_(CorrectiveAction.is_demo.is_(True), CorrectiveAction.mine_id.in_(demo_mine_ids)) if demo_mine_ids else CorrectiveAction.is_demo.is_(True)
    comp_cond = or_(ComplianceRecord.is_demo.is_(True), ComplianceRecord.mine_id.in_(demo_mine_ids)) if demo_mine_ids else ComplianceRecord.is_demo.is_(True)
    insp_cond = or_(Inspection.is_demo.is_(True), Inspection.mine_id.in_(demo_mine_ids)) if demo_mine_ids else Inspection.is_demo.is_(True)
    ai_cond = or_(AIDetectionEvent.is_demo.is_(True), AIDetectionEvent.mine_id.in_(demo_mine_ids)) if demo_mine_ids else AIDetectionEvent.is_demo.is_(True)
    sensor_cond = or_(EnvironmentalSensor.is_demo.is_(True), EnvironmentalSensor.mine_id.in_(demo_mine_ids)) if demo_mine_ids else EnvironmentalSensor.is_demo.is_(True)
    worker_cond = or_(Worker.is_demo.is_(True), Worker.mine_id.in_(demo_mine_ids)) if demo_mine_ids else Worker.is_demo.is_(True)

    demo_inc_ids = list(db.scalars(select(Incident.id).where(inc_cond)).all())
    demo_ca_ids = list(db.scalars(select(CorrectiveAction.id).where(ca_cond)).all())
    demo_comp_ids = list(db.scalars(select(ComplianceRecord.id).where(comp_cond)).all())
    demo_insp_ids = list(db.scalars(select(Inspection.id).where(insp_cond)).all())
    demo_ai_ids = list(db.scalars(select(AIDetectionEvent.id).where(ai_cond)).all())
    demo_sensor_ids = list(db.scalars(select(EnvironmentalSensor.id).where(sensor_cond)).all())
    demo_worker_ids = list(db.scalars(select(Worker.id).where(worker_cond)).all())
    demo_threshold_ids = (
        list(db.scalars(select(AlertThreshold.id).where(AlertThreshold.mine_id.in_(demo_mine_ids))).all())
        if demo_mine_ids
        else []
    )

    reading_conds = []
    if demo_sensor_ids:
        reading_conds.append(EnvironmentalReading.sensor_id.in_(demo_sensor_ids))
    if demo_mine_ids:
        reading_conds.append(EnvironmentalReading.mine_id.in_(demo_mine_ids))
    demo_reading_count = (
        db.scalar(select(func.count(EnvironmentalReading.id)).where(or_(*reading_conds)))
        if reading_conds
        else 0
    ) or 0

    demo_req_candidates = list(
        db.scalars(select(ComplianceRequirement.id).where(ComplianceRequirement.code.ilike(f"{DEMO_REQ_PREFIX}%"))).all()
    )
    removable_req_ids = []
    for rid in demo_req_candidates:
        real_refs = db.scalar(
            select(func.count(ComplianceRecord.id)).where(
                ComplianceRecord.requirement_id == rid,
                ComplianceRecord.id.notin_(demo_comp_ids) if demo_comp_ids else True,
            )
        ) or 0
        if real_refs == 0:
            removable_req_ids.append(rid)

    removable_user_ids = []
    skipped_demo_users = []
    demo_entity_str_ids = {str(x) for x in (demo_inc_ids + demo_ca_ids + demo_comp_ids + demo_insp_ids)}
    for uid in demo_user_ids:
        ref_count = 0
        ref_count += db.scalar(
            select(func.count(Incident.id)).where(
                or_(Incident.reported_by == uid, Incident.assigned_to == uid),
                Incident.id.notin_(demo_inc_ids) if demo_inc_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(CorrectiveAction.id)).where(
                or_(CorrectiveAction.assigned_to == uid, CorrectiveAction.created_by == uid),
                CorrectiveAction.id.notin_(demo_ca_ids) if demo_ca_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(Inspection.id)).where(
                Inspection.inspector_id == uid,
                Inspection.id.notin_(demo_insp_ids) if demo_insp_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(AIDetectionEvent.id)).where(
                AIDetectionEvent.uploaded_by == uid,
                AIDetectionEvent.id.notin_(demo_ai_ids) if demo_ai_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(IncidentHistory.id)).where(
                IncidentHistory.changed_by == uid,
                IncidentHistory.incident_id.notin_(demo_inc_ids) if demo_inc_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(IncidentAssignment.id)).where(
                IncidentAssignment.assigned_by == uid,
                IncidentAssignment.incident_id.notin_(demo_inc_ids) if demo_inc_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(ComplianceEvidence.id)).where(
                ComplianceEvidence.submitted_by == uid,
                ComplianceEvidence.compliance_record_id.notin_(demo_comp_ids) if demo_comp_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(CorrectiveActionEvidence.id)).where(
                CorrectiveActionEvidence.submitted_by == uid,
                CorrectiveActionEvidence.corrective_action_id.notin_(demo_ca_ids) if demo_ca_ids else True,
            )
        ) or 0
        ref_count += db.scalar(
            select(func.count(Attachment.id)).where(
                Attachment.uploaded_by == uid,
                Attachment.entity_id.is_not(None),
                Attachment.entity_id.notin_(demo_entity_str_ids) if demo_entity_str_ids else True,
            )
        ) or 0
        if ref_count == 0:
            removable_user_ids.append(uid)
        else:
            skipped_demo_users.append(str(uid))

    demo_notif_count = (
        db.scalar(select(func.count(Notification.id)).where(Notification.user_id.in_(removable_user_ids)))
        if removable_user_ids
        else 0
    ) or 0

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "counts": {
            "mines": len(demo_mine_ids),
            "demo_users": len(removable_user_ids),
            "workers": len(demo_worker_ids),
            "incidents": len(demo_inc_ids),
            "ai_events": len(demo_ai_ids),
            "corrective_actions": len(demo_ca_ids),
            "compliance_records": len(demo_comp_ids),
            "compliance_requirements": len(removable_req_ids),
            "inspections": len(demo_insp_ids),
            "environmental_sensors": len(demo_sensor_ids),
            "environmental_readings": demo_reading_count,
            "alert_thresholds": len(demo_threshold_ids),
            "notifications": demo_notif_count,
        },
        "skipped_demo_users_referenced_by_operational_records": skipped_demo_users,
    }

    if dry_run:
        return summary

    if demo_ca_ids:
        db.execute(delete(CorrectiveActionEvidence).where(CorrectiveActionEvidence.corrective_action_id.in_(demo_ca_ids)))
    if demo_insp_ids:
        db.execute(delete(InspectionFinding).where(InspectionFinding.inspection_id.in_(demo_insp_ids)))
        db.execute(delete(InspectionChecklist).where(InspectionChecklist.inspection_id.in_(demo_insp_ids)))
    if demo_comp_ids:
        db.execute(delete(ComplianceEvidence).where(ComplianceEvidence.compliance_record_id.in_(demo_comp_ids)))
    if demo_inc_ids:
        db.execute(delete(IncidentHistory).where(IncidentHistory.incident_id.in_(demo_inc_ids)))
        db.execute(delete(IncidentAssignment).where(IncidentAssignment.incident_id.in_(demo_inc_ids)))

    if demo_ca_ids:
        db.execute(delete(CorrectiveAction).where(CorrectiveAction.id.in_(demo_ca_ids)))
    if demo_insp_ids:
        db.execute(delete(Inspection).where(Inspection.id.in_(demo_insp_ids)))
    if demo_inc_ids:
        db.execute(delete(Incident).where(Incident.id.in_(demo_inc_ids)))
    if demo_ai_ids:
        db.execute(delete(AIDetectionEvent).where(AIDetectionEvent.id.in_(demo_ai_ids)))
    if demo_comp_ids:
        db.execute(delete(ComplianceRecord).where(ComplianceRecord.id.in_(demo_comp_ids)))
    if removable_req_ids:
        db.execute(delete(ComplianceRequirement).where(ComplianceRequirement.id.in_(removable_req_ids)))
    if reading_conds:
        db.execute(delete(EnvironmentalReading).where(or_(*reading_conds)))
    if demo_sensor_ids:
        db.execute(delete(EnvironmentalSensor).where(EnvironmentalSensor.id.in_(demo_sensor_ids)))
    if demo_threshold_ids:
        db.execute(delete(AlertThreshold).where(AlertThreshold.id.in_(demo_threshold_ids)))
    if demo_worker_ids:
        db.execute(delete(Worker).where(Worker.id.in_(demo_worker_ids)))

    if demo_mine_ids:
        db.execute(delete(MineLocation).where(MineLocation.mine_id.in_(demo_mine_ids)))
        db.execute(delete(Department).where(Department.mine_id.in_(demo_mine_ids)))
        db.execute(delete(Mine).where(Mine.id.in_(demo_mine_ids)))

    if removable_user_ids:
        db.execute(delete(Notification).where(Notification.user_id.in_(removable_user_ids)))
        db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(removable_user_ids)))
        db.execute(delete(Attachment).where(Attachment.uploaded_by.in_(removable_user_ids)))
        db.execute(delete(UserRole).where(UserRole.user_id.in_(removable_user_ids)))
        db.execute(delete(User).where(User.id.in_(removable_user_ids)))

    db.execute(delete(SystemSetting).where(SystemSetting.key == "demo_environment_notice"))

    if any(v > 0 for v in summary["counts"].values()):
        record_audit_log(
            db,
            user_id=None,
            action="demo_data_cleaned",
            entity_type="mine",
            entity_id=",".join(DEMO_MINE_CODES),
            new_state=summary["counts"],
            metadata={"via": "cleanup_demo_data"},
        )

    db.commit()
    return summary
