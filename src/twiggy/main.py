"""Application entry point. One ASGI app serving: REST /api, MCP /mcp, SSE streams and the Genie web UI."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text

from .api.routes import router
from .config import ROOT, get_settings
from .db import init_engine, session_scope
from .errors import DomainError
from .mcp_server import BearerAuthMiddleware, build_mcp
from .models import Restaurant
from .seed import create_schema, seed_catalogue, seed_demo_users
from .services import simulator

log = logging.getLogger("twiggy")


def configure_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, get_settings().log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def create_app(*, run_simulator: bool | None = None):
    settings = get_settings()
    configure_logging()
    mcp = build_mcp()
    mcp_app = mcp.streamable_http_app()  # must exist before session_manager.run()
    run_sim = settings.sim_enabled if run_simulator is None else run_simulator

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        init_engine()
        create_schema()
        seeded = seed_catalogue()
        if settings.seed_demo_users:
            seed_demo_users()
        log.info("startup: db ready (seeded=%s) llm=%s", seeded, "on" if settings.llm_enabled else "rule-engine")
        task = asyncio.create_task(simulator.run_forever()) if run_sim else None
        async with mcp.session_manager.run():
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    api = FastAPI(
        title="Twiggy Commerce API + Genie", version="1.0.0", lifespan=lifespan,
        description="REST commerce API, Streamable-HTTP MCP server at /mcp, and the Genie agent.",
    )
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    api.add_middleware(
        CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"], allow_credentials=False,
        expose_headers=["X-Request-ID"],
    )

    @api.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        if not request.url.path.startswith(("/api/events", "/healthz")):
            log.info("%s %s -> %s %.0fms rid=%s", request.method, request.url.path, response.status_code,
                     (time.perf_counter() - started) * 1000, rid)
        return response

    @api.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError):
        return JSONResponse({"error": exc.to_dict()}, status_code=exc.status,
                            headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None)

    @api.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors())
        return JSONResponse({"error": {"code": "INVALID_ARGUMENTS", "message": msg}}, status_code=422)

    @api.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse({"error": {"code": "INTERNAL", "message": "Internal server error"}}, status_code=500)

    @api.get("/healthz", tags=["ops"])
    def healthz():
        return {"status": "ok"}

    @api.get("/readyz", tags=["ops"])
    def readyz():
        try:
            with session_scope() as s:
                s.execute(text("select 1"))
                n = s.scalar(select(func.count()).select_from(Restaurant))
        except Exception as e:  # pragma: no cover
            return JSONResponse({"status": "not_ready", "error": str(e)}, status_code=503)
        return {"status": "ready" if n else "empty_catalogue", "restaurants": n}

    api.include_router(router)
    from .api.chat import router as chat_router

    api.include_router(chat_router)
    web_dir = ROOT / "web"
    if web_dir.exists():
        api.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    # CORS outside auth: a browser's permission request (preflight) never carries the token.
    protected_mcp = CORSMiddleware(
        BearerAuthMiddleware(mcp_app), allow_origins=origins, allow_methods=["*"], allow_headers=["*"],
        allow_credentials=False, expose_headers=["WWW-Authenticate"],
    )

    async def gateway(scope, receive, send):
        """Route /mcp to the (authenticated) MCP app, everything else to FastAPI."""
        if scope["type"] == "http" and (scope["path"] == "/mcp" or scope["path"].startswith("/mcp/")):
            return await protected_mcp(scope, receive, send)
        return await api(scope, receive, send)

    gateway.api = api  # type: ignore[attr-defined]  (handy for tests / OpenAPI)
    return gateway




def factory():
    return create_app()


