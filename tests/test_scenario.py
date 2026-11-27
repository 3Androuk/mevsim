from mevsim.cli import main
from mevsim.metrics import blocks_frame, receipts_frame, summary
from mevsim.scenarios import basic_v2


def test_runs_and_produces_blocks():
    sim = basic_v2.build(seed=1, duration_s=600, n_traders=10).run()
    blocks = blocks_frame(sim.chain)
    receipts = receipts_frame(sim.chain)
    assert len(blocks) == 50  # 600 s / 12 s
    assert len(receipts) > 0
    assert receipts["success"].mean() > 0.5
    # every included tx was sent before its block
    assert (receipts["inclusion_delay_ms"] > 0).all()


def test_deterministic():
    a = summary(basic_v2.build(seed=42, duration_s=600).run().chain)
    b = summary(basic_v2.build(seed=42, duration_s=600).run().chain)
    c = summary(basic_v2.build(seed=43, duration_s=600).run().chain)
    assert a == b
    assert a != c


def _total(state, token):
    held = sum(v for (_, t), v in state.balances.items() if t == token)
    return held + sum(p.reserve_of(token) for p in state.pools.values())


def test_conservation_of_tokens():
    sim = basic_v2.build(seed=3, duration_s=600).run()
    g, h = sim.chain.genesis, sim.chain.head_state
    assert _total(g, "USDC") == _total(h, "USDC")
    burned = sum(b.burned for b in sim.chain.blocks)
    assert _total(g, "ETH") == _total(h, "ETH") + burned


def test_cli(tmp_path, capsys):
    assert main(["run", "basic_v2", "--duration", "120", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "blocks.csv").exists()
    assert '"blocks": 10' in capsys.readouterr().out
