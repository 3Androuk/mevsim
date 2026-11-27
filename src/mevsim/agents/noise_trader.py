"""Retail noise trader: Poisson arrivals, random side and size, a slippage tolerance."""

from __future__ import annotations

from mevsim.agents.wallet import WalletAgent
from mevsim.chain.actions import SwapExactIn
from mevsim.chain.state import GWEI, NATIVE
from mevsim.dex.uniswap_v2 import BPS, PoolError


class NoiseTrader(WalletAgent):
    def __init__(
        self,
        name: str,
        *,
        rpc: str,
        pool_id: str,
        arrival_rate_per_min: float = 1.0,
        mean_size_frac: float = 0.001,
        slippage_bps: int = 50,
        mean_priority_fee: int = 1 * GWEI,
        priority_fee_sigma: float = 0.5,
        max_balance_frac: float = 0.5,
        deadline_ms: int | None = 60_000,
        **kwargs,
    ) -> None:
        super().__init__(name, rpc=rpc, **kwargs)
        self.pool_id = pool_id
        self.arrival_rate_per_min = arrival_rate_per_min
        self.mean_size_frac = mean_size_frac
        self.slippage_bps = slippage_bps
        self.mean_priority_fee = mean_priority_fee
        self.priority_fee_sigma = priority_fee_sigma
        self.max_balance_frac = max_balance_frac
        self.deadline_ms = deadline_ms

    def _next_arrival(self) -> int:
        mean_ms = 60_000.0 / self.arrival_rate_per_min
        return self.now + max(1, int(self.rng.exponential(mean_ms)))

    def kernel_starting(self, start_time: int) -> None:
        super().kernel_starting(start_time)
        self.set_wakeup(self._next_arrival())

    def wakeup(self, now: int) -> None:
        self.set_wakeup(self._next_arrival())
        if self.view is None:
            return
        pool = self.view.pools[self.pool_id]
        token_in = pool.token0 if self.rng.random() < 0.5 else pool.token1

        size_frac = self.rng.exponential(self.mean_size_frac)
        amount_in = int(pool.reserve_of(token_in) * size_frac)
        balance = self.view.balance_of(self.address, token_in)
        if token_in == NATIVE:
            balance -= 10**17  # keep 0.1 ETH for gas
        amount_in = min(amount_in, int(balance * self.max_balance_frac))
        if amount_in <= 0:
            return
        try:
            quote = pool.get_amount_out(amount_in, token_in)
        except PoolError:
            return
        min_out = quote * (BPS - self.slippage_bps) // BPS
        tip = int(self.mean_priority_fee * self.rng.lognormal(0.0, self.priority_fee_sigma))
        deadline = now + self.deadline_ms if self.deadline_ms is not None else None
        self.submit(
            SwapExactIn(self.pool_id, token_in, amount_in, min_out, deadline=deadline),
            priority_fee=tip,
        )
