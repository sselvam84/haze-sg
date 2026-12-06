"""Vercel Python entrypoint — exposes the FastAPI app as a serverless function."""
from backend.api.main import app  # noqa: F401
