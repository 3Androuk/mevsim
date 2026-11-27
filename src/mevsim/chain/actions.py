"""Abstract transaction payloads ("actions").

Instead of EVM bytecode, a transaction carries a typed action that runs against
``WorldState`` with exact integer math.

Contract for implementers: ``execute`` must check every precondition *before* it
mutates state and raise ``Revert`` on failure. An action is then atomic by
construction, with no journal needed. Multi-step actions (e.g. multi-hop routes)
should compute everything on pool copies first and commit at the end.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from mevsim.chain.gas import GasSchedule
from mevsim.chain.state import NATIVE, Revert, WorldState
from mevsim.dex.uniswap_v2 import PoolError

if TYPE_CHECKING:
    from mevsim.chain.execution import BlockContext


@dataclass(frozen=True)
class Action:
    kind: ClassVar[str] = "action"

    def gas_cost(self, schedule: GasSchedule) -> int:
        raise NotImplementedError

    def execute(self, state: WorldState, sender: str, ctx: BlockContext) -> dict[str, Any]:
        raise NotImplementedError


@dataclass(frozen=True)
class Transfer(Action):
    to: str
    amount: int
    token: str = NATIVE
    kind: ClassVar[str] = "transfer"

    def gas_cost(self, schedule: GasSchedule) -> int:
        return schedule.transfer_native if self.token == NATIVE else schedule.transfer_erc20

    def execute(self, state, sender, ctx):
        if self.amount < 0:
            raise Revert("negative amount")
        state.transfer(sender, self.to, self.token, self.amount)
        return {"to": self.to, "token": self.token, "amount": self.amount}


@dataclass(frozen=True)
class CoinbaseTransfer(Action):
    """Direct payment to the block's fee recipient – the usual way searchers bribe builders."""

    amount: int
    kind: ClassVar[str] = "coinbase_transfer"

    def gas_cost(self, schedule):
        return schedule.intrinsic + schedule.coinbase_transfer

    def execute(self, state, sender, ctx):
        state.transfer(sender, ctx.coinbase, NATIVE, self.amount)
        return {"to": ctx.coinbase, "amount": self.amount}


@dataclass(frozen=True)
class SwapExactIn(Action):
    pool_id: str
    token_in: str
    amount_in: int
    min_amount_out: int = 0
    deadline: int | None = None  # simulation time (ms); None = no deadline
    recipient: str | None = None
    kind: ClassVar[str] = "swap"

    def gas_cost(self, schedule):
        return schedule.v2_swap

    def execute(self, state, sender, ctx):
        if self.deadline is not None and ctx.timestamp > self.deadline:
            raise Revert("EXPIRED")
        pool = state.pool(self.pool_id)
        try:
            token_out = pool.other(self.token_in)
            amount_out = pool.get_amount_out(self.amount_in, self.token_in)
        except PoolError as e:
            raise Revert(str(e)) from None
        if amount_out < self.min_amount_out:
            raise Revert("INSUFFICIENT_OUTPUT_AMOUNT")
        if state.balance_of(sender, self.token_in) < self.amount_in:
            raise Revert(f"insufficient {self.token_in} balance")
        # --- all checks passed: mutate
        state.debit(sender, self.token_in, self.amount_in)
        pool.swap_exact_in(self.amount_in, self.token_in)
        state.credit(self.recipient or sender, token_out, amount_out)
        return {
            "pool": self.pool_id,
            "token_in": self.token_in,
            "token_out": token_out,
            "amount_in": self.amount_in,
            "amount_out": amount_out,
            "min_amount_out": self.min_amount_out,
        }


@dataclass(frozen=True)
class AddLiquidityV2(Action):
    pool_id: str
    amount0_desired: int
    amount1_desired: int
    amount0_min: int = 0
    amount1_min: int = 0
    kind: ClassVar[str] = "add_liquidity"

    def gas_cost(self, schedule):
        return schedule.v2_add_liquidity

    def execute(self, state, sender, ctx):
        pool = state.pool(self.pool_id)
        try:
            a0, a1 = pool.optimal_deposit(
                self.amount0_desired, self.amount1_desired, self.amount0_min, self.amount1_min
            )
            pool.preview_mint(a0, a1)
        except PoolError as e:
            raise Revert(str(e)) from None
        if state.balance_of(sender, pool.token0) < a0 or state.balance_of(sender, pool.token1) < a1:
            raise Revert("insufficient balance for deposit")
        state.debit(sender, pool.token0, a0)
        state.debit(sender, pool.token1, a1)
        liquidity, locked = pool.mint(a0, a1)
        state.credit(sender, pool.lp_token, liquidity)
        if locked:
            state.credit("0x0", pool.lp_token, locked)
        return {"pool": self.pool_id, "amount0": a0, "amount1": a1, "liquidity": liquidity}


@dataclass(frozen=True)
class RemoveLiquidityV2(Action):
    pool_id: str
    liquidity: int
    amount0_min: int = 0
    amount1_min: int = 0
    kind: ClassVar[str] = "remove_liquidity"

    def gas_cost(self, schedule):
        return schedule.v2_remove_liquidity

    def execute(self, state, sender, ctx):
        pool = state.pool(self.pool_id)
        if state.balance_of(sender, pool.lp_token) < self.liquidity:
            raise Revert("insufficient LP balance")
        try:
            a0, a1 = pool.preview_burn(self.liquidity)
        except PoolError as e:
            raise Revert(str(e)) from None
        if a0 < self.amount0_min or a1 < self.amount1_min:
            raise Revert("INSUFFICIENT_AMOUNT")
        state.debit(sender, pool.lp_token, self.liquidity)
        pool.burn(self.liquidity)
        state.credit(sender, pool.token0, a0)
        state.credit(sender, pool.token1, a1)
        return {"pool": self.pool_id, "amount0": a0, "amount1": a1, "liquidity": self.liquidity}
