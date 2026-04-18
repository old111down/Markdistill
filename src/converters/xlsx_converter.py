from __future__ import annotations

from pathlib import Path
from typing import List

from openpyxl import load_workbook

from .base import BaseConverter, ConvertResult
from ..utils.markdown_utils import md_image, md_table


class XlsxConverter(BaseConverter):
    """Excel (.xlsx) 转 Markdown，按 sheet 输出表格 + 嵌入图片引用。"""

    suffixes = (".xlsx", ".xlsm")

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:
        md_path, assets_dir = self.derive_paths(src, out_dir)
        store = self.make_image_store(assets_dir)
        result = ConvertResult(
            source_file=src,
            markdown_path=md_path,
            assets_dir=assets_dir,
        )

        try:
            wb = load_workbook(str(src), data_only=True)
        except Exception as exc:
            raise RuntimeError(f"无法打开 XLSX：{exc}") from exc

        lines: List[str] = [f"# {src.stem}", ""]

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines.append(f"## Sheet: {sheet_name}")
            lines.append("")

            rows_data: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                if row is None:
                    continue
                row_cells = ["" if v is None else str(v) for v in row]
                # 跳过整行空白
                if any(c.strip() for c in row_cells):
                    rows_data.append(row_cells)

            if rows_data:
                lines.append(md_table(rows_data))
                lines.append("")
            else:
                lines.append("_（空表）_")
                lines.append("")

            # 提取图片
            images = list(getattr(ws, "_images", []) or [])
            if images:
                lines.append(f"### {sheet_name} 中的图片")
                lines.append("")
                for img in images:
                    blob = self._extract_image_blob(img)
                    if not blob:
                        continue
                    ext = self._guess_ext(img)
                    rel = store.save(blob, ext_hint=ext)
                    if rel:
                        lines.append(md_image(rel))
                        lines.append("")

            lines.append("---")
            lines.append("")

        while lines and lines[-1] in ("", "---"):
            lines.pop()

        md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        result.image_count = store.count
        result.skipped_images = dict(store.skipped)
        return result

    @staticmethod
    def _extract_image_blob(img) -> bytes:
        """openpyxl Image 对象提取二进制（兼容多版本）。"""
        try:
            ref = img.ref
            if hasattr(ref, "read"):
                ref.seek(0)
                return ref.read()
            if isinstance(ref, (bytes, bytearray)):
                return bytes(ref)
        except Exception:
            pass

        # 兜底：通过 _data() 函数（部分版本提供）
        data_fn = getattr(img, "_data", None)
        if callable(data_fn):
            try:
                return data_fn()
            except Exception:
                return b""
        return b""

    @staticmethod
    def _guess_ext(img) -> str:
        for attr in ("format", "_format"):
            v = getattr(img, attr, None)
            if v:
                return str(v).lower()
        path = getattr(img, "path", None)
        if path:
            return str(path).rsplit(".", 1)[-1].lower()
        return "png"
