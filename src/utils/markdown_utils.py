from __future__ import annotations

from typing import Iterable, List


def md_escape_cell(text: str) -> str:
    """对 markdown 表格单元格做最小转义。"""
    if text is None:
        return ""
    text = str(text)
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", " ")
        .replace("\n", " ")
        .strip()
    )


def md_table(rows: Iterable[Iterable[str]]) -> str:
    """把二维数据渲染成 markdown 表格。"""
    rows_list: List[List[str]] = [
        [md_escape_cell(c) for c in row] for row in rows
    ]
    if not rows_list:
        return ""

    width = max(len(r) for r in rows_list)
    rows_list = [r + [""] * (width - len(r)) for r in rows_list]

    if len(rows_list) == 1:
        # 仅有一行时补一行空表头，保持表格语法合法
        header = rows_list[0]
        body: List[List[str]] = []
    else:
        header = rows_list[0]
        body = rows_list[1:]

    sep = ["---"] * width
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(sep) + " |"]
    for row in body:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def md_image(rel_path: str, alt: str = "") -> str:
    return f"![{alt}]({rel_path})"


def md_heading(text: str, level: int = 1) -> str:
    level = max(1, min(6, level))
    return f"{'#' * level} {text}"
