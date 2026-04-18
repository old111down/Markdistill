"""内置 Markdown 预览窗口。

实现要点：
- 使用 ``QTextBrowser``，无需 WebEngine 依赖，开箱即用。
- 在喂给渲染器前预处理 markdown：把相对图片路径（含 URL 编码后的中文）
  全部改写成绝对 ``file://`` URL，避免 Qt 解析含 ``%20`` 的中文路径失败。
- 同时仍重写 ``loadResource`` 作为兜底，处理偶发的相对/绝对路径回调。
- 提供：刷新、缩放、Finder 显示、用系统默认应用打开 等工具栏按钮。
- 内置一个浅色 GitHub-like CSS，让代码块、表格和引用块显示更舒服。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import QSize, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFont, QKeySequence, QTextDocument
from PySide6.QtWidgets import (
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QTextBrowser,
    QToolBar,
)


# ![alt](url "可选 title")  /  ![alt](url)
_MD_IMG_RE = re.compile(
    r"!\[(?P<alt>[^\]]*)\]\(\s*(?P<url>[^)\s]+)(?P<title>\s+\"[^\"]*\")?\s*\)"
)


def _rewrite_image_paths(text: str, base_dir: Path) -> str:
    """改写 markdown 图片引用，让 Qt 的 ``QTextDocument.setMarkdown`` 能正确识别和加载：

    1. 空 alt（``![](...)``）补成 ``![image](...)``；Qt 的 markdown 解析器
       不识别空 alt 的图片，会整段丢弃图片节点。
    2. 相对路径转成绝对 ``file://`` URL（FullyEncoded），避开中文 / 空格 / %20 解析问题。
    """
    counter = {"i": 0}

    def repl(m: re.Match[str]) -> str:
        alt = m.group("alt") or ""
        raw_url = m.group("url")
        title = m.group("title") or ""

        # 1) alt 兜底
        if not alt.strip():
            counter["i"] += 1
            alt = f"image_{counter['i']:03d}"

        # 2) URL 改写（远程 / data / file:// 不动）
        if raw_url.startswith(("http://", "https://", "data:", "file://")):
            new_url = raw_url
        else:
            decoded = unquote(raw_url)
            candidate = Path(decoded)
            if not candidate.is_absolute():
                candidate = base_dir / decoded
            if candidate.exists():
                new_url = QUrl.fromLocalFile(str(candidate.resolve())).toString(
                    QUrl.FullyEncoded
                )
            else:
                new_url = raw_url  # 找不到文件就保留原样

        return f"![{alt}]({new_url}{title})"

    return _MD_IMG_RE.sub(repl, text)


_BASE_CSS = """
body {
  font-family: -apple-system, "PingFang SC", "Helvetica Neue", Helvetica, Arial,
               "Microsoft YaHei", sans-serif;
  font-size: 15px;
  line-height: 1.65;
  color: #1f2328;
  padding: 16px 24px;
}
h1, h2, h3, h4 {
  color: #0b1d3a;
  border-bottom: 1px solid #e6e8eb;
  padding-bottom: 4px;
  margin-top: 1.2em;
}
h1 { font-size: 1.8em; }
h2 { font-size: 1.45em; }
h3 { font-size: 1.2em; border-bottom: none; }
p, li { color: #1f2328; }
a { color: #0969da; text-decoration: none; }
a:hover { text-decoration: underline; }
img {
  max-width: 95%;
  border-radius: 4px;
  margin: 8px 0;
}
table {
  border-collapse: collapse;
  margin: 12px 0;
}
th, td {
  border: 1px solid #d0d7de;
  padding: 6px 12px;
}
th { background: #f6f8fa; }
code {
  background: #f6f8fa;
  border-radius: 4px;
  padding: 1px 6px;
  font-family: "SF Mono", Menlo, Monaco, Consolas, monospace;
  font-size: 13px;
}
pre {
  background: #f6f8fa;
  border-radius: 6px;
  padding: 12px 16px;
  overflow-x: auto;
}
pre code { background: transparent; padding: 0; }
blockquote {
  margin: 12px 0;
  padding: 6px 14px;
  border-left: 4px solid #d0d7de;
  color: #57606a;
  background: #f6f8fa;
}
hr { border: 0; border-top: 1px solid #e6e8eb; margin: 18px 0; }
"""


class _MdBrowser(QTextBrowser):
    """带样式的 QTextBrowser，重写图片资源加载以支持 URL 编码后的中文路径。"""

    def __init__(self, base_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self._base_dir = base_dir
        self.setOpenExternalLinks(True)
        self.setOpenLinks(True)
        # 让相对路径解析时能找到 assets/
        self.setSearchPaths([str(base_dir)])
        # 默认字体（用 Qt 实际能匹配的家族，避免 -apple-system 警告）
        if sys.platform == "darwin":
            font = QFont("PingFang SC")
        elif sys.platform.startswith("win"):
            font = QFont("Microsoft YaHei")
        else:
            font = QFont("Noto Sans CJK SC")
        font.setPointSize(14)
        self.setFont(font)

    def loadResource(self, type_: int, url: QUrl):  # noqa: N802 - Qt 接口
        """兜底资源加载：处理含中文 / %20 的相对或 file:// URL。"""
        if type_ == QTextDocument.ImageResource:
            try:
                # 优先按 file:// URL 处理
                local = url.toLocalFile()
                if local:
                    p = Path(unquote(local))
                else:
                    raw = url.toString()
                    p = self._base_dir / unquote(raw)
                if p.exists():
                    return p.read_bytes()
            except Exception:
                pass
        return super().loadResource(type_, url)


class MarkdownViewer(QMainWindow):
    """单独的 markdown 预览窗口，可同时打开多个。"""

    _open_windows: list["MarkdownViewer"] = []  # 防止被 GC

    def __init__(self, md_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.md_path = md_path
        self.setWindowTitle(f"预览：{md_path.name}")
        self.resize(960, 800)

        self.browser = _MdBrowser(md_path.parent, self)
        self.setCentralWidget(self.browser)

        self.setStatusBar(QStatusBar(self))

        self._build_toolbar()
        self._zoom_steps = 0
        self._load()

        MarkdownViewer._open_windows.append(self)

    # ---------- UI ----------

    def _build_toolbar(self) -> None:
        tb = QToolBar("工具", self)
        tb.setIconSize(QSize(16, 16))
        tb.setMovable(False)
        self.addToolBar(tb)

        act_reload = QAction("刷新", self)
        act_reload.setShortcut(QKeySequence("Cmd+R" if sys.platform == "darwin" else "Ctrl+R"))
        act_reload.triggered.connect(self._load)
        tb.addAction(act_reload)

        tb.addSeparator()

        act_zoom_in = QAction("放大", self)
        act_zoom_in.setShortcut(QKeySequence.ZoomIn)
        act_zoom_in.triggered.connect(self._zoom_in)
        tb.addAction(act_zoom_in)

        act_zoom_out = QAction("缩小", self)
        act_zoom_out.setShortcut(QKeySequence.ZoomOut)
        act_zoom_out.triggered.connect(self._zoom_out)
        tb.addAction(act_zoom_out)

        act_zoom_reset = QAction("重置缩放", self)
        act_zoom_reset.setShortcut(QKeySequence("Ctrl+0"))
        act_zoom_reset.triggered.connect(self._zoom_reset)
        tb.addAction(act_zoom_reset)

        tb.addSeparator()

        act_finder = QAction(
            "在 Finder 中显示" if sys.platform == "darwin" else "在文件夹中显示", self
        )
        act_finder.triggered.connect(self._show_in_finder)
        tb.addAction(act_finder)

        act_system = QAction("用系统默认应用打开", self)
        act_system.triggered.connect(self._open_system)
        tb.addAction(act_system)

        act_copy = QAction("复制原文", self)
        act_copy.triggered.connect(self._copy_source)
        tb.addAction(act_copy)

    # ---------- 数据 ----------

    def _load(self) -> None:
        try:
            raw = self.md_path.read_text(encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "读取失败", f"无法读取 {self.md_path}：\n{exc}")
            return

        text = _rewrite_image_paths(raw, self.md_path.parent)

        doc = self.browser.document()
        doc.setDefaultStyleSheet(_BASE_CSS)
        # 设置 baseUrl，让 Qt 内部对相对资源也能正确解析（兜底）
        doc.setBaseUrl(QUrl.fromLocalFile(str(self.md_path.parent) + "/"))
        self.browser.setMarkdown(text)

        try:
            size = self.md_path.stat().st_size
        except OSError:
            size = 0
        self.statusBar().showMessage(
            f"{self.md_path}    ·    {len(raw):,} 字符 / {size:,} 字节"
        )

    # ---------- 动作 ----------

    def _zoom_in(self) -> None:
        self.browser.zoomIn(2)
        self._zoom_steps += 2

    def _zoom_out(self) -> None:
        self.browser.zoomOut(2)
        self._zoom_steps -= 2

    def _zoom_reset(self) -> None:
        if self._zoom_steps > 0:
            self.browser.zoomOut(self._zoom_steps)
        elif self._zoom_steps < 0:
            self.browser.zoomIn(-self._zoom_steps)
        self._zoom_steps = 0

    def _show_in_finder(self) -> None:
        if not self.md_path.exists():
            QMessageBox.warning(self, "提示", f"文件不存在：{self.md_path}")
            return
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(self.md_path)], check=False)
        elif sys.platform.startswith("win"):
            subprocess.run(["explorer", "/select,", str(self.md_path)], check=False)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.md_path.parent)))

    def _open_system(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.md_path)))

    def _copy_source(self) -> None:
        try:
            text = self.md_path.read_text(encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "复制失败", str(exc))
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(text)
        self.statusBar().showMessage("已复制原文到剪贴板", 2000)

    # ---------- 生命周期 ----------

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        try:
            MarkdownViewer._open_windows.remove(self)
        except ValueError:
            pass
        super().closeEvent(event)


def open_markdown(md_path: Path, parent=None) -> MarkdownViewer:
    """便捷入口：打开预览窗口并返回引用。"""
    viewer = MarkdownViewer(md_path, parent=parent)
    viewer.show()
    viewer.raise_()
    viewer.activateWindow()
    return viewer
