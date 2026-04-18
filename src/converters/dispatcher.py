from __future__ import annotations

from pathlib import Path
from typing import Optional

from .base import BaseConverter, ConvertOptions, ConvertResult, LogFn
from .docx_converter import DocxConverter
from .fallback import MarkItDownFallback
from .pdf_converter import PdfConverter
from .pptx_converter import PptxConverter
from .xlsx_converter import XlsxConverter


SUPPORTED_SUFFIXES = {
    ".docx", ".pptx", ".xlsx", ".xlsm", ".pdf",
    # 旧格式：会给出明确提示
    ".doc", ".ppt", ".xls",
}


_LEGACY_HINT = (
    "暂不支持旧二进制格式 {ext}，请用 LibreOffice / Office 另存为 "
    "{new_ext} 后重试。"
)
_LEGACY_MAP = {
    ".doc": ".docx",
    ".ppt": ".pptx",
    ".xls": ".xlsx",
}


def _build_converter(
    suffix: str,
    log: Optional[LogFn],
    options: ConvertOptions,
) -> Optional[BaseConverter]:
    suffix = suffix.lower()
    if suffix == ".docx":
        return DocxConverter(log=log, options=options)
    if suffix == ".pptx":
        return PptxConverter(log=log, options=options)
    if suffix in (".xlsx", ".xlsm"):
        return XlsxConverter(log=log, options=options)
    if suffix == ".pdf":
        return PdfConverter(log=log, options=options)
    return None


def _log_skipped(log: LogFn, result: ConvertResult) -> None:
    if not result.skipped_images:
        return
    summary = ", ".join(f"{k}×{v}" for k, v in sorted(result.skipped_images.items()))
    msg = (
        f"已跳过 {sum(result.skipped_images.values())} 张无法直接渲染的图片"
        f"（{summary}）。如需保留请在设置中勾选「包含 WMF/EMF 矢量图」。"
    )
    log(msg)
    result.warnings.append(msg)


def convert_file(
    src: Path,
    out_dir: Path,
    log: Optional[LogFn] = None,
    *,
    enable_fallback: bool = True,
    options: Optional[ConvertOptions] = None,
) -> ConvertResult:
    """根据扩展名分派到对应转换器；失败时按需调用 MarkItDown 兜底。"""
    if log is None:
        def log(_: str) -> None:
            return None

    options = options or ConvertOptions()

    suffix = src.suffix.lower()
    if suffix in _LEGACY_MAP:
        raise RuntimeError(
            _LEGACY_HINT.format(ext=suffix, new_ext=_LEGACY_MAP[suffix])
        )

    converter = _build_converter(suffix, log, options)
    if converter is None:
        raise RuntimeError(f"暂不支持的文件类型：{suffix}")

    try:
        log(f"使用 {converter.__class__.__name__} 转换 {src.name}")
        result = converter.convert(src, out_dir)
        _log_skipped(log, result)
        return result
    except Exception as exc:
        log(f"原生解析失败：{exc}")
        if not enable_fallback:
            raise
        log("尝试使用 MarkItDown 兜底 ...")
        fb = MarkItDownFallback(log=log, options=options)
        result = fb.convert(src, out_dir)
        result.warnings.append(f"原生解析失败已使用 MarkItDown 兜底：{exc}")
        _log_skipped(log, result)
        return result
