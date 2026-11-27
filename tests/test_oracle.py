import math

import numpy as np
import pytest

from mevsim.core import derive_rng
from mevsim.oracle import GBM, MS_PER_YEAR, HistoricalReplay, JumpDiffusion, realized_vol


def test_gbm_deterministic_and_query_order_independent():
    a = GBM(3000, 0.8, derive_rng(1, "o"))
    b = GBM(3000, 0.8, derive_rng(1, "o"))
    ts = [0, 50_000, 1_000, 3_600_000, 12_345]
    pa = [a.price(t) for t in ts]
    pb = [b.price(t) for t in sorted(ts)]
    assert dict(zip(ts, pa, strict=True)) == dict(zip(sorted(ts), pb, strict=True))
    assert a.price(0) == pytest.approx(3000)


def test_gbm_piecewise_constant_on_grid():
    g = GBM(100, 0.5, derive_rng(0, "o"), dt_ms=100)
    assert g.price(1_000) == g.price(1_099)


def test_gbm_volatility():
    sigma = 0.8
    g = GBM(3000, sigma, derive_rng(2, "o"), dt_ms=1_000)
    est = realized_vol(g, 0, 7 * 24 * 3600 * 1000, 60_000)  # one week, 1-min returns
    assert est == pytest.approx(sigma, rel=0.05)


def test_jump_diffusion_has_fat_tails():
    jd = JumpDiffusion(
        100, 0.2, derive_rng(3, "o"), jump_intensity=20_000, jump_std=0.01, dt_ms=1_000
    )
    _, p = jd.path(0, 2 * 24 * 3600 * 1000)
    r = np.diff(np.log(p))
    kurt = ((r - r.mean()) ** 4).mean() / r.var() ** 2
    assert kurt > 5  # Gaussian would be ~3


def test_historical_replay(tmp_path):
    csv = tmp_path / "px.csv"
    csv.write_text("timestamp,price\n1000,10\n1002,11\n1005,12\n")
    o = HistoricalReplay.from_csv(csv, time_unit="s")
    assert o.price(-5) == 10
    assert o.price(0) == 10
    assert o.price(1_999) == 10
    assert o.price(2_000) == 11
    assert o.price(10**9) == 12


def test_ms_per_year():
    assert MS_PER_YEAR == 31_536_000_000
    assert math.isclose(GBM(1, 1, derive_rng(0, "x"), dt_ms=1000).dt_years, 1 / 31_536_000)
