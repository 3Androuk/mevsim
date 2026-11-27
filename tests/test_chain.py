import pytest

from mevsim.chain import (
    ETHER,
    GWEI,
    NATIVE,
    BlockContext,
    Chain,
    ChainParams,
    CoinbaseTransfer,
    GasSchedule,
    InvalidTransaction,
    SwapExactIn,
    Token,
    Transaction,
    Transfer,
    WorldState,
    apply_transaction,
    next_base_fee,
)
from mevsim.dex import UniswapV2Pool

SCHED = GasSchedule()


def genesis():
    s = WorldState()
    s.register_token(Token("USDC", 6))
    s.add_pool(UniswapV2Pool("ETH-USDC", NATIVE, "USDC"))
    s.seed_liquidity("ETH-USDC", "lp", 1000 * ETHER, 3_000_000 * 10**6)
    s.credit("alice", NATIVE, 10 * ETHER)
    s.credit("bob", NATIVE, 10 * ETHER)
    return s


def ctx(base_fee=10 * GWEI, ts=12_000):
    return BlockContext(
        number=1, timestamp=ts, base_fee=base_fee, coinbase="val", gas_limit=30_000_000
    )


def tx(sender="alice", nonce=0, action=None, tip=2 * GWEI, max_fee=30 * GWEI, gas_limit=200_000):
    return Transaction(sender, nonce, action or Transfer("bob", ETHER), max_fee, tip, gas_limit)


# --------------------------------------------------------------------- EIP-1559
def test_base_fee_rule():
    target = 15_000_000
    assert next_base_fee(100 * GWEI, target, target) == 100 * GWEI
    assert next_base_fee(100 * GWEI, 2 * target, target) == 112_500_000_000
    assert next_base_fee(100 * GWEI, 0, target) == 87_500_000_000
    assert next_base_fee(7, 0, target) == 7  # rounding floor
    assert next_base_fee(1, target + 1, target) == 2  # min increment of 1


# --------------------------------------------------------------------- execution
def test_transfer_gas_accounting():
    s = genesis()
    t = tx()
    r = apply_transaction(s, t, ctx(), SCHED)
    assert r.success and r.gas_used == 21_000
    price = 12 * GWEI
    assert s.balance_of("alice") == 10 * ETHER - ETHER - 21_000 * price
    assert s.balance_of("bob") == 11 * ETHER
    assert s.balance_of("val") == 21_000 * 2 * GWEI
    assert s.nonce_of("alice") == 1


def test_tip_capped_by_max_fee():
    s = genesis()
    r = apply_transaction(s, tx(tip=5 * GWEI, max_fee=12 * GWEI), ctx(), SCHED)
    assert r.priority_fee_per_gas == 2 * GWEI
    assert r.effective_gas_price == 12 * GWEI


@pytest.mark.parametrize(
    "kwargs, msg",
    [
        ({"nonce": 1}, "nonce"),
        ({"max_fee": 5 * GWEI, "tip": 1 * GWEI}, "below base fee"),
        ({"tip": 40 * GWEI}, "priority fee exceeds"),
        ({"gas_limit": 20_000}, "intrinsic"),
        ({"sender": "nobody"}, "insufficient funds"),
    ],
)
def test_invalid_transactions(kwargs, msg):
    s = genesis()
    with pytest.raises(InvalidTransaction, match=msg):
        apply_transaction(s, tx(**kwargs), ctx(), SCHED)
    assert s.balance_of("alice") == 10 * ETHER


def test_reverted_swap_still_pays_gas_but_no_state_change():
    s = genesis()
    pool_before = (s.pools["ETH-USDC"].reserve0, s.pools["ETH-USDC"].reserve1)
    action = SwapExactIn("ETH-USDC", NATIVE, ETHER, min_amount_out=10**30)
    r = apply_transaction(s, tx(action=action), ctx(), SCHED)
    assert not r.success and r.revert_reason == "INSUFFICIENT_OUTPUT_AMOUNT"
    assert (s.pools["ETH-USDC"].reserve0, s.pools["ETH-USDC"].reserve1) == pool_before
    assert s.balance_of("alice") == 10 * ETHER - SCHED.v2_swap * 12 * GWEI
    assert s.nonce_of("alice") == 1


def test_swap_moves_tokens():
    s = genesis()
    pool = s.pools["ETH-USDC"]
    expected = pool.get_amount_out(ETHER, NATIVE)
    r = apply_transaction(s, tx(action=SwapExactIn("ETH-USDC", NATIVE, ETHER)), ctx(), SCHED)
    assert r.success and r.logs["amount_out"] == expected
    assert s.balance_of("alice", "USDC") == expected
    assert pool.reserve0 == 1001 * ETHER


def test_deadline():
    s = genesis()
    r = apply_transaction(
        s, tx(action=SwapExactIn("ETH-USDC", NATIVE, ETHER, deadline=1_000)), ctx(ts=12_000), SCHED
    )
    assert r.revert_reason == "EXPIRED"


def test_out_of_gas_consumes_limit():
    s = genesis()
    r = apply_transaction(
        s, tx(action=SwapExactIn("ETH-USDC", NATIVE, ETHER), gas_limit=50_000), ctx(), SCHED
    )
    assert not r.success and r.gas_used == 50_000


def test_coinbase_transfer():
    s = genesis()
    r = apply_transaction(s, tx(action=CoinbaseTransfer(ETHER // 10)), ctx(), SCHED)
    assert r.success
    assert s.balance_of("val") == ETHER // 10 + r.tip_paid


def test_fork_is_isolated():
    s = genesis()
    f = s.fork()
    apply_transaction(f, tx(action=SwapExactIn("ETH-USDC", NATIVE, ETHER)), ctx(), SCHED)
    assert s.pools["ETH-USDC"].reserve0 == 1000 * ETHER
    assert s.balance_of("alice") == 10 * ETHER
    assert s.nonce_of("alice") == 0


# ------------------------------------------------------------------------ chain
def test_build_block_skips_invalid_and_updates_base_fee():
    chain = Chain(genesis(), ChainParams(gas_limit=100_000))
    c = chain.next_context(12_000, "val")
    g = {"gas_limit": 21_000}
    txs = [tx(nonce=0, **g), tx(nonce=5, **g), tx(sender="bob", nonce=0, **g), tx(nonce=1, **g)]
    result = chain.build_block(txs, c, slot=1, proposer="val")
    assert [t.nonce for t in result.block.transactions] == [0, 0, 1]
    assert len(result.skipped) == 1
    assert chain.head_number == 0  # build does not mutate
    chain.append(result)
    assert chain.head_number == 1
    assert chain.head_state.nonce_of("alice") == 2
    # 63k used vs 50k target -> base fee rises
    assert chain.next_base_fee > chain.params.initial_base_fee
