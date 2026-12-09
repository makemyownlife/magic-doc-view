"""LibreOffice 进程生命周期管理。

当前实现采用任务级独立进程，保留固定数量的 Office 转换槽位。它比共享一个
LibreOffice profile 更安全，并把进程启动、自检、超时和终止从业务流程中隔离。
未来若采用 UNO/unoserver 常驻池，只需实现相同的 ``convert`` 接口。
"""

from __future__ import annotations

import logging
import os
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
    ) -> Path:
        """把 Office 文档转换为最终 PDF。

        ``output_name`` 为最终文件名（如 ``{url_sha256}.pdf``），缺省按 task_id 命名；
        LibreOffice 中间产物与暂存文件仍按 task_id 命名，与 output_name 无关。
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
    ) -> Path:
        named_source = task_dir / f"{task_id}.{file_ext}"
        if source_path != named_source:
            shutil.copyfile(source_path, named_source)

        profile_dir = (task_dir / "lo_profile").resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = (task_dir / "lo_tmp").resolve()
        temp_dir.mkdir(parents=True, exist_ok=True)

        command = self.build_command(named_source, task_dir, profile_dir)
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

        produced = task_dir / f"{task_id}.pdf"
        if not produced.is_file():
            raise ConversionError(
                "LibreOffice 未生成 PDF; "
                f"stdout={stdout_tail!r}; stderr={stderr_tail!r}"
            )
        if detect_type(str(produced)) != "pdf":
            raise ConversionError("LibreOffice 产物不是合法 PDF")

        output_dir.mkdir(parents=True, exist_ok=True)
        # 最终产物按 output_name 命名（缺省 task_id；gateway 传 URL hash 以复用产物），
        # 暂存文件仍按 task_id，两个同 URL 任务并发时不会共用同一个暂存文件
        final_path = output_dir / (output_name or f"{task_id}.pdf")
        staged_path = output_dir / f".{task_id}.pdf.tmp"
        try:
            shutil.move(str(produced), str(staged_path))
            os.replace(staged_path, final_path)
        finally:
            staged_path.unlink(missing_ok=True)
        return final_path

    def build_command(self, source: Path, output_dir: Path, profile_dir: Path) -> list[str]:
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
            "pdf",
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
