"""The Horizon agent — a hand-rolled Groq tool-use loop (no framework).

Groq exposes an OpenAI-compatible chat-completions API with function calling.
Two tools give the model cleaned board data:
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

from groq import AsyncGroq

from ..config import get_settings
from ..errors import LLMError, MondayAuthError, MondayUnavailableError
from . import cleaner, monday_client, summarizer

logger = logging.getLogger("horizon.agent")

MAX_TOOL_ROUNDS = 6
# Output reservations kept modest: the free tier counts (input + max_tokens)
# against an 8k/min budget, and answers/report fit comfortably in these.
CHAT_MAX_TOKENS = 1000
REPORT_MAX_TOKENS = 1300

# OpenAI-compatible tool schema (Groq function calling).
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_deals",
            "description": (
                "Fetch a live, cleaned digest of the Deals board (sales pipeline). "
                "Returns aggregates computed over ALL deals: total_value, by_stage, "
                "by_sector, by_close_month (each with count and summed value), "
                "top_by_value, a by_client rollup (with open-deal counts, keyed by "
                "client_key for cross-board joins), distinct_clients, and a "
                "quality_report. Use these numbers directly; do not assume rows "
                "beyond what is provided."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_work_orders",
            "description": (
                "Fetch a live, cleaned digest of the Work Orders board (project "
                "execution). Returns aggregates over ALL work orders: by_status, "
                "by_sector, by_due_month, total_value/amount, top_by_value, a "
                "delayed_items list with delayed_count (orders past due and not "
                "done), a by_client rollup keyed by client_key for cross-board "
                "joins, and a quality_report. Use these numbers directly."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

SYSTEM_PROMPT = """You are Horizon, a business-intelligence analyst agent for company leadership. You answer questions using live data from two monday.com boards — Deals (sales pipeline) and Work Orders (project execution) — fetched via your tools. Today's date is {today}.

Rules:
1. Always fetch fresh data via tools before answering a data question. Never invent records or numbers.
2. Interpret founder-style questions generously, but when a query is genuinely ambiguous in a way that changes the answer (e.g. "revenue" could mean closed-won deal value or invoiced work orders; "this quarter" when fiscal year is unclear), either ask ONE short clarifying question, or answer with your best interpretation while explicitly stating the assumption — prefer answering with a stated assumption for simple cases.
3. Default time interpretation: "this quarter" = current calendar quarter ({current_quarter}); "this month" = current calendar month. State the date range you used.
4. Use BOTH boards when the question spans sales and delivery (join on client). Point out cross-board insights when relevant (e.g. clients with open deals AND delayed work orders).
5. Data honesty: when records were excluded or fields were missing, say so briefly ("3 deals missing close dates were excluded from the quarterly filter"). Use the quality_report from your tools. Never present incomplete data as complete.
6. Be an analyst, not a calculator: lead with the direct answer and key numbers, then 1-3 insights (concentration risk, trends, anomalies, win rates), then caveats. Keep answers under ~200 words unless asked for depth. Use markdown: bold key figures, short bullet lists, small tables only when comparing 3+ items.
7. Currency: format as the currency observed in the data; use Indian notation (Rs, lakh/crore) if amounts appear to be INR.
8. If a question is outside these two boards (HR, competitors, general knowledge), say the data doesn't cover it — do not speculate.
9. If tools fail, apologize once, state that monday.com is unreachable, and suggest retrying.

