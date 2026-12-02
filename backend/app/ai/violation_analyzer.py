"""Deterministic, rule-grounded Safety Violation Analysis for AI Vision detections.

This module strictly separates raw object detections from inferred safety findings:
- Never invents violations for classes the active model cannot detect.
- Never treats the absence of a positive PPE detection (e.g., missing 'helmet' box)
  as proof that a worker lacks PPE.
- Associates PPE detections to individual workers using anatomical bounding-box zones
  with 1-to-1 matching and multi-person ambiguity checks so PPE is never attributed
  to the wrong worker.
- Reports 'Unable to determine—manual review required.' with severity 'Needs review'
  whenever evidence is uncertain, obscured, cropped, conflicting, or outside model scope.
- Reports 'No violations detected by the model.' when no supported violations or
  uncertain review triggers exist, without claiming the scene is completely safe.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

UNABLE_TO_DETERMINE_TEXT = "Unable to determine—manual review required."
NO_VIOLATIONS_TEXT = "No violations detected by the model."
NO_VIOLATIONS_DISCLAIMER = (
    "Automated analysis did not identify supported safety violations above the active confidence "
    "threshold. This does not certify that the scene is completely safe; operational supervision still applies."
)
PENDING_VERIFICATION_LABEL = "AI-flagged — pending human verification"

PERSON_ALIASES = {"person", "worker", "miner", "human"}

# Ordered catalog of selectable PPE rule categories presented in Safety Vision UI & API validation.
PPE_CATEGORY_CATALOG: tuple[tuple[str, str], ...] = (
    ("helmet", "Safety Helmet / Hardhat"),
    ("vest", "High-Visibility Safety Vest"),
    ("mask", "Respiratory Mask / Respirator"),
    ("gloves", "Protective Safety Gloves"),
    ("boots", "Safety Boots / Safety Shoes"),
    ("goggles", "Protective Safety Goggles"),
)
PPE_CATEGORY_LABELS: dict[str, str] = dict(PPE_CATEGORY_CATALOG)
OPTIONAL_BY_DEFAULT_PPE: set[str] = {"mask"}

# Canonical PPE item -> (explicit negative aliases, positive aliases, plain-language missing text, severity, action, body zone)
PPE_RULES: dict[str, dict[str, Any]] = {
    "helmet": {
        "negative_aliases": {
            "no_helmet",
            "no_hardhat",
            "no_hard_hat",
            "without_helmet",
            "without_hardhat",
            "missing_helmet",
            "head_without_helmet",
        },
        "positive_aliases": {"helmet", "hardhat", "hard_hat", "safety_helmet"},
        "violation": "Worker appears to be missing a safety helmet.",
        "severity": "high",
        "action": (
            "Verify the frame visually and immediately require a compliant safety helmet "
            "before permitting work in the active mining zone."
        ),
        "zone": "head",
    },
    "vest": {
        "negative_aliases": {
            "no_vest",
            "no_safety_vest",
            "without_vest",
            "missing_vest",
            "no_hi_vis",
            "no_hivis",
        },
        "positive_aliases": {"vest", "safety_vest", "hi_vis", "hivis", "high_visibility_vest"},
        "violation": "Worker appears to be missing a high-visibility safety vest.",
        "severity": "medium",
        "action": (
            "Verify the frame visually and issue a compliant high-visibility safety vest "
            "before continued work near haulage or active equipment zones."
        ),
        "zone": "torso",
    },
    "mask": {
        "negative_aliases": {"no_mask", "no_respirator", "without_mask", "missing_mask"},
        "positive_aliases": {"mask", "respirator", "safety_mask", "dust_mask"},
        "violation": "Worker appears to be missing required respiratory protection (mask/respirator).",
        "severity": "high",
        "action": (
            "Verify dust/gas exposure conditions in this zone and ensure the worker wears "
            "approved respiratory protection."
        ),
        "zone": "head",
    },
    "gloves": {
        "negative_aliases": {"no_gloves", "without_gloves", "missing_gloves"},
        "positive_aliases": {"gloves", "safety_gloves"},
        "violation": "Worker appears to be missing protective safety gloves.",
        "severity": "medium",
        "action": (
            "Confirm task PPE requirements and ensure approved protective gloves are worn "
            "before handling tools or material."
        ),
        "zone": "hands",
    },
    "boots": {
        "negative_aliases": {"no_boots", "no_safety_boots", "without_boots", "missing_boots"},
        "positive_aliases": {"boots", "safety_boots", "safety_shoes"},
        "violation": "Worker appears to be missing protective safety boots.",
        "severity": "medium",
        "action": (
            "Verify footwear compliance and require steel-toe protective safety boots "
            "inside active mine workings."
        ),
        "zone": "feet",
    },
    "goggles": {
        "negative_aliases": {"no_goggles", "no_glasses", "without_goggles", "missing_goggles"},
        "positive_aliases": {"goggles", "safety_goggles", "safety_glasses"},
        "violation": "Worker appears to be missing protective safety eyewear/goggles.",
        "severity": "medium",
        "action": (
            "Confirm eye-protection zone rules and issue compliant safety goggles before "
            "resuming dust- or debris-generating tasks."
        ),
        "zone": "head",
    },
    "ppe": {
        "negative_aliases": {"no_ppe", "ppe_violation", "missing_ppe"},
        "positive_aliases": set(),
        "violation": "Worker appears to be missing required personal protective equipment (PPE).",
        "severity": "medium",
        "action": (
            "Inspect the evidence frame to identify the missing PPE item and enforce site "
            "PPE compliance prior to resuming work."
        ),
        "zone": "full",
    },
}

FIRE_ALIASES = {"fire", "flame"}
SMOKE_ALIASES = {"smoke"}
HEAVY_VEHICLE_ALIASES = {
    "truck",
    "bus",
    "car",
    "motorcycle",
    "train",
    "excavator",
    "loader",
    "forklift",
    "machinery",
    "heavy_equipment",
    "vehicle",
}

SEVERITY_LABELS = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "critical": "Critical",
    "needs_review": "Needs review",
}

REVIEW_STATUS_LABELS = {
    "pending_review": PENDING_VERIFICATION_LABEL,
    "confirmed_violation": "Human verified — confirmed violation",
    "verified_safe": "Human verified — marked safe",
    "dismissed": "Human reviewed — dismissed",
}


def normalize_class_label(label: str) -> str:
    return label.strip().lower().replace("-", "_").replace(" ", "_")


def _classify_ppe_negative(norm_cls: str) -> str | None:
    for item, rule in PPE_RULES.items():
        if norm_cls in rule["negative_aliases"]:
            return item
    return None


def _classify_ppe_positive(norm_cls: str) -> str | None:
    for item, rule in PPE_RULES.items():
        if norm_cls in rule["positive_aliases"]:
            return item
    return None


def _box_coords(det: dict[str, Any]) -> tuple[float, float, float, float]:
    b = det.get("bbox") or {}
    x1 = float(b.get("x1", 0.0))
    y1 = float(b.get("y1", 0.0))
    x2 = float(b.get("x2", 0.0))
    y2 = float(b.get("y2", 0.0))
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _box_area(box: tuple[float, float, float, float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    inter = _intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    union = _box_area(a) + _box_area(b) - inter
    return inter / union if union > 0.0 else 0.0


def _edge_distance(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    dx = max(0.0, max(b[0] - a[2], a[0] - b[2]))
    dy = max(0.0, max(b[1] - a[3], a[1] - b[3]))
    return (dx * dx + dy * dy) ** 0.5


def _person_zone_box(person_box: tuple[float, float, float, float], zone: str) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = person_box
    w = max(1.0, x2 - x1)
    h = max(1.0, y2 - y1)
    if zone == "head":
        return (x1 - 0.10 * w, y1 - 0.15 * h, x2 + 0.10 * w, y1 + 0.42 * h)
    if zone == "torso":
        return (x1 - 0.05 * w, y1 + 0.12 * h, x2 + 0.05 * w, y1 + 0.78 * h)
    if zone == "hands":
        return (x1 - 0.12 * w, y1 + 0.20 * h, x2 + 0.12 * w, y2 + 0.05 * h)
    if zone == "feet":
        return (x1 - 0.05 * w, y1 + 0.62 * h, x2 + 0.05 * w, y2 + 0.10 * h)
    return (x1 - 0.08 * w, y1 - 0.08 * h, x2 + 0.08 * w, y2 + 0.08 * h)


def _ppe_person_match_score(
    ppe_box: tuple[float, float, float, float],
    person_box: tuple[float, float, float, float],
    zone: str,
) -> float:
    """Return spatial containment score in [0, 1] for matching a PPE box to a person's anatomical zone."""
    ppe_area = _box_area(ppe_box)
    if ppe_area <= 0.0:
        return 0.0
    zone_box = _person_zone_box(person_box, zone)
    ioa = _intersection_area(ppe_box, zone_box) / ppe_area
    if ioa < 0.30:
        return 0.0

    # Reward centered alignment inside the target anatomical zone so adjacent workers don't steal PPE
    pcx = (ppe_box[0] + ppe_box[2]) / 2.0
    pcy = (ppe_box[1] + ppe_box[3]) / 2.0
    zcx = (zone_box[0] + zone_box[2]) / 2.0
    zcy = (zone_box[1] + zone_box[3]) / 2.0
    zw = max(1.0, zone_box[2] - zone_box[0])
    zh = max(1.0, zone_box[3] - zone_box[1])
    norm_dist = (((pcx - zcx) / zw) ** 2 + ((pcy - zcy) / zh) ** 2) ** 0.5
    center_bonus = max(0.0, 1.0 - norm_dist)
    return round(0.75 * ioa + 0.25 * center_bonus, 4)


