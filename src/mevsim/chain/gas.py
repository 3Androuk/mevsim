"""Gas schedule and EIP-1559 base fee dynamics."""

from __future__ import annotations

from dataclasses import dataclass

BASE_FEE_MAX_CHANGE_DENOMINATOR = 8


@dataclass(frozen=True)
class GasSchedule:
    """Approximate gas cost per abstract action (calibrated to mainnet averages)."""

    intrinsic: int = 21_000
    transfer_native: int = 21_000
    transfer_erc20: int = 52_000
    v2_swap: int = 110_000
    v2_add_liquidity: int = 150_000
    v2_remove_liquidity: int = 130_000
    coinbase_transfer: int = 9_000


def next_base_fee(parent_base_fee: int, parent_gas_used: int, parent_gas_target: int) -> int:
    """Exact EIP-1559 base fee update rule."""
    if parent_gas_used == parent_gas_target:
        return parent_base_fee
    if parent_gas_used > parent_gas_target:
        delta = (
            parent_base_fee
            * (parent_gas_used - parent_gas_target)
            // parent_gas_target
            // BASE_FEE_MAX_CHANGE_DENOMINATOR
        )
        return parent_base_fee + max(delta, 1)
    delta = (
        parent_base_fee
        * (parent_gas_target - parent_gas_used)
        // parent_gas_target
        // BASE_FEE_MAX_CHANGE_DENOMINATOR
    )
    return max(parent_base_fee - delta, 0)
