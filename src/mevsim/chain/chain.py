"""The canonical chain: block building (pure simulation) and block appending."""

from __future__ import annotations

from dataclasses import dataclass, field

from mevsim.chain.execution import BlockContext, InvalidTransaction, Receipt, apply_transaction
from mevsim.chain.gas import GasSchedule, next_base_fee
from mevsim.chain.state import GWEI, WorldState
from mevsim.chain.transaction import Transaction


@dataclass(frozen=True)
class ChainParams:
    slot_time_ms: int = 12_000
    gas_limit: int = 30_000_000
    elasticity: int = 2
    initial_base_fee: int = 10 * GWEI
    gas_schedule: GasSchedule = field(default_factory=GasSchedule)

    @property
    def gas_target(self) -> int:
        return self.gas_limit // self.elasticity


@dataclass(frozen=True)
class Block:
    number: int
    slot: int
    timestamp: int
    proposer: str
    coinbase: str
    base_fee: int
    gas_limit: int
    gas_used: int
    transactions: tuple[Transaction, ...]
    receipts: tuple[Receipt, ...]
    builder: str | None = None

    @property
    def burned(self) -> int:
        return self.gas_used * self.base_fee

    @property
    def priority_fees(self) -> int:
        return sum(r.tip_paid for r in self.receipts)


@dataclass
class BuildResult:
    block: Block
    post_state: WorldState
    #: transactions dropped during building, with the reason
    skipped: list[tuple[Transaction, str]]


class Chain:
    def __init__(self, genesis: WorldState, params: ChainParams | None = None) -> None:
        self.params = params or ChainParams()
        self.genesis = genesis
        self.head_state = genesis
        self.blocks: list[Block] = []
        #: per-block pool reserves {pool_id: (reserve0, reserve1)} after the block
        self.pool_history: list[dict[str, tuple[int, int]]] = []

    @property
    def head_number(self) -> int:
        return self.blocks[-1].number if self.blocks else 0

    @property
    def next_base_fee(self) -> int:
        if not self.blocks:
            return self.params.initial_base_fee
        parent = self.blocks[-1]
        return next_base_fee(parent.base_fee, parent.gas_used, self.params.gas_target)

    def next_context(self, timestamp: int, coinbase: str) -> BlockContext:
        return BlockContext(
            number=self.head_number + 1,
            timestamp=timestamp,
            base_fee=self.next_base_fee,
            coinbase=coinbase,
            gas_limit=self.params.gas_limit,
        )

    def build_block(
        self,
        ordered_txs: list[Transaction],
        ctx: BlockContext,
        *,
        slot: int,
        proposer: str,
        builder: str | None = None,
        state: WorldState | None = None,
    ) -> BuildResult:
        """Execute ``ordered_txs`` on a fork of ``state`` (default: head).

        Pure simulation: the chain itself is not mutated until ``append``.
        """
        post = (state or self.head_state).fork()
        schedule = self.params.gas_schedule
        included: list[Transaction] = []
        receipts: list[Receipt] = []
        skipped: list[tuple[Transaction, str]] = []
        gas_used = 0
        for tx in ordered_txs:
            if gas_used + tx.gas_limit > ctx.gas_limit:
                skipped.append((tx, "block gas limit"))
                continue
            try:
                receipt = apply_transaction(post, tx, ctx, schedule)
            except InvalidTransaction as e:
                skipped.append((tx, str(e)))
                continue
            receipt.index = len(receipts)
            gas_used += receipt.gas_used
            included.append(tx)
            receipts.append(receipt)
        block = Block(
            number=ctx.number,
            slot=slot,
            timestamp=ctx.timestamp,
            proposer=proposer,
            coinbase=ctx.coinbase,
            base_fee=ctx.base_fee,
            gas_limit=ctx.gas_limit,
            gas_used=gas_used,
            transactions=tuple(included),
            receipts=tuple(receipts),
            builder=builder,
        )
        return BuildResult(block, post, skipped)

    def append(self, result: BuildResult) -> Block:
        block = result.block
        if block.number != self.head_number + 1:
            raise ValueError(f"block {block.number} does not extend head {self.head_number}")
        self.blocks.append(block)
        self.head_state = result.post_state
        self.pool_history.append(
            {pid: (p.reserve0, p.reserve1) for pid, p in result.post_state.pools.items()}
        )
        return block
