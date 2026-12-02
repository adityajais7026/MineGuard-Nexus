"""Verified HTTPS model weights provisioner for ephemeral cloud filesystems (e.g., Render).

Downloads an operator-configured ONNX model from AI_MODEL_URL into the target
AI_PPE_MODEL_PATH or AI_MODEL_PATH location ONLY when:
1. AI_MODEL_URL uses https://
2. AI_MODEL_SHA256 is set to an exact 64-character SHA-256 hex digest
3. Target extension is .onnx (or .pt) and payload does not exceed MAX_MODEL_BYTES

Writes atomically via a temp file and deletes the download on checksum mismatch.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request

from app.core.config import get_settings

MAX_MODEL_BYTES = 250 * 1024 * 1024  # 250 MB safety cap
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _resolve_target_path(configured: str) -> Path:
    weights_dir = Path(__file__).resolve().parents[2] / "weights"
    weights_dir.mkdir(parents=True, exist_ok=True)
    p = Path(configured)
    if p.is_absolute():
        return p
    if ".." in p.parts:
        raise ValueError("Relative AI model path cannot contain parent directory traversal ('..').")
    return weights_dir / p


class _HTTPSOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects (e.g. GitHub release asset -> objects.githubusercontent.com) strictly over HTTPS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            raise ValueError("Refused redirect to non-HTTPS URL during AI model download.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _sanitize_url_for_log(url: str) -> str:
    """Strip query parameters, fragments, and embedded credentials before logging."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}{parsed.path}"


def provision_configured_model() -> Path | None:
    """Download and SHA-256 verify AI_MODEL_URL if configured; return resolved path or None if unset."""
    settings = get_settings()
    url = (getattr(settings, "AI_MODEL_URL", "") or "").strip()
    if not url:
        return None

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError("AI_MODEL_URL must be a valid https:// URL.")

    expected_sha = (getattr(settings, "AI_MODEL_SHA256", "") or "").strip().lower()
    if not SHA256_RE.match(expected_sha):
        raise ValueError("AI_MODEL_SHA256 must be a valid 64-character hex SHA-256 digest when AI_MODEL_URL is set.")

    target_setting = (settings.AI_PPE_MODEL_PATH or "").strip() or (settings.AI_MODEL_PATH or "").strip() or "yolov8n.onnx"
    target_path = _resolve_target_path(target_setting)
    if target_path.suffix.lower() not in {".onnx", ".pt"}:
        raise ValueError(f"Unsupported AI model extension '{target_path.suffix}'. Expected .onnx or .pt.")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and target_path.is_file():
        if _file_sha256(target_path) == expected_sha:
            return target_path

    tmp_path = target_path.with_suffix(target_path.suffix + ".downloading")
    hasher = hashlib.sha256()
    total_bytes = 0
    safe_url = _sanitize_url_for_log(url)
    opener = urllib.request.build_opener(_HTTPSOnlyRedirectHandler())
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MineGuard-Nexus-Model-Provisioner/1.0"})
        with opener.open(req, timeout=90) as resp, tmp_path.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_MODEL_BYTES:
                    raise ValueError(
                        f"Downloaded model from {safe_url} exceeds maximum allowed size ({MAX_MODEL_BYTES // (1024 * 1024)} MB)."
                    )
                hasher.update(chunk)
                out.write(chunk)
        if total_bytes == 0:
            raise ValueError(f"Downloaded model from {safe_url} is empty (0 bytes).")
        actual_sha = hasher.hexdigest().lower()
        if actual_sha != expected_sha:
            raise ValueError(f"Model SHA-256 mismatch for {safe_url}: expected {expected_sha}, got {actual_sha}.")
        tmp_path.replace(target_path)
        return target_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def main() -> int:
    try:
        dest = provision_configured_model()
        if dest is None:
            print("[MineGuard Nexus] AI_MODEL_URL is not configured; skipping remote model download.")
            return 0
        print(f"[MineGuard Nexus] Verified AI model weights ready at {dest}")
        return 0
    except Exception as exc:
        print(f"[MineGuard Nexus] WARNING: AI model provisioning failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
