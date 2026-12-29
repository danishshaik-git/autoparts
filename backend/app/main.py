import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.auth import validate_auth_config
from app.routers.auth import router as auth_router
from app.routers.inventory import router as inventory_router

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
    yield


app = FastAPI(title="Galaxy AutoParts API", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(inventory_router)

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
