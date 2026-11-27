"""Exogenous CEX price processes: the "oracle" of the simulation.

This plays the role of ABIDES' fundamental-value oracle. It is the price at which
arbitrageurs can hedge on a centralised exchange, and DEX pools get arbitraged
toward it.

Every process is a piecewise-constant path on a fixed grid of ``dt_ms``. Synthetic
paths are generated lazily and strictly in grid order from their own RNG, so the
path depends only on the seed, never on which agent queries it or when.
Prices are in human units (e.g. USDC per ETH).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Protocol

import numpy as np

MS_PER_YEAR = 365 * 24 * 3600 * 1000


class PriceOracle(Protocol):
    def price(self, t_ms: int) -> float: ...


class _LazyGridProcess:
    """Base for synthetic processes: log-price on a grid, extended on demand."""

    def __init__(self, s0: float, dt_ms: int, rng: np.random.Generator) -> None:
        if s0 <= 0:
            raise ValueError("s0 must be positive")
        if dt_ms <= 0:
            raise ValueError("dt_ms must be positive")
        self.s0 = float(s0)
        self.dt_ms = int(dt_ms)
        self.rng = rng
        self._log = np.array([math.log(s0)])

    @property
    def dt_years(self) -> float:
        return self.dt_ms / MS_PER_YEAR

    def _increments(self, n: int) -> np.ndarray:
        raise NotImplementedError

    def _ensure(self, idx: int) -> None:
        have = len(self._log)
        if idx < have:
            return
        n = max(idx + 1 - have, have)  # amortised doubling
        incs = self._increments(n)
        self._log = np.concatenate([self._log, self._log[-1] + np.cumsum(incs)])

    def price(self, t_ms: int) -> float:
        idx = max(0, int(t_ms) // self.dt_ms)
        self._ensure(idx)
        return float(math.exp(self._log[idx]))

    def path(self, t0_ms: int, t1_ms: int) -> tuple[np.ndarray, np.ndarray]:
        """Grid times and prices in [t0, t1]."""
        i0, i1 = max(0, t0_ms // self.dt_ms), t1_ms // self.dt_ms
        self._ensure(i1)
        idx = np.arange(i0, i1 + 1)
        return idx * self.dt_ms, np.exp(self._log[idx])


class GBM(_LazyGridProcess):
    """Geometric Brownian motion with annualised drift ``mu`` and volatility ``sigma``."""

    def __init__(
        self,
        s0: float,
        sigma: float,
        rng: np.random.Generator,
        mu: float = 0.0,
        dt_ms: int = 100,
    ) -> None:
        super().__init__(s0, dt_ms, rng)
        self.mu = mu
        self.sigma = sigma

    def _increments(self, n: int) -> np.ndarray:
        dt = self.dt_years
        z = self.rng.standard_normal(n)
        return (self.mu - 0.5 * self.sigma**2) * dt + self.sigma * math.sqrt(dt) * z


class JumpDiffusion(_LazyGridProcess):
    """Merton jump-diffusion: GBM plus Poisson jumps with normal log-jump sizes.

    The drift is compensated so ``mu`` stays the expected annual return.
    """

    def __init__(
        self,
        s0: float,
        sigma: float,
        rng: np.random.Generator,
        mu: float = 0.0,
        jump_intensity: float = 50.0,  # expected jumps per year
        jump_mean: float = 0.0,  # mean log-jump
        jump_std: float = 0.02,  # std of log-jump
        dt_ms: int = 100,
    ) -> None:
        super().__init__(s0, dt_ms, rng)
        self.mu = mu
        self.sigma = sigma
        self.jump_intensity = jump_intensity
        self.jump_mean = jump_mean
        self.jump_std = jump_std

    def _increments(self, n: int) -> np.ndarray:
        dt = self.dt_years
        k = math.exp(self.jump_mean + 0.5 * self.jump_std**2) - 1
        drift = (self.mu - 0.5 * self.sigma**2 - self.jump_intensity * k) * dt
        diffusion = self.sigma * math.sqrt(dt) * self.rng.standard_normal(n)
        n_jumps = self.rng.poisson(self.jump_intensity * dt, size=n)
        jumps = np.zeros(n)
        hit = np.nonzero(n_jumps)[0]
        for i in hit:
            jumps[i] = self.rng.normal(self.jump_mean, self.jump_std, size=n_jumps[i]).sum()
        return drift + diffusion + jumps


class HistoricalReplay:
    """Step-function replay of recorded prices.

    Times are rebased so the first observation sits at simulation time 0. Before
    the first and after the last observation the nearest price is held.
    """

    def __init__(self, times_ms: np.ndarray, prices: np.ndarray) -> None:
        times_ms = np.asarray(times_ms, dtype=np.int64)
        prices = np.asarray(prices, dtype=float)
        if len(times_ms) == 0 or len(times_ms) != len(prices):
            raise ValueError("need equally sized, non-empty times and prices")
        order = np.argsort(times_ms, kind="stable")
        self.times_ms = times_ms[order] - times_ms[order][0]
        self.prices = prices[order]

    @classmethod
    def from_csv(
        cls,
        path: str | Path,
        time_col: str = "timestamp",
        price_col: str = "price",
        time_unit: str = "ms",
    ) -> HistoricalReplay:
        import pandas as pd

        df = pd.read_csv(path)
        scale = {"ms": 1, "s": 1000, "us": 1e-3, "ns": 1e-6}[time_unit]
        return cls((df[time_col].to_numpy() * scale).astype(np.int64), df[price_col].to_numpy())

    def price(self, t_ms: int) -> float:
        i = int(np.searchsorted(self.times_ms, t_ms, side="right")) - 1
        return float(self.prices[max(i, 0)])


def realized_vol(oracle: PriceOracle, t0_ms: int, t1_ms: int, step_ms: int) -> float:
    """Annualised realised volatility of the oracle sampled every ``step_ms``."""
    ts = np.arange(t0_ms, t1_ms + 1, step_ms)
    p = np.array([oracle.price(int(t)) for t in ts])
    r = np.diff(np.log(p))
    return float(r.std(ddof=1) * math.sqrt(MS_PER_YEAR / step_ms)) if len(r) > 1 else 0.0
