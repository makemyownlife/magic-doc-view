"""doc-view-worker 入口。

启动流程：加载配置 → 初始化日志 → 连接 Redis → 进入队列消费循环。
"""

import logging
import logging.handlers
import os
import sys

import redis

from config import load_config
from consumer import run_consumer


def setup_logging(level: str) -> None:
    os.makedirs("logs", exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.handlers.TimedRotatingFileHandler(
                "logs/doc-view-worker.log", when="midnight", backupCount=30, encoding="utf-8"
            ),
        ],
    )


def main() -> None:
    config = load_config()
    setup_logging(config.log_level)
    logging.getLogger(__name__).info(
        "worker 启动: name=%s environment=%s", config.name, config.environment
    )

    os.makedirs(config.work_dir, exist_ok=True)
    os.makedirs(config.transcode.output_dir, exist_ok=True)

    client = redis.Redis.from_url(
        config.redis.build_url(),
        decode_responses=True,
        socket_connect_timeout=5,
    )
    client.ping()
    logging.getLogger(__name__).info("Redis 连接成功: %s:%s/%d", config.redis.host, config.redis.port, config.redis.db)

    run_consumer(config, client)


if __name__ == "__main__":
    main()
