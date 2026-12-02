# AI Model Weights Directory

Model binary files (`*.onnx`, `*.pt`, `*.pth`, `*.safetensors`, `*.weights`) are intentionally excluded from Git to:

1. Avoid committing large binary artifacts into Git history.
2. Respect third-party model licensing (for example, Ultralytics YOLOv8 pretrained COCO weights are distributed under **GNU AGPL-3.0** unless covered by an Ultralytics Enterprise commercial license).

> **Graceful Missing-Weight Behavior:** If no weights file is present in `backend/weights/` (such as on a fresh GitHub clone or initial Render deploy), the MineGuard Nexus API boots normally, `GET /api/v1/ai-monitoring/model-info` reports `"model_available": false` and `"model_status": "missing"`, existing detection records remain readable, and `POST /api/v1/ai-monitoring/analyze` returns HTTP `503 Service Unavailable` with actionable instructions instead of fabricating detections.

---

## Providing Model Weights Locally

### Option 1: ONNX Runtime (Recommended — OpenCV DNN, No PyTorch Required)
1. Place your licensed YOLOv8/v11 ONNX detection model in `backend/weights/` (for example, `backend/weights/yolov8n.onnx` or a dedicated PPE detection model `backend/weights/ppe_detector.onnx`).
2. Configure `backend/.env`:
   ```env
   # Baseline COCO object detector (person & vehicles only; does NOT detect PPE)
   AI_MODEL_PATH=yolov8n.onnx

   # Optional dedicated PPE / fire / smoke ONNX model (overrides AI_MODEL_PATH when set)
   AI_PPE_MODEL_PATH=
   AI_PPE_CLASSES=
   AI_MODEL_LICENSE=
   ```
3. For custom ONNX PPE models, supply exact class labels (matching the ONNX output channel count) via either:
   - Comma-separated `AI_PPE_CLASSES` in `backend/.env` (e.g., `person,helmet,no_helmet,vest,no_vest`), **or**
   - A sidecar file next to the ONNX file: `<model>.classes.txt` (one label per line) or `<model>.classes.json` (JSON array of strings).

### Option 2: Exporting a Local PyTorch (`.pt`) Model to ONNX
Production Docker images built from `backend/requirements-prod.txt` use OpenCV DNN (`opencv-python-headless`, Apache-2.0) and do not install PyTorch. If you have a licensed custom `.pt` YOLOv8 PPE model locally:
```bash
yolo export model=ppe_detector.pt format=onnx imgsz=640 opset=12 simplify=True
```
Then place `ppe_detector.onnx` and `ppe_detector.classes.txt` into `backend/weights/` (or host the `.onnx` file in private object storage) and verify its SHA-256 digest before deploying.

---

## Provisioning Weights on Render (Accounting for Ephemeral Filesystem)

Render's Free plan (and any paid service without an attached Persistent Disk) uses an **ephemeral container filesystem**—files manually copied into a running container are wiped on every restart, spin-down, or redeploy. Use one of these persistent provisioning methods:

### Option A: Verified HTTPS Download on Startup (Works on Render Free & Paid Plans)
1. Upload your licensed `.onnx` file to private/controlled HTTPS object storage (e.g., Cloudflare R2, AWS S3 presigned URL, or private release asset) and compute its SHA-256 digest:
   ```powershell
   Get-FileHash .\backend\weights\<model>.onnx -Algorithm SHA256
   ```
2. Set these Render Environment Variables on `mineguard-nexus-api`:
   - `AI_MODEL_PATH=<model>.onnx` *(or `AI_PPE_MODEL_PATH=<ppe_model>.onnx` + `AI_PPE_CLASSES=...`)*
   - `AI_MODEL_URL=https://<your-storage-host>/<path>/<model>.onnx`
   - `AI_MODEL_SHA256=<64-char-hex-sha256>`
   - `AI_MODEL_LICENSE=<your-model-license>` *(e.g., `Apache-2.0` or `Commercial / Custom Trained`)*
3. On every boot or redeploy, `backend/start.sh` executes `python -m app.ai.provision`, which downloads over HTTPS, verifies the exact SHA-256 checksum, writes atomically to `/app/weights/<model>.onnx`, and deletes any mismatched file.

### Option B: Render Persistent Disk (Paid Starter+ Plans)
1. Attach a Render Persistent Disk mounted at `/var/data/weights` (or `/app/weights`).
2. Copy your licensed `.onnx` file (and optional `.classes.txt`/`.classes.json` sidecar) onto the mounted disk.
3. Set `AI_MODEL_PATH=/var/data/weights/<model>.onnx` (or `AI_PPE_MODEL_PATH`) in Render Environment Variables.

### Option C: Private Container Registry Image
Build and push a private Docker image from a CI runner that injects your licensed `.onnx` model into `backend/weights/` at image build time (`backend/Dockerfile` copies `weights/` automatically), keeping model binaries strictly out of Git.

### License Compliance
Before deploying any third-party pretrained model in production, verify its license terms (e.g., GNU AGPL-3.0 for Ultralytics pretrained weights vs. Apache-2.0 / MIT / commercial license) against your organization's legal requirements.
