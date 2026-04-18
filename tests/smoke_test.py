"""端到端冒烟测试：生成最小可用的 docx/pptx/xlsx/pdf，跑转换器并校验输出。

直接运行：
    python -m tests.smoke_test
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "tests" / "_tmp"
OUT = ROOT / "tests" / "_out"


def _png_bytes(color=(255, 0, 0), size=(80, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def make_docx(path: Path) -> None:
    from docx import Document
    doc = Document()
    doc.add_heading("Demo 标题", level=1)
    doc.add_paragraph("这是一段普通文字，紧接着一张图片。")

    img_path = TMP / "_red.png"
    img_path.write_bytes(_png_bytes((220, 40, 40)))
    doc.add_picture(str(img_path))

    doc.add_heading("二级标题", level=2)
    doc.add_paragraph("**加粗**与正常混排（这里只是字面量）。")
    table = doc.add_table(rows=2, cols=3)
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            cell.text = f"r{r}c{c}"
    doc.save(str(path))


def make_pptx(path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    blank_layout = prs.slide_layouts[5]
    slide1 = prs.slides.add_slide(blank_layout)
    title = slide1.shapes.title
    if title is not None:
        title.text = "演示页 1"

    img_path = TMP / "_green.png"
    img_path.write_bytes(_png_bytes((40, 200, 80)))
    slide1.shapes.add_picture(str(img_path), Inches(1), Inches(2), Inches(3), Inches(2))

    slide2 = prs.slides.add_slide(blank_layout)
    if slide2.shapes.title is not None:
        slide2.shapes.title.text = "演示页 2"
    tx = slide2.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(1))
    tx.text_frame.text = "第二页一些文本"

    prs.save(str(path))


def make_xlsx(path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage

    wb = Workbook()
    ws = wb.active
    ws.title = "数据"
    ws.append(["姓名", "分数"])
    ws.append(["Alice", 95])
    ws.append(["Bob", 88])

    img_path = TMP / "_blue.png"
    img_path.write_bytes(_png_bytes((40, 80, 220)))
    ws.add_image(XLImage(str(img_path)), "D2")

    ws2 = wb.create_sheet("说明")
    ws2.append(["这是一个空的说明 sheet"])
    wb.save(str(path))


def make_pdf(path: Path) -> None:
    import fitz  # PyMuPDF

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello from PDF page 1", fontsize=14)
    img_path = TMP / "_yellow.png"
    img_path.write_bytes(_png_bytes((240, 200, 40)))
    page.insert_image(fitz.Rect(72, 120, 232, 240), filename=str(img_path))

    page2 = doc.new_page()
    page2.insert_text((72, 72), "Page 2 has only text.", fontsize=14)
    doc.save(str(path))
    doc.close()


def run() -> int:
    if TMP.exists():
        shutil.rmtree(TMP)
    if OUT.exists():
        shutil.rmtree(OUT)
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    docx = TMP / "demo.docx"
    pptx = TMP / "demo.pptx"
    xlsx = TMP / "demo.xlsx"
    pdf = TMP / "demo.pdf"

    print("== 生成测试文件 ==")
    make_docx(docx)
    make_pptx(pptx)
    make_xlsx(xlsx)
    make_pdf(pdf)

    from src.converters.dispatcher import convert_file

    failures = []
    for f in (docx, pptx, xlsx, pdf):
        print(f"\n== 转换 {f.name} ==")
        try:
            result = convert_file(f, OUT, log=lambda m: print("   ", m))
        except Exception as exc:
            print(f"  !! 失败: {exc}")
            failures.append((f.name, str(exc)))
            continue
        md_text = result.markdown_path.read_text(encoding="utf-8")
        print(f"  → {result.markdown_path.name}（{result.image_count} 图）")
        print("  --- markdown 预览 ---")
        for line in md_text.splitlines()[:18]:
            print("    " + line)
        print("  ---")
        # 检查图片引用
        refs = [l for l in md_text.splitlines() if l.startswith("![")]
        for ref in refs:
            # 解析 ()
            inside = ref[ref.find("(") + 1 : ref.rfind(")")]
            ref_path = result.markdown_path.parent / inside
            assert ref_path.exists(), f"图片不存在：{ref_path}"
        print(f"  图片引用 {len(refs)} 条，全部文件存在 ✓")

    if failures:
        print("\n失败列表：", failures)
        return 1
    print("\n全部冒烟测试通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
