import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mevsim.dex import MINIMUM_LIQUIDITY, PoolError, UniswapV2Pool

E18 = 10**18


def make_pool(r0=1000 * E18, r1=3_000_000 * 10**6):
    p = UniswapV2Pool("p", "A", "B")
    p.mint(r0, r1)
    return p


def reference_amount_out(amount_in, reserve_in, reserve_out):
    # UniswapV2Library.getAmountOut, verbatim
    amount_in_with_fee = amount_in * 997
    return (amount_in_with_fee * reserve_out) // (reserve_in * 1000 + amount_in_with_fee)


def reference_amount_in(amount_out, reserve_in, reserve_out):
    return (reserve_in * amount_out * 1000) // ((reserve_out - amount_out) * 997) + 1


def test_known_quote():
    p = make_pool(r0=100 * E18, r1=200 * E18)
    # 1 A into 100/200 pool: 997e18*200e18 / (100e18*1000 + 997e18)
    assert p.get_amount_out(E18, "A") == 1974316068794122597


def test_first_mint_locks_minimum_liquidity():
    p = UniswapV2Pool("p", "A", "B")
    liq, locked = p.mint(4 * E18, E18)
    assert locked == MINIMUM_LIQUIDITY
    assert liq == math.isqrt(4 * E18 * E18) - MINIMUM_LIQUIDITY
    assert p.total_supply == liq + locked


@given(
    r0=st.integers(10**6, 10**30),
    r1=st.integers(10**6, 10**30),
    amount_in=st.integers(1, 10**30),
    a_to_b=st.booleans(),
)
def test_matches_reference_and_k_never_decreases(r0, r1, amount_in, a_to_b):
    p = UniswapV2Pool("p", "A", "B", reserve0=r0, reserve1=r1, total_supply=1)
    token_in = "A" if a_to_b else "B"
    rin, rout = (r0, r1) if a_to_b else (r1, r0)
    expected = reference_amount_out(amount_in, rin, rout)
    assert p.get_amount_out(amount_in, token_in) == expected
    k_before = p.k
    if expected > 0:
        p.swap_exact_in(amount_in, token_in)
        assert p.k >= k_before
        assert p.reserve0 > 0 and p.reserve1 > 0


@given(
    r0=st.integers(10**6, 10**30),
    r1=st.integers(10**6, 10**30),
    frac=st.floats(1e-9, 0.99),
)
def test_amount_in_matches_reference_and_suffices(r0, r1, frac):
    p = UniswapV2Pool("p", "A", "B", reserve0=r0, reserve1=r1, total_supply=1)
    amount_out = max(1, int(r1 * frac))
    if amount_out >= r1:
        return
    ain = p.get_amount_in(amount_out, "B")
    assert ain == reference_amount_in(amount_out, r0, r1)
    assert p.get_amount_out(ain, "A") >= amount_out


def test_mint_burn_roundtrip_never_profits():
    p = make_pool()
    liq, _ = p.mint(10 * E18, 30_000 * 10**6)
    a0, a1 = p.burn(liq)
    assert a0 <= 10 * E18 and a1 <= 30_000 * 10**6


def test_optimal_deposit_respects_ratio():
    p = make_pool(r0=100 * E18, r1=200 * E18)
    a0, a1 = p.optimal_deposit(10 * E18, 100 * E18)
    assert (a0, a1) == (10 * E18, 20 * E18)
    a0, a1 = p.optimal_deposit(100 * E18, 20 * E18)
    assert (a0, a1) == (10 * E18, 20 * E18)
    with pytest.raises(PoolError):
        p.optimal_deposit(10 * E18, 100 * E18, amount1_min=21 * E18)


def test_unknown_token_rejected():
    with pytest.raises(PoolError):
        make_pool().get_amount_out(1, "C")
