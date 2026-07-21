"""Unit tests for the data-resilience layer.

All fixtures below are synthetic, hand-written values invented for the test —
no data is read from or derived from any external board or file.
"""
from __future__ import annotations

import pytest

from app.services.cleaner import (
    clean_board,
    client_key,
    count_issues,
    link_clients,
    parse_date,
    parse_money,
)


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2026-01-12", "2026-01-12"),
        ("Jan 12 2026", "2026-01-12"),
        ("12/01/2026", "2026-12-01"),  # dayfirst=False wins for ambiguous
        ("2026/03/09", "2026-03-09"),
        ("March 9, 2026", "2026-03-09"),
    ],
)
def test_parse_date_variants(raw, expected):
    assert parse_date(raw) == expected


def test_parse_date_dayfirst_fallback():
    # 25 cannot be a month, so the dayfirst=True fallback must resolve it.
    assert parse_date("25/12/2026") == "2026-12-25"


def test_parse_date_unparseable_and_empty():
    assert parse_date("not a date") is None
    assert parse_date("") is None
    assert parse_date(None) is None


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("50k", 50_000.0),
        ("1.2L", 120_000.0),
        ("1.2 lakh", 120_000.0),
        ("2.5Cr", 25_000_000.0),
        ("3 crore", 30_000_000.0),
        ("₹ 1,20,000", 120_000.0),
        ("Rs. 5000", 5000.0),
        ("$1.5M", 1_500_000.0),
        ("INR 3,00,000", 300_000.0),
        (250000, 250000.0),
        (0, 0.0),
        (-1000, -1000.0),
    ],
)
def test_parse_money_variants(raw, expected):
    assert parse_money(raw) == expected


def test_parse_money_invalid():
    assert parse_money("N/A") is None
    assert parse_money("") is None
    assert parse_money(None) is None


# ---------------------------------------------------------------------------
# Text canonicalization (sector fuzzy merge)
# ---------------------------------------------------------------------------
def test_sector_fuzzy_merge_records_variants():
    records = [
        {"sector": "Energy"},
        {"sector": "energy"},
        {"sector": "ENERGY "},
        {"sector": "Enery"},   # typo -> should merge into Energy
        {"sector": "Mining"},
    ]
    clean, report = clean_board("Deals", records)
    sectors = [r["sector"] for r in clean]
    assert sectors[:4] == ["Energy", "Energy", "Energy", "Energy"]
    assert sectors[4] == "Mining"
    # the typo merge is recorded; trivial case/space fixes are not
    assert report["issues"]["normalized_values"].get("enery") == "Energy"


# ---------------------------------------------------------------------------
# Null handling — records are never dropped
# ---------------------------------------------------------------------------
def test_nulls_kept_and_counted():
    records = [
        {"value": "10k", "close_date": "2026-01-01", "sector": "Energy"},
        {"value": None, "close_date": None, "sector": None},
        {"value": "20k", "close_date": "bogus", "sector": "Energy"},
    ]
    clean, report = clean_board("Deals", records)
    assert len(clean) == 3  # nothing dropped
    missing = report["issues"]["missing_values"]
    assert missing["value"] == 1
    assert missing["close_date"] == 2  # explicit None + unparseable -> None
    assert report["issues"]["unparseable_dates"] == 1


# ---------------------------------------------------------------------------
# Quality report counts
# ---------------------------------------------------------------------------
def test_quality_report_shape_and_counts():
    records = [
        {"value": "5k", "amount": "oops", "close_date": "2026-02-02", "sector": "Enery"},
        {"value": "bad", "amount": "10k", "close_date": "nope", "sector": "Energy"},
    ]
    clean, report = clean_board("Deals", records)
    assert report["board"] == "Deals"
    assert report["total_records"] == 2
    issues = report["issues"]
    assert issues["invalid_amounts"] == 2  # "oops" and "bad"
    assert issues["unparseable_dates"] == 1  # "nope"
    assert issues["normalized_values"].get("enery") == "Energy"
    assert count_issues(report) >= 4


# ---------------------------------------------------------------------------
# Client join key + cross-board linkage
# ---------------------------------------------------------------------------
def test_client_key_and_linkage():
    assert client_key("Acme Corp.") == "acme corp"
    assert client_key("ACME  Corp") == "acme corp"

    # A near-identical typo variant (>=92) links; a genuinely different name does not.
    deals = [{"client": "Helios Energy"}, {"client": "Acme Corp"}]
    work_orders = [{"client": "Helios Enrgy"}, {"client": "Umbrella Industries"}]
    deals_clean, _ = clean_board("Deals", deals)
    wo_clean, _ = clean_board("Work Orders", work_orders)
    linkage = link_clients(deals_clean, wo_clean)
    assert linkage.get("helios enrgy") == "helios energy"
    assert "umbrella industries" not in linkage
