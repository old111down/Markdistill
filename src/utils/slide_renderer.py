"""把 Office 文档的每一页 / 每一张幻灯片渲染为整张 PNG。

依赖外部的 LibreOffice (``soffice``)：先把 pptx/docx/xlsx 转为 PDF，再用
PyMuPDF 把每页 PDF 渲染成 PNG。这样可以完整保留底图 + 文本框 + SmartArt
等复杂幻灯片的视觉效果，避免逐 shape 输出造成的散乱。

未安装 LibreOffice 时 ``find_soffice()`` 返回 ``None``，调用方应给出明确
的安装指引。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional


_DEFAULT_SOFFICE_PATHS = [
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/opt/homebrew/bin/soffice",
    "/usr/local/bin/soffice",
    "/usr/bin/soffice",
]


def find_soffice() -> Optional[str]:
    """查找 LibreOffice 的 ``soffice`` 可执行文件。

    优先级：环境变量 ``SOFFICE_BIN`` → PATH → 常见安装路径。
    """
    env = os.environ.get("SOFFICE_BIN")
    if env and Path(env).exists():
        return env
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for p in _DEFAULT_SOFFICE_PATHS:
        if Path(p).exists():
            return p
    return None


def install_hint() -> str:
    """给用户的 LibreOffice 安装提示（按平台略有差异）。"""
    return (
        "需要先安装 LibreOffice 才能渲染整页幻灯片。\n"
        "  · macOS: brew install --cask libreoffice\n"
        "  · 或访问 https://www.libreoffice.org/download/ 下载安装\n"
        "  · 安装后如仍无法识别，可设置环境变量 SOFFICE_BIN 指向 soffice 可执行文件"
    )


def render_office_to_pngs(
    src: Path,
    out_dir: Path,
    *,
    prefix: str = "page",
    dpi: int = 144,
    soffice_bin: Optional[str] = None,
    timeout: int = 240,
) -> List[Path]:
    """把 Office 文档（pptx/docx/xlsx）每页渲染为一张 PNG。

    返回每页生成的 PNG 路径（按页序）。失败时抛出 ``RuntimeError``。
    """
    soffice = soffice_bin or find_soffice()
    if not soffice:
        raise RuntimeError(install_hint())

    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # 复制到 ASCII 文件名，避免一些 LibreOffice 处理中文路径的偶发 bug
        tmp_src = td_path / f"input{src.suffix.lower()}"
        tmp_src.write_bytes(src.read_bytes())

        proc = subprocess.run(
            [
                soffice,
                "--headless",
                "--convert-to", "pdf",
                "--outdir", str(td_path),
                str(tmp_src),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "HOME": str(td_path)},  # 避免污染用户配置
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"LibreOffice 转 PDF 失败（退出码 {proc.returncode}）：\n"
                f"{(proc.stderr or proc.stdout).strip()[:500]}"
            )

        pdf_path = td_path / (tmp_src.stem + ".pdf")
        if not pdf_path.exists():
            pdfs = list(td_path.glob("*.pdf"))
            if not pdfs:
                raise RuntimeError("LibreOffice 没有生成 PDF")
            pdf_path = pdfs[0]

        import fitz  # PyMuPDF

        doc = fitz.open(str(pdf_path))
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        out_paths: List[Path] = []
        try:
            for i in range(doc.page_count):
                pix = doc.load_page(i).get_pixmap(matrix=matrix, alpha=False)
                p = out_dir / f"{prefix}_{i + 1:03d}.png"
                pix.save(str(p))
                out_paths.append(p)
        finally:
            doc.close()
        return out_paths
