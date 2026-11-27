"""Ordering policies: how a block producer turns a mempool into an ordered tx list.

This is the extension point that differs most between chain designs:

* ``PriorityFeeOrdering`` – Ethereum's default local block building (highest tip first).
* ``FifoOrdering`` – first-come-first-served, as used by many L2 sequencers.

Both respect per-sender nonce order. PBS builders (bundles, MEV-aware ordering)
plug in at the same interface later.
"""

from __future__ import annotations

import heapq
from typing import Protocol

from mevsim.chain.state import WorldState
from mevsim.chain.transaction import Transaction
from mevsim.mempool.mempool import Mempool, PendingTx


class OrderingPolicy(Protocol):
    def order(self, mempool: Mempool, state: WorldState, base_fee: int) -> list[Transaction]: ...


def _merge(runs: dict[str, list[PendingTx]], base_fee: int, key) -> list[Transaction]:
    """Greedy k-way merge across senders: always take the best *head* tx."""
    heap = []
    for sender, run in runs.items():
        head = run[0]
        if head.tx.max_fee_per_gas >= base_fee:
            heapq.heappush(heap, (key(head, base_fee), head.arrival_seq, sender, 0))
    out: list[Transaction] = []
    while heap:
        _, _, sender, i = heapq.heappop(heap)
        run = runs[sender]
        out.append(run[i].tx)
        if i + 1 < len(run):
            nxt = run[i + 1]
            if nxt.tx.max_fee_per_gas >= base_fee:
                heapq.heappush(heap, (key(nxt, base_fee), nxt.arrival_seq, sender, i + 1))
    return out


class PriorityFeeOrdering:
    def order(self, mempool: Mempool, state: WorldState, base_fee: int) -> list[Transaction]:
        return _merge(
            mempool.executable(state),
            base_fee,
            key=lambda p, bf: -p.tx.effective_priority_fee(bf),
        )


class FifoOrdering:
    def order(self, mempool: Mempool, state: WorldState, base_fee: int) -> list[Transaction]:
        return _merge(mempool.executable(state), base_fee, key=lambda p, bf: p.arrival_time)
