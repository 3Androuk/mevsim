from mevsim.cli import main
from mevsim.scenarios import cex_arb_v2


def _total(state, token):
    held = sum(v for (_, t), v in state.balances.items() if t == token)
    return held + sum(p.reserve_of(token) for p in state.pools.values())


def run(**kw):
    kw.setdefault("duration_s", 1800)
    kw.setdefault("seed", 5)
    return cex_arb_v2.build(**kw).run()


def test_arbitrageur_keeps_pool_near_cex():
    with_arb = run(n_arbs=1).summary()
    without = run(n_arbs=0).summary()
    assert (
        with_arb["tracking"]["mean_abs_deviation_bps"]
        < 0.75 * without["tracking"]["mean_abs_deviation_bps"]
    )
    arb = with_arb["arbitrageurs"]["arb0"]
    assert arb["filled"] > 30
    assert arb["pnl"] > 0
    assert with_arb["lvr"]["lvr.CexDexArbitrageur"] > 0


def test_lp_identity_and_theory_present():
    lvr = run().summary()["lvr"]
    assert abs(lvr["lp_pnl_vs_rebalancing"] - (lvr["fees"] - lvr["lvr"])) < 1e-6
    assert lvr["theoretical_lvr_no_fees"] > 0


def test_competing_arbs_cause_reverts():
    arbs = run(n_arbs=3).summary()["arbitrageurs"]
    assert sum(a["reverted"] for a in arbs.values()) > sum(a["filled"] for a in arbs.values())


def test_deterministic_and_conserves_tokens():
    a, b = run(), run()
    assert a.summary() == b.summary()
    g, h = a.chain.genesis, a.chain.head_state
    assert _total(g, "USDC") == _total(h, "USDC")
    assert _total(g, "ETH") == _total(h, "ETH") + sum(blk.burned for blk in a.chain.blocks)


def test_jump_oracle_runs():
    s = run(oracle="jump", duration_s=600).summary()
    assert s["chain"]["blocks"] == 50
    assert "theoretical_lvr_no_fees" not in s["lvr"]


def test_cli_params(tmp_path, capsys):
    rc = main(["run", "cex_arb_v2", "--duration", "120", "-p", "n_arbs=2", "--out", str(tmp_path)])
    assert rc == 0
    assert (tmp_path / "markouts.csv").exists()
    assert '"arb1"' in capsys.readouterr().out


def test_realized_lvr_converges_to_theory():
    """With tiny fees and fast blocks, arbitrage LVR approaches sigma^2/8 * V * T."""
    ratios = []
    for seed in range(2):
        lvr = (
            cex_arb_v2.build(
                seed=seed,
                duration_s=2 * 3600,
                n_noise=0,
                n_informed=0,
                fee_bps=1,
                slot_time_ms=1_000,
                arb_lead_ms=200,
                arb_cex_fee_bps=0,
                arb_bid_fraction=0.1,
            )
            .run()
            .summary()["lvr"]
        )
        ratios.append(lvr["lvr"] / lvr["theoretical_lvr_no_fees"])
    assert all(0.8 < r < 1.25 for r in ratios), ratios
