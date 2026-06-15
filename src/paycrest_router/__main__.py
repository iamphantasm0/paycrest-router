import argparse
import json
import logging
import sys
from decimal import Decimal, InvalidOperation

from paycrest_router._config import RoutingConfig
from paycrest_router._engine import filter_eligible, parse_book, rank, select
from paycrest_router._fetch import PaycrestFetchError, fetch_book


def _decimal_default(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def _out(data: dict) -> None:
    print(json.dumps(data, default=_decimal_default))


def _make_config(args: argparse.Namespace) -> RoutingConfig:
    denylist = []
    if getattr(args, "denylist", None):
        denylist = [p.strip() for p in args.denylist.split(",") if p.strip()]
    return RoutingConfig(
        min_success_pct=args.min_success_pct,
        liquidity_buffer=args.liquidity_buffer,
        success_exponent=args.success_exponent,
        provider_denylist=denylist,
    )


def _add_routing_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--min-success-pct", type=float, default=90.0, metavar="PCT")
    parser.add_argument("--liquidity-buffer", type=float, default=1.1, metavar="FACTOR")
    parser.add_argument("--success-exponent", type=float, default=1.0, metavar="K")
    parser.add_argument("--denylist", default="", metavar="IDS",
                        help="Comma-separated provider IDs to exclude")


def _add_fetch_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base-url", default="https://api.paycrest.io/v2", metavar="URL")
    parser.add_argument("--timeout", type=float, default=10.0, metavar="SECS")
    parser.add_argument("--retries", type=int, default=2)


def _add_corridor_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--side", required=True, choices=["sell", "buy"])
    parser.add_argument("--token", required=True, metavar="TOKEN",
                        help="e.g. USDT, USDC")
    parser.add_argument("--fiat", required=True, metavar="FIAT",
                        help="e.g. NGN, KES, GHS")
    parser.add_argument("--network", required=True, metavar="NETWORK",
                        help="e.g. base, arbitrum-one, bnb-smart-chain")
    parser.add_argument("--amount", type=str, default=None, metavar="TOKEN_AMOUNT",
                        help="Token amount (sell side)")
    parser.add_argument("--fiat-amount", type=str, default=None, metavar="FIAT_AMOUNT",
                        help="Fiat amount (buy side alternative)")


def _fetch_or_exit(args: argparse.Namespace) -> list[dict]:
    try:
        return fetch_book(base_url=args.base_url, timeout=args.timeout, retries=args.retries)
    except PaycrestFetchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)


def _resolve_amounts(args: argparse.Namespace) -> tuple[Decimal | None, Decimal | None]:
    token_amount: Decimal | None = None
    fiat_amount: Decimal | None = None
    try:
        if getattr(args, "amount", None):
            token_amount = Decimal(args.amount)
        if getattr(args, "fiat_amount", None):
            fiat_amount = Decimal(args.fiat_amount)
    except InvalidOperation as exc:
        print(f"Error: invalid amount — {exc}", file=sys.stderr)
        sys.exit(1)
    if token_amount is None and fiat_amount is None:
        print("Error: supply --amount (token) or --fiat-amount (fiat).", file=sys.stderr)
        sys.exit(1)
    return token_amount, fiat_amount


# ── subcommand handlers ────────────────────────────────────────────────────────

def cmd_select(args: argparse.Namespace) -> None:
    book = _fetch_or_exit(args)
    token_amount, fiat_amount = _resolve_amounts(args)
    result = select(
        book,
        side=args.side,
        token=args.token,
        fiat=args.fiat,
        network=args.network,
        token_amount=token_amount,
        fiat_amount=fiat_amount,
        config=_make_config(args),
    )
    if result is None:
        _out({"selected": False, "provider_id": None, "reason": "no_eligible"})
    else:
        c = result.candidate
        _out({
            "selected": True,
            "provider_id": c.provider_id,
            "side": c.side,
            "token": c.token,
            "fiat": c.fiat,
            "network": c.network,
            "rate": c.rate,
            "rate_type": c.rate_type,
            "success_pct": c.success_pct,
            "min_amount": c.min_amount,
            "max_amount": c.max_amount,
            "balance": c.balance,
            "balance_ccy": c.balance_ccy,
            "balance_usd": c.balance_usd,
            "settled": c.settled,
        })


def cmd_inspect(args: argparse.Namespace) -> None:
    book = _fetch_or_exit(args)
    token_amount, fiat_amount = _resolve_amounts(args)
    cfg = _make_config(args)
    candidates = parse_book(book)
    eligible = filter_eligible(
        candidates,
        side=args.side, token=args.token, fiat=args.fiat, network=args.network,
        token_amount=token_amount, fiat_amount=fiat_amount, config=cfg,
    )
    ranked = rank(eligible, args.side, config=cfg)
    _out([{
        "provider_id": c.provider_id,
        "side": c.side,
        "token": c.token,
        "fiat": c.fiat,
        "network": c.network,
        "rate": c.rate,
        "rate_type": c.rate_type,
        "success_pct": c.success_pct,
        "min_amount": c.min_amount,
        "max_amount": c.max_amount,
        "balance": c.balance,
        "balance_ccy": c.balance_ccy,
        "balance_usd": c.balance_usd,
        "settled": c.settled,
    } for c in ranked])


def cmd_book(args: argparse.Namespace) -> None:
    book = _fetch_or_exit(args)
    print(json.dumps(book, indent=2, default=_decimal_default))


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="paycrest-router",
        description="Smart provider routing for the Paycrest /markets API",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    # select
    p_select = sub.add_parser("select", help="Pick the best provider for a corridor")
    _add_fetch_args(p_select)
    _add_corridor_args(p_select)
    _add_routing_args(p_select)

    # inspect
    p_inspect = sub.add_parser("inspect", help="Show all ranked eligible providers")
    _add_fetch_args(p_inspect)
    _add_corridor_args(p_inspect)
    _add_routing_args(p_inspect)

    # book
    p_book = sub.add_parser("book", help="Dump the raw /markets order book as JSON")
    _add_fetch_args(p_book)

    args = parser.parse_args()

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(name)s %(message)s")

    dispatch = {"select": cmd_select, "inspect": cmd_inspect, "book": cmd_book}
    dispatch[args.command](args)


if __name__ == "__main__":
    main()
