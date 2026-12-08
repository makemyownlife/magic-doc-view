"""Worker 业务异常。"""


class TaskValidationError(ValueError):
    """队列任务字段不合法。"""


class UnsupportedFormatError(Exception):
    """文件格式不受支持。"""


class FormatMismatchError(Exception):
    """扩展名与文件真实类型不匹配。"""


class ConversionError(Exception):
    """文档转换失败。"""
