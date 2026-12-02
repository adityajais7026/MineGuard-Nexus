"""Production readiness configuration & deployment manifest verification tests (Phase 13)."""

import json
from pathlib import Path

from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"


def test_backend_docker_and_render_manifests_are_hardened():
    dockerfile = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (BACKEND_DIR / ".dockerignore").read_text(encoding="utf-8")
    start_sh = (BACKEND_DIR / "start.sh").read_text(encoding="utf-8")
    render_yaml = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    req_prod = (BACKEND_DIR / "requirements-prod.txt").read_text(encoding="utf-8")

    # Dockerfile runs as non-root, copies lean prod requirements, defines HEALTHCHECK
    assert "USER mineguard" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "requirements-prod.txt" in dockerfile
    assert "start.sh" in dockerfile

    # .dockerignore excludes secrets, dev SQLite DB, tests, and local uploads
    for pattern in (".env", "*.db", ".venv/", "storage/", "tests/"):
        assert pattern in dockerignore

    # start.sh never runs demo seeding in executable commands and supports Render $PORT + proxy headers
    exec_lines = [
        line.strip().lower()
        for line in start_sh.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert all("seed" not in line for line in exec_lines)
    assert "--proxy-headers" in start_sh
    assert "--forwarded-allow-ips='*'" not in start_sh
    assert "TRUSTED_PROXY_IPS" in start_sh
    assert "uvicorn app.main:app" in start_sh

    # requirements-prod.txt avoids heavy PyTorch/pytest while retaining OpenCV ONNX + psycopg + argon2
    req_lines = [
        line.strip().lower()
        for line in req_prod.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    req_body = "\n".join(req_lines)
    for pkg in ("fastapi", "uvicorn", "sqlalchemy", "alembic", "psycopg", "argon2-cffi", "opencv-python-headless"):
        assert pkg in req_body
    assert "pytest" not in req_body
    assert "ultralytics" not in req_body

    # render.yaml enforces safe production defaults while allowing server-gated 6-role demo login cards
    assert "runtime: docker" in render_yaml
    assert "healthCheckPath: /health" in render_yaml
    assert "value: production" in render_yaml
    assert 'value: "false"' in render_yaml
    assert "DEMO_MODE" in render_yaml
    assert "ENABLE_DEMO_SEED" in render_yaml
    assert "ENABLE_DEMO_LOGIN_PANEL" in render_yaml
    assert "ENABLE_API_DOCS" in render_yaml
    assert '- key: DEMO_MODE\n        value: "false"' in render_yaml.replace("\r\n", "\n")
    assert '- key: ENABLE_DEMO_SEED\n        value: "false"' in render_yaml.replace("\r\n", "\n")
    assert '- key: ENABLE_API_DOCS\n        value: "false"' in render_yaml.replace("\r\n", "\n")
    assert '- key: ENABLE_DEMO_LOGIN_PANEL\n        value: "true"' in render_yaml.replace("\r\n", "\n")


def test_vercel_config_and_env_examples_complete_without_secrets():
    vercel_cfg = json.loads((FRONTEND_DIR / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_cfg["outputDirectory"] == "dist"
    assert any(r["destination"] == "/index.html" for r in vercel_cfg["rewrites"])

    header_keys = {
        h["key"]
        for rule in vercel_cfg.get("headers", [])
        for h in rule.get("headers", [])
    }
    assert {"X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"}.issubset(header_keys)

    # Verify backend/.env.example documents critical settings and contains no leaked credentials
    env_example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    documented_keys = {
        line.split("=", 1)[0].strip()
        for line in env_example.splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    }
    required_settings = {
        "DATABASE_URL",
        "JWT_SECRET_KEY",
        "ENVIRONMENT",
        "DEMO_MODE",
        "ENABLE_DEMO_SEED",
        "ENABLE_DEMO_LOGIN_PANEL",
        "ENABLE_API_DOCS",
        "FRONTEND_URL",
        "ALLOWED_ORIGINS",
        "AI_MODEL_PATH",
        "AI_PPE_MODEL_PATH",
        "AI_PPE_CLASSES",
        "AI_CONFIDENCE_THRESHOLD",
        "AI_DEDUP_WINDOW_SECONDS",
        "AUTH_RATE_LIMIT_MAX_REQUESTS",
        "AUTH_RATE_LIMIT_WINDOW_SECONDS",
        "TRUSTED_PROXY_IPS",
    }
    assert required_settings.issubset(documented_keys)
    assert required_settings.issubset(set(Settings.model_fields.keys()))

    # Ensure no actual secrets are populated in templates
    for line in env_example.splitlines():
        if line.startswith("DATABASE_URL=") or line.startswith("JWT_SECRET_KEY="):
            assert line.split("=", 1)[1].strip() == ""

    fe_env = (FRONTEND_DIR / ".env.example").read_text(encoding="utf-8")
    assert "VITE_API_BASE_URL" in fe_env


def test_gitignore_and_docs_github_hygiene():
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for required_rule in (
        ".env",
        "backend/.env",
        "*.db",
        "*.db-wal",
        "*.db-shm",
        "*.sql",
        "*.bak",
        "*.pem",
        "*.key",
        "*.tsbuildinfo",
        ".vercel/",
        "backend/storage/",
        "*.onnx",
        "*.pt",
        "!backend/weights/.gitkeep",
        "!backend/weights/README.md",
    ):
        assert required_rule in gitignore, f"Missing required .gitignore rule: {required_rule}"

    assert (BACKEND_DIR / "weights" / ".gitkeep").exists()
    assert (BACKEND_DIR / "weights" / "README.md").exists()

    # Ensure no local Windows file:///C: URIs remain in repo Markdown documentation
    for md_path in (
        REPO_ROOT / "README.md",
        REPO_ROOT / "DEPLOYMENT_GUIDE.md",
        REPO_ROOT / "DEMO_OPERATIONS_GUIDE.md",
        REPO_ROOT / "DEVELOPMENT_STATUS.md",
        BACKEND_DIR / "weights" / "README.md",
    ):
        content = md_path.read_text(encoding="utf-8")
        assert "file:///C:" not in content, f"Local Windows file URI found in {md_path.name}"

