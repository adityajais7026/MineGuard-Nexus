"""Pretrained YOLOv8 safety detection engine (OpenCV DNN ONNX + optional Ultralytics PyTorch)."""

from dataclasses import dataclass
import json
from pathlib import Path
import threading
from typing import Any
import uuid

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from app.ai.violation_analyzer import (
    PPE_CATEGORY_LABELS,
    analyze_safety_violations,
    inspect_model_capabilities,
    normalize_class_label,
)
from app.core.config import get_settings
from app.services.storage_service import storage_service

COCO_CLASSES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
    "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book",
    "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
]

COCO_MONITORED_CLASSES = {
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "bus",
    "train",
    "truck",
}

PPE_VIOLATION_KEYWORDS = {
    "no_helmet",
    "no-helmet",
    "no_hardhat",
    "no-hardhat",
    "no_hard_hat",
    "no-hard-hat",
    "no_vest",
    "no-vest",
    "no_safety_vest",
    "no-safety-vest",
    "no_ppe",
    "no-ppe",
    "no_mask",
    "no-mask",
    "no_gloves",
    "no-gloves",
    "no_boots",
    "no-boots",
    "no_safety_boots",
    "no-safety-boots",
    "no_safety_shoes",
    "no-safety-shoes",
    "no_goggles",
    "no-goggles",
    "fire",
    "smoke",
}

PPE_POSITIVE_CLASSES = {
    "helmet",
    "hardhat",
    "hard_hat",
    "safety_helmet",
    "vest",
    "safety_vest",
    "mask",
    "respirator",
    "safety_mask",
    "gloves",
    "safety_gloves",
    "boots",
    "safety_boots",
    "safety_shoes",
    "goggles",
    "safety_goggles",
}

FIRE_HAZARD_KEYWORDS = {"fire", "smoke", "flame"}
VEHICLE_CLASSES = {"truck", "car", "bus", "motorcycle", "train", "bicycle", "machinery", "vehicle"}


class ModelNotProvisionedError(FileNotFoundError):
    """Raised when configured AI model weights are not present on disk."""


class ModelRuntimeUnavailableError(ImportError):
    """Raised when the configured model format requires an unavailable runtime (e.g., ultralytics for .pt)."""


class ModelIncompatibleError(ValueError):
    """Raised when a model file is corrupt, unsupported, fails to load, or mismatches configured classes."""


class UnsupportedMediaError(ValueError):
    """Raised when an uploaded image or video cannot be decoded for inference."""


def infer_incident_category_from_detections(detected_classes: list[str], ppe_model_configured: bool = False) -> str:
    """Honestly map detected classes to an incident category without fabricating PPE violations."""
    normalized = {normalize_class_label(c) for c in detected_classes}
    neg_ppe_keys = {k.replace("-", "_") for k in (PPE_VIOLATION_KEYWORDS - FIRE_HAZARD_KEYWORDS)}
    if any(any(k in cls for k in FIRE_HAZARD_KEYWORDS) for cls in normalized):
        return "fire_hazard"
    if any(any(k in cls for k in neg_ppe_keys) for cls in normalized):
        return "ppe_violation"
    if ppe_model_configured and any(
        "helmet" in cls or "hardhat" in cls or "vest" in cls or "ppe" in cls for cls in normalized
    ):
        return "ppe_violation"
    has_person = "person" in normalized
    has_vehicle = bool(normalized.intersection(VEHICLE_CLASSES))
    if has_person and has_vehicle:
        return "equipment_hazard"
    if has_vehicle:
        return "equipment_hazard"
    return "unsafe_working_conditions"


@dataclass
class DetectionResult:
    model_name: str
    model_version: str
    model_license: str
    supported_classes: list[str]
    limitations_notice: str
    detections: list[dict[str, Any]]
    detected_classes: list[str]
    violation_flag: bool
    violation_summary: str | None
    max_confidence: float
    annotated_media_path: str | None
    confidence_threshold_used: float = 0.35
    frames_sampled: int = 1
    violation_analysis: dict[str, Any] | None = None
    image_width: int | None = None
    image_height: int | None = None
    inference_status: str = "completed_with_detections"


