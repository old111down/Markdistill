from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import fitz  # PyMuPDF

from .base import BaseConverter, ConvertResult
from ..utils.markdown_utils import md_image


class PdfConverter(BaseConverter):
    """PDF 转 Markdown，按页输出，按 bbox 顺序混排文本与图片。"""

    suffixes = (".pdf",)

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:
        md_path, assets_dir = self.derive_paths(src, out_dir)
        store = self.make_image_store(assets_dir)
        result = ConvertResult(
            source_file=src,
            markdown_path=md_path,
            assets_dir=assets_dir,
        )

        try:
            doc = fitz.open(str(src))
        except Exception as exc:
            raise RuntimeError(f"无法打开 PDF：{exc}") from exc

        lines: List[str] = [f"# {src.stem}", ""]

        scanned_pages: List[int] = []

        for page_idx in range(doc.page_count):
            page = doc.load_page(page_idx)
            lines.append(f"## 第 {page_idx + 1} 页")
            lines.append("")

            items: List[Tuple[float, float, str]] = []  # (y0, x0, markdown)

            # 文本块
            try:
                blocks = page.get_text("blocks")
            except Exception:
                blocks = []
            text_chars = 0
            for b in blocks:
                if len(b) < 5:
                    continue
                x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], b[4]
                if not isinstance(text, str):
                    continue
                text = text.strip()
                if not text:
                    continue
                text_chars += len(text)
                items.append((y0, x0, text))

            # 图片
            try:
                image_list = page.get_images(full=True)
            except Exception:
                image_list = []
            for img_info in image_list:
                xref = img_info[0]
                # 获取所有出现位置
                try:
                    rects = page.get_image_rects(xref)
                except Exception:
                    rects = []
                if not rects:
                    rects = [fitz.Rect(0, 0, 0, 0)]

                try:
                    base = doc.extract_image(xref)
                except Exception:
                    continue
                blob = base.get("image")
                ext = base.get("ext") or "png"
                if not blob:
                    continue
                rel = store.save(blob, ext_hint=ext)
                if not rel:
                    continue
                for rect in rects:
                    items.append((rect.y0, rect.x0, md_image(rel)))

            # 扫描型 PDF 检测：本页无文本但有图，且页面足够大 → 视为扫描页
            if text_chars == 0 and image_list:
                scanned_pages.append(page_idx + 1)

            items.sort(key=lambda t: (round(t[0], 1), round(t[1], 1)))
            for _, _, content in items:
                lines.append(content)
                lines.append("")

            lines.append("---")
            lines.append("")

        while lines and lines[-1] in ("", "---"):
            lines.pop()

        if scanned_pages:
            warn = (
                f"检测到 {len(scanned_pages)} 个疑似扫描页（无可提取文本）："
                f"{scanned_pages[:10]}{'...' if len(scanned_pages) > 10 else ''}，"
                f"如需提取文字请使用 OCR 工具。"
            )
            self.log(warn)
            result.warnings.append(warn)

        md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        result.image_count = store.count
        result.skipped_images = dict(store.skipped)
        doc.close()
        return result
