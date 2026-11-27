"""Shared scenario building blocks: genesis state and the ``Simulation`` wrapper."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from mevsim.chain import ETHER, Chain, Token, WorldState
from mevsim.chain.state import NATIVE
from mevsim.core import Kernel
from mevsim.dex import UniswapV2Pool
from mevsim.dex.arbitrage import raw_price
from mevsim.metrics import (
    lvr_summary,
    price_tracking,
    summary,
    swap_markouts,
    theoretical_lvr,
    tracking_summary,
)
from mevsim.oracle import PriceOracle

USDC = Token("USDC", 6)
POOL_ID = "ETH-USDC"


def eth_usdc_genesis(eth_price: float, pool_eth: float, fee_bps: int = 30) -> WorldState:
    state = WorldState()
    state.register_token(USDC)
    state.add_pool(UniswapV2Pool(POOL_ID, NATIVE, USDC.symbol, fee_bps=fee_bps))
    state.seed_liquidity(
        POOL_ID, "genesis_lp", int(pool_eth * ETHER), USDC.units(pool_eth * eth_price)
    )
    return state


def fund(state: WorldState, address: str, eth: float, usdc: float) -> None:
    state.credit(address, NATIVE, int(eth * ETHER))
    state.credit(address, USDC.symbol, USDC.units(usdc))


@dataclass
class Simulation:
    kernel: Kernel
    chain: Chain
    oracle: PriceOracle | None = None
    #: annualised vol of the oracle, if known (for theoretical LVR)
    sigma: float | None = None
    pool_id: str = POOL_ID
    base: str = NATIVE
    quote: str = USDC.symbol
    params: dict[str, Any] = field(default_factory=dict)

    def run(self) -> Simulation:
        self.kernel.run()
        return self

    # ------------------------------------------------------------ analytics
    def labels(self) -> dict[str, str]:
        return {a.address: type(a).__name__ for a in self.kernel.agents}

    def _decimals(self) -> tuple[int, int]:
        tokens = self.chain.genesis.tokens
        return tokens[self.base].decimals, tokens[self.quote].decimals

    def markouts(self) -> pd.DataFrame:
        bd, qd = self._decimals()
        return swap_markouts(
            self.chain,
            self.oracle,
            base=self.base,
            quote=self.quote,
            base_decimals=bd,
            quote_decimals=qd,
            pool_id=self.pool_id,
            labels=self.labels(),
        )

    def tracking(self) -> pd.DataFrame:
        bd, qd = self._decimals()
        return price_tracking(
            self.chain,
            self.oracle,
            pool_id=self.pool_id,
            base=self.base,
            base_decimals=bd,
            quote_decimals=qd,
        )

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {"chain": summary(self.chain)}
        if self.oracle is None:
            return out
        out["tracking"] = tracking_summary(self.tracking())
        lvr = lvr_summary(self.markouts())
        if self.sigma is not None:
            bd, qd = self._decimals()
            pool = self.chain.genesis.pools[self.pool_id]
            p0 = raw_price(self.oracle.price(0), bd, qd)
            value = (pool.reserve_of(self.base) * p0 + pool.reserve_of(self.quote)) / 10**qd
            duration = self.kernel.stop_time - self.kernel.start_time
            lvr["theoretical_lvr_no_fees"] = theoretical_lvr(self.sigma, value, duration)
        out["lvr"] = lvr
        arbs = {
            a.name: a.stats()
            for a in self.kernel.agents
            if hasattr(a, "stats") and callable(a.stats)
        }
        if arbs:
            out["arbitrageurs"] = arbs
        return out