class SafetyVisionDetector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._onnx_net = None
        self._pt_model = None
        self._loaded_path: str | None = None
        self._loaded_signature: tuple[Any, ...] | None = None
        self._runtime_backend: str = "opencv_dnn_onnx"
        self._custom_class_names: list[str] | None = None
        self._validated_num_classes: int | None = None

    def reset_cache(self) -> None:
        with self._lock:
            self._onnx_net = None
            self._pt_model = None
            self._loaded_path = None
            self._loaded_signature = None
            self._custom_class_names = None
            self._validated_num_classes = None

    def _resolve_model_path(self, configured_path: str) -> Path:
        weights_dir = Path(__file__).resolve().parents[2] / "weights"
        weights_dir.mkdir(parents=True, exist_ok=True)
        p = Path(configured_path)
        if p.is_absolute():
            return p
        if ".." in p.parts:
            raise ModelIncompatibleError("AI model path cannot contain parent directory traversal ('..').")
        candidate = weights_dir / configured_path
        if candidate.exists():
            return candidate
        if p.exists():
            return p
        return candidate

    def _load_custom_onnx_classes(self, resolved_model: Path) -> list[str] | None:
        """Load custom class names for ONNX models from AI_PPE_CLASSES env or sidecar file."""
        settings = get_settings()
        env_raw = getattr(settings, "AI_PPE_CLASSES", "") or ""
        env_classes = [c.strip() for c in env_raw.split(",") if c.strip()]
        if env_classes:
            return env_classes

        txt_sidecar = resolved_model.with_suffix(".classes.txt")
        if txt_sidecar.exists():
            lines = [line.strip() for line in txt_sidecar.read_text(encoding="utf-8").splitlines() if line.strip()]
            if lines:
                return lines

        json_sidecar = resolved_model.with_suffix(".classes.json")
        if json_sidecar.exists():
            try:
                data = json.loads(json_sidecar.read_text(encoding="utf-8"))
                if isinstance(data, list) and data and all(isinstance(x, str) and x.strip() for x in data):
                    return [x.strip() for x in data]
            except Exception as exc:
                raise ModelIncompatibleError(
                    f"Failed to parse model class mapping file '{json_sidecar.name}': {exc}"
                ) from exc
        return None

    def _extract_yolo_predictions(self, outputs: np.ndarray, expected_classes: int | None = None) -> np.ndarray:
        """Validate and reshape YOLOv8/v11 ONNX output tensor to (num_anchors, 4 + num_classes)."""
        if not isinstance(outputs, np.ndarray):
            raise ModelIncompatibleError("ONNX model returned an unsupported non-tensor output.")
        arr = outputs
        if arr.ndim == 3 and arr.shape[0] == 1:
            preds = arr[0]
        elif arr.ndim == 2:
            preds = arr
        else:
            raise ModelIncompatibleError(
                f"Incompatible ONNX output shape {tuple(arr.shape)}; expected YOLOv8 detection tensor (1, 4+C, N)."
            )

        if preds.ndim != 2 or min(preds.shape) < 5:
            raise ModelIncompatibleError(
                f"Incompatible ONNX output dimensions {tuple(preds.shape)}; expected at least 5 channels (4 bbox + classes)."
            )

        # Transpose (4 + C, N) -> (N, 4 + C)
        if expected_classes is not None:
            expected_ch = 4 + expected_classes
            if preds.shape[0] == expected_ch and preds.shape[1] != expected_ch:
                preds = preds.T
            elif preds.shape[1] == expected_ch:
                pass
            else:
                # Pick standard YOLO orientation (fewer channels than anchors) for clear error reporting
                if preds.shape[0] < preds.shape[1]:
                    preds = preds.T
                actual_classes = preds.shape[1] - 4
                raise ModelIncompatibleError(
                    f"ONNX model outputs {actual_classes} class channel(s), which does not match the "
                    f"configured {expected_classes} class label(s). Supply matching AI_PPE_CLASSES or "
                    "a <model>.classes.txt/.json sidecar."
                )
        elif preds.shape[0] < preds.shape[1]:
            preds = preds.T

        if preds.shape[1] < 5:
            raise ModelIncompatibleError(
                f"Incompatible ONNX output shape {tuple(preds.shape)} after orientation normalization."
            )
        return preds

    def _get_target_config(self) -> tuple[str, bool, Path]:
        settings = get_settings()
        ppe_path = (getattr(settings, "AI_PPE_MODEL_PATH", "") or "").strip()
        base_path = (getattr(settings, "AI_MODEL_PATH", "") or "").strip() or "yolov8n.onnx"
        target = ppe_path or base_path
        is_ppe_setting = bool(ppe_path)
        resolved = self._resolve_model_path(target)
        return target, is_ppe_setting, resolved

    def _get_engine(self):
        target, is_ppe_setting, resolved = self._get_target_config()

        with self._lock:
            suffix = resolved.suffix.lower()
            if suffix not in {".onnx", ".pt"}:
                raise ModelIncompatibleError(
                    f"Unsupported model file format '{suffix or 'none'}'. Provide a compatible .onnx model "
                    "(recommended for OpenCV DNN) or a .pt model (requires optional ultralytics)."
                )

            if not resolved.exists() or not resolved.is_file():
                raise ModelNotProvisionedError(
                    f"AI model weights file '{resolved.name}' is not provisioned at {resolved}. "
                    "Place a licensed ONNX model in backend/weights/, configure AI_MODEL_PATH, "
                    "or set AI_MODEL_URL + AI_MODEL_SHA256."
                )

            stat = resolved.stat()
            if stat.st_size == 0:
                raise ModelIncompatibleError(f"AI model file '{resolved.name}' is empty (0 bytes).")

            custom_classes = self._load_custom_onnx_classes(resolved) if suffix == ".onnx" else None
            sig = (target, str(resolved), stat.st_mtime_ns, stat.st_size, tuple(custom_classes or ()))

            if (
                self._loaded_path == target
                and self._loaded_signature == sig
                and (self._onnx_net is not None or self._pt_model is not None)
            ):
                active_classes = self._custom_class_names or sorted(COCO_MONITORED_CLASSES)
                is_custom_or_ppe = bool(is_ppe_setting or self._custom_class_names)
                return self._runtime_backend, target, is_custom_or_ppe, self._custom_class_names, active_classes

            if suffix == ".onnx":
                try:
                    net = cv2.dnn.readNetFromONNX(str(resolved))
                except Exception as exc:
                    raise ModelIncompatibleError(
                        f"Failed to load ONNX model '{resolved.name}' with OpenCV DNN: {exc}"
                    ) from exc

                # Probe output shape once on load to fail fast on incompatible/corrupt ONNX graphs or class mismatches
                try:
                    probe_blob = cv2.dnn.blobFromImage(
                        np.zeros((640, 640, 3), dtype=np.uint8),
                        1.0 / 255.0,
                        (640, 640),
                        swapRB=True,
                        crop=False,
                    )
                    net.setInput(probe_blob)
                    probe_out = net.forward()
                except Exception as exc:
                    raise ModelIncompatibleError(
                        f"ONNX model '{resolved.name}' loaded but failed OpenCV DNN forward validation: {exc}"
                    ) from exc

                if is_ppe_setting and not custom_classes:
                    # Peek channel count to give an actionable message
                    preds_probe = self._extract_yolo_predictions(probe_out, expected_classes=None)
                    n_cls = preds_probe.shape[1] - 4
                    raise ModelIncompatibleError(
                        f"Custom PPE ONNX model '{resolved.name}' ({n_cls} output classes) has no class labels "
                        "configured. Provide comma-separated AI_PPE_CLASSES or a <model>.classes.txt/.json sidecar."
                    )

                expected_count = len(custom_classes) if custom_classes else len(COCO_CLASSES)
                preds_probe = self._extract_yolo_predictions(probe_out, expected_classes=expected_count)
                self._validated_num_classes = preds_probe.shape[1] - 4

                self._onnx_net = net
                self._pt_model = None
                self._runtime_backend = "opencv_dnn_onnx"
                self._loaded_path = target
                self._loaded_signature = sig
                self._custom_class_names = custom_classes
                active_classes = list(custom_classes) if custom_classes else sorted(COCO_MONITORED_CLASSES)
                is_custom_or_ppe = bool(is_ppe_setting or custom_classes)
                return self._runtime_backend, target, is_custom_or_ppe, self._custom_class_names, active_classes

            # PyTorch (.pt) optional path — only reached if resolved.exists() is True
            try:
                from ultralytics import YOLO
            except ImportError as exc:
                raise ModelRuntimeUnavailableError(
                    "PyTorch (.pt) inference requires the optional 'ultralytics' package. "
                    "Export the model to ONNX (.onnx) for OpenCV DNN inference or install ultralytics."
                ) from exc

            try:
                pt_model = YOLO(str(resolved))
            except Exception as exc:
                raise ModelIncompatibleError(
                    f"Failed to load PyTorch model '{resolved.name}': {exc}"
                ) from exc

            names = getattr(pt_model, "names", None)
            extracted_names: list[str] | None = None
            if isinstance(names, dict) and names:
                extracted_names = [str(names[i]) for i in sorted(names.keys())]
            elif isinstance(names, list) and names:
                extracted_names = [str(x) for x in names]

            is_coco_pt = (
                extracted_names is not None
                and len(extracted_names) == len(COCO_CLASSES)
                and [normalize_class_label(x) for x in extracted_names[:5]] == COCO_CLASSES[:5]
                and not is_ppe_setting
            )

            self._pt_model = pt_model
            self._onnx_net = None
            self._runtime_backend = "ultralytics_pytorch"
            self._loaded_path = target
            self._loaded_signature = sig
            self._custom_class_names = None if is_coco_pt else extracted_names
            self._validated_num_classes = len(extracted_names) if extracted_names else None
            active_classes = (
                sorted(COCO_MONITORED_CLASSES) if is_coco_pt else (extracted_names or sorted(COCO_MONITORED_CLASSES))
            )
            is_custom_or_ppe = bool(is_ppe_setting or (extracted_names and not is_coco_pt))
            return self._runtime_backend, target, is_custom_or_ppe, self._custom_class_names, active_classes

    def get_model_metadata(self) -> dict[str, Any]:
        settings = get_settings()
        target, is_ppe_setting, resolved = self._get_target_config()
        model_name = Path(target).name
        suffix = resolved.suffix.lower()
        custom_license = (getattr(settings, "AI_MODEL_LICENSE", "") or "").strip()
        max_upload_mb = int(getattr(settings, "MAX_UPLOAD_SIZE_MB", 25) or 25)

        model_status = "ready"
        load_error: str | None = None
        is_custom_or_ppe = is_ppe_setting
        supported_classes = sorted(COCO_MONITORED_CLASSES)
        runtime_label = "OpenCV DNN (ONNX)" if suffix == ".onnx" else ("Ultralytics PyTorch" if suffix == ".pt" else "Unsupported Format")

        try:
            backend, _target, is_custom_or_ppe, _custom_names, active_classes = self._get_engine()
            supported_classes = list(active_classes)
            runtime_label = "OpenCV DNN (ONNX)" if backend == "opencv_dnn_onnx" else "Ultralytics PyTorch"
        except ModelNotProvisionedError as exc:
            model_status = "missing"
            load_error = str(exc)
            if is_ppe_setting:
                try:
                    c_names = self._load_custom_onnx_classes(resolved)
                    if c_names:
                        supported_classes = list(c_names)
                except ModelIncompatibleError:
                    pass
        except ModelRuntimeUnavailableError as exc:
            model_status = "runtime_unavailable"
            load_error = str(exc)
        except ModelIncompatibleError as exc:
            model_status = "incompatible"
            load_error = str(exc)
        except Exception as exc:
            model_status = "incompatible"
            load_error = f"Unexpected model load failure: {exc}"

        model_available = model_status == "ready"
        default_req_setting = getattr(settings, "AI_DEFAULT_REQUIRED_PPE", "helmet,vest")
        caps = inspect_model_capabilities(
            supported_classes,
            model_name,
            default_required_ppe=default_req_setting,
        )
        ppe_capable = model_available and bool(
            caps["ppe_violation_classes_supported"] or caps["positive_ppe_classes_supported"]
        )

        if model_status == "missing":
            notice = (
                f"Configured AI model weights file '{model_name}' is not provisioned on disk "
                "(backend/weights/ or AI_MODEL_PATH). Existing detection history remains viewable, "
                "but live media inference requires provisioning a compatible ONNX model "
                "(or configuring AI_MODEL_URL + AI_MODEL_SHA256 for ephemeral cloud deployments). "
                "See backend/weights/README.md."
            )
        elif model_status == "runtime_unavailable":
            notice = (
                f"Configured PyTorch model '{model_name}' cannot run because the optional 'ultralytics' "
                "runtime is not installed. Export the model to ONNX (.onnx) for OpenCV DNN inference."
            )
        elif model_status == "incompatible":
            notice = (
                f"Configured AI model '{model_name}' failed compatibility validation: {load_error} "
                "Live inference is disabled until a valid model and matching class labels are provisioned."
            )
        elif ppe_capable:
            unsupported_labels = [
                PPE_CATEGORY_LABELS.get(k, k) for k in caps.get("unsupported_ppe_categories", [])
            ]
            unsupported_clause = (
                f" Does NOT detect: {', '.join(unsupported_labels)}."
                if unsupported_labels
                else ""
            )
            notice = (
                "Dedicated PPE/safety ONNX model loaded and verified. Safety Violation Analysis "
                "evaluates spatial person-to-PPE associations strictly for enabled required-PPE rules."
                f"{unsupported_clause} Accuracy drops on distant, dark, or occluded workers, bare heads "
                "can be missed, and bright non-PPE clothing or hats may trigger false positives; "
                "human Safety Officer review remains mandatory."
            )
        else:
            notice = (
                "Using pretrained COCO YOLOv8n baseline via real OpenCV DNN ONNX inference. Genuinely detects "
                "'person' and vehicle classes (truck, car, bus, motorcycle, train, bicycle) and evaluates "
                "personnel-to-vehicle proximity. Does NOT classify helmets, safety vests, masks, gloves, boots, "
                "fire, or smoke unless a dedicated PPE ONNX model is configured via AI_PPE_MODEL_PATH "
                "(plus AI_PPE_CLASSES or a .classes.txt/.json sidecar). Human Safety Officer verification is mandatory."
            )

        resolved_license = (
            custom_license
            if custom_license
            else (
                "User-Provided Model License (verify vendor terms)"
                if is_custom_or_ppe
                else "AGPL-3.0 (Ultralytics YOLOv8 COCO)"
            )
        )

        return {
            "model_name": model_name,
            "model_source": (
                "Configured Pretrained PPE / Safety YOLO Weights"
                if is_custom_or_ppe
                else "Ultralytics YOLOv8n (pretrained COCO weights)"
            ),
            "inference_runtime": runtime_label,
            "license": resolved_license,
            "model_status": model_status,
            "model_available": model_available,
            "load_error": load_error,
            "ppe_model_configured": is_custom_or_ppe,
            "ppe_detection_capable": ppe_capable,
            "video_inference_supported": True,
            "max_upload_size_mb": max_upload_mb,
            "supported_default_classes": supported_classes,
            "capabilities": caps,
            "limitations_notice": notice,
            "confidence_threshold": settings.AI_CONFIDENCE_THRESHOLD,
            "dedup_window_seconds": settings.AI_DEDUP_WINDOW_SECONDS,
        }

    def _infer_bgr_onnx(
        self,
        image_bgr: np.ndarray,
        conf_threshold: float,
        is_ppe: bool = False,
        custom_classes: list[str] | None = None,
        frame_index: int | None = None,
    ) -> tuple[list[dict[str, Any]], np.ndarray]:
        orig_h, orig_w = image_bgr.shape[:2]
        input_size = 640
        scale = min(input_size / orig_w, input_size / orig_h)
        new_w, new_h = int(round(orig_w * scale)), int(round(orig_h * scale))
        resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

        canvas = np.full((input_size, input_size, 3), 114, dtype=np.uint8)
        pad_x = (input_size - new_w) // 2
        pad_y = (input_size - new_h) // 2
        canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized

        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 255.0, (input_size, input_size), swapRB=True, crop=False)
        with self._lock:
            self._onnx_net.setInput(blob)
            outputs = self._onnx_net.forward()

        if custom_classes:
            class_names = custom_classes
            filter_to_coco = False
        elif is_ppe:
            raise ModelIncompatibleError("Custom PPE model requires explicit class labels.")
        else:
            class_names = COCO_CLASSES
            filter_to_coco = True

        preds = self._extract_yolo_predictions(outputs, expected_classes=len(class_names))
        class_scores = preds[:, 4:]

        boxes_xywh: list[list[int]] = []
        confidences: list[float] = []
        class_ids: list[int] = []

        best_cls_ids = np.argmax(class_scores, axis=1)
        best_scores = class_scores[np.arange(preds.shape[0]), best_cls_ids]

        mask = best_scores >= conf_threshold
        filtered_preds = preds[mask]
        filtered_cls = best_cls_ids[mask]
        filtered_scores = best_scores[mask]

        # Handle both pixel-space (0..640) and normalized (0..1) box outputs safely
        boxes_are_normalized = (
            len(filtered_preds) > 0 and float(np.max(filtered_preds[:, :4])) <= 1.5
        )

        for row, cls_id, score in zip(filtered_preds, filtered_cls, filtered_scores):
            cls_idx = int(cls_id)
            if cls_idx >= len(class_names):
                continue
            cls_name = class_names[cls_idx]
            if filter_to_coco and cls_name not in COCO_MONITORED_CLASSES:
                continue

            cx, cy, bw, bh = row[:4]
            if boxes_are_normalized:
                cx *= input_size
                cy *= input_size
                bw *= input_size
                bh *= input_size

            x1 = (cx - bw / 2.0 - pad_x) / scale
            y1 = (cy - bh / 2.0 - pad_y) / scale
            x2 = (cx + bw / 2.0 - pad_x) / scale
            y2 = (cy + bh / 2.0 - pad_y) / scale

            x1 = max(0, min(orig_w - 1, int(round(x1))))
            y1 = max(0, min(orig_h - 1, int(round(y1))))
            x2 = max(0, min(orig_w - 1, int(round(x2))))
            y2 = max(0, min(orig_h - 1, int(round(y2))))
            if x2 <= x1 or y2 <= y1:
                continue

            boxes_xywh.append([x1, y1, x2 - x1, y2 - y1])
            confidences.append(float(score))
            class_ids.append(cls_idx)

        detections: list[dict[str, Any]] = []
        annotated = image_bgr.copy()
        if boxes_xywh:
            # Class-aware batched NMS prevents overlapping torso/vest boxes from suppressing Person boxes
            if hasattr(cv2.dnn, "NMSBoxesBatched"):
                indices = cv2.dnn.NMSBoxesBatched(boxes_xywh, confidences, class_ids, conf_threshold, 0.45)
            else:
                indices = cv2.dnn.NMSBoxes(boxes_xywh, confidences, conf_threshold, 0.45)
            for idx in np.array(indices).flatten():
                x, y, w, h = boxes_xywh[idx]
                cls_name = class_names[class_ids[idx]]
                conf = round(confidences[idx], 4)
                det: dict[str, Any] = {
                    "class_name": cls_name,
                    "confidence": conf,
                    "bbox": {"x1": float(x), "y1": float(y), "x2": float(x + w), "y2": float(y + h)},
                }
                if frame_index is not None:
                    det["frame_index"] = frame_index
                detections.append(det)

                cls_lower = normalize_class_label(cls_name)
                is_violation_cls = any(k.replace("-", "_") in cls_lower for k in PPE_VIOLATION_KEYWORDS)
                is_positive_ppe = cls_lower in PPE_POSITIVE_CLASSES
                if is_violation_cls:
                    color = (30, 38, 200)  # Crimson red (BGR) for missing PPE / fire / smoke
                elif is_positive_ppe:
                    color = (34, 139, 34)  # Emerald green (BGR) for verified positive PPE
                elif cls_lower == "person":
                    color = (210, 110, 0)  # Steel blue (BGR) for workers
                else:
                    color = (18, 120, 210)  # Amber (BGR) for vehicles / machinery / cones
                cv2.rectangle(annotated, (x, y), (x + w, y + h), color, 2)
                label = f"{cls_name} {conf:.2f}"
                (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
                cv2.rectangle(annotated, (x, max(0, y - th - 8)), (x + tw + 8, y), color, -1)
                cv2.putText(
                    annotated,
                    label,
                    (x + 4, max(th + 2, y - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )

        detections.sort(key=lambda d: d["confidence"], reverse=True)
        return detections, annotated

    def _infer_bgr_pt(
        self,
        image_bgr: np.ndarray,
        conf_threshold: float,
        is_ppe: bool,
        frame_index: int | None = None,
    ) -> tuple[list[dict[str, Any]], np.ndarray]:
        with self._lock:
            results = self._pt_model.predict(source=image_bgr, conf=conf_threshold, verbose=False)
        res = results[0]
        names = res.names
        detections: list[dict[str, Any]] = []
        if res.boxes is not None:
            for box in res.boxes:
                cls_idx = int(box.cls[0].item())
                cls_name = str(names.get(cls_idx, cls_idx)) if isinstance(names, dict) else str(names[cls_idx])
                if not is_ppe and cls_name not in COCO_MONITORED_CLASSES:
                    continue
                conf = round(float(box.conf[0].item()), 4)
                x1, y1, x2, y2 = [round(float(v), 1) for v in box.xyxy[0].tolist()]
                det: dict[str, Any] = {
                    "class_name": cls_name,
                    "confidence": conf,
                    "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                }
                if frame_index is not None:
                    det["frame_index"] = frame_index
                detections.append(det)
        detections.sort(key=lambda d: d["confidence"], reverse=True)
        return detections, res.plot()

    def analyze_image(
        self,
        image_path: Path,
        conf_threshold: float | None = None,
        required_ppe: list[str] | None = None,
    ) -> DetectionResult:
        settings = get_settings()
        threshold = settings.AI_CONFIDENCE_THRESHOLD if conf_threshold is None else max(0.10, min(0.95, float(conf_threshold)))
        backend, target_path, is_custom_or_ppe, custom_classes, active_classes = self._get_engine()
        try:
            with Image.open(image_path) as pil_img:
                pil_img.load()
                rgb = pil_img.convert("RGB")
                image_bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise UnsupportedMediaError(
                "Uploaded image could not be decoded. Provide a valid, uncorrupted JPG, PNG, or WebP image."
            ) from exc
        if image_bgr is None or image_bgr.size == 0:
            raise UnsupportedMediaError(
                "Uploaded image could not be decoded. Provide a valid, uncorrupted JPG, PNG, or WebP image."
            )
        orig_h, orig_w = image_bgr.shape[:2]

        if backend == "opencv_dnn_onnx":
            detections, annotated_bgr = self._infer_bgr_onnx(
                image_bgr, threshold, is_ppe=is_custom_or_ppe, custom_classes=custom_classes
            )
        else:
            detections, annotated_bgr = self._infer_bgr_pt(image_bgr, threshold, is_custom_or_ppe)

        ok, buf = cv2.imencode(".jpg", annotated_bgr)
        annotated_rel: str | None = None
        if ok:
            annotated_rel, _ = storage_service.save_bytes(
                buf.tobytes(),
                "ai_annotated",
                f"annotated_{uuid.uuid4().hex[:8]}.jpg",
            )

        detected_classes = sorted({d["class_name"] for d in detections})
        max_conf = max((d["confidence"] for d in detections), default=0.0)
        model_name = Path(target_path).name
        analysis = analyze_safety_violations(
            detections,
            supported_classes=active_classes,
            model_name=model_name,
            conf_threshold=threshold,
            image_size=(orig_w, orig_h),
            frames_sampled=1,
            review_status="pending_review",
            required_ppe=required_ppe,
            default_required_ppe=getattr(settings, "AI_DEFAULT_REQUIRED_PPE", "helmet,vest"),
        )
        violation_flag = bool(
            analysis["supported_violation_count"] > 0 or analysis["manual_review_count"] > 0
        )
        violation_summary = analysis["summary"][:255] if analysis.get("summary") else None
        meta = self.get_model_metadata()

        return DetectionResult(
            model_name=model_name,
            model_version=backend,
            model_license=meta["license"],
            supported_classes=active_classes,
            limitations_notice=meta["limitations_notice"],
            detections=detections,
            detected_classes=detected_classes,
            violation_flag=violation_flag,
            violation_summary=violation_summary,
            max_confidence=max_conf,
            annotated_media_path=annotated_rel,
            confidence_threshold_used=threshold,
            frames_sampled=1,
            violation_analysis=analysis,
            image_width=orig_w,
            image_height=orig_h,
            inference_status="completed_with_detections" if detections else "completed_no_detections",
        )

    def analyze_video(
        self,
        video_path: Path,
        max_samples: int = 5,
        conf_threshold: float | None = None,
        required_ppe: list[str] | None = None,
    ) -> DetectionResult:
        settings = get_settings()
        threshold = settings.AI_CONFIDENCE_THRESHOLD if conf_threshold is None else max(0.10, min(0.95, float(conf_threshold)))
        backend, target_path, is_custom_or_ppe, custom_classes, active_classes = self._get_engine()

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise UnsupportedMediaError(
                "Uploaded video could not be opened for frame inference (unsupported container or codec). "
                "Upload a standard H.264 MP4/WebM video clip or a JPG/PNG image frame."
            )

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        step = max(1, total_frames // max_samples) if total_frames > 0 else 15

        detections: list[dict[str, Any]] = []
        best_annotated_bgr = None
        best_frame_det_count = -1
        frame_size: tuple[int, int] | None = None

        frame_idx = 0
        sampled = 0
        try:
            while sampled < max_samples:
                if total_frames > 0 and frame_idx >= total_frames:
                    break
                if total_frames > 0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                ret, frame = cap.read()
                if not ret or frame is None or frame.size == 0:
                    break

                if frame_size is None:
                    fh, fw = frame.shape[:2]
                    frame_size = (fw, fh)

                if backend == "opencv_dnn_onnx":
                    frame_dets, annotated = self._infer_bgr_onnx(
                        frame,
                        threshold,
                        is_ppe=is_custom_or_ppe,
                        custom_classes=custom_classes,
                        frame_index=frame_idx,
                    )
                else:
                    frame_dets, annotated = self._infer_bgr_pt(
                        frame, threshold, is_custom_or_ppe, frame_index=frame_idx
                    )

                detections.extend(frame_dets)
                if len(frame_dets) > best_frame_det_count:
                    best_frame_det_count = len(frame_dets)
                    best_annotated_bgr = annotated

                sampled += 1
                frame_idx += step
        finally:
            cap.release()

        if sampled == 0:
            raise UnsupportedMediaError(
                "Uploaded video produced zero decodable frames (unsupported codec or corrupted stream). "
                "Upload a standard MP4/WebM video clip or a JPG/PNG image frame."
            )

        annotated_rel: str | None = None
        if best_annotated_bgr is not None:
            ok, buf = cv2.imencode(".jpg", best_annotated_bgr)
            if ok:
                annotated_rel, _ = storage_service.save_bytes(
                    buf.tobytes(),
                    "ai_annotated",
                    f"video_preview_{uuid.uuid4().hex[:8]}.jpg",
                )

        detections.sort(key=lambda d: d["confidence"], reverse=True)
        detected_classes = sorted({d["class_name"] for d in detections})
        max_conf = max((d["confidence"] for d in detections), default=0.0)
        model_name = Path(target_path).name
        analysis = analyze_safety_violations(
            detections,
            supported_classes=active_classes,
            model_name=model_name,
            conf_threshold=threshold,
            image_size=frame_size,
            frames_sampled=sampled,
            review_status="pending_review",
            required_ppe=required_ppe,
            default_required_ppe=getattr(settings, "AI_DEFAULT_REQUIRED_PPE", "helmet,vest"),
        )
        violation_flag = bool(
            analysis["supported_violation_count"] > 0 or analysis["manual_review_count"] > 0
        )
        violation_summary = analysis["summary"][:255] if analysis.get("summary") else None
        meta = self.get_model_metadata()

        return DetectionResult(
            model_name=model_name,
            model_version=backend,
            model_license=meta["license"],
            supported_classes=active_classes,
            limitations_notice=meta["limitations_notice"],
            detections=detections,
            detected_classes=detected_classes,
            violation_flag=violation_flag,
            violation_summary=violation_summary,
            max_confidence=max_conf,
            annotated_media_path=annotated_rel,
            confidence_threshold_used=threshold,
            frames_sampled=sampled,
            violation_analysis=analysis,
            image_width=frame_size[0] if frame_size else None,
            image_height=frame_size[1] if frame_size else None,
            inference_status="completed_with_detections" if detections else "completed_no_detections",
        )


safety_detector = SafetyVisionDetector()
