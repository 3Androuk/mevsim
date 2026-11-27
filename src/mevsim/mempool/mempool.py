"""A node's view of pending transactions (geth-like semantics, simplified).

* One slot per (sender, nonce). A replacement needs a >= ``replacement_bump_pct``
  increase in *both* fee fields, as in geth.
* ``prune(state)`` drops transactions whose nonce has already been used on chain.
* Transactions with future nonces are kept (queued) until the gap is filled.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass

from mevsim.chain.state import WorldState
from mevsim.chain.transaction import Transaction


@dataclass(frozen=True)
class PendingTx:
    tx: Transaction
    arrival_time: int
    arrival_seq: int


class Mempool:
    def __init__(self, replacement_bump_pct: int = 10, max_size: int | None = None) -> None:
        self.replacement_bump_pct = replacement_bump_pct
        self.max_size = max_size
        self._by_sender: dict[str, dict[int, PendingTx]] = {}
        self._seq = itertools.count()
        self._size = 0

    def __len__(self) -> int:
        return self._size

    def __iter__(self) -> Iterator[PendingTx]:
        for txs in self._by_sender.values():
            yield from txs.values()

    def senders(self) -> Iterator[tuple[str, dict[int, PendingTx]]]:
        return iter(self._by_sender.items())

    def get(self, sender: str, nonce: int) -> PendingTx | None:
        return self._by_sender.get(sender, {}).get(nonce)

    def add(self, tx: Transaction, now: int) -> bool:
        """Insert or replace. Returns False if rejected."""
        slot = self._by_sender.setdefault(tx.sender, {})
        existing = slot.get(tx.nonce)
        if existing is not None:
            if existing.tx.hash == tx.hash:
                return False
            bump = 100 + self.replacement_bump_pct
            old = existing.tx
            if (
                tx.max_fee_per_gas * 100 < old.max_fee_per_gas * bump
                or tx.max_priority_fee_per_gas * 100 < old.max_priority_fee_per_gas * bump
            ):
                return False
        elif self.max_size is not None and self._size >= self.max_size:
            return False
        else:
            self._size += 1
        slot[tx.nonce] = PendingTx(tx, now, next(self._seq))
        return True

    def remove(self, tx: Transaction) -> None:
        slot = self._by_sender.get(tx.sender)
        if slot and tx.nonce in slot and slot[tx.nonce].tx.hash == tx.hash:
            del slot[tx.nonce]
            self._size -= 1
            if not slot:
                del self._by_sender[tx.sender]

    def prune(self, state: WorldState) -> int:
        """Drop transactions whose nonce is below the sender's on-chain nonce."""
        dropped = 0
        for sender in list(self._by_sender):
            slot = self._by_sender[sender]
            on_chain = state.nonce_of(sender)
            for nonce in [n for n in slot if n < on_chain]:
                del slot[nonce]
                dropped += 1
            if not slot:
                del self._by_sender[sender]
        self._size -= dropped
        return dropped

    def executable(self, state: WorldState) -> dict[str, list[PendingTx]]:
        """Per sender, the contiguous run of transactions starting at the on-chain nonce."""
        out: dict[str, list[PendingTx]] = {}
        for sender, slot in self._by_sender.items():
            nonce = state.nonce_of(sender)
            run = []
            while nonce in slot:
                run.append(slot[nonce])
                nonce += 1
            if run:
                out[sender] = run
        return out
