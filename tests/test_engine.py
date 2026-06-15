"""Engine tests — no I/O, no patching, pure function calls."""
from decimal import Decimal

import pytest

from paycrest_router import (
    RoutingConfig,
    RouteCandidate,
    RouteSelection,
    filter_eligible,
    parse_book,
    rank,
    select,
)


# ── fixtures ──────────────────────────────────────────────────────────────────

def book_entry(**overrides) -> dict:
    """Build a minimal snake_case book entry (parse_book accepts both formats)."""
    base = {
        "provider_id": "ProvA",
        "side": "sell",
        "token": "USDT",
        "fiat": "NGN",
        "network": "base",
        "rate": "1400",
        "rate_type": "floating",
        "min": "0.5",
        "max": "5000",
        "balance": "10000000",
        "balance_ccy": "NGN",
        "balance_usd": "7000",
        "settled": 100,
        "success_pct": "97.5",
    }
    base.update(overrides)
    return base


def _eligible(entries, **kwargs) -> list[RouteCandidate]:
    defaults = dict(side="sell", token="USDT", fiat="NGN", network="base", token_amount=Decimal("100"))
    defaults.update(kwargs)
    return filter_eligible(parse_book(entries), **defaults)


# ── parse_book ────────────────────────────────────────────────────────────────

def test_parse_book_basic():
    candidates = parse_book([book_entry()])
    assert len(candidates) == 1
    c = candidates[0]
    assert c.provider_id == "ProvA"
    assert c.rate == Decimal("1400")
    assert c.balance_ccy == "NGN"
    assert c.success_pct == Decimal("97.5")


def test_parse_book_camelcase_fields():
    """Live API uses camelCase — must parse correctly."""
    entry = {
        "providerId": "ProvB",
        "side": "sell",
        "token": "USDC",
        "fiat": "NGN",
        "network": "base",
        "rate": "1370",
        "rateType": "floating",
        "min": "0.5",
        "max": "5000",
        "balance": "3667499",
        "balanceCurrency": "NGN",
        "balanceUsd": "2648.01",
        "settled": 2769,
        "successPercent": "98.12",
    }
    candidates = parse_book([entry])
    assert len(candidates) == 1
    c = candidates[0]
    assert c.provider_id == "ProvB"
    assert c.success_pct == Decimal("98.12")
    assert c.balance_ccy == "NGN"
    assert c.balance_usd == Decimal("2648.01")
    assert c.rate_type == "floating"


def test_parse_book_null_success_pct():
    candidates = parse_book([book_entry(success_pct=None)])
    assert candidates[0].success_pct is None


def test_parse_book_skips_malformed():
    bad = {"side": "sell"}  # missing required fields
    good = book_entry(provider_id="Good")
    worse = {"garbage": True}
    candidates = parse_book([bad, good, worse])
    assert [c.provider_id for c in candidates] == ["Good"]


def test_parse_book_empty():
    assert parse_book([]) == []


# ── filter_eligible ───────────────────────────────────────────────────────────

def test_filter_corridor_gates():
    entries = [
        book_entry(provider_id="WrongSide", side="buy", balance_ccy="USDT"),
        book_entry(provider_id="WrongToken", token="USDC"),
        book_entry(provider_id="WrongNetwork", network="polygon"),
        book_entry(provider_id="WrongFiat", fiat="KES", balance_ccy="KES"),
        book_entry(provider_id="Match"),
    ]
    assert [c.provider_id for c in _eligible(entries)] == ["Match"]


def test_filter_amount_range():
    too_small = [book_entry(min="200")]  # needs 200 but we send 100
    fits = [book_entry(min="50")]
    assert _eligible(too_small) == []
    assert len(_eligible(fits)) == 1


def test_filter_success_pct_floor():
    cfg = RoutingConfig(min_success_pct=90.0)
    assert len(_eligible([book_entry(success_pct="90.0")], config=cfg)) == 1  # floor is inclusive
    assert _eligible([book_entry(success_pct="89.99")], config=cfg) == []


def test_filter_null_success_pct_excluded():
    assert _eligible([book_entry(success_pct=None)]) == []


def test_filter_denylist():
    entries = [book_entry(provider_id="Banned"), book_entry(provider_id="Allowed")]
    cfg = RoutingConfig(provider_denylist=["Banned"])
    result = _eligible(entries, config=cfg)
    assert [c.provider_id for c in result] == ["Allowed"]


def test_filter_sell_liquidity_buffer():
    # payout = 100 * 1400 = 140,000 NGN; buffer 1.1 → needs 154,000 NGN balance
    cfg = RoutingConfig(liquidity_buffer=1.1)
    assert _eligible([book_entry(balance="153999")], config=cfg) == []
    assert len(_eligible([book_entry(balance="154000")], config=cfg)) == 1


