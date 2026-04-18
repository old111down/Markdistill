from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Optional

try:
    from PIL import Image  # type: ignore
except Exception:  # pragma: no cover - Pillow 缺失时降级
    Image = None  # type: ignore


# 常见图片扩展映射（按文件签名识别 + 兜底）
_SIGNATURES: list[tuple[bytes, str]] = [
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
    (b"BM", "bmp"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
    (b"RIFF", "webp"),  # 进一步靠 WEBP 子签名判定
    # WMF / EMF 矢量图（Windows Metafile / Enhanced Metafile）
    (b"\xd7\xcd\xc6\x9a", "wmf"),
    (b"\x01\x00\x00\x00", "emf"),
]


# Web / Markdown 渲染器普遍可显示的图片格式白名单
DEFAULT_RENDERABLE_EXTS = {
    "png", "jpg", "jpeg", "gif", "bmp", "tiff", "tif", "webp", "svg",
}

# 矢量图（在 macOS / GitHub / Typora 等环境中通常无法直接渲染）
NON_RENDERABLE_EXTS = {"wmf", "emf"}


def detect_extension(blob: bytes, fallback: str = "png") -> str:
    """根据二进制头部识别图片类型，失败则返回 fallback。"""
    for sig, ext in _SIGNATURES:
        if blob.startswith(sig):
            if ext == "webp" and not (len(blob) >= 12 and blob[8:12] == b"WEBP"):
                continue
            return ext
    return fallback


_PATH_REPLACE = {
    " ": "%20",
    "?": "%3F",
    "#": "%23",
    "[": "%5B",
    "]": "%5D",
    "<": "%3C",
    ">": "%3E",
    '"': "%22",
}


def encode_md_path(rel_path: str) -> str:
    """对 markdown 引用路径做最小化转义：只编码会破坏 markdown 链接的字符。

    中文等 unicode 字符在 GitHub / Typora / VS Code 等主流渲染器中直接支持，
    保持原样可读性更好。空格、``?``、``#`` 等会被替换为百分号编码。
    """
    out = []
    for ch in rel_path:
        out.append(_PATH_REPLACE.get(ch, ch))
    return "".join(out)


class ImageStore:
    """带 SHA1 去重的图片存储器。

    同一张图片只会写盘一次，所有引用都返回同一个相对路径。

    通过 ``allowed_exts`` 控制哪些图片格式会被写入并返回引用路径；
    不在白名单内的格式（默认包括 WMF/EMF 矢量图）会被丢弃，并通过
    ``skipped`` 字典统计被跳过的扩展数量，供日志展示。
    """

    def __init__(
        self,
        assets_dir: Path,
        prefix: str = "image",
        max_width: Optional[int] = None,
        allowed_exts: Optional[set[str]] = None,
    ) -> None:
        self.assets_dir = assets_dir
        self.prefix = prefix
        self.max_width = max_width
        self.allowed_exts = allowed_exts if allowed_exts is not None else set(DEFAULT_RENDERABLE_EXTS)
        self._hash_to_name: dict[str, str] = {}
        self._counter = 0
        self.skipped: dict[str, int] = {}

    @property
    def count(self) -> int:
        return len(self._hash_to_name)

    def save(self, blob: bytes, ext_hint: Optional[str] = None) -> Optional[str]:
        """保存图片二进制，返回相对于 markdown 的引用路径（已 URL 编码）。

        失败或被白名单过滤时返回 None。
        """
        if not blob:
            return None

        ext = (ext_hint or detect_extension(blob)).lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        if ext == "tif":
            ext = "tiff"

        # 与白名单不匹配 → 跳过并记录
        if self.allowed_exts and ext not in self.allowed_exts:
            self.skipped[ext] = self.skipped.get(ext, 0) + 1
            return None

        digest = hashlib.sha1(blob).hexdigest()
        if digest in self._hash_to_name:
            name = self._hash_to_name[digest]
            return encode_md_path(f"{self.assets_dir.name}/{name}")

        # 如启用最大宽度限制且 Pillow 可用，则按比例缩放
        out_blob = blob
        if self.max_width and Image is not None:
            try:
                with Image.open(io.BytesIO(blob)) as im:
                    if im.width > self.max_width:
                        ratio = self.max_width / im.width
                        new_size = (self.max_width, max(1, int(im.height * ratio)))
                        im = im.resize(new_size)
                        buf = io.BytesIO()
                        save_fmt = "PNG" if ext == "png" else "JPEG"
                        if save_fmt == "JPEG" and im.mode != "RGB":
                            im = im.convert("RGB")
                        im.save(buf, format=save_fmt, quality=88)
                        out_blob = buf.getvalue()
                        ext = "png" if save_fmt == "PNG" else "jpg"
            except Exception:
                out_blob = blob  # 缩放失败回退到原图

        self._counter += 1
        name = f"{self.prefix}_{self._counter:03d}.{ext}"
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        (self.assets_dir / name).write_bytes(out_blob)
        self._hash_to_name[digest] = name
        return encode_md_path(f"{self.assets_dir.name}/{name}")

    def skipped_summary(self) -> str:
        """返回被跳过格式的统计字符串，例如 'wmf×7, emf×2'，没有则返回空串。"""
        if not self.skipped:
            return ""
        return ", ".join(f"{k}×{v}" for k, v in sorted(self.skipped.items()))
