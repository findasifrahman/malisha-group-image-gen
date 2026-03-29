import json
from dataclasses import dataclass

from redis.asyncio import Redis


@dataclass(slots=True)
class QueueMessage:
    job_type: str
    payload: dict


class RedisQueue:
    def __init__(self, redis: Redis, namespace: str = "malisha") -> None:
        self.redis = redis
        self.namespace = namespace

    def _key(self, queue_name: str) -> str:
        return f"{self.namespace}:queue:{queue_name}"

    async def enqueue(self, queue_name: str, message: QueueMessage) -> None:
        await self.redis.rpush(self._key(queue_name), json.dumps({"job_type": message.job_type, "payload": message.payload}))

    async def dequeue(self, queue_name: str, timeout: int = 5) -> dict | None:
        result = await self.redis.blpop(self._key(queue_name), timeout=timeout)
        if not result:
            return None
        _, raw = result
        return json.loads(raw)
