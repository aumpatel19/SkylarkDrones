"""Status + health endpoints.

``/api/health`` is a trivial liveness probe for Render. ``/api/status`` powers
the frontend TelemetryBar and must NEVER crash — if monday.com is down it
reports ``monday_connected: false`` rather than erroring.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter

from ..models.schemas import (
    BoardStatus,
    HealthResponse,
    QualitySummary,
    StatusResponse,
)

logger = logging.getLogger("horizon.status")

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(ok=True)


@router.get("/status", response_model=StatusResponse)
async def status() -> StatusResponse:
    # Imported lazily so a missing dependency can never break liveness.
    from ..services import cleaner, monday_client

    boards: list[BoardStatus] = []
    total_issues = 0
    connected = True

    board_specs = monday_client.configured_boards()
    if not board_specs:
        return StatusResponse(monday_connected=False)

    for label, board_id in board_specs:
        try:
            raw, fetched_at = await monday_client.fetch_board_cached(board_id)
            clean, report = cleaner.clean_board(label, raw)
            total_issues += cleaner.count_issues(report)
            boards.append(
                BoardStatus(
                    name=report.get("board", label),
                    items=len(clean),
                    last_fetched=fetched_at,
                )
            )
        except Exception as exc:  # noqa: BLE001 — status must degrade, not crash
            logger.warning("Status fetch failed for %s: %s", label, exc)
            connected = False
            boards.append(BoardStatus(name=label, items=0, last_fetched=None))

    return StatusResponse(
        monday_connected=connected,
        boards=boards,
        quality_summary=QualitySummary(total_issues=total_issues),
    )
