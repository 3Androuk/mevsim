# mevsim

An [ABIDES](https://github.com/abides-sim/abides)-style agent-based, discrete-event simulator
for **DeFi market microstructure**: AMM DEXs (Uniswap), a mempool, searchers, block builders,
relays and validators, with bundles and proposer-builder separation.

> Status: early. Milestones **M0–M2** are done: the kernel, chain, gas and EIP-1559, Uniswap V2,
> the mempool, a block producer, a CEX price oracle, CEX-DEX arbitrageurs, informed and noise
> traders, and LVR metrics. See [PLAN.md](PLAN.md) for the roadmap
> (CEX-DEX arbitrage, sandwiches, PBS, Uniswap V3, Gym environments).

## Quick start

```bash
uv sync
uv run mevsim run basic_v2 --seed 1 --duration 3600 --out results/
uv run mevsim run cex_arb_v2 --seed 1 -p sigma=1.0 -p n_arbs=2 --out results/
uv run pytest
```

From Python:

```python
from mevsim.scenarios import basic_v2
from mevsim.metrics import blocks_frame, receipts_frame, summary

sim = basic_v2.build(seed=1, duration_s=3600, n_traders=20).run()
print(summary(sim.chain))
blocks = blocks_frame(sim.chain)  # one row per block: gas, base fee, tips, pool reserves
receipts = receipts_frame(sim.chain)  # one row per tx: status, revert reason, swap amounts, delay
```

## Concepts

| ABIDES | mevsim |
|---|---|
| Kernel, messages with latency | `core.Kernel`, `core.Agent`, `core.latency` (same idea, integer ms clock) |
| Exchange agent + order book | `chain.Chain` + `WorldState` + `dex.UniswapV2Pool`, reached through transactions |
| Orders | `chain.Transaction` carrying an `Action` (`SwapExactIn`, `AddLiquidityV2`, …) |
| Fundamental-value oracle | `oracle.GBM`, `JumpDiffusion`, `HistoricalReplay`: the CEX price |
| Trading agents | `NoiseTrader`, `InformedTrader`, `CexDexArbitrageur`; sandwichers, LPs and builders on the roadmap |

Key design points:

* **Exact integer math** copied from the Solidity contracts, so V2 quotes match the on-chain ones.
* **Ethereum gas semantics**: EIP-1559 base fee, tips paid to the coinbase, the base fee burned,
  reverts still paying gas.
* **Pluggable ordering** (`mempool.ordering`): priority-fee (L1) or FIFO (L2-style sequencer).
  PBS builders plug into the same place.
* **Cheap state forks**, so builders and searchers can simulate candidate blocks and bundles.
* **Deterministic**: per-agent RNG streams keyed by seed and agent name.

## LVR and price tracking

With an oracle in the scenario, `sim.summary()` also reports:

* **tracking**: the pool price vs. the CEX price after each block (mean, median and p95 absolute deviation in bps),
* **lvr**: fees, realised LVR and LP P&L vs. rebalancing, broken down by agent type, plus the
  theoretical `σ²/8 · V · T` benchmark,
* **arbitrageurs**: fills, reverts, P&L, gas and tips for each arbitrageur.

`sim.markouts()` gives a per-swap table (value in and out at the CEX price, fee, LP markout, LVR), and
`sim.tracking()` gives a per-block table of the deviation.

## Writing an agent

```python
from mevsim.agents import WalletAgent
from mevsim.chain import SwapExactIn, GWEI


class Buyer(WalletAgent):
    def on_new_block(self, now, msg):
        pool = msg.state.pools["ETH-USDC"]
        if pool.spot_price("ETH") < 2900e6 / 1e18:  # raw units: USDC per wei
            self.submit(SwapExactIn("ETH-USDC", "USDC", 1_000 * 10**6), priority_fee=2 * GWEI)
```

## Licence

MIT
