"""HTTP 接口的响应模型，与 gateway 的 CommonResult<T> 契约对齐。

```json
{"code": 0, "data": {...}, "msg": ""}      // 成功
{"code": 1000700002, "msg": "文档格式不支持"} // 失败，无 data
```

错误码取值与 gateway/src/domain/result_enum.rs 的 doc 段保持一致：
BAD_REQUEST(400) / PAYLOAD_TOO_LARGE(413) / DOC_FORMAT_UNSUPPORTED(1000700002) /
DOC_TRANSCODE_FAILED(1000700003) / INTERNAL_SERVER_ERROR(500)。
"""

from typing import Optional

from pydantic import BaseModel

# 通用错误码（对齐 gateway ErrorCodeConstants）
SUCCESS = 0
ERROR_BAD_REQUEST = 400
ERROR_PAYLOAD_TOO_LARGE = 413
ERROR_INTERNAL = 500

# 文档业务错误码（对齐 gateway doc_error_code_constants）
ERROR_FORMAT_UNSUPPORTED = 1_000_700_002
ERROR_TRANSCODE_FAILED = 1_000_700_003


class CommonResult(BaseModel):
    """通用返回结果，与 gateway 同名结构体字段一致：code / data / msg。"""

    code: int
    msg: str = ""
    data: Optional[dict] = None

    @classmethod
    def ok(cls, data: Optional[dict] = None) -> "CommonResult":
        return cls(code=SUCCESS, msg="", data=data)

    @classmethod
    def error(cls, code: int, msg: str) -> "CommonResult":
        return cls(code=code, msg=msg, data=None)


class HealthData(BaseModel):
    status: str
    service: str


class HealthResult(CommonResult):
    """/health 响应。"""

    data: Optional[HealthData] = None
