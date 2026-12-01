"""Automated tests for Phase 4 AI PPE & Safety Monitoring."""

from pathlib import Path
from types import SimpleNamespace
import uuid

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.ai import detector as detector_mod
from app.ai.detector import (
    DetectionResult,
    SafetyVisionDetector,
    infer_incident_category_from_detections,
    safety_detector,
)
from app.core.database import Base, get_db
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import (
    Department,
    Incident,
    Mine,
    MineLocation,
    Notification,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from app.services.storage_service import storage_service

TEST_BUS_IMAGE = Path(__file__).resolve().parents[1] / "storage" / "test_bus.jpg"
DEFAULT_ONNX_WEIGHTS = Path(__file__).resolve().parents[1] / "weights" / "yolov8n.onnx"


def _make_synthetic_jpeg(seed: int = 1) -> bytes:
    """Generate a valid in-memory JPEG so AI workflow tests work on a fresh GitHub clone."""
    img = np.full((320, 320, 3), (40 + seed * 10) % 255, dtype=np.uint8)
    cv2.rectangle(img, (40, 60), (220, 260), (200, 120, 30), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


def _seed_rbac(db):
    perms = {}
    for p in PERMISSION_DEFINITIONS:
        row = Permission(code=p["code"], name=p["name"], module=p["module"])
        db.add(row)
        db.flush()
        perms[p["code"]] = row
    roles = {}
    for r in ROLE_DEFINITIONS:
        row = Role(code=r["code"], name=r["name"], description=r["description"])
        db.add(row)
        db.flush()
        roles[r["code"]] = row
        for perm_code in ROLE_PERMISSION_MAP[r["code"]]:
            db.add(RolePermission(role_id=row.id, permission_id=perms[perm_code].id))
    db.flush()
    return roles


@pytest.fixture()
def ai_env(tmp_path, monkeypatch):
    db_file = tmp_path / "ai_monitoring.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(storage_service, "root", tmp_path / "storage")
    storage_service.root.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        roles = _seed_rbac(db)

        m1 = Mine(code="AI-M1", name="AI Mine One", mine_type="underground", state="Jharkhand", district="Dhanbad")
        m2 = Mine(code="AI-M2", name="AI Mine Two", mine_type="opencast", state="Odisha", district="Talcher")
        db.add_all([m1, m2])
        db.flush()

        d1 = Department(mine_id=m1.id, code="SAFE", name="Safety Dept")
        d2 = Department(mine_id=m2.id, code="OPS", name="Mine Two Ops")
        db.add_all([d1, d2])
        db.flush()

        l1 = MineLocation(mine_id=m1.id, department_id=d1.id, code="HAUL-01", name="Main Haulage Entry", zone_type="haulage", risk_classification="high")
        l2 = MineLocation(mine_id=m2.id, department_id=d2.id, code="PIT-02", name="Mine Two Pit", zone_type="extraction", risk_classification="medium")
        db.add_all([l1, l2])
        db.flush()

        pw = hash_password("TestPass!2026")

        def make_user(email, name, emp, role_code, mine_id=None, dept_id=None):
            u = User(
                email=email,
                password_hash=pw,
                full_name=name,
                employee_code=emp,
                status="active",
                is_verified=True,
                mine_id=mine_id,
                department_id=dept_id,
            )
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[role_code].id))
            return u

        users = {
            "super_admin": make_user("sa@example.com", "Super Admin", "EMP-SA", "super_admin"),
            "mine_manager": make_user("mgr@example.com", "Mine Manager", "EMP-MGR", "mine_manager", m1.id, d1.id),
            "safety_officer": make_user("safe@example.com", "Safety Officer", "EMP-SAF", "safety_officer", m1.id, d1.id),
            "site_supervisor": make_user("sup@example.com", "Site Supervisor", "EMP-SUP", "site_supervisor", m1.id, d1.id),
            "worker": make_user("wrk@example.com", "Miner One", "EMP-WRK", "worker", m1.id, d1.id),
            "mine2_safety": make_user("safe2@example.com", "Mine 2 Safety", "EMP-S2", "safety_officer", m2.id, d2.id),
        }
        db.commit()

        headers = {
            key: {"Authorization": f"Bearer {create_access_token(str(u.id), [key if key != 'mine2_safety' else 'safety_officer'])}"}
            for key, u in users.items()
        }
        ids = {
            "m1": str(m1.id),
            "m2": str(m2.id),
            "l1": str(l1.id),
            "l2": str(l2.id),
            "users": {k: str(v.id) for k, v in users.items()},
        }

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield {"client": TestClient(app), "headers": headers, "ids": ids, "SessionLocal": SessionLocal}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_category_inference_and_custom_onnx_class_loader(tmp_path):
    # Honest category inference without faking PPE violations on COCO classes
    assert infer_incident_category_from_detections(["person", "bus"], False) == "equipment_hazard"
    assert infer_incident_category_from_detections(["person"], False) == "unsafe_working_conditions"
    assert infer_incident_category_from_detections(["no_helmet", "person"], True) == "ppe_violation"
    assert infer_incident_category_from_detections(["smoke", "person"], True) == "fire_hazard"

    # Sidecar .classes.txt loading for custom ONNX PPE models
    fake_onnx = tmp_path / "custom_ppe.onnx"
    fake_onnx.write_bytes(b"placeholder")
    (tmp_path / "custom_ppe.classes.txt").write_text("helmet\nno_helmet\nvest\nno_vest\n", encoding="utf-8")
    det = SafetyVisionDetector()
    loaded = det._load_custom_onnx_classes(fake_onnx)
    assert loaded == ["helmet", "no_helmet", "vest", "no_vest"]


