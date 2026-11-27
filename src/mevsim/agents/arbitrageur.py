"""CEX-DEX arbitrageur.

Each slot, ``lead_ms`` before the block is built, it compares the pool price (as of
the latest block it has seen) with the CEX price. If they diverge by more than fees
and gas, it sends the profit-maximising swap. Fills are assumed to be hedged
instantly on the CEX at the price at block time, so profit is realised at
inclusion. This is the standard modelling assumption in the LVR literature.

Bidding is a share of expected surplus: ``tip_per_gas = bid_fraction * surplus / gas``.
With several arbitrageurs and priority-fee ordering this produces a priority gas
auction: the highest bidder lands first and the rest revert on their ``min_out``.
"""

from __future__ import annotations

from mevsim.agents.wallet import WalletAgent
from mevsim.chain.actions import SwapExactIn
from mevsim.chain.execution import Receipt
from mevsim.chain.messages import NewBlock
from mevsim.chain.state import ETHER, GWEI, NATIVE
from mevsim.dex.arbitrage import find_arbitrage, raw_price
from mevsim.dex.uniswap_v2 import BPS, PoolError
from mevsim.oracle.price import PriceOracle


class CexDexArbitrageur(WalletAgent):
    def __init__(
        self,
        name: str,
        *,
        rpc: str,
        pool_id: str,
        base: str,
        quote: str,
        base_decimals: int,
        quote_decimals: int,
        oracle: PriceOracle,
        slot_time_ms: int,
        lead_ms: int = 1_000,
        bid_fraction: float = 0.5,
        min_profit_quote: float = 1.0,  # human quote units, e.g. 1 USDC
        cex_fee_bps: float = 5.0,
        slippage_bps: int = 5,
        min_tip: int = GWEI // 100,
        gas_reserve: int = ETHER,
        **kwargs,
    ) -> None:
        kwargs.setdefault("resubmit_after_blocks", None)  # stale arbs must not be re-sent
        super().__init__(name, rpc=rpc, **kwargs)
        if base != NATIVE:
            raise ValueError("CexDexArbitrageur currently needs the native token as base (gas)")
        self.pool_id = pool_id
        self.base, self.quote = base, quote
        self.base_decimals, self.quote_decimals = base_decimals, quote_decimals
        self.oracle = oracle
        self.slot_time_ms = slot_time_ms
        self.lead_ms = lead_ms
        self.bid_fraction = bid_fraction
        self.min_profit_raw = min_profit_quote * 10**quote_decimals
        self.cex_fee_bps = cex_fee_bps
        self.slippage_bps = slippage_bps
        self.min_tip = min_tip
        self.gas_reserve = gas_reserve

        self.pnl_quote = 0.0  # raw quote units
        self.n_sent = self.n_filled = self.n_reverted = 0
        self.gas_spent_quote = 0.0
        self.tips_paid_quote = 0.0

    # ---------------------------------------------------------------- pricing
    def _price_raw(self, t: int) -> float:
        return raw_price(self.oracle.price(t), self.base_decimals, self.quote_decimals)

    def _value(self, token: str, amount: int, price_raw: float) -> float:
        return amount * price_raw if token == self.base else float(amount)

    # -------------------------------------------------------------- lifecycle
    def _next_decision(self, now: int) -> int:
        slot = now // self.slot_time_ms + 1
        t = slot * self.slot_time_ms - self.lead_ms
        return t if t > now else t + self.slot_time_ms

    def kernel_starting(self, start_time: int) -> None:
        super().kernel_starting(start_time)
        self.set_wakeup(self._next_decision(start_time))

    def wakeup(self, now: int) -> None:
        self.set_wakeup(self._next_decision(now))
        if self.view is None or self.pending:
            return
        self._try_arb(now)

    def _try_arb(self, now: int) -> None:
        pool = self.view.pools[self.pool_id]
        p = self._price_raw(now)
        opp = find_arbitrage(pool, self.base, self.quote, p)
        if opp is None:
            return
        amount_in, amount_out = opp.amount_in, opp.amount_out
        available = self.view.balance_of(self.address, opp.token_in)
        if opp.token_in == NATIVE:
            available -= self.gas_reserve
        if amount_in > available:
            amount_in = available
            if amount_in <= 0:
                return
            try:
                amount_out = pool.get_amount_out(amount_in, opp.token_in)
            except PoolError:
                return
        gross = self._value(opp.token_out, amount_out, p) - self._value(opp.token_in, amount_in, p)
        cex_fee = self.cex_fee_bps / BPS * self._value(opp.token_out, amount_out, p)
        action = SwapExactIn(
            self.pool_id,
            opp.token_in,
            amount_in,
            min_amount_out=amount_out * (BPS - self.slippage_bps) // BPS,
            deadline=now + self.slot_time_ms,
        )
        gas = action.gas_cost(self.gas_schedule)
        gas_base_cost = gas * self.next_base_fee * p  # wei -> raw quote
        surplus = gross - cex_fee - gas_base_cost
        if surplus < self.min_profit_raw:
            return
        tip = max(self.min_tip, int(self.bid_fraction * surplus / p / gas))
        tx = self.submit(action, priority_fee=tip)
        self.n_sent += 1
        self.log(
            "arb_sent",
            tx=tx.hash,
            token_in=opp.token_in,
            amount_in=amount_in,
            expected_out=amount_out,
            cex_price=self.oracle.price(now),
            expected_surplus=surplus / 10**self.quote_decimals,
            tip_gwei=tip / GWEI,
        )

    def on_receipt(self, receipt: Receipt, msg: NewBlock) -> None:
        p = self._price_raw(msg.block.timestamp)
        gas_cost = receipt.gas_used * receipt.effective_gas_price * p
        tip_cost = receipt.tip_paid * p
        pnl = -gas_cost
        if receipt.success and receipt.kind == "swap":
            logs = receipt.logs
            value_out = self._value(logs["token_out"], logs["amount_out"], p)
            value_in = self._value(logs["token_in"], logs["amount_in"], p)
            pnl += value_out - value_in - self.cex_fee_bps / BPS * value_out
            self.n_filled += 1
        else:
            self.n_reverted += 1
        self.pnl_quote += pnl
        self.gas_spent_quote += gas_cost
        self.tips_paid_quote += tip_cost
        scale = 10**self.quote_decimals
        self.log(
            "arb_result",
            tx=receipt.tx_hash,
            success=receipt.success,
            revert_reason=receipt.revert_reason,
            pnl=pnl / scale,
            gas_cost=gas_cost / scale,
            block=receipt.block_number,
            index=receipt.index,
        )

    def stats(self) -> dict[str, float]:
        scale = 10**self.quote_decimals
        return {
            "sent": self.n_sent,
            "filled": self.n_filled,
            "reverted": self.n_reverted,
            "pnl": self.pnl_quote / scale,
            "gas_spent": self.gas_spent_quote / scale,
            "tips_paid": self.tips_paid_quote / scale,
        }
