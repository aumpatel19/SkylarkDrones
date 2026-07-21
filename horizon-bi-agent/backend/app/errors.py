"""Typed application errors mapped to the public error contract.

Every error surfaced to a client is one of these, carrying a stable ``code``
(matching ``schemas.ErrorCode``) and a user-safe ``message`` — never a raw
stack trace or upstream payload.
"""
from __future__ import annotations


class HorizonError(Exception):
    """Base class for all user-facing application errors."""

    code: str = "INTERNAL"
    status_code: int = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class MondayUnavailableError(HorizonError):
    """monday.com could not be reached or returned an error."""

    code = "MONDAY_DOWN"
    status_code = 503


class MondayAuthError(MondayUnavailableError):
    """monday.com rejected the API token (401)."""

    code = "MONDAY_AUTH"
    status_code = 502


class LLMError(HorizonError):
    """The Anthropic API failed or returned an unusable response."""

    code = "LLM_ERROR"
    status_code = 502


class TimeoutErrorHorizon(HorizonError):
    code = "TIMEOUT"
    status_code = 504


class BadRequestError(HorizonError):
    code = "BAD_REQUEST"
    status_code = 400
