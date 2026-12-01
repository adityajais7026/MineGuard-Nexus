"""Database seeding for RBAC roles/permissions and safe, isolated demonstration data.

Safety guarantees (Phases 10 & 11):
- Demo seeding is NEVER executed automatically on app startup.
- Demo seeding requires DEMO_MODE=true (or explicit allow_demo=True outside production).
- In production (ENVIRONMENT=production), demo seeding is blocked unless DEMO_MODE=true.
- Every demo record is permanently flagged (is_demo=True / is_simulated=True) and uses
  explicit DEMO prefixes and the RFC-2606 @demo.mineguard.example.com email domain.
- Real operational records and real Super Admin credentials are NEVER modified or deleted.
- Seed operations are 100% idempotent across repeated invocations.
- cleanup_demo_data() safely removes only demo records in FK-safe order and supports dry-run.
"""

from datetime import date, datetime, timedelta, timezone
import random
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import hash_password
from app.models import (
    AIDetectionEvent,
    AlertThreshold,
    Attachment,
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
DEMO_MINE_NAME = "Dhanbad Demonstration Coal Mine [DEMO]"
DEMO_EMAIL_DOMAIN = "demo.mineguard.example.com"
LEGACY_DEMO_EMAIL_DOMAIN = "mineguard.demo"
DEMO_EMP_PREFIX = "DEMO-EMP-"
DEMO_REQ_PREFIX = "DEMO-"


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
    if env == "production" and not settings.DEMO_MODE:
        raise RuntimeError(
            "Demo data seeding is strictly blocked when ENVIRONMENT=production and DEMO_MODE=false."
        )
    if not settings.DEMO_MODE and not allow_demo:
        raise RuntimeError(
            "Demo data seeding is disabled because DEMO_MODE=false. "
            "Set DEMO_MODE=true or pass --confirm-demo-mode explicitly."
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
    include_demo_superadmin: bool = False,
    allow_demo: bool = False,
) -> dict[str, Any]:
    """Idempotently seed the clearly labelled Dhanbad Demonstration Coal Mine (DEMO-DHN-001) dataset."""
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
        "ai_events": 0,
        "corrective_actions": 0,
        "inspections": 0,
        "notifications": 0,
    }

    now = datetime.now(timezone.utc)
    today = date.today()

    # 1. Demonstration Mine (DEMO-DHN-001)
    demo_mine = db.scalar(select(Mine).where(Mine.code == DEMO_MINE_CODE))
    if demo_mine is None:
        demo_mine = Mine(
            code=DEMO_MINE_CODE,
            name=DEMO_MINE_NAME,
            mine_type="mixed",
            state="Jharkhand",
            district="Dhanbad",
            license_number="DEMO-DGMS-JH-2026-001",
            status="active",
            is_demo=True,
        )
        db.add(demo_mine)
        db.flush()
        created["mines"] += 1

    # 2. Five Departments scoped to DEMO-DHN-001
    dept_specs = [
        ("DEMO-SAF", "Mine Safety & Rescue", "Underground & surface safety, PPE enforcement, and rescue readiness"),
        ("DEMO-ENV", "Ventilation & Environment", "Gas telemetry, ventilation circuits, dust suppression, and water quality"),
        ("DEMO-EXT", "Underground Extraction & Haulage", "Active coal seams, roof bolting, belt conveyors, and opencast haulage"),
        ("DEMO-CMP", "Statutory Compliance & Audit", "DGMS, CMR 2017, MoEFCC, and CPCB regulatory registers"),
        ("DEMO-MNT", "Electrical & Mechanical Maintenance", "Flameproof switchgear, conveyors, pumping, and heavy machinery"),
    ]
    depts: dict[str, Department] = {}
    for code, name, desc in dept_specs:
        dept = db.scalar(
            select(Department).where(Department.mine_id == demo_mine.id, Department.code == code)
        )
        if dept is None:
            dept = Department(
                mine_id=demo_mine.id,
                code=code,
                name=name,
                description=desc,
                is_active=True,
            )
            db.add(dept)
            db.flush()
            created["departments"] += 1
        depts[code] = dept

    # 3. Six Mine Locations / Zones scoped to DEMO-DHN-001
    loc_specs = [
        ("DEMO-SEAM3-NW", "Seam III North-West Panel", "DEMO-EXT", "extraction", 240, "high"),
        ("DEMO-SHAFT1-IN", "Main Intake Shaft Station", "DEMO-SAF", "haulage", 180, "medium"),
        ("DEMO-VENT-RET2", "Return Airway Gallery B", "DEMO-ENV", "ventilation", 220, "high"),
        ("DEMO-CONV-L2", "Level-2 Belt Conveyor Drift", "DEMO-MNT", "haulage", 195, "high"),
        ("DEMO-SUB-SURF", "Surface Substation & Lamp Room", "DEMO-MNT", "surface", 0, "medium"),
        ("DEMO-OC-B4", "Opencast Bench B4 Haul Road", "DEMO-EXT", "opencast", 35, "medium"),
    ]
    locs: dict[str, MineLocation] = {}
    for code, name, dept_code, zone_type, depth_m, risk in loc_specs:
        loc = db.scalar(
            select(MineLocation).where(MineLocation.mine_id == demo_mine.id, MineLocation.code == code)
        )
        if loc is None:
            loc = MineLocation(
                mine_id=demo_mine.id,
                department_id=depts[dept_code].id,
                code=code,
                name=name,
                zone_type=zone_type,
                depth_level_m=depth_m,
                risk_classification=risk,
                is_active=True,
            )
            db.add(loc)
            db.flush()
            created["locations"] += 1
        locs[code] = loc

    # 4. System settings (only create if missing — never overwrite real admin settings)
    default_settings = [
        (
            "demo_environment_notice",
            {
                "mine_code": DEMO_MINE_CODE,
                "banner": "Dhanbad Demonstration Coal Mine [DEMO] dataset active",
                "disclaimer": "All records flagged [DEMO] or [SIMULATED] are synthetic demonstration data.",
            },
            "Demonstration environment metadata",
        ),
    ]
    for key, val_json, desc in default_settings:
        if db.scalar(select(SystemSetting).where(SystemSetting.key == key)) is None:
            db.add(SystemSetting(key=key, value_json=val_json, description=desc))

    # 5. Mine-scoped Regulatory Alert Thresholds (scoped to DEMO-DHN-001 so global thresholds stay clean)
    threshold_specs = [
        ("methane", "% v/v", None, 0.75, None, 1.25, "CMR 2017 Reg. 153 / 176 (Methane Action & Withdrawal)"),
        ("carbon_monoxide", "ppm", None, 25.0, None, 50.0, "CMR 2017 / DGMS CO Exposure Limit"),
        ("oxygen", "% v/v", 19.5, None, 19.0, None, "CMR 2017 Reg. 153 (Minimum Oxygen 19.0%)"),
        ("temperature", "degC", None, 30.5, None, 33.5, "CMR 2017 Reg. 153 (Thermal Stress Limit)"),
        ("humidity", "% RH", None, 85.0, None, 95.0, "Underground Ventilation Comfort Reference"),
        ("dust", "mg/m3", None, 1.5, None, 2.0, "CMR 2017 Reg. 143 (Respirable Coal Dust 2.0 mg/m3)"),
        ("pm2_5", "ug/m3", None, 60.0, None, 90.0, "CPCB NAAQS 24-hr PM2.5 Reference"),
        ("pm10", "ug/m3", None, 100.0, None, 150.0, "CPCB NAAQS 24-hr PM10 Reference"),
        ("noise", "dB(A)", None, 85.0, None, 90.0, "DGMS Occupational Noise Exposure Limit"),
        ("water_quality", "pH", 6.5, 8.5, 5.5, 9.0, "CPCB Mine Discharge Effluent pH Range"),
    ]
    th_map: dict[str, AlertThreshold] = {}
    for param, unit, wmin, wmax, cmin, cmax, ref in threshold_specs:
        th = db.scalar(
            select(AlertThreshold).where(
                AlertThreshold.mine_id == demo_mine.id,
                AlertThreshold.parameter_type == param,
            )
        )
        if th is None:
            th = AlertThreshold(
                parameter_type=param,
                mine_id=demo_mine.id,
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
        th_map[param] = th

    # 6. Ten Simulated Environmental Sensors + 120 Time-Series Readings
    sensor_specs = [
        ("SIM-DHN-CH4-01", "Seam III NW Methane Monitor [SIMULATED]", "methane", "% v/v", "DEMO-SEAM3-NW", (0.40, 0.92), 1.32),
        ("SIM-DHN-CO-01", "Return Airway B CO Monitor [SIMULATED]", "carbon_monoxide", "ppm", "DEMO-VENT-RET2", (10.0, 30.0), None),
        ("SIM-DHN-O2-01", "Seam III NW Oxygen Monitor [SIMULATED]", "oxygen", "% v/v", "DEMO-SEAM3-NW", (19.6, 20.8), None),
        ("SIM-DHN-TMP-01", "Shaft Station Thermal Sensor [SIMULATED]", "temperature", "degC", "DEMO-SHAFT1-IN", (27.2, 31.4), None),
        ("SIM-DHN-HUM-01", "Shaft Station Humidity Sensor [SIMULATED]", "humidity", "% RH", "DEMO-SHAFT1-IN", (68.0, 87.5), None),
        ("SIM-DHN-DST-01", "Level-2 Conveyor Dust Monitor [SIMULATED]", "dust", "mg/m3", "DEMO-CONV-L2", (1.0, 1.85), 2.15),
        ("SIM-DHN-PM25-01", "Bench B4 PM2.5 Ambient Monitor [SIMULATED]", "pm2_5", "ug/m3", "DEMO-OC-B4", (35.0, 68.0), None),
        ("SIM-DHN-PM10-01", "Bench B4 PM10 Ambient Monitor [SIMULATED]", "pm10", "ug/m3", "DEMO-OC-B4", (65.0, 118.0), None),
        ("SIM-DHN-NOI-01", "Conveyor Drift Noise Dosimeter [SIMULATED]", "noise", "dB(A)", "DEMO-CONV-L2", (74.0, 87.0), None),
        ("SIM-DHN-WTR-01", "Sump Discharge Water pH Probe [SIMULATED]", "water_quality", "pH", "DEMO-SUB-SURF", (6.7, 8.1), None),
    ]
    rng = random.Random(202604)
    for scode, sname, param, unit, loc_code, (low, high), spike_val in sensor_specs:
        sensor = db.scalar(select(EnvironmentalSensor).where(EnvironmentalSensor.sensor_code == scode))
        if sensor is None:
            sensor = EnvironmentalSensor(
                sensor_code=scode,
                name=sname,
                parameter_type=param,
                unit=unit,
                mine_id=demo_mine.id,
                location_id=locs[loc_code].id,
                data_source="simulated",
                status="online",
                is_demo=True,
            )
            db.add(sensor)
            db.flush()
            created["sensors"] += 1

        existing_readings = db.scalar(
            select(func.count(EnvironmentalReading.id)).where(EnvironmentalReading.sensor_id == sensor.id)
        ) or 0
        if existing_readings == 0:
            th = th_map[param]
            for step in range(12):
                ts = now - timedelta(hours=(11 - step) * 2)
                if spike_val is not None and step == 10:
                    val = spike_val
                else:
                    val = round(rng.uniform(low, high), 2)
                alert = _eval_demo_alert(val, th)
                db.add(
                    EnvironmentalReading(
                        sensor_id=sensor.id,
                        mine_id=demo_mine.id,
                        location_id=sensor.location_id,
                        parameter_type=param,
                        value=val,
                        unit=unit,
                        alert_level=alert,
                        is_simulated=True,
                        source_protocol="simulator",
                        notes="[SIMULATED] Demonstration time-series telemetry for DEMO-DHN-001",
                        recorded_at=ts,
                    )
                )
                sensor.last_reading_at = ts
                created["readings"] += 1

    # 7. Six Demo Statutory Compliance Requirements (DEMO-* prefix for clean isolation)
    req_specs = [
        ("DEMO-CMR-R153", "Mine Ventilation & Gas Testing Register [DEMO]", "Ventilation & Gas Safety", "CMR 2017 Reg. 153 & 169 (DGMS)", "Daily ventilation velocity and inflammable/noxious gas concentration measurements.", "daily"),
        ("DEMO-CMR-R143", "Respirable Airborne Coal Dust Sampling [DEMO]", "Occupational Health & Dust", "CMR 2017 Reg. 143", "Gravimetric airborne dust surveys at extraction faces and conveyor transfer points.", "monthly"),
        ("DEMO-MA-S23", "Statutory Accident & Dangerous Occurrence Register [DEMO]", "Incident & Statutory Reporting", "Mines Act 1952 Sec. 23 / CMR 2017 Reg. 8", "Timely internal investigation and statutory notice register for reportable occurrences.", "continuous"),
        ("DEMO-CMR-R250", "Underground PPE & Cap-Lamp Issue Audit [DEMO]", "Workforce PPE Compliance", "CMR 2017 Safety Gear & Illumination", "Verification of helmets, boots, self-rescuers, and cap-lamps prior to shift descent.", "weekly"),
        ("DEMO-CPCB-ENV01", "Ambient Air & Mine Water Effluent Return [DEMO]", "Environmental Clearance", "CPCB / MoEFCC EC Conditions", "Quarterly PM2.5, PM10, noise, and mine sump discharge water quality returns.", "quarterly"),
        ("DEMO-DGMS-EL01", "Flameproof Electrical Switchgear Insulation Audit [DEMO]", "Electrical Safety", "CEA Safety Regulations / DGMS Circular", "Monthly earth-leakage relay and flameproof enclosure certification in underground panels.", "monthly"),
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

    # 8. Demo Users, Workers & Operational Workflow Records
    if include_demo_users:
        if not demo_password:
            raise ValueError("demo_password is required when include_demo_users=True.")
        pwd_hash = hash_password(demo_password)

        user_specs: list[tuple[str, str, str, Any, Any, Any, str]] = [
            (f"manager@{DEMO_EMAIL_DOMAIN}", "Rajeshwar Prasad [DEMO]", "mine_manager", demo_mine.id, depts["DEMO-SAF"].id, None, f"{DEMO_EMP_PREFIX}001"),
            (f"safety@{DEMO_EMAIL_DOMAIN}", "Ananya Deshmukh [DEMO]", "safety_officer", demo_mine.id, depts["DEMO-SAF"].id, locs["DEMO-SEAM3-NW"].id, f"{DEMO_EMP_PREFIX}002"),
            (f"env@{DEMO_EMAIL_DOMAIN}", "Vikramjit Sen [DEMO]", "environmental_officer", demo_mine.id, depts["DEMO-ENV"].id, locs["DEMO-VENT-RET2"].id, f"{DEMO_EMP_PREFIX}003"),
            (f"compliance@{DEMO_EMAIL_DOMAIN}", "Meera Krishnan [DEMO]", "compliance_officer", demo_mine.id, depts["DEMO-CMP"].id, None, f"{DEMO_EMP_PREFIX}004"),
            (f"supervisor@{DEMO_EMAIL_DOMAIN}", "Suresh Yadav [DEMO]", "site_supervisor", demo_mine.id, depts["DEMO-EXT"].id, locs["DEMO-SEAM3-NW"].id, f"{DEMO_EMP_PREFIX}005"),
            (f"worker@{DEMO_EMAIL_DOMAIN}", "Manoj Kumar Mahto [DEMO]", "worker", demo_mine.id, depts["DEMO-EXT"].id, locs["DEMO-SEAM3-NW"].id, f"{DEMO_EMP_PREFIX}006"),
        ]
        if include_demo_superadmin:
            user_specs.insert(
                0,
                (f"superadmin@{DEMO_EMAIL_DOMAIN}", "Demo Platform Administrator [DEMO]", "super_admin", None, None, None, f"{DEMO_EMP_PREFIX}000"),
            )

        demo_users: dict[str, User] = {}
        for email, full_name, role_code, m_id, d_id, l_id, emp_code in user_specs:
            u = db.scalar(select(User).where(User.email == email))
            if u is None:
                u = User(
                    email=email,
                    password_hash=pwd_hash,
                    full_name=full_name,
                    employee_code=emp_code,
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
            demo_users[role_code] = u

        u_mgr = demo_users["mine_manager"]
        u_saf = demo_users["safety_officer"]
        u_env = demo_users["environmental_officer"]
        u_cmp = demo_users["compliance_officer"]
        u_sup = demo_users["site_supervisor"]
        u_wrk = demo_users["worker"]

        # 8a. Ten Realistic Coal-Mine Worker Profiles (1 linked to demo worker login, 9 non-login)
        worker_specs = [
            ("DEMO-WRK-001", "Manoj Kumar Mahto [DEMO]", "Coal Face Loader", "day", u_wrk.id, "DEMO-EXT", "DEMO-SEAM3-NW", 180, "fit", "active"),
            ("DEMO-WRK-002", "Rameshwar Oraon [DEMO]", "Roof Bolter Operator", "day", None, "DEMO-EXT", "DEMO-SEAM3-NW", 145, "fit", "active"),
            ("DEMO-WRK-003", "Dinesh Bauri [DEMO]", "Haulage Signalman", "evening", None, "DEMO-SAF", "DEMO-SHAFT1-IN", 22, "fit", "active"),
            ("DEMO-WRK-004", "Savitri Devi [DEMO]", "Ventilation Door Attendant", "day", None, "DEMO-ENV", "DEMO-VENT-RET2", 210, "fit", "active"),
            ("DEMO-WRK-005", "Prakash Mahato [DEMO]", "Belt Conveyor Attendant", "night", None, "DEMO-MNT", "DEMO-CONV-L2", 95, "fit", "active"),
            ("DEMO-WRK-006", "Santosh Kumar Singh [DEMO]", "Underground Electrician", "day", None, "DEMO-MNT", "DEMO-SUB-SURF", 160, "fit", "active"),
            ("DEMO-WRK-007", "Birsa Munda [DEMO]", "Lamp Room Attendant", "evening", None, "DEMO-SAF", "DEMO-SUB-SURF", 300, "fit", "active"),
            ("DEMO-WRK-008", "Kailash Paswan [DEMO]", "Dumper Operator (Opencast)", "day", None, "DEMO-EXT", "DEMO-OC-B4", 12, "pending", "active"),
            ("DEMO-WRK-009", "Deepak Hembram [DEMO]", "Shotfirer Helper", "night", None, "DEMO-EXT", "DEMO-SEAM3-NW", 120, "fit", "active"),
            ("DEMO-WRK-010", "Subhash Chander [DEMO]", "Main Sump Pump Operator", "evening", None, "DEMO-MNT", "DEMO-SHAFT1-IN", -5, "restricted", "on_leave"),
        ]
        for emp_id, name, desig, shift, uid, d_code, l_code, train_days, med, wstatus in worker_specs:
            if db.scalar(select(Worker).where(Worker.employee_id == emp_id)) is None:
                db.add(
                    Worker(
                        user_id=uid,
                        employee_id=emp_id,
                        full_name=name,
                        designation=desig,
                        shift=shift,
                        mine_id=demo_mine.id,
                        department_id=depts[d_code].id,
                        location_id=locs[l_code].id,
                        contact_number="+91-90000-00000",
                        emergency_contact="Demo Control Room (+91-90000-00001)",
                        safety_training_valid_until=today + timedelta(days=train_days),
                        medical_fitness_status=med,
                        status=wstatus,
                        is_demo=True,
                    )
                )
                created["workers"] += 1
        db.flush()

        # 8b. Six Demo Compliance Records + Evidence
        comp_specs = [
            ("DEMO-CMR-R153", "DEMO-ENV", u_env, u_cmp, "compliant", -2, 7, 30, "Daily Seam III NW and Return Airway B ventilation registers audited and compliant.", True),
            ("DEMO-CMR-R143", "DEMO-ENV", u_env, None, "pending_evidence", None, 4, 15, "Awaiting gravimetric lab analysis sheet for Level-2 Conveyor Drift.", False),
            ("DEMO-MA-S23", "DEMO-CMP", u_cmp, u_mgr, "under_review", -1, 5, 45, "Quarterly statutory Form IV-A incident register under management review.", True),
            ("DEMO-CMR-R250", "DEMO-SAF", u_saf, u_cmp, "non_compliant", -1, 2, 7, "Audit identified 3 damaged hard-hat chin straps and 1 overdue self-rescuer inspection.", True),
            ("DEMO-CPCB-ENV01", "DEMO-ENV", u_env, u_cmp, "compliant", -5, 25, 85, "Quarterly PM2.5, PM10, noise, and sump pH returns filed within CPCB thresholds.", True),
            ("DEMO-DGMS-EL01", "DEMO-MNT", u_saf, u_cmp, "expired", -35, -3, -2, "Monthly flameproof switchgear earth-leakage certificate expired; re-test scheduled.", False),
        ]
        comp_records: dict[str, ComplianceRecord] = {}
        for req_code, d_code, resp_u, rev_u, cstatus, last_d, next_d, exp_d, remarks, add_ev in comp_specs:
            req = reqs[req_code]
            rec = db.scalar(
                select(ComplianceRecord).where(
                    ComplianceRecord.requirement_id == req.id,
                    ComplianceRecord.mine_id == demo_mine.id,
                )
            )
            if rec is None:
                rec = ComplianceRecord(
                    requirement_id=req.id,
                    mine_id=demo_mine.id,
                    department_id=depts[d_code].id,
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
                            title=f"[DEMO] Statutory Evidence Log — {req_code}",
                            notes="Demonstration verification register attached for compliance workflow testing.",
                        )
                    )
                created["compliance_records"] += 1
            comp_records[req_code] = rec
        db.flush()

        # 8c. Twenty-Four Realistic Coal-Mining Incidents across 7 days & all lifecycle stages
        incident_specs = [
            ("INC-DEMO-001", "Loose roof bolt bearing plate at Seam III NW Junction 4", "roof_fall_risk", "critical", "urgent", "action_required", "DEMO-EXT", "DEMO-SEAM3-NW", u_wrk, u_sup, None, 0.25),
            ("INC-DEMO-002", "Elevated CH4 reading (1.32%) detected near Seam III face", "gas_exposure", "critical", "urgent", "investigation", "DEMO-ENV", "DEMO-SEAM3-NW", u_env, u_saf, None, 0.4),
            ("INC-DEMO-003", "High-visibility vest absent during shift change at Shaft 1", "ppe_violation", "medium", "medium", "resolved", "DEMO-SAF", "DEMO-SHAFT1-IN", u_saf, u_sup, u_saf, 0.8),
            ("INC-DEMO-004", "Overheated idler roller on Level-2 belt conveyor drift", "fire_hazard", "high", "high", "pending_verification", "DEMO-MNT", "DEMO-CONV-L2", u_wrk, u_sup, None, 1.0),
            ("INC-DEMO-005", "Unattended trailing cable splice in wet haulage gallery", "electrical_hazard", "high", "high", "assigned", "DEMO-MNT", "DEMO-CONV-L2", u_saf, u_sup, None, 1.2),
            ("INC-DEMO-006", "Respirable dust spike above 2.0 mg/m3 at transfer chute", "environmental_violation", "high", "high", "action_required", "DEMO-ENV", "DEMO-CONV-L2", u_env, u_sup, None, 1.5),
            ("INC-DEMO-007", "Missing safety helmet chin strap reported at Intake Shaft", "ppe_violation", "low", "low", "closed", "DEMO-SAF", "DEMO-SHAFT1-IN", u_wrk, u_sup, u_saf, 1.8),
            ("INC-DEMO-008", "Unauthorized entry past barricaded Bench B4 blasting perimeter", "unauthorized_access", "critical", "urgent", "under_review", "DEMO-EXT", "DEMO-OC-B4", u_saf, None, None, 2.0),
            ("INC-DEMO-009", "Hydraulic hose leak on roof-bolting jumbo unit #2", "equipment_failure", "medium", "high", "resolved", "DEMO-MNT", "DEMO-SEAM3-NW", u_sup, u_sup, u_saf, 2.3),
            ("INC-DEMO-010", "Minor ankle sprain near wet loading ramp walkway", "worker_injury", "medium", "high", "closed", "DEMO-SAF", "DEMO-SHAFT1-IN", u_wrk, u_saf, u_mgr, 2.7),
            ("INC-DEMO-011", "Blocked fire extinguisher cabinet at Surface Substation", "fire_hazard", "medium", "medium", "closed", "DEMO-MNT", "DEMO-SUB-SURF", u_saf, u_sup, u_saf, 3.0),
            ("INC-DEMO-012", "Broken ventilation brattice curtain in Return Airway Gallery B", "unsafe_working_conditions", "high", "high", "pending_verification", "DEMO-ENV", "DEMO-VENT-RET2", u_env, u_sup, None, 3.2),
            ("INC-DEMO-013", "Conveyor emergency pull-cord switch sluggish response", "equipment_hazard", "high", "high", "resolved", "DEMO-MNT", "DEMO-CONV-L2", u_wrk, u_sup, u_saf, 3.6),
            ("INC-DEMO-014", "Haul road dust suppression water tanker delay on Bench B4", "environmental_violation", "medium", "medium", "closed", "DEMO-ENV", "DEMO-OC-B4", u_env, u_sup, u_env, 4.0),
            ("INC-DEMO-015", "Defective cap-lamp battery clip flagged at Lamp Room issue", "worker_reported", "low", "low", "resolved", "DEMO-SAF", "DEMO-SUB-SURF", u_wrk, u_sup, u_saf, 4.3),
            ("INC-DEMO-016", "Improper stacking of timber props near Seam III trackway", "unsafe_working_conditions", "medium", "medium", "closed", "DEMO-EXT", "DEMO-SEAM3-NW", u_saf, u_sup, u_saf, 4.7),
            ("INC-DEMO-017", "Safety footwear sole separation reported by loader crew", "ppe_violation", "low", "medium", "closed", "DEMO-SAF", "DEMO-SEAM3-NW", u_wrk, u_sup, u_saf, 5.0),
            ("INC-DEMO-018", "Temporary CO rise (29 ppm) during auxiliary fan switchover", "gas_exposure", "high", "high", "resolved", "DEMO-ENV", "DEMO-VENT-RET2", u_env, u_sup, u_env, 5.2),
            ("INC-DEMO-019", "Loose guardrail stanchion along Shaft 1 man-riding platform", "unsafe_working_conditions", "high", "high", "closed", "DEMO-SAF", "DEMO-SHAFT1-IN", u_saf, u_sup, u_mgr, 5.5),
            ("INC-DEMO-020", "Dumper reverse-alarm horn malfunction on Opencast Bench B4", "equipment_failure", "high", "high", "reported", "DEMO-EXT", "DEMO-OC-B4", u_wrk, None, None, 5.8),
            ("INC-DEMO-021", "Uncovered floor drainage trench near Substation Bay 2", "unsafe_working_conditions", "medium", "medium", "reported", "DEMO-MNT", "DEMO-SUB-SURF", u_wrk, None, None, 6.0),
            ("INC-DEMO-022", "Earth-leakage indicator lamp flickering on Panel 3 feeder", "electrical_hazard", "high", "high", "investigation", "DEMO-MNT", "DEMO-SEAM3-NW", u_saf, u_sup, None, 6.2),
            ("INC-DEMO-023", "Gloves omitted while handling wire-rope sling at Shaft 1", "ppe_violation", "medium", "medium", "assigned", "DEMO-SAF", "DEMO-SHAFT1-IN", u_saf, u_sup, None, 6.4),
            ("INC-DEMO-024", "Loose side-wall scaling required near Return Airway bend", "roof_fall_risk", "high", "high", "under_review", "DEMO-EXT", "DEMO-VENT-RET2", u_wrk, u_saf, None, 6.6),
        ]
        incidents: dict[str, Incident] = {}
        for inc_no, title, cat, sev, prio, istatus, d_code, l_code, rep_u, asg_u, ver_u, days_ago in incident_specs:
            inc = db.scalar(select(Incident).where(Incident.incident_number == inc_no))
            if inc is None:
                rep_ts = now - timedelta(days=days_ago)
                res_ts = (rep_ts + timedelta(hours=8)) if istatus in {"resolved", "closed"} else None
                cls_ts = (rep_ts + timedelta(hours=14)) if istatus == "closed" else None
                inc = Incident(
                    incident_number=inc_no,
                    title=title,
                    description=f"[DEMO] Simulated coal-mine operational record at {locs[l_code].name} ({DEMO_MINE_CODE}).",
                    category=cat,
                    severity=sev,
                    priority=prio,
                    status=istatus,
                    mine_id=demo_mine.id,
                    department_id=depts[d_code].id,
                    location_id=locs[l_code].id,
                    reported_by=rep_u.id,
                    assigned_to=asg_u.id if asg_u else None,
                    verified_by=ver_u.id if ver_u else None,
                    investigation_notes=(
                        "Safety Officer verified site condition and recorded root-cause notes."
                        if istatus not in {"reported", "under_review"}
                        else None
                    ),
                    resolution_summary=(
                        "Corrective controls verified on site and shift crew briefed."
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
                        notes="[DEMO] Initial hazard report logged.",
                    )
                )
                if asg_u:
                    db.add(
                        IncidentAssignment(
                            incident_id=inc.id,
                            assigned_to=asg_u.id,
                            assigned_by=u_saf.id,
                            assignment_role="supervisor",
                            notes="[DEMO] Assigned for field verification and remediation.",
                        )
                    )
                if istatus != "reported":
                    db.add(
                        IncidentHistory(
                            incident_id=inc.id,
                            changed_by=(ver_u or u_saf).id,
                            previous_status="reported",
                            new_status=istatus,
                            action=f"status_{istatus}",
                            notes=f"[DEMO] Workflow progressed to {istatus}.",
                        )
                    )
                created["incidents"] += 1
            incidents[inc_no] = inc
        db.flush()

        # 8d. Sixteen Clearly Labelled Demo AI Safety Events (AI-DEMO-001..016)
        ai_specs = [
            ("AI-DEMO-001", "CAM-SH1-GATE", ["person"], True, "[DEMO] Personnel detected near Shaft 1 gate — officer PPE verification requested", 0.91, "confirmed_violation", "DEMO-SHAFT1-IN", "INC-DEMO-003"),
            ("AI-DEMO-002", "CAM-CONV-02", ["person"], True, "[DEMO] Personnel proximity near moving Level-2 conveyor belt", 0.87, "pending_review", "DEMO-CONV-L2", None),
            ("AI-DEMO-003", "CAM-OC-B4", ["truck", "person"], True, "[DEMO] Pedestrian detected inside heavy dumper haul zone on Bench B4", 0.93, "confirmed_violation", "DEMO-OC-B4", "INC-DEMO-008"),
            ("AI-DEMO-004", "CAM-SH1-GATE", ["person"], False, "[DEMO] Routine shift entry — verified compliant by officer", 0.88, "verified_safe", "DEMO-SHAFT1-IN", None),
            ("AI-DEMO-005", "CAM-SUB-01", ["person"], True, "[DEMO] Unscheduled entry near Surface Substation bay", 0.79, "pending_review", "DEMO-SUB-SURF", None),
            ("AI-DEMO-006", "CAM-OC-B4", ["truck"], False, "[DEMO] Normal haul truck passage verified safe", 0.85, "verified_safe", "DEMO-OC-B4", None),
            ("AI-DEMO-007", "CAM-CONV-02", ["person"], True, "[DEMO] Worker near transfer chute during dust spike window", 0.82, "pending_review", "DEMO-CONV-L2", None),
            ("AI-DEMO-008", "CAM-SEAM3-01", ["person"], True, "[DEMO] Low-light underground detection near Seam III junction", 0.68, "dismissed", "DEMO-SEAM3-NW", None),
            ("AI-DEMO-009", "CAM-SH1-GATE", ["person"], True, "[DEMO] Crew member flagged for chin-strap manual check", 0.84, "confirmed_violation", "DEMO-SHAFT1-IN", "INC-DEMO-007"),
            ("AI-DEMO-010", "CAM-OC-B4", ["truck", "car"], False, "[DEMO] Escort jeep accompanying haul truck — verified safe", 0.76, "verified_safe", "DEMO-OC-B4", None),
            ("AI-DEMO-011", "CAM-SUB-01", ["person"], True, "[DEMO] Electrical room check — pending supervisor review", 0.81, "pending_review", "DEMO-SUB-SURF", None),
            ("AI-DEMO-012", "CAM-VENT-02", ["person"], False, "[DEMO] Scheduled ventilation door patrol verified safe", 0.74, "verified_safe", "DEMO-VENT-RET2", None),
            ("AI-DEMO-013", "CAM-CONV-02", ["person"], True, "[DEMO] Conveyor guard inspection zone entry", 0.89, "pending_review", "DEMO-CONV-L2", None),
            ("AI-DEMO-014", "CAM-OC-B4", ["truck", "person"], True, "[DEMO] Blind-spot proximity alert at Bench B4 loading ramp", 0.94, "pending_review", "DEMO-OC-B4", None),
            ("AI-DEMO-015", "CAM-SH1-GATE", ["person"], False, "[DEMO] False positive shadow reflection dismissed", 0.54, "dismissed", "DEMO-SHAFT1-IN", None),
            ("AI-DEMO-016", "CAM-SEAM3-01", ["person"], True, "[DEMO] Post-bolting crew clearance check pending review", 0.83, "pending_review", "DEMO-SEAM3-NW", None),
        ]
        for idx, (ev_code, cam, classes, vflag, summary, conf, rstatus, l_code, link_inc_no) in enumerate(ai_specs):
            ev = db.scalar(select(AIDetectionEvent).where(AIDetectionEvent.event_code == ev_code))
            if ev is None:
                det_ts = now - timedelta(hours=(16 - idx) * 6)
                ev = AIDetectionEvent(
                    event_code=ev_code,
                    source_type="demo_simulation",
                    camera_label=cam,
                    model_name="yolov8n.onnx [DEMO SIMULATION]",
                    model_version="demo-sim-v1",
                    media_path=f"demo/{ev_code.lower()}.jpg",
                    annotated_media_path=None,
                    mine_id=demo_mine.id,
                    location_id=locs[l_code].id,
                    uploaded_by=u_saf.id,
                    reviewed_by=(u_saf.id if rstatus != "pending_review" else None),
                    detections_json=[
                        {"class_name": c, "confidence": conf, "bbox": [120, 80, 320, 410], "demo": True}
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

        # 8e. Fifteen Corrective Actions (CA-DEMO-001..015) obeying strict separation of duties
        ca_specs = [
            ("CA-DEMO-001", "Install auxiliary resin roof bolts at Seam III Junction 4", "incident", "INC-DEMO-001", None, "DEMO-EXT", u_sup, u_saf, None, "urgent", "in_progress", 1),
            ("CA-DEMO-002", "Increase auxiliary booster fan airflow in Seam III NW", "environmental", "INC-DEMO-002", None, "DEMO-ENV", u_sup, u_env, None, "urgent", "in_progress", -1),  # overdue
            ("CA-DEMO-003", "Replace damaged hard-hat chin straps at Shaft 1", "compliance", None, "DEMO-CMR-R250", "DEMO-SAF", u_sup, u_cmp, None, "high", "assigned", 2),
            ("CA-DEMO-004", "Replace seized idler roller on Level-2 Conveyor Drift", "incident", "INC-DEMO-004", None, "DEMO-MNT", u_sup, u_saf, None, "high", "evidence_submitted", 1),
            ("CA-DEMO-005", "Re-insulate & elevate trailing cable in Level-2 Drift", "incident", "INC-DEMO-005", None, "DEMO-MNT", u_sup, u_saf, None, "high", "assigned", -2),  # overdue
            ("CA-DEMO-006", "Restore transfer chute water-mist spray nozzles", "environmental", "INC-DEMO-006", None, "DEMO-ENV", u_sup, u_env, None, "high", "in_progress", 2),
            ("CA-DEMO-007", "Re-tension ventilation brattice curtain in Return Airway B", "incident", "INC-DEMO-012", None, "DEMO-ENV", u_sup, u_env, None, "high", "evidence_submitted", 1),
            ("CA-DEMO-008", "Complete flameproof switchgear earth-leakage re-certification", "compliance", None, "DEMO-DGMS-EL01", "DEMO-MNT", u_sup, u_cmp, None, "urgent", "assigned", 3),
            ("CA-DEMO-009", "Issue replacement high-visibility vests & log shift briefing", "incident", "INC-DEMO-003", None, "DEMO-SAF", u_sup, u_saf, u_saf, "medium", "verified", -3),
            ("CA-DEMO-010", "Service hydraulic hose assembly on roof bolter #2", "incident", "INC-DEMO-009", None, "DEMO-MNT", u_sup, u_saf, u_mgr, "medium", "closed", -4),
            ("CA-DEMO-011", "Clear obstruction & inspect fire extinguisher at Substation", "incident", "INC-DEMO-011", None, "DEMO-MNT", u_sup, u_saf, u_saf, "medium", "closed", -5),
            ("CA-DEMO-012", "Calibrate Level-2 conveyor emergency pull-cord tension", "incident", "INC-DEMO-013", None, "DEMO-MNT", u_sup, u_saf, u_saf, "high", "verified", -2),
            ("CA-DEMO-013", "Reinforce Bench B4 blasting perimeter barricades & signage", "ai_detection", "INC-DEMO-008", None, "DEMO-EXT", u_sup, u_saf, None, "urgent", "assigned", 1),
            ("CA-DEMO-014", "Weld & anchor loose guardrail at Shaft 1 platform", "inspection", "INC-DEMO-019", None, "DEMO-SAF", u_sup, u_saf, u_mgr, "high", "closed", -6),
            ("CA-DEMO-015", "Repair dumper reverse-alarm horn & re-inspect vehicle", "inspection", "INC-DEMO-020", None, "DEMO-EXT", u_sup, u_saf, None, "high", "assigned", 2),
        ]
        cas: dict[str, CorrectiveAction] = {}
        for ca_code, title, src, inc_no, req_code, d_code, asg_u, crt_u, ver_u, prio, cstatus, due_days in ca_specs:
            ca = db.scalar(select(CorrectiveAction).where(CorrectiveAction.action_code == ca_code))
            if ca is None:
                due_ts = now + timedelta(days=due_days)
                ca = CorrectiveAction(
                    action_code=ca_code,
                    title=title,
                    description=f"[DEMO] Corrective remediation action assigned for {DEMO_MINE_CODE}.",
                    source_type=src,
                    incident_id=incidents[inc_no].id if inc_no else None,
                    compliance_record_id=comp_records[req_code].id if req_code else None,
                    mine_id=demo_mine.id,
                    department_id=depts[d_code].id,
                    assigned_to=asg_u.id,
                    created_by=crt_u.id,
                    verified_by=ver_u.id if ver_u else None,
                    priority=prio,
                    status=cstatus,
                    due_date=due_ts,
                    completed_at=(now - timedelta(days=1) if cstatus in {"evidence_submitted", "verified", "closed"} else None),
                    verified_at=(now - timedelta(hours=12) if cstatus in {"verified", "closed"} else None),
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
                            notes="[DEMO] Field work completed, safety test passed, and shift supervisor sign-off logged.",
                        )
                    )
                created["corrective_actions"] += 1
            cas[ca_code] = ca
        db.flush()

        # 8f. Six Demo Safety Inspections (INSP-DEMO-001..006)
        insp_specs = [
            ("INSP-DEMO-001", "Weekly Underground PPE & Cap-Lamp Audit", "ppe_compliance", "DEMO-SAF", "DEMO-SHAFT1-IN", u_saf, 1, "scheduled", None, None),
            ("INSP-DEMO-002", "Seam III Strata Control & Roof Bolting Audit", "workplace_safety", "DEMO-EXT", "DEMO-SEAM3-NW", u_saf, 0, "in_progress", None, None),
            ("INSP-DEMO-003", "Return Airway Ventilation & Dust Sampling Check", "environmental_inspection", "DEMO-ENV", "DEMO-VENT-RET2", u_env, -2, "completed", "minor_observations", "CA-DEMO-007"),
            ("INSP-DEMO-004", "Level-2 Belt Conveyor Guarding & Pull-Cord Check", "equipment_safety", "DEMO-MNT", "DEMO-CONV-L2", u_saf, -4, "completed", "violations_found", "CA-DEMO-012"),
            ("INSP-DEMO-005", "Surface Substation Flameproof Enclosure Audit", "operational_compliance", "DEMO-CMP", "DEMO-SUB-SURF", u_cmp, -5, "completed", "satisfactory", None),
            ("INSP-DEMO-006", "Opencast Bench B4 Haul Road & Vehicle Safety Check", "equipment_safety", "DEMO-EXT", "DEMO-OC-B4", u_saf, -1, "completed", "violations_found", "CA-DEMO-015"),
        ]
        for insp_code, title, cat, d_code, l_code, insp_u, sched_days, ista, overall, linked_ca_code in insp_specs:
            insp = db.scalar(select(Inspection).where(Inspection.inspection_code == insp_code))
            if insp is None:
                sched_ts = now + timedelta(days=sched_days)
                insp = Inspection(
                    inspection_code=insp_code,
                    title=title,
                    category=cat,
                    mine_id=demo_mine.id,
                    department_id=depts[d_code].id,
                    location_id=locs[l_code].id,
                    inspector_id=insp_u.id,
                    scheduled_at=sched_ts,
                    completed_at=(sched_ts + timedelta(hours=3) if ista == "completed" else None),
                    status=ista,
                    overall_result=overall,
                    summary_notes=("[DEMO] Inspection finalized with findings logged." if ista == "completed" else None),
                    is_demo=True,
                )
                db.add(insp)
                db.flush()
                db.add_all([
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Verify mandatory PPE, helmets, and reflective vests for all shift personnel",
                        sort_order=1,
                        status="pass" if ista == "completed" else "pending",
                    ),
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Check gas monitor calibration, ventilation doors, and emergency exits",
                        sort_order=2,
                        status=("fail" if overall == "violations_found" else ("pass" if ista == "completed" else "pending")),
                        remarks=("Minor non-conformance recorded for corrective action." if overall == "violations_found" else None),
                    ),
                    InspectionChecklist(
                        inspection_id=insp.id,
                        item_text="Verify statutory registers and shift handover logs on site",
                        sort_order=3,
                        status="pass" if ista == "completed" else "pending",
                    ),
                ])
                if linked_ca_code and linked_ca_code in cas:
                    db.add(
                        InspectionFinding(
                            inspection_id=insp.id,
                            title=f"[DEMO] Non-Conformance Logged ({linked_ca_code})",
                            description="Field observation escalated to corrective action workflow.",
                            severity="high",
                            is_violation=True,
                            corrective_action_id=cas[linked_ca_code].id,
                        )
                    )
                created["inspections"] += 1

        # 8g. Seed demo notifications (only if recipient has zero notifications yet, for idempotency)
        notif_specs = [
            (u_sup, "corrective_action_assigned", "high", "Action Assigned: CA-DEMO-001", "Install auxiliary resin roof bolts at Seam III Junction 4.", "corrective_action", str(cas["CA-DEMO-001"].id)),
            (u_saf, "incident_created", "critical", "Critical Incident: INC-DEMO-001", "Loose roof bolt bearing plate reported at Seam III NW Junction 4.", "incident", str(incidents["INC-DEMO-001"].id)),
            (u_env, "environmental_alert", "critical", "Simulated CH4 Spike: SIM-DHN-CH4-01", "Seam III NW Methane Monitor recorded 1.32 % v/v [SIMULATED].", "environmental_sensor", str(demo_mine.id)),
            (u_cmp, "compliance_review_due", "high", "Compliance Expired: DEMO-DGMS-EL01", "Flameproof switchgear earth-leakage certificate requires renewal.", "compliance_record", str(comp_records["DEMO-DGMS-EL01"].id)),
            (u_mgr, "corrective_action_overdue", "urgent", "Overdue Action Alert: CA-DEMO-002", "Booster fan airflow remediation in Seam III NW is past due.", "corrective_action", str(cas["CA-DEMO-002"].id)),
            (u_wrk, "incident_updated", "medium", "Incident Update: INC-DEMO-001", "Your reported hazard at Seam III NW is assigned for immediate re-bolting.", "incident", str(incidents["INC-DEMO-001"].id)),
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

    record_audit_log(
        db,
        user_id=None,
        action="demo_data_seeded",
        entity_type="mine",
        entity_id=str(demo_mine.id),
        new_state={"mine_code": DEMO_MINE_CODE, "include_demo_users": include_demo_users, "created": created},
        metadata={"via": "seed_demo_data"},
    )
    db.commit()

    any_created = any(v > 0 for v in created.values())
    return {
        "status": "seeded" if any_created else "already_seeded",
        "mine_code": demo_mine.code,
        "mine_id": str(demo_mine.id),
        "created": created,
    }


def _demo_user_predicate():
    return or_(
        User.email.ilike(f"%@{DEMO_EMAIL_DOMAIN}"),
        User.email.ilike(f"%@{LEGACY_DEMO_EMAIL_DOMAIN}"),
        User.employee_code.ilike(f"{DEMO_EMP_PREFIX}%"),
    )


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

    # Demo compliance requirements: ONLY DEMO-* codes with zero remaining non-demo compliance records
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

    # Check which demo users have zero FK references in remaining non-demo operational rows
    removable_user_ids = []
    skipped_demo_users = []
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
        # Also protect if demo user uploaded any attachment linked to non-demo entities
        demo_entity_str_ids = {str(x) for x in (demo_inc_ids + demo_ca_ids + demo_comp_ids + demo_insp_ids)}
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

    # Execute deletion in strict FK dependency order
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
            entity_id=DEMO_MINE_CODE,
            new_state=summary["counts"],
            metadata={"via": "cleanup_demo_data"},
        )

    db.commit()
    return summary
