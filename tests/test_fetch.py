"""Fetch tests — uses respx to mock httpx, no real network calls."""
import pytest
import respx
import httpx

from paycrest_router import fetch_book, fetch_book_async, PaycrestFetchError

_BASE = "https://api.paycrest.io/v2"
_BOOK = [{"providerId": "ProvA", "side": "sell"}]
_RESPONSE = {"status": "success", "data": {"book": _BOOK}}


@respx.mock
def test_fetch_book_success():
    respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(200, json=_RESPONSE))
    book = fetch_book()
    assert book == _BOOK


@respx.mock
def test_fetch_book_no_auth_header():
    """GET /markets is public — no API key header should be sent."""
    route = respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(200, json=_RESPONSE))
    fetch_book()
    assert "api-key" not in route.calls[0].request.headers


@respx.mock
def test_fetch_book_raises_on_http_error():
    respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(500))
    with pytest.raises(PaycrestFetchError):
        fetch_book(retries=1)


@respx.mock
def test_fetch_book_raises_on_bad_shape():
    respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(200, json={"data": {}}))
    with pytest.raises(PaycrestFetchError, match="Unexpected"):
        fetch_book(retries=1)


@respx.mock
def test_fetch_book_retries_on_network_error():
    respx.get(f"{_BASE}/markets").mock(side_effect=[
        httpx.ConnectError("timeout"),
        httpx.Response(200, json=_RESPONSE),
    ])
    book = fetch_book(retries=2)
    assert book == _BOOK


@respx.mock
def test_fetch_book_raises_after_all_retries():
    respx.get(f"{_BASE}/markets").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(PaycrestFetchError):
        fetch_book(retries=2)


@respx.mock
async def test_fetch_book_async_success():
    respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(200, json=_RESPONSE))
    book = await fetch_book_async()
    assert book == _BOOK


@respx.mock
async def test_fetch_book_async_raises_on_error():
    respx.get(f"{_BASE}/markets").mock(return_value=httpx.Response(500))
    with pytest.raises(PaycrestFetchError):
        await fetch_book_async(retries=1)
