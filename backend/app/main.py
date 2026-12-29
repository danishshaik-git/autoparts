import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.auth import validate_auth_config
from app.routers.auth import router as auth_router
from app.routers.billing import router as billing_router
from app.routers.inventory import router as inventory_router

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
RESERVED_SPA_PREFIXES = ("api", "docs", "redoc", "openapi.json", "health")
logger = logging.getLogger("galaxy_autoparts.app")

DEFAULT_DEV_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


def get_cors_allowed_origins() -> list[str]:
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
    origins = [item.strip() for item in raw.split(",") if item.strip()]

    if any("*" in origin for origin in origins):
        raise RuntimeError(
            "Wildcard '*' is not allowed in CORS_ALLOWED_ORIGINS when credentials are enabled."
        )

    if app_env == "production":
        if not origins:
            raise RuntimeError(
                "CORS_ALLOWED_ORIGINS must be explicitly set when APP_ENV=production."
            )
        return origins

    return origins if origins else list(DEFAULT_DEV_CORS_ORIGINS)


def validate_startup_config() -> None:
    validate_auth_config()
    get_cors_allowed_origins()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_startup_config()
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    try:
        from bootstrap import start_large_catalog_bootstrap_background

        start_large_catalog_bootstrap_background()
    except Exception as exc:
        # Never block Uvicorn port bind / health check if background trigger fails.
        logger.error("large catalog background bootstrap trigger failed: %s", type(exc).__name__)
    yield


app = FastAPI(title="Galaxy AutoParts API", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(inventory_router)
app.include_router(billing_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    if os.getenv("APP_ENV", "development").strip().lower() == "production":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "galaxy-autoparts-api"}


def get_frontend_dist_dir() -> Path:
    explicit = os.getenv("FRONTEND_DIST_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    return (PROJECT_ROOT / "dist").resolve()


def _is_reserved_path(rel_path: str) -> bool:
    cleaned = rel_path.lstrip("/")
    if not cleaned:
        return False
    first = cleaned.split("/", 1)[0]
    return first in RESERVED_SPA_PREFIXES


def register_spa_routes(target_app: FastAPI, dist_dir: Path) -> bool:
    """Serve built Vite assets and SPA fallback when dist/index.html exists."""
    dist_root = dist_dir.resolve()
    index_file = dist_root / "index.html"
    if not index_file.is_file():
        return False

    @target_app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    def serve_spa(full_path: str):
        if _is_reserved_path(full_path):
            raise HTTPException(status_code=404, detail="Not Found")

        rel = full_path.lstrip("/")
        if rel:
            candidate = (dist_root / rel).resolve()
            if not candidate.is_relative_to(dist_root):
                raise HTTPException(status_code=404, detail="Not Found")
            if candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(index_file)

    return True


register_spa_routes(app, get_frontend_dist_dir())
