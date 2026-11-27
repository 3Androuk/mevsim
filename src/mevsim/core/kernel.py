"""Discrete-event simulation kernel.

Like ABIDES, the kernel owns a single global clock and a priority queue of events.
Agents never call each other directly: they exchange messages through the kernel,
and every message is delayed by a latency model. Time is an integer number of
milliseconds since the start of the simulation.
"""

from __future__ import annotations

import heapq
import itertools
import zlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from mevsim.core.latency import ConstantLatency, LatencyModel

if TYPE_CHECKING:
    from mevsim.core.agent import Agent


_WAKEUP = "wakeup"
_MESSAGE = "message"


@dataclass(order=True)
class _Event:
    time: int
    seq: int
    kind: str = field(compare=False)
    recipient: int = field(compare=False)
    sender: int | None = field(compare=False, default=None)
    payload: Any = field(compare=False, default=None)


def derive_rng(seed: int, name: str) -> np.random.Generator:
    """Deterministic RNG stream keyed by (seed, name).

    Keying on the agent's name (not its index) means adding an agent to a scenario
    does not perturb the random streams of the other agents.
    """
    key = zlib.crc32(name.encode("utf-8"))
    return np.random.default_rng(np.random.SeedSequence(entropy=seed, spawn_key=(key,)))


class Kernel:
    def __init__(
        self,
        *,
        stop_time: int,
        seed: int = 0,
        start_time: int = 0,
        latency: LatencyModel | None = None,
    ) -> None:
        if stop_time <= start_time:
            raise ValueError("stop_time must be after start_time")
        self.seed = seed
        self.start_time = start_time
        self.stop_time = stop_time
        self.latency = latency or ConstantLatency(0)
        self.rng = derive_rng(seed, "__kernel__")

        self.agents: list[Agent] = []
        self._by_name: dict[str, int] = {}
        self._queue: list[_Event] = []
        self._seq = itertools.count()
        self.now = start_time
        self._current_agent: int | None = None
        self._running = False

        self.event_log: list[dict[str, Any]] = []
        self.messages_delivered = 0

    # ------------------------------------------------------------------ setup
    def add_agent(self, agent: Agent) -> int:
        if agent.name in self._by_name:
            raise ValueError(f"duplicate agent name {agent.name!r}")
        agent_id = len(self.agents)
        self.agents.append(agent)
        self._by_name[agent.name] = agent_id
        agent.attach(self, agent_id, derive_rng(self.seed, agent.name))
        return agent_id

    def id_of(self, name: str) -> int:
        return self._by_name[name]

    def agent(self, name_or_id: str | int) -> Agent:
        if isinstance(name_or_id, str):
            name_or_id = self._by_name[name_or_id]
        return self.agents[name_or_id]

    # ------------------------------------------------------------- scheduling
    def _push(self, event: _Event) -> None:
        heapq.heappush(self._queue, event)

    def send(self, sender: int, recipient: int, message: Any, extra_delay: int = 0) -> int:
        """Send a message; returns its delivery time."""
        delay = self.latency.delay(sender, recipient, self.rng)
        if self._current_agent == sender:
            delay += self.agents[sender].compute_delay
        deliver_at = self.now + max(0, int(delay)) + max(0, int(extra_delay))
        self._push(_Event(deliver_at, next(self._seq), _MESSAGE, recipient, sender, message))
        return deliver_at

    def set_wakeup(self, agent_id: int, time: int) -> None:
        if time < self.now:
            raise ValueError(f"cannot schedule wakeup in the past ({time} < {self.now})")
        self._push(_Event(int(time), next(self._seq), _WAKEUP, agent_id))

    # ---------------------------------------------------------------- logging
    def log(self, agent_name: str, event: str, **fields: Any) -> None:
        self.event_log.append({"time": self.now, "agent": agent_name, "event": event, **fields})

    # -------------------------------------------------------------------- run
    def run(self) -> None:
        if self._running:
            raise RuntimeError("kernel is already running")
        self._running = True
        for agent in self.agents:
            agent.kernel_starting(self.start_time)

        while self._queue and self._queue[0].time <= self.stop_time:
            event = heapq.heappop(self._queue)
            self.now = event.time
            agent = self.agents[event.recipient]
            self._current_agent = event.recipient
            if event.kind == _WAKEUP:
                agent.wakeup(self.now)
            else:
                self.messages_delivered += 1
                agent.receive(self.now, event.sender, event.payload)
            self._current_agent = None

        self.now = self.stop_time
        for agent in self.agents:
            agent.kernel_stopping()
        self._running = False

    def event_log_frame(self):
        import pandas as pd

        return pd.DataFrame(self.event_log)
