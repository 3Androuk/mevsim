"""Turn a finished simulation into tidy pandas tables."""

from __future__ import annotations

import pandas as pd

from mevsim.chain.chain import Chain
from mevsim.chain.state import GWEI


def blocks_frame(chain: Chain) -> pd.DataFrame:
    rows = []
    for b, pools in zip(chain.blocks, chain.pool_history, strict=True):
        row = {
            "number": b.number,
            "slot": b.slot,
            "timestamp": b.timestamp,
            "proposer": b.proposer,
            "builder": b.builder,
            "n_txs": len(b.transactions),
            "n_reverted": sum(not r.success for r in b.receipts),
            "gas_used": b.gas_used,
            "gas_used_frac": b.gas_used / b.gas_limit,
            "base_fee_gwei": b.base_fee / GWEI,
            "priority_fees_eth": b.priority_fees / 1e18,
            "burned_eth": b.burned / 1e18,
        }
        for pid, (r0, r1) in pools.items():
            row[f"{pid}.reserve0"] = r0
            row[f"{pid}.reserve1"] = r1
        rows.append(row)
    return pd.DataFrame(rows)


def receipts_frame(chain: Chain) -> pd.DataFrame:
    rows = []
    for b in chain.blocks:
        for tx, r in zip(b.transactions, b.receipts, strict=True):
            row = {
                "block": b.number,
                "index": r.index,
                "tx_hash": r.tx_hash,
                "sender": r.sender,
                "nonce": r.nonce,
                "kind": r.kind,
                "success": r.success,
                "revert_reason": r.revert_reason,
                "gas_used": r.gas_used,
                "effective_gas_price_gwei": r.effective_gas_price / GWEI,
                "tip_gwei": r.priority_fee_per_gas / GWEI,
                "fee_eth": r.fee_paid / 1e18,
                "created_at": tx.created_at,
                "included_at": b.timestamp,
                "inclusion_delay_ms": b.timestamp - tx.created_at,
            }
            for k, v in r.logs.items():
                row[f"log.{k}"] = v
            rows.append(row)
    return pd.DataFrame(rows)


def summary(chain: Chain) -> dict[str, float]:
    blocks = blocks_frame(chain)
    receipts = receipts_frame(chain)
    if receipts.empty:
        return {"blocks": len(blocks), "txs": 0}
    return {
        "blocks": len(blocks),
        "txs": len(receipts),
        "revert_rate": float(1 - receipts["success"].mean()),
        "mean_txs_per_block": float(blocks["n_txs"].mean()),
        "mean_base_fee_gwei": float(blocks["base_fee_gwei"].mean()),
        "final_base_fee_gwei": float(blocks["base_fee_gwei"].iloc[-1]),
        "median_inclusion_delay_s": float(receipts["inclusion_delay_ms"].median() / 1000),
        "total_priority_fees_eth": float(blocks["priority_fees_eth"].sum()),
        "total_burned_eth": float(blocks["burned_eth"].sum()),
    }
