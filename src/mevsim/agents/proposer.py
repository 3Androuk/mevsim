"""A single block producer with its own mempool (milestone M1).

Each slot it orders its mempool with an ``OrderingPolicy``, builds a block on the
canonical ``Chain``, appends it and broadcasts ``NewBlock`` to subscribers. In later
milestones this splits into gossip nodes, builders, a relay and a proposer set.
"""

from __future__ import annotations

from typing import Any

from mevsim.chain.chain import Chain
from mevsim.chain.messages import NewBlock, SubmitTx, SubscribeBlocks
from mevsim.core.agent import Agent
from mevsim.mempool.mempool import Mempool
from mevsim.mempool.ordering import OrderingPolicy, PriorityFeeOrdering


class SimpleProposerAgent(Agent):
    def __init__(
        self,
        name: str,
        chain: Chain,
        ordering: OrderingPolicy | None = None,
        mempool: Mempool | None = None,
    ) -> None:
        super().__init__(name)
        self.chain = chain
        self.ordering = ordering or PriorityFeeOrdering()
        self.mempool = mempool or Mempool()
        self.subscribers: set[int] = set()
        self.slot = 0

    @property
    def slot_time(self) -> int:
        return self.chain.params.slot_time_ms

    def kernel_starting(self, start_time: int) -> None:
        self.slot = start_time // self.slot_time
        self.set_wakeup((self.slot + 1) * self.slot_time)

    def receive(self, now: int, sender: int | None, message: Any) -> None:
        if isinstance(message, SubmitTx):
            accepted = self.mempool.add(message.tx, now)
            self.log("tx_received", tx=message.tx.hash, sender=message.tx.sender, accepted=accepted)
        elif isinstance(message, SubscribeBlocks) and sender is not None:
            self.subscribers.add(sender)

    def wakeup(self, now: int) -> None:
        self.slot = now // self.slot_time
        ctx = self.chain.next_context(timestamp=now, coinbase=self.address)
        txs = self.ordering.order(self.mempool, self.chain.head_state, ctx.base_fee)
        result = self.chain.build_block(txs, ctx, slot=self.slot, proposer=self.name)
        block = self.chain.append(result)
        for tx in block.transactions:
            self.mempool.remove(tx)
        self.mempool.prune(result.post_state)

        self.log(
            "block",
            number=block.number,
            slot=block.slot,
            n_txs=len(block.transactions),
            gas_used=block.gas_used,
            base_fee=block.base_fee,
            priority_fees=block.priority_fees,
            mempool_size=len(self.mempool),
        )
        msg = NewBlock(block, result.post_state, self.chain.next_base_fee)
        for sub in sorted(self.subscribers):
            self.send(sub, msg)
        self.set_wakeup(now + self.slot_time)
