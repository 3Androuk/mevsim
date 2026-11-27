from mevsim.chain import ETHER, GWEI, NATIVE, Transaction, Transfer, WorldState
from mevsim.mempool import FifoOrdering, Mempool, PriorityFeeOrdering


def tx(sender, nonce, tip, max_fee=100 * GWEI):
    return Transaction(sender, nonce, Transfer("x", 1), max_fee, tip, 21_000)


def state():
    s = WorldState()
    for a in "abc":
        s.credit(a, NATIVE, ETHER)
    return s


def test_replacement_requires_bump():
    m = Mempool()
    assert m.add(tx("a", 0, 10), now=0)
    assert not m.add(tx("a", 0, 10, max_fee=105 * GWEI), now=1)  # tip not bumped
    assert m.add(tx("a", 0, 11, max_fee=110 * GWEI), now=2)
    assert len(m) == 1
    assert m.get("a", 0).tx.max_priority_fee_per_gas == 11


def test_priority_ordering_respects_nonces():
    m = Mempool()
    m.add(tx("a", 0, 1 * GWEI), 0)
    m.add(tx("a", 1, 50 * GWEI), 1)
    m.add(tx("b", 0, 10 * GWEI), 2)
    m.add(tx("c", 1, 99 * GWEI), 3)  # gap: c has nonce 0 on chain -> not executable
    out = PriorityFeeOrdering().order(m, state(), base_fee=1 * GWEI)
    assert [(t.sender, t.nonce) for t in out] == [("b", 0), ("a", 0), ("a", 1)]


def test_fifo_ordering():
    m = Mempool()
    m.add(tx("b", 0, 50 * GWEI), 0)
    m.add(tx("a", 0, 1 * GWEI), 1)
    out = FifoOrdering().order(m, state(), base_fee=1 * GWEI)
    assert [t.sender for t in out] == ["b", "a"]


def test_excludes_underpriced_and_prunes():
    m = Mempool()
    m.add(tx("a", 0, 1, max_fee=5 * GWEI), 0)
    m.add(tx("b", 0, 1), 0)
    out = PriorityFeeOrdering().order(m, state(), base_fee=10 * GWEI)
    assert [t.sender for t in out] == ["b"]
    s = state()
    s.nonces["b"] = 1
    assert m.prune(s) == 1
    assert len(m) == 1
