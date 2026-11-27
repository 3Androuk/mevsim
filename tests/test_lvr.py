import numpy as np
import pytest

from mevsim.chain import ETHER, GWEI, NATIVE, Chain, SwapExactIn, Transaction
from mevsim.metrics import lvr_summary, price_tracking, swap_markouts
from mevsim.oracle import HistoricalReplay
from mevsim.scenarios.common import POOL_ID, eth_usdc_genesis, fund


def one_swap_chain(token_in, amount):
    state = eth_usdc_genesis(eth_price=3000, pool_eth=1000)
    fund(state, "t", 100, 300_000)
    chain = Chain(state)
    tx = Transaction("t", 0, SwapExactIn(POOL_ID, token_in, amount), 100 * GWEI, GWEI, 200_000)
    ctx = chain.next_context(12_000, "val")
    chain.append(chain.build_block([tx], ctx, slot=1, proposer="val"))
    return chain


def test_markout_matches_hand_calculation():
    cex = HistoricalReplay(np.array([0]), np.array([2900.0]))  # pool overprices ETH
    chain = one_swap_chain(NATIVE, 5 * ETHER)
    m = swap_markouts(
        chain, cex, base=NATIVE, quote="USDC", base_decimals=18, quote_decimals=6
    ).iloc[0]
    out_usdc = chain.blocks[0].receipts[0].logs["amount_out"] / 1e6
    assert m.value_in == pytest.approx(5 * 2900)
    assert m.value_out == pytest.approx(out_usdc)
    assert m.fee_value == pytest.approx(5 * 2900 * 0.003)
    assert m.lp_markout == pytest.approx(5 * 2900 - out_usdc)
    assert m.lvr == pytest.approx(out_usdc - 5 * 2900 * 0.997)
    assert m.lvr > 0  # trader sold ETH above CEX price: LP loses
    s = lvr_summary(
        swap_markouts(chain, cex, base=NATIVE, quote="USDC", base_decimals=18, quote_decimals=6)
    )
    assert s["lp_pnl_vs_rebalancing"] == pytest.approx(s["fees"] - s["lvr"])


def test_price_tracking():
    cex = HistoricalReplay(np.array([0]), np.array([3000.0]))
    chain = one_swap_chain("USDC", 30_000 * 10**6)
    t = price_tracking(
        chain, cex, pool_id=POOL_ID, base=NATIVE, base_decimals=18, quote_decimals=6
    ).iloc[0]
    assert t.pool_price > 3000 and t.deviation_bps > 0
