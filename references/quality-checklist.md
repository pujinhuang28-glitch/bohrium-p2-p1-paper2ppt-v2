# 逐页质量检查单

默认 `build` 已经自动做标题、要点、图/表、讲稿和来源。这里保留人工复核清单；只有在 build 的 QA 指向具体问题时才需要改 plan。

## 1. 主线

- 封面 → 研究问题/缺口 → 方法（含控制/比较）→ 关键结果（一页一个主张）→ 限制 → 结论。
- 结果页按“主张”而不是“段落”分页。不要按论文顺序整段搬运。
- 确有需要再加 background / discussion / method detail；固定页数下不要用附录凑页。

## 2. 标题

- `title` 是**完整主张句**，不是主题词、章节名或方法流水账。
- 不超过 90 字符；结尾不要用 `...`/`…` 截断。
- 结果标题优先来自结果句、结论句或图注句；方法/表格页用“The study uses…”/“At 72 h…”这类可判定句。
- 去掉 `Here we investigate…`、`We compared … using a two-sided test…` 这类研究/操作开头。
- 例子：`The reporter signal increased by 12.5% at 10 µM compared with vehicle`。

## 3. 要点

- 每页不超过 4 条；每条不超过 16 个英文词（中文按约 2 字/词，避免截成残句）。
- 去掉 `[12]`、`(Figure 1)`、`(n = 6, mean ± s.d.)`、`p < 0.05`、`using a two-sided test` 这类引用/统计括号。
- 数字和单位保留原样：`12.5%`、`5.1-fold`、`10 µM`、`24 h`。
- 每条要点要是能讲出来的判断或条件，不是“见 Table 1”之类的占位句。

## 4. 页级主张与证据

- 每页同时有 `title` 和 `claim`；`claim` 是一句可核验的判断。
- 每页有 `source`，标题页也要有：`p. 3, Figure 2` / `p. 4, Table 1` / `p. 2, Methods`。
- 页码是物理 PDF 页码，从 1 开始。
- 图/表页的 `source` 与图中/表中内容对应；数字要能在所引页找到。

## 5. 图

- 自动草稿用“claim 与图注/正文词汇重叠 + 图置信度”选图；每页最多 1 张图。
- 优先 `confidence=high/medium` 的裁剪图；低置信度图默认不用。
- 方法/流程/架构页可用示意图；`type: "schematic"` 会显示“Schematic (not data)”。
- 引用他人图用 `provenance: "cited"` 并带可见来源。
- 不重画、不拉伸、不裁切论文图；图注保留原图号。

## 6. 表

- 表格页使用 `table.headers` + `table.rows` 的原生可编辑表格。
- 抽取器把复杂表拆成碎片时，不把碎片当整表；可以用手工核对的关键行列。
- 表格标题用表格实际支持的主张（例如“At 72 h, one background dropped below the 12.5% threshold”），不要把 caption 主题或“见 Table 1”当标题。

## 7. 讲稿

- 每页 2–4 句；写“先说什么/指哪个证据/数字怎么解释/怎么转场”。
- 不复述标题；不写“This slide shows…”。
- 结果页说明方向、大小、条件，不只说显著。
- 限制页说清边界；结论页回到开场问题，不引入新结果。

## 8. 版式与模板

- `layout` 使用 `work/template.json` 中的真实版式名；省略时按 `kind` 选。
- 不改 master/layout/theme；模板自带示例页默认清掉，保留用 `--keep-existing` 或 `keep_template_slides`。
- 文字放不下时构建器只降字号（标题 24 pt、正文 14 pt、图注 11 pt 下限）；仍溢出就删短/拆页/换版式。
- 标题、正文、副标题、图注优先写入真实占位符；不要给占位符硬写 font-family/color/bold。

## 9. 约束

- 读 `work/inputs.json.constraints`：`slide_count`、`max_slides`、`min_slides`、`audience`、`duration_min`、`language`。
- `meta.slide_count` 必须等于 `slides` 数量；固定页数必须精确。
- 语言决定中文/英文备注和 `Source:`/`来源` 前缀；中文页码用 `第 N 页，图 M`。

## 10. 验收

- `result.json.status = complete`；`qa_report.json.errors = 0`。
- 重点看 editorial warnings：`title_too_long`、`bullet_too_long`、`notes_sentence_count` 应为 0。
- `sources` 每页有；`notes` 每页有。
- `numeric` 所有值在论文中；有来源页的还要在来源页上。
- `spatial` 无 `text_overflow`；`images` 无裁切/变形/越界；模板部件哈希一致。
- 实际打开 `preview/contact-sheet.png` 看整体节奏，再看有图的 `preview/slide-*.png` 确认图可读。

## 什么时候改 plan

- `qa_report` 明确报 `text_overflow`、`slide_count_mismatch`、`figure_missing_from_deck`、`numeric_value_not_in_paper`、`missing_source`。
- 自动选图/选表不符合论文主线，或需要保留某张关键图。
- 任务要求某个固定叙事顺序/模板版式，自动草稿没有满足。

改完 `/app/work/deck.plan.json` 后重跑：

```bash
python /skills/weekly-skill/scripts/paper2ppt.py assemble --plan /app/work/deck.plan.json --work /app/work --out /app/output
```
