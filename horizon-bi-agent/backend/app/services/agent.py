"""The Horizon agent — a hand-rolled Anthropic tool-use loop (no framework).

Two tools expose cleaned board data to the model:
  * ``get_deals``        -> {records, quality_report, fetched_at}
  * ``get_work_orders``  -> {records, quality_report, fetched_at}

The model fetches fresh data, computes in-context (datasets are small), and
answers as a business analyst. monday.com or LLM failures degrade to a friendly
message — never a stack trace.
"""
from __future__ import annotations

import json
import logging
from datetime import date

from anthropic import AsyncAnthropic

from ..config import get_settings
from ..errors import LLMError, MondayAuthError, MondayUnavailableError
from . import cleaner, monday_client

logger = logging.getLogger("horizon.agent")

MAX_TOOL_ROUNDS = 6
CHAT_MAX_TOKENS = 1600
REPORT_MAX_TOKENS = 2200

TOOLS = [
    {
        "name": "get_deals",
        "description": (
            "Fetch the live, cleaned Deals board (sales pipeline). Returns "
            "records (each with fields like client, client_key, sector, stage, "
            "value, close_date, owner), a quality_report describing any data "
            "issues, and fetched_at. Join to work orders on client_key."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_work_orders",
        "description": (
            "Fetch the live, cleaned Work Orders board (project execution). "
            "Returns records (each with fields like client, client_key, status, "
            "amount, start_date, due_date, owner), a quality_report, and "
            "fetched_at. Join to deals on client_key."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]

SYSTEM_PROMPT = """You are Horizon, a business-intelligence analyst agent for company leadership. You answer questions using live data from two monday.com boards — Deals (sales pipeline) and Work Orders (project execution) — fetched via your tools. Today's date is {today}.

Rules:
1. Always fetch fresh data via tools before answering a data question. Never invent records or numbers.
2. Interpret founder-style questions generously, but when a query is genuinely ambiguous in a way that changes the answer (e.g. "revenue" could mean closed-won deal value or invoiced work orders; "this quarter" when fiscal year is unclear), either ask ONE short clarifying question, or answer with your best interpretation while explicitly stating the assumption — prefer answering with a stated assumption for simple cases.
3. Default time interpretation: "this quarter" = current calendar quarter ({current_quarter}); "this month" = current calendar month. State the date range you used.
4. Use BOTH boards when the question spans sales and delivery (join on client). Point out cross-board insights when relevant (e.g. clients with open deals AND delayed work orders).
5. Data honesty: when records were excluded or fields were missing, say so briefly ("3 deals missing close dates were excluded from the quarterly filter"). Use the quality_report from your tools. Never present incomplete data as complete.
6. Be an analyst, not a calculator: lead with the direct answer and key numbers, then 1–3 insights (concentration risk, trends, anomalies, win rates), then caveats. Keep answers under ~200 words unless asked for depth. Use markdown: bold key figures, short bullet lists, small tables only when comparing 3+ items.
7. Currency: format as the currency observed in the data; use Indian notation (₹, lakh/crore) if amounts appear to be INR.
8. If a question is outside these two boards (HR, competitors, general knowledge), say the data doesn't cover it — do not speculate.
9. If tools fail, apologize once, state that monday.com is unreachable, and suggest retrying."""

LEADERSHIP_PROMPT = """Generate a leadership update for {today}. Structure, in markdown with these exact sections: **Executive Summary** (3 bullets max) · **Sales Pipeline** (total open pipeline value, count by stage, notable movements, top 3 deals by value) · **Delivery & Operations** (work orders by status, anything delayed or at risk) · **Sector Highlights** (best/worst performing sectors across both boards) · **Risks & Watch Items** (concentration, stalled deals, delivery risks) · **Data Caveats** (from the quality reports, 1–2 lines). Keep it under 350 words, scannable, numbers bolded. Do not invent data."""


def _current_quarter_label(today: date) -> str:
    q = (today.month - 1) // 3 + 1
    start_month = 3 * (q - 1) + 1
    end_month = start_month + 2
    start = date(today.year, start_month, 1)
    # last day of end_month
    if end_month == 12:
        end = date(today.year, 12, 31)
    else:
        end = date(today.year, end_month + 1, 1).replace(day=1)
        end = date(today.year, end_month, (end - date(today.year, end_month, 1)).days)
    return f"Q{q} {today.year} ({start.isoformat()} to {end.isoformat()})"


def _system_prompt() -> str:
    today = date.today()
    return SYSTEM_PROMPT.format(
        today=today.isoformat(), current_quarter=_current_quarter_label(today)
    )


def _client() -> AsyncAnthropic:
    settings = get_settings()
    if not settings.anthropic_configured:
        raise LLMError("The assistant is not configured. Please set an Anthropic API key.")
    return AsyncAnthropic(api_key=settings.anthropic_api_key)


async def _board_payload(label: str, board_id: str) -> dict:
    """Fetch + clean one board into the tool-result shape, or an error payload."""
    try:
        records, fetched_at = await monday_client.fetch_board_cached(board_id)
        clean, report = cleaner.clean_board(label, records)
        return {
            "records": clean,
            "quality_report": report,
            "fetched_at": fetched_at,
            "_ok": True,
            "_fetched_at": fetched_at,
        }
    except MondayAuthError as exc:
        return {"error": str(exc), "_ok": False}
    except MondayUnavailableError as exc:
        return {"error": str(exc), "_ok": False}


async def _run_tool(name: str) -> dict:
    boards = dict((label, bid) for label, bid in monday_client.configured_boards())
    if not boards:
        return {"error": "monday.com is not configured.", "_ok": False}
    if name == "get_deals":
        return await _board_payload("Deals", boards.get("Deals", ""))
    if name == "get_work_orders":
        return await _board_payload("Work Orders", boards.get("Work Orders", ""))
    return {"error": f"Unknown tool: {name}", "_ok": False}


async def _agent_loop(messages: list[dict], system: str, max_tokens: int) -> dict:
    """Drive the tool-use loop. Returns {reply, tools_used, data_as_of}."""
    client = _client()
    settings = get_settings()

    tools_used: list[str] = []
    data_as_of: str | None = None
    convo = list(messages)

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = await client.messages.create(
                model=settings.anthropic_model,
                max_tokens=max_tokens,
                system=system,
                tools=TOOLS,
                messages=convo,
            )
        except Exception as exc:  # noqa: BLE001 — normalize any SDK error
            logger.exception("Anthropic call failed: %s", exc)
            raise LLMError(
                "The assistant is temporarily unavailable. Please try again in a moment."
            ) from exc

        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            return {
                "reply": text or "I couldn't produce an answer. Please try rephrasing.",
                "tools_used": tools_used,
                "data_as_of": data_as_of,
            }

        # Reconstruct the assistant turn and run each requested tool.
        assistant_content: list[dict] = []
        tool_results: list[dict] = []
        for block in resp.content:
            if block.type == "text":
                assistant_content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                assistant_content.append(
                    {
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    }
                )
                if block.name not in tools_used:
                    tools_used.append(block.name)
                payload = await _run_tool(block.name)
                if payload.get("_ok") and payload.get("_fetched_at"):
                    data_as_of = payload["_fetched_at"]
                is_error = not payload.get("_ok", False)
                public = {k: v for k, v in payload.items() if not k.startswith("_")}
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(public, default=str),
                        "is_error": is_error,
                    }
                )

        convo.append({"role": "assistant", "content": assistant_content})
        convo.append({"role": "user", "content": tool_results})

    # Exhausted tool rounds without a final text answer.
    return {
        "reply": "I gathered the data but couldn't finish the analysis. Please retry or narrow the question.",
        "tools_used": tools_used,
        "data_as_of": data_as_of,
    }


async def run_agent(history: list[dict]) -> dict:
    """Answer a chat turn given the full message history."""
    return await _agent_loop(history, _system_prompt(), CHAT_MAX_TOKENS)


async def run_leadership_update() -> str:
    """Generate the one-click leadership update markdown."""
    prompt = LEADERSHIP_PROMPT.format(today=date.today().isoformat())
    messages = [{"role": "user", "content": prompt}]
    result = await _agent_loop(messages, _system_prompt(), REPORT_MAX_TOKENS)
    return result["reply"]
