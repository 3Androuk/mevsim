"""Scenario: ETH/USDC V2 pool next to a CEX, with arbitrageurs (milestone M2).

* The CEX price follows GBM, or a jump-diffusion with ``oracle="jump"``.
* CEX-DEX arbitrageurs re-align the pool each slot and bid a share of their surplus
  as priority fee. With ``n_arbs > 1`` they compete in a priority gas auction.
* Informed traders trade toward a noisy CEX signal. Noise traders provide
  uninformed flow.

The headline outputs are pool-vs-CEX tracking error and LVR (realised vs. the
``sigma^2/8`` benchmark).
"""

from __future__ import annotations

from mevsim.agents import CexDexArbitrageur, InformedTrader, NoiseTrader, SimpleProposerAgent
from mevsim.chain import GWEI, Chain, ChainParams
from mevsim.chain.state import NATIVE
from mevsim.core import JitterLatency, Kernel, derive_rng
from mevsim.mempool import PriorityFeeOrdering
from mevsim.oracle import GBM, JumpDiffusion
from mevsim.scenarios.common import POOL_ID, USDC, Simulation, eth_usdc_genesis, fund


def build(
    *,
    seed: int = 0,
    duration_s: int = 3600,
    n_noise: int = 20,
    n_informed: int = 5,
    n_arbs: int = 1,
    eth_price: float = 3000.0,
    pool_eth: float = 1_000.0,
    fee_bps: int = 30,
    sigma: float = 0.8,
    oracle: str = "gbm",
    trader_eth: float = 50.0,
    arb_eth: float = 2_000.0,
    noise_rate_per_min: float = 1.0,
    informed_rate_per_min: float = 0.5,
    arb_lead_ms: int = 1_000,
    arb_bid_fraction: float = 0.5,
    arb_cex_fee_bps: float = 5.0,
    slot_time_ms: int = 12_000,
) -> Simulation:
    state = eth_usdc_genesis(eth_price, pool_eth, fee_bps=fee_bps)
    params = ChainParams(slot_time_ms=slot_time_ms, initial_base_fee=10 * GWEI)
    chain = Chain(state, params)
    kernel = Kernel(
        stop_time=duration_s * 1000,
        seed=seed,
        latency=JitterLatency(base_ms=50, jitter_scale_ms=30),
    )

    rng = derive_rng(seed, "__oracle__")
    if oracle == "gbm":
        cex = GBM(eth_price, sigma, rng)
    elif oracle == "jump":
        cex = JumpDiffusion(eth_price, sigma, rng)
    else:
        raise ValueError(f"unknown oracle {oracle!r}")

    pair = dict(
        pool_id=POOL_ID,
        base=NATIVE,
        quote=USDC.symbol,
        base_decimals=18,
        quote_decimals=USDC.decimals,
        oracle=cex,
        gas_schedule=params.gas_schedule,
    )

    kernel.add_agent(SimpleProposerAgent("validator", chain, ordering=PriorityFeeOrdering()))
    for i in range(n_arbs):
        name = f"arb{i}"
        fund(state, name, arb_eth, arb_eth * eth_price)
        kernel.add_agent(
            CexDexArbitrageur(
                name,
                rpc="validator",
                slot_time_ms=slot_time_ms,
                lead_ms=arb_lead_ms,
                bid_fraction=arb_bid_fraction,
                cex_fee_bps=arb_cex_fee_bps,
                **pair,
            )
        )
    for i in range(n_informed):
        name = f"informed{i}"
        fund(state, name, trader_eth, trader_eth * eth_price)
        kernel.add_agent(
            InformedTrader(
                name, rpc="validator", arrival_rate_per_min=informed_rate_per_min, **pair
            )
        )
    for i in range(n_noise):
        name = f"noise{i}"
        fund(state, name, trader_eth, trader_eth * eth_price)
        kernel.add_agent(
            NoiseTrader(
                name,
                rpc="validator",
                pool_id=POOL_ID,
                arrival_rate_per_min=noise_rate_per_min,
                gas_schedule=params.gas_schedule,
            )
        )
    sigma_known = sigma if oracle == "gbm" else None
    return Simulation(kernel, chain, oracle=cex, sigma=sigma_known)