def test_missing_model_weights_handled_gracefully(ai_env, monkeypatch):
    """On a fresh GitHub clone without ONNX binaries, model-info reports unavailable and /analyze returns 503."""
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    monkeypatch.setattr(
        detector_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_PATH="nonexistent_model.onnx",
            AI_PPE_MODEL_PATH="",
            AI_PPE_CLASSES="",
            AI_CONFIDENCE_THRESHOLD=0.35,
            AI_DEDUP_WINDOW_SECONDS=300,
        ),
    )
    orig_loaded = safety_detector._loaded_path
    orig_onnx = safety_detector._onnx_net
    orig_pt = safety_detector._pt_model
    safety_detector._loaded_path = None
    safety_detector._onnx_net = None
    safety_detector._pt_model = None
    try:
        info = client.get("/api/v1/ai-monitoring/model-info", headers=h["safety_officer"])
        assert info.status_code == 200
        assert info.json()["model_available"] is False
        assert info.json()["ppe_detection_capable"] is False

        res = client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"], "location_id": ids["l1"]},
            files={"file": ("frame.jpg", _make_synthetic_jpeg(2), "image/jpeg")},
            headers=h["safety_officer"],
        )
        assert res.status_code == 503
        assert "not provisioned" in res.json()["detail"].lower()
        # Orphan upload must be cleaned up on 503
        uploads_dir = storage_service.root / "ai_uploads"
        remaining = list(uploads_dir.glob("*")) if uploads_dir.exists() else []
        assert remaining == []
    finally:
        safety_detector._loaded_path = orig_loaded
        safety_detector._onnx_net = orig_onnx
        safety_detector._pt_model = orig_pt


