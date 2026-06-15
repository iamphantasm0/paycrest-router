import logging

from paycrest_router._config import RoutingConfig
from paycrest_router._models import RouteCandidate, RouteSelection
from paycrest_router._engine import parse_book, filter_eligible, rank, select
from paycrest_router._fetch import fetch_book, fetch_book_async, PaycrestFetchError

logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "RoutingConfig",
    "RouteCandidate",
    "RouteSelection",
    "parse_book",
    "filter_eligible",
    "rank",
    "select",
    "fetch_book",
    "fetch_book_async",
    "PaycrestFetchError",
]
