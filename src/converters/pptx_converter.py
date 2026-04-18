from __future__ import annotations

from pathlib import Path
from typing import List

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .base import BaseConverter, ConvertResult
from ..utils.image_utils import encode_md_path
from ..utils.markdown_utils import md_escape_cell, md_image, md_table


class PptxConverter(BaseConverter):
    """PowerPoint (.pptx) 转 Markdown，按页输出，按位置排序文本与图片。"""

    suffixes = (".pptx",)

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:
        md_path, assets_dir = self.derive_paths(src, out_dir)
        store = self.make_image_store(assets_dir)
        result = ConvertResult(
            source_file=src,
            markdown_path=md_path,
            assets_dir=assets_dir,
        )

        try:
            prs = Presentation(str(src))
        except Exception as exc:
            raise RuntimeError(f"无法打开 PPTX：{exc}") from exc

        slide_list = list(prs.slides)
        slide_count = len(slide_list)
        snapshots: List[str | None] = [None] * slide_count

        if self.options.render_slide_snapshot:
            slide_w = prs.slide_width or 0
            slide_h = prs.slide_height or 0

            if self.options.snapshot_only_complex:
                complex_indices = {
                    i for i, s in enumerate(slide_list)
                    if self._is_complex_slide(s, slide_w, slide_h)
                }
            else:
                complex_indices = set(range(slide_count))

            if complex_indices:
                try:
                    from ..utils.slide_renderer import render_office_to_pngs

                    self.log(
                        f"识别到 {len(complex_indices)}/{slide_count} 页复杂幻灯片"
                        f"（{sorted(i + 1 for i in complex_indices)}），调用 LibreOffice "
                        f"渲染整图…"
                    )
                    paths = render_office_to_pngs(
                        src,
                        assets_dir,
                        prefix="page",
                        dpi=self.options.snapshot_dpi,
                    )
                    for i, p in enumerate(paths[:slide_count]):
                        if i in complex_indices:
                            snapshots[i] = encode_md_path(
                                f"{assets_dir.name}/{p.name}"
                            )
                        else:
                            try:
                                p.unlink()
                            except OSError:
                                pass
                    self.log(f"整页渲染完成：保留 {sum(1 for s in snapshots if s)} 页 PNG")
                except Exception as exc:
                    warning = f"整页渲染失败，所有页将回退到逐 shape 模式：{exc}"
                    self.log(warning)
                    result.warnings.append(warning)
            else:
                self.log("未识别到需要整页渲染的复杂幻灯片，全部按 shape 提取。")

        lines: List[str] = [f"# {src.stem}", ""]

        for idx, slide in enumerate(prs.slides, start=1):
            lines.append(f"## 第 {idx} 页")
            lines.append("")

            # 整页缩略图
            snap = snapshots[idx - 1]
            if snap:
                lines.append(md_image(snap))
                lines.append("")

            # 备注
            if slide.has_notes_slide:
                notes_text = slide.notes_slide.notes_text_frame.text.strip()
                if notes_text:
                    lines.append(f"> 备注：{notes_text}")
                    lines.append("")

            # 在整页渲染模式下，是否仍然输出散乱的逐 shape 文本
            should_dump_shapes = (
                snap is None or self.options.keep_shape_text_with_snapshot
            )

            if should_dump_shapes:
                # 按 (top, left) 排序所有 shape，None 视为 0
                shapes = list(slide.shapes)
                shapes.sort(key=lambda s: (
                    s.top if s.top is not None else 0,
                    s.left if s.left is not None else 0,
                ))
                # 在整页渲染模式下，把文本/表格折叠到 <details> 块以免淹没主图
                shape_lines: List[str] = []
                for shape in shapes:
                    # 整页模式下不再重复保存图片（避免和缩略图重复）
                    rendered = self._render_shape(
                        shape, store, skip_pictures=snap is not None
                    )
                    if rendered:
                        shape_lines.append(rendered)
                        shape_lines.append("")

                if shape_lines and snap is not None:
                    lines.append("<details><summary>本页文本内容</summary>")
                    lines.append("")
                    lines.extend(shape_lines)
                    lines.append("</details>")
                    lines.append("")
                else:
                    lines.extend(shape_lines)

            lines.append("---")
            lines.append("")

        # 去掉末尾多余的分隔
        while lines and lines[-1] in ("", "---"):
            lines.pop()

        md_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        result.image_count = store.count
        result.skipped_images = dict(store.skipped)
        return result

    def _render_shape(self, shape, store, skip_pictures: bool = False) -> str:
        """渲染单个 shape，返回 markdown 片段（可能为空字符串）。

        ``skip_pictures=True`` 时跳过所有图片输出（用于整页渲染模式，避免
        缩略图与逐 shape 图片重复出现）。
        """
        # 组合形状：递归渲染子形状
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            sub = []
            children = list(shape.shapes)
            children.sort(key=lambda s: (
                s.top if s.top is not None else 0,
                s.left if s.left is not None else 0,
            ))
            for child in children:
                rendered = self._render_shape(child, store, skip_pictures=skip_pictures)
                if rendered:
                    sub.append(rendered)
            return "\n\n".join(sub)

        # 图片
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            if skip_pictures:
                return ""
            return self._save_picture(shape, store)

        # 占位符里的图片
        if getattr(shape, "is_placeholder", False):
            try:
                image = shape.image  # 仅图片占位符存在
                if skip_pictures:
                    return ""
                ext = (image.ext or "png").lstrip(".")
                rel = store.save(image.blob, ext_hint=ext)
                if rel:
                    return md_image(rel)
            except Exception:
                pass

        # 表格
        if shape.has_table:
            rows: List[List[str]] = []
            for row in shape.table.rows:
                rows.append([md_escape_cell(c.text) for c in row.cells])
            return md_table(rows)

        # 文本
        if shape.has_text_frame:
            tf = shape.text_frame
            paras: List[str] = []
            for para in tf.paragraphs:
                text = "".join(run.text or "" for run in para.runs).strip()
                if not text:
                    continue
                level = para.level or 0
                if level > 0:
                    paras.append(f"{'  ' * level}- {text}")
                else:
                    paras.append(text)
            return "\n".join(paras)

        return ""

    # ---------- 复杂幻灯片识别 ----------

    @staticmethod
    def _flatten_shapes(shapes) -> List:
        """递归展开 group 中的子 shape。"""
        result = []
        for s in shapes:
            if s.shape_type == MSO_SHAPE_TYPE.GROUP:
                try:
                    result.extend(PptxConverter._flatten_shapes(s.shapes))
                except Exception:
                    pass
            else:
                result.append(s)
        return result

    @staticmethod
    def _bbox(s) -> tuple[int, int, int, int]:
        l = s.left or 0
        t = s.top or 0
        return (l, t, l + (s.width or 0), t + (s.height or 0))

    @staticmethod
    def _area(s) -> int:
        return (s.width or 0) * (s.height or 0)

    @staticmethod
    def _overlap_area(b1, b2) -> int:
        x0 = max(b1[0], b2[0])
        y0 = max(b1[1], b2[1])
        x1 = min(b1[2], b2[2])
        y1 = min(b1[3], b2[3])
        if x0 >= x1 or y0 >= y1:
            return 0
        return (x1 - x0) * (y1 - y0)

    @classmethod
    def _is_complex_slide(cls, slide, slide_w: int, slide_h: int) -> bool:
        """启发式判定一张幻灯片是否需要整页渲染。

        命中以下任一条件即判定为复杂：
          1. 大底图 + 多文字标签叠加：有图片 ≥ 30% slide 面积，且 ≥ 3 个非空
             文本框落在该图上（典型：拓扑图 / 架构图 + 标注）
          2. 矢量装饰图（WMF/EMF）≥ 4 张 + 文本框 ≥ 3 个（典型：SmartArt
             拼接成的流程 / 关系图）
          3. 文本框数量 ≥ 10 个（典型：满版散点标注）
        """
        try:
            shapes = cls._flatten_shapes(list(slide.shapes))
        except Exception:
            return False

        slide_area = (slide_w or 1) * (slide_h or 1)

        pictures = [s for s in shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE]

        text_shapes = []
        for s in shapes:
            if not getattr(s, "has_text_frame", False):
                continue
            try:
                txt = s.text_frame.text
            except Exception:
                continue
            if txt and txt.strip():
                text_shapes.append(s)

        # 规则 1：大底图 + 多文字标签叠加
        big_pics = [p for p in pictures if cls._area(p) >= 0.30 * slide_area]
        if big_pics and len(text_shapes) >= 3:
            for p in big_pics:
                pb = cls._bbox(p)
                overlapping = sum(
                    1 for t in text_shapes
                    if cls._overlap_area(cls._bbox(t), pb) > 0
                )
                if overlapping >= 3:
                    return True

        # 规则 2：多张矢量装饰图 + 多文字
        vector_count = 0
        for p in pictures:
            try:
                ext = (p.image.ext or "").lower().lstrip(".")
            except Exception:
                ext = ""
            if ext in ("wmf", "emf"):
                vector_count += 1
        if vector_count >= 4 and len(text_shapes) >= 3:
            return True

        # 规则 3：极多文本框
        if len(text_shapes) >= 10:
            return True

        return False

    def _save_picture(self, shape, store) -> str:
        try:
            image = shape.image
            ext = (image.ext or "png").lstrip(".")
            rel = store.save(image.blob, ext_hint=ext)
            if rel:
                return md_image(rel)
        except Exception:
            return ""
        return ""