def test_ai_workflow_dedup_review_escalation_and_rbac_clone_safe(ai_env, monkeypatch):
    """Full AI workflow, dedup, review, escalation & RBAC test without requiring ignored local fixtures."""
    img_bytes = _make_synthetic_jpeg(1)
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    def _mock_analyze_image(_path, conf_threshold=None):
        thr = 0.35 if conf_threshold is None else float(conf_threshold)
        all_dets = [
            {"class_name": "person", "confidence": 0.91, "bbox": {"x1": 10, "y1": 20, "x2": 100, "y2": 200}},
            {"class_name": "bus", "confidence": 0.84, "bbox": {"x1": 110, "y1": 30, "x2": 280, "y2": 220}},
            {"class_name": "person", "confidence": 0.52, "bbox": {"x1": 200, "y1": 40, "x2": 260, "y2": 190}},
        ]
        filtered = [d for d in all_dets if d["confidence"] >= thr]
        classes = sorted({d["class_name"] for d in filtered})
        rel, _ = storage_service.save_bytes(img_bytes, "ai_annotated", "mock_annotated.jpg")
        return DetectionResult(
            model_name="yolov8n.onnx",
            model_version="opencv_dnn_onnx",
            model_license="AGPL-3.0 (Ultralytics)",
            supported_classes=["bus", "car", "person", "truck"],
            limitations_notice="Mocked COCO baseline for clone-safe CI.",
            detections=filtered,
            detected_classes=classes,
            violation_flag=("person" in classes and "bus" in classes),
            violation_summary="Personnel near heavy vehicle — review required.",
            max_confidence=max((d["confidence"] for d in filtered), default=0.0),
            annotated_media_path=rel,
            confidence_threshold_used=thr,
            frames_sampled=1,
        )

    monkeypatch.setattr(safety_detector, "analyze_image", _mock_analyze_image)

    # 1. Model info discloses truthful COCO capabilities
    info = client.get("/api/v1/ai-monitoring/model-info", headers=h["safety_officer"])
    assert info.status_code == 200
    assert info.json()["ppe_model_configured"] is False
    assert "person" in info.json()["supported_default_classes"]

    # 2. Cross-mine location and invalid confidence threshold rejected
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"], "location_id": ids["l2"]},
            files={"file": ("frame.jpg", img_bytes, "image/jpeg")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"], "confidence_threshold": "0.99"},
            files={"file": ("frame.jpg", img_bytes, "image/jpeg")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # 3. Analyze detects person + bus and writes annotated media
    res1 = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "camera_label": "CAM-HAUL-01",
            "confidence_threshold": "0.35",
        },
        files={"file": ("frame.jpg", img_bytes, "image/jpeg")},
        headers=h["site_supervisor"],
    )
    assert res1.status_code == 201, res1.text
    body1 = res1.json()
    assert body1["deduplicated"] is False
    ev1 = body1["event"]
    ev1_id = ev1["id"]
    assert "person" in ev1["detected_classes"]
    assert "bus" in ev1["detected_classes"]
    assert ev1["violation_flag"] is True
    assert ev1["annotated_media_path"] is not None

    # 4. Identical upload to same mine/location/camera within dedup window is deduplicated
    res_dup = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "camera_label": "CAM-HAUL-01",
        },
        files={"file": ("frame.jpg", img_bytes, "image/jpeg")},
        headers=h["site_supervisor"],
    )
    assert res_dup.status_code == 201
    assert res_dup.json()["deduplicated"] is True
    assert res_dup.json()["event"]["id"] == ev1_id

    # Higher confidence cutoff with allow_duplicate=true yields fewer detections than 0.35
    res_high_conf = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "camera_label": "CAM-HAUL-01",
            "confidence_threshold": "0.88",
            "allow_duplicate": "true",
        },
        files={"file": ("frame.jpg", img_bytes, "image/jpeg")},
        headers=h["site_supervisor"],
    )
    assert res_high_conf.status_code == 201
    assert res_high_conf.json()["deduplicated"] is False
    assert len(res_high_conf.json()["event"]["detections"]) < len(ev1["detections"])

    # 5. Review & escalate to Incident with assigned supervisor (no hardcoded ppe_violation!)
    assert (
        client.post(
            f"/api/v1/ai-monitoring/events/{ev1_id}/review",
            json={
                "review_status": "confirmed_violation",
                "create_incident": True,
                "assigned_to": ids["users"]["mine2_safety"],
            },
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    rev = client.post(
        f"/api/v1/ai-monitoring/events/{ev1_id}/review",
        json={
            "review_status": "confirmed_violation",
            "review_notes": "Confirmed personnel walking too close to moving haulage bus.",
            "create_incident": True,
            "incident_severity": "critical",
            "assigned_to": ids["users"]["site_supervisor"],
        },
        headers=h["safety_officer"],
    )
    assert rev.status_code == 200, rev.text
    rev_body = rev.json()
    inc_id = rev_body["created_incident_id"]
    assert inc_id is not None
    assert rev_body["event"]["linked_incident_id"] == inc_id
    assert rev_body["event"]["linked_incident_category"] == "equipment_hazard"
    assert rev_body["event"]["linked_assignee_name"] == "Site Supervisor"

    with ai_env["SessionLocal"]() as db:
        inc = db.scalar(select(Incident).where(Incident.ai_detection_event_id == uuid.UUID(ev1_id)))
        assert inc is not None
        assert inc.category == "equipment_hazard"
        assert str(inc.assigned_to) == ids["users"]["site_supervisor"]
        notified = {
            str(n.user_id)
            for n in db.scalars(select(Notification).where(Notification.entity_id == inc_id)).all()
        }
        assert ids["users"]["mine_manager"] in notified
        assert ids["users"]["safety_officer"] in notified
        assert ids["users"]["site_supervisor"] in notified
        assert ids["users"]["worker"] not in notified

    # Re-reviewing same event does NOT create a second duplicate incident
    rev2 = client.post(
        f"/api/v1/ai-monitoring/events/{ev1_id}/review",
        json={
            "review_status": "confirmed_violation",
            "review_notes": "Additional verification note.",
            "create_incident": True,
        },
        headers=h["safety_officer"],
    )
    assert rev2.status_code == 200
    assert rev2.json()["created_incident_id"] == inc_id

    # 6. Event detail, filtering & cross-mine RBAC guards
    ev_detail = client.get(f"/api/v1/ai-monitoring/events/{ev1_id}", headers=h["safety_officer"])
    assert ev_detail.status_code == 200
    assert ev_detail.json()["linked_incident_id"] == inc_id

    assert client.get(f"/api/v1/ai-monitoring/events/{ev1_id}", headers=h["mine2_safety"]).status_code == 403
    assert client.get(f"/api/v1/ai-monitoring/events?mine_id={ids['m2']}", headers=h["safety_officer"]).status_code == 403

    filtered = client.get(
        "/api/v1/ai-monitoring/events?review_status=confirmed_violation&violation_only=true&search=CAM-HAUL",
        headers=h["safety_officer"],
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == ev1_id


def test_real_onnx_inference_when_local_weights_available(ai_env):
    """Runs real OpenCV DNN YOLOv8n inference when local weights exist; skips cleanly on fresh GitHub clones."""
    if not DEFAULT_ONNX_WEIGHTS.exists():
        pytest.skip("Optional local backend/weights/yolov8n.onnx not provisioned (excluded from Git).")

    img_bytes = TEST_BUS_IMAGE.read_bytes() if TEST_BUS_IMAGE.exists() else _make_synthetic_jpeg(3)
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    res = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "camera_label": "CAM-ONNX-REAL",
            "confidence_threshold": "0.35",
        },
        files={"file": ("sample.jpg", img_bytes, "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert res.status_code == 201, res.text
    ev = res.json()["event"]
    assert ev["annotated_media_path"] is not None
    if TEST_BUS_IMAGE.exists():
        assert "person" in ev["detected_classes"]
        assert "bus" in ev["detected_classes"]
