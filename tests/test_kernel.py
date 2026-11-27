from mevsim.core import Agent, ConstantLatency, JitterLatency, Kernel


class Pinger(Agent):
    def __init__(self, name, peer, n):
        super().__init__(name)
        self.peer, self.n, self.received = peer, n, []

    def kernel_starting(self, start_time):
        if self.n:
            self.set_wakeup(start_time + 5)

    def wakeup(self, now):
        self.send(self.peer, ("ping", 0))

    def receive(self, now, sender, message):
        self.received.append((now, message))
        kind, i = message
        if i < 5:
            self.send(sender, ("pong" if kind == "ping" else "ping", i + 1))


def _run(seed, latency):
    k = Kernel(stop_time=10_000, seed=seed, latency=latency)
    a = Pinger("a", "b", 1)
    b = Pinger("b", "a", 0)
    k.add_agent(a)
    k.add_agent(b)
    k.run()
    return a, b, k


def test_constant_latency_timing():
    a, b, k = _run(0, ConstantLatency(100))
    assert [t for t, _ in b.received] == [105, 305, 505]
    assert [t for t, _ in a.received] == [205, 405, 605]
    assert k.messages_delivered == 6


def test_deterministic_with_seed():
    r1 = _run(7, JitterLatency(10, jitter_scale_ms=20))
    r2 = _run(7, JitterLatency(10, jitter_scale_ms=20))
    r3 = _run(8, JitterLatency(10, jitter_scale_ms=20))
    assert r1[0].received == r2[0].received
    assert r1[0].received != r3[0].received


def test_stop_time_respected():
    k = Kernel(stop_time=250, latency=ConstantLatency(100))
    a, b = Pinger("a", "b", 1), Pinger("b", "a", 0)
    k.add_agent(a)
    k.add_agent(b)
    k.run()
    assert [t for t, _ in b.received] == [105]
    assert [t for t, _ in a.received] == [205]


def test_agent_rng_independent_of_other_agents():
    k1 = Kernel(stop_time=1, seed=3)
    x = Agent("x")
    k1.add_agent(x)
    k2 = Kernel(stop_time=1, seed=3)
    k2.add_agent(Agent("other"))
    y = Agent("x")
    k2.add_agent(y)
    assert x.rng.random() == y.rng.random()


def test_compute_delay_added():
    class Slow(Pinger):
        compute_delay = 40

    k = Kernel(stop_time=10_000, latency=ConstantLatency(100))
    a, b = Slow("a", "b", 1), Pinger("b", "a", 0)
    k.add_agent(a)
    k.add_agent(b)
    k.run()
    assert b.received[0][0] == 5 + 100 + 40
