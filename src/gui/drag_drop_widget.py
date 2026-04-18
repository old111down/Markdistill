from __future__ import annotations

from pathlib import Path
from typing import Iterable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


SUPPORTED_EXTS = {".docx", ".pptx", ".xlsx", ".xlsm", ".pdf", ".doc", ".ppt", ".xls"}


class DragDropArea(QFrame):
    """支持拖拽文件的提示区域。"""

    files_dropped = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DragDropArea")
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumHeight(110)
        self.setStyleSheet(
            """
            QFrame#DragDropArea {
                border: 2px dashed #888;
                border-radius: 12px;
                background-color: rgba(127,127,127,0.05);
            }
            QFrame#DragDropArea[dragOver="true"] {
                border-color: #4a90e2;
                background-color: rgba(74,144,226,0.08);
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        self._label = QLabel(
            "把 Word / PowerPoint / Excel / PDF 文件拖到这里\n"
            "或点击下方“选择文件”按钮"
        )
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setStyleSheet("color: #888; font-size: 14px;")
        layout.addWidget(self._label)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setProperty("dragOver", True)
            self._refresh_style()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.setProperty("dragOver", False)
        self._refresh_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        files = self._collect_files(Path(u.toLocalFile()) for u in urls)
        if files:
            self.files_dropped.emit(files)
        self.setProperty("dragOver", False)
        self._refresh_style()

    def _refresh_style(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)

    @staticmethod
    def _collect_files(paths: Iterable[Path]) -> List[Path]:
        out: List[Path] = []
        for p in paths:
            if p.is_dir():
                for f in sorted(p.rglob("*")):
                    if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS:
                        out.append(f)
            elif p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                out.append(p)
        return out
