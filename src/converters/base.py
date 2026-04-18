from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional


LogFn = Callable[[str], None]


@dataclass
class ConvertResult:
    """转换结果汇总。"""

    source_file: Path
    markdown_path: Path
    assets_dir: Path
    image_count: int = 0
    skipped_images: dict = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    used_fallback: bool = False


@dataclass
class ConvertOptions:
    """转换器可选行为开关。"""

    #: 是否同时保留 WMF/EMF 等矢量图（这类图在 macOS / Web 上一般无法直接渲染）
    include_vector_images: bool = False
    #: 图片最大宽度（像素），超过会按比例缩放；None 表示不缩放
    image_max_width: Optional[int] = None
    #: PPTX：是否启用整页渲染功能（需 LibreOffice）。开启后默认仅对识别为
    #: “复杂结构”（底图 + 多文本框 / SmartArt 拼接 / 满版散点标注）的幻灯片
    #: 渲染整图，其他页仍走逐 shape 提取以保持可搜索性
    render_slide_snapshot: bool = False
    #: True：仅复杂幻灯片才渲染整图；False：所有幻灯片都渲染整图
    snapshot_only_complex: bool = True
    #: 渲染整页时使用的 DPI
    snapshot_dpi: int = 144
    #: 渲染整页时是否仍保留逐 shape 提取的文本（折叠在 <details> 块中）
    keep_shape_text_with_snapshot: bool = True


class BaseConverter:
    """各格式转换器的基类。

    子类需实现 :meth:`convert`，把源文件转换为 markdown 并把图片写入 assets 目录。
    """

    #: 支持的文件后缀列表，由子类覆写
    suffixes: tuple[str, ...] = ()

    def __init__(
        self,
        log: Optional[LogFn] = None,
        options: Optional[ConvertOptions] = None,
    ) -> None:
        self._log: LogFn = log or (lambda msg: None)
        self.options: ConvertOptions = options or ConvertOptions()

    def make_image_store(self, assets_dir: Path):
        """根据当前选项构造一个 ImageStore。"""
        from ..utils.image_utils import (
            DEFAULT_RENDERABLE_EXTS,
            NON_RENDERABLE_EXTS,
            ImageStore,
        )

        allowed = set(DEFAULT_RENDERABLE_EXTS)
        if self.options.include_vector_images:
            allowed |= NON_RENDERABLE_EXTS
        return ImageStore(
            assets_dir,
            max_width=self.options.image_max_width,
            allowed_exts=allowed,
        )

    def log(self, msg: str) -> None:
        self._log(msg)

    def convert(self, src: Path, out_dir: Path) -> ConvertResult:  # pragma: no cover
        raise NotImplementedError

    @staticmethod
    def derive_paths(src: Path, out_dir: Path) -> tuple[Path, Path]:
        """根据源文件生成输出 .md 路径与同级 assets 目录。"""
        stem = src.stem
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"{stem}.md"
        assets_dir = out_dir / f"{stem}_assets"
        return md_path, assets_dir
