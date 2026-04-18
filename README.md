# Document → Markdown

一个图形化的文档转 Markdown 工具，支持把 **Word / PowerPoint / Excel / PDF** 文件
转换为结构化的 Markdown，并把文档中的图片提取到独立资源目录、按原位置生成
`![]()` 引用，便于二次编辑或喂给 LLM。

> 目标平台：macOS（Apple Silicon 原生 arm64，已在 MacBook Air M4 + Python 3.14
> 上验证），同样可在 Windows / Linux 上运行（仅 GUI 主题略有差异）。

---

## 特性

- 拖拽或对话框选择多文件，批量转换
- 输出结构清晰：`<输出目录>/<文件名>.md` + `<文件名>_assets/` 图片目录
- 按文档原始顺序混排文本、表格与图片引用
- 图片 SHA1 去重，相同图只保存一次
- 旧二进制格式（`.doc / .ppt / .xls`）友好提示
- 解析失败时自动用微软 [MarkItDown](https://github.com/microsoft/markitdown)
  做文本兜底，并在末尾附上提取到的图片清单
- 全程在工作线程中执行，UI 不卡顿，可中止

## 支持的格式

| 类型 | 后缀 | 转换器 |
| --- | --- | --- |
| Word | `.docx` | `python-docx` 按 body 顺序遍历段落/表格/图片 |
| PowerPoint | `.pptx` | `python-pptx` 按页输出，shape 按 (top,left) 排序 |
| Excel | `.xlsx` `.xlsm` | `openpyxl` 输出 markdown 表格 + sheet 内图片 |
| PDF | `.pdf` | `PyMuPDF` 按页、按 bbox 顺序提取文本块与图片 |
| 旧格式 | `.doc` `.ppt` `.xls` | 提示先另存为新格式 |

## 安装与启动（推荐）

```bash
# 进入项目目录
cd /Users/zhouruimin/Tools/Document_Markdown

# 一键启动（首次会自动创建 .venv 并安装依赖）
./run.sh
```

如果你想手动操作：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m src.main
```

> 要求 Python 3.10–3.14（PySide6 6.11 当前支持的范围）。

## 使用步骤

1. 启动后把要转换的文件拖入虚线区域，或点击 **选择文件…** 选取
2. （可选）在 **输出目录** 中指定一个目录；留空则在每个源文件同级生成
   `markdown_output/`
3. 点击 **开始转换**，可在日志区查看每个文件的进度
4. 完成后点击行尾的 **打开** 按钮，直接在系统中查看生成的 `.md`

## 输出示例

```
markdown_output/
├── 设计方案.md
├── 设计方案_assets/
│   ├── image_001.png
│   └── image_002.jpg
├── 季度汇报.md
└── 季度汇报_assets/
    └── image_001.png
```

`设计方案.md` 中将含有：

```markdown
# 设计方案

## 第 1 页

这是第一页的标题文字……

![](设计方案_assets/image_001.png)
```

## 推荐安装：LibreOffice（让 PPT 转换效果飞起）

PowerPoint 经常用「底图 + 多个文本框 + SmartArt」拼合复杂幻灯片（例如网络
拓扑图，背景是张拓扑图，"主机/路由器/核心部分"等是独立 textbox 叠在上
面）。逐 shape 提取出来必然是一堆散乱的标签。

打开 **PPT：智能识别复杂页并渲染整图（推荐）** 选项后，工具会先扫描每页：

- 大底图（≥30% 面积）+ ≥3 个文字标签叠加 → 整页渲染
- ≥4 张 WMF/EMF 矢量装饰 + ≥3 个文本框（典型 SmartArt 拼接） → 整页渲染
- 文本框 ≥10 个（典型拓扑图/流程图标注） → 整页渲染
- 其他普通幻灯片 → 仍按 shape 提取，保持文字可搜索

只对识别为复杂的页调用 LibreOffice 渲染成完整 PNG，文本/表格折叠在
`<details>` 块里既能检索又不淹没主图。实测 6 章教学课件 ~10% 的页被识别
为复杂，刚好覆盖那些"底图+标签"的页，普通文字页保持原样。

```bash
# macOS（Homebrew）
brew install --cask libreoffice
```

或访问 [libreoffice.org/download](https://www.libreoffice.org/download/)
下载安装包。安装后无需任何额外配置；如要指定路径可设置环境变量
`SOFFICE_BIN=/path/to/soffice`。

## 已知限制 / 设计取舍

- **WMF / EMF 矢量图默认跳过**：PowerPoint 内置的 SmartArt 装饰、形状图标等
  会以 WMF 形式嵌入文档，但这类格式在 macOS 与 GitHub / Typora / VS Code 等
  主流 markdown 渲染器中**无法直接显示**（链接看起来像"破图"）。本工具默认
  自动过滤掉，仅保留 PNG / JPG / GIF / BMP / TIFF / WEBP / SVG。
  - 转换日志会显示统计：`已跳过 N 张无法直接渲染的图片（wmf×N, emf×N）`
  - 如确实需要保留，勾选界面中的 **包含 WMF/EMF 矢量图** 即可
- **图片路径自动 URL 编码**：路径里的空格 / `?` / `#` / `[]` 等会被替换为
  `%20` 等百分号编码，避免 markdown 渲染器解析失败。中文等 unicode 字符
  保持原样，可读性更好。
- **PPT 散乱文本**：见上方 LibreOffice 整页渲染模式。
- **旧二进制格式**：`.doc / .ppt / .xls` 不能直接读取。请先用 LibreOffice / Office
  另存为 `.docx / .pptx / .xlsx`。如需自动化，可手动安装 LibreOffice 后用
  `soffice --convert-to docx <file>` 预处理。
- **扫描型 PDF**：PyMuPDF 仅能拿到整页位图，无法直接 OCR。日志中会给出提示，
  后续可接入 RapidOCR 等本地 OCR 方案。
- **DOCX 浮动图片**（`<wp:anchor>`）：会在文末以「未定位图片」分组列出，行内
  图片（`<wp:inline>`）则按位置插入。

## 故障排除

- **macOS 启动后立即 `segmentation fault`**：通常与 macOS 输入法 (IMK) 在
  Python 3.14 + PySide6 上的兼容性有关。本工具已默认开启 `faulthandler`、
  禁用原生菜单栏、强制 layer-backed view 来规避。如仍偶发，可尝试：
  - 切换到英文输入法后再启动
  - `pip install --upgrade PySide6` 升级到最新版
  - 终端输出会包含 Python traceback，请反馈给作者

## 项目结构

```
Document_Markdown/
├── README.md
├── requirements.txt
├── run.sh
└── src/
    ├── main.py
    ├── gui/
    │   ├── main_window.py
    │   ├── worker.py
    │   └── drag_drop_widget.py
    ├── converters/
    │   ├── base.py
    │   ├── dispatcher.py
    │   ├── docx_converter.py
    │   ├── pptx_converter.py
    │   ├── xlsx_converter.py
    │   ├── pdf_converter.py
    │   └── fallback.py
    └── utils/
        ├── image_utils.py
        └── markdown_utils.py
```

## 许可

MIT
