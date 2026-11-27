"""Loss-versus-rebalancing (LVR) and DEX-vs-CEX price tracking.

For every successful swap the pool receives ``amount_in`` and pays ``amount_out``.
Valued at the CEX price at block time:

* ``lp_markout = value_in - value_out``: the LP's gain on that swap relative to a
  rebalancing portfolio that makes the same trade at the CEX price. This
  includes the fee.
* ``fee_value = value(amount_in * fee)``.
* ``lvr = fee_value - lp_markout``: the loss to the LP excluding fees.

Summed over a run: ``LP P&L vs. rebalancing = fees - LVR``
(Milionis, Moallemi, Roughgarden & Zhang, 2022).

All monetary columns are in human quote units (e.g. USDC).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from mevsim.chain.chain import Chain
from mevsim.dex.arbitrage import raw_price
from mevsim.dex.uniswap_v2 import BPS
from mevsim.oracle.price import MS_PER_YEAR, PriceOracle


def swap_markouts(
    chain: Chain,
    oracle: PriceOracle,
    *,
    base: str,
    quote: str,
    base_decimals: int,
    quote_decimals: int,
    pool_id: str | None = None,
    labels: dict[str, str] | None = None,
) -> pd.DataFrame:
    labels = labels or {}
    scale = 10**quote_decimals
    rows = []
    for block in chain.blocks:
        p = raw_price(oracle.price(block.timestamp), base_decimals, quote_decimals)

        def value(token: str, amount: float, p: float = p) -> float:
            return amount * p if token == base else float(amount)

        for r in block.receipts:
            if not r.success or r.kind != "swap":
                continue
            lg = r.logs
            if pool_id is not None and lg["pool"] != pool_id:
                continue
            if {lg["token_in"], lg["token_out"]} != {base, quote}:
                continue
            fee_bps = chain.genesis.pools[lg["pool"]].fee_bps
            v_in = value(lg["token_in"], lg["amount_in"])
            v_out = value(lg["token_out"], lg["amount_out"])
            fee = value(lg["token_in"], lg["amount_in"] * fee_bps / BPS)
            rows.append(
                {
                    "block": block.number,
                    "timestamp": block.timestamp,
                    "index": r.index,
                    "sender": r.sender,
                    "label": labels.get(r.sender, "unknown"),
                    "pool": lg["pool"],
                    "token_in": lg["token_in"],
                    "amount_in": lg["amount_in"],
                    "amount_out": lg["amount_out"],
                    "cex_price": oracle.price(block.timestamp),
                    "value_in": v_in / scale,
                    "value_out": v_out / scale,
                    "fee_value": fee / scale,
                    "lp_markout": (v_in - v_out) / scale,
                    "lvr": (fee - (v_in - v_out)) / scale,
                }
            )
    return pd.DataFrame(rows)


def price_tracking(
    chain: Chain,
    oracle: PriceOracle,
    *,
    pool_id: str,
    base: str,
    base_decimals: int,
    quote_decimals: int,
) -> pd.DataFrame:
    """Per block: CEX price at block time vs. pool mid price after the block."""
    rows = []
    pool0 = chain.genesis.pools[pool_id]
    base_is_0 = pool0.token0 == base
    adj = 10**base_decimals / 10**quote_decimals
    for block, pools in zip(chain.blocks, chain.pool_history, strict=True):
        r0, r1 = pools[pool_id]
        r_base, r_quote = (r0, r1) if base_is_0 else (r1, r0)
        pool_px = r_quote / r_base * adj
        cex = oracle.price(block.timestamp)
        rows.append(
            {
                "block": block.number,
                "timestamp": block.timestamp,
                "cex_price": cex,
                "pool_price": pool_px,
                "deviation_bps": math.log(pool_px / cex) * BPS,
            }
        )
    return pd.DataFrame(rows)


def theoretical_lvr(sigma: float, pool_value: float, duration_ms: int) -> float:
    """Continuous-time LVR of a constant-product pool without fees: sigma^2/8 * V * T."""
    return sigma**2 / 8 * pool_value * duration_ms / MS_PER_YEAR


def lvr_summary(markouts: pd.DataFrame) -> dict[str, float]:
    if markouts.empty:
        return {"swaps": 0, "fees": 0.0, "lvr": 0.0, "lp_pnl_vs_rebalancing": 0.0}
    out = {
        "swaps": len(markouts),
        "fees": float(markouts["fee_value"].sum()),
        "lvr": float(markouts["lvr"].sum()),
        "lp_pnl_vs_rebalancing": float(markouts["lp_markout"].sum()),
    }
    for label, g in markouts.groupby("label"):
        out[f"lvr.{label}"] = float(g["lvr"].sum())
        out[f"fees.{label}"] = float(g["fee_value"].sum())
    return out


def tracking_summary(tracking: pd.DataFrame) -> dict[str, float]:
    if tracking.empty:
        return {}
    dev = tracking["deviation_bps"].abs()
    return {
        "mean_abs_deviation_bps": float(dev.mean()),
        "median_abs_deviation_bps": float(dev.median()),
        "p95_abs_deviation_bps": float(np.percentile(dev, 95)),
    }
