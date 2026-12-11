"""HTTP 直转路由。

响应契约与 gateway 对齐：成功返回产物文件流（PDF 为 ``application/pdf``，
HTML 为 ``text/html; charset=utf-8``），失败返回 ``CommonResult`` JSON
（``{"code": ..., "msg": ...}``）。
"""

# 注解延迟求值：本地 3.9 跑测试时 `X | None` 模块级注解不求值
from __future__ import annotations

import logging

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.schemas import (
    ERROR_BAD_REQUEST,
    ERROR_FORMAT_UNSUPPORTED,
    ERROR_PAYLOAD_TOO_LARGE,
    ERROR_TRANSCODE_FAILED,
    SUCCESS,
    HealthData,
    HealthResult,
)
from domain.errors import ConversionError, FormatMismatchError, UnsupportedFormatError
from service.direct_convert_service import DirectConvertService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["convert"])


class ApiError(HTTPException):
    """带业务错误码的 HTTP 异常，响应体为 CommonResult 格式。"""

    def __init__(self, status_code: int, code: int, msg: str):
        super().__init__(status_code=status_code, detail={"code": code, "msg": msg})


@router.post(
    "/convert",
    summary="上传文档并转为 PDF/HTML",
    description=(
        "接收 doc/docx/xls/xlsx/ppt/pptx/pdf，同步转换后以文件流返回（"
        "`Content-Disposition: attachment`，可直接下载）。\n\n"
        "pdf 直通原样返回；Office 文档经 LibreOffice 转换（xls/xlsx → HTML，"
        "其余 → PDF），耗时视文件大小而定。"
        "失败时返回 CommonResult JSON：`{\"code\": 1000700002, \"msg\": \"...\"}`。"
    ),
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                "application/pdf": {},
                "text/html": {},
            },
            "description": "产物文件流（PDF 或 HTML）",
        },
        400: {"description": "未提供文件 / 扩展名不受支持 / 魔数校验失败（code=400 或 1000700002）"},
        413: {"description": "文件超过大小上限（code=413）"},
        500: {"description": "LibreOffice 转换失败（code=1000700003 或 500）"},
    },
)
async def convert(
    file: UploadFile = File(..., description="待转换的文档，支持 doc/docx/xls/xlsx/ppt/pptx/pdf"),
):
    service = get_service()
    if not file.filename:
        raise ApiError(400, ERROR_BAD_REQUEST, "缺少文件名")

    max_bytes = service.max_upload_bytes
    content = await file.read()
    if len(content) > max_bytes:
        raise ApiError(413, ERROR_PAYLOAD_TOO_LARGE, f"文件超过大小上限 {max_bytes // (1024 * 1024)}MB")

    try:
        output_path, download_name = service.convert(file.filename, content)
    except UnsupportedFormatError as exc:
        raise ApiError(400, ERROR_FORMAT_UNSUPPORTED, str(exc))
    except FormatMismatchError as exc:
        raise ApiError(400, ERROR_FORMAT_UNSUPPORTED, str(exc))
    except (ConversionError, OSError) as exc:
        logger.exception("HTTP 直转失败: file=%s", file.filename)
        raise ApiError(500, ERROR_TRANSCODE_FAILED, f"文档转码失败：{exc}")

    media_type = "text/html; charset=utf-8" if download_name.endswith(".html") else "application/pdf"
    return FileResponse(
        output_path,
        media_type=media_type,
        filename=download_name,
        # Starlette 要求 BackgroundTask 对象（其 __call__ 为 async）；直接传同步可调用对象
        # 会在响应收尾阶段 await None 抛 TypeError
        background=BackgroundTask(service.cleanup, output_path),
    )


@router.get(
    "/health",
    tags=["system"],
    summary="健康检查",
    response_model=HealthResult,
)
async def health():
    return HealthResult(code=SUCCESS, msg="", data=HealthData(status="ok", service="doc-view-worker"))


# 服务实例由 server.create_app 注入；保持模块级访问便于路由解耦
_service: DirectConvertService | None = None


def set_service(service: DirectConvertService) -> None:
    global _service
    _service = service


def get_service() -> DirectConvertService:
    if _service is None:
        raise ApiError(503, 503, "直转服务未就绪")
    return _service


async def api_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """把 HTTPException 统一包成 CommonResult（404 / 413 / 自定义 ApiError）。"""
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        code, msg = exc.detail["code"], exc.detail.get("msg", "")
    else:
        # FastAPI 原生异常（如 404）：detail 不是业务格式，原样放进 msg
        code = exc.status_code
        msg = exc.detail if isinstance(exc.detail, str) else "请求参数不正确"
    return JSONResponse(status_code=exc.status_code, content={"code": code, "msg": msg})


async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI 请求校验失败（422）→ CommonResult，msg 取第一条可读错误。"""
    errors = exc.errors()
    if errors:
        first = errors[0]
        loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        msg = f"{loc}: {first.get('msg', '请求参数不正确')}" if loc else str(first.get("msg"))
    else:
        msg = "请求参数不正确"
    return JSONResponse(status_code=422, content={"code": ERROR_BAD_REQUEST, "msg": msg})
