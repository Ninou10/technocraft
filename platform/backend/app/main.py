"""FastAPI application factory: middleware, routers, account seeding, first data load, built frontend."""
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .config import Settings, get_settings
from .db import SessionLocal, init_engine, sync_schema
from .models import PipelineRun, User
from .pipeline import engine_modules, start_background
from .routers import (admin, anomalies, auth, datasets, incidents, merchants, meta, overview, predictions, recommendations, rules,
                      transactions)
from .security import hash_password

log = logging.getLogger("platform")
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def seed_admin(settings: Settings) -> None:
    """Create the first admin account from the settings when no account exists."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(User)) == 0 and settings.admin_username and settings.admin_password:
            db.add(User(username=settings.admin_username, hashed_password=hash_password(settings.admin_password),
                        role="admin"))
            db.commit()
            log.info("admin account '%s' created", settings.admin_username)


def needs_first_load() -> bool:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(PipelineRun).where(PipelineRun.status == "success")) == 0


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application."""
    settings = settings or get_settings()
    engine = init_engine(settings.database_url)
    schema_changed = sync_schema(engine)
    seed_admin(settings)
    engine_modules()

    app = FastAPI(title="SATIM Payment Anomaly Intelligence", version="1.0.0",
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH"], allow_headers=["Authorization", "Content-Type",
                                                                            "X-Requested-With"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Content-Security-Policy"] = CSP
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    for r in (auth, meta, overview, merchants, anomalies, incidents, recommendations, rules, transactions, predictions,
              admin, datasets):
        app.include_router(r.router)

    dist = settings.frontend_dist
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            target = (dist / path).resolve()
            if path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")

    if settings.auto_ingest and (needs_first_load() or schema_changed) and (settings.raw_dir / "X_train_transactions.csv").exists():
        start_background("first-start" if not schema_changed else "engine-update")
    return app
