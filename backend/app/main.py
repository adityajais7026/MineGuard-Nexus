import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import (
    admin,
    ai_monitoring,
    audit,
    auth,
    compliance,
    corrective_actions,
    dashboard,
    environmental,
    files,
    incidents,
    inspections,
    notifications,
    reports,
    workforce,
)
from app.core.config import get_settings
from app.core.database import get_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mineguard")

settings = get_settings()

docs_enabled = settings.ENABLE_API_DOCS and settings.ENVIRONMENT.lower() != "production"

app = FastAPI(
    title="MineGuard Nexus API",
    description="AI-Based Smart Governance and Compliance Monitoring System for Coal Mines",
    version="1.0.0",
    docs_url="/docs" if docs_enabled else None,
    redoc_url="/redoc" if docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Origin", "X-Requested-With"],
    expose_headers=["Content-Disposition"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith(f"{settings.API_V1_PREFIX}/auth"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    if settings.ENVIRONMENT.lower() == "production":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    logger.exception("Unhandled application error: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred. Please contact the system administrator."},
    )


@app.get("/health", tags=["System"])
def health_check():
    db_ok = False
    db_mode = "unconfigured"
    if settings.DATABASE_URL:
        db_mode = "sqlite_dev_fallback" if settings.DATABASE_URL.startswith("sqlite") else "postgresql"
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "service": "MineGuard Nexus API",
        "environment": settings.ENVIRONMENT,
        "demo_mode": settings.DEMO_MODE,
        "database_connected": db_ok,
        "database_mode": db_mode,
    }


prefix = settings.API_V1_PREFIX
app.include_router(auth.router, prefix=prefix)
app.include_router(dashboard.router, prefix=prefix)
app.include_router(incidents.router, prefix=prefix)
app.include_router(corrective_actions.router, prefix=prefix)
app.include_router(compliance.router, prefix=prefix)
app.include_router(inspections.router, prefix=prefix)
app.include_router(environmental.router, prefix=prefix)
app.include_router(ai_monitoring.router, prefix=prefix)
app.include_router(workforce.router, prefix=prefix)
app.include_router(notifications.router, prefix=prefix)
app.include_router(reports.router, prefix=prefix)
app.include_router(audit.router, prefix=prefix)
app.include_router(admin.router, prefix=prefix)
app.include_router(files.router, prefix=prefix)
