# 构建、审计与输出

## 一次 build 的内部顺序

```text
paper2ppt build --input /input --work /app/work --out /app/output
  prepare       发现论文/模板，抽文本/图/表，读约束
  draft         生成 claim-first 页级 plan（可人工修改）
  assemble      用真实模板建 pptx，写讲稿、来源、图、表、证据映射
  render        LibreOffice → preview.pdf；PyMuPDF/pdftoppm → PNG
  audit         回读实际 pptx/PDF，写 qa_report.json / result.json
```

## 输出文件

| 文件 | 内容 |
|---|---|
| `deck.pptx` | 可编辑演示文稿。 |
| `speaker_notes.md` | 逐页讲稿；每页备注同步写入 PowerPoint notes。 |
| `evidence_map.csv/.md/.json` | 页级来源、图/表、要点证据。 |
| `preview.pdf` | 真实渲染 PDF。 |
| `preview/slide-*.png` | 逐页 PNG。 |
| `preview/contact-sheet.png` | 两张以上时的 contact sheet（用于看整体节奏）。 |
| `qa_report.json` | 逐项审计结果、errors、warnings、checks。 |
| `render_report.json` | 渲染器、页数、PNG 数、字体/渲染限制。 |
| `build_manifest.json` | 每页版式/占位符/文本框/图/表、模板部件哈希、字号适配。 |
| `change_log.md` | 相对模板和 plan 的变更记录。 |
| `result.json` | 面向调用方的状态、摘要、输出路径、限制和 output_contract 字段。 |

`result.json` 会提升 `output_contract` 字段到顶层，别名处理记在 `contract_fill`，无法识别的记在 `contract_unresolved`。`case_id` 来自 `case.json`，缺省为输入目录名。

## 审计检查项

### 模板与占位符

- master/layout/theme 部件构建前后 SHA-256：`template_parts_modified`。
- 版式是否来自真实模板：`template_fallback`、`layout_not_found`。
- 标题/正文占位符是否使用：`no_title_placeholder`、`no_filled_placeholder`。
- 占位符里是否显式写 font-family/color/bold：`placeholder_direct_format`（警告）。
- 字号适配记录：`font_size_fit`（信息）；只改字号，保持主题字体/颜色。

### 来源与数字

- 每页 `source` 可见：`missing_source`、`source_not_visible`。
- 页码在 PDF 范围：`source_page_out_of_range`。
- 图/表标签能在抽取结果找到：`figure_label_not_found` 等。
- 数字在论文正文/图注/表格：`numeric_value_not_in_paper`。
- 数字在所引页：`numeric_value_not_on_cited_pages`。
- 数字回查会容忍 0.50/0.5、1,000/1000 这类格式差。

### 讲稿与编辑约束

- `notes_missing`、`notes_too_short`、`notes_auto_generated`、`notes_repeat_slide`。
- `title_too_long`（>90 字符）、`title_ellipsis`、`title_research_method`。
- `too_many_bullets`（>4）、`bullet_too_long`（>16 词）。
- `notes_sentence_count`（不在 2–4 句）。
- 这些 editorial 项为警告；自动草稿应全部为 0。

### 图与表

- 图片 crop/长宽比/越界：`image_cropped`、`image_distorted`、`image_outside_slide`。
- 图缺失/插入失败：`missing_figure`、`figure_missing_from_deck`。
- schematic 是否可见标注：`schematic_not_labeled`。
- cited 图是否可见标注：`cited_figure_not_labeled`。
- 表格 caption/source/单元格数检查。

### 渲染回读

- `rendered_text_missing`：计划文字在 PDF 中找不到。
- `text_overflow`：PDF span 超出预设文本框。
- `text_outside_slide`：文字越出页面。
- `orphan_rendered_text`：文字不在任何计划框内。
- `font_substitution` / `font_metric_substitute`：字体被替换；区分已知度量兼容替代。
- `render_page_count_mismatch`、`preview_png_incomplete`。
- `text_overflow`、`render_unavailable` 等是硬错误；`status` 会降为 `partial`/`failed`。

## 状态

- `complete`：`errors=0`；渲染可用；模板/来源/讲稿/数字检查通过。警告仍可能存在，需读。
- `partial`：有产物，但有显式限制或错误（常见：无模板、无图、无表、无 LibreOffice、字体缺失、抽取受限）。
- `failed`：没有可用交付件（例如 `python-pptx` 缺失、模板打不开、构建异常）。

`partial` 不等于可以忽略；读 `limitations` 和 `qa.issues`，确认是环境限制还是内容问题。

## 依赖与降级

| 依赖 | 级别 | 缺失时 |
|---|---|---|
| Python 3.10+ | 必需 | 无法运行。 |
| `python-pptx` | 必需 | `status=failed`，不伪造 `.pptx`。 |
| `PyMuPDF` | 推荐 | 回退 `pypdf`/`pdftotext`；图/表/布局能力降级并写明。 |
| `Pillow` | 推荐 | 图片尺寸/文字测量/缩略图能力降级。 |
| LibreOffice | 推荐 | `render.status=unavailable`，无真 PDF/PNG，`status=partial`。 |
| `pdftoppm` | 可选 | 无 PyMuPDF 时 PDF→PNG 回退。 |
| `reportlab`/`matplotlib` | 仅 make_demo | 示例生成跳过，不影响主流程。 |
| `fc-list` | 可选 | 仅依据嵌入字体判断替代。 |

不依赖网络或外部 API。所有路径通过命令行传入，不依赖作者本机绝对路径。`--template` 可显式指定模板；`--keep-existing` 保留模板自带页。

## 自检

```bash
python /skills/weekly-skill/scripts/paper2ppt.py --self-test
python /skills/weekly-skill/scripts/paper2ppt.py build --help
```

逐脚本自检命令见根目录 `README.md` 的“自检”一节；v2 的实测记录见 `references/v2-validation.md`。
