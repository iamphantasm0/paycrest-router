import httpx

_DEFAULT_BASE_URL = "https://api.paycrest.io/v2"


class PaycrestFetchError(Exception):
    """Raised when the /markets book cannot be retrieved."""


def _parse_response(resp: httpx.Response) -> list[dict]:
    resp.raise_for_status()
    data = resp.json().get("data")
    if not data or not isinstance(data.get("book"), list):
        raise PaycrestFetchError("Unexpected /markets response shape")
    return data["book"]


def fetch_book(
    *,
    base_url: str = _DEFAULT_BASE_URL,
    timeout: float = 10.0,
    retries: int = 2,
) -> list[dict]:
    """Fetch the Paycrest /markets order book synchronously.

    Returns the raw list[dict] on success.
    Raises PaycrestFetchError after all retries are exhausted.
    """
    last_exc: Exception | None = None
    for _ in range(max(retries, 1)):
        try:
            with httpx.Client(base_url=base_url, timeout=timeout) as client:
                resp = client.get("/markets")
                return _parse_response(resp)
        except PaycrestFetchError:
            raise
        except Exception as exc:
            last_exc = exc
    raise PaycrestFetchError(f"fetch_book failed after {retries} attempt(s)") from last_exc


async def fetch_book_async(
    *,
    base_url: str = _DEFAULT_BASE_URL,
    timeout: float = 10.0,
    retries: int = 2,
) -> list[dict]:
    """Async variant of fetch_book using httpx.AsyncClient.

    Returns the raw list[dict] on success.
    Raises PaycrestFetchError after all retries are exhausted.
    """
    last_exc: Exception | None = None
    for _ in range(max(retries, 1)):
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
                resp = await client.get("/markets")
                return _parse_response(resp)
        except PaycrestFetchError:
            raise
        except Exception as exc:
            last_exc = exc
    raise PaycrestFetchError(f"fetch_book_async failed after {retries} attempt(s)") from last_exc