def test_filter_sell_denomination_mismatch():
    # sell side: balance_ccy must be fiat (NGN), not USDT
    entries = [book_entry(balance_ccy="USDT")]
    assert _eligible(entries) == []


def test_filter_buy_side():
    # buy side: balance is in token units
    entry = book_entry(side="buy", balance="1000", balance_ccy="USDT", fiat="NGN")
    cfg = RoutingConfig(liquidity_buffer=1.1)
    # token_amount=100, needs balance ≥ 110 USDT
    assert len(_eligible([entry], side="buy", fiat="NGN", token="USDT", network="base",
                         token_amount=Decimal("100"), config=cfg)) == 1
    assert _eligible([book_entry(side="buy", balance="109.99", balance_ccy="USDT")],
                     side="buy", fiat="NGN", token="USDT", network="base",
                     token_amount=Decimal("100"), config=cfg) == []


def test_filter_buy_fiat_amount():
    # fiat_amount provided instead of token_amount — token_amount derived from rate
    entry = book_entry(side="buy", balance="200", balance_ccy="USDT",
                       rate="1400", min="50", max="500")
    result = filter_eligible(
        parse_book([entry]),
        side="buy", token="USDT", fiat="NGN", network="base",
        token_amount=None, fiat_amount=Decimal("140000"),  # 100 USDT at 1400
    )
    assert len(result) == 1


# ── rank ──────────────────────────────────────────────────────────────────────

def test_rank_sell_prefers_higher_score():
    # With equal success_pct, higher rate wins
    entries = [
        book_entry(provider_id="A", rate="1600", success_pct="95"),
        book_entry(provider_id="B", rate="1550", success_pct="99"),
    ]
    candidates = parse_book(entries)
    cfg = RoutingConfig(success_exponent=1.0)
    # A: 1600 * 0.95 = 1520; B: 1550 * 0.99 = 1534.5 — B wins
    assert rank(candidates, "sell", config=cfg)[0].provider_id == "B"


def test_rank_buy_prefers_lower_rate():
    entries = [
        book_entry(provider_id="Cheap", side="buy", rate="1300", balance_ccy="USDT"),
        book_entry(provider_id="Pricey", side="buy", rate="1400", balance_ccy="USDT"),
    ]
    candidates = parse_book(entries)
    assert rank(candidates, "buy")[0].provider_id == "Cheap"


def test_rank_tiebreak_balance_usd():
    entries = [
        book_entry(provider_id="Small", balance_usd="1000"),
        book_entry(provider_id="Big", balance_usd="50000"),
    ]
    candidates = parse_book(entries)
    assert rank(candidates, "sell")[0].provider_id == "Big"


def test_rank_exponent_zero_ignores_success():
    # k=0 → score = rate * 1.0, so pure rate wins regardless of success_pct
    entries = [
        book_entry(provider_id="A", rate="1600", success_pct="95"),
        book_entry(provider_id="B", rate="1550", success_pct="99"),
    ]
    candidates = parse_book(entries)
    cfg = RoutingConfig(success_exponent=0.0)
    assert rank(candidates, "sell", config=cfg)[0].provider_id == "A"


# ── select ────────────────────────────────────────────────────────────────────

def test_select_returns_best():
    book = [book_entry()]
    result = select(book, side="sell", token="USDT", fiat="NGN", network="base",
                    token_amount=Decimal("100"))
    assert isinstance(result, RouteSelection)
    assert result.candidate.provider_id == "ProvA"


def test_select_returns_none_when_no_eligible():
    book = [book_entry(success_pct="50")]  # below 90% floor
    result = select(book, side="sell", token="USDT", fiat="NGN", network="base",
                    token_amount=Decimal("100"))
    assert result is None


def test_select_returns_none_when_disabled():
    book = [book_entry()]
    cfg = RoutingConfig(enabled=False)
    result = select(book, side="sell", token="USDT", fiat="NGN", network="base",
                    token_amount=Decimal("100"), config=cfg)
    assert result is None


def test_select_returns_none_on_empty_book():
    result = select([], side="sell", token="USDT", fiat="NGN", network="base",
                    token_amount=Decimal("100"))
    assert result is None


def test_select_never_raises_on_garbage_input():
    # select() must never raise — it should always return None on bad data
    result = select("not a list", side="sell", token="USDT", fiat="NGN",  # type: ignore[arg-type]
                    network="base", token_amount=Decimal("100"))
    assert result is None


def test_select_picks_from_multiple():
    book = [
        book_entry(provider_id="Low", rate="1350", success_pct="99"),
        book_entry(provider_id="High", rate="1450", success_pct="95"),
    ]
    cfg = RoutingConfig(success_exponent=0.0)  # pure rate mode
    result = select(book, side="sell", token="USDT", fiat="NGN", network="base",
                    token_amount=Decimal("100"), config=cfg)
    assert result is not None
    assert result.candidate.provider_id == "High"
