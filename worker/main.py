"""Worker 启动入口：``python main.py``。"""

import sys

from application import WorkerApplication
from config import ConfigError, load_config
from component.logging_component import setup_logging


def main() -> None:
    try:
        config = load_config()
    except ConfigError as error:
        # 配置缺失属启动期错误：说清缺什么，不带着隐式默认值继续跑
        print(f"启动失败：{error}", file=sys.stderr)
        sys.exit(1)
    setup_logging(config.log_level)
    WorkerApplication(config).run()


if __name__ == "__main__":
    main()
