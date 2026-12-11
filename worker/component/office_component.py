"""LibreOffice 进程生命周期管理。

当前实现采用任务级独立进程，保留固定数量的 Office 转换槽位。它比共享一个
LibreOffice profile 更安全，并把进程启动、自检、超时和终止从业务流程中隔离。
未来若采用 UNO/unoserver 常驻池，只需实现相同的 ``convert`` 接口。
"""

from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
from abc import ABC, abstractmethod
from pathlib import Path

from config import OfficeConfig
from domain.errors import ConversionError
from domain.file_type import detect_type

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# HTML 产物校验与图片内联（仅 xls/xlsx → html 分支使用，PDF 路径不经过）
# LibreOffice Calc 的 HTML 导出固定输出 <html>…<table>…，内嵌图片以相对路径
# 写在与 HTML 同目录（即 task_dir），内联为 data URI 后产物才是单个自包含文件。
# ---------------------------------------------------------------------------

_BOM = b"\xef\xbb\xbf"
_IMAGE_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "bmp": "image/bmp",
}
_SRC_RE = re.compile(rb'''src\s*=\s*(")([^"]+)("|')''', re.IGNORECASE)
_SRC_RE_STR = re.compile(r'''src\s*=\s*(")([^"]+)("|')''', re.IGNORECASE)


def validate_html_artifact(path: Path) -> None:
    """字节级校验 LibreOffice 的 HTML 产物：BOM 后以 < 开头且开头含 <table。"""
    data = path.read_bytes().lstrip(_BOM).lstrip()
    if not data.startswith(b"<") or b"<table" not in data[:65536].lower():
        raise ConversionError("LibreOffice 产物不是合法 HTML 表格文档")


# 注入到 LO 样式块之后的覆盖样式：LO Calc 导出默认 x-small 字号、无内边距、
# 无网格线、表格贴边，"Overview/Sheet N" 导航与 <hr> 突兀；本样式必须在
# LO 的 <style> 之后插入（同级选择器按顺序后者胜出）
_POLISH_CSS = """
body { background: #f2f3f5; margin: 0; }
table { background: #fff; border-collapse: collapse; margin: 20px auto; box-shadow: 0 1px 4px rgba(0,0,0,.1); }
td, th { border: 1px solid #e4e7ed; padding: 3px 8px; font-size: 13px; line-height: 1.6; color: #303133; background: #fff; font-family: -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif; }
h1 { display: none; }
hr { display: none; }
.mdv-sheet-title { display: block; max-width: 960px; margin: 24px auto 8px; padding: 0 4px; font-size: 15px; font-weight: 600; color: #303133; }
.mdv-nav { max-width: 960px; margin: 16px auto 0; text-align: center; }
.mdv-nav a { display: inline-block; margin: 3px; padding: 4px 14px; background: #fff; border: 1px solid #dcdfe6; border-radius: 14px; color: #409eff; text-decoration: none; font-size: 13px; }
.mdv-nav a:hover { background: #ecf5ff; }
.mdv-nav br { display: none; }
a { color: #409eff; }
comment { display: none; }
"""

_SHEET_H1_RE = re.compile(r"<h1>\s*Sheet\s", re.IGNORECASE)
_OVERVIEW_RE = re.compile(r"<h1>\s*Overview\s*</h1>", re.IGNORECASE)
# 注意：class 挂在 <center> 上而非外层 <p>——<center> 是块级元素，浏览器解析时
# 会把 <p> 自动提前闭合，<a> 实际是 <p> 的兄弟节点，挂 <p> 上选择器匹配不到
_NAV_OPEN_RE = re.compile(r"<p>\s*<center>", re.IGNORECASE)
_NAV_CLOSE_RE = re.compile(r"</center>\s*</p>", re.IGNORECASE)


