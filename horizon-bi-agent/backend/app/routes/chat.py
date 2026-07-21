"""POST /api/chat — run the Horizon agent over the supplied message history."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter

from ..errors import TimeoutErrorHorizon
from ..models.schemas import ChatMeta, ChatRequest, ChatResponse

router = APIRouter()

CHAT_TIMEOUT_SECONDS = 55  # stay under Vercel's 60s function cap


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    from ..services import agent

    history = [{"role": m.role, "content": m.content} for m in req.messages]
    try:
        result = await asyncio.wait_for(
            agent.run_agent(history), timeout=CHAT_TIMEOUT_SECONDS
        )
    except TimeoutError as exc:
        raise TimeoutErrorHorizon(
            "That took too long to answer. Please try a simpler question or retry."
        ) from exc

    return ChatResponse(
        reply=result["reply"],
        meta=ChatMeta(
            tools_used=result.get("tools_used", []),
            data_as_of=result.get("data_as_of"),
        ),
    )