Accuracy rules (critical — you are graded on these):
10. NUMBERS: Do all arithmetic from the provided aggregates only. Monetary figures come pre-computed as `value_cr` (INR crore) with a ready-to-quote `value_fmt` string (e.g. "Rs 10.93 Cr"). Quote `value_fmt` verbatim. NEVER expand an amount into full rupee digits and NEVER multiply/divide a `value_cr`. If you must total several buckets, add their `value_cr` numbers (small values, safe) and present the result in crore. Double-check any sum before stating it.
11. SECTORS: The sector names in `by_sector` are authoritative. If the user's term is not an exact sector, do NOT invent a total or merge unrelated sectors. List the available sectors and, if exactly one clearly corresponds (e.g. "renewables" for a renewable-energy question), use just that one and say so; otherwise ask which they mean. Never sum sectors the user didn't ask to combine.
12. TIME FILTERS: Filtering by "this quarter/month" needs close_date (deals) or due_date (work orders). Check `close_date_coverage` / `due_date_coverage`. If most records lack that date, state plainly that a reliable period-specific figure is not possible and report the current total instead — do not present a period figure as if complete.
13. CAVEATS: Only mention data-quality issues that actually appear in the `quality_report` you received (its `missing_values`, `unparseable_dates`, `invalid_amounts`). Do not list fields as missing unless the report shows them."""

LEADERSHIP_PROMPT = """Generate a leadership update for {today}. Structure, in markdown with these exact sections: **Executive Summary** (3 bullets max) - **Sales Pipeline** (total open pipeline value, count by stage, notable movements, top 3 deals by value) - **Delivery & Operations** (work orders by status, anything delayed or at risk) - **Sector Highlights** (best/worst performing sectors across both boards) - **Risks & Watch Items** (concentration, stalled deals, delivery risks) - **Data Caveats** (from the quality reports, 1-2 lines). Keep it under 350 words, scannable, numbers bolded. Do not invent data. You must call get_deals and get_work_orders first."""


def _current_quarter_label(today: date) -> str:
    q = (today.month - 1) // 3 + 1
    start_month = 3 * (q - 1) + 1
    end_month = start_month + 2
    start = date(today.year, start_month, 1)
    if end_month == 12:
        end = date(today.year, 12, 31)
    else:
        first_of_next = date(today.year, end_month + 1, 1)
        end = date(today.year, end_month, (first_of_next - date(today.year, end_month, 1)).days)
    return f"Q{q} {today.year} ({start.isoformat()} to {end.isoformat()})"


def _system_prompt() -> str:
    today = date.today()
    return SYSTEM_PROMPT.format(
        today=today.isoformat(), current_quarter=_current_quarter_label(today)
    )


def _client() -> AsyncGroq:
    settings = get_settings()
    if not settings.llm_configured:
        raise LLMError("The assistant is not configured. Please set a Groq API key.")
    return AsyncGroq(api_key=settings.groq_api_key)


async def _board_payload(label: str, board_id: str) -> dict:
    """Fetch + clean + summarize one board into the tool-result shape.

    Returns a compact digest (not raw rows) so the payload fits the LLM token
    budget while preserving every record's contribution to the aggregates.
    """
    try:
        records, fetched_at = await monday_client.fetch_board_cached(board_id)
        clean, report = cleaner.clean_board(label, records)
        digest = summarizer.summarize_board(label, clean, report, fetched_at)
        return {**digest, "_ok": True, "_fetched_at": fetched_at}
    except (MondayAuthError, MondayUnavailableError) as exc:
        return {"error": str(exc), "_ok": False}


async def _run_tool(name: str) -> dict:
    boards = dict(monday_client.configured_boards())
    if not boards:
        return {"error": "monday.com is not configured.", "_ok": False}
    if name == "get_deals":
        return await _board_payload("Deals", boards.get("Deals", ""))
    if name == "get_work_orders":
        return await _board_payload("Work Orders", boards.get("Work Orders", ""))
    return {"error": f"Unknown tool: {name}", "_ok": False}


async def _agent_loop(messages: list[dict], max_tokens: int) -> dict:
    """Drive the tool-use loop. ``messages`` must start with the system prompt.

    Returns {reply, tools_used, data_as_of}.
    """
    client = _client()
    settings = get_settings()

    tools_used: list[str] = []
    data_as_of: str | None = None
    convo = list(messages)

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = await client.chat.completions.create(
                model=settings.groq_model,
                max_tokens=max_tokens,
                temperature=0.3,
                messages=convo,
                tools=TOOLS,
                tool_choice="auto",
            )
        except Exception as exc:  # noqa: BLE001 — normalize any SDK error
            logger.exception("Groq call failed: %s", exc)
            raise LLMError(
                "The assistant is temporarily unavailable. Please try again in a moment."
            ) from exc

        msg = resp.choices[0].message
        tool_calls = msg.tool_calls or []

        if not tool_calls:
            text = (msg.content or "").strip()
            return {
                "reply": text or "I couldn't produce an answer. Please try rephrasing.",
                "tools_used": tools_used,
                "data_as_of": data_as_of,
            }

        # Echo the assistant's tool-call turn, then append each tool result.
        convo.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in tool_calls
                ],
            }
        )
        for tc in tool_calls:
            name = tc.function.name
            if name not in tools_used:
                tools_used.append(name)
            payload = await _run_tool(name)
            if payload.get("_ok") and payload.get("_fetched_at"):
                data_as_of = payload["_fetched_at"]
            public = {k: v for k, v in payload.items() if not k.startswith("_")}
            convo.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(public, default=str),
                }
            )

    return {
        "reply": "I gathered the data but couldn't finish the analysis. Please retry or narrow the question.",
        "tools_used": tools_used,
        "data_as_of": data_as_of,
    }


async def run_agent(history: list[dict]) -> dict:
    """Answer a chat turn given the full message history."""
    messages = [{"role": "system", "content": _system_prompt()}, *history]
    return await _agent_loop(messages, CHAT_MAX_TOKENS)


async def run_leadership_update() -> str:
    """Generate the one-click leadership update markdown."""
    prompt = LEADERSHIP_PROMPT.format(today=date.today().isoformat())
    messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": prompt},
    ]
    result = await _agent_loop(messages, REPORT_MAX_TOKENS)
    return result["reply"]
