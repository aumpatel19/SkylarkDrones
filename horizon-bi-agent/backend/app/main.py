"""FastAPI application entrypoint.

Wires CORS, uniform error handling, and mounts the route modules. All errors
leave this app as ``{"error": {"code", "message"}}`` — no stack traces ever
reach a client.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .errors import HorizonError
from .routes import chat, report, status

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("horizon")

settings = get_settings()

app = FastAPI(
    title="Horizon BI Agent",
    version="1.0.0",
    description="Conversational business-intelligence agent over live monday.com boards.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _error_json(code: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


@app.exception_handler(HorizonError)
async def horizon_error_handler(_: Request, exc: HorizonError) -> JSONResponse:
    logger.warning("HorizonError[%s]: %s", exc.code, exc.message)
    return _error_json(exc.code, exc.message, exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    logger.info("Validation error: %s", exc.errors())
    return _error_json(
        "BAD_REQUEST",
        "The request was malformed. Please check your input and try again.",
        400,
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    # Last line of defence: never leak an exception to the client.
    logger.exception("Unhandled error: %s", exc)
    return _error_json(
        "INTERNAL",
        "Something went wrong on our side. Please try again in a moment.",
        500,
    )


app.include_router(status.router, prefix="/api", tags=["status"])
app.include_router(chat.router, prefix="/api", tags=["chat"])
app.include_router(report.router, prefix="/api", tags=["report"])
