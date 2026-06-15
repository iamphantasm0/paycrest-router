from dataclasses import dataclass, field


@dataclass
class RoutingConfig:
    """Tuning knobs for the routing engine.

    All fields have sensible defaults — construct with no arguments to use them.
    """
    enabled: bool = True
    min_success_pct: float = 90.0
    liquidity_buffer: float = 1.1
    success_exponent: float = 1.0
    provider_denylist: list[str] = field(default_factory=list)
