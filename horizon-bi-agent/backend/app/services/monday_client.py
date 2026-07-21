"""monday.com GraphQL client.

Responsibilities:
  * Fetch a board's items with cursor pagination (100/page) until exhausted.
  * Flatten each item's ``column_values`` into a dict keyed by snake_cased
    column title, preferring the rendered ``text`` and falling back to the
    parsed ``value`` JSON.
  * Discover columns dynamically and map their titles to canonical business
    roles (value, amount, close_date, sector, stage, client, status, ...) via
    fuzzy matching — column names are NEVER hardcoded.
  * Cache results in-process for ``CACHE_TTL_SECONDS`` (monday.com is the
    source of truth; the cache only smooths rate limits / cold starts).

Read-only: this module issues nothing but ``query`` operations.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from rapidfuzz import fuzz

from ..config import get_settings
from ..errors import MondayAuthError, MondayUnavailableError

logger = logging.getLogger("horizon.monday")

MONDAY_API_URL = "https://api.monday.com/v2"
API_VERSION = "2024-10"
PAGE_LIMIT = 100
REQUEST_TIMEOUT = 15.0
FUZZY_THRESHOLD = 85

BOARDS_QUERY = """
query ($boardId: [ID!], $cursor: String) {
  boards(ids: $boardId) {
    name
    columns { id title type }
    items_page(limit: 100, cursor: $cursor) {
      cursor
      items {
        id
        name
        column_values { id text value }
      }
    }
  }
}
"""

# Keyword rules, evaluated in this order (earlier roles win a shared column).
# Each rule: role -> (include keywords, exclude keywords). A column maps to the
# first role where some include keyword is a substring of the lowered title and
# no exclude keyword is. When several columns match a role, the shortest title
# wins (the most canonical, least-qualified one). Real boards have many
# near-duplicate money/status columns, so excludes are what keep us off the
# wrong one (e.g. "Amount Receivable" / "Billed Value (Incl of GST)").
ROLE_RULES: list[tuple[str, list[str], list[str]]] = [
    ("value", ["deal value", "deal size", "deal worth"], ["receivable", "collected"]),
    (
        "amount",
        ["amount in rupees", "amount", "order value", "invoice amount", "contract value"],
        ["receivable", "collected", "balance", "quantity", "to be billed", "incl of gst"],
    ),
    ("close_date", ["close date", "closing date", "won date"], ["tentative"]),
    ("start_date", ["start date", "kickoff", "commencement"], []),
    (
        "due_date",
        ["due date", "delivery date", "end date", "deadline", "completion date", "target date"],
        ["invoice", "collection", "po/loi", "po / loi"],
    ),
    ("stage", ["deal stage", "pipeline stage", "sales stage", "funnel stage", "stage"], []),
    (
        "status",
        ["execution status", "deal status", "order status", "project status",
         "delivery status", "status"],
        ["invoice", "billing", "collection", "document", "ar priority", "billed"],
    ),
    ("sector", ["sector", "industry", "vertical", "segment"], []),
    ("client", ["client", "customer", "account name", "company name", "account code"], []),
    ("owner", ["owner", "account manager", "sales rep", "kam", "bd personnel", "assignee"], []),
]

# Fuzzy fallback synonyms — used only for roles the keyword rules didn't fill,
# preserving dynamic mapping for boards whose titles the rules don't anticipate.
ROLE_SYNONYMS: dict[str, list[str]] = {
    "value": ["value", "deal value", "deal size", "worth", "contract value"],
    "amount": ["amount", "invoice amount", "order value", "cost"],
    "close_date": ["close date", "closing date", "expected close", "won date"],
    "start_date": ["start date", "kickoff", "commencement"],
    "due_date": ["due date", "deadline", "delivery date", "target date", "completion date"],
    "sector": ["sector", "industry", "vertical", "domain", "segment"],
    "stage": ["stage", "deal stage", "pipeline stage", "phase"],
    "status": ["status", "state", "order status", "progress"],
    "client": ["client", "company", "account", "customer", "organization", "client name"],
    "owner": ["owner", "assignee", "rep", "sales rep", "account manager"],
}

# ---------------------------------------------------------------------------
# TTL cache: board_id -> (fetched_monotonic, records, board_name, fetched_iso)
# ---------------------------------------------------------------------------
_cache: dict[str, tuple[float, list[dict[str, Any]], str, str]] = {}


def configured_boards() -> list[tuple[str, str]]:
    """Return [(label, board_id), ...] for boards that have an ID configured."""
    s = get_settings()
    if not s.monday_configured:
        return []
    return [
        ("Deals", s.monday_deals_board_id),
        ("Work Orders", s.monday_work_orders_board_id),
    ]


def _snake(title: str) -> str:
    s = re.sub(r"[^\w\s]", " ", title or "").strip().lower()
    s = re.sub(r"\s+", "_", s)
    return s or "column"


def map_columns_to_roles(columns: list[dict[str, Any]]) -> dict[str, str]:
    """Map snake_cased column title -> canonical role.

    Two passes: (1) keyword include/exclude rules in priority order, shortest
    matching title winning each role; (2) a rapidfuzz fallback (>= threshold) for
    any role the rules left unfilled. Column names are never hardcoded — matching
    is on keywords/synonyms — and unmatched columns are kept as extras and logged.
    """
    lower_by_snake: dict[str, str] = {}
    for col in columns:
        snake = _snake(col.get("title", ""))
        lower_by_snake.setdefault(snake, (col.get("title", "") or "").lower())

    assigned: dict[str, str] = {}  # snake_title -> role
    used: set[str] = set()

    # Pass 1 — keyword rules.
    for role, includes, excludes in ROLE_RULES:
        candidates = [
            snake
            for snake, low in lower_by_snake.items()
            if snake not in used
            and not any(x in low for x in excludes)
            and any(inc in low for inc in includes)
        ]
        if candidates:
            best = min(candidates, key=lambda s: len(lower_by_snake[s]))
            assigned[best] = role
            used.add(best)

    # Pass 2 — fuzzy fallback for still-unfilled roles.
    filled = set(assigned.values())
    for snake, low in lower_by_snake.items():
        if snake in used:
            continue
        best_role, best_score = None, 0.0
        for role, synonyms in ROLE_SYNONYMS.items():
            if role in filled:
                continue
            score = max(fuzz.ratio(low, syn) for syn in synonyms)
            if score > best_score:
                best_role, best_score = role, score
        if best_role and best_score >= FUZZY_THRESHOLD:
            assigned[snake] = best_role
            used.add(snake)
            filled.add(best_role)

    unmapped = [s for s in lower_by_snake if s not in used]
    if unmapped:
        logger.info("Unmapped columns kept as extras: %s", unmapped)
    return assigned  # snake_title -> role


def _extract_cell(cv: dict[str, Any]) -> Any | None:
    """Prefer the human-rendered text; fall back to parsed value JSON."""
    text = cv.get("text")
    if text is not None and str(text).strip() != "":
        return text

    raw = cv.get("value")
    if raw in (None, "", "null"):
        return None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw

    if isinstance(parsed, dict):
        for key in ("date", "label", "text", "name", "value"):
            if parsed.get(key):
                return parsed[key]
        return None
    if isinstance(parsed, str | int | float):
        return parsed
    return None


def _flatten_item(
    item: dict[str, Any],
    title_by_col_id: dict[str, str],
    role_by_snake: dict[str, str],
) -> dict[str, Any]:
    """Build a flat record: canonical role keys where mapped, snake titles otherwise."""
    record: dict[str, Any] = {"id": item.get("id"), "name": item.get("name")}
    for cv in item.get("column_values", []):
        col_id = cv.get("id")
        title = title_by_col_id.get(col_id, col_id or "column")
        snake = _snake(title)
        key = role_by_snake.get(snake, snake)
        record[key] = _extract_cell(cv)
    return record


async def _post_graphql(client: httpx.AsyncClient, variables: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    resp = await client.post(
        MONDAY_API_URL,
        json={"query": BOARDS_QUERY, "variables": variables},
        headers={
            "Authorization": settings.monday_api_token,
            "API-Version": API_VERSION,
            "Content-Type": "application/json",
        },
    )
    if resp.status_code == 401:
        raise MondayAuthError("monday.com token invalid")
    if resp.status_code >= 400:
        raise MondayUnavailableError("monday.com unreachable")

    payload = resp.json()
    if payload.get("errors"):
        messages = "; ".join(e.get("message", "") for e in payload["errors"])
        # An auth-style GraphQL error still means we cannot read data.
        if "authenticat" in messages.lower() or "unauthor" in messages.lower():
            raise MondayAuthError("monday.com token invalid")
        raise MondayUnavailableError("monday.com returned an error")
    return payload["data"]


async def fetch_board(board_id: str) -> tuple[list[dict[str, Any]], str]:
    """Fetch and flatten all items for a board. Returns (records, board_name)."""
    if not board_id:
        raise MondayUnavailableError("monday.com board is not configured")

    records: list[dict[str, Any]] = []
    board_name = "Board"
    title_by_col_id: dict[str, str] = {}
    role_by_snake: dict[str, str] = {}
    cursor: str | None = None
    first_page = True

    last_error: Exception | None = None
    for attempt in range(2):  # one retry with backoff
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                records = []
                cursor = None
                first_page = True
                while True:
                    data = await _post_graphql(
                        client, {"boardId": [board_id], "cursor": cursor}
                    )
                    boards = data.get("boards") or []
                    if not boards:
                        raise MondayUnavailableError("monday.com board not found")
                    board = boards[0]

                    if first_page:
                        board_name = board.get("name") or "Board"
                        columns = board.get("columns", [])
                        title_by_col_id = {c["id"]: c.get("title", c["id"]) for c in columns}
                        role_by_snake = map_columns_to_roles(columns)
                        first_page = False

                    page = board.get("items_page") or {}
                    for item in page.get("items", []):
                        records.append(
                            _flatten_item(item, title_by_col_id, role_by_snake)
                        )
                    cursor = page.get("cursor")
                    if not cursor:
                        break
            return records, board_name
        except MondayAuthError as exc:
            raise exc  # never retry auth failures
        except (httpx.HTTPError, MondayUnavailableError) as exc:
            last_error = exc
            if attempt == 0:
                await asyncio.sleep(1.0)  # simple backoff before the single retry
                continue
            break

    if isinstance(last_error, MondayUnavailableError):
        raise last_error
    raise MondayUnavailableError("monday.com unreachable")


async def fetch_board_cached(
    board_id: str, force_refresh: bool = False
) -> tuple[list[dict[str, Any]], str]:
    """TTL-cached wrapper. Returns (records, fetched_at_iso)."""
    ttl = get_settings().cache_ttl_seconds
    now = time.monotonic()
    cached = _cache.get(board_id)
    if cached and not force_refresh and (now - cached[0]) < ttl:
        return cached[1], cached[3]

    records, board_name = await fetch_board(board_id)
    fetched_iso = datetime.now(UTC).isoformat()
    _cache[board_id] = (now, records, board_name, fetched_iso)
    return records, fetched_iso


def clear_cache() -> None:
    _cache.clear()
