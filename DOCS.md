# paycrest-router — Full Documentation

## Table of Contents

1. [What This Does](#1-what-this-does)
2. [Installation](#2-installation)
3. [Core Concepts](#3-core-concepts)
4. [Quick Start](#4-quick-start)
5. [Library API Reference](#5-library-api-reference)
   - [select()](#51-select--the-main-function)
   - [fetch_book()](#52-fetch_book--sync-http)
   - [fetch_book_async()](#53-fetch_book_async--async-http)
   - [parse_book()](#54-parse_book--low-level)
   - [filter_eligible()](#55-filter_eligible--low-level)
   - [rank()](#56-rank--low-level)
6. [Data Types](#6-data-types)
   - [RoutingConfig](#61-routingconfig)
   - [RouteCandidate](#62-routecandidate)
   - [RouteSelection](#63-routeselection)
   - [PaycrestFetchError](#64-paycresterror)
7. [CLI Reference](#7-cli-reference)
   - [select](#71-paycrest-router-select)
   - [inspect](#72-paycrest-router-inspect)
   - [book](#73-paycrest-router-book)
8. [How the Algorithm Works](#8-how-the-algorithm-works)
9. [Error Handling](#9-error-handling)
10. [Caching](#10-caching)
11. [Integration Examples](#11-integration-examples)

---

## 1. What This Does

`paycrest-router` selects the best provider from the [Paycrest](https://paycrest.io) `/markets` order book for a given trade corridor.

**Input:** A market order book (list of provider offers) + your trade parameters (which token, which fiat currency, which network, how much).

**Output:** The single best provider ID to pin to your order — or `None` if no provider qualifies.

### The problem it solves

The Paycrest API lets you omit `providerId` from an order and it will auto-route. That works, but you get no control over:

- **Rate** — different providers offer different exchange rates
- **Reliability** — some providers have lower fill rates
- **Liquidity** — a provider might not have enough balance to fill your order

This package selects the optimal provider for each order based on all three factors.

### What it does NOT do

- It does not create orders (it only selects a `providerId` for you to use)
- It does not handle Paycrest authentication beyond the market book fetch
- It does not cache the market book — you own caching (see [Section 10](#10-caching))
- It does not retry failed orders

---

## 2. Installation

**Requires Python 3.11+**

```bash
# Install from the package directory
pip install /path/to/paycrest-router

# Install in development mode (editable, with test dependencies)
pip install -e "/path/to/paycrest-router[dev]"

# Install from a git repo (once published)
pip install git+https://github.com/yourorg/paycrest-router.git
```

**Runtime dependencies:** only `httpx` (for fetching the market book).

**No Redis, no databases, no async frameworks required.**

---

## 3. Core Concepts

### The Market Book

The Paycrest `/markets` endpoint returns a list of **provider offers** — each one saying:

> "I (provider X) will handle USDT → NGN trades on the `base` network, at rate 1400, for amounts between 0.5 and 5000 USDT, and I have 10,000,000 NGN available."

This package calls that list the **book**.

### A Corridor

A corridor is the combination of:

| Field | Example values |
|-------|---------------|
| `side` | `"sell"` (offramp: you send crypto, receive fiat) or `"buy"` (onramp: you send fiat, receive crypto) |
| `token` | `"USDT"`, `"USDC"` |
| `fiat` | `"NGN"`, `"KES"`, `"GHS"`, `"XOF"` |
| `network` | `"base"`, `"arbitrum-one"`, `"bnb-smart-chain"`, `"polygon"`, `"ethereum"`, `"celo"`, `"lisk"` |

### Sell vs. Buy

| Side | You send | You receive | Use case |
|------|----------|-------------|----------|
| `sell` | Crypto (USDT/USDC) | Fiat (NGN/KES/…) | Offramp — convert crypto to local currency |
| `buy` | Fiat | Crypto | Onramp — buy crypto with local currency |

### Provider ID

The output of this package is a `provider_id` string (e.g. `"gFaEppVt"`). You include it in your Paycrest order creation payload as `destination.providerId`. If this package returns `None`, omit the field entirely — Paycrest will auto-route.

---

## 4. Quick Start

### Library

```python
from decimal import Decimal
from paycrest_router import fetch_book, select

# Step 1: Fetch the market book (no API key needed — /markets is public)
book = fetch_book()

# Step 2: Select the best provider
result = select(
    book,
    side="sell",
    token="USDT",
    fiat="NGN",
    network="base",
    token_amount=Decimal("100"),   # you are selling 100 USDT
)

# Step 3: Use the result
if result:
    provider_id = result.candidate.provider_id  # e.g. "gFaEppVt"
    rate = result.candidate.rate                # e.g. Decimal("1370.01")
    # → include provider_id in your Paycrest order payload
else:
    # No provider qualified — omit providerId and let Paycrest auto-route
    provider_id = None
```

### CLI

```bash
paycrest-router select \
  --side sell \
  --token USDT \
  --fiat NGN \
  --network base \
  --amount 100
```

Output:
```json
{
  "selected": true,
  "provider_id": "gFaEppVt",
  "side": "sell",
  "token": "USDT",
  "fiat": "NGN",
  "network": "base",
  "rate": "1370.01",
  "rate_type": "floating",
  "success_pct": "98.12",
  "min_amount": "0.5",
  "max_amount": "5000",
  "balance": "3667499",
  "balance_ccy": "NGN",
  "balance_usd": "2648.01",
  "settled": 2769
}
```

---

## 5. Library API Reference

### 5.1 `select()` — the main function

```python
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
```

**The single function most users need.** Parses the book, applies all eligibility gates, ranks the passing providers, and returns the best one.

#### Parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `book` | `list[dict]` | Yes | The raw book from `fetch_book()` or your own cache. The raw JSON list from Paycrest's `/markets` endpoint — do not pre-process it. |
| `side` | `str` | Yes | `"sell"` for offramp (crypto → fiat) or `"buy"` for onramp (fiat → crypto). Case-insensitive. |
| `token` | `str` | Yes | Token symbol: `"USDT"` or `"USDC"`. Case-insensitive. |
| `network` | `str` | Yes | Network identifier. Case-insensitive. See [supported networks](#supported-networks). |
| `fiat` | `str` | Yes | Fiat currency code: `"NGN"`, `"KES"`, `"GHS"`, `"XOF"`. Case-insensitive. |
| `token_amount` | `Decimal \| None` | Conditional | The number of tokens being traded. Required for `sell` side. For `buy` side, you may provide this **or** `fiat_amount`. |
| `fiat_amount` | `Decimal \| None` | Conditional | The fiat amount being traded. Used on `buy` side when you know how much fiat you're spending, not how many tokens you want. |
| `config` | `RoutingConfig \| None` | No | Tuning config. Defaults to `RoutingConfig()` with default values if omitted. |

**At least one of `token_amount` or `fiat_amount` must be provided.** Providing both is fine; `token_amount` takes precedence.

#### Return value

Returns a `RouteSelection` if a provider passes all gates, otherwise `None`.

**`select()` never raises an exception.** If the book is malformed, empty, or something goes wrong internally, it returns `None`. Always fall back to Paycrest auto-routing when `None` is returned.

#### Examples

**Sell 100 USDT for NGN on Base:**
```python
result = select(book, side="sell", token="USDT", fiat="NGN",
                network="base", token_amount=Decimal("100"))
```

**Buy USDC with 50,000 NGN on Arbitrum:**
```python
result = select(book, side="buy", token="USDC", fiat="NGN",
                network="arbitrum-one", fiat_amount=Decimal("50000"))
```

**With custom config (stricter reliability floor):**
```python
from paycrest_router import RoutingConfig, select

cfg = RoutingConfig(min_success_pct=95.0, provider_denylist=["badProvId"])
result = select(book, side="sell", token="USDT", fiat="KES",
                network="base", token_amount=Decimal("500"), config=cfg)
```

**Checking the result:**
```python
result = select(book, ...)
if result is None:
    # No provider qualified — use Paycrest auto-routing
    order_payload = {"destination": {"network": network, "currency": fiat, ...}}
else:
    # Pin the best provider
    order_payload = {
        "destination": {
            "network": network,
            "currency": fiat,
            "providerId": result.candidate.provider_id,
            ...
        }
    }
```

---

### 5.2 `fetch_book()` — sync HTTP

```python
def fetch_book(
    *,
    base_url: str = "https://api.paycrest.io/v2",
    timeout: float = 10.0,
    retries: int = 2,
) -> list[dict]:
```

Fetches the Paycrest `/markets` order book synchronously using `httpx`. No authentication needed — the endpoint is public.

#### Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `base_url` | `str` | `"https://api.paycrest.io/v2"` | Base URL of the Paycrest API. Override for staging/sandbox environments. |
| `timeout` | `float` | `10.0` | Request timeout in seconds. |
| `retries` | `int` | `2` | Number of attempts before giving up. Each retry is a fresh request with no delay. |

#### Return value

`list[dict]` — the raw book entries from the API. Each dict has fields like `providerId`, `side`, `token`, `fiat`, `network`, `rate`, `successPercent`, etc. Pass this directly to `select()` — do not pre-process it.

#### Raises

`PaycrestFetchError` — if all retries fail (network error, HTTP error, or unexpected response shape). This is the **only** function in the library that raises. The engine functions (`select`, `parse_book`, etc.) never raise.

#### Example

```python
from paycrest_router import fetch_book, PaycrestFetchError

try:
    book = fetch_book()
except PaycrestFetchError as e:
    print(f"Could not fetch market data: {e}")
    book = None

if book:
    result = select(book, ...)
```

---

### 5.3 `fetch_book_async()` — async HTTP

```python
async def fetch_book_async(
    *,
    base_url: str = "https://api.paycrest.io/v2",
    timeout: float = 10.0,
    retries: int = 2,
) -> list[dict]:
```

Identical to `fetch_book()` but uses `httpx.AsyncClient`. Use this inside `async def` functions (FastAPI route handlers, asyncio scripts, etc.).

#### Example

```python
import asyncio
from paycrest_router import fetch_book_async, select

async def main():
    book = await fetch_book_async()
    result = select(book, side="sell", token="USDT", fiat="NGN",
                    network="base", token_amount=Decimal("100"))
    print(result)

asyncio.run(main())
```

---

### 5.4 `parse_book()` — low-level

```python
def parse_book(book: list[dict]) -> list[RouteCandidate]:
```

Converts raw book dicts into typed `RouteCandidate` objects. Called automatically by `select()` — you only need this if you want to inspect the parsed candidates yourself.

Handles both camelCase keys (live Paycrest API: `providerId`, `successPercent`, `balanceCurrency`) and snake_case keys (useful for tests and manual fixtures). Malformed entries are silently skipped with a log warning.

#### Example

```python
from paycrest_router import fetch_book, parse_book

book = fetch_book()
candidates = parse_book(book)

print(f"Book has {len(candidates)} entries")
for c in candidates[:3]:
    print(f"  {c.provider_id}: {c.rate} {c.fiat} per {c.token} on {c.network}")
```

---

### 5.5 `filter_eligible()` — low-level

```python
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
```

Applies all hard eligibility gates (see [Section 8](#8-how-the-algorithm-works)) and returns only the providers that can fill the order. Called automatically by `select()`.

Use this directly if you want to see which providers are eligible before ranking.

#### Example

```python
from paycrest_router import fetch_book, parse_book, filter_eligible

book = fetch_book()
candidates = parse_book(book)
eligible = filter_eligible(
    candidates,
    side="sell", token="USDT", fiat="NGN", network="base",
    token_amount=Decimal("100"),
)
print(f"{len(eligible)} providers can fill this order")
```

---

### 5.6 `rank()` — low-level

```python
def rank(
    candidates: list[RouteCandidate],
    side: str,
    config: RoutingConfig | None = None,
) -> list[RouteCandidate]:
```

Sorts a list of candidates best-first. The first element is the optimal provider. Called automatically by `select()`.

See [Section 8](#8-how-the-algorithm-works) for the scoring formula.

#### Example

```python
from paycrest_router import parse_book, filter_eligible, rank

candidates = parse_book(book)
eligible = filter_eligible(candidates, side="sell", token="USDT",
                           fiat="NGN", network="base", token_amount=Decimal("100"))
ranked = rank(eligible, side="sell")

print("Top 3 providers:")
for c in ranked[:3]:
    print(f"  {c.provider_id}: rate={c.rate}, success={c.success_pct}%")
```

---

## 6. Data Types

### 6.1 `RoutingConfig`

```python
from dataclasses import dataclass, field

@dataclass
class RoutingConfig:
    enabled: bool = True
    min_success_pct: float = 90.0
    liquidity_buffer: float = 1.1
    success_exponent: float = 1.0
    provider_denylist: list[str] = field(default_factory=list)
```

All fields are optional — `RoutingConfig()` with no arguments uses the defaults shown above.

#### Fields

**`enabled: bool = True`**

Master on/off switch. When `False`, `select()` immediately returns `None` without looking at the book. Useful if you want to disable smart routing at runtime without changing your code structure.

```python
cfg = RoutingConfig(enabled=False)
result = select(book, ..., config=cfg)
# result is always None
```

---

**`min_success_pct: float = 90.0`**

Minimum historical fill rate (percentage) a provider must have to be considered. Providers with no fill history (`successPercent: null` in the API) are always excluded.

- `90.0` = exclude providers that fail more than 10% of orders
- `95.0` = stricter — only highly reliable providers
- `0.0` = accept any provider that has fill history

```python
# Only use providers with 95%+ success rate
cfg = RoutingConfig(min_success_pct=95.0)
```

---

**`liquidity_buffer: float = 1.1`**

The provider's available balance must be at least `liquidity_buffer × payout_amount`. This guards against race conditions where a provider's balance is consumed between when you query the book and when your order arrives.

- `1.1` = provider must have 10% more than you need (default)
- `1.0` = provider must have exactly enough (no buffer)
- `1.2` = 20% buffer (more conservative)

For **sell** side: buffer applies to the fiat payout (e.g. provider needs ≥ 110,000 NGN if you're selling 100 USDT at 1,000 NGN/USDT).
For **buy** side: buffer applies to the token delivery (e.g. provider needs ≥ 110 USDT if you're buying 100 USDT).

```python
cfg = RoutingConfig(liquidity_buffer=1.2)
```

---

**`success_exponent: float = 1.0`**

Controls the trade-off between rate and reliability in the scoring formula.

- `0.0` = ignore reliability, pick purely on rate
- `1.0` = balanced (default)
- `2.0` = strongly prefer reliable providers even at a worse rate
- `3.0` = very conservative — reliability dominates

See [Section 8](#8-how-the-algorithm-works) for the full formula.

```python
# Prioritize reliability over rate
cfg = RoutingConfig(success_exponent=2.0)

# Prioritize rate (use only if you trust all providers equally)
cfg = RoutingConfig(success_exponent=0.0)
```

---

**`provider_denylist: list[str] = []`**

List of provider IDs to exclude from routing, regardless of their rate or reliability. Use this as a manual circuit breaker if a provider is misbehaving.

```python
cfg = RoutingConfig(provider_denylist=["badProvId", "anotherBadProv"])
```

Provider IDs are the opaque string identifiers from the Paycrest API (e.g. `"gFaEppVt"`, `"kVMyxKfB"`). You can find them by calling `paycrest-router book` and inspecting the output.

---

### 6.2 `RouteCandidate`

A parsed, typed representation of one provider offer from the market book. All fields are read-only (frozen dataclass).

```python
@dataclass(frozen=True)
class RouteCandidate:
    provider_id: str
    side: str
    token: str
    fiat: str
    network: str
    rate: Decimal
    rate_type: str
    min_amount: Decimal
    max_amount: Decimal
    balance: Decimal
    balance_ccy: str
    balance_usd: Decimal
    settled: int
    success_pct: Decimal | None
```

#### Fields

| Field | Type | Description |
|-------|------|-------------|
| `provider_id` | `str` | Opaque provider identifier from Paycrest (e.g. `"gFaEppVt"`). Use this as `destination.providerId` in your order. |
| `side` | `str` | `"sell"` or `"buy"` (lowercased). |
| `token` | `str` | Token symbol (`"USDT"`, `"USDC"`) — uppercased. |
| `fiat` | `str` | Fiat currency code (`"NGN"`, `"KES"`) — uppercased. |
| `network` | `str` | Network identifier (`"base"`, `"arbitrum-one"`) — lowercased. |
| `rate` | `Decimal` | Exchange rate. For **sell**: fiat per token (e.g. 1370 NGN per USDT). For **buy**: fiat per token (e.g. 1392 NGN per USDT you receive). |
| `rate_type` | `str` | `"floating"` (rate can change) or `"fixed"`. |
| `min_amount` | `Decimal` | Minimum order size in **token units** (e.g. `0.5` USDT). |
| `max_amount` | `Decimal` | Maximum order size in **token units** (e.g. `5000` USDT). |
| `balance` | `Decimal` | Provider's available liquidity. For **sell** side: amount in fiat (e.g. 10,000,000 NGN). For **buy** side: amount in token (e.g. 197 USDT). |
| `balance_ccy` | `str` | Currency of `balance` — uppercased. For sell: the fiat (e.g. `"NGN"`). For buy: the token (e.g. `"USDT"`). |
| `balance_usd` | `Decimal` | Balance converted to USD (for tie-breaking; not used in primary scoring). |
| `settled` | `int` | Total number of orders this provider has successfully settled historically. |
| `success_pct` | `Decimal \| None` | Historical fill rate as a percentage (e.g. `Decimal("97.5")`). `None` means no history — provider will never be selected by this engine. |

#### Example: accessing candidate fields

```python
result = select(book, side="sell", token="USDT", fiat="NGN",
                network="base", token_amount=Decimal("100"))

if result:
    c = result.candidate
    print(f"Provider:    {c.provider_id}")
    print(f"Rate:        {c.rate} {c.fiat} per {c.token}")
    print(f"Success:     {c.success_pct}%")
    print(f"Settled:     {c.settled} orders")
    print(f"Min/Max:     {c.min_amount}–{c.max_amount} {c.token}")
    print(f"Balance:     {c.balance} {c.balance_ccy} (${c.balance_usd} USD)")
```

---

### 6.3 `RouteSelection`

```python
@dataclass(frozen=True)
class RouteSelection:
    candidate: RouteCandidate
```

The return type of `select()`. Currently contains only `candidate` — the winning `RouteCandidate`.

```python
result = select(book, ...)
if result:
    winner: RouteCandidate = result.candidate
```

---

### 6.4 `PaycrestFetchError`

```python
class PaycrestFetchError(Exception):
    pass
```

Raised by `fetch_book()` and `fetch_book_async()` when the market book cannot be retrieved after all retries. Possible causes:

- Network error (DNS failure, connection timeout, server down)
- HTTP error status (401 Unauthorized, 429 Rate Limited, 5xx Server Error)
- Unexpected response shape (API changed its format)

The exception message describes the failure. The original exception is attached as `__cause__`.

```python
try:
    book = fetch_book("key")
except PaycrestFetchError as e:
    print(f"Failed: {e}")
    print(f"Caused by: {e.__cause__}")
```

---

## 7. CLI Reference

Install the package and the `paycrest-router` command becomes available. All subcommands output **JSON to stdout** and errors to **stderr**.

No authentication needed — the `/markets` endpoint is public.

---

### 7.1 `paycrest-router select`

Fetch the book and pick the single best provider for a corridor.

```
paycrest-router select [options]
```

#### Required flags

| Flag | Description |
|------|-------------|
| `--side sell\|buy` | `sell` = offramp (crypto → fiat), `buy` = onramp (fiat → crypto) |
| `--token SYMBOL` | `USDT` or `USDC` |
| `--fiat CODE` | Fiat currency: `NGN`, `KES`, `GHS`, `XOF` |
| `--network NAME` | Network: `base`, `arbitrum-one`, `bnb-smart-chain`, `polygon`, `ethereum`, `celo`, `lisk`, `starknet` |
| `--amount N` | Token amount to trade (required for sell; for buy, use `--fiat-amount` instead) |

#### Optional flags

| Flag | Default | Description |
|------|---------|-------------|
| `--fiat-amount N` | — | Fiat amount (buy side alternative to `--amount`) |
| `--min-success-pct N` | `90.0` | Minimum provider success rate (%) |
| `--liquidity-buffer N` | `1.1` | Balance buffer multiplier |
| `--success-exponent N` | `1.0` | Scoring exponent — higher = prefer reliability over rate |
| `--denylist "a,b"` | — | Comma-separated provider IDs to exclude |
| `--base-url URL` | `https://api.paycrest.io/v2` | Override API base URL (e.g. for staging) |
| `--timeout N` | `10.0` | HTTP request timeout in seconds |
| `--retries N` | `2` | Number of HTTP retry attempts |
| `--verbose` | off | Enable debug logging to stderr |

#### Output — provider found

```json
{
  "selected": true,
  "provider_id": "gFaEppVt",
  "rate": "1370.010000000000002",
  "success_pct": "98.12",
  "balance_usd": "2648.0137184115523466",
  "settled": 2769,
  "network": "base"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `selected` | bool | Always `true` when a provider is found |
| `provider_id` | string | Use as `destination.providerId` in your Paycrest order |
| `rate` | string (decimal) | Exchange rate this provider offers |
| `success_pct` | string (decimal) | Provider's historical fill rate as a percentage |
| `balance_usd` | string (decimal) | Provider's available liquidity in USD |
| `settled` | integer | Total orders this provider has settled |
| `network` | string | Network the provider operates on |

#### Output — no eligible provider

```json
{
  "selected": false,
  "provider_id": null,
  "reason": "no_eligible"
}
```

When `selected` is `false`, omit `providerId` from your Paycrest order and let it auto-route.

#### Exit codes

| Code | Meaning |
|------|---------|
| `0` | Success — even if `selected` is `false`, that is a valid result |
| `1` | Bad arguments |
| `2` | Network / API fetch error |

#### Examples

```bash
# Sell 50 USDT for NGN on Base
paycrest-router select --side sell --token USDT --fiat NGN --network base --amount 50

# Buy USDC with 100,000 NGN on Arbitrum
paycrest-router select --side buy --token USDC --fiat NGN --network arbitrum-one --fiat-amount 100000

# Same but only trust providers with 95%+ success rate
paycrest-router select --side sell --token USDT --fiat NGN --network base \
  --amount 100 --min-success-pct 95

# Exclude a specific provider
paycrest-router select --side sell --token USDT --fiat NGN --network base \
  --amount 100 --denylist "kVMyxKfB"

# Sell KES on BNB Smart Chain using a staging API
paycrest-router select --side sell --token USDC --fiat KES --network bnb-smart-chain \
  --amount 200 --base-url https://staging-api.paycrest.io/v2
```

---

### 7.2 `paycrest-router inspect`

Show **all** ranked eligible providers for a corridor, not just the top one. Useful for debugging why a particular provider was or wasn't selected.

```
paycrest-router inspect [same flags as select]
```

#### Output

JSON array, ordered best-first (same ranking as `select` uses internally):

```json
[
  {
    "provider_id": "gFaEppVt",
    "side": "sell",
    "token": "USDT",
    "fiat": "NGN",
    "network": "base",
    "rate": "1370.01",
    "rate_type": "floating",
    "success_pct": "98.12",
    "min_amount": "0.5",
    "max_amount": "5000",
    "balance": "3667499",
    "balance_ccy": "NGN",
    "balance_usd": "2648.01",
    "settled": 2769
  },
  {
    "provider_id": "MKgxdEsQ",
    "side": "sell",
    "token": "USDT",
    "fiat": "NGN",
    "network": "base",
    "rate": "1365",
    "rate_type": "floating",
    "success_pct": "99.38",
    ...
  }
]
```

Returns an empty array `[]` if no providers pass the eligibility gates.

#### Example

```bash
# See all eligible providers for 100 USDT → NGN on Base
paycrest-router inspect --side sell --token USDT --fiat NGN --network base --amount 100
```

---

### 7.3 `paycrest-router book`

Fetch and pretty-print the raw `/markets` order book with no filtering. Useful for exploring available providers, building test fixtures, or debugging eligibility issues.

```
paycrest-router book [--base-url URL] [--timeout N] [--retries N]
```

#### Output

Pretty-printed JSON array of all raw entries from the Paycrest API:

```json
[
  {
    "providerId": "kVMyxKfB",
    "side": "sell",
    "token": "USDT",
    "fiat": "NGN",
    "network": "base",
    "rate": "1379.5",
    "rateType": "floating",
    "min": "0.5",
    "max": "5000",
    "balance": "271146303.27",
    "balanceCurrency": "NGN",
    "balanceUsd": "195773.50",
    "settled": 685,
    "successPercent": "97.58"
  },
  ...
]
```

#### Example

```bash
# Dump book and count entries
paycrest-router book | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d), 'entries')"

# Find all NGN sell providers
paycrest-router book | python3 -c "
import json, sys
book = json.load(sys.stdin)
ngn_sell = [e for e in book if e['fiat']=='NGN' and e['side']=='sell']
for p in ngn_sell:
    print(p['providerId'], p['network'], p['rate'], p.get('successPercent'))
"

# Save a fixture for testing
paycrest-router book > tests/fixtures/book_2026_06_14.json
```

---

## 8. How the Algorithm Works

### Step 1: Parse

`parse_book()` converts each raw dict into a typed `RouteCandidate`. Entries with missing required fields are silently dropped.

### Step 2: Filter (hard gates — all must pass)

`filter_eligible()` applies these checks in order. A provider must pass **all** of them:

**1. Corridor match**
`candidate.side == side AND candidate.token == token AND candidate.network == network AND candidate.fiat == fiat`

**2. Amount range**
`candidate.min_amount ≤ token_amount ≤ candidate.max_amount`

For `buy` side with `fiat_amount` only: `token_amount` is derived as `fiat_amount / candidate.rate`.

**3. Liquidity buffer**
The provider's balance must cover the payout **plus** the buffer:

- **Sell side:** `candidate.balance ≥ (token_amount × candidate.rate) × liquidity_buffer`
  (e.g. selling 100 USDT at 1400 NGN/USDT requires ≥ 154,000 NGN if buffer=1.1)
- **Buy side:** `candidate.balance ≥ token_amount × liquidity_buffer`
  (e.g. buying 100 USDT requires ≥ 110 USDT balance if buffer=1.1)

**4. Balance denomination sanity check**
- Sell side: `candidate.balance_ccy == fiat`
- Buy side: `candidate.balance_ccy == token`

If the API returns a balance in an unexpected currency, the entry is skipped.

**5. Success rate floor**
`candidate.success_pct >= min_success_pct` (inclusive).
Providers with `success_pct = None` (no history) are always excluded.

**6. Denylist**
`candidate.provider_id NOT IN provider_denylist`

### Step 3: Score and Rank

`rank()` sorts the eligible candidates. The score depends on which side:

**Sell side** (you want maximum fiat per token):
```
score = rate × (success_pct / 100) ^ k
```

**Buy side** (you want minimum fiat per token):
```
score = (success_pct / 100) ^ k / rate
```

Where `k = success_exponent`.

**Effect of `k`:**
- `k = 0`: score = `rate` (pure rate, ignore reliability)
- `k = 1`: balanced (default)
- `k = 2`: reliability matters twice as much — a provider with 99% success beats one at 95% even with a slightly worse rate

**Tie-breaking** (when scores are equal):
1. Higher `balance_usd` wins (more liquidity)
2. Higher `settled` count wins (more experience)

### Step 4: Select

The first element of the ranked list is returned as the winner.

---

## 9. Error Handling

### In the engine (`select`, `parse_book`, `filter_eligible`, `rank`)

**These functions never raise.** They are designed for use in critical order-creation paths where an exception would be worse than falling back to auto-routing.

- `select()` catches all internal exceptions and returns `None`
- `parse_book()` skips malformed entries rather than raising
- `filter_eligible()` and `rank()` operate on already-validated data

### In the fetch layer (`fetch_book`, `fetch_book_async`)

These functions **do raise** `PaycrestFetchError`. This is intentional — the caller needs to know the book could not be fetched and decide how to proceed (use a cached book, fall back to auto-routing, retry later).

### Recommended pattern

```python
import logging
from paycrest_router import fetch_book, select, PaycrestFetchError

logger = logging.getLogger(__name__)

def get_best_provider(side, token, fiat, network, amount):
    """Returns provider_id or None (fall back to Paycrest auto-routing)."""
    try:
        book = fetch_book()
    except PaycrestFetchError as e:
        logger.warning("Could not fetch Paycrest market book: %s", e)
        return None   # fall back to auto-routing

    result = select(book, side=side, token=token, fiat=fiat,
                    network=network, token_amount=amount)
    if result is None:
        logger.info("No eligible provider for %s/%s/%s/%s", side, token, fiat, network)
        return None

    logger.info("Selected provider %s (rate=%s, success=%s%%)",
                result.candidate.provider_id, result.candidate.rate,
                result.candidate.success_pct)
    return result.candidate.provider_id
```

---

## 10. Caching

The Paycrest market book changes every few seconds as providers update their rates and balances. This package does **not** cache — you own that layer.

### Recommended caching strategies

**Simple in-memory cache (asyncio):**
```python
import asyncio
import time
from paycrest_router import fetch_book_async

_cache: dict = {"book": None, "fetched_at": 0.0}
_CACHE_TTL = 30.0  # seconds

async def get_book() -> list[dict]:
    now = time.monotonic()
    if _cache["book"] is None or now - _cache["fetched_at"] > _CACHE_TTL:
        _cache["book"] = await fetch_book_async()
        _cache["fetched_at"] = now
    return _cache["book"]
```

**Redis cache:**
```python
import json
import redis

r = redis.Redis()
CACHE_KEY = "paycrest:markets:book"
CACHE_TTL = 30

def get_cached_book() -> list[dict]:
    cached = r.get(CACHE_KEY)
    if cached:
        return json.loads(cached)
    book = fetch_book()
    r.setex(CACHE_KEY, CACHE_TTL, json.dumps(book))
    return book
```

**Order creation: always use a fresh book**

For quote display you can tolerate a 30s cached book. For actual order creation, fetch fresh:

```python
# Quotes: use cached book (fast, slightly stale)
book = await get_book()
result = select(book, ...)
displayed_rate = result.candidate.rate if result else fallback_rate

# Order creation: fetch fresh book (slower, accurate)
fresh_book = await fetch_book_async()
result = select(fresh_book, ...)
provider_id = result.candidate.provider_id if result else None
```

---

## 11. Integration Examples

### FastAPI route handler (async)

```python
from decimal import Decimal
from fastapi import FastAPI, HTTPException
from paycrest_router import fetch_book_async, select, PaycrestFetchError, RoutingConfig

app = FastAPI()

@app.post("/orders/route")
async def route_order(side: str, token: str, fiat: str, network: str, amount: str):
    try:
        book = await fetch_book_async()
    except PaycrestFetchError:
        # Fall back gracefully — auto-routing will handle it
        return {"provider_id": None}

    result = select(
        book,
        side=side, token=token, fiat=fiat, network=network,
        token_amount=Decimal(amount),
        config=RoutingConfig(min_success_pct=95.0),
    )
    return {"provider_id": result.candidate.provider_id if result else None}
```

### Sync script

```python
from decimal import Decimal
from paycrest_router import fetch_book, select

book = fetch_book()

# Route multiple orders with the same book snapshot
orders = [
    ("sell", "USDT", "NGN", "base", Decimal("100")),
    ("sell", "USDC", "NGN", "arbitrum-one", Decimal("500")),
    ("sell", "USDT", "KES", "base", Decimal("200")),
]

for side, token, fiat, network, amount in orders:
    result = select(book, side=side, token=token, fiat=fiat,
                    network=network, token_amount=amount)
    provider = result.candidate.provider_id if result else "auto"
    print(f"{token}→{fiat} on {network}: {provider}")
```

### Inspecting book data for monitoring

```python
from paycrest_router import fetch_book, parse_book

book = fetch_book()
candidates = parse_book(book)

# Count providers per corridor
from collections import Counter
corridors = Counter(f"{c.token}/{c.fiat}/{c.network}" for c in candidates if c.side == "sell")
for corridor, count in corridors.most_common(10):
    print(f"{corridor}: {count} providers")

# Find all providers below 90% success rate
risky = [c for c in candidates if c.success_pct is not None and c.success_pct < 90]
print(f"\nProviders below 90% success: {len(risky)}")
for c in risky:
    print(f"  {c.provider_id} on {c.network}: {c.success_pct}%")
```

### Supported Networks

As of the Paycrest API at time of writing:

| Network ID | Description |
|-----------|-------------|
| `base` | Base (Coinbase L2) |
| `arbitrum-one` | Arbitrum One |
| `bnb-smart-chain` | BNB Smart Chain |
| `polygon` | Polygon |
| `ethereum` | Ethereum mainnet |
| `celo` | Celo |
| `lisk` | Lisk |
| `starknet` | StarkNet |

Use `paycrest-router book` to see which networks have active providers at any given time.
