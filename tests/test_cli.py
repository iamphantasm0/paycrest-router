"""CLI tests — patches fetch_book so no real network calls are made."""
import json
import sys
from unittest.mock import patch

import pytest

from paycrest_router.__main__ import main


_BOOK = [{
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
}]


def test_select_returns_winner(capsys):
    with patch("paycrest_router.__main__.fetch_book", return_value=_BOOK), \
         patch("sys.argv", ["paycrest-router", "select",
                            "--side", "sell", "--token", "USDT",
                            "--fiat", "NGN", "--network", "base", "--amount", "100"]):
        main()

    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["selected"] is True
    assert data["provider_id"] == "ProvA"
    assert data["rate"] == "1400"
    assert data["token"] == "USDT"
    assert data["fiat"] == "NGN"
    assert data["network"] == "base"


def test_select_no_eligible(capsys):
    no_match = [{**_BOOK[0], "success_pct": "50"}]
    with patch("paycrest_router.__main__.fetch_book", return_value=no_match), \
         patch("sys.argv", ["paycrest-router", "select",
                            "--side", "sell", "--token", "USDT",
                            "--fiat", "NGN", "--network", "base", "--amount", "100"]):
        main()

    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["selected"] is False
    assert data["reason"] == "no_eligible"


def test_book_subcommand(capsys):
    with patch("paycrest_router.__main__.fetch_book", return_value=_BOOK), \
         patch("sys.argv", ["paycrest-router", "book"]):
        main()

    out = capsys.readouterr().out
    data = json.loads(out)
    assert isinstance(data, list)
    assert data[0]["provider_id"] == "ProvA"


def test_inspect_subcommand(capsys):
    with patch("paycrest_router.__main__.fetch_book", return_value=_BOOK), \
         patch("sys.argv", ["paycrest-router", "inspect",
                            "--side", "sell", "--token", "USDT",
                            "--fiat", "NGN", "--network", "base", "--amount", "100"]):
        main()

    out = capsys.readouterr().out
    data = json.loads(out)
    assert isinstance(data, list)
    assert data[0]["provider_id"] == "ProvA"
    assert data[0]["token"] == "USDT"
    assert data[0]["fiat"] == "NGN"


def test_fetch_error_exits_2(capsys):
    from paycrest_router._fetch import PaycrestFetchError
    with patch("paycrest_router.__main__.fetch_book", side_effect=PaycrestFetchError("down")), \
         patch("sys.argv", ["paycrest-router", "book"]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 2