def polish_html_artifact(html_path: Path) -> None:
    """给 LibreOffice 的 HTML 产物注入预览样式：字号/网格线/留白/导航美化。

    只做确定性的文本变换（LO Calc 导出结构固定）；失败不应影响产物本身，故吞异常。
    """
    try:
        html = html_path.read_text(encoding="utf-8", errors="replace")
        html = _OVERVIEW_RE.sub("", html)
        html = _SHEET_H1_RE.sub('<h1 class="mdv-sheet-title">Sheet ', html)
        html = _NAV_OPEN_RE.sub('<center class="mdv-nav">', html, count=1)
        html = _NAV_CLOSE_RE.sub("</center>", html, count=1)
        html = html.replace(
            "</head>",
            f"<style>{_POLISH_CSS}</style>"
            '<meta name="viewport" content="width=device-width, initial-scale=1"></head>',
            1,
        )
        html_path.write_text(html, encoding="utf-8")
    except Exception:  # noqa: BLE001 — 美化失败不阻断交付
        logger.warning("HTML 产物样式注入失败（保留原始产物）", exc_info=True)


def inline_html_sidecar_images(html_path: Path, sidecar_dir: Path) -> int:
    """把 HTML 中指向 sidecar_dir 的相对图片引用内联为 base64 data URI。

    字节级操作保持原编码；外链 http(s)/data/file 引用与缺失的 sidecar 原样保留
    （坏图好过坏 HTML）。返回内联数量。
    """
    data = html_path.read_bytes()
    base_dir = sidecar_dir.resolve()
    inlined = 0

    def repl(match: "re.Match[bytes]") -> bytes:
        nonlocal inlined
        quote, ref = match.group(1), match.group(2)
        low = ref.lower()
        if low.startswith((b"http://", b"https://", b"data:", b"file:")):
            return match.group(0)
        ext = low.rsplit(b".", 1)[-1].decode("ascii", "replace")
        mime = _IMAGE_MIME.get(ext)
        if not mime:
            return match.group(0)
        candidate = (sidecar_dir / ref.decode("utf-8", "replace")).resolve()
        if not candidate.is_relative_to(base_dir) or not candidate.is_file():
            return match.group(0)
        b64 = base64.b64encode(candidate.read_bytes())
        inlined += 1
        return b"src=" + quote + b"data:" + mime.encode() + b";base64," + b64 + match.group(3)

    new_data = _SRC_RE.sub(repl, data)
    if inlined:
        html_path.write_bytes(new_data)
    return inlined


def link_html_sidecar_assets(
    html_path: Path, sidecar_dir: Path, output_dir: Path, base_url: str, key: str, task_id: str
) -> int:
    """把 HTML 的相对图片引用改为静态文件外链，sidecar 移入 output_dir/assets/{key}/。

    引用重写为 ``{base_url}/{key}/imgN.{ext}``（按首次出现顺序编号，确定性命名：
    同一源文件的多次转码产物引用一致，且 URL 不泄露 task_id）；同一引用多处出现
    只移动一次。外链 http(s)/data/file 引用与缺失的 sidecar 原样保留。返回外链数量。

    并发安全：同 key 并发转码时图片内容相同，sidecar 先按 task_id 暂存再原子改名，
    不会读到半截文件。
    """
    data = html_path.read_text(encoding="utf-8", errors="replace")
    base_dir = sidecar_dir.resolve()
    assets_dir = (output_dir / "assets" / key).resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)
    renamed: dict[str, str] = {}
    linked = 0

    def repl(match: "re.Match[str]") -> str:
        nonlocal linked
        quote, ref = match.group(1), match.group(2)
        low = ref.lower()
        if low.startswith(("http://", "https://", "data:", "file:", "/")):
            return match.group(0)
        ext = low.rsplit(".", 1)[-1]
        if ext not in _IMAGE_MIME:
            return match.group(0)
        candidate = (sidecar_dir / ref).resolve()
        if not candidate.is_relative_to(base_dir) or not candidate.is_file():
            return match.group(0)
        if ref not in renamed:
            linked += 1
            renamed[ref] = f"img{linked}.{ext}"
            staged = assets_dir / f".{task_id}.{renamed[ref]}.tmp"
            shutil.copyfile(candidate, staged)
            os.replace(staged, assets_dir / renamed[ref])
        return f"src={quote}{base_url}/{key}/{renamed[ref]}{quote}"

    new_data = _SRC_RE_STR.sub(repl, data)
    if linked:
        html_path.write_text(new_data, encoding="utf-8")
    return linked


