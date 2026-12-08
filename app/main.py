"""App factory, static files, error handlers, request logging, and the CLI entry point."""
from __future__ import annotations

import argparse
import logging
import sys
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import VERSION, config, db
from .api import ApiError, error_body, router
from .scheduler import Scheduler

log = logging.getLogger("gi")

# The front end loads only same-origin scripts, styles and data. Its code sets style attributes (setAttribute('style')),
# so style-src-attr allows inline style attributes and nothing else; <style> elements and inline scripts stay blocked.
SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
                                "style-src 'self'; style-src-attr 'unsafe-inline'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_CODES = {400: "bad_request", 404: "not_found", 405: "method_not_allowed", 422: "validation_error",
          429: "rate_limited", 500: "internal_error", 503: "unavailable"}


def create_app() -> FastAPI:
    cfg = config.get()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db()
        sched = None
        if not cfg.disable_scheduler:
            sched = Scheduler()
            sched.start()
        app.state.scheduler = sched
        if cfg.host not in config.LOOPBACK:
            log.warning("WARNING: bound to non-loopback host %s. This app has NO authentication; only expose it "
                        "behind your own access control (for Docker, publish the port to 127.0.0.1 only).", cfg.host)
        log.info("Global Intelligence Terminal %s on http://%s:%s", VERSION, cfg.host, cfg.port)
        try:
            yield
        finally:
            if sched:
                sched.stop()
            db.close_thread_connection()

    app = FastAPI(title="Global Intelligence Terminal", version=VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    allowed_hosts = {"127.0.0.1", "localhost", "[::1]", cfg.host.lower()}

    @app.middleware("http")
    async def host_check(request: Request, call_next):
        """Reject forged Host headers (DNS-rebinding defence for a local, unauthenticated app)."""
        raw = request.headers.get("host", "").strip().lower()
        host = raw[: raw.find("]") + 1] if raw.startswith("[") and "]" in raw else raw.split(":")[0]
        if host not in allowed_hosts and not (cfg.allow_non_loopback and cfg.host in ("0.0.0.0", "::") and host):
            return JSONResponse(error_body("bad_request", "invalid Host header"), status_code=400)
        return await call_next(request)

    @app.middleware("http")
    async def origin_check(request: Request, call_next):
        """Refuse cross-origin writes: a browser Origin that differs from the Host header (curl sends none)."""
        origin = request.headers.get("origin")
        if request.method in _WRITE_METHODS and origin is not None:
            if urlsplit(origin).netloc.lower() != request.headers.get("host", "").strip().lower():
                return JSONResponse(error_body("forbidden", "cross-origin request refused"), status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            print(f"{time.strftime('%H:%M:%S')} {request.method} {request.url.path} -> {status} "
                  f"{(time.perf_counter() - t0) * 1000:.0f}ms", flush=True)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return JSONResponse(error_body(exc.code, exc.message), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        parts = []
        for e in exc.errors()[:5]:
            loc = ".".join(str(p) for p in e.get("loc", []) if p not in ("body", "query", "path"))
            parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
        return JSONResponse(error_body("validation_error", "; ".join(parts) or "invalid request"), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        return JSONResponse(error_body(_CODES.get(exc.status_code, "http_error"), str(exc.detail)),
                            status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse(error_body("internal_error", "internal server error"), status_code=500,
                            headers=SECURITY_HEADERS)  # ServerErrorMiddleware sits outside the middleware above

    app.include_router(router)
    if cfg.web_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(cfg.web_dir), html=True), name="web")
    return app


def check() -> int:
    """Validate config and DB, print the result, return the exit code."""
    cfg = config.get()
    problems = list(cfg.problems)
    if cfg.host not in config.LOOPBACK:
        print(f"WARNING: GI_HOST={cfg.host} is not loopback and the app has no authentication.")
    print(f"config: host={cfg.host} port={cfg.port} data_dir={cfg.data_dir}")
    print(f"        refresh={cfg.refresh_minutes}min backfill={cfg.backfill_hours}h z={cfg.z_threshold} "
          f"cluster={cfg.cluster_threshold}")
    print(f"        optional keys present: anthropic={bool(cfg.anthropic_api_key)} fred={bool(cfg.fred_api_key)} "
          f"acled={bool(cfg.acled_email and cfg.acled_token)} reliefweb={bool(cfg.reliefweb_appname)}")
    if not (cfg.web_dir / "index.html").is_file():
        problems.append(f"{cfg.web_dir / 'index.html'} is missing")
    try:
        version = db.init_db()
        ok, msg = db.integrity_ok()
        print(f"database: {cfg.db_path} schema_version={version} integrity={msg}")
        if not ok:
            problems.append(f"database integrity check failed: {msg}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"database error: {exc}")
    if problems:
        print("CHECK FAILED")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("CHECK OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="app.main", description="Global Intelligence Terminal")
    ap.add_argument("--check", action="store_true", help="validate config and database, then exit")
    ap.add_argument("--port", type=int, help="override the port (default 8104)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # every fetch is already in fetch_log
    cfg = config.get()
    if args.port:
        from dataclasses import replace
        config.set_config(replace(cfg, port=args.port))
        cfg = config.get()
        if not (1 <= cfg.port <= 65535):
            print(f"invalid port {cfg.port}")
            return 1
    if args.check:
        return check()
    if cfg.problems:
        print("Configuration problems:")
        for p in cfg.problems:
            print(f"  - {p}")
        return 1
    import uvicorn
    uvicorn.run(create_app(), host=cfg.host, port=cfg.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
