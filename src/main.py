from __future__ import annotations

import faulthandler
import os
import sys


def _apply_macos_workarounds() -> None:
    """缓解 macOS 上 Python 3.14 + PySide6 已知的 IMK / 字体相关崩溃。"""
    if sys.platform != "darwin":
        return
    # 强制使用 layer-backed view，避免在 macOS 14+ 上偶发的 segfault
    os.environ.setdefault("QT_MAC_WANTS_LAYER", "1")
    # 用一个稳定字体替换缺失的 ui-monospace，消除字体警告
    os.environ.setdefault("QT_QPA_FONTDIR", "/System/Library/Fonts")
    # 屏蔽 Qt 输入法相关的诊断噪音
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts.warning=false")


def main() -> int:
    faulthandler.enable()
    _apply_macos_workarounds()

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    # 关闭原生菜单栏，避免与 macOS 输入法 (IMK) 在某些环境下相互踩踏
    QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar, True)

    app = QApplication(sys.argv)
    app.setApplicationName("Document → Markdown")
    app.setOrganizationName("Document_Markdown")

    from .gui.main_window import MainWindow

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
