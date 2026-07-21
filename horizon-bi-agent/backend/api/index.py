"""Vercel Python serverless entrypoint.

Vercel's @vercel/python runtime serves the ASGI ``app`` exported here. All
routes are rewritten to this function (see vercel.json), and FastAPI does its
own internal routing on the original path (``/api/health`` etc.).

The same ``app`` runs unchanged under uvicorn locally and on Render.
"""
from app.main import app  # noqa: F401  (re-exported for the Vercel runtime)
