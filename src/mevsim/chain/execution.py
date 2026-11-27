"""Transaction execution with Ethereum gas semantics.

* Validity (nonce, fee cap vs. base fee, upfront balance) is checked first. Invalid
  transactions cannot be included in a block at all.
* ``gas_limit * effective_gas_price`` is charged up front, the action runs, and
  unused gas is refunded. A reverted action still pays for the gas it used.
* The base fee portion is burned. The priority fee goes to the block's coinbase.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mevsim.chain.gas import GasSchedule
from mevsim.chain.state import NATIVE, Revert, WorldState
from mevsim.chain.transaction import Transaction


class InvalidTransaction(Exception):
    pass


@dataclass(frozen=True)
class BlockContext:
    number: int
    timestamp: int
    base_fee: int
    coinbase: str
    gas_limit: int


@dataclass
class Receipt:
    tx_hash: str
    sender: str
    nonce: int
    kind: str
    success: bool
    gas_used: int
    effective_gas_price: int
    priority_fee_per_gas: int
    revert_reason: str | None = None
    logs: dict[str, Any] = field(default_factory=dict)
    block_number: int = -1
    index: int = -1

    @property
    def fee_paid(self) -> int:
        return self.gas_used * self.effective_gas_price

    @property
    def tip_paid(self) -> int:
        return self.gas_used * self.priority_fee_per_gas


def validate(state: WorldState, tx: Transaction, ctx: BlockContext, schedule: GasSchedule) -> None:
    expected = state.nonce_of(tx.sender)
    if tx.nonce != expected:
        raise InvalidTransaction(f"nonce {tx.nonce} != expected {expected}")
    if tx.max_priority_fee_per_gas > tx.max_fee_per_gas:
        raise InvalidTransaction("priority fee exceeds max fee")
    if tx.max_fee_per_gas < ctx.base_fee:
        raise InvalidTransaction("max fee below base fee")
    if tx.gas_limit < schedule.intrinsic:
        raise InvalidTransaction("gas limit below intrinsic gas")
    if tx.gas_limit > ctx.gas_limit:
        raise InvalidTransaction("gas limit above block gas limit")
    if state.balance_of(tx.sender, NATIVE) < tx.gas_limit * tx.max_fee_per_gas:
        raise InvalidTransaction("insufficient funds for gas * price")


def apply_transaction(
    state: WorldState, tx: Transaction, ctx: BlockContext, schedule: GasSchedule
) -> Receipt:
    """Execute ``tx`` against ``state`` in place. Raises ``InvalidTransaction``."""
    validate(state, tx, ctx, schedule)

    tip = tx.effective_priority_fee(ctx.base_fee)
    price = ctx.base_fee + tip
    state.debit(tx.sender, NATIVE, tx.gas_limit * price)
    state.nonces[tx.sender] = tx.nonce + 1

    cost = tx.action.gas_cost(schedule)
    success, reason, logs = False, None, {}
    if cost > tx.gas_limit:
        gas_used, reason = tx.gas_limit, "out of gas"
    else:
        gas_used = cost
        try:
            logs = tx.action.execute(state, tx.sender, ctx) or {}
            success = True
        except Revert as e:
            reason = str(e)

    state.credit(tx.sender, NATIVE, (tx.gas_limit - gas_used) * price)
    state.credit(ctx.coinbase, NATIVE, gas_used * tip)
    # gas_used * base_fee is burned: it simply leaves circulation.

    return Receipt(
        tx_hash=tx.hash,
        sender=tx.sender,
        nonce=tx.nonce,
        kind=tx.action.kind,
        success=success,
        gas_used=gas_used,
        effective_gas_price=price,
        priority_fee_per_gas=tip,
        revert_reason=reason,
        logs=logs,
        block_number=ctx.number,
    )
