"""Redis 连接生命周期组件。"""

import logging
from typing import Optional

import redis

from config import RedisConfig

logger = logging.getLogger(__name__)


class RedisComponent:
    def __init__(self, config: RedisConfig):
        self._config = config
        self._pool: Optional[redis.ConnectionPool] = None
        self._client: Optional[redis.Redis] = None

    def start(self) -> redis.Redis:
        if self._client is not None:
            return self._client
        self._pool = redis.ConnectionPool.from_url(
            self._config.build_url(),
            decode_responses=False,
            max_connections=20,
            socket_connect_timeout=5,
            socket_timeout=10,
            health_check_interval=30,
        )
        self._client = redis.Redis(connection_pool=self._pool)
        self._client.ping()
        logger.info(
            "Redis 连接成功: %s:%s/%s",
            self._config.host,
            self._config.port,
            self._config.db,
        )
        return self._client

    @property
    def client(self) -> redis.Redis:
        if self._client is None:
            raise RuntimeError("RedisComponent 尚未启动")
        return self._client

    def stop(self) -> None:
        if self._pool is not None:
            self._pool.disconnect()
        self._pool = None
        self._client = None
        logger.info("Redis 连接已关闭")
