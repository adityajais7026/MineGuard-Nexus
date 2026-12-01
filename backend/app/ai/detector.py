"""Pretrained YOLOv8 safety detection engine (OpenCV DNN ONNX + optional Ultralytics PyTorch)."""

from dataclasses import dataclass
import json
from pathlib import Path
import threading
from typing import Any
import uuid

import cv2
import numpy as np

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
    "no_vest",
    "no-vest",
    "no_ppe",
    "no-ppe",
    "no_mask",
    "no-mask",
    "no_gloves",
    "no-gloves",
    "no_boots",
    "no-boots",
    "fire",
    "smoke",
}

FIRE_HAZARD_KEYWORDS = {"fire", "smoke", "flame"}
VEHICLE_CLASSES = {"truck", "car", "bus", "motorcycle", "train", "bicycle"}


def infer_incident_category_from_detections(detected_classes: list[str], ppe_model_configured: bool = False) -> str:
    """Honestly map detected classes to an incident category without fabricating PPE violations."""
    lower = {c.lower() for c in detected_classes}
    if any(any(k in cls for k in FIRE_HAZARD_KEYWORDS) for cls in lower):
        return "fire_hazard"
    if any(any(k in cls for k in PPE_VIOLATION_KEYWORDS - FIRE_HAZARD_KEYWORDS) for cls in lower):
        return "ppe_violation"
    if ppe_model_configured and any("helmet" in cls or "vest" in cls or "ppe" in cls for cls in lower):
        return "ppe_violation"
    has_person = "person" in lower
    has_vehicle = bool(lower.intersection(VEHICLE_CLASSES))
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


