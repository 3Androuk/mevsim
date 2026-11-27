"""EIP-1559 style transactions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import cached_property

from mevsim.chain.actions import Action


@dataclass(frozen=True)
class Transaction:
    sender: str
    nonce: int
    action: Action
    max_fee_per_gas: int
    max_priority_fee_per_gas: int
    gas_limit: int
    #: simulation time (ms) the sender created the tx – metadata for metrics
    created_at: int = 0

    @cached_property
    def hash(self) -> str:
        payload = repr(
            (
                self.sender,
                self.nonce,
                self.action,
                self.max_fee_per_gas,
                self.max_priority_fee_per_gas,
                self.gas_limit,
                self.created_at,
            )
        )
        return "0x" + hashlib.sha256(payload.encode()).hexdigest()[:32]

    def effective_priority_fee(self, base_fee: int) -> int:
        """Tip per gas the block producer receives (negative => not includable)."""
        return min(self.max_priority_fee_per_gas, self.max_fee_per_gas - base_fee)

    def effective_gas_price(self, base_fee: int) -> int:
        return base_fee + self.effective_priority_fee(base_fee)

    def __repr__(self) -> str:
        return (
            f"Tx({self.hash[:10]} {self.sender}#{self.nonce} {self.action.kind} "
            f"tip={self.max_priority_fee_per_gas} max={self.max_fee_per_gas})"
        )
