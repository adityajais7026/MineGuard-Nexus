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
from app.ai import provision as provision_mod
from app.ai.detector import (
    DetectionResult,
    ModelIncompatibleError,
    ModelNotProvisionedError,
    SafetyVisionDetector,
    infer_incident_category_from_detections,
    safety_detector,
)
from app.ai.violation_analyzer import (
    NO_VIOLATIONS_TEXT,
    PENDING_VERIFICATION_LABEL,
    UNABLE_TO_DETERMINE_TEXT,
    analyze_safety_violations,
)
from app.core.database import Base, get_db
from app.core.rbac import PERMISSION_DEFINITIONS, ROLE_DEFINITIONS, ROLE_PERMISSION_MAP
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import (
    AIDetectionEvent,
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
    assert ev["violation_analysis"] is not None
    assert ev["violation_analysis"]["schema_version"] == "1.0"
    # Annotated media is retrievable through authenticated files endpoint
    media_res = client.get(f"/api/v1/files/ai-media/{ev['annotated_media_path']}", headers=h["safety_officer"])
    assert media_res.status_code == 200
    assert media_res.content.startswith(b"\xff\xd8\xff")
    # Cross-mine user is forbidden from retrieving AI media
    assert client.get(f"/api/v1/files/ai-media/{ev['annotated_media_path']}", headers=h["mine2_safety"]).status_code == 403
    if TEST_BUS_IMAGE.exists():
        assert "person" in ev["detected_classes"]
        assert "bus" in ev["detected_classes"]
        analysis = ev["violation_analysis"]
        assert analysis["overall_status"] == "violations_flagged"
        assert analysis["supported_violation_count"] >= 1
        assert any(
            f["rule_code"] == "equipment_person_proximity"
            and f["severity"] == "high"
            and f["review_status_label"] == PENDING_VERIFICATION_LABEL
            for f in analysis["findings"]
        )
        # COCO baseline must honestly flag PPE capability gap as manual review, never claim missing helmet
        assert any(
            f["rule_code"] == "ppe_model_capability_gap"
            and f["violation"] == UNABLE_TO_DETERMINE_TEXT
            and f["severity"] == "needs_review"
            for f in analysis["findings"]
        )
        assert not any("missing a safety helmet" in f["violation"].lower() for f in analysis["findings"])

        # Persisted in DB and returned intact in Event History
        hist = client.get("/api/v1/ai-monitoring/events", headers=h["safety_officer"])
        assert hist.status_code == 200
        matching = [item for item in hist.json()["items"] if item["id"] == ev["id"]]
        assert len(matching) == 1
        assert matching[0]["violation_analysis"]["overall_status"] == "violations_flagged"


def test_corrupt_incompatible_and_missing_pt_model_failures(ai_env, tmp_path, monkeypatch):
    """Corrupt ONNX, unsupported extension, class-count mismatch, and missing .pt all fail safely without fake results."""
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    # 1. Corrupt ONNX file on disk -> model-info reports incompatible, /analyze returns 503, no event persisted
    corrupt_onnx = tmp_path / "corrupt.onnx"
    corrupt_onnx.write_bytes(b"not-a-valid-onnx-protobuf-binary")
    monkeypatch.setattr(
        detector_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_PATH=str(corrupt_onnx),
            AI_PPE_MODEL_PATH="",
            AI_PPE_CLASSES="",
            AI_CONFIDENCE_THRESHOLD=0.35,
            AI_DEDUP_WINDOW_SECONDS=300,
        ),
    )
    safety_detector.reset_cache()
    try:
        info = client.get("/api/v1/ai-monitoring/model-info", headers=h["safety_officer"])
        assert info.status_code == 200
        assert info.json()["model_available"] is False
        assert info.json()["model_status"] == "incompatible"
        assert info.json()["load_error"]

        res = client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"], "location_id": ids["l1"]},
            files={"file": ("corrupt_test.jpg", _make_synthetic_jpeg(4), "image/jpeg")},
            headers=h["safety_officer"],
        )
        assert res.status_code == 503
        assert "incompatible" in res.json()["detail"].lower() or "failed to load" in res.json()["detail"].lower()
        with ai_env["SessionLocal"]() as db:
            assert db.scalars(select(AIDetectionEvent)).all() == []

        # 2. Missing .pt file raises ModelNotProvisionedError immediately (never auto-downloads via ultralytics)
        missing_pt = tmp_path / "missing_ppe.pt"
        monkeypatch.setattr(
            detector_mod,
            "get_settings",
            lambda: SimpleNamespace(
                AI_MODEL_PATH=str(missing_pt),
                AI_PPE_MODEL_PATH="",
                AI_PPE_CLASSES="",
                AI_CONFIDENCE_THRESHOLD=0.35,
                AI_DEDUP_WINDOW_SECONDS=300,
            ),
        )
        safety_detector.reset_cache()
        with pytest.raises(ModelNotProvisionedError):
            safety_detector._get_engine()

        # 3. Unsupported model file extension (.bin) raises ModelIncompatibleError
        bad_ext = tmp_path / "model.bin"
        bad_ext.write_bytes(b"binary")
        monkeypatch.setattr(
            detector_mod,
            "get_settings",
            lambda: SimpleNamespace(
                AI_MODEL_PATH=str(bad_ext),
                AI_PPE_MODEL_PATH="",
                AI_PPE_CLASSES="",
                AI_CONFIDENCE_THRESHOLD=0.35,
                AI_DEDUP_WINDOW_SECONDS=300,
            ),
        )
        safety_detector.reset_cache()
        with pytest.raises(ModelIncompatibleError):
            safety_detector._get_engine()

        # 4. ONNX output tensor class-count mismatch raises ModelIncompatibleError
        det = SafetyVisionDetector()
        fake_tensor = np.zeros((1, 4 + 5, 100), dtype=np.float32)  # 5 classes
        with pytest.raises(ModelIncompatibleError, match="does not match"):
            det._extract_yolo_predictions(fake_tensor, expected_classes=80)
        # Valid shape (1, 4 + 5, 100) with 5 configured classes succeeds cleanly
        norm_preds = det._extract_yolo_predictions(fake_tensor, expected_classes=5)
        assert norm_preds.shape == (100, 9)
    finally:
        safety_detector.reset_cache()


