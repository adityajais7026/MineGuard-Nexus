# Third-Party Notices & AI Model Licensing Disclosures

MineGuard Nexus does **not** commit or redistribute third-party AI model weight binaries (`*.onnx`, `*.pt`, `*.pth`, `*.safetensors`) in Git. When an operator provisions the verified PPE detection model at runtime via environment variables (`AI_MODEL_URL`, `AI_MODEL_SHA256`, `AI_PPE_MODEL_PATH`, `AI_PPE_CLASSES`), the following upstream copyright, dataset, and model-weight licenses apply.

---

## 1. PPE Detection Model: `VoxDroid/ppe-guard` (`v2.0.1` — `ppe-yolo26s.onnx`)

- **Upstream Repository:** <https://github.com/VoxDroid/ppe-guard> (formerly `VoxDroid/Construction-Site-Safety-PPE-Detection`)
- **Official Release:** `v2.0.1` (`PPE Guard 2.0.1`)
- **Official Artifact URL:** `https://github.com/VoxDroid/ppe-guard/releases/download/v2.0.1/ppe-yolo26s.onnx`
- **Verified File Size:** `38,170,051` bytes (`36.40 MB`)
- **Verified SHA-256 Digest:** `be9cf5411f135710f20ba2eb54deb0266003a7af074b6707ba7b0863eac3fd64`
- **Verified Embedded Ordered Classes (`nc = 10`):**
  `0: Hardhat`, `1: Mask`, `2: NO-Hardhat`, `3: NO-Mask`, `4: NO-Safety Vest`, `5: Person`, `6: Safety Cone`, `7: Safety Vest`, `8: machinery`, `9: vehicle`
- **Known Scope Limitations:** Does **not** detect `gloves`, `safety_shoes`/`boots`, or `safety_goggles`.

### A. Model Weights License — GNU AGPL-3.0 (Ultralytics)

Both the embedded ONNX metadata inside `ppe-yolo26s.onnx` (`license: AGPL-3.0 License (https://ultralytics.com/license)`, exported via Ultralytics `8.4.219`) and the upstream `VoxDroid/ppe-guard` `README.md` state:

> *"PPE Guard's own code is released under the MIT License. Ultralytics, and therefore the models trained and run with it, are licensed under **AGPL-3.0** by Ultralytics. Commercial or closed-source use may need an Ultralytics Enterprise licence. Check your obligations before deploying."*

**Required AGPL-3.0 Source-Sharing Disclosure:**
- **GNU Affero General Public License v3.0 (AGPL-3.0)** (<https://www.gnu.org/licenses/agpl-3.0.en.html>) imposes strong copyleft requirements, including **Section 13 (Remote Network Interaction)**: if you modify or combine an AGPL-3.0 work into a software service that users interact with remotely over a network, AGPL-3.0 requires offering the **Corresponding Source** of the combined/covered work to all network users under the terms of AGPL-3.0.
- **Important Legal Notice for MineGuard Nexus Operators:** Because `README.md` currently carries a proprietary `All rights reserved` copyright notice for MineGuard Nexus, deploying AGPL-3.0 Ultralytics-trained weights (`ppe-yolo26s.onnx` or `yolov8n.onnx`) in a closed-source commercial service **cannot be assumed legally compliant without operator legal review**. Before commercial or closed-source production operation, the project owner must **either**:
  1. Release/offer the corresponding source code of the covered application under **GNU AGPL-3.0** in compliance with AGPL-3.0 Section 13, **or**
  2. Obtain an **Ultralytics Enterprise commercial license** (<https://www.ultralytics.com/license>), **or**
  3. Substitute a PPE ONNX model trained with a permissive non-copyleft framework (e.g., Apache-2.0 / MIT).

### B. Training Dataset Attribution — Construction Site Safety (CC BY 4.0)

`ppe-yolo26s.onnx` was fine-tuned by `VoxDroid/ppe-guard` on the **Construction Site Safety** dataset (Roboflow Universe export v28):
- **Source:** <https://universe.roboflow.com/roboflow-universe-projects/construction-site-safety>
- **License:** **Creative Commons Attribution 4.0 International (CC BY 4.0)** (<https://creativecommons.org/licenses/by/4.0/>)

### C. Upstream `VoxDroid/ppe-guard` Repository License Notice (MIT)

Preserved verbatim from `https://github.com/VoxDroid/ppe-guard/blob/main/LICENSE` (applies to `VoxDroid/ppe-guard` repository metadata/documentation; does **not** override Ultralytics's AGPL-3.0 license on the trained weights):

```text
MIT License

Copyright (c) 2025 Izeno

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. Core Inference Runtime

- **OpenCV (`opencv-python-headless`)** — Apache License 2.0 (<https://github.com/opencv/opencv/blob/master/LICENSE>)
- **NumPy** — BSD-3-Clause (<https://numpy.org/doc/stable/license.html>)
- **Pillow** — MIT-CMU (<https://github.com/python-pillow/Pillow/blob/main/LICENSE>)