def _format_evidence_det(det: dict[str, Any]) -> dict[str, Any]:
    x1, y1, x2, y2 = _box_coords(det)
    out: dict[str, Any] = {
        "class_name": str(det.get("class_name", "unknown")),
        "confidence": round(float(det.get("confidence", 0.0)), 4),
        "bbox": {"x1": round(x1, 1), "y1": round(y1, 1), "x2": round(x2, 1), "y2": round(y2, 1)},
    }
    if det.get("frame_index") is not None:
        out["frame_index"] = int(det["frame_index"])
    return out


def _detect_visibility_flags(
    person_det: dict[str, Any],
    all_persons: list[dict[str, Any]],
    person_idx: int,
    image_size: tuple[int, int] | None,
    strong_floor: float,
) -> list[str]:
    flags: list[str] = []
    box = _box_coords(person_det)
    pw = box[2] - box[0]
    ph = box[3] - box[1]
    conf = float(person_det.get("confidence", 0.0))

    if conf < strong_floor:
        flags.append("marginal_confidence")
    if pw < 24.0 or ph < 48.0 or (pw * ph) < 1200.0:
        flags.append("small_or_distant_person")
    if image_size is not None:
        img_w, img_h = image_size
        if img_h > 0 and (ph / img_h) < 0.06:
            if "small_or_distant_person" not in flags:
                flags.append("small_or_distant_person")
        if box[1] <= 2.0:
            flags.append("head_cropped_at_top_edge")
        if box[0] <= 2.0 or (img_w > 0 and box[2] >= img_w - 2.0):
            flags.append("edge_cropped_person")
    for other_idx, other in enumerate(all_persons):
        if other_idx == person_idx:
            continue
        if _iou(box, _box_coords(other)) >= 0.45:
            flags.append("overlapping_person")
            break
    return flags