class SafetyVisionDetector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._onnx_net = None
        self._pt_model = None
        self._loaded_path: str | None = None
        self._runtime_backend: str = "opencv_dnn_onnx"
        self._custom_class_names: list[str] | None = None

    def _resolve_model_path(self, configured_path: str) -> Path:
        weights_dir = Path(__file__).resolve().parents[2] / "weights"
        weights_dir.mkdir(parents=True, exist_ok=True)
        p = Path(configured_path)
        if p.is_absolute() and p.exists():
            return p
        candidate = weights_dir / configured_path
        if candidate.exists():
            return candidate
        if p.exists():
            return p
        return candidate

    def _load_custom_onnx_classes(self, resolved_model: Path) -> list[str] | None:
        """Load custom class names for ONNX PPE weights from AI_PPE_CLASSES env or sidecar file."""
        settings = get_settings()
        env_classes = [c.strip() for c in settings.AI_PPE_CLASSES.split(",") if c.strip()]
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
                if isinstance(data, list) and all(isinstance(x, str) for x in data):
                    return data
            except Exception:
                pass
        return None

    def _get_engine(self):
        settings = get_settings()
        ppe_path = settings.AI_PPE_MODEL_PATH.strip()
        base_path = settings.AI_MODEL_PATH.strip() or "yolov8n.onnx"
        target = ppe_path or base_path
        is_ppe = bool(ppe_path)

        with self._lock:
            if self._loaded_path == target and (self._onnx_net is not None or self._pt_model is not None):
                return self._runtime_backend, target, is_ppe, self._custom_class_names

            resolved = self._resolve_model_path(target)
            if resolved.suffix.lower() == ".onnx":
                if not resolved.exists():
                    raise FileNotFoundError(
                        f"ONNX weights file not found at {resolved}. Place yolov8n.onnx in backend/weights/."
                    )
                self._onnx_net = cv2.dnn.readNetFromONNX(str(resolved))
                self._pt_model = None
                self._runtime_backend = "opencv_dnn_onnx"
                self._loaded_path = target
                self._custom_class_names = self._load_custom_onnx_classes(resolved) if is_ppe else None
                return self._runtime_backend, target, is_ppe, self._custom_class_names

            from ultralytics import YOLO

            self._pt_model = YOLO(str(resolved))
            self._onnx_net = None
            self._runtime_backend = "ultralytics_pytorch"
            self._loaded_path = target
            names = getattr(self._pt_model, "names", None)
            if isinstance(names, dict):
                self._custom_class_names = [str(names[i]) for i in sorted(names.keys())] if is_ppe else None
            else:
                self._custom_class_names = None
            return self._runtime_backend, target, is_ppe, self._custom_class_names

    def get_model_metadata(self) -> dict[str, Any]:
        settings = get_settings()
        ppe_path = settings.AI_PPE_MODEL_PATH.strip()
        has_ppe = bool(ppe_path)
        model_path = ppe_path or settings.AI_MODEL_PATH.strip() or "yolov8n.onnx"
        resolved = self._resolve_model_path(model_path)

        supported_classes = sorted(COCO_MONITORED_CLASSES)
        if has_ppe:
            custom_names = self._custom_class_names or self._load_custom_onnx_classes(resolved)
            if custom_names:
                supported_classes = list(custom_names)

        model_available = resolved.exists()
        if not model_available:
            notice = (
                f"Configured AI model weights file '{Path(model_path).name}' is not provisioned on disk "
                "(backend/weights/ or AI_MODEL_PATH). Existing detection history remains viewable, "
                "but live media analysis requires provisioning a licensed ONNX or PyTorch model file. "
                "See backend/weights/README.md."
            )
        elif has_ppe:
            notice = (
                "Dedicated pretrained PPE/safety weights configured via AI_PPE_MODEL_PATH. "
                "Detections reflect the exact classes defined in the loaded weights; human Safety Officer "
                "review remains mandatory before incident confirmation."
            )
        else:
            notice = (
                "Using pretrained COCO YOLOv8n baseline. Genuinely detects 'person' and vehicle classes "
                "(truck, car, bus, motorcycle, train, bicycle) via real OpenCV DNN inference. "
                "Does NOT natively classify safety helmets, high-visibility vests, gloves, safety boots, "
                "fire, or smoke unless pretrained PPE weights are configured via AI_PPE_MODEL_PATH "
                "(and optional AI_PPE_CLASSES for ONNX). All flagged events require human Safety Officer review."
            )

        return {
            "model_name": Path(model_path).name,
            "model_source": (
                "Configured Pretrained PPE / Safety YOLO Weights"
                if has_ppe
                else "Ultralytics YOLOv8n (pretrained COCO weights)"
            ),
            "inference_runtime": "OpenCV DNN (ONNX)" if model_path.endswith(".onnx") else "Ultralytics PyTorch",
            "license": "User-Provided Model License (verify vendor terms)" if has_ppe else "AGPL-3.0 (Ultralytics)",
            "model_available": model_available,
            "ppe_model_configured": has_ppe,
            "ppe_detection_capable": has_ppe and model_available,
            "supported_default_classes": supported_classes,
            "limitations_notice": notice,
            "confidence_threshold": settings.AI_CONFIDENCE_THRESHOLD,
            "dedup_window_seconds": settings.AI_DEDUP_WINDOW_SECONDS,
        }

    def _evaluate_detections(self, detections: list[dict[str, Any]], is_ppe_model: bool) -> tuple[bool, str | None]:
        if not detections:
            return False, None

        classes = {d["class_name"].lower() for d in detections}
        if is_ppe_model:
            flagged = [c for c in classes if any(k in c for k in PPE_VIOLATION_KEYWORDS)]
            if flagged:
                return (
                    True,
                    f"Potential PPE/hazard class detected by model: {', '.join(sorted(flagged))}. Requires Safety Officer confirmation.",
                )
            return False, None

        person_count = sum(1 for d in detections if d["class_name"] == "person")
        vehicle_count = sum(1 for d in detections if d["class_name"] in {"truck", "car", "bus", "motorcycle", "train"})
        if person_count > 0 and vehicle_count > 0:
            return (
                True,
                f"Personnel ({person_count}) and heavy vehicle/equipment ({vehicle_count}) detected in frame — verify safe separation & PPE compliance.",
            )
        if person_count > 0:
            return (
                True,
                f"{person_count} person(s) detected in monitored zone — queued for human PPE & zone-access verification.",
            )
        return False, None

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
        self._onnx_net.setInput(blob)
        outputs = self._onnx_net.forward()

        # YOLOv8 ONNX output shape is (1, 4 + num_classes, 8400) -> transpose to (8400, 4 + num_classes)
        preds = np.squeeze(outputs, axis=0)
        if preds.shape[0] < preds.shape[1]:
            preds = preds.T

        class_scores = preds[:, 4:]
        num_model_classes = class_scores.shape[1]
        if is_ppe and custom_classes:
            class_names = custom_classes
            filter_to_coco = False
        elif is_ppe:
            class_names = [f"class_{i}" for i in range(num_model_classes)]
            filter_to_coco = False
        else:
            class_names = COCO_CLASSES
            filter_to_coco = True

        boxes_xywh: list[list[int]] = []
        confidences: list[float] = []
        class_ids: list[int] = []

        best_cls_ids = np.argmax(class_scores, axis=1)
        best_scores = class_scores[np.arange(preds.shape[0]), best_cls_ids]

        mask = best_scores >= conf_threshold
        filtered_preds = preds[mask]
        filtered_cls = best_cls_ids[mask]
        filtered_scores = best_scores[mask]

        for row, cls_id, score in zip(filtered_preds, filtered_cls, filtered_scores):
            cls_idx = int(cls_id)
            if cls_idx >= len(class_names):
                continue
            cls_name = class_names[cls_idx]
            if filter_to_coco and cls_name not in COCO_MONITORED_CLASSES:
                continue

            cx, cy, bw, bh = row[:4]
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

                cls_lower = cls_name.lower()
                is_violation_cls = any(k in cls_lower for k in PPE_VIOLATION_KEYWORDS)
                color = (30, 38, 200) if is_violation_cls else ((0, 110, 220) if cls_lower == "person" else (18, 92, 168))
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
        results = self._pt_model.predict(source=image_bgr, conf=conf_threshold, verbose=False)
        res = results[0]
        names = res.names
        detections: list[dict[str, Any]] = []
        if res.boxes is not None:
            for box in res.boxes:
                cls_idx = int(box.cls[0].item())
                cls_name = str(names.get(cls_idx, cls_idx))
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

    def analyze_image(self, image_path: Path, conf_threshold: float | None = None) -> DetectionResult:
        settings = get_settings()
        threshold = settings.AI_CONFIDENCE_THRESHOLD if conf_threshold is None else max(0.10, min(0.95, float(conf_threshold)))
        backend, target_path, is_ppe, custom_classes = self._get_engine()
        image_bgr = cv2.imread(str(image_path))
        if image_bgr is None:
            raise ValueError("Unable to decode uploaded image.")

        if backend == "opencv_dnn_onnx":
            detections, annotated_bgr = self._infer_bgr_onnx(
                image_bgr, threshold, is_ppe=is_ppe, custom_classes=custom_classes
            )
        else:
            detections, annotated_bgr = self._infer_bgr_pt(image_bgr, threshold, is_ppe)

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
        violation_flag, violation_summary = self._evaluate_detections(detections, is_ppe)
        meta = self.get_model_metadata()

        return DetectionResult(
            model_name=Path(target_path).name,
            model_version=backend,
            model_license=meta["license"],
            supported_classes=meta["supported_default_classes"],
            limitations_notice=meta["limitations_notice"],
            detections=detections,
            detected_classes=detected_classes,
            violation_flag=violation_flag,
            violation_summary=violation_summary,
            max_confidence=max_conf,
            annotated_media_path=annotated_rel,
            confidence_threshold_used=threshold,
            frames_sampled=1,
        )

    def analyze_video(
        self,
        video_path: Path,
        max_samples: int = 5,
        conf_threshold: float | None = None,
    ) -> DetectionResult:
        settings = get_settings()
        threshold = settings.AI_CONFIDENCE_THRESHOLD if conf_threshold is None else max(0.10, min(0.95, float(conf_threshold)))
        backend, target_path, is_ppe, custom_classes = self._get_engine()

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise RuntimeError("Could not open uploaded video stream.")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        step = max(1, total_frames // max_samples) if total_frames > 0 else 15

        detections: list[dict[str, Any]] = []
        best_annotated_bgr = None
        best_frame_det_count = -1

        frame_idx = 0
        sampled = 0
        try:
            while sampled < max_samples:
                if total_frames > 0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                ret, frame = cap.read()
                if not ret:
                    break

                if backend == "opencv_dnn_onnx":
                    frame_dets, annotated = self._infer_bgr_onnx(
                        frame, threshold, is_ppe=is_ppe, custom_classes=custom_classes, frame_index=frame_idx
                    )
                else:
                    frame_dets, annotated = self._infer_bgr_pt(
                        frame, threshold, is_ppe, frame_index=frame_idx
                    )

                detections.extend(frame_dets)
                if len(frame_dets) > best_frame_det_count:
                    best_frame_det_count = len(frame_dets)
                    best_annotated_bgr = annotated

                sampled += 1
                frame_idx += step
        finally:
            cap.release()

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
        violation_flag, violation_summary = self._evaluate_detections(detections, is_ppe)
        meta = self.get_model_metadata()

        return DetectionResult(
            model_name=Path(target_path).name,
            model_version=backend,
            model_license=meta["license"],
            supported_classes=meta["supported_default_classes"],
            limitations_notice=meta["limitations_notice"],
            detections=detections,
            detected_classes=detected_classes,
            violation_flag=violation_flag,
            violation_summary=violation_summary,
            max_confidence=max_conf,
            annotated_media_path=annotated_rel,
            confidence_threshold_used=threshold,
            frames_sampled=sampled,
        )


safety_detector = SafetyVisionDetector()
