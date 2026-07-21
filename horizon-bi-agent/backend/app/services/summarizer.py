"""Compact board digests for the LLM.

The boards are larger than the PRD's "datasets are small" assumption (hundreds
of rows), and Groq's free tier rejects any single request over 12k tokens. So
instead of dumping raw rows we compute a rich-but-compact **digest** per board:
aggregate breakdowns (by stage / status / sector / month), top items by value,
delayed work orders, and a per-client rollup for cross-board joins. This fits
easily in budget while preserving the numbers an analyst actually reasons over.

Nothing is dropped silently — totals and the quality report reflect every
record; only the *representation* is compacted.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

# Caps chosen to keep each board's digest small: number-dense JSON tokenizes
# heavily and the free tier allows only 8k tokens/min, so both digests plus the
# system prompt and the model's output must all fit in one request.
TOP_N = 6
CLIENT_ROLLUP_CAP = 12
DELAYED_CAP = 15
NORMALIZED_CAP = 12

# Stage/status tokens that indicate a deal/order is no longer "open".
_CLOSED_HINTS = ("won", "lost", "dead", "closed", "done", "complete", "delivered", "cancel")
_DONE_HINTS = ("done", "complete", "delivered", "closed", "fulfil")
_WON_HINTS = ("won",)
_LOST_HINTS = ("lost", "dead", "dropped", "cancel")

CRORE = 1e7  # 1 crore = 10,000,000 (INR grouping)
LAKH = 1e5


def _cr(n: float) -> float:
    """Express a rupee amount in crore, 2 dp — compact and hard for the LLM to
    mis-group when it formats Indian currency."""
    return round(n / CRORE, 2)


def _fmt_inr(n: float) -> str:
    """Ready-to-quote INR string so the model never formats digits itself."""
    if abs(n) >= CRORE:
        return f"Rs {n / CRORE:.2f} Cr"
    if abs(n) >= LAKH:
        return f"Rs {n / LAKH:.2f} L"
    return f"Rs {n:,.0f}"


def _money_field(records: list[dict[str, Any]]) -> str | None:
    for field in ("value", "amount"):
        if any(isinstance(r.get(field), int | float) for r in records):
            return field
    return None


def _bucket_sum(
    records: list[dict[str, Any]], key: str, money: str | None, fmt: bool = False
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "sum": 0.0})
    for r in records:
        k = r.get(key)
        if k in (None, ""):
            k = "(unspecified)"
        out[str(k)]["count"] += 1
        if money and isinstance(r.get(money), int | float):
            out[str(k)]["sum"] += float(r[money])
    result: dict[str, dict[str, Any]] = {}
    for k, v in out.items():
        entry: dict[str, Any] = {"count": int(v["count"]), "value_cr": _cr(v["sum"])}
        if fmt:
            entry["value_fmt"] = _fmt_inr(v["sum"])
        result[k] = entry
    return result


def _month_bucket(
    records: list[dict[str, Any]], date_field: str, money: str | None
) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "sum": 0.0})
    for r in records:
        d = r.get(date_field)
        if not d or not isinstance(d, str) or len(d) < 7:
            continue
        month = d[:7]  # YYYY-MM
        out[month]["count"] += 1
        if money and isinstance(r.get(money), int | float):
            out[month]["sum"] += float(r[money])
    return {
        k: {"count": int(v["count"]), "value_cr": _cr(v["sum"])}
        for k, v in sorted(out.items())
    }


def _win_by_sector(records: list[dict[str, Any]], stage_field: str | None) -> dict[str, Any]:
    """Server-computed win rate per sector (won / (won+lost)).

    Computed here, not left to the LLM, so the percentages are exact. "Won" and
    "Lost/Dead" are detected from the status/stage signal.
    """
    agg: dict[str, dict[str, int]] = defaultdict(lambda: {"won": 0, "lost": 0})
    total_won = total_lost = 0
    for r in records:
        sig = str(r.get("status") or (r.get(stage_field) if stage_field else "") or "").lower()
        sec = r.get("sector") or "(unspecified)"
        if any(h in sig for h in _WON_HINTS):
            agg[str(sec)]["won"] += 1
            total_won += 1
        elif any(h in sig for h in _LOST_HINTS):
            agg[str(sec)]["lost"] += 1
            total_lost += 1
    out: dict[str, Any] = {}
    for sec, v in agg.items():
        decided = v["won"] + v["lost"]
        if decided:
            out[sec] = {
                "won": v["won"],
                "lost": v["lost"],
                "win_rate_pct": round(100 * v["won"] / decided, 1),
            }
    decided_total = total_won + total_lost
    if decided_total:
        out["_overall"] = {
            "won": total_won,
            "lost": total_lost,
            "win_rate_pct": round(100 * total_won / decided_total, 1),
        }
    return out


def _is_closed(stage: Any) -> bool:
    return isinstance(stage, str) and any(h in stage.lower() for h in _CLOSED_HINTS)


def _is_done(status: Any) -> bool:
    return isinstance(status, str) and any(h in status.lower() for h in _DONE_HINTS)


def _trim_quality(report: dict[str, Any]) -> dict[str, Any]:
    issues = dict(report.get("issues", {}))
    nv = issues.get("normalized_values", {})
    if len(nv) > NORMALIZED_CAP:
        issues = {**issues, "normalized_values": dict(list(nv.items())[:NORMALIZED_CAP])}
    return {**report, "issues": issues}


def summarize_board(
    label: str, records: list[dict[str, Any]], report: dict[str, Any], fetched_at: str
) -> dict[str, Any]:
    """Build a compact, analytically rich digest for one board."""
    money = _money_field(records)
    has_stage = any("stage" in r for r in records)
    has_status = any("status" in r for r in records)
    stage_field = "stage" if has_stage else ("status" if has_status else None)

    digest: dict[str, Any] = {
        "board": label,
        "fetched_at": fetched_at,
        "total_records": len(records),
        "money_field": money,
        "currency": "INR",
        "note": "All *value_cr* / *_cr fields are amounts in INR crore (1 crore = 10,000,000). Quote them as e.g. 'Rs 81.29 crore'.",
        "quality_report": _trim_quality(report),
    }

    if money:
        total = sum(float(r[money]) for r in records if isinstance(r.get(money), int | float))
        digest["total_value_cr"] = _cr(total)
        digest["total_value_fmt"] = _fmt_inr(total)

    if has_stage:
        digest["by_stage"] = _bucket_sum(records, "stage", money)
    if has_status:
        digest["by_status"] = _bucket_sum(records, "status", money)
    if any("sector" in r for r in records):
        digest["by_sector"] = _bucket_sum(records, "sector", money, fmt=True)
        digest["win_by_sector"] = _win_by_sector(records, stage_field)

    # Month buckets only for the current year keep the digest small; low date
    # coverage (below) is what makes period filtering unreliable anyway.
    n = len(records)
    this_year = str(date.today().year)
    if any("close_date" in r for r in records):
        dated = sum(1 for r in records if isinstance(r.get("close_date"), str))
        digest["close_date_coverage"] = f"{dated}/{n} deals have a close date"
        digest["by_close_month_this_year"] = {
            m: v
            for m, v in _month_bucket(records, "close_date", money).items()
            if m.startswith(this_year)
        }
    if any("due_date" in r for r in records):
        dated = sum(1 for r in records if isinstance(r.get("due_date"), str))
        digest["due_date_coverage"] = f"{dated}/{n} work orders have a due date"
        digest["by_due_month_this_year"] = {
            m: v
            for m, v in _month_bucket(records, "due_date", money).items()
            if m.startswith(this_year)
        }

    # Top items by monetary value.
    if money:
        ranked = sorted(
            (r for r in records if isinstance(r.get(money), int | float)),
            key=lambda r: float(r[money]),
            reverse=True,
        )[:TOP_N]
        digest["top_by_value"] = [
            {
                "client": r.get("client") or r.get("name"),
                "sector": r.get("sector"),
                stage_field or "stage": r.get(stage_field) if stage_field else None,
                "value_fmt": _fmt_inr(float(r[money])),
                "close_date": r.get("close_date"),
                "due_date": r.get("due_date"),
            }
            for r in ranked
        ]

    # Delayed work orders: past due and not marked done.
    if any("due_date" in r for r in records) and has_status:
        today = date.today().isoformat()
        delayed = [
            {
                "client": r.get("client") or r.get("name"),
                "status": r.get("status"),
                "due_date": r.get("due_date"),
                "sector": r.get("sector"),
            }
            for r in records
            if isinstance(r.get("due_date"), str)
            and r["due_date"] < today
            and not _is_done(r.get("status"))
        ]
        digest["delayed_count"] = len(delayed)
        digest["delayed_items"] = delayed[:DELAYED_CAP]

    # Per-client rollup (for cross-board joins), capped by monetary weight.
    rollup: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"client": None, "count": 0, "sum": 0.0, "open": 0}
    )
    for r in records:
        ck = r.get("client_key")
        if not ck:
            continue
        row = rollup[ck]
        row["client"] = r.get("client")
        row["count"] += 1
        if money and isinstance(r.get(money), int | float):
            row["sum"] += float(r[money])
        st = r.get(stage_field) if stage_field else None
        if not _is_closed(st):
            row["open"] += 1
    ranked_clients = sorted(rollup.items(), key=lambda kv: kv[1]["sum"], reverse=True)[
        :CLIENT_ROLLUP_CAP
    ]
    digest["by_client"] = {
        ck: {
            "client": v["client"],
            "count": v["count"],
            "value_fmt": _fmt_inr(v["sum"]),
            "open": v["open"],
        }
        for ck, v in ranked_clients
    }
    digest["distinct_clients"] = len(rollup)

    return digest
