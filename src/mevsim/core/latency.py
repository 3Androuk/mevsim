"""Latency models: how long a message takes to travel between two agents (ms)."""

from __future__ import annotations

from typing import Protocol

import numpy as np


class LatencyModel(Protocol):
    def delay(self, sender: int, recipient: int, rng: np.random.Generator) -> int: ...


class ConstantLatency:
    def __init__(self, ms: int) -> None:
        self.ms = int(ms)

    def delay(self, sender: int, recipient: int, rng: np.random.Generator) -> int:
        return self.ms


class JitterLatency:
    """Base latency plus lognormal jitter, optionally with per-agent overrides.

    ``per_agent`` maps an agent id to an extra fixed delay on every message it sends
    or receives, a crude way to model co-located (fast) vs. remote (slow) agents.
    """

    def __init__(
        self,
        base_ms: int,
        jitter_sigma: float = 0.5,
        jitter_scale_ms: float = 10.0,
        per_agent: dict[int, int] | None = None,
    ) -> None:
        self.base_ms = int(base_ms)
        self.jitter_sigma = jitter_sigma
        self.jitter_scale_ms = jitter_scale_ms
        self.per_agent = per_agent or {}

    def delay(self, sender: int, recipient: int, rng: np.random.Generator) -> int:
        jitter = 0.0
        if self.jitter_scale_ms:
            jitter = self.jitter_scale_ms * rng.lognormal(0.0, self.jitter_sigma)
        extra = self.per_agent.get(sender, 0) + self.per_agent.get(recipient, 0)
        return int(self.base_ms + jitter + extra)


class MatrixLatency:
    """Pairwise latency matrix (ms), e.g. derived from a network topology."""

    def __init__(self, matrix: np.ndarray, jitter_ms: float = 0.0) -> None:
        self.matrix = np.asarray(matrix)
        self.jitter_ms = jitter_ms

    def delay(self, sender: int, recipient: int, rng: np.random.Generator) -> int:
        base = float(self.matrix[sender, recipient])
        if self.jitter_ms:
            base += rng.exponential(self.jitter_ms)
        return int(base)
