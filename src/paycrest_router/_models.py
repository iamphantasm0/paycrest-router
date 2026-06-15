from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class RouteCandidate:
    provider_id: str
    side: str            # "sell" | "buy"
    token: str
    fiat: str
    network: str
    rate: Decimal
    rate_type: str
    min_amount: Decimal  # token units
    max_amount: Decimal  # token units
    balance: Decimal     # fiat for sell side, token for buy side
    balance_ccy: str
    balance_usd: Decimal
    settled: int
    success_pct: Decimal | None


@dataclass(frozen=True)
class RouteSelection:
    candidate: RouteCandidate
