from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

from PySide6.QtCore import QObject, QThread, Signal

from ..converters.base import ConvertOptions
from ..converters.dispatcher import convert_file


@dataclass
class JobItem:
    src: Path
    out_dir: Path


class ConvertWorker(QObject):
    """跑在 QThread 里的转换工作器。"""

    log_message = Signal(str)
    item_started = Signal(int)            # row index
    item_finished = Signal(int, dict)     # row index, ConvertResult dict
    item_failed = Signal(int, str)        # row index, error msg
    progress = Signal(int, int)           # done, total
    finished = Signal()

    def __init__(self, jobs: List[JobItem], options: ConvertOptions | None = None):
        super().__init__()
        self._jobs = jobs
        self._options = options or ConvertOptions()
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        total = len(self._jobs)
        for idx, job in enumerate(self._jobs):
            if self._stop:
                self.log_message.emit("已被用户中止。")
                break
            self.item_started.emit(idx)
            self.log_message.emit(f"[{idx + 1}/{total}] 开始转换：{job.src.name}")
            try:
                result = convert_file(
                    job.src,
                    job.out_dir,
                    log=lambda msg, i=idx: self.log_message.emit(f"  · {msg}"),
                    options=self._options,
                )
                payload = {
                    "markdown_path": str(result.markdown_path),
                    "assets_dir": str(result.assets_dir),
                    "image_count": result.image_count,
                    "warnings": result.warnings,
                    "used_fallback": result.used_fallback,
                }
                self.item_finished.emit(idx, payload)
                msg = (
                    f"  ✓ 完成（{result.image_count} 张图片）"
                    f"{' [已使用兜底]' if result.used_fallback else ''}"
                )
                self.log_message.emit(msg)
                for w in result.warnings:
                    self.log_message.emit(f"  ! {w}")
            except Exception as exc:
                err = str(exc)
                self.item_failed.emit(idx, err)
                self.log_message.emit(f"  ✗ 失败：{err}")
            self.progress.emit(idx + 1, total)
        self.finished.emit()


def run_in_thread(
    jobs: List[JobItem],
    options: ConvertOptions | None = None,
) -> tuple[QThread, ConvertWorker]:
    """构造并启动一个工作线程，返回 (thread, worker) 供 UI 持有。"""
    thread = QThread()
    worker = ConvertWorker(jobs, options=options)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    return thread, worker
