"""World state: token balances, nonces and DEX pools.

``fork()`` returns an independent copy. Builders and searchers fork state to
simulate candidate blocks and bundles without touching the canonical chain.
Balances are kept in a flat ``(address, token) -> int`` dict so a fork is a
single shallow dict copy plus a copy of each pool's (small) reserve record.
"""

from __future__ import annotations

from dataclasses import dataclass

from mevsim.dex.uniswap_v2 import ZERO_ADDRESS, UniswapV2Pool

NATIVE = "ETH"
GWEI = 10**9
ETHER = 10**18


@dataclass(frozen=True)
class Token:
    symbol: str
    decimals: int

    def units(self, amount: float) -> int:
        """Human amount -> integer base units."""
        return int(round(amount * 10**self.decimals))

    def human(self, amount: int) -> float:
        return amount / 10**self.decimals


class Revert(Exception):
    """An action reverted. Gas is still charged; state changes of the action are not."""


class WorldState:
    def __init__(self) -> None:
        self.tokens: dict[str, Token] = {NATIVE: Token(NATIVE, 18)}
        self.balances: dict[tuple[str, str], int] = {}
        self.nonces: dict[str, int] = {}
        self.pools: dict[str, UniswapV2Pool] = {}

    # ------------------------------------------------------------------- fork
    def fork(self) -> WorldState:
        s = WorldState.__new__(WorldState)
        s.tokens = self.tokens  # immutable registry, shared
        s.balances = dict(self.balances)
        s.nonces = dict(self.nonces)
        s.pools = {k: p.copy() for k, p in self.pools.items()}
        return s

    # ----------------------------------------------------------------- tokens
    def register_token(self, token: Token) -> Token:
        if token.symbol in self.tokens and self.tokens[token.symbol] != token:
            raise ValueError(f"token {token.symbol} already registered differently")
        self.tokens = {**self.tokens, token.symbol: token}
        return token

    def balance_of(self, address: str, token: str = NATIVE) -> int:
        return self.balances.get((address, token), 0)

    def credit(self, address: str, token: str, amount: int) -> None:
        if amount < 0:
            raise ValueError("negative credit")
        if amount:
            key = (address, token)
            self.balances[key] = self.balances.get(key, 0) + amount

    def debit(self, address: str, token: str, amount: int) -> None:
        if amount < 0:
            raise ValueError("negative debit")
        key = (address, token)
        bal = self.balances.get(key, 0)
        if bal < amount:
            raise Revert(f"insufficient {token} balance")
        self.balances[key] = bal - amount

    def transfer(self, src: str, dst: str, token: str, amount: int) -> None:
        self.debit(src, token, amount)
        self.credit(dst, token, amount)

    def nonce_of(self, address: str) -> int:
        return self.nonces.get(address, 0)

    # ------------------------------------------------------------------ pools
    def add_pool(self, pool: UniswapV2Pool) -> UniswapV2Pool:
        for t in pool.tokens:
            if t not in self.tokens:
                raise ValueError(f"unknown token {t}; register it first")
        if pool.pool_id in self.pools:
            raise ValueError(f"duplicate pool {pool.pool_id}")
        self.pools[pool.pool_id] = pool
        return pool

    def pool(self, pool_id: str) -> UniswapV2Pool:
        try:
            return self.pools[pool_id]
        except KeyError:
            raise Revert(f"unknown pool {pool_id}") from None

    def seed_liquidity(self, pool_id: str, provider: str, amount0: int, amount1: int) -> int:
        """Genesis helper: mint LP directly without a transaction (no balances needed)."""
        pool = self.pools[pool_id]
        liquidity, locked = pool.mint(amount0, amount1)
        self.credit(provider, pool.lp_token, liquidity)
        self.credit(ZERO_ADDRESS, pool.lp_token, locked)
        return liquidity
