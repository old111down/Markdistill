from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from .base import BaseConverter, ConvertResult
from ..utils.markdown_utils import md_escape_cell, md_image, md_table


_HEADING_PREFIX = "Heading"


def _para_heading_level(p: Paragraph) -> Optional[int]:
    """从段落样式名识别标题级别 (Heading 1 -> 1)。"""
    style = p.style
    name = getattr(style, "name", "") or ""
    if name.startswith(_HEADING_PREFIX):
        tail = name[len(_HEADING_PREFIX):].strip()
        if tail.isdigit():
            return max(1, min(6, int(tail)))
        if name.lower().startswith("title"):
            return 1
    return None


def _is_list_item(p: Paragraph) -> tuple[bool, int, str]:
    """判断段落是否列表项。返回 (是否列表, 缩进级别, 序号或空)。"""
    p_pr = p._p.find(qn("w:pPr"))
    if p_pr is None:
        return False, 0, ""
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is None:
        return False, 0, ""
    ilvl_el = num_pr.find(qn("w:ilvl"))
    level = 0
    if ilvl_el is not None:
        try:
            level = int(ilvl_el.get(qn("w:val"), "0"))
        except ValueError:
            level = 0
    # 简化：统一当无序列表，编号样式留给 numId 解析（成本高，先省略）
    return True, level, "-"


class DocxConverter(BaseConverter):
    """Word (.docx) 转 Markdown，保留段落/表格/图片顺序。"""

    suffixes = (".docx",)

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:
        md_path, assets_dir = self.derive_paths(src, out_dir)
        store = self.make_image_store(assets_dir)
        result = ConvertResult(
            source_file=src,
            markdown_path=md_path,
            assets_dir=assets_dir,
        )

        try:
            doc = Document(str(src))
        except Exception as exc:
            raise RuntimeError(f"无法打开 DOCX：{exc}") from exc

        body = doc.element.body
        lines: List[str] = []

        # 用源文件名作为 H1 标题
        lines.append(f"# {src.stem}")
        lines.append("")

        for child in body.iterchildren():
            tag = child.tag.split("}", 1)[-1]
            if tag == "p":
                para = Paragraph(child, doc)
                rendered = self._render_paragraph(para, doc, store)
                if rendered is not None:
                    lines.append(rendered)
                    lines.append("")
            elif tag == "tbl":
                tbl = Table(child, doc)
                lines.append(self._render_table(tbl))
                lines.append("")
            elif tag == "sectPr":
                continue

        # 处理 floating 图片（anchor），追加到末尾
        floating = self._collect_floating_images(doc, store)
        if floating:
            lines.append("---")
            lines.append("")
            lines.append("## 未定位图片")
            lines.append("")
            for rel in floating:
                lines.append(md_image(rel))
                lines.append("")

        md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        result.image_count = store.count
        result.skipped_images = dict(store.skipped)
        return result

    # ------- 内部方法 -------

    def _render_paragraph(self, para: Paragraph, doc, store: ImageStore) -> Optional[str]:
        """渲染段落（含 inline 图片、加粗/斜体最简处理）。"""
        parts: List[str] = []
        has_content = False

        for run in para.runs:
            # 检查 run 中的 inline drawing
            for drawing in run._element.iter(qn("w:drawing")):
                # 仅处理 inline（含 wp:inline 节点）；anchor 留给 _collect_floating_images
                if drawing.find(qn("wp:inline")) is None:
                    continue
                blip = drawing.find(f".//{qn('a:blip')}")
                if blip is None:
                    continue
                embed = blip.get(qn("r:embed"))
                if not embed:
                    continue
                try:
                    image_part = doc.part.related_parts[embed]
                except KeyError:
                    continue
                blob = image_part.blob
                ext = (image_part.content_type or "").split("/")[-1]
                rel = store.save(blob, ext_hint=ext)
                if rel:
                    parts.append(md_image(rel))
                    has_content = True

            text = run.text or ""
            if text:
                if run.bold and run.italic:
                    parts.append(f"***{text}***")
                elif run.bold:
                    parts.append(f"**{text}**")
                elif run.italic:
                    parts.append(f"*{text}*")
                else:
                    parts.append(text)
                has_content = True

        if not has_content:
            return None

        text = "".join(parts).strip()
        if not text:
            return None

        # 标题
        level = _para_heading_level(para)
        if level is not None:
            return f"{'#' * level} {text}"

        # 列表项
        is_list, indent, marker = _is_list_item(para)
        if is_list:
            return f"{'  ' * indent}{marker} {text}"

        return text

    def _render_table(self, tbl: Table) -> str:
        rows: List[List[str]] = []
        for row in tbl.rows:
            rows.append([md_escape_cell(cell.text) for cell in row.cells])
        return md_table(rows)

    def _collect_floating_images(self, doc, store: ImageStore) -> List[str]:
        """提取所有 anchor（浮动）图片，返回引用路径列表。"""
        rels = []
        body = doc.element.body
        for drawing in body.iter(qn("w:drawing")):
            if drawing.find(qn("wp:anchor")) is None:
                continue
            blip = drawing.find(f".//{qn('a:blip')}")
            if blip is None:
                continue
            embed = blip.get(qn("r:embed"))
            if not embed:
                continue
            try:
                image_part = doc.part.related_parts[embed]
            except KeyError:
                continue
            ext = (image_part.content_type or "").split("/")[-1]
            rel = store.save(image_part.blob, ext_hint=ext)
            if rel:
                rels.append(rel)
        return rels
