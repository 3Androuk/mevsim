"""Uniswap V2 constant-product pool with exact integer math.

The arithmetic mirrors ``UniswapV2Pair`` / ``UniswapV2Library`` (floor division on
uint256 values), so quotes match the on-chain contracts bit for bit. The fee is
expressed in basis points; ``fee_bps=30`` reproduces the canonical 997/1000 formula.

The pool only does math and bookkeeping of its own reserves. Moving tokens between
users and the pool is the job of the actions in ``mevsim.chain.actions``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MINIMUM_LIQUIDITY = 1_000
BPS = 10_000
ZERO_ADDRESS = "0x0"


class PoolError(Exception):
    """Raised for operations the on-chain contract would revert on."""


@dataclass
class UniswapV2Pool:
    pool_id: str
    token0: str
    token1: str
    reserve0: int = 0
    reserve1: int = 0
    total_supply: int = 0
    fee_bps: int = 30

    kind = "uniswap_v2"

    @property
    def lp_token(self) -> str:
        return f"LP:{self.pool_id}"

    @property
    def tokens(self) -> tuple[str, str]:
        return (self.token0, self.token1)

    def copy(self) -> UniswapV2Pool:
        return UniswapV2Pool(
            self.pool_id,
            self.token0,
            self.token1,
            self.reserve0,
            self.reserve1,
            self.total_supply,
            self.fee_bps,
        )

    # ---------------------------------------------------------------- helpers
    def _orient(self, token_in: str) -> tuple[int, int]:
        if token_in == self.token0:
            return self.reserve0, self.reserve1
        if token_in == self.token1:
            return self.reserve1, self.reserve0
        raise PoolError(f"token {token_in!r} not in pool {self.pool_id}")

    def other(self, token: str) -> str:
        if token == self.token0:
            return self.token1
        if token == self.token1:
            return self.token0
        raise PoolError(f"token {token!r} not in pool {self.pool_id}")

    def reserve_of(self, token: str) -> int:
        return self._orient(token)[0]

    # ------------------------------------------------------------------ quotes
    def get_amount_out(self, amount_in: int, token_in: str) -> int:
        if amount_in <= 0:
            raise PoolError("INSUFFICIENT_INPUT_AMOUNT")
        reserve_in, reserve_out = self._orient(token_in)
        if reserve_in <= 0 or reserve_out <= 0:
            raise PoolError("INSUFFICIENT_LIQUIDITY")
        amount_in_with_fee = amount_in * (BPS - self.fee_bps)
        numerator = amount_in_with_fee * reserve_out
        denominator = reserve_in * BPS + amount_in_with_fee
        return numerator // denominator

    def get_amount_in(self, amount_out: int, token_out: str) -> int:
        if amount_out <= 0:
            raise PoolError("INSUFFICIENT_OUTPUT_AMOUNT")
        reserve_out, reserve_in = self._orient(token_out)
        if reserve_in <= 0 or reserve_out <= 0 or amount_out >= reserve_out:
            raise PoolError("INSUFFICIENT_LIQUIDITY")
        numerator = reserve_in * amount_out * BPS
        denominator = (reserve_out - amount_out) * (BPS - self.fee_bps)
        return numerator // denominator + 1

    def spot_price(self, base: str) -> float:
        """Raw (not decimal-adjusted) price of ``base`` in units of the other token."""
        r_base, r_quote = self._orient(base)
        return r_quote / r_base if r_base else float("nan")

    def quote(self, amount_a: int, token_a: str) -> int:
        """UniswapV2Library.quote: equivalent amount of the other token at current ratio."""
        reserve_a, reserve_b = self._orient(token_a)
        if amount_a <= 0:
            raise PoolError("INSUFFICIENT_AMOUNT")
        if reserve_a <= 0 or reserve_b <= 0:
            raise PoolError("INSUFFICIENT_LIQUIDITY")
        return amount_a * reserve_b // reserve_a

    # --------------------------------------------------------------- mutation
    def swap_exact_in(self, amount_in: int, token_in: str) -> int:
        amount_out = self.get_amount_out(amount_in, token_in)
        if amount_out <= 0:
            raise PoolError("INSUFFICIENT_OUTPUT_AMOUNT")
        if token_in == self.token0:
            self.reserve0 += amount_in
            self.reserve1 -= amount_out
        else:
            self.reserve1 += amount_in
            self.reserve0 -= amount_out
        return amount_out

    def optimal_deposit(
        self, amount0_desired: int, amount1_desired: int, amount0_min: int = 0, amount1_min: int = 0
    ) -> tuple[int, int]:
        """UniswapV2Router02._addLiquidity: amounts actually deposited."""
        if self.reserve0 == 0 and self.reserve1 == 0:
            return amount0_desired, amount1_desired
        amount1_optimal = self.quote(amount0_desired, self.token0)
        if amount1_optimal <= amount1_desired:
            if amount1_optimal < amount1_min:
                raise PoolError("INSUFFICIENT_B_AMOUNT")
            return amount0_desired, amount1_optimal
        amount0_optimal = self.quote(amount1_desired, self.token1)
        assert amount0_optimal <= amount0_desired
        if amount0_optimal < amount0_min:
            raise PoolError("INSUFFICIENT_A_AMOUNT")
        return amount0_optimal, amount1_desired

    def preview_mint(self, amount0: int, amount1: int) -> int:
        if self.total_supply == 0:
            liquidity = math.isqrt(amount0 * amount1) - MINIMUM_LIQUIDITY
        else:
            liquidity = min(
                amount0 * self.total_supply // self.reserve0,
                amount1 * self.total_supply // self.reserve1,
            )
        if liquidity <= 0:
            raise PoolError("INSUFFICIENT_LIQUIDITY_MINTED")
        return liquidity

    def mint(self, amount0: int, amount1: int) -> tuple[int, int]:
        """Add reserves and mint LP shares.

        Returns ``(liquidity_to_provider, liquidity_locked)``; the latter is the
        MINIMUM_LIQUIDITY permanently locked on the very first mint.
        """
        liquidity = self.preview_mint(amount0, amount1)
        locked = MINIMUM_LIQUIDITY if self.total_supply == 0 else 0
        self.total_supply += liquidity + locked
        self.reserve0 += amount0
        self.reserve1 += amount1
        return liquidity, locked

    def preview_burn(self, liquidity: int) -> tuple[int, int]:
        if liquidity <= 0 or liquidity > self.total_supply:
            raise PoolError("INSUFFICIENT_LIQUIDITY_BURNED")
        amount0 = liquidity * self.reserve0 // self.total_supply
        amount1 = liquidity * self.reserve1 // self.total_supply
        if amount0 <= 0 or amount1 <= 0:
            raise PoolError("INSUFFICIENT_LIQUIDITY_BURNED")
        return amount0, amount1

    def burn(self, liquidity: int) -> tuple[int, int]:
        amount0, amount1 = self.preview_burn(liquidity)
        self.total_supply -= liquidity
        self.reserve0 -= amount0
        self.reserve1 -= amount1
        return amount0, amount1

    @property
    def k(self) -> int:
        return self.reserve0 * self.reserve1
