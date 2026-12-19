---
name: paper2ppt
description: "把论文 PDF/研究材料按给定 PPTX 模板转成可编辑、证据可追溯的学术汇报 PPT。触发条件：输入包含论文 PDF（或论文文本）、PowerPoint 模板 .pptx/.potx、task.md/case.json，要求输出 .pptx、逐页讲稿、页级证据映射、渲染 PDF/PNG 与 result.json；或用户说“论文转学术 PPT”“论文汇报”“paper to slides”“speaker notes”“页级主张”“图表引用”“模板占位符”“导出渲染检查”。适用于固定页数、给定听众/时长、给定模板的学术汇报；不适用于扫描件 OCR、科研绘图美化、论文精读结论生成或纯 HTML 幻灯片。"
---

# paper2ppt：论文 → 可交付学术 PPT

把论文和真实 PowerPoint 模板转成**可编辑、可放映、每页能回查论文**的学术汇报。默认一条命令完成抽取、页级草稿、套版、渲染和审计；**不需要 Agent 先手写 plan**。全程离线，不调用外部 API。

## 触发条件

- 输入里有论文 PDF/文本、`.pptx`/`.potx` 模板、`task.md`/`case.json`。
- 任务要求 `.pptx`、讲稿、页级证据映射、渲染预览或 `result.json`。
- 任务给出固定页数、听众/时长、模板或语言约束。

## 一条命令（默认路径）

```bash
python /skills/weekly-skill/scripts/paper2ppt.py build --input /input --work /app/work --out /app/output
```

`build` 依次执行 `prepare` → claim-first auto draft → `assemble`（套模板、写讲稿/证据映射、渲染 PDF/PNG、审计、写 `result.json`）。输出在 `/app/output/`；可编辑 plan 在 `/app/work/deck.plan.json`。**先跑 build，再读 `result.json`。**

## 只查三件事

1. **`result.json.status`**
   - `complete`：交付件和审计通过，可直接使用。
   - `partial`：已有产物但存在显式限制（无模板、无图/表、无渲染、字体替换等）。读 `limitations` 和 `qa.issues`，不要当作全部完成。
   - `failed`：没有可用产物。读 `error`，不要伪造。
2. **`/app/output/qa_report.json`**
   - 看 `errors`、`warnings` 和 `checks`。
   - 关键错误码：`text_overflow`、`rendered_text_missing`、`missing_source`、`slide_count_mismatch`、`numeric_value_not_in_paper`、`notes_missing`、`figure_missing_from_deck`、`template_parts_modified`。
   - 编辑性检查：`title_too_long`（>90 字符）、`bullet_too_long`（>16 词）、`notes_sentence_count`（不是 2–4 句）。
3. **`result.json.limitations` / `uncertainty`**
   - 逐条确认是否影响交付：原始图不可用、表格被拆碎、模板未套用、LibreOffice 或字体缺失、抽取受限等。

`status=complete` 时结束。不要手改 `result.json` 或 `qa_report.json` 把失败改成通过；要改内容就改 `deck.plan.json` 后重跑 `assemble`。

## 交付物

- `deck.pptx`：可编辑，使用模板 master/layout/placeholder。
- `preview.pdf`、`preview/slide-*.png`：真实渲染。
- `speaker_notes.md`、每页备注（2–4 句）。
- `evidence_map.csv/.md/.json`：页级来源映射。
- `qa_report.json`、`render_report.json`、`build_manifest.json`、`result.json`。

## 自动草稿的质量规则

- **标题是主张**：从结果句、结论句或图注中提取，≤90 字符；去掉 `Here we investigate…`、`We compared … using…` 等研究/方法开头；没有结果句时用图注或设计句，仍保持完整主张。
- **要点 ≤4 条、每条 ≤16 词**：去引用、去括号内统计细节，保留数字与单位；中文按词估算，短句不截断。
- **图由 claim 选**：用 claim 与图注/正文词汇重叠、高分图优先；每页最多 1 图；方法/流程页可放 schematic 并标注；表格页使用原生表格。
- **每页 `source` 可见**：`p. N, Figure M` / `p. N, Table K` / `p. N, Methods`；标题页也要有。
- **讲稿 2–4 句**：说什么、指哪个证据、数字怎么解释、如何转场；不复述标题。
- **模板不重画**：只读 master/layout/theme；母版/版式/主题部件做 SHA-256 比对；模板自带示例页默认移除。
- **数字不改写**：只写论文原数、原单位；审计回查正文/图注/表格。

完整检查单见 `references/quality-checklist.md`，plan 字段见 `references/plan-schema.md`。

## 只有 build 不够时才走高级路径

如果 `qa_report` 指出版式、图片、表格或页数需要人工调整：

```bash
# 读论文抽取、模板清单和自动草稿
# 按 references/quality-checklist.md 修改 /app/work/deck.plan.json
python /skills/weekly-skill/scripts/paper2ppt.py assemble --plan /app/work/deck.plan.json --work /app/work --out /app/output
```

可选命令：`draft --work /app/work --force` 重新生成自动草稿；`render` 只渲染；`audit` 只审计；`probe` 只看输入。`--help` 为准。进阶路径的 `prepare`/`draft` 仍可用于先看抽取。

## 异常与降级

| 情况 | 行为 |
|---|---|
| 无模板 | 内置兜底版式，`template.fallback=true`，`status=partial`；明确告知，不冒充模板。 |
| 无 PDF 文本层/扫描件 | 不编造正文；`extract.status` 标失败或限制，需要 OCR/可复制文本。 |
| 无 PyMuPDF | 回退 `pypdf`/`pdftotext`；图/表缺失写进 `limitations`。 |
| 无 LibreOffice | `render.status=unavailable`，不伪造 PDF/PNG，`status=partial`。 |
| 缺图/裁图失败 | 跳过该页图并报错；不伪造图。 |
| 复杂表/碎片 | 跳过碎片，不把多块拼成整表。 |
| 文字溢出 | 构建器只降字号并记录；仍溢出就删短、拆页或换版式，不能硬塞。 |

## 依赖与边界

- 必需：Python 3.10+、`python-pptx`。推荐：`PyMuPDF`、`Pillow`、LibreOffice、`pdftoppm`。
- 适用：中英文论文、16:9/4:3 模板、固定/上限页数、给定听众/时长。
- 不适用：OCR、图片公式识别、重新绘制科研图、需要联网补全数据的任务。

## 自检与参考

```bash
python /skills/weekly-skill/scripts/paper2ppt.py --help
python /skills/weekly-skill/scripts/paper2ppt.py --self-test
```

- `references/plan-schema.md`：plan JSON 字段和布局。
- `references/quality-checklist.md`：逐页质量检查单。
- `references/audit-outputs.md`：审计项、输出文件和降级细节。
- `README.md`：完整运行与依赖说明；`examples/README.md`：合成示例。
