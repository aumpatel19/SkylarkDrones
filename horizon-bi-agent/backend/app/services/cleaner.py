"""Data-resilience layer.

Takes raw, messy monday.com records and returns cleaned records plus a
transparent quality report. Design rules:

  * NEVER drop a record for missing/invalid fields — set the field to ``None``
    and count the issue instead.
  * Dates -> ISO ``YYYY-MM-DD`` strings (dayfirst=False first, dayfirst=True
    fallback, fuzzy). Unparseable -> None + ``unparseable_dates``.
  * Money -> float, understanding ₹/$/Rs./INR and k / L·lakh / Cr·crore / M
    suffixes and Indian digit grouping. Non-numeric -> None + ``invalid_amounts``.
  * Text (sector, stage, status) -> trimmed, whitespace-collapsed, title-cased,
    then fuzzy-merged to canonical values; every merge recorded.
  * ``client_key`` -> lowercase, punctuation-stripped client name for
    cross-board joins.

Everything is observable via the returned quality report.
"""
from __future__ import annotations

import re
from typing import Any

from dateutil import parser as date_parser
from rapidfuzz import fuzz

DATE_FIELDS = ("close_date", "start_date", "due_date")
MONEY_FIELDS = ("value", "amount")
TEXT_CANON_FIELDS = ("sector", "stage", "status")
TRACKED_FIELDS = (
    "value",
    "amount",
    "close_date",
    "start_date",
    "due_date",
    "sector",
    "stage",
    "status",
    "client",
    "owner",
)

TEXT_FUZZY_THRESHOLD = 88
CLIENT_LINK_THRESHOLD = 92

_MONEY_SUFFIXES = [
    ("crore", 1e7),
    ("cr", 1e7),
    ("lakh", 1e5),
    ("lac", 1e5),
    ("l", 1e5),
    ("k", 1e3),
    ("m", 1e6),
]
_CURRENCY_TOKENS = ("inr", "rs.", "rs", "₹", "$", "usd")


# ---------------------------------------------------------------------------
# Scalar parsers (pure, independently testable)
# ---------------------------------------------------------------------------
def parse_date(raw: Any) -> str | None:
    """Parse a messy date into an ISO date string, or None if unparseable."""
    if raw is None:
        return None
    if isinstance(raw, str) and raw.strip() == "":
        return None
    text = str(raw).strip()
    for dayfirst in (False, True):
        try:
            dt = date_parser.parse(text, dayfirst=dayfirst, fuzzy=True)
            return dt.date().isoformat()
        except (ValueError, OverflowError, TypeError):
            continue
    return None


