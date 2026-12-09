"""Per-key limits: a token bucket per minute, a daily quota, and a cap on requests in flight.

The same limiter as the Alexandria Open KG gateway, copied so this package stands alone.
Sign-in-free callers get their own identity per address (``open:<hash>``) and tighter limits.

The counters live in memory, so the service runs as one replica (railway.json pins it). A
restart refills every bucket and resets the day's counts. Failed key checks have their own
small bucket per client address, and every key check that must ask Supabase shares one
global budget, so a flood of bad keys cannot reach Supabase at an unbounded rate.
"""
from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str | None  # None, "rate_limited", "daily_quota" or "too_many_in_flight"
    retry_after: float
    limit_per_minute: int
    remaining: int
    daily_remaining: int


@dataclass(frozen=True)
class Limits:
    per_minute: int
    burst: int
    daily_quota: int
    max_in_flight: int


_FIELDS = ("per_minute", "burst", "daily_quota", "max_in_flight")


def parse_overrides(raw: str | None, default: Limits) -> dict[str, Limits]:
    """Per-key limits from JSON: {"key:<uuid>": {"per_minute": 600, "daily_quota": 50000}, ...}.

    The key is the non-secret id the access log shows ("key:<row id>", "static:<hash>" or "open:<hash>"). Missing
    fields keep the default. A malformed setting raises, so a typo fails the deploy, not the limits.
    """
    if not raw or not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("GATEWAY_KEY_LIMITS is a JSON object keyed by key id")  # noqa: TRY004 - a bad setting, like the others
    out: dict[str, Limits] = {}
    for key_id, entry in data.items():
        if not isinstance(entry, dict) or set(entry) - set(_FIELDS):
            raise ValueError(f"GATEWAY_KEY_LIMITS[{key_id!r}] may set only {', '.join(_FIELDS)}")
        values = {f: int(entry.get(f, getattr(default, f))) for f in _FIELDS}
        if min(values.values()) < 1:
            raise ValueError(f"GATEWAY_KEY_LIMITS[{key_id!r}]: every limit must be at least 1")
        out[str(key_id)] = Limits(**values)
    return out


class RateLimiter:
    def __init__(
        self,
        *,
        per_minute: int,
        burst: int,
        daily_quota: int,
        max_in_flight: int,
        overrides: dict[str, Limits] | None = None,
        clock=time.monotonic,
        wall=time.time,
    ):
        self.default = Limits(per_minute, max(1, burst), daily_quota, max_in_flight)
        self.overrides = dict(overrides or {})
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}
        self._days: dict[str, tuple[int, int]] = {}  # key -> (UTC day number, count)
        self._in_flight: dict[str, int] = {}

    def limits_for(self, key: str) -> Limits:
        return self.overrides.get(key, self.default)

    def _day(self) -> int:
        return int(self._wall() // 86400)

    def acquire(self, key: str) -> Decision:
        """Take one request for ``key``. A refused request takes nothing."""
        lim = self.limits_for(key)
        rate = lim.per_minute / 60.0
        capacity = float(lim.burst)
        with self._lock:
            now = self._clock()
            day = self._day()
            used_day, used = self._days.get(key, (day, 0))
            if used_day != day:
                used = 0
            if used >= lim.daily_quota:
                until_midnight = 86400 - (self._wall() % 86400)
                return Decision(False, "daily_quota", until_midnight, lim.per_minute, 0, 0)
            if self._in_flight.get(key, 0) >= lim.max_in_flight:
                return Decision(False, "too_many_in_flight", 1.0, lim.per_minute, 0, lim.daily_quota - used)
            tokens, last = self._buckets.get(key, (capacity, now))
            tokens = min(capacity, tokens + (now - last) * rate)
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                wait = (1.0 - tokens) / rate if rate > 0 else 60.0
                return Decision(False, "rate_limited", wait, lim.per_minute, 0, lim.daily_quota - used)
            self._buckets[key] = (tokens - 1.0, now)
            self._days[key] = (day, used + 1)
            self._in_flight[key] = self._in_flight.get(key, 0) + 1
            return Decision(True, None, 0.0, lim.per_minute, int(tokens - 1.0), lim.daily_quota - used - 1)

    def release(self, key: str) -> None:
        with self._lock:
            count = self._in_flight.get(key, 0) - 1
            if count > 0:
                self._in_flight[key] = count
            else:
                self._in_flight.pop(key, None)


class FailedAuthLimiter:
    """A small bucket per client address for requests whose key is missing or wrong.

    The table holds at most ``max_addresses`` addresses. When it is full, the address seen least
    recently goes first. An address that keeps sending bad keys is seen again and again, so it
    stays in the table and keeps its empty bucket; a spray of new addresses cannot reset it.
    """

    def __init__(self, per_minute: int, clock=time.monotonic, max_addresses: int = 50_000):
        self.per_minute = per_minute
        self.capacity = float(max(5, per_minute // 2))
        self.max_addresses = max(1, max_addresses)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def _tokens(self, address: str, now: float) -> float:
        tokens, last = self._buckets.get(address, (self.capacity, now))
        return min(self.capacity, tokens + (now - last) * (self.per_minute / 60.0))

    def blocked(self, address: str) -> bool:
        """True when ``address`` has no failure left. Takes nothing: checked before a key lookup."""
        with self._lock:
            return self._tokens(address, self._clock()) < 1.0

    def allow(self, address: str) -> bool:
        """Count one failed key check for ``address``. False when it has used up its bucket."""
        with self._lock:
            now = self._clock()
            tokens = self._tokens(address, now)
            allowed = tokens >= 1.0
            self._buckets[address] = (tokens - 1.0 if allowed else tokens, now)
            self._buckets.move_to_end(address)
            while len(self._buckets) > self.max_addresses:
                self._buckets.popitem(last=False)  # the address seen least recently
            return allowed

    def __len__(self) -> int:
        return len(self._buckets)


class LookupBudget:
    """One bucket for every key check that has to ask the key store (Supabase), whatever address
    the caller claims. Over the budget the gateway answers 429 without asking the store."""

    def __init__(self, per_second: float, clock=time.monotonic):
        self.per_second = max(0.1, float(per_second))
        self.capacity = max(1.0, self.per_second * 2)
        self._clock = clock
        self._lock = threading.Lock()
        self._tokens = self.capacity
        self._last = clock()

    def take(self) -> bool:
        with self._lock:
            now = self._clock()
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.per_second)
            self._last = now
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True
