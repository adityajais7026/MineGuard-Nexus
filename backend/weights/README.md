# AI Model Weights Directory

Model binary files (`*.onnx`, `*.pt`, `*.pth`, `*.safetensors`, `*.weights`) are intentionally excluded from Git to:

1. Avoid committing large binary artifacts into Git history.
2. Respect third-party model licensing (for example, Ultralytics YOLOv8 pretrained weights are distributed under **GNU AGPL-3.0** unless covered by an Ultralytics Enterprise commercial license).

> **Graceful Missing-Weight Behavior:** If no weights file is present in `backend/weights/` (such as on a fresh GitHub clone or initial cloud deploy), the MineGuard Nexus API boots normally, `GET /api/v1/ai-monitoring/model-info` reports `"model_available": false`, existing detection records remain readable, and `POST /api/v1/ai-monitoring/analyze` returns HTTP `503 Service Unavailable` with instructions instead of crashing.

---

## Providing Model Weights Locally

### Option 1: ONNX Runtime (Recommended — OpenCV DNN, No PyTorch Required)
1. Place your licensed ONNX detection model in `backend/weights/` (for example, `backend/weights/yolov8n.onnx` or a dedicated PPE detection model `backend/weights/ppe_detector.onnx`).
2. Configure `backend/.env`:
   ```env
   # Baseline COCO object detector (person & vehicles only; does NOT detect PPE)
   AI_MODEL_PATH=yolov8n.onnx

   # Optional dedicated PPE / fire / smoke ONNX model (overrides AI_MODEL_PATH when set)
   AI_PPE_MODEL_PATH=
   AI_PPE_CLASSES=
   ```
3. For custom ONNX PPE models, supply class labels via either:
   - Comma-separated `AI_PPE_CLASSES` in `backend/.env` (e.g., `helmet,no_helmet,vest,no_vest,person`), **or**
   - A sidecar file next to the ONNX file: `<model>.classes.txt` (one label per line) or `<model>.classes.json` (JSON array of strings).

### Option 2: PyTorch (`.pt`) Weights (Optional Local Development Only)
- Loading `.pt` weights requires the optional `ultralytics` package (listed in `backend/requirements.txt`, **AGPL-3.0**).
- Production Docker images built from `backend/requirements-prod.txt` use OpenCV DNN (`opencv-python-headless`, Apache-2.0) and support `.onnx` weights without PyTorch.

---

## Provisioning Weights in Production (Docker / Render)

- **Render Persistent Disk (Recommended):** Mount a persistent disk at `/app/weights` (or `/var/data/weights`), upload your licensed `.onnx` file there, and set `AI_MODEL_PATH=/app/weights/<model>.onnx` (or `AI_PPE_MODEL_PATH`) in Render Environment Variables.
- **Private Docker Image Build:** If building a private container image locally with a licensed model already placed in `backend/weights/`, `backend/Dockerfile` copies `weights/` automatically.
- **License Compliance:** Before deploying any third-party pretrained model in production, verify its license terms (e.g., GNU AGPL-3.0 vs. Apache-2.0 / MIT / commercial license) against your organization's legal requirements.
