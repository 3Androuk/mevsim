"""Informed trader: observes a noisy CEX price and trades the pool toward it.

Unlike the arbitrageur it does not optimise size or bid aggressively. It is slower,
retail-like flow that happens to be directionally right, and it competes with
arbitrageurs for the same mispricing.
"""

from __future__ import annotations

import math

from mevsim.agents.wallet import WalletAgent
from mevsim.chain.actions import SwapExactIn
from mevsim.chain.state import GWEI, NATIVE
from mevsim.dex.arbitrage import find_arbitrage, human_pool_price, raw_price
from mevsim.dex.uniswap_v2 import BPS, PoolError
from mevsim.oracle.price import PriceOracle


class InformedTrader(WalletAgent):
    def __init__(
        self,
        name: str,
        *,
        rpc: str,
        pool_id: str,
        base: str,
        quote: str,
        base_decimals: int,
        quote_decimals: int,
        oracle: PriceOracle,
        arrival_rate_per_min: float = 0.5,
        signal_noise_bps: float = 10.0,
        threshold_bps: float = 40.0,
        fill_frac: tuple[float, float] = (0.2, 0.8),
        slippage_bps: int = 50,
        mean_priority_fee: int = 1 * GWEI,
        max_balance_frac: float = 0.5,
        **kwargs,
    ) -> None:
        super().__init__(name, rpc=rpc, **kwargs)
        self.pool_id = pool_id
        self.base, self.quote = base, quote
        self.base_decimals, self.quote_decimals = base_decimals, quote_decimals
        self.oracle = oracle
        self.arrival_rate_per_min = arrival_rate_per_min
        self.signal_noise_bps = signal_noise_bps
        self.threshold_bps = threshold_bps
        self.fill_frac = fill_frac
        self.slippage_bps = slippage_bps
        self.mean_priority_fee = mean_priority_fee
        self.max_balance_frac = max_balance_frac

    def _next_arrival(self) -> int:
        return self.now + max(1, int(self.rng.exponential(60_000.0 / self.arrival_rate_per_min)))

    def kernel_starting(self, start_time: int) -> None:
        super().kernel_starting(start_time)
        self.set_wakeup(self._next_arrival())

    def wakeup(self, now: int) -> None:
        self.set_wakeup(self._next_arrival())
        if self.view is None:
            return
        pool = self.view.pools[self.pool_id]
        signal = self.oracle.price(now) * math.exp(
            self.rng.normal(0.0, self.signal_noise_bps / BPS)
        )
        pool_px = human_pool_price(pool, self.base, self.base_decimals, self.quote_decimals)
        if abs(math.log(pool_px / signal)) * BPS < self.threshold_bps:
            return
        opp = find_arbitrage(
            pool, self.base, self.quote, raw_price(signal, self.base_decimals, self.quote_decimals)
        )
        if opp is None:
            return
        amount = int(opp.amount_in * self.rng.uniform(*self.fill_frac))
        balance = self.view.balance_of(self.address, opp.token_in)
        if opp.token_in == NATIVE:
            balance -= 10**17
        amount = min(amount, int(balance * self.max_balance_frac))
        if amount <= 0:
            return
        try:
            quote = pool.get_amount_out(amount, opp.token_in)
        except PoolError:
            return
        tip = int(self.mean_priority_fee * self.rng.lognormal(0.0, 0.5))
        self.submit(
            SwapExactIn(
                self.pool_id,
                opp.token_in,
                amount,
                quote * (BPS - self.slippage_bps) // BPS,
                deadline=now + 60_000,
            ),
            priority_fee=tip,
        )
