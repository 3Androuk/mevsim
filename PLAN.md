# mevsim – project plan

An [ABIDES](https://github.com/abides-sim/abides)-style agent-based, discrete-event
simulator for DeFi market microstructure: AMM DEXs, mempools, searchers, block
builders, relays and validators, with bundles and proposer-builder separation (PBS).

## Decisions

| Topic | Decision |
|---|---|
| Language | Pure Python first. Hot paths (state forking, V3 math) are kept isolated so they can move to Rust/PyO3 later if profiling demands it. |
| Execution fidelity | Abstract typed actions with **exact integer math** that copies Solidity (uint256 floor division, Q64.96 for V3). An EVM backend (`pyrevm`) is optional and comes later, behind the same interface. |
| Chain model | **Ethereum L1 with PBS first.** The transaction-ordering rule is a pluggable `OrderingPolicy`, so L2 sequencer models (FCFS, priority-fee, timeboost-style auctions) can be added without a rewrite. |
| RL | **Priority.** A Gymnasium wrapper comes right after the first MEV agents (milestone M3). |
| Licence | MIT, public repository. |

## What carries over from ABIDES

* A **kernel** with one global clock and a priority queue of messages. Agents only talk through
  latency-delayed messages, and each agent can have a compute delay.
* **Latency is first-class**: who sees which transaction or block, and when, is the essence of MEV.
* **An oracle**: the CEX price process, which DEX pools are arbitraged toward. This plays the role
  of ABIDES' fundamental value.
* **Reproducibility**: seeded per-agent RNG streams (keyed by agent name), full event logs and
  tidy metrics tables.

## Architecture

```
core/        Kernel, Agent, latency models, seeded RNG                         [M0 ✅]
chain/       WorldState (balances, nonces, pools), Transaction, actions,
             gas schedule, EIP-1559 base fee, execution & receipts,
             Chain (build_block / append)                                      [M1 ✅]
dex/         Uniswap V2 (exact math) [M1 ✅]; V3 (ticks, Q64.96) [M5];
             later Curve StableSwap, Balancer
mempool/     Mempool (geth-like replacement/pruning), ordering policies        [M1 ✅]
network/     P2P gossip graph, per-node mempool views                          [M3]
pbs/         Bundles, builders, relay, MEV-Boost auction, proposer set         [M4]
oracle/      CEX price processes: GBM, jump-diffusion, historical replay       [M2 ✅]
agents/      Wallet base, noise trader, simple proposer [M1 ✅]; CEX-DEX arbitrageur,
             informed trader [M2 ✅];
             sandwicher, backrunner [M3]; LPs, JIT [M5]; builders, relay [M4]
metrics/     blocks / receipts tables, summaries [M1 ✅]; LVR, markouts, tracking [M2 ✅];
             MEV attribution [M3+]
scenarios/   basic_v2 [M1 ✅], cex_arb_v2 [M2 ✅]
gym/         Gymnasium environments                                            [M3]
```

### Execution model

* A transaction carries a typed `Action` (`Transfer`, `SwapExactIn`, `AddLiquidityV2`,
  `RemoveLiquidityV2`, `CoinbaseTransfer`, …).
* Ethereum gas semantics: validity checks (nonce, fee cap, upfront balance), the full gas limit
  charged up front and the unused part refunded, the base fee burned, the tip paid to the
  coinbase. Reverts still pay gas.
* Actions validate every precondition before mutating, so each action is atomic without a journal.
* `WorldState.fork()` is cheap (flat dict copy). Builders and searchers simulate on forks.
* Block producers broadcast `NewBlock(block, post_state)`. Agents see exactly the state as of
  the blocks they have received, so there is no look-ahead leakage.

### Block lifecycle (target, after M4)

```
user/searcher ──tx──► node mempool ──gossip(latency)──► other nodes
searcher ──bundle──► builder(s)                (private)
user ──private tx──► builder / MEV-Share        (with hints)
builder @ slot t-δ: select txs + bundles → simulate → block + bid
builder ──bid──► relay ──header──► proposer     (highest bid, timing games)
proposer ──signed header──► relay ──block──► network → state committed
```

## Agent catalogue

| Category | Agents |
|---|---|
| Traders | noise/retail (Poisson, slippage tolerance) ✅, informed (trade toward CEX), TWAP/large, aggregator users |
| LPs | passive V2, V3 range LP with rebalancing, JIT liquidity |
| Searchers | CEX-DEX arbitrage, DEX-DEX cyclic arbitrage, backrun, sandwich, (later) liquidations |
| Builders | neutral, vertically integrated, exclusive-orderflow |
| Infrastructure | relay, validators/proposers, gossip nodes |
| Market | CEX price oracle |

## Metrics

MEV extracted by type; how value splits between searchers, builders and proposers; builder market
share; user execution quality and sandwich losses; inclusion delay; revert rate; LP LVR, fees and
impermanent loss; DEX-vs-CEX tracking error; base-fee and tip dynamics.

## Milestones

| # | Scope | Done when |
|---|---|---|
| **M0** ✅ | Kernel, agents, messages, latency, seeded RNG, logging, CI | Deterministic toy simulation |
| **M1** ✅ | Chain state, transactions, gas, EIP-1559, V2 pools, mempool, priority/FIFO block producer, noise traders, metrics, CLI | Noise traders swap on a V2 pool across blocks; tokens are conserved |
| **M2** ✅ | CEX oracle (GBM, jumps, replay), CEX-DEX arbitrageur, informed traders, LVR metric | Pool tracks the CEX, and LVR is measurable |
| **M3** | Gossip network + per-node mempools, sandwich and backrun searchers, priority gas auctions, **Gymnasium env** (RL arbitrageur / searcher) | Measurable sandwich losses; an RL agent trains against the simulator |
| **M4** | PBS: bundles, builders, relay, MEV-Boost auction, proposer set, private orderflow | Value split emerges from the auction |
| **M5** | Uniswap V3 exact math (test vectors from mainnet), range LPs, JIT | V3 quotes match on-chain |
| **M6** | Scenario library, historical replay, notebooks, multi-agent Gym (PettingZoo) | Research notebooks run end to end |
| Later | Curve/Balancer, lending + liquidations, MEV-Share hints, L2 sequencer modes, order-flow auctions, `pyrevm` backend, Rust hot paths | |

## Known simplifications (to revisit)

* One block producer and one mempool (M1). Gossip and PBS arrive in M3–M4.
* A reverted transaction pays the action's full gas cost (real reverts often use less).
* Gas costs are a static table per action type.
* Pools hold native ETH directly (Uniswap-V4 style) instead of WETH.
* There is no background "demand" flow, so with only a few traders the base fee decays toward its floor.
* The arbitrageur sees only the last block's state, not pending mempool transactions
  (public mempool visibility arrives with gossip in M3).
* CEX hedges are instant, at the CEX price at block time, with no CEX inventory limits.
* Competing arbitrageurs use the same bidding rule, so a PGA is a tie broken by arrival order.
  Strategic bidding comes in M3.
* An arbitrageur skips a slot while it still has a transaction pending.

## M2 validation

* Realised LVR from arbitrage flow converges to the theoretical `σ²/8 · V · T` with low fees and fast
  blocks (ratio 0.93–1.08 at 1–5 bps fees and 1–2 s blocks; this is a regression test).
* With 30 bps fees and 12 s blocks, realised LVR falls below theory on average, as the
  fee-aware LVR literature predicts.
* One arbitrageur roughly halves the mean pool-vs-CEX deviation (74 → 42 bps in the default scenario).
  Three identical arbitrageurs produce a PGA where the losers revert and every arbitrageur loses money.
