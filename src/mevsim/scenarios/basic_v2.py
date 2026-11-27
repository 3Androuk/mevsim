"""Scenario: retail noise traders on a single ETH/USDC Uniswap V2 pool (milestone M1).

One block producer with priority-fee ordering, N noise traders, jittery network
latency. There is no arbitrageur yet, so the pool price does a random walk driven
purely by order flow.
"""

from __future__ import annotations

from dataclasses import dataclass

from mevsim.agents import NoiseTrader, SimpleProposerAgent
from mevsim.chain import ETHER, GWEI, Chain, ChainParams, Token, WorldState
from mevsim.chain.state import NATIVE
from mevsim.core import JitterLatency, Kernel
from mevsim.dex import UniswapV2Pool
from mevsim.mempool import FifoOrdering, PriorityFeeOrdering

USDC = Token("USDC", 6)
POOL_ID = "ETH-USDC"


@dataclass
class Simulation:
    kernel: Kernel
    chain: Chain

    def run(self) -> Simulation:
        self.kernel.run()
        return self


def build(
    *,
    seed: int = 0,
    duration_s: int = 3600,
    n_traders: int = 20,
    eth_price: float = 3000.0,
    pool_eth: float = 1_000.0,
    trader_eth: float = 50.0,
    arrival_rate_per_min: float = 1.0,
    ordering: str = "priority",
    slot_time_ms: int = 12_000,
) -> Simulation:
    state = WorldState()
    state.register_token(USDC)
    state.add_pool(UniswapV2Pool(POOL_ID, NATIVE, USDC.symbol))
    state.seed_liquidity(
        POOL_ID, "genesis_lp", int(pool_eth * ETHER), USDC.units(pool_eth * eth_price)
    )

    params = ChainParams(slot_time_ms=slot_time_ms, initial_base_fee=10 * GWEI)
    chain = Chain(state, params)
    kernel = Kernel(
        stop_time=duration_s * 1000,
        seed=seed,
        latency=JitterLatency(base_ms=50, jitter_scale_ms=30),
    )

    policy = PriorityFeeOrdering() if ordering == "priority" else FifoOrdering()
    kernel.add_agent(SimpleProposerAgent("validator", chain, ordering=policy))
    for i in range(n_traders):
        name = f"noise{i}"
        state.credit(name, NATIVE, int(trader_eth * ETHER))
        state.credit(name, USDC.symbol, USDC.units(trader_eth * eth_price))
        kernel.add_agent(
            NoiseTrader(
                name,
                rpc="validator",
                pool_id=POOL_ID,
                arrival_rate_per_min=arrival_rate_per_min,
                gas_schedule=params.gas_schedule,
            )
        )
    return Simulation(kernel, chain)
