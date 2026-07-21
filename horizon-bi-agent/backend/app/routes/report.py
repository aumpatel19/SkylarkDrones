"""POST /api/leadership-update — one-click exec summary from live data."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter

from ..errors import TimeoutErrorHorizon
from ..models.schemas import LeadershipUpdateResponse

router = APIRouter()

REPORT_TIMEOUT_SECONDS = 90


@router.post("/leadership-update", response_model=LeadershipUpdateResponse)
async def leadership_update() -> LeadershipUpdateResponse:
    from ..services import agent

    try:
        markdown = await asyncio.wait_for(
            agent.run_leadership_update(), timeout=REPORT_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError as exc:
        raise TimeoutErrorHorizon(
            "Generating the leadership update took too long. Please retry."
        ) from exc

    return LeadershipUpdateResponse(
        markdown=markdown,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
