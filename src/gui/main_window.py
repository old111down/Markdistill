from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..converters.base import ConvertOptions
from .drag_drop_widget import DragDropArea, SUPPORTED_EXTS
from .markdown_viewer import open_markdown
from .process_worker import JobItem, ProcessWorker


# 表格列
COL_NAME, COL_TYPE, COL_SIZE, COL_STATUS, COL_ACTION = range(5)


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} TB"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Document → Markdown")
        self.resize(960, 720)

        self._files: List[Path] = []
        self._results: List[Optional[dict]] = []
        self._worker: Optional[ProcessWorker] = None

        self._build_ui()
        self._build_menu()

    # ---------------- UI ----------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 拖拽区
        self.drop_area = DragDropArea()
        self.drop_area.files_dropped.connect(self._add_files)
        root.addWidget(self.drop_area)

        # 选择文件 / 清空按钮
        btn_row = QHBoxLayout()
        self.btn_choose = QPushButton("选择文件…")
        self.btn_choose.clicked.connect(self._choose_files)
        self.btn_clear = QPushButton("清空列表")
        self.btn_clear.clicked.connect(self._clear_list)
        btn_row.addWidget(self.btn_choose)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        # 文件列表
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["文件名", "类型", "大小", "状态", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_TYPE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_SIZE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_ACTION, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        root.addWidget(self.table, 2)

        # 设置区：输出目录
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("输出目录："))
        self.out_input = QLineEdit()
        self.out_input.setPlaceholderText("留空则在每个源文件同级生成 markdown_output/")
        self.btn_pick_out = QPushButton("浏览…")
        self.btn_pick_out.clicked.connect(self._pick_out_dir)
        out_row.addWidget(self.out_input, 1)
        out_row.addWidget(self.btn_pick_out)
        root.addLayout(out_row)

        # 选项行
        opt_row = QHBoxLayout()
        self.chk_include_vector = QCheckBox("包含 WMF/EMF 矢量图")
        self.chk_include_vector.setToolTip(
            "默认跳过 PowerPoint 内置的 WMF / EMF 矢量装饰图（在 macOS 与多数 \n"
            "markdown 渲染器中都无法显示，开启后会保存到 assets/ 并写入引用）。"
        )
        opt_row.addWidget(self.chk_include_vector)

        self.chk_render_snapshot = QCheckBox("PPT：智能识别复杂页并渲染整图（推荐）")
        self.chk_render_snapshot.setToolTip(
            "自动识别底图 + 文本框拼合 / SmartArt / 拓扑图标注等复杂页，\n"
            "只对这类页用 LibreOffice 渲染成整张 PNG；普通页仍按 shape 提取\n"
            "保持可搜索性。\n\n"
            "判定规则（满足任一）：\n"
            "  · 大底图（≥30% 面积）+ ≥3 个文字标签叠加\n"
            "  · ≥4 张 WMF/EMF 矢量装饰 + ≥3 个文本框（SmartArt 拼接）\n"
            "  · 文本框 ≥10 个（满版散点标注）\n\n"
            "需要先安装 LibreOffice：brew install --cask libreoffice"
        )
        self.chk_render_snapshot.toggled.connect(self._on_snapshot_toggled)
        opt_row.addWidget(self.chk_render_snapshot)

        opt_row.addStretch(1)
        root.addLayout(opt_row)

        # 转换按钮 + 进度条
        action_row = QHBoxLayout()
        self.btn_start = QPushButton("开始转换")
        self.btn_start.setStyleSheet(
            "QPushButton { padding: 8px 18px; font-weight: 600; }"
        )
        self.btn_start.clicked.connect(self._start_convert)
        self.btn_stop = QPushButton("中止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_convert)
        self.progress = QProgressBar()
        self.progress.setMinimum(0)
        self.progress.setMaximum(100)
        self.progress.setValue(0)
        action_row.addWidget(self.btn_start)
        action_row.addWidget(self.btn_stop)
        action_row.addWidget(self.progress, 1)
        root.addLayout(action_row)

        # 日志区
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("转换日志将在这里显示……")
        self.log.setStyleSheet("font-family: Menlo, Monaco, Consolas, monospace;")
        root.addWidget(self.log, 1)

        # 状态栏
        self.setStatusBar(QStatusBar())
        self._update_status()

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("文件")
        act_open = QAction("选择文件…", self)
        act_open.triggered.connect(self._choose_files)
        act_open.setShortcut("Ctrl+O")
        menu.addAction(act_open)

        act_clear = QAction("清空列表", self)
        act_clear.triggered.connect(self._clear_list)
        menu.addAction(act_clear)

        menu.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.close)
        act_quit.setShortcut("Ctrl+Q")
        menu.addAction(act_quit)

    # ---------------- 文件管理 ----------------

    def _choose_files(self) -> None:
        filters = (
            "支持的文档 (*.docx *.doc *.pptx *.ppt *.xlsx *.xlsm *.xls *.pdf);;"
            "Word 文档 (*.docx *.doc);;"
            "PowerPoint (*.pptx *.ppt);;"
            "Excel (*.xlsx *.xlsm *.xls);;"
            "PDF (*.pdf);;"
            "所有文件 (*.*)"
        )
        files, _ = QFileDialog.getOpenFileNames(self, "选择要转换的文件", "", filters)
        if files:
            self._add_files([Path(f) for f in files])

    def _add_files(self, files: List[Path]) -> None:
        existing = {str(p) for p in self._files}
        added = 0
        skipped: List[str] = []
        for p in files:
            if str(p) in existing:
                continue
            if p.suffix.lower() not in SUPPORTED_EXTS:
                skipped.append(p.name)
                continue
            self._files.append(p)
            self._results.append(None)
            existing.add(str(p))
            added += 1

            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, COL_NAME, QTableWidgetItem(p.name))
            self.table.setItem(row, COL_TYPE, QTableWidgetItem(p.suffix.lstrip(".").upper()))
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            self.table.setItem(row, COL_SIZE, QTableWidgetItem(_human_size(size)))
            self.table.setItem(row, COL_STATUS, QTableWidgetItem("待处理"))
            self.table.setItem(row, COL_ACTION, QTableWidgetItem(""))

            tip = QTableWidgetItem(p.name)
            tip.setToolTip(str(p))
            self.table.setItem(row, COL_NAME, tip)

        self._log(f"添加 {added} 个文件" + (f"，忽略 {len(skipped)} 个不支持的文件" if skipped else ""))
        if skipped:
            self._log("  忽略：" + "、".join(skipped))
        self._update_status()

    def _clear_list(self) -> None:
        if self._is_running():
            QMessageBox.information(self, "提示", "正在转换中，请先中止。")
            return
        self._files.clear()
        self._results.clear()
        self.table.setRowCount(0)
        self.progress.setValue(0)
        self._update_status()

    def _pick_out_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.out_input.setText(d)

    def _on_snapshot_toggled(self, checked: bool) -> None:
        if not checked:
            return
        from ..utils.slide_renderer import find_soffice, install_hint

        if find_soffice():
            return
        QMessageBox.warning(
            self,
            "需要 LibreOffice",
            install_hint(),
        )
        self.chk_render_snapshot.setChecked(False)

    # ---------------- 转换流程 ----------------

    def _is_running(self) -> bool:
        return (
            self._worker is not None
            and self._worker._proc is not None
            and self._worker._proc.is_alive()
        )

    def _start_convert(self) -> None:
        if self._is_running():
            return
        if not self._files:
            QMessageBox.information(self, "提示", "请先添加要转换的文件。")
            return

        out_dir_input = self.out_input.text().strip()
        custom_out: Optional[Path] = Path(out_dir_input) if out_dir_input else None

        jobs: List[JobItem] = []
        for src in self._files:
            out_dir = custom_out if custom_out else (src.parent / "markdown_output")
            jobs.append(JobItem(src=src, out_dir=out_dir))

        # 重置状态列
        for row in range(self.table.rowCount()):
            self.table.item(row, COL_STATUS).setText("等待")
            self.table.setCellWidget(row, COL_ACTION, None)
            self.table.setItem(row, COL_ACTION, QTableWidgetItem(""))
            self._results[row] = None

        self.progress.setMaximum(len(jobs))
        self.progress.setValue(0)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self._log(f"开始转换 {len(jobs)} 个文件 …")

        options = ConvertOptions(
            include_vector_images=self.chk_include_vector.isChecked(),
            render_slide_snapshot=self.chk_render_snapshot.isChecked(),
        )
        worker = ProcessWorker(jobs, options=options)
        self._worker = worker
        worker.log_message.connect(self._log)
        worker.item_started.connect(self._on_item_started)
        worker.item_finished.connect(self._on_item_finished)
        worker.item_failed.connect(self._on_item_failed)
        worker.progress.connect(lambda d, t: self.progress.setValue(d))
        worker.finished.connect(self._on_finished)
        worker.start()

    def _stop_convert(self) -> None:
        if self._worker:
            self._worker.stop()
            self._log("中止信号已发送。")

    def _on_item_started(self, row: int) -> None:
        item = self.table.item(row, COL_STATUS)
        if item:
            item.setText("转换中…")

    def _on_item_finished(self, row: int, payload: dict) -> None:
        self._results[row] = payload
        item = self.table.item(row, COL_STATUS)
        if item:
            tag = "完成"
            if payload.get("used_fallback"):
                tag += "（兜底）"
            item.setText(f"{tag}（{payload.get('image_count', 0)} 图）")

        # 操作按钮：默认点击 = 预览；下拉菜单 = 在 Finder 中显示 / 用系统应用打开
        md_path = Path(payload["markdown_path"])
        btn = QToolButton()
        btn.setText("预览")
        btn.setPopupMode(QToolButton.MenuButtonPopup)
        btn.clicked.connect(lambda _=False, p=md_path: self._preview_markdown(p))

        menu = QMenu(btn)
        act_finder = QAction(
            "在 Finder 中显示" if sys.platform == "darwin" else "在文件夹中显示", btn
        )
        act_finder.triggered.connect(lambda _=False, p=md_path: self._show_in_finder(p))
        menu.addAction(act_finder)

        act_system = QAction("用系统默认应用打开", btn)
        act_system.triggered.connect(lambda _=False, p=md_path: self._open_in_system(p))
        menu.addAction(act_system)

        btn.setMenu(menu)
        self.table.setCellWidget(row, COL_ACTION, btn)

    def _on_item_failed(self, row: int, err: str) -> None:
        item = self.table.item(row, COL_STATUS)
        if item:
            item.setText("失败")
            item.setToolTip(err)

    def _on_finished(self) -> None:
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self._log("全部任务结束。")
        self._worker = None

    # ---------------- 工具 ----------------

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._results):
            payload = self._results[row]
            if payload and payload.get("markdown_path"):
                self._preview_markdown(Path(payload["markdown_path"]))

    def _preview_markdown(self, path: Path) -> None:
        if not path.exists():
            QMessageBox.warning(self, "提示", f"文件不存在：{path}")
            return
        open_markdown(path, parent=self)

    def _show_in_finder(self, path: Path) -> None:
        if not path.exists():
            QMessageBox.warning(self, "提示", f"文件不存在：{path}")
            return
        import subprocess

        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(path)], check=False)
        elif sys.platform.startswith("win"):
            subprocess.run(["explorer", "/select,", str(path)], check=False)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _open_in_system(self, path: Path) -> None:
        if not path.exists():
            QMessageBox.warning(self, "提示", f"文件不存在：{path}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _log(self, msg: str) -> None:
        self.log.append(msg)

    def _update_status(self) -> None:
        self.statusBar().showMessage(f"已添加 {len(self._files)} 个文件")
