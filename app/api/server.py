"""
FastAPI Application Factory
============================
Location: app/api/server.py

Creates and configures the FastAPI application.

Usage (production):
    uvicorn app.api.server:app --host 0.0.0.0 --port 8000

Usage (development):
    python run_api.py
"""
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.logger import get_logger
from app.api.routes      import router
from app.api.auth_routes import router as auth_router

logger = get_logger(__name__)


def _bootstrap_default_admin() -> None:
    """
    Create the default admin account on first startup if the users table is empty.

    Credentials are set via DEFAULT_ADMIN_USER / DEFAULT_ADMIN_PASS in .env.
    A prominent warning is logged so operators remember to change the password.
    """
    from app.core.database import db
    from app.core.auth     import hash_password

    if db.count_users() > 0:
        return

    user_id = str(uuid.uuid4())
    ok = db.create_user(
        user_id,
        settings.DEFAULT_ADMIN_USER,
        "",
        hash_password(settings.DEFAULT_ADMIN_PASS),
        "admin",
    )
    if ok:
        logger.warning(
            f"[AUTH] Default admin created: username='{settings.DEFAULT_ADMIN_USER}' "
            f"password='{settings.DEFAULT_ADMIN_PASS}' -- CHANGE THIS IN PRODUCTION via "
            f"PATCH /auth/users/<id>/role or by setting DEFAULT_ADMIN_PASS in .env"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _bootstrap_default_admin()
    yield


def create_app() -> FastAPI:
    _app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        # Hide docs in production
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
        openapi_url="/openapi.json" if settings.DEBUG else None,
    )

    # CORS
    allowed = [
        o.strip()
        for o in settings.ALLOWED_ORIGINS.split(",")
        if o.strip()
    ]
    if not allowed:
        allowed = ["http://localhost:8000"]

    _app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    _app.include_router(router)
    _app.include_router(auth_router, prefix="/auth")
    return _app


app = create_app()
