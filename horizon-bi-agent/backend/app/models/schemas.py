"""Pydantic v2 request/response models for every API surface.

Keeping these in one place makes the API contract explicit and lets FastAPI
render an accurate /docs page.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1)


class ChatMeta(BaseModel):
    tools_used: list[str] = Field(default_factory=list)
    data_as_of: Optional[str] = None


class ChatResponse(BaseModel):
    reply: str
    meta: ChatMeta


# ---------------------------------------------------------------------------
# Leadership update
# ---------------------------------------------------------------------------
class LeadershipUpdateResponse(BaseModel):
    markdown: str
    generated_at: str


# ---------------------------------------------------------------------------
# Status / health
# ---------------------------------------------------------------------------
class BoardStatus(BaseModel):
    name: str
    items: int
    last_fetched: Optional[str] = None


class QualitySummary(BaseModel):
    total_issues: int = 0


class StatusResponse(BaseModel):
    monday_connected: bool
    boards: list[BoardStatus] = Field(default_factory=list)
    quality_summary: QualitySummary = Field(default_factory=QualitySummary)


class HealthResponse(BaseModel):
    ok: bool = True


# ---------------------------------------------------------------------------
# Errors — uniform JSON envelope: {"error": {"code", "message"}}
# ---------------------------------------------------------------------------
ErrorCode = Literal[
    "MONDAY_AUTH",
    "MONDAY_DOWN",
    "LLM_ERROR",
    "TIMEOUT",
    "BAD_REQUEST",
    "INTERNAL",
]


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
