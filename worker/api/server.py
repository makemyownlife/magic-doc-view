"""FastAPI 应用装配与生命周期。

HTTP 服务和队列消费者跑在同一个进程里，共用 ``OfficeComponent`` 的转换槽位；
``HttpServerComponent`` 由 ``WorkerApplication`` 管理启停，和 Redis / Office 组件同构。
"""

# 注解延迟求值：本地 3.9 跑测试时 `X | None` 注解不求值
from __future__ import annotations

import logging
import threading
import time

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.routes import api_error_handler, router, set_service, validation_error_handler
from config import HttpConfig
from converter.factory import ConverterFactory
from service.direct_convert_service import DirectConvertService

logger = logging.getLogger(__name__)

# HTTP 服务 bind 的最长等待（秒）；超时视为启动失败
STARTUP_TIMEOUT_SECS = 15


def create_app(service: DirectConvertService) -> FastAPI:
    application = FastAPI(
        title="doc-view-worker",
        description=(
            "文档预览服务的转码 worker。提供 HTTP 直转接口：上传文档，同步转 PDF 后下载。"
            "Swagger UI 见 /docs，OpenAPI JSON 见 /openapi.json。"
        ),
        version="1.0.0",
    )
    set_service(service)
    application.include_router(router)
    # 所有错误响应统一为 CommonResult 格式（与 gateway 对齐）。
    # 注册到 Starlette 基类：fastapi.HTTPException 与路由未命中的 404 都走它
    application.add_exception_handler(StarletteHTTPException, api_error_handler)
    application.add_exception_handler(RequestValidationError, validation_error_handler)

    return application


class HttpServerComponent:
    """HTTP 服务组件：后台线程里跑 uvicorn，随 WorkerApplication 启停。"""

    def __init__(self, config: HttpConfig, converter_factory: ConverterFactory, full_config):
        self._config = config
        self._service = DirectConvertService(full_config, converter_factory)
        self._app = create_app(self._service)
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self._config.enabled:
            logger.info("HTTP 直转接口已关闭（http.enabled=false）")
            return
        server_config = uvicorn.Config(
            self._app,
            host=self._config.host,
            port=self._config.port,
            log_level="info",
            access_log=False,
        )
        self._server = uvicorn.Server(server_config)
        self._thread = threading.Thread(target=self._server.run, name="http-server", daemon=True)
        self._thread.start()
        # 等到真正 bind 成功（uvicorn 把 Server.started 置 True）再返回；
        # 端口被占等失败会让线程直接退出，在这里同步抛出，由 WorkerApplication
        # 走统一关闭流程，避免 HTTP 挂了主线程还在跑
        deadline = time.monotonic() + STARTUP_TIMEOUT_SECS
        while not self._server.started and self._thread.is_alive():
            if time.monotonic() > deadline:
                raise RuntimeError(
                    f"HTTP 直转接口启动超时：{self._config.host}:{self._config.port}"
                )
            time.sleep(0.05)
        if not self._server.started:
            raise RuntimeError(
                f"HTTP 直转接口启动失败：{self._config.host}:{self._config.port} 无法监听（端口被占？）"
            )
        logger.info("HTTP 直转接口就绪: http://%s:%d/docs", self._config.host, self._config.port)

    def wait(self) -> None:
        """阻塞到 HTTP 服务退出（仅做直转、不消费队列时作为主线程的等待点）。"""
        if self._thread is not None:
            self._thread.join()

    def stop(self) -> None:
        if self._thread is None:
            return
        if self._server is not None:
            self._server.should_exit = True
        self._thread.join(timeout=10)
        logger.info("HTTP 直转接口已关闭")
