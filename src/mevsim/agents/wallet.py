"""Base class for agents that hold an account and send transactions.

It handles the chores a real wallet does:

* subscribes to new blocks and keeps the latest post-state (``self.view``),
* tracks the pending nonce,
* builds EIP-1559 fee fields (``max_fee = 2 * base_fee + tip``),
* re-broadcasts stuck transactions with bumped fees after ``resubmit_after_blocks``.
"""

from __future__ import annotations

from typing import Any

from mevsim.chain.actions import Action
from mevsim.chain.chain import Block
from mevsim.chain.execution import Receipt
from mevsim.chain.gas import GasSchedule
from mevsim.chain.messages import NewBlock, SubmitTx, SubscribeBlocks
from mevsim.chain.state import WorldState
from mevsim.chain.transaction import Transaction
from mevsim.core.agent import Agent


class WalletAgent(Agent):
    def __init__(
        self,
        name: str,
        *,
        rpc: str,
        gas_schedule: GasSchedule | None = None,
        gas_limit_buffer: float = 1.2,
        resubmit_after_blocks: int | None = 3,
        fee_bump_pct: int = 15,
    ) -> None:
        super().__init__(name)
        self.rpc_name = rpc
        self.gas_schedule = gas_schedule or GasSchedule()
        self.gas_limit_buffer = gas_limit_buffer
        self.resubmit_after_blocks = resubmit_after_blocks
        self.fee_bump_pct = fee_bump_pct

        self.view: WorldState | None = None
        self.last_block: Block | None = None
        self.next_base_fee: int = 0
        self.pending: dict[int, tuple[Transaction, int]] = {}  # nonce -> (tx, block seen at)
        self._next_nonce = 0
        self.sent: list[Transaction] = []

    # ------------------------------------------------------------- lifecycle
    def kernel_starting(self, start_time: int) -> None:
        self.send(self.rpc_name, SubscribeBlocks())

    def receive(self, now: int, sender: int | None, message: Any) -> None:
        if isinstance(message, NewBlock):
            self._on_block(message)
            self.on_new_block(now, message)

    def _on_block(self, msg: NewBlock) -> None:
        # Blocks may in principle arrive out of order under jittery latency; keep the newest.
        if self.last_block is not None and msg.block.number <= self.last_block.number:
            return
        self.view = msg.state
        self.last_block = msg.block
        self.next_base_fee = msg.next_base_fee
        on_chain = msg.state.nonce_of(self.address)
        for nonce in [n for n in self.pending if n < on_chain]:
            del self.pending[nonce]
        self._next_nonce = max(self._next_nonce, on_chain)
        for receipt in msg.block.receipts:
            if receipt.sender == self.address:
                self.on_receipt(receipt, msg)
        if self.resubmit_after_blocks is not None:
            self._resubmit_stuck(msg.block.number)

    def _resubmit_stuck(self, block_number: int) -> None:
        for nonce, (tx, seen_at) in sorted(self.pending.items()):
            if block_number - seen_at < self.resubmit_after_blocks:
                continue
            bump = 100 + self.fee_bump_pct
            tip = max(tx.max_priority_fee_per_gas * bump // 100, tx.max_priority_fee_per_gas + 1)
            max_fee = max(
                tx.max_fee_per_gas * bump // 100,
                2 * self.next_base_fee + tip,
            )
            replacement = Transaction(
                sender=tx.sender,
                nonce=nonce,
                action=tx.action,
                max_fee_per_gas=max_fee,
                max_priority_fee_per_gas=tip,
                gas_limit=tx.gas_limit,
                created_at=tx.created_at,
            )
            self.pending[nonce] = (replacement, block_number)
            self.send(self.rpc_name, SubmitTx(replacement))
            self.log("tx_resubmitted", nonce=nonce, old=tx.hash, new=replacement.hash, tip=tip)

    # --------------------------------------------------------------- helpers
    def submit(self, action: Action, priority_fee: int, max_fee: int | None = None) -> Transaction:
        gas_limit = int(action.gas_cost(self.gas_schedule) * self.gas_limit_buffer)
        if max_fee is None:
            max_fee = 2 * self.next_base_fee + priority_fee
        tx = Transaction(
            sender=self.address,
            nonce=self._next_nonce,
            action=action,
            max_fee_per_gas=max_fee,
            max_priority_fee_per_gas=priority_fee,
            gas_limit=gas_limit,
            created_at=self.now,
        )
        self._next_nonce += 1
        seen = self.last_block.number if self.last_block else 0
        self.pending[tx.nonce] = (tx, seen)
        self.sent.append(tx)
        self.send(self.rpc_name, SubmitTx(tx))
        self.log("tx_sent", tx=tx.hash, nonce=tx.nonce, kind=action.kind, tip=priority_fee)
        return tx

    def on_receipt(self, receipt: Receipt, msg: NewBlock) -> None:
        """Hook for subclasses: called for each of this agent's txs included in a new block."""

    def on_new_block(self, now: int, msg: NewBlock) -> None:
        """Hook for subclasses."""
