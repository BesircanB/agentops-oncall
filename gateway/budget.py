"""Monthly budget and rate limit per app, counted in Redis.

Redis changes a counter in one step, so two calls at the same moment can't
both take the last cent. Money is counted in millionths of a dollar.
"""

import math
from datetime import datetime, timezone

MICRO = 1_000_000


class Refused(Exception):
    pass


class Budget:
    def __init__(self, redis, monthly_usd: float, per_minute: int):
        self.redis, self.cap, self.per_minute = redis, int(monthly_usd * MICRO), per_minute

    async def check_rate(self, app: str) -> None:
        key = f"rate:{app}:{datetime.now(timezone.utc):%Y%m%d%H%M}"
        async with self.redis.pipeline(transaction=True) as p:
            count, _ = await p.incr(key).expire(key, 120).execute()
        if count > self.per_minute:
            raise Refused(f"more than {self.per_minute} calls in one minute")

    async def reserve(self, app: str, usd: float) -> tuple[str, int]:
        """Book the highest possible price before the call. settle() corrects it."""
        key, amount = f"spend:{app}:{datetime.now(timezone.utc):%Y%m}", math.ceil(usd * MICRO)
        async with self.redis.pipeline(transaction=True) as p:
            total, _ = await p.incrby(key, amount).expire(key, 70 * 24 * 3600).execute()
        if total > self.cap:
            await self.redis.decrby(key, amount)
            raise Refused(f"the monthly budget of ${self.cap / MICRO:.2f} is used up")
        return key, amount

    async def settle(self, booking: tuple[str, int], actual_usd: float) -> None:
        key, amount = booking
        await self.redis.incrby(key, math.ceil(actual_usd * MICRO) - amount)

    async def spent(self, app: str) -> float:
        return int(await self.redis.get(f"spend:{app}:{datetime.now(timezone.utc):%Y%m}") or 0) / MICRO
