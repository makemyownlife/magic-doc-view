"""源文件下载：httpx 流式拉取，限时限量。

已知边界（见实施计划风险项）：gateway 侧已做首跳 SSRF 校验（含 DNS 解析 IP
黑名单）；本模块跟随重定向时不对中间跳二次校验，属本阶段接受的风险。
"""

import logging
import os
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)


class DownloadError(Exception):
    """下载失败（网络/超时/超限）。"""


def download(
    url: str,
    task_dir: str,
    file_ext: str,
    max_mb: int,
    timeout_secs: int,
) -> str:
    """下载源文件到 task_dir，返回落盘路径。

    Content-Length 预检超限直接拒；无 Content-Length 的流按累计字节数中断删除。

    # 参数
    - url: 源文件地址（gateway 已校验）
    - task_dir: 本任务工作目录
    - file_ext: 扩展名（落盘命名 src.{ext}）
    - max_mb: 大小上限（MB）
    - timeout_secs: 总超时（秒）

    # 返回
    落盘文件路径

    # 异常
    - DownloadError: 网络/超时/超限
    """
    max_bytes = max_mb * 1024 * 1024
    dest = os.path.join(task_dir, f"src.{file_ext}")
    started = time.perf_counter()

    try:
        # trust_env=False：不读 HTTP_PROXY/HTTPS_PROXY/ALL_PROXY 等环境变量。
        # 服务端下载不应继承启动终端的桌面代理（如 127.0.0.1:7897 的 Clash），
        # 否则容器/其他环境里代理不可达，表现为 503 unable to connect to HTTP proxy
        with httpx.Client(
            follow_redirects=True, timeout=timeout_secs, trust_env=False
        ) as client:
            with client.stream("GET", url) as resp:
                resp.raise_for_status()

                content_length = resp.headers.get("content-length")
                if content_length and int(content_length) > max_bytes:
                    raise DownloadError(f"文件超过大小限制（{max_mb}MB）")

                received = 0
                with open(dest, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=64 * 1024):
                        received += len(chunk)
                        if received > max_bytes:
                            raise DownloadError(
                                f"文件超过大小限制（{max_mb}MB）"
                            )
                        f.write(chunk)
    except DownloadError:
        Path(dest).unlink(missing_ok=True)
        raise
    except (httpx.HTTPError, OSError) as e:
        Path(dest).unlink(missing_ok=True)
        raise DownloadError(f"源文件下载失败: {e}") from e

    if received == 0:
        Path(dest).unlink(missing_ok=True)
        raise DownloadError("源文件内容为空")

    elapsed = time.perf_counter() - started
    logger.info(
        "下载完成: %s -> %s (%d bytes, %.2fs, %.2f MB/s)",
        url, dest, received, elapsed, received / 1024 / 1024 / elapsed,
    )
    return dest
