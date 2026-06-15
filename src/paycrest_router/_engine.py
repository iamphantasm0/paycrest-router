import logging
from decimal import Decimal, InvalidOperation

from paycrest_router._config import RoutingConfig
from paycrest_router._models import RouteCandidate, RouteSelection

logger = logging.getLogger(__name__)


def parse_book(book: list[dict]) -> list[RouteCandidate]:
    """Parse a raw /markets book into RouteCandidate objects.

    Accepts both camelCase (live API) and snake_case (test fixtures) field names.
    Malformed entries are skipped with a warning — never raises.
    """
    candidates: list[RouteCandidate] = []
    for entry in book:
        try:
            success_raw = entry.get("successPercent", entry.get("success_pct"))
            candidates.append(RouteCandidate(
                provider_id=str(entry["providerId"] if "providerId" in entry else entry["provider_id"]),
                side=str(entry["side"]).lower(),
                token=str(entry["token"]).upper(),
                fiat=str(entry["fiat"]).upper(),
                network=str(entry["network"]).lower(),
                rate=Decimal(str(entry["rate"])),
                rate_type=str(entry.get("rateType", entry.get("rate_type", ""))),
                min_amount=Decimal(str(entry["min"])),
                max_amount=Decimal(str(entry["max"])),
                balance=Decimal(str(entry["balance"])),
                balance_ccy=str(entry.get("balanceCurrency", entry.get("balance_ccy", ""))).upper(),
                balance_usd=Decimal(str(entry.get("balanceUsd", entry.get("balance_usd", "0")))),
                settled=int(entry.get("settled", 0)),
                success_pct=None if success_raw is None else Decimal(str(success_raw)),
            ))
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            logger.warning(
                "Skipping malformed market book entry",
                extra={"entry": str(entry)[:200], "error": str(exc)},
            )
    return candidates


def filter_eligible(
    candidates: list[RouteCandidate],
    *,
    side: str,
    token: str,
    network: str,
    fiat: str,
    token_amount: Decimal | None,
    fiat_amount: Decimal | None = None,
    config: RoutingConfig | None = None,
) -> list[RouteCandidate]:
    """Apply hard eligibility gates. Returns only providers that can fill the order."""
    cfg = config or RoutingConfig()
    side = side.lower()
    token = token.upper()
    network = network.lower()
    fiat = fiat.upper()
    denylist = set(cfg.provider_denylist)
    buffer = Decimal(str(cfg.liquidity_buffer))
    floor = Decimal(str(cfg.min_success_pct))

    eligible: list[RouteCandidate] = []
    for c in candidates:
        if c.side != side or c.token != token or c.network != network or c.fiat != fiat:
            continue
        if c.provider_id in denylist:
            continue
        if c.rate <= 0:
            continue

        tok_amt = token_amount if token_amount is not None else (
            fiat_amount / c.rate if fiat_amount is not None else None
        )
        if tok_amt is None:
            continue
        if not (c.min_amount <= tok_amt <= c.max_amount):
            continue

        if side == "sell":
            if c.balance_ccy != fiat:
                logger.warning(
                    "Balance denomination mismatch — skipping provider",
                    extra={"provider_id": c.provider_id, "expected": fiat, "got": c.balance_ccy},
                )
                continue
            required = fiat_amount if fiat_amount is not None else tok_amt * c.rate
        else:
            if c.balance_ccy != token:
                logger.warning(
                    "Balance denomination mismatch — skipping provider",
                    extra={"provider_id": c.provider_id, "expected": token, "got": c.balance_ccy},
                )
                continue
            required = tok_amt
        if c.balance < required * buffer:
            continue

        if c.success_pct is None or c.success_pct < floor:
            continue

        eligible.append(c)
    return eligible


def _score(candidate: RouteCandidate, side: str, config: RoutingConfig) -> float:
    k = config.success_exponent
    p = (float(candidate.success_pct) / 100.0) ** k  # type: ignore[arg-type]
    rate = float(candidate.rate)
    return rate * p if side == "sell" else p / rate


def rank(
    candidates: list[RouteCandidate],
    side: str,
    config: RoutingConfig | None = None,
) -> list[RouteCandidate]:
    """Sort candidates best-first. Tie-break: balance_usd desc, then settled desc."""
    cfg = config or RoutingConfig()
    return sorted(
        candidates,
        key=lambda c: (_score(c, side, cfg), float(c.balance_usd), c.settled),
        reverse=True,
    )


def select(
    book: list[dict],
    *,
    side: str,
    token: str,
    network: str,
    fiat: str,
    token_amount: Decimal | None,
    fiat_amount: Decimal | None = None,
    config: RoutingConfig | None = None,
) -> RouteSelection | None:
    """Select the best provider from a raw market book. Pure, sync, never raises.

    Returns None if routing is disabled, the book is empty, or no provider passes
    the eligibility gates — in all cases the caller should fall back to Paycrest
    auto-routing (omit providerId from the order payload).
    """
    cfg = config or RoutingConfig()
    if not cfg.enabled:
        return None
    try:
        candidates = parse_book(book)
        eligible = filter_eligible(
            candidates,
            side=side, token=token, network=network, fiat=fiat,
            token_amount=token_amount, fiat_amount=fiat_amount,
            config=cfg,
        )
        if not eligible:
            logger.info(
                "No eligible provider",
                extra={"side": side, "token": token, "network": network, "fiat": fiat},
            )
            return None
        winner = rank(eligible, side.lower(), config=cfg)[0]
        logger.info(
            "Selected provider",
            extra={
                "provider_id": winner.provider_id,
                "rate": str(winner.rate),
                "success_pct": str(winner.success_pct),
                "n_candidates": len(eligible),
            },
        )
        return RouteSelection(candidate=winner)
    except Exception:
        logger.warning("select() failed unexpectedly", exc_info=True)
        return None