def parse_money(raw: Any) -> float | None:
    """Parse a messy currency string/number into a float, or None if invalid."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        return float(raw)

    text = str(raw).strip().lower()
    if text == "":
        return None

    for tok in _CURRENCY_TOKENS:
        text = text.replace(tok, " ")
    text = text.replace(",", "").strip()
    if text == "":
        return None

    multiplier = 1.0
    for suffix, mult in _MONEY_SUFFIXES:
        # match a trailing suffix directly attached to the number, e.g. "1.2l", "50k"
        m = re.search(r"([-+]?\d*\.?\d+)\s*" + re.escape(suffix) + r"\b", text)
        if m:
            try:
                return float(m.group(1)) * mult
            except ValueError:
                return None
    # no suffix — extract the first numeric token
    m = re.search(r"[-+]?\d*\.?\d+", text)
    if not m:
        return None
    try:
        return float(m.group(0)) * multiplier
    except ValueError:
        return None


def normalize_text(raw: Any) -> str | None:
    """Trim, collapse internal whitespace, and title-case. None-safe."""
    if raw is None:
        return None
    text = re.sub(r"\s+", " ", str(raw)).strip()
    if text == "":
        return None
    return text.title()


def client_key(raw: Any) -> str | None:
    """Lowercase, punctuation-stripped join key derived from a client name."""
    if raw is None:
        return None
    text = re.sub(r"[^\w\s]", "", str(raw)).lower()
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


# ---------------------------------------------------------------------------
# Field-level canonicalization across a board
# ---------------------------------------------------------------------------
def _canonicalize_field(
    records: list[dict[str, Any]], field: str, threshold: int
) -> dict[str, str]:
    """Merge fuzzy variants of ``field`` to a canonical value in-place.

    Returns a mapping of merged variant (lowercased) -> canonical value, for
    only the genuine merges (typos/variants), not trivial case/space fixes.
    """
    normed_by_idx: dict[int, str] = {}
    counts: dict[str, int] = {}
    for i, rec in enumerate(records):
        val = normalize_text(rec.get(field))
        if val is None:
            continue
        normed_by_idx[i] = val
        counts[val] = counts.get(val, 0) + 1

    # canonical representatives chosen by frequency (then length) desc
    ordered = sorted(counts.keys(), key=lambda v: (counts[v], len(v)), reverse=True)
    canonicals: list[str] = []
    mapping: dict[str, str] = {}
    for val in ordered:
        match = next(
            (c for c in canonicals if fuzz.ratio(val.lower(), c.lower()) >= threshold),
            None,
        )
        if match:
            mapping[val] = match
        else:
            canonicals.append(val)
            mapping[val] = val

    for i, normed in normed_by_idx.items():
        records[i][field] = mapping[normed]

    merges: dict[str, str] = {}
    for variant, canon in mapping.items():
        if variant.lower() != canon.lower():
            merges[variant.lower()] = canon
    return merges


# ---------------------------------------------------------------------------
# Board cleaning
# ---------------------------------------------------------------------------
def clean_board(
    label: str, raw_records: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Clean one board's records; return (clean_records, quality_report)."""
    records = [dict(r) for r in raw_records]  # never mutate caller's data

    unparseable_dates = 0
    invalid_amounts = 0

    for rec in records:
        for field in DATE_FIELDS:
            if field in rec:
                original = rec.get(field)
                parsed = parse_date(original)
                if parsed is None and original not in (None, ""):
                    unparseable_dates += 1
                rec[field] = parsed

        for field in MONEY_FIELDS:
            if field in rec:
                original = rec.get(field)
                parsed = parse_money(original)
                if parsed is None and original not in (None, ""):
                    invalid_amounts += 1
                rec[field] = parsed

        if "client" in rec:
            rec["client_key"] = client_key(rec.get("client"))
            rec["client"] = normalize_text(rec.get("client"))

    # canonicalize categorical text fields across the whole board
    normalized_values: dict[str, str] = {}
    for field in TEXT_CANON_FIELDS:
        if any(field in r for r in records):
            normalized_values.update(
                _canonicalize_field(records, field, TEXT_FUZZY_THRESHOLD)
            )

    # per-field missing counts (only tracked business fields, only if > 0)
    missing_values: dict[str, int] = {}
    present_fields = {f for f in TRACKED_FIELDS if any(f in r for r in records)}
    for field in sorted(present_fields):
        missing = sum(1 for r in records if r.get(field) in (None, ""))
        if missing:
            missing_values[field] = missing

    report = {
        "board": label,
        "total_records": len(records),
        "issues": {
            "missing_values": missing_values,
            "unparseable_dates": unparseable_dates,
            "invalid_amounts": invalid_amounts,
            "normalized_values": normalized_values,
        },
    }
    return records, report


def link_clients(
    deals: list[dict[str, Any]], work_orders: list[dict[str, Any]]
) -> dict[str, str]:
    """Fuzzy-link client_keys across the two boards for cross-board joins.

    Returns a map of work-order client_key -> matched deal client_key when
    similarity >= CLIENT_LINK_THRESHOLD. Exact matches need no entry.
    """
    deal_keys = {r.get("client_key") for r in deals if r.get("client_key")}
    linkage: dict[str, str] = {}
    for wo in work_orders:
        wk = wo.get("client_key")
        if not wk or wk in deal_keys:
            continue
        match = max(
            deal_keys,
            key=lambda dk: fuzz.ratio(wk, dk),
            default=None,
        )
        if match and fuzz.ratio(wk, match) >= CLIENT_LINK_THRESHOLD:
            linkage[wk] = match
    return linkage


def count_issues(report: dict[str, Any]) -> int:
    """Total data-quality issue count for telemetry."""
    issues = report.get("issues", {})
    return (
        sum(issues.get("missing_values", {}).values())
        + issues.get("unparseable_dates", 0)
        + issues.get("invalid_amounts", 0)
        + len(issues.get("normalized_values", {}))
    )


def combined_quality(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Roll up per-board reports into a combined summary."""
    return {
        "boards": reports,
        "total_issues": sum(count_issues(r) for r in reports),
        "total_records": sum(r.get("total_records", 0) for r in reports),
    }
