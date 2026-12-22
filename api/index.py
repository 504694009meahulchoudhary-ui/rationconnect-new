
"""Vercel ASGI adapter for the existing Ration Connect backend."""

import io
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "static"

# Make the existing project root importable.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server as legacy

# Vercel injects project environment variables into the function process.
legacy.DATABASE_URL = os.environ.get("DATABASE_URL", "")
legacy.JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "")
legacy.COOKIE_SECURE = (
    os.environ.get("COOKIE_SECURE", "true").lower() == "true"
)
legacy.JWT_LIFETIME = int(
    os.environ.get("JWT_ACCESS_TOKEN_MINUTES", "480")
)


class RequestBridge(legacy.Handler):
    """Adapt an ASGI request to the existing HTTP handler methods."""

    def __init__(self, request, body=b""):
        self.path = request.url.path
        if request.url.query:
            self.path += "?" + request.url.query

        self.command = request.method
        self.headers = request.headers
        self.client_address = (
            request.client.host if request.client else "127.0.0.1",
            0,
        )
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()

        self.status_code = 200
        self.response_headers = {}

    def send_response(self, code, message=None):
        self.status_code = code

    def send_header(self, keyword, value):
        self.response_headers[keyword] = value

    def end_headers(self):
        pass

    def log_message(self, *args):
        pass


def initialize_database(application):
    """Keep the web app available when deployment secrets need setup."""
    application.state.api_error = None
    if len(legacy.JWT_SECRET_KEY.encode("utf-8")) < 32:
        LOGGER.error("Vercel configuration is missing a valid JWT_SECRET_KEY.")
        application.state.api_error = (
            "Set JWT_SECRET_KEY to a unique value of at least 32 characters "
            "in Vercel Project Settings > Environment Variables."
        )
    elif not legacy.DATABASE_URL:
        LOGGER.error("Vercel configuration is missing DATABASE_URL.")
        application.state.api_error = (
            "Set DATABASE_URL to a reachable PostgreSQL database in Vercel "
            "Project Settings > Environment Variables."
        )
    else:
        try:
            legacy.init_db()
        except Exception as exc:
            LOGGER.exception("PostgreSQL initialization failed (%s)", type(exc).__name__)
            application.state.api_error = (
                "PostgreSQL could not be reached or initialized. Check the "
                "DATABASE_URL, database network access, and Vercel function logs."
            )


@asynccontextmanager
async def lifespan(application):
    await run_in_threadpool(initialize_database, application)
    yield


app = FastAPI(
    title="Ration Connect API",
    description="Fictional public distribution information prototype",
    version="1.0.0",
    lifespan=lifespan,
)


async def dispatch_legacy(request: Request):
    api_error = getattr(app.state, "api_error", None)
    if api_error:
        return JSONResponse(
            {"error": "The service is temporarily unavailable. Please try again later."},
            status_code=503,
        )

    body = await request.body()

    bridge = RequestBridge(request, body)

    try:
        if request.method == "GET":
            await run_in_threadpool(legacy.Handler.do_GET, bridge)
        elif request.method == "POST":
            await run_in_threadpool(legacy.Handler.do_POST, bridge)
        else:
            return JSONResponse({"error": "Method not allowed"}, status_code=405)
    except Exception as exc:
        LOGGER.exception("Ration Connect API request failed (%s)", type(exc).__name__)
        return JSONResponse(
            {"error": "The service is temporarily unavailable. Please try again later."},
            status_code=503,
        )

    return Response(
        content=bridge.wfile.getvalue(),
        status_code=bridge.status_code,
        headers=bridge.response_headers,
    )


@app.api_route(
    "/api",
    methods=["GET", "POST"],
)
async def api_root(request: Request):
    return await dispatch_legacy(request)


@app.api_route(
    "/api/{api_path:path}",
    methods=["GET", "POST"],
)
async def api_routes(request: Request, api_path: str):
    return await dispatch_legacy(request)


@app.get("/")
async def homepage():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
async def legacy_favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@app.get("/{path:path}")
async def frontend_routes(path: str):
    decoded_path = unquote(path)
    requested_file = (STATIC_DIR / decoded_path).resolve()

    # Prevent paths from escaping the static directory.
    if not requested_file.is_relative_to(STATIC_DIR.resolve()):
        return Response("Not found", status_code=404)

    if requested_file.is_file():
        return FileResponse(requested_file)

    # Support client-side frontend routes.
    if not Path(decoded_path).suffix:
        return FileResponse(STATIC_DIR / "index.html")

    return Response("Not found", status_code=404)