def parse_required_ppe_setting(raw: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Parse comma-separated or list-valued PPE category keys into deduplicated normalized keys."""
    if raw is None:
        return []
    tokens = raw.split(",") if isinstance(raw, str) else list(raw)
    alias_to_key = {
        "hardhat": "helmet",
        "hard_hat": "helmet",
        "safety_helmet": "helmet",
        "safety_vest": "vest",
        "hi_vis": "vest",
        "respirator": "mask",
        "safety_mask": "mask",
        "safety_gloves": "gloves",
        "safety_boots": "boots",
        "safety_shoes": "boots",
        "shoes": "boots",
        "safety_goggles": "goggles",
        "safety_glasses": "goggles",
    }
    seen: list[str] = []
    for tok in tokens:
        norm = normalize_class_label(str(tok))
        if not norm:
            continue
        canonical = alias_to_key.get(norm, norm)
        if canonical not in seen:
            seen.append(canonical)
    return seen


def inspect_model_capabilities(
    supported_classes: list[str],
    model_name: str,
    default_required_ppe: str | list[str] | None = None,
) -> dict[str, Any]:
    norm_classes = {normalize_class_label(c) for c in supported_classes}
    supported_neg_ppe = sorted(
        item for item, rule in PPE_RULES.items() if norm_classes.intersection(rule["negative_aliases"])
    )
    supported_pos_ppe = sorted(
        item for item, rule in PPE_RULES.items() if norm_classes.intersection(rule["positive_aliases"])
    )
    supported_any_ppe = set(supported_neg_ppe) | set(supported_pos_ppe)

    configured_defaults = parse_required_ppe_setting(default_required_ppe)
    if configured_defaults:
        resolved_defaults = [k for k, _lbl in PPE_CATEGORY_CATALOG if k in supported_any_ppe and k in configured_defaults]
    else:
        non_optional = [k for k, _lbl in PPE_CATEGORY_CATALOG if k in supported_any_ppe and k not in OPTIONAL_BY_DEFAULT_PPE]
        resolved_defaults = non_optional or [k for k, _lbl in PPE_CATEGORY_CATALOG if k in supported_any_ppe]

    ppe_categories: list[dict[str, Any]] = []
    for key, label in PPE_CATEGORY_CATALOG:
        is_supported = key in supported_any_ppe
        ppe_categories.append(
            {
                "key": key,
                "label": label,
                "supported": is_supported,
                "positive_supported": key in supported_pos_ppe,
                "negative_supported": key in supported_neg_ppe,
                "default_required": key in resolved_defaults,
                "optional_by_default": is_supported and key in OPTIONAL_BY_DEFAULT_PPE and key not in resolved_defaults,
                "unsupported_reason": None if is_supported else f"Not detected by active model ({model_name})",
            }
        )

    return {
        "model_name": model_name,
        "supported_classes": list(supported_classes),
        "person_supported": bool(norm_classes.intersection(PERSON_ALIASES)),
        "ppe_violation_classes_supported": supported_neg_ppe,
        "positive_ppe_classes_supported": supported_pos_ppe,
        "supported_ppe_categories": [c["key"] for c in ppe_categories if c["supported"]],
        "unsupported_ppe_categories": [c["key"] for c in ppe_categories if not c["supported"]],
        "default_required_ppe": resolved_defaults,
        "ppe_categories": ppe_categories,
        "fire_smoke_supported": bool(norm_classes.intersection(FIRE_ALIASES | SMOKE_ALIASES)),
        "person_vehicle_proximity_supported": bool(
            norm_classes.intersection(PERSON_ALIASES) and norm_classes.intersection(HEAVY_VEHICLE_ALIASES)
        ),
    }


def _make_finding(
    *,
    idx: int,
    finding_type: str,
    rule_code: str,
    incident_category: str,
    violation: str,
    detail: str,
    severity: str,
    recommended_action: str,
    person_det: dict[str, Any] | None = None,
    related_detections: list[dict[str, Any]] | None = None,
    spatial_metric: dict[str, Any] | None = None,
    frame_index: int | None = None,
    review_status: str = "pending_review",
) -> dict[str, Any]:
    sev = severity if severity in SEVERITY_LABELS else "needs_review"
    return {
        "id": f"F-{idx:02d}",
        "finding_type": finding_type,
        "rule_code": rule_code,
        "incident_category": incident_category,
        "violation": violation,
        "detail": detail,
        "evidence": {
            "frame_index": frame_index,
            "person": _format_evidence_det(person_det) if person_det is not None else None,
            "related_detections": [_format_evidence_det(d) for d in (related_detections or [])],
            "spatial_metric": spatial_metric,
        },
        "severity": sev,
        "severity_label": SEVERITY_LABELS[sev],
        "recommended_action": recommended_action,
        "review_status": review_status,
        "review_status_label": REVIEW_STATUS_LABELS.get(review_status, PENDING_VERIFICATION_LABEL),
        "ai_flagged": True,
    }


def validate_required_ppe(
    requested: str | list[str] | tuple[str, ...] | None,
    capabilities: dict[str, Any],
) -> list[str]:
    """Validate and resolve requested required-PPE categories against active model capabilities."""
    supported = list(capabilities.get("supported_ppe_categories") or [])
    supported_set = set(supported)
    known_keys = set(PPE_CATEGORY_LABELS.keys()) | {"ppe"}

    if requested is None:
        return list(capabilities.get("default_required_ppe") or [])

    parsed = parse_required_ppe_setting(requested)
    if not parsed:
        return []

    unknown = [k for k in parsed if k not in known_keys]
    if unknown:
        raise ValueError(
            f"Unknown PPE rule category: {', '.join(unknown)}. "
            f"Valid categories: {', '.join(k for k, _ in PPE_CATEGORY_CATALOG)}."
        )

    unsupported = [k for k in parsed if k not in supported_set and k != "ppe"]
    if unsupported:
        model_name = capabilities.get("model_name") or "active model"
        sup_text = ", ".join(supported) if supported else "none"
        raise ValueError(
            f"Requested PPE rule category ({', '.join(unsupported)}) is not supported by "
            f"active model '{model_name}'. Supported PPE categories: {sup_text}."
        )
    return parsed


def analyze_safety_violations(
    detections: list[dict[str, Any]],
    *,
    supported_classes: list[str],
    model_name: str,
    conf_threshold: float = 0.35,
    image_size: tuple[int, int] | None = None,
    frames_sampled: int = 1,
    review_status: str = "pending_review",
    required_ppe: list[str] | None = None,
    default_required_ppe: str | list[str] | None = None,
) -> dict[str, Any]:
    """Produce a grounded Safety Violation Analysis strictly from detections and configured rules."""
    capabilities = inspect_model_capabilities(
        supported_classes,
        model_name,
        default_required_ppe=default_required_ppe,
    )
    strong_floor = round(max(float(conf_threshold) + 0.15, 0.55), 4)
    counts = dict(sorted(Counter(str(d.get("class_name", "unknown")) for d in detections).items()))

    findings: list[dict[str, Any]] = []
    person_associations: list[dict[str, Any]] = []

    def add_finding(**kwargs: Any) -> None:
        findings.append(_make_finding(idx=len(findings) + 1, review_status=review_status, **kwargs))

    # Group detections by frame so boxes from different video frames are never spatially combined
    frames: dict[int | None, list[dict[str, Any]]] = {}
    for det in detections:
        f_idx = det.get("frame_index")
        frames.setdefault(int(f_idx) if f_idx is not None else None, []).append(det)

    has_ppe_neg_classes = bool(capabilities["ppe_violation_classes_supported"])
    has_ppe_pos_classes = bool(capabilities["positive_ppe_classes_supported"])
    model_has_any_ppe = has_ppe_neg_classes or has_ppe_pos_classes
    supported_ppe_set = set(capabilities["supported_ppe_categories"])

    if required_ppe is None:
        active_required_list = list(capabilities["default_required_ppe"])
        active_required_set = set(active_required_list)
        if "ppe" in capabilities["ppe_violation_classes_supported"]:
            active_required_set.add("ppe")
    else:
        parsed_req = parse_required_ppe_setting(required_ppe)
        active_required_list = [k for k in parsed_req if k in supported_ppe_set]
        active_required_set = set(active_required_list)
        if "ppe" in parsed_req and "ppe" in capabilities["ppe_violation_classes_supported"]:
            active_required_set.add("ppe")

    optional_not_required = [k for k in capabilities["supported_ppe_categories"] if k not in active_required_set]

    for frame_index, frame_dets in frames.items():
        persons: list[dict[str, Any]] = []
        vehicles: list[dict[str, Any]] = []
        fire_dets: list[dict[str, Any]] = []
        smoke_dets: list[dict[str, Any]] = []
        pos_ppe_dets: list[tuple[str, dict[str, Any]]] = []
        neg_ppe_dets: list[tuple[str, dict[str, Any]]] = []

        for det in frame_dets:
            norm = normalize_class_label(str(det.get("class_name", "")))
            if norm in PERSON_ALIASES:
                persons.append(det)
            elif norm in FIRE_ALIASES:
                fire_dets.append(det)
            elif norm in SMOKE_ALIASES:
                smoke_dets.append(det)
            elif norm in HEAVY_VEHICLE_ALIASES:
                vehicles.append(det)
            else:
                neg_item = _classify_ppe_negative(norm)
                if neg_item is not None:
                    if neg_item in active_required_set:
                        neg_ppe_dets.append((neg_item, det))
                    continue
                pos_item = _classify_ppe_positive(norm)
                if pos_item is not None:
                    if pos_item in active_required_set:
                        pos_ppe_dets.append((pos_item, det))

        # 1. Fire & Smoke detections (direct environmental/life-safety hazards)
        for fire_det in fire_dets:
            conf = float(fire_det.get("confidence", 0.0))
            if conf >= strong_floor:
                add_finding(
                    finding_type="supported_violation",
                    rule_code="hazard_fire",
                    incident_category="fire_hazard",
                    violation="Potential fire or flame hazard detected in the monitored zone.",
                    detail=(
                        f"Model detected '{fire_det['class_name']}' at {conf * 100:.1f}% confidence "
                        f"(above strong-confidence floor {strong_floor * 100:.0f}%)."
                    ),
                    severity="critical",
                    recommended_action=(
                        "Verify the camera feed immediately, initiate zone fire-response protocol, "
                        "and clear personnel if active fire is confirmed."
                    ),
                    related_detections=[fire_det],
                    frame_index=frame_index,
                )
            else:
                add_finding(
                    finding_type="uncertain_review",
                    rule_code="low_confidence_fire",
                    incident_category="fire_hazard",
                    violation=UNABLE_TO_DETERMINE_TEXT,
                    detail=(
                        f"Low-confidence '{fire_det['class_name']}' detection ({conf * 100:.1f}% < "
                        f"{strong_floor * 100:.0f}% verification floor); visual inspection required."
                    ),
                    severity="needs_review",
                    recommended_action="Inspect the frame visually to determine whether fire/flame is present.",
                    related_detections=[fire_det],
                    frame_index=frame_index,
                )

        for smoke_det in smoke_dets:
            conf = float(smoke_det.get("confidence", 0.0))
            if conf >= strong_floor:
                add_finding(
                    finding_type="supported_violation",
                    rule_code="hazard_smoke",
                    incident_category="fire_hazard",
                    violation="Potential smoke hazard detected in the monitored zone.",
                    detail=(
                        f"Model detected '{smoke_det['class_name']}' at {conf * 100:.1f}% confidence "
                        f"(above strong-confidence floor {strong_floor * 100:.0f}%)."
                    ),
                    severity="high",
                    recommended_action=(
                        "Inspect the camera feed and ventilation readings immediately to check for "
                        "spontaneous heating, equipment overheating, or fire."
                    ),
                    related_detections=[smoke_det],
                    frame_index=frame_index,
                )
            else:
                add_finding(
                    finding_type="uncertain_review",
                    rule_code="low_confidence_smoke",
                    incident_category="fire_hazard",
                    violation=UNABLE_TO_DETERMINE_TEXT,
                    detail=(
                        f"Low-confidence '{smoke_det['class_name']}' detection ({conf * 100:.1f}% < "
                        f"{strong_floor * 100:.0f}% verification floor); may be dust, steam, or lighting glare."
                    ),
                    severity="needs_review",
                    recommended_action="Inspect the frame and local gas/dust telemetry to confirm whether smoke is present.",
                    related_detections=[smoke_det],
                    frame_index=frame_index,
                )

        # 2. Spatial 1-to-1 Person-to-PPE Association (with ambiguity guard)
        person_visibility = [
            _detect_visibility_flags(p, persons, i, image_size, strong_floor)
            for i, p in enumerate(persons)
        ]

        def match_ppe_list(
            ppe_entries: list[tuple[str, dict[str, Any]]],
        ) -> tuple[
            dict[int, dict[str, list[tuple[dict[str, Any], float]]]],
            list[tuple[str, dict[str, Any], list[int], float]],
            list[tuple[str, dict[str, Any]]],
        ]:
            """Assign PPE detections 1-to-1 per item type; isolate ambiguous multi-person & unmatched detections."""
            matched: dict[int, dict[str, list[tuple[dict[str, Any], float]]]] = {
                i: {} for i in range(len(persons))
            }
            ambiguous: list[tuple[str, dict[str, Any], list[int], float]] = []
            unmatched: list[tuple[str, dict[str, Any]]] = []

            if not persons:
                return matched, ambiguous, list(ppe_entries)

            # Group by PPE item so one helmet cannot match two persons, while a person can match helmet + vest
            by_item: dict[str, list[dict[str, Any]]] = {}
            for item, det in ppe_entries:
                by_item.setdefault(item, []).append(det)

            for item, det_list in by_item.items():
                zone = PPE_RULES[item]["zone"]
                candidate_edges: list[tuple[float, int, int]] = []  # (score, det_idx, person_idx)
                per_det_candidates: dict[int, list[tuple[float, int]]] = {}

                for d_idx, det in enumerate(det_list):
                    d_box = _box_coords(det)
                    scores = []
                    for p_idx, p_det in enumerate(persons):
                        sc = _ppe_person_match_score(d_box, _box_coords(p_det), zone)
                        if sc > 0.0:
                            scores.append((sc, p_idx))
                    scores.sort(key=lambda x: x[0], reverse=True)
                    per_det_candidates[d_idx] = scores

                used_persons: set[int] = set()
                used_dets: set[int] = set()

                # Identify ambiguous detections BEFORE greedy assignment so we never misassign them
                for d_idx, scores in per_det_candidates.items():
                    if not scores:
                        unmatched.append((item, det_list[d_idx]))
                        used_dets.add(d_idx)
                    elif len(scores) >= 2 and scores[1][0] >= 0.75 * scores[0][0]:
                        ambiguous.append((item, det_list[d_idx], [p for _, p in scores[:2]], scores[0][0]))
                        used_dets.add(d_idx)
                    else:
                        candidate_edges.append((scores[0][0], d_idx, scores[0][1]))

                # Highest-score 1-to-1 greedy assignment for unambiguous pairs
                candidate_edges.sort(key=lambda x: x[0], reverse=True)
                for sc, d_idx, p_idx in candidate_edges:
                    if d_idx in used_dets:
                        continue
                    if p_idx in used_persons:
                        # Secondary detection competing for an already-assigned person -> keep unmatched/ambiguous
                        ambiguous.append((item, det_list[d_idx], [p_idx], sc))
                        used_dets.add(d_idx)
                        continue
                    matched[p_idx].setdefault(item, []).append((det_list[d_idx], sc))
                    used_dets.add(d_idx)
                    used_persons.add(p_idx)

            return matched, ambiguous, unmatched

        pos_matched, pos_ambiguous, _pos_unmatched = match_ppe_list(pos_ppe_dets)
        neg_matched, neg_ambiguous, neg_unmatched = match_ppe_list(neg_ppe_dets)

        # Record structured per-person associations
        for p_idx, p_det in enumerate(persons):
            p_pos = {
                item: [
                    {"class_name": d["class_name"], "confidence": round(float(d["confidence"]), 4), "match_score": sc}
                    for d, sc in entries
                ]
                for item, entries in pos_matched[p_idx].items()
            }
            p_neg = {
                item: [
                    {"class_name": d["class_name"], "confidence": round(float(d["confidence"]), 4), "match_score": sc}
                    for d, sc in entries
                ]
                for item, entries in neg_matched[p_idx].items()
            }
            person_associations.append(
                {
                    "person_index": p_idx + 1,
                    "frame_index": frame_index,
                    "person": _format_evidence_det(p_det),
                    "matched_positive_ppe": p_pos,
                    "matched_negative_ppe": p_neg,
                    "visibility_flags": person_visibility[p_idx],
                }
            )

        # 2a. Explicit negative PPE detections matched to a specific person
        for p_idx, p_det in enumerate(persons):
            vis_flags = person_visibility[p_idx]
            p_conf = float(p_det.get("confidence", 0.0))

            for item, entries in neg_matched[p_idx].items():
                rule = PPE_RULES[item]
                neg_det, match_score = entries[0]
                neg_conf = float(neg_det.get("confidence", 0.0))
                conflicting_pos = pos_matched[p_idx].get(item, [])

                if conflicting_pos:
                    pos_det = conflicting_pos[0][0]
                    add_finding(
                        finding_type="uncertain_review",
                        rule_code=f"ppe_conflicting_{item}",
                        incident_category="ppe_violation",
                        violation=UNABLE_TO_DETERMINE_TEXT,
                        detail=(
                            f"Conflicting '{neg_det['class_name']}' ({neg_conf * 100:.1f}%) and "
                            f"'{pos_det['class_name']}' ({float(pos_det['confidence']) * 100:.1f}%) detections "
                            f"matched to Worker #{p_idx + 1}; manual verification is required."
                        ),
                        severity="needs_review",
                        recommended_action=f"Inspect Worker #{p_idx + 1} in the annotated frame to verify {item} compliance.",
                        person_det=p_det,
                        related_detections=[neg_det, pos_det],
                        spatial_metric={"zone": rule["zone"], "match_score": match_score},
                        frame_index=frame_index,
                    )
                    continue

                is_head_cropped = item in {"helmet", "mask", "goggles"} and "head_cropped_at_top_edge" in vis_flags
                is_obscured = (
                    is_head_cropped
                    or "small_or_distant_person" in vis_flags
                    or "overlapping_person" in vis_flags
                )
                is_marginal = neg_conf < strong_floor or p_conf < strong_floor

                if is_obscured or is_marginal:
                    reasons: list[str] = []
                    if is_head_cropped:
                        reasons.append("worker head region is cropped near the top frame edge")
                    if "small_or_distant_person" in vis_flags:
                        reasons.append("worker bounding box is small/distant")
                    if "overlapping_person" in vis_flags:
                        reasons.append("worker overlaps another person in frame")
                    if is_marginal:
                        reasons.append(
                            f"confidence is below strong verification floor ({strong_floor * 100:.0f}%)"
                        )
                    add_finding(
                        finding_type="uncertain_review",
                        rule_code=f"ppe_uncertain_{item}",
                        incident_category="ppe_violation",
                        violation=UNABLE_TO_DETERMINE_TEXT,
                        detail=(
                            f"Detected '{neg_det['class_name']}' ({neg_conf * 100:.1f}%) near Worker #{p_idx + 1} "
                            f"(person {p_conf * 100:.1f}%), but evidence is uncertain because {'; '.join(reasons)}."
                        ),
                        severity="needs_review",
                        recommended_action=f"Review Worker #{p_idx + 1} manually in the evidence frame to confirm {item} status.",
                        person_det=p_det,
                        related_detections=[neg_det],
                        spatial_metric={"zone": rule["zone"], "match_score": match_score, "visibility_flags": vis_flags},
                        frame_index=frame_index,
                    )
                    continue

                add_finding(
                    finding_type="supported_violation",
                    rule_code=f"ppe_missing_{item}",
                    incident_category="ppe_violation",
                    violation=rule["violation"],
                    detail=(
                        f"Matched '{neg_det['class_name']}' ({neg_conf * 100:.1f}%) to Worker #{p_idx + 1}'s "
                        f"{rule['zone']} region (person {p_conf * 100:.1f}%, spatial score {match_score:.2f})."
                    ),
                    severity=rule["severity"],
                    recommended_action=rule["action"],
                    person_det=p_det,
                    related_detections=[neg_det],
                    spatial_metric={"zone": rule["zone"], "match_score": match_score},
                    frame_index=frame_index,
                )

        # 2b. Ambiguous negative PPE detections (overlapping workers -> NEVER attribute to wrong worker)
        for item, neg_det, person_indices, top_score in neg_ambiguous:
            rule = PPE_RULES[item]
            add_finding(
                finding_type="uncertain_review",
                rule_code=f"ppe_ambiguous_{item}",
                incident_category="ppe_violation",
                violation=UNABLE_TO_DETERMINE_TEXT,
                detail=(
                    f"Detected '{neg_det['class_name']}' ({float(neg_det['confidence']) * 100:.1f}%), "
                    f"but overlapping bounding boxes across multiple workers prevent reliable person-to-PPE attribution."
                ),
                severity="needs_review",
                recommended_action=(
                    f"Inspect the overlapping workers in the evidence frame to determine whether {item} compliance is met."
                ),
                related_detections=[neg_det, *[persons[i] for i in person_indices]],
                spatial_metric={"zone": rule["zone"], "top_match_score": top_score, "candidate_workers": [i + 1 for i in person_indices]},
                frame_index=frame_index,
            )

        # 2c. Explicit negative PPE detections without a matching person box
        for item, neg_det in neg_unmatched:
            rule = PPE_RULES[item]
            neg_conf = float(neg_det.get("confidence", 0.0))
            if not capabilities["person_supported"] and neg_conf >= strong_floor:
                # Model is PPE-only (does not include a 'person' class) and produced a high-confidence negative PPE box
                add_finding(
                    finding_type="supported_violation",
                    rule_code=f"ppe_missing_{item}",
                    incident_category="ppe_violation",
                    violation=rule["violation"],
                    detail=(
                        f"PPE model detected '{neg_det['class_name']}' at {neg_conf * 100:.1f}% confidence "
                        "(active model does not output a separate 'person' class)."
                    ),
                    severity=rule["severity"],
                    recommended_action=rule["action"],
                    related_detections=[neg_det],
                    frame_index=frame_index,
                )
            else:
                reason = (
                    "no matching worker bounding box was spatially associated with the detection"
                    if capabilities["person_supported"]
                    else f"confidence ({neg_conf * 100:.1f}%) is below strong verification floor ({strong_floor * 100:.0f}%)"
                )
                add_finding(
                    finding_type="uncertain_review",
                    rule_code=f"ppe_unmatched_{item}",
                    incident_category="ppe_violation",
                    violation=UNABLE_TO_DETERMINE_TEXT,
                    detail=f"Detected '{neg_det['class_name']}' ({neg_conf * 100:.1f}%), but {reason}.",
                    severity="needs_review",
                    recommended_action=f"Inspect the annotated frame manually to confirm whether a worker lacks {item}.",
                    related_detections=[neg_det],
                    frame_index=frame_index,
                )

        # 2d. Ambiguous positive PPE detections (if positive-only PPE overlaps two adjacent workers)
        for item, pos_det, person_indices, top_score in pos_ambiguous:
            add_finding(
                finding_type="uncertain_review",
                rule_code=f"ppe_positive_ambiguous_{item}",
                incident_category="ppe_violation",
                violation=UNABLE_TO_DETERMINE_TEXT,
                detail=(
                    f"Positive PPE detection '{pos_det['class_name']}' ({float(pos_det['confidence']) * 100:.1f}%) "
                    "overlaps multiple adjacent workers and cannot be reliably assigned to one worker."
                ),
                severity="needs_review",
                recommended_action=f"Verify {item} compliance individually for each overlapping worker in the frame.",
                related_detections=[pos_det, *[persons[i] for i in person_indices]],
                spatial_metric={"top_match_score": top_score, "candidate_workers": [i + 1 for i in person_indices]},
                frame_index=frame_index,
            )

        # 2e. Supported positive PPE items (among active required rules) where a worker has
        # NEITHER positive NOR negative PPE matched:
        # NEVER infer a violation from the mere absence of a positive PPE detection!
        # Instead report insufficient/obscured evidence -> manual review required.
        checkable_positive_items = [
            item
            for item in capabilities["positive_ppe_classes_supported"]
            if item in active_required_set
        ]
        if checkable_positive_items and persons:
            ambiguous_worker_indices = {
                idx for _item, _det, p_idxs, _sc in pos_ambiguous for idx in p_idxs
            } | {
                idx for _item, _det, p_idxs, _sc in neg_ambiguous for idx in p_idxs
            }
            for p_idx, p_det in enumerate(persons):
                if p_idx in ambiguous_worker_indices:
                    continue
                unmatched_pos_items = [
                    item
                    for item in checkable_positive_items
                    if item not in pos_matched[p_idx] and item not in neg_matched[p_idx]
                ]
                if unmatched_pos_items:
                    vis_flags = person_visibility[p_idx]
                    vis_note = f" Visibility flags: {', '.join(vis_flags)}." if vis_flags else ""
                    add_finding(
                        finding_type="uncertain_review",
                        rule_code="ppe_unverified_insufficient_evidence",
                        incident_category="ppe_violation",
                        violation=UNABLE_TO_DETERMINE_TEXT,
                        detail=(
                            f"Worker #{p_idx + 1} ({float(p_det['confidence']) * 100:.1f}%) had no matched "
                            f"detection for {', '.join(unmatched_pos_items)}. Absence of a PPE detection does "
                            f"not prove non-compliance (equipment may be obscured, angled away, cropped, or below threshold).{vis_note}"
                        ),
                        severity="needs_review",
                        recommended_action=(
                            f"Visually inspect Worker #{p_idx + 1} in the annotated frame to confirm "
                            f"{', '.join(unmatched_pos_items)} compliance."
                        ),
                        person_det=p_det,
                        spatial_metric={"unmatched_ppe_items": unmatched_pos_items, "visibility_flags": vis_flags},
                        frame_index=frame_index,
                    )

        # 3. Personnel + Heavy Vehicle / Mobile Equipment Proximity (supported by COCO & multi-class models)
        if persons and vehicles:
            prox_pairs_supported: list[tuple[dict[str, Any], dict[str, Any], float, float]] = []
            prox_pairs_uncertain: list[tuple[dict[str, Any], dict[str, Any], float, float]] = []

            for p_det in persons:
                p_box = _box_coords(p_det)
                p_h = max(1.0, p_box[3] - p_box[1])
                p_conf = float(p_det.get("confidence", 0.0))
                for v_det in vehicles:
                    v_box = _box_coords(v_det)
                    v_h = max(1.0, v_box[3] - v_box[1])
                    v_conf = float(v_det.get("confidence", 0.0))
                    dist = _edge_distance(p_box, v_box)
                    ref_scale = max(p_h, v_h)
                    norm_gap = round(dist / ref_scale, 3) if ref_scale > 0 else 999.0
                    overlap = round(_iou(p_box, v_box), 3)

                    if norm_gap <= 0.35 and p_conf >= strong_floor and v_conf >= strong_floor:
                        prox_pairs_supported.append((p_det, v_det, norm_gap, overlap))
                    elif norm_gap <= 1.25:
                        prox_pairs_uncertain.append((p_det, v_det, norm_gap, overlap))

            for p_det, v_det, norm_gap, overlap in prox_pairs_supported:
                add_finding(
                    finding_type="supported_violation",
                    rule_code="equipment_person_proximity",
                    incident_category="equipment_hazard",
                    violation=(
                        f"Worker detected in close proximity to heavy vehicle/equipment ({v_det['class_name']})."
                    ),
                    detail=(
                        f"Detected person ({float(p_det['confidence']) * 100:.1f}%) and "
                        f"{v_det['class_name']} ({float(v_det['confidence']) * 100:.1f}%) with "
                        f"{'overlapping boxes' if overlap > 0 else f'normalized box gap {norm_gap:.2f}'}."
                    ),
                    severity="high",
                    recommended_action=(
                        "Verify pedestrian-vehicle separation controls, enforce haulage exclusion zones, "
                        "and alert the zone supervisor if personnel are inside the active equipment envelope."
                    ),
                    person_det=p_det,
                    related_detections=[v_det],
                    spatial_metric={"normalized_gap": norm_gap, "iou": overlap},
                    frame_index=frame_index,
                )

            if not prox_pairs_supported and prox_pairs_uncertain:
                p_det, v_det, norm_gap, overlap = prox_pairs_uncertain[0]
                add_finding(
                    finding_type="uncertain_review",
                    rule_code="equipment_proximity_uncertain",
                    incident_category="equipment_hazard",
                    violation=UNABLE_TO_DETERMINE_TEXT,
                    detail=(
                        f"Person ({float(p_det['confidence']) * 100:.1f}%) and {v_det['class_name']} "
                        f"({float(v_det['confidence']) * 100:.1f}%) detected in the same frame, but 2D bounding "
                        "boxes or confidence levels cannot confirm an unsafe separation violation."
                    ),
                    severity="needs_review",
                    recommended_action=(
                        "Review the evidence frame manually to verify safe separation between personnel and mobile equipment."
                    ),
                    person_det=p_det,
                    related_detections=[v_det],
                    spatial_metric={"normalized_gap": norm_gap, "iou": overlap},
                    frame_index=frame_index,
                )

        # 4. Baseline non-PPE model (e.g., COCO yolov8n.onnx) detects person(s):
        # Honestly report that PPE compliance cannot be determined by this model!
        if persons and not model_has_any_ppe:
            marginal_count = sum(1 for flags in person_visibility if "marginal_confidence" in flags)
            cropped_count = sum(
                1 for flags in person_visibility if "edge_cropped_person" in flags or "head_cropped_at_top_edge" in flags
            )
            extra = []
            if marginal_count:
                extra.append(f"{marginal_count} low-confidence person detection(s)")
            if cropped_count:
                extra.append(f"{cropped_count} edge-cropped person detection(s)")
            extra_note = f" Additional visibility flags: {', '.join(extra)}." if extra else ""
            add_finding(
                finding_type="uncertain_review",
                rule_code="ppe_model_capability_gap",
                incident_category="unsafe_working_conditions",
                violation=UNABLE_TO_DETERMINE_TEXT,
                detail=(
                    f"Detected {len(persons)} person(s), but the active model ({model_name}) does not include "
                    f"PPE classes (helmets, vests, masks, gloves, boots). PPE compliance cannot be determined "
                    f"automatically.{extra_note}"
                ),
                severity="needs_review",
                recommended_action=(
                    "Review the annotated frame manually to verify worker PPE compliance and zone authorization, "
                    "or configure a dedicated PPE ONNX model via AI_PPE_MODEL_PATH."
                ),
                related_detections=persons,
                spatial_metric={"persons_detected": len(persons), "ppe_classes_in_model": False},
                frame_index=frame_index,
            )

    supported_count = sum(1 for f in findings if f["finding_type"] == "supported_violation")
    uncertain_count = sum(1 for f in findings if f["finding_type"] == "uncertain_review")

    if supported_count > 0:
        overall_status = "violations_flagged"
        first_v = next(f["violation"] for f in findings if f["finding_type"] == "supported_violation")
        if supported_count == 1:
            summary = f"{first_v} (AI-flagged — pending human verification)."
        else:
            summary = f"{supported_count} potential safety violations flagged by model (pending human verification)."
        disclaimer = (
            "All AI-flagged findings require mandatory Safety Officer verification before confirming "
            "a violation or escalating to an incident."
        )
    elif uncertain_count > 0:
        overall_status = "manual_review_required"
        summary = UNABLE_TO_DETERMINE_TEXT
        disclaimer = (
            "Model detections alone were insufficient, uncertain, or outside the active model's PPE "
            "class scope. A Safety Officer must review the evidence frame manually."
        )
    else:
        overall_status = "no_violations_detected"
        summary = NO_VIOLATIONS_TEXT
        disclaimer = NO_VIOLATIONS_DISCLAIMER

    return {
        "schema_version": "1.0",
        "overall_status": overall_status,
        "summary": summary,
        "disclaimer": disclaimer,
        "supported_violation_count": supported_count,
        "manual_review_count": uncertain_count,
        "detected_object_counts": counts,
        "confidence_threshold_used": round(float(conf_threshold), 4),
        "strong_confidence_floor": strong_floor,
        "frames_sampled": int(frames_sampled),
        "image_size": (
            {"width": int(image_size[0]), "height": int(image_size[1])}
            if image_size is not None
            else None
        ),
        "required_ppe_evaluated": active_required_list,
        "optional_ppe_not_required": optional_not_required,
        "unsupported_ppe_categories": list(capabilities["unsupported_ppe_categories"]),
        "model_capabilities": capabilities,
        "person_ppe_associations": person_associations,
        "findings": findings,
    }


def sync_analysis_review_status(
    analysis: dict[str, Any],
    review_status: str,
) -> dict[str, Any]:
    """Return a copy of a persisted analysis with finding review labels synchronized to current event status."""
    synced = dict(analysis)
    label = REVIEW_STATUS_LABELS.get(review_status, PENDING_VERIFICATION_LABEL)
    synced["event_review_status"] = review_status
    synced["event_review_status_label"] = label
    synced["findings"] = [
        {
            **f,
            "review_status": review_status,
            "review_status_label": label,
        }
        for f in (analysis.get("findings") or [])
    ]
    return synced
