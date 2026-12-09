"""PDF 直通转换器。"""

import os
import shutil
from pathlib import Path

from converter.base import BaseConverter, ConversionContext


class PdfPassthroughConverter(BaseConverter):
    def convert(self, context: ConversionContext) -> Path:
        final_path = context.output_dir / context.task.artifact_name
        # 暂存文件仍按 task_id：两个同 URL 任务并发时不会共用同一个暂存文件
        staged_path = context.output_dir / f".{context.task.task_id}.pdf.tmp"
        context.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(context.source_path, staged_path)
            os.replace(staged_path, final_path)
        finally:
            staged_path.unlink(missing_ok=True)
        return final_path
