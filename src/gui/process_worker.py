"""基于 multiprocessing 的转换工作器。

把转换流程放在独立子进程中执行，避免 lxml + PySide6 + Python 3.14 + macOS
组合下出现的 ``QUnifiedTimer / xmlchemy.get_child_element`` segfault：lxml 6
在某些路径下会主动释放 GIL，与 Qt 主线程的动画/事件循环并发访问 Python 对象
时会触发原生崩溃。把工作搬到独立进程可彻底隔离两套 C 扩展。

主进程用 ``QTimer`` 轮询子进程通过 ``multiprocessing.Queue`` 发回的事件，
转化为 Qt Signal 触发 UI 更新。
"""
from __future__ import annotations

import multiprocessing as mp
import os
import sys
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

from PySide6.QtCore import QObject, QTimer, Signal

from ..converters.base import ConvertOptions


@dataclass
class JobItem:
    src: Path
    out_dir: Path


# ---------- 子进程端 ----------

def _child_run(
    project_root: str,
    jobs_data: list[tuple[str, str]],
    options_data: dict,
    queue: "mp.Queue",
) -> None:
    """子进程入口，必须是模块顶层函数才能 pickle/spawn。"""
    # 把项目根加入 sys.path，确保 spawn 出来的子进程能 import src.*
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    try:
        from src.converters.base import ConvertOptions as _Opts
        from src.converters.dispatcher import convert_file
    except Exception:
        queue.put(("log", f"子进程导入失败：\n{traceback.format_exc()}"))
        queue.put(("done",))
        return

    # 抑制 PyMuPDF 在 stderr 上喷的非致命错误（如 PDF 结构树小瑕疵），
    # 真正的致命错误仍会通过 Python exception 抛出。
    try:
        import fitz  # type: ignore

        fitz.TOOLS.mupdf_display_errors(False)
        fitz.TOOLS.mupdf_display_warnings(False)
    except Exception:
        pass

    options = _Opts(**options_data)
    total = len(jobs_data)

    for idx, (src_str, out_str) in enumerate(jobs_data):
        src = Path(src_str)
        out = Path(out_str)
        queue.put(("started", idx))
        queue.put(("log", f"[{idx + 1}/{total}] 开始转换：{src.name}"))
        try:
            result = convert_file(
                src,
                out,
                log=lambda m: queue.put(("log", f"  · {m}")),
                options=options,
            )
            queue.put((
                "finished",
                idx,
                {
                    "markdown_path": str(result.markdown_path),
                    "assets_dir": str(result.assets_dir),
                    "image_count": result.image_count,
                    "warnings": list(result.warnings),
                    "used_fallback": result.used_fallback,
                },
            ))
            queue.put((
                "log",
                f"  ✓ 完成（{result.image_count} 张图片）"
                f"{' [已使用兜底]' if result.used_fallback else ''}",
            ))
            for w in result.warnings:
                queue.put(("log", f"  ! {w}"))
        except Exception as exc:
            queue.put(("failed", idx, str(exc)))
            queue.put(("log", f"  ✗ 失败：{exc}"))
        queue.put(("progress", idx + 1, total))

    queue.put(("done",))


# ---------- 主进程端 ----------


class ProcessWorker(QObject):
    """主进程侧的桥接器，把子进程消息转为 Qt Signal。"""

    log_message = Signal(str)
    item_started = Signal(int)
    item_finished = Signal(int, dict)
    item_failed = Signal(int, str)
    progress = Signal(int, int)
    finished = Signal()

    def __init__(self, jobs: List[JobItem], options: ConvertOptions | None = None):
        super().__init__()
        self._jobs = jobs
        self._options = options or ConvertOptions()
        self._proc: mp.Process | None = None
        self._queue: "mp.Queue | None" = None
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)
        self._stopping = False

    # ---- 控制 ----

    def start(self) -> None:
        ctx = mp.get_context("spawn")  # macOS 必须用 spawn，避免 fork 后 Qt 状态污染
        self._queue = ctx.Queue()

        jobs_data = [(str(j.src), str(j.out_dir)) for j in self._jobs]
        options_data = asdict(self._options)

        # 项目根 = 包含 src/ 目录的那一层
        project_root = str(Path(__file__).resolve().parents[2])

        self._proc = ctx.Process(
            target=_child_run,
            args=(project_root, jobs_data, options_data, self._queue),
            daemon=True,
        )
        self._proc.start()
        self._timer.start()

    def stop(self) -> None:
        self._stopping = True
        if self._proc and self._proc.is_alive():
            self._proc.terminate()
        self._timer.stop()
        self.log_message.emit("已被用户中止。")
        self.finished.emit()

    # ---- 内部 ----

    def _poll(self) -> None:
        if self._queue is None:
            return
        # 一次最多消费 200 条消息，避免某次堆积过多导致 UI 卡
        for _ in range(200):
            try:
                msg = self._queue.get_nowait()
            except Exception:
                break
            self._dispatch(msg)
            if msg and msg[0] == "done":
                self._cleanup()
                return

        # 子进程异常退出
        if self._proc and not self._proc.is_alive():
            try:
                msg = self._queue.get_nowait()
            except Exception:
                msg = None
            if msg is not None:
                self._dispatch(msg)
                if msg and msg[0] == "done":
                    self._cleanup()
                    return
            if not self._stopping:
                code = self._proc.exitcode
                self.log_message.emit(
                    f"子进程意外退出（exit code={code}），任务已停止。"
                )
            self._cleanup()

    def _dispatch(self, msg: tuple) -> None:
        if not msg:
            return
        kind = msg[0]
        if kind == "log":
            self.log_message.emit(msg[1])
        elif kind == "started":
            self.item_started.emit(msg[1])
        elif kind == "finished":
            self.item_finished.emit(msg[1], msg[2])
        elif kind == "failed":
            self.item_failed.emit(msg[1], msg[2])
        elif kind == "progress":
            self.progress.emit(msg[1], msg[2])
        elif kind == "done":
            self.finished.emit()

    def _cleanup(self) -> None:
        self._timer.stop()
        if self._proc and self._proc.is_alive():
            self._proc.join(timeout=2)


__all__ = ["JobItem", "ProcessWorker"]
