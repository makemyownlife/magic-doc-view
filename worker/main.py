"""Worker 启动入口：``python main.py``。"""

from application import WorkerApplication
from config import load_config
from infrastructure.logging_component import setup_logging


def main() -> None:
    config = load_config()
    setup_logging(config.log_level)
    WorkerApplication(config).run()


if __name__ == "__main__":
    main()