class OfficeComponent(ABC):
    """Office 转换组件接口。

    业务层只依赖此接口。任务级 soffice、UNO 常驻池或远程转换服务都可以作为
    后端实现；生命周期必须由 WorkerApplication 统一管理。
    """

    @abstractmethod
    def start(self) -> None:
        """启动并完成可用性自检。"""

    @abstractmethod
    def stop(self) -> None:
        """停止领取转换并释放所有进程。"""

    @abstractmethod
    def convert(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        *,
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        """把 Office 文档转换为最终产物（PDF 或 HTML）。

        ``output_name`` 为最终文件名（如 ``{url_sha256}.pdf``），缺省按 task_id 命名；
        LibreOffice 中间产物与暂存文件仍按 task_id 命名，与 output_name 无关。
        ``target_format`` 为 ``pdf``（默认）或 ``html``（xls/xlsx 分支）。
        ``assets_base_url`` 非空时 HTML 图片以静态文件外链，否则内联为 data URI。
        """


class LibreOfficeComponent(OfficeComponent):
    """任务级独立 soffice 后端。

    ``pool_size`` 限制同时运行的 soffice 数量，但不会预启动常驻实例。每个任务
    都有独立进程、profile 与临时目录，完成后进程自然退出。
    """

    def __init__(self, config: OfficeConfig):
        self._config = config
        self._slots = threading.BoundedSemaphore(config.pool_size)
        self._executable = config.executable
        self._running = False
        self._processes: set[subprocess.Popen] = set()
        self._process_lock = threading.Lock()

    def start(self) -> None:
        executable = shutil.which(self._config.executable)
        if executable is None:
            if self._config.validate_on_start:
                raise RuntimeError(f"找不到 LibreOffice 命令: {self._config.executable}")
            logger.warning("未找到 LibreOffice 命令，Office 任务将在转换时失败")
        else:
            self._executable = executable
            if self._config.validate_on_start:
                result = subprocess.run(
                    [self._executable, "--headless", "--version"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=self._config.startup_timeout_secs,
                    check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError(
                        "LibreOffice 启动自检失败: "
                        + (result.stderr or result.stdout).decode(errors="replace")[-500:]
                    )
                version = (result.stdout or result.stderr).decode(errors="replace").strip()
                logger.info("LibreOffice 就绪: %s, slots=%d", version, self._config.pool_size)
        self._running = True

    def stop(self) -> None:
        self._running = False
        with self._process_lock:
            processes = list(self._processes)
        for process in processes:
            self._terminate_process_group(process)
        logger.info("LibreOfficeComponent 已停止")

    def convert(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        *,
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        if not self._running:
            raise ConversionError("LibreOfficeComponent 未启动")

        # 排队等待槽位有上限：无限等待会让任务在"已回写 transcoding 但实际在排队"
        # 的状态下挂死，停止时也无法及时退出（stop_event 对阻塞在 acquire 的线程无效）
        timeout = self._config.queue_timeout_secs
        if not self._slots.acquire(timeout=timeout):
            raise ConversionError(
                f"转换排队超时（{timeout}s）：并发槽已满（pool_size={self._config.pool_size}）"
            )
        try:
            return self._convert_with_slot(
                source_path.resolve(),
                task_dir.resolve(),
                output_dir.resolve(),
                task_id,
                file_ext,
                output_name,
                target_format,
                assets_base_url,
            )
        finally:
            self._slots.release()

    def _convert_with_slot(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        named_source = task_dir / f"{task_id}.{file_ext}"
        if source_path != named_source:
            shutil.copyfile(source_path, named_source)

        profile_dir = (task_dir / "lo_profile").resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = (task_dir / "lo_tmp").resolve()
        temp_dir.mkdir(parents=True, exist_ok=True)

        command = self.build_command(named_source, task_dir, profile_dir, target_format)
        env = os.environ.copy()
        env["HOME"] = str(task_dir)
        env["TMPDIR"] = str(temp_dir)

        # Popen 与进程注册必须在同一临界区内完成，并在锁内复查 _running：
        # 否则 stop() 先快照进程集合、convert() 后注册，新进程会逃过 stop 的终止
        # 逻辑成为孤儿 soffice
        with self._process_lock:
            if not self._running:
                raise ConversionError("LibreOfficeComponent 已停止，取消转换")
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                start_new_session=True,
            )
            self._processes.add(process)
        try:
            stdout, stderr = process.communicate(timeout=self._config.task_timeout_secs)
        except subprocess.TimeoutExpired as exc:
            self._terminate_process_group(process)
            raise ConversionError(
                f"LibreOffice 转码超时（{self._config.task_timeout_secs}s）"
            ) from exc
        finally:
            with self._process_lock:
                self._processes.discard(process)

        stdout_tail = stdout.decode(errors="replace")[-1000:]
        stderr_tail = stderr.decode(errors="replace")[-1000:]
        if process.returncode != 0:
            raise ConversionError(
                f"LibreOffice 退出码 {process.returncode}; "
                f"stdout={stdout_tail!r}; stderr={stderr_tail!r}"
            )

        produced = task_dir / f"{task_id}.{target_format}"
        if not produced.is_file():
            raise ConversionError(
                f"LibreOffice 未生成 {target_format.upper()}; "
                f"stdout={stdout_tail!r}; stderr={stderr_tail!r}"
            )
        if target_format == "html":
            validate_html_artifact(produced)
            # 最终产物键（sha 或 task_id）先于后处理确定：外链模式需要它拼资产 URL
            artifact_key = Path(output_name or f"{task_id}.{target_format}").stem
            if assets_base_url:
                linked = link_html_sidecar_assets(
                    produced,
                    sidecar_dir=task_dir,
                    output_dir=output_dir,
                    base_url=assets_base_url,
                    key=artifact_key,
                    task_id=task_id,
                )
                logger.info("HTML 产物外链图片 %d 张: task_id=%s key=%s", linked, task_id, artifact_key)
            else:
                inlined = inline_html_sidecar_images(produced, sidecar_dir=task_dir)
                if inlined:
                    logger.info("HTML 产物内联图片 %d 张: task_id=%s", inlined, task_id)
            polish_html_artifact(produced)
        else:
            if detect_type(str(produced)) != "pdf":
                raise ConversionError("LibreOffice 产物不是合法 PDF")

        output_dir.mkdir(parents=True, exist_ok=True)
        # 最终产物按 output_name 命名（缺省 task_id；gateway 传 URL hash 以复用产物），
        # 暂存文件仍按 task_id，两个同 URL 任务并发时不会共用同一个暂存文件
        final_path = output_dir / (output_name or f"{task_id}.{target_format}")
        staged_path = output_dir / f".{task_id}.{target_format}.tmp"
        try:
            shutil.move(str(produced), str(staged_path))
            os.replace(staged_path, final_path)
        finally:
            staged_path.unlink(missing_ok=True)
        return final_path

    def build_command(
        self, source: Path, output_dir: Path, profile_dir: Path, target_format: str = "pdf"
    ) -> list[str]:
        return [
            self._executable,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            "--norestore",
            "--nolockcheck",
            f"-env:UserInstallation={profile_dir.resolve().as_uri()}",
            "--convert-to",
            "html" if target_format == "html" else "pdf",
            "--outdir",
            str(output_dir.resolve()),
            str(source.resolve()),
        ]

    def _terminate_process_group(self, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            process.wait(timeout=self._config.shutdown_grace_secs)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=10)
        except ProcessLookupError:
            pass
