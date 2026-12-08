"""转码路由与 soffice 调用。

产物统一按 task_id 命名（规避 kkFileView「按原始文件名做缓存键」的已知坑）。
soffice 用命令行模式：每任务新进程 + 独立 UserInstallation profile，达到
jodconverter「进程定期重启 + profile 隔离」的等效效果（见 docs/00 分析）。
"""

import logging
import os
import shutil
import signal
import subprocess

from filetype import detect_type

logger = logging.getLogger(__name__)


class UnsupportedFormatError(Exception):
    """格式不在支持列表。"""


class FormatMismatchError(Exception):
    """魔数与扩展名不符（疑似伪装文件）。"""


class TranscodeError(Exception):
    """soffice 转码失败（超时/非零退出/产物异常）。"""


# 扩展名 -> 处理方式（与 gateway doc.allow_exts 白名单对齐）
SUPPORTED = {
    "pdf": "passthrough",
    "doc": "soffice",
    "docx": "soffice",
    "xls": "soffice",
    "xlsx": "soffice",
    "ppt": "soffice",
    "pptx": "soffice",
}


def route(ext: str, detected: str) -> str:
    """路由转码方式（纯函数）。

    # 返回
    "passthrough" | "soffice" | "unsupported"
    """
    action = SUPPORTED.get(ext)
    if action is None:
        return "unsupported"
    if action == "passthrough":
        # pdf 直通前仍要求魔数相符；unknown 魔数不放行
        return "passthrough" if detected == "pdf" else "unsupported"
    return action


def convert_to_pdf(
    src: str,
    task_dir: str,
    output_dir: str,
    task_id: str,
    file_ext: str,
    timeout_secs: int,
) -> str:
    """soffice 转 PDF，产物落 {output_dir}/{task_id}.pdf，返回产物路径。

    soffice 以输入文件 stem 命名输出，故先把源文件更名为 {task_dir}/{task_id}.{ext}。
    """
    named_src = os.path.join(task_dir, f"{task_id}.{file_ext}")
    shutil.copyfile(src, named_src)

    cmd = [
        "soffice",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        task_dir,
        named_src,
        # 每任务独立 profile：并发时避免 soffice 用户目录锁冲突，随 task_dir 清理
        f"-env:UserInstallation=file://{task_dir}/lo_profile",
    ]

    produced = os.path.join(task_dir, f"{task_id}.pdf")
    process = None
    try:
        # start_new_session 让 soffice 处于独立进程组，超时后整组杀掉防僵尸
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        _, stderr = process.communicate(timeout=timeout_secs)
        if process.returncode != 0:
            stderr_tail = (stderr or b"").decode(errors="replace")[-500:]
            raise TranscodeError(f"soffice 退出码 {process.returncode}: {stderr_tail}")
    except subprocess.TimeoutExpired:
        _kill_process_group(process)
        raise TranscodeError(f"转码超时（{timeout_secs}s），已强制终止 soffice")
    finally:
        if process is not None and process.poll() is None:
            _kill_process_group(process)

    if not os.path.exists(produced):
        raise TranscodeError("转码完成但未找到产物 PDF")

    if detect_type(produced) != "pdf":
        raise TranscodeError("转码产物不是合法 PDF")

    final_path = os.path.join(output_dir, f"{task_id}.pdf")
    shutil.move(produced, final_path)
    logger.info("转码完成: %s", final_path)
    return final_path


def _kill_process_group(process: subprocess.Popen) -> None:
    """杀掉 soffice 所在进程组（start_new_session 保证组内只有它自己）。"""
    if process is None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
