"""Messages exchanged between agents about the chain."""

from __future__ import annotations

from dataclasses import dataclass

from mevsim.chain.chain import Block
from mevsim.chain.state import WorldState
from mevsim.chain.transaction import Transaction


@dataclass(frozen=True)
class SubmitTx:
    tx: Transaction


@dataclass(frozen=True)
class SubscribeBlocks:
    pass


@dataclass(frozen=True)
class NewBlock:
    block: Block
    #: post-state of ``block``. Treat it as read-only: it is shared, never mutated by the chain.
    state: WorldState
    next_base_fee: int
