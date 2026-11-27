"""Arbitrage math for constant-product pools against an external (CEX) price.

Prices handed to these functions are *raw*: units of the output token's base units
per base unit of the input token. Use ``raw_price`` to convert from a human price.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from mevsim.dex.uniswap_v2 import BPS, PoolError, UniswapV2Pool


def raw_price(human_price: float, base_decimals: int, quote_decimals: int) -> float:
    """Human price (quote per 1 base) -> quote base-units per base base-unit."""
    return human_price * 10**quote_decimals / 10**base_decimals


def human_pool_price(
    pool: UniswapV2Pool, base: str, base_decimals: int, quote_decimals: int
) -> float:
    """Pool mid price of ``base`` in human quote units."""
    return pool.spot_price(base) * 10**base_decimals / 10**quote_decimals


def optimal_amount_in(reserve_in: int, reserve_out: int, price_in: float, fee_bps: int) -> int:
    """Profit-maximising input for selling the input token into the pool.

    ``price_in`` is the external value of one raw unit of the input token, in raw
    units of the output token. Maximises ``amount_out(a) - a * price_in``. The result
    moves the pool's fee-adjusted marginal price onto ``price_in``. Returns 0 if
    selling the input token is not profitable.
    """
    if price_in <= 0 or reserve_in <= 0 or reserve_out <= 0:
        return 0
    gamma = (BPS - fee_bps) / BPS
    a = (math.sqrt(reserve_in * reserve_out * gamma / price_in) - reserve_in) / gamma
    return max(0, int(a))


@dataclass(frozen=True)
class ArbOpportunity:
    token_in: str
    token_out: str
    amount_in: int
    amount_out: int
    #: gross profit in raw quote units, valued at the external price, before gas and fees
    gross_profit_quote: float


def find_arbitrage(
    pool: UniswapV2Pool, base: str, quote: str, price_raw: float
) -> ArbOpportunity | None:
    """Best single-swap arbitrage against an external price of ``base`` in ``quote`` (raw)."""
    r_base, r_quote = pool.reserve_of(base), pool.reserve_of(quote)
    # Option 1: sell base into the pool (pool overprices base).
    a = optimal_amount_in(r_base, r_quote, price_raw, pool.fee_bps)
    if a > 0:
        try:
            out = pool.get_amount_out(a, base)
        except PoolError:
            return None
        gross = out - a * price_raw
        return ArbOpportunity(base, quote, a, out, gross) if gross > 0 else None
    # Option 2: sell quote into the pool (pool underprices base).
    a = optimal_amount_in(r_quote, r_base, 1.0 / price_raw, pool.fee_bps)
    if a > 0:
        try:
            out = pool.get_amount_out(a, quote)
        except PoolError:
            return None
        gross = out * price_raw - a
        return ArbOpportunity(quote, base, a, out, gross) if gross > 0 else None
    return None
