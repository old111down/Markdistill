from __future__ import annotations

from pathlib import Path
from typing import List

from .base import BaseConverter, ConvertResult
from ..utils.markdown_utils import md_image


class MarkItDownFallback(BaseConverter):
    """当原生解析失败时，使用 MarkItDown 出文本，再尽力提取图片附在末尾。

    本类不挂在 dispatcher 主表上，而是被 ConvertJob 在异常时调用。
    """

    suffixes = ()

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:
        from markitdown import MarkItDown  # 延迟导入，避免无依赖时启动失败

        md_path, assets_dir = self.derive_paths(src, out_dir)
        store = self.make_image_store(assets_dir)
        result = ConvertResult(
            source_file=src,
            markdown_path=md_path,
            assets_dir=assets_dir,
            used_fallback=True,
        )

        try:
            md = MarkItDown(enable_plugins=False)
            converted = md.convert(str(src))
            text = converted.text_content or ""
        except Exception as exc:
            raise RuntimeError(f"MarkItDown 兜底失败：{exc}") from exc

        lines: List[str] = []
        if not text.lstrip().startswith("#"):
            lines.append(f"# {src.stem}")
            lines.append("")
        lines.append(text.rstrip())

        # 尝试从原文件再抽一次图片附在末尾
        extracted = self._best_effort_extract_images(src, store)
        if extracted:
            lines.append("")
            lines.append("---")
            lines.append("")
            lines.append("## 文档图片附录")
            lines.append("")
            for rel in extracted:
                lines.append(md_image(rel))
                lines.append("")

        md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        result.image_count = store.count
        result.skipped_images = dict(store.skipped)
        return result

    @staticmethod
    def _best_effort_extract_images(src: Path, store) -> List[str]:
        """尽力提取图片：对 docx/pptx/xlsx 走 zip 内 media/，PDF 走 PyMuPDF。"""
        ext = src.suffix.lower()
        rels: List[str] = []
        try:
            if ext in (".docx", ".pptx", ".xlsx", ".xlsm"):
                import zipfile

                with zipfile.ZipFile(src) as zf:
                    media = sorted(
                        n for n in zf.namelist()
                        if "/media/" in n and not n.endswith("/")
                    )
                    for name in media:
                        blob = zf.read(name)
                        ext_hint = name.rsplit(".", 1)[-1].lower()
                        rel = store.save(blob, ext_hint=ext_hint)
                        if rel:
                            rels.append(rel)
            elif ext == ".pdf":
                import fitz  # PyMuPDF

                doc = fitz.open(str(src))
                try:
                    for page_idx in range(doc.page_count):
                        page = doc.load_page(page_idx)
                        for img_info in page.get_images(full=True):
                            xref = img_info[0]
                            try:
                                base = doc.extract_image(xref)
                            except Exception:
                                continue
                            blob = base.get("image")
                            ext_hint = base.get("ext") or "png"
                            if blob:
                                rel = store.save(blob, ext_hint=ext_hint)
                                if rel:
                                    rels.append(rel)
                finally:
                    doc.close()
        except Exception:
            return rels
        return rels
