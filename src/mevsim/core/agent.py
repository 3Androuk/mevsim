"""Agent base class.

Subclasses override the lifecycle hooks:

* ``kernel_starting(start_time)`` – called once before the first event.
* ``wakeup(now)`` – called when a previously scheduled wakeup fires.
* ``receive(now, sender, message)`` – called when a message is delivered.
* ``kernel_stopping()`` – called once after the last event.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from mevsim.core.kernel import Kernel


class Agent:
    #: Extra delay (ms) added to every message the agent sends while handling an
    #: event – models the agent's own computation time (e.g. a searcher simulating).
    compute_delay: int = 0

    def __init__(self, name: str) -> None:
        self.name = name
        self.id: int = -1
        self.kernel: Kernel | None = None
        self.rng: np.random.Generator = np.random.default_rng(0)

    def attach(self, kernel: Kernel, agent_id: int, rng: np.random.Generator) -> None:
        self.kernel = kernel
        self.id = agent_id
        self.rng = rng

    # ---------------------------------------------------------------- helpers
    @property
    def now(self) -> int:
        assert self.kernel is not None
        return self.kernel.now

    @property
    def address(self) -> str:
        """On-chain address of the agent (one EOA per agent)."""
        return self.name

    def send(self, recipient: int | str, message: Any, extra_delay: int = 0) -> int:
        assert self.kernel is not None
        if isinstance(recipient, str):
            recipient = self.kernel.id_of(recipient)
        return self.kernel.send(self.id, recipient, message, extra_delay)

    def set_wakeup(self, time: int) -> None:
        assert self.kernel is not None
        self.kernel.set_wakeup(self.id, time)

    def log(self, event: str, **fields: Any) -> None:
        assert self.kernel is not None
        self.kernel.log(self.name, event, **fields)

    # -------------------------------------------------------------- lifecycle
    def kernel_starting(self, start_time: int) -> None:
        pass

    def wakeup(self, now: int) -> None:
        pass

    def receive(self, now: int, sender: int | None, message: Any) -> None:
        pass

    def kernel_stopping(self) -> None:
        pass

    def __repr__(self) -> str:
        return f"{type(self).__name__}(name={self.name!r}, id={self.id})"
