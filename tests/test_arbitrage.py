import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mevsim.dex import UniswapV2Pool
from mevsim.dex.arbitrage import find_arbitrage, human_pool_price, raw_price

E18 = 10**18


def pool(eth=1000.0, price=3000.0, fee_bps=30):
    p = UniswapV2Pool("p", "ETH", "USDC", fee_bps=fee_bps)
    p.mint(int(eth * E18), int(eth * price * 10**6))
    return p


def profit(p, token_in, amount, price_raw):
    out = p.get_amount_out(amount, token_in)
    return out - amount * price_raw if token_in == "ETH" else out * price_raw - amount


def test_raw_price_roundtrip():
    p = pool()
    assert human_pool_price(p, "ETH", 18, 6) == pytest.approx(3000)
    assert raw_price(3000, 18, 6) == pytest.approx(3000e6 / 1e18)


def test_no_arb_inside_fee_band():
    p = pool()
    assert find_arbitrage(p, "ETH", "USDC", raw_price(3000 * 1.002, 18, 6)) is None
    assert find_arbitrage(p, "ETH", "USDC", raw_price(3000 * 0.998, 18, 6)) is None


@settings(max_examples=200)
@given(move=st.floats(-0.3, 0.3).filter(lambda m: abs(m) > 0.01))
def test_optimal_amount_maximises_profit_and_realigns(move):
    p = pool()
    cex = 3000 * (1 + move)
    pr = raw_price(cex, 18, 6)
    opp = find_arbitrage(p, "ETH", "USDC", pr)
    assert opp is not None
    # pool overprices ETH (cex lower) -> sell ETH
    assert opp.token_in == ("ETH" if move < 0 else "USDC")
    best = profit(p, opp.token_in, opp.amount_in, pr)
    assert best == pytest.approx(opp.gross_profit_quote)
    for k in (0.9, 0.99, 1.01, 1.1):
        assert profit(p, opp.token_in, int(opp.amount_in * k), pr) <= best * (1 + 1e-9)
    p.swap_exact_in(opp.amount_in, opp.token_in)
    # after the trade the pool price sits at the edge of the fee band around cex
    after = human_pool_price(p, "ETH", 18, 6)
    band = after / cex
    assert 0.996 < band < 1.004