def test_invalid_corrupt_and_unsupported_media_uploads_rejected(ai_env, monkeypatch):
    """Unsupported MIME, disguised bytes, corrupt JPEG, unreadable MP4, and RBAC restrictions are handled cleanly."""
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    # Worker lacks ai_monitoring:upload permission -> 403
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"]},
            files={"file": ("worker.jpg", _make_synthetic_jpeg(5), "image/jpeg")},
            headers=h["worker"],
        ).status_code
        == 403
    )

    # Disallowed MIME type -> 400
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"]},
            files={"file": ("doc.pdf", b"%PDF-1.4 content", "application/pdf")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # Magic bytes mismatch -> 400
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"]},
            files={"file": ("fake.jpg", b"not-a-jpeg", "image/jpeg")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # Empty file -> 400
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"]},
            files={"file": ("empty.jpg", b"", "image/jpeg")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # Stub _get_engine so decode errors are tested without needing real weights on CI
    monkeypatch.setattr(
        safety_detector,
        "_get_engine",
        lambda: ("opencv_dnn_onnx", "yolov8n.onnx", False, None, sorted(detector_mod.COCO_MONITORED_CLASSES)),
    )

    # Corrupt JPEG (valid header, invalid body) -> 422 and no event persisted
    corrupt_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01corrupted_jpeg_payload"
    r_bad_img = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"]},
        files={"file": ("broken.jpg", corrupt_jpg, "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert r_bad_img.status_code == 422
    assert "decode" in r_bad_img.json()["detail"].lower()

    # Corrupt / undecodable MP4 (valid ftyp box, invalid video stream) -> 422, NEVER pretends video was analyzed
    corrupt_mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2corrupted_stream_bytes"
    r_bad_vid = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"]},
        files={"file": ("broken.mp4", corrupt_mp4, "video/mp4")},
        headers=h["safety_officer"],
    )
    assert r_bad_vid.status_code == 422
    assert "video" in r_bad_vid.json()["detail"].lower()

    # Zero events persisted and zero orphan uploads left behind
    with ai_env["SessionLocal"]() as db:
        assert db.scalars(select(AIDetectionEvent)).all() == []
    uploads_dir = storage_service.root / "ai_uploads"
    assert (list(uploads_dir.glob("*")) if uploads_dir.exists() else []) == []


def test_real_mp4_video_decode_and_controlled_inference_flow(ai_env, tmp_path, monkeypatch):
    """Valid MP4 clip is decoded by OpenCV, passed through inference, and persists analysis & preview."""
    mp4_path = tmp_path / "mine_clip.mp4"
    vw = cv2.VideoWriter(str(mp4_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (320, 240))
    assert vw.isOpened()
    for i in range(6):
        frame = np.full((240, 320, 3), (30 + i * 25) % 255, dtype=np.uint8)
        cv2.rectangle(frame, (50, 40), (140, 210), (200, 140, 40), -1)
        vw.write(frame)
    vw.release()
    mp4_bytes = mp4_path.read_bytes()

    ppe_classes = ["person", "helmet", "no_helmet", "vest", "no_vest"]
    monkeypatch.setattr(
        safety_detector,
        "_get_engine",
        lambda: ("opencv_dnn_onnx", "ppe_custom.onnx", True, ppe_classes, ppe_classes),
    )
    monkeypatch.setattr(
        safety_detector,
        "get_model_metadata",
        lambda: {
            "model_name": "ppe_custom.onnx",
            "license": "Apache-2.0 (Test PPE)",
            "supported_default_classes": ppe_classes,
            "limitations_notice": "Controlled PPE inference test.",
            "ppe_model_configured": True,
            "model_available": True,
        },
    )

    def _controlled_infer(image_bgr, _conf_threshold, is_ppe=False, custom_classes=None, frame_index=None):
        dets = [
            {
                "class_name": "person",
                "confidence": 0.92,
                "bbox": {"x1": 50.0, "y1": 40.0, "x2": 140.0, "y2": 210.0},
                **({"frame_index": frame_index} if frame_index is not None else {}),
            },
            {
                "class_name": "no_helmet",
                "confidence": 0.86,
                "bbox": {"x1": 65.0, "y1": 40.0, "x2": 120.0, "y2": 85.0},
                **({"frame_index": frame_index} if frame_index is not None else {}),
            },
            {
                "class_name": "vest",
                "confidence": 0.89,
                "bbox": {"x1": 58.0, "y1": 90.0, "x2": 132.0, "y2": 165.0},
                **({"frame_index": frame_index} if frame_index is not None else {}),
            },
        ]
        return dets, image_bgr.copy()

    monkeypatch.setattr(safety_detector, "_infer_bgr_onnx", _controlled_infer)

    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    res = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"], "location_id": ids["l1"], "camera_label": "CAM-VID-01"},
        files={"file": ("mine_clip.mp4", mp4_bytes, "video/mp4")},
        headers=h["safety_officer"],
    )
    assert res.status_code == 201, res.text
    ev = res.json()["event"]
    assert ev["source_type"] == "video_upload"
    assert ev["annotated_media_path"] is not None
    assert ev["violation_flag"] is True
    analysis = ev["violation_analysis"]
    assert analysis["overall_status"] == "violations_flagged"
    assert analysis["frames_sampled"] >= 1
    assert any(
        f["finding_type"] == "supported_violation"
        and f["violation"] == "Worker appears to be missing a safety helmet."
        and f["severity"] == "high"
        and f["review_status_label"] == PENDING_VERIFICATION_LABEL
        for f in analysis["findings"]
    )

    # Confirm persisted analysis is returned on GET /events/{id} and syncs review status after officer decision
    rev = client.post(
        f"/api/v1/ai-monitoring/events/{ev['id']}/review",
        json={"review_status": "confirmed_violation", "create_incident": True},
        headers=h["safety_officer"],
    )
    assert rev.status_code == 200
    assert rev.json()["event"]["linked_incident_category"] == "ppe_violation"
    assert rev.json()["event"]["violation_analysis"]["findings"][0]["review_status"] == "confirmed_violation"


def test_grounded_safety_violation_analysis_accuracy_rules():
    """Verify spatial person-to-PPE attribution, ambiguity guards, positive-only non-assumption, and no-violation rules."""
    full_ppe_classes = ["person", "helmet", "no_helmet", "vest", "no_vest", "fire", "smoke", "truck"]

    # 1. Two distinct workers: Worker A wears helmet+vest, Worker B has no_helmet+vest.
    #    Worker A's helmet must NEVER be credited to Worker B, and ONLY Worker B is flagged.
    dets_two_workers = [
        {"class_name": "person", "confidence": 0.94, "bbox": {"x1": 40, "y1": 80, "x2": 140, "y2": 320}},
        {"class_name": "helmet", "confidence": 0.91, "bbox": {"x1": 60, "y1": 78, "x2": 120, "y2": 130}},
        {"class_name": "vest", "confidence": 0.89, "bbox": {"x1": 50, "y1": 135, "x2": 130, "y2": 230}},
        {"class_name": "person", "confidence": 0.93, "bbox": {"x1": 320, "y1": 80, "x2": 420, "y2": 320}},
        {"class_name": "no_helmet", "confidence": 0.88, "bbox": {"x1": 340, "y1": 80, "x2": 400, "y2": 130}},
        {"class_name": "vest", "confidence": 0.87, "bbox": {"x1": 330, "y1": 135, "x2": 410, "y2": 230}},
    ]
    res1 = analyze_safety_violations(
        dets_two_workers,
        supported_classes=full_ppe_classes,
        model_name="ppe_v1.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res1["overall_status"] == "violations_flagged"
    assert res1["supported_violation_count"] == 1
    assert res1["manual_review_count"] == 0
    f1 = res1["findings"][0]
    assert f1["violation"] == "Worker appears to be missing a safety helmet."
    assert f1["severity"] == "high"
    assert f1["review_status_label"] == PENDING_VERIFICATION_LABEL
    assert f1["evidence"]["person"]["bbox"]["x1"] == 320.0  # Attributed strictly to Worker B, not Worker A!
    assert f1["evidence"]["related_detections"][0]["class_name"] == "no_helmet"

    # 2. Ambiguous overlap: no_helmet box sits equally over two overlapping workers' head zones -> Needs review
    dets_ambiguous = [
        {"class_name": "person", "confidence": 0.90, "bbox": {"x1": 100, "y1": 80, "x2": 220, "y2": 320}},
        {"class_name": "person", "confidence": 0.89, "bbox": {"x1": 115, "y1": 80, "x2": 235, "y2": 320}},
        {"class_name": "no_helmet", "confidence": 0.85, "bbox": {"x1": 135, "y1": 82, "x2": 200, "y2": 130}},
    ]
    res2 = analyze_safety_violations(
        dets_ambiguous,
        supported_classes=["person", "helmet", "no_helmet"],
        model_name="ppe_v1.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res2["supported_violation_count"] == 0
    assert res2["overall_status"] == "manual_review_required"
    assert any(
        f["rule_code"] == "ppe_ambiguous_helmet"
        and f["violation"] == UNABLE_TO_DETERMINE_TEXT
        and f["severity"] == "needs_review"
        for f in res2["findings"]
    )

    # 3. Positive-only PPE model ('person', 'helmet' only): absence of helmet detection MUST NOT claim missing helmet!
    dets_pos_only = [
        {"class_name": "person", "confidence": 0.91, "bbox": {"x1": 100, "y1": 80, "x2": 200, "y2": 320}},
    ]
    res3 = analyze_safety_violations(
        dets_pos_only,
        supported_classes=["person", "helmet"],
        model_name="positive_only_ppe.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res3["supported_violation_count"] == 0
    assert res3["overall_status"] == "manual_review_required"
    assert res3["summary"] == UNABLE_TO_DETERMINE_TEXT
    assert res3["findings"][0]["severity"] == "needs_review"
    assert "missing a safety helmet" not in res3["findings"][0]["violation"].lower()

    # 4. Positive-only PPE model WITH matched helmet -> No violations detected (does NOT claim completely safe!)
    dets_compliant = [
        {"class_name": "person", "confidence": 0.91, "bbox": {"x1": 100, "y1": 80, "x2": 200, "y2": 320}},
        {"class_name": "helmet", "confidence": 0.89, "bbox": {"x1": 120, "y1": 80, "x2": 180, "y2": 130}},
    ]
    res4 = analyze_safety_violations(
        dets_compliant,
        supported_classes=["person", "helmet"],
        model_name="positive_only_ppe.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res4["overall_status"] == "no_violations_detected"
    assert res4["summary"] == NO_VIOLATIONS_TEXT
    assert res4["findings"] == []
    assert "does not certify that the scene is completely safe" in res4["disclaimer"].lower()

    # 5. Conflicting helmet + no_helmet on same worker -> Unable to determine
    dets_conflict = [
        {"class_name": "person", "confidence": 0.91, "bbox": {"x1": 100, "y1": 80, "x2": 200, "y2": 320}},
        {"class_name": "helmet", "confidence": 0.78, "bbox": {"x1": 120, "y1": 80, "x2": 180, "y2": 130}},
        {"class_name": "no_helmet", "confidence": 0.76, "bbox": {"x1": 122, "y1": 82, "x2": 178, "y2": 128}},
    ]
    res5 = analyze_safety_violations(
        dets_conflict,
        supported_classes=["person", "helmet", "no_helmet"],
        model_name="ppe_v1.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res5["supported_violation_count"] == 0
    assert res5["overall_status"] == "manual_review_required"
    assert res5["findings"][0]["rule_code"] == "ppe_conflicting_helmet"
    assert res5["findings"][0]["violation"] == UNABLE_TO_DETERMINE_TEXT

    # 6. Head-cropped or low-confidence negative PPE -> Unable to determine (Needs review)
    dets_cropped = [
        {"class_name": "person", "confidence": 0.85, "bbox": {"x1": 100, "y1": 0, "x2": 200, "y2": 260}},
        {"class_name": "no_helmet", "confidence": 0.80, "bbox": {"x1": 120, "y1": 0, "x2": 180, "y2": 50}},
    ]
    res6 = analyze_safety_violations(
        dets_cropped,
        supported_classes=["person", "helmet", "no_helmet"],
        model_name="ppe_v1.onnx",
        conf_threshold=0.35,
        image_size=(640, 480),
    )
    assert res6["supported_violation_count"] == 0
    assert res6["findings"][0]["violation"] == UNABLE_TO_DETERMINE_TEXT
    assert res6["findings"][0]["severity"] == "needs_review"

    # 7. Unrelated / unsupported classes produce ZERO invented findings
    dets_unrelated = [
        {"class_name": "chair", "confidence": 0.92, "bbox": {"x1": 10, "y1": 20, "x2": 90, "y2": 120}},
        {"class_name": "backpack", "confidence": 0.88, "bbox": {"x1": 200, "y1": 100, "x2": 260, "y2": 180}},
    ]
    res7 = analyze_safety_violations(
        dets_unrelated,
        supported_classes=["chair", "backpack"],
        model_name="misc.onnx",
        conf_threshold=0.35,
    )
    assert res7["overall_status"] == "no_violations_detected"
    assert res7["summary"] == NO_VIOLATIONS_TEXT
    assert res7["findings"] == []


def test_verified_remote_model_provisioner_guards(tmp_path, monkeypatch):
    """Remote provisioner enforces HTTPS + valid SHA-256 and never accepts unverified or mismatched binaries."""
    # Rejects http://
    monkeypatch.setattr(
        provision_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_URL="http://insecure.example.com/model.onnx",
            AI_MODEL_SHA256="a" * 64,
            AI_MODEL_PATH=str(tmp_path / "model.onnx"),
            AI_PPE_MODEL_PATH="",
        ),
    )
    with pytest.raises(ValueError, match="https://"):
        provision_mod.provision_configured_model()

    # Rejects missing SHA-256
    monkeypatch.setattr(
        provision_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_URL="https://storage.example.com/model.onnx",
            AI_MODEL_SHA256="",
            AI_MODEL_PATH=str(tmp_path / "model.onnx"),
            AI_PPE_MODEL_PATH="",
        ),
    )
    with pytest.raises(ValueError, match="AI_MODEL_SHA256"):
        provision_mod.provision_configured_model()

    # Existing file matching SHA-256 returns immediately without network call
    existing = tmp_path / "verified.onnx"
    existing.write_bytes(b"verified-onnx-bytes")
    digest = provision_mod._file_sha256(existing)
    monkeypatch.setattr(
        provision_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_URL="https://storage.example.com/verified.onnx",
            AI_MODEL_SHA256=digest,
            AI_MODEL_PATH=str(existing),
            AI_PPE_MODEL_PATH="",
        ),
    )
    assert provision_mod.provision_configured_model() == existing


def test_no_detections_valid_result_camera_validation_legacy_rows_and_single_model_load(ai_env, monkeypatch):
    """Verify valid zero-detection results, camera_label length check, legacy list-row compatibility, and model caching."""
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    # 1. camera_label > 120 chars rejected with 400
    assert (
        client.post(
            "/api/v1/ai-monitoring/analyze",
            data={"mine_id": ids["m1"], "camera_label": "C" * 121},
            files={"file": ("cam.jpg", _make_synthetic_jpeg(6), "image/jpeg")},
            headers=h["safety_officer"],
        ).status_code
        == 400
    )

    # 2. Zero detections above cutoff is a valid 201 result -> 'No violations detected by the model.'
    monkeypatch.setattr(
        safety_detector,
        "_get_engine",
        lambda: ("opencv_dnn_onnx", "yolov8n.onnx", False, None, sorted(detector_mod.COCO_MONITORED_CLASSES)),
    )
    monkeypatch.setattr(
        safety_detector,
        "get_model_metadata",
        lambda: {
            "model_name": "yolov8n.onnx",
            "license": "AGPL-3.0 (Ultralytics YOLOv8 COCO)",
            "supported_default_classes": sorted(detector_mod.COCO_MONITORED_CLASSES),
            "limitations_notice": "Controlled zero-detection test.",
            "ppe_model_configured": False,
            "model_available": True,
        },
    )
    monkeypatch.setattr(
        safety_detector,
        "_infer_bgr_onnx",
        lambda image_bgr, _thr, is_ppe=False, custom_classes=None, frame_index=None: ([], image_bgr.copy()),
    )

    res_empty = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"], "location_id": ids["l1"], "camera_label": "CAM-EMPTY-01", "confidence_threshold": "0.50"},
        files={"file": ("empty_scene.jpg", _make_synthetic_jpeg(7), "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert res_empty.status_code == 201, res_empty.text
    ev = res_empty.json()["event"]
    assert ev["detections"] == []
    assert ev["violation_flag"] is False
    assert ev["violation_analysis"]["overall_status"] == "no_violations_detected"
    assert ev["violation_analysis"]["summary"] == NO_VIOLATIONS_TEXT
    assert ev["violation_analysis"]["confidence_threshold_used"] == 0.5

    # Confirm persisted in existing detections_json column (no extra DB column required)
    with ai_env["SessionLocal"]() as db:
        row = db.get(AIDetectionEvent, uuid.UUID(ev["id"]))
        assert isinstance(row.detections_json, dict)
        assert row.detections_json["schema_version"] == "2.0"
        assert row.detections_json["violation_analysis"]["overall_status"] == "no_violations_detected"

        # 3. Legacy list-formatted detections_json row still deserializes cleanly with grounded fallback analysis
        legacy = AIDetectionEvent(
            event_code="AI-LEGACY-001",
            source_type="demo_simulation",
            camera_label="CAM-LEGACY",
            model_name="yolov8n.onnx",
            model_version="legacy",
            media_path="demo/legacy.jpg",
            mine_id=uuid.UUID(ids["m1"]),
            location_id=uuid.UUID(ids["l1"]),
            uploaded_by=uuid.UUID(ids["users"]["safety_officer"]),
            detections_json=[{"class_name": "person", "confidence": 0.88, "bbox": {"x1": 10, "y1": 20, "x2": 110, "y2": 220}}],
            detected_classes=["person"],
            violation_flag=True,
            violation_summary="Legacy summary",
            max_confidence=0.88,
            review_status="pending_review",
            is_demo=True,
        )
        db.add(legacy)
        db.commit()
        legacy_id = str(legacy.id)

    leg_res = client.get(f"/api/v1/ai-monitoring/events/{legacy_id}", headers=h["safety_officer"])
    assert leg_res.status_code == 200
    assert len(leg_res.json()["detections"]) == 1
    assert leg_res.json()["violation_analysis"]["reconstructed_from_legacy_record"] is True
    assert leg_res.json()["violation_analysis"]["overall_status"] == "manual_review_required"

    # 4. Real local model loads ONCE and is cached across repeated _get_engine() calls
    if DEFAULT_ONNX_WEIGHTS.exists():
        det = SafetyVisionDetector()
        load_calls = 0
        orig_read = cv2.dnn.readNetFromONNX

        def _counting_read(path):
            nonlocal load_calls
            load_calls += 1
            return orig_read(path)

        monkeypatch.setattr(cv2.dnn, "readNetFromONNX", _counting_read)
        det._get_engine()
        det._get_engine()
        det._get_engine()
        assert load_calls == 1


def test_ppe_rules_unsupported_categories_mask_opt_in_and_oversized_upload(ai_env, monkeypatch):
    """Verify exact 10-class PPE mapping, unsupported-category rejection, opt-in mask rules, and 413 oversized uploads."""
    client = ai_env["client"]
    h = ai_env["headers"]
    ids = ai_env["ids"]

    ppe_classes = [
        "Hardhat",
        "Mask",
        "NO-Hardhat",
        "NO-Mask",
        "NO-Safety Vest",
        "Person",
        "Safety Cone",
        "Safety Vest",
        "machinery",
        "vehicle",
    ]
    monkeypatch.setattr(
        safety_detector,
        "_get_engine",
        lambda: ("opencv_dnn_onnx", "ppe-yolo26s.onnx", True, ppe_classes, ppe_classes),
    )
    monkeypatch.setattr(
        detector_mod,
        "get_settings",
        lambda: SimpleNamespace(
            AI_MODEL_PATH="yolov8n.onnx",
            AI_PPE_MODEL_PATH="ppe-yolo26s.onnx",
            AI_PPE_CLASSES=",".join(ppe_classes),
            AI_DEFAULT_REQUIRED_PPE="helmet,vest",
            AI_MODEL_LICENSE="AGPL-3.0 (VoxDroid/ppe-guard v2.0.1)",
            AI_CONFIDENCE_THRESHOLD=0.35,
            AI_DEDUP_WINDOW_SECONDS=300,
            MAX_UPLOAD_SIZE_MB=25,
        ),
    )

    # 1. Model metadata truthfully discloses supported (helmet, vest, mask) vs unsupported (gloves, boots, goggles)
    meta = client.get("/api/v1/ai-monitoring/model-info", headers=h["safety_officer"])
    assert meta.status_code == 200
    caps = meta.json()["capabilities"]
    assert caps["supported_ppe_categories"] == ["helmet", "vest", "mask"]
    assert caps["unsupported_ppe_categories"] == ["gloves", "boots", "goggles"]
    assert caps["default_required_ppe"] == ["helmet", "vest"]
    assert "does not detect" in meta.json()["limitations_notice"].lower()

    # 2. Requesting unsupported PPE category (gloves / boots) is rejected with 400
    bad_rule = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"], "location_id": ids["l1"], "required_ppe": "helmet,gloves"},
        files={"file": ("worker.jpg", _make_synthetic_jpeg(11), "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert bad_rule.status_code == 400
    assert "gloves" in bad_rule.json()["detail"].lower()
    assert "not supported" in bad_rule.json()["detail"].lower()

    # 3. Compliant worker with Hardhat + Safety Vest + NO-Mask:
    #    - Default required PPE (helmet,vest) produces ZERO noisy mask alerts and returns no_violations_detected
    #    - Explicit opt-in required_ppe=helmet,vest,mask flags ppe_missing_mask and bypasses stale dedup
    def _ppe_infer(image_bgr, _thr, is_ppe=False, custom_classes=None, frame_index=None):
        dets = [
            {"class_name": "Person", "confidence": 0.93, "bbox": {"x1": 60.0, "y1": 30.0, "x2": 220.0, "y2": 300.0}},
            {"class_name": "Hardhat", "confidence": 0.90, "bbox": {"x1": 95.0, "y1": 30.0, "x2": 180.0, "y2": 85.0}},
            {"class_name": "Safety Vest", "confidence": 0.91, "bbox": {"x1": 80.0, "y1": 95.0, "x2": 200.0, "y2": 205.0}},
            {"class_name": "NO-Mask", "confidence": 0.86, "bbox": {"x1": 115.0, "y1": 75.0, "x2": 165.0, "y2": 105.0}},
        ]
        return dets, image_bgr.copy()

    monkeypatch.setattr(safety_detector, "_infer_bgr_onnx", _ppe_infer)
    img_bytes = _make_synthetic_jpeg(12)

    r_default = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"], "location_id": ids["l1"], "camera_label": "CAM-PPE-01"},
        files={"file": ("worker_ok.jpg", img_bytes, "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert r_default.status_code == 201, r_default.text
    b_def = r_default.json()
    assert b_def["inference_status"] == "completed_with_detections"
    an_def = b_def["event"]["violation_analysis"]
    assert an_def["required_ppe_evaluated"] == ["helmet", "vest"]
    assert an_def["optional_ppe_not_required"] == ["mask"]
    assert an_def["unsupported_ppe_categories"] == ["gloves", "boots", "goggles"]
    assert an_def["overall_status"] == "no_violations_detected"
    assert an_def["findings"] == []
    # Raw NO-Mask detection is preserved honestly in detections
    assert "NO-Mask" in b_def["event"]["detected_classes"]

    r_mask_on = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={
            "mine_id": ids["m1"],
            "location_id": ids["l1"],
            "camera_label": "CAM-PPE-01",
            "required_ppe": "helmet,vest,mask",
        },
        files={"file": ("worker_ok.jpg", img_bytes, "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert r_mask_on.status_code == 201, r_mask_on.text
    assert r_mask_on.json()["deduplicated"] is False
    an_mask = r_mask_on.json()["event"]["violation_analysis"]
    assert an_mask["required_ppe_evaluated"] == ["helmet", "vest", "mask"]
    assert an_mask["overall_status"] == "violations_flagged"
    assert any(f["rule_code"] == "ppe_missing_mask" for f in an_mask["findings"])

    # 4. Oversized file exceeding MAX_UPLOAD_SIZE_MB rejected with HTTP 413
    monkeypatch.setattr(storage_service.settings, "MAX_UPLOAD_SIZE_MB", 1)
    oversized_jpg = b"\xff\xd8\xff\xe0" + (b"\x00" * (1024 * 1024 + 128))
    r_big = client.post(
        "/api/v1/ai-monitoring/analyze",
        data={"mine_id": ids["m1"]},
        files={"file": ("huge.jpg", oversized_jpg, "image/jpeg")},
        headers=h["safety_officer"],
    )
    assert r_big.status_code == 413
    assert "exceeds maximum allowed size" in r_big.json()["detail"].lower()


def test_batched_nms_preserves_overlapping_person_and_ppe_and_https_redirect_guard():
    """Verify class-aware NMS preserves overlapping Person + NO-Safety Vest boxes and provisioner blocks HTTP redirects."""
    # 1. Construct synthetic YOLO output tensor where Person (id=5) and NO-Safety Vest (id=4) overlap with IoU > 0.6
    #    Class-agnostic NMSBoxes would delete NO-Safety Vest; class-aware NMSBoxesBatched keeps BOTH.
    det = SafetyVisionDetector()
    classes = [
        "Hardhat", "Mask", "NO-Hardhat", "NO-Mask", "NO-Safety Vest",
        "Person", "Safety Cone", "Safety Vest", "machinery", "vehicle",
    ]
    fake_out = np.zeros((1, 4 + len(classes), 20), dtype=np.float32)
    # Anchor 0: Person at [100..260, 80..400] -> cx=180, cy=240, w=160, h=320, conf=0.92
    fake_out[0, 0:4, 0] = [180.0, 240.0, 160.0, 320.0]
    fake_out[0, 4 + 5, 0] = 0.92
    # Anchor 1: NO-Safety Vest at [108..252, 120..380] -> cx=180, cy=250, w=144, h=260, conf=0.84 (IoU with Person ~0.73)
    fake_out[0, 0:4, 1] = [180.0, 250.0, 144.0, 260.0]
    fake_out[0, 4 + 4, 1] = 0.84

    class _StubNet:
        def setInput(self, _blob):
            return None

        def forward(self):
            return fake_out

    det._onnx_net = _StubNet()
    frame = np.zeros((640, 640, 3), dtype=np.uint8)
    dets, _annotated = det._infer_bgr_onnx(frame, 0.35, is_ppe=True, custom_classes=classes)
    names = {d["class_name"] for d in dets}
    assert "Person" in names
    assert "NO-Safety Vest" in names
    assert infer_incident_category_from_detections(["NO-Safety Vest"], True) == "ppe_violation"

    # 2. HTTPS-only redirect handler blocks HTTP downgrade and URL sanitizer strips query tokens
    handler = provision_mod._HTTPSOnlyRedirectHandler()
    with pytest.raises(ValueError, match="non-HTTPS"):
        handler.redirect_request(None, None, 302, "Found", {}, "http://downgrade.example.com/model.onnx")
    assert (
        provision_mod._sanitize_url_for_log("https://r2.example.com/weights/ppe.onnx?X-Amz-Signature=secret123")
        == "https://r2.example.com/weights/ppe.onnx"
    )
