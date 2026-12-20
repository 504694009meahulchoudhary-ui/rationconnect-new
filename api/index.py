
"""Vercel ASGI adapter for the existing Ration Connect backend."""

import io
import os
import sys
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, Response

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / "static"

# Make the existing project root importable.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server as legacy

# Load local environment variables when running outside Vercel.
legacy.load_env_file()

# Refresh configuration after loading environment variables.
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


app = FastAPI(
    title="Ration Connect API",
    description="Fictional public distribution information prototype",
    version="1.0.0",
)


@app.on_event("startup")
def initialize_database():
    if len(legacy.JWT_SECRET_KEY.encode("utf-8")) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must contain at least 32 characters."
        )

    if not legacy.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured.")

    legacy.init_db()


async def dispatch_legacy(request: Request):
    body = await request.body()

    bridge = RequestBridge(request, body)

    if request.method == "GET":
        await run_in_threadpool(legacy.Handler.do_GET, bridge)
    elif request.method == "POST":
        await run_in_threadpool(legacy.Handler.do_POST, bridge)
    else:
        return Response(
            content='{"error":"Method not allowed"}',
            status_code=405,
            media_type="application/json",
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
