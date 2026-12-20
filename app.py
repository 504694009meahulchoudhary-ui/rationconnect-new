"""Explicit FastAPI entry point for Vercel."""

# Vercel was selecting the legacy server.py HTTP handler directly, which skips
# api/index.py's startup hook. Exporting the adapter at the project root makes
# the FastAPI runtime initialize the PostgreSQL schema before serving requests.
from api.index import app


