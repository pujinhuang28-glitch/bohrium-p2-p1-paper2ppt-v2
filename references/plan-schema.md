# page plan schema

`work/deck.plan.json` 是 build 生成的中间文件；只在自动结果需要人工修正时编辑它。字段 schema 为 `paper2ppt-plan/1.0`。

## 顶层

```json
{
  "schema": "paper2ppt-plan/1.0",
  "meta": {
    "title": "Paper title",
    "subtitle": "Authors / venue / DOI",
    "audience": "First-year PhD students",
    "duration_min": 10,
    "language": "en",
    "slide_count": 8,
    "case_id": "demo-regular",
    "keep_template_slides": false
  },
  "slides": []
}
```

- `meta.slide_count` 必须等于 `slides` 长度。
- `language` 取 `en` / `zh`；决定备注语言与来源前缀。
- `keep_template_slides: true` 等价于 `--keep-existing`，保留模板自带幻灯片。
- `meta.template` 可写显式模板路径；`--template` 优先级更高。

## slide 字段

| 字段 | 说明 |
|---|---|
| `id` | 页 id，建议 `s1`、`s2`…；build 会重编号。 |
| `kind` | `title`、`question`、`method`、`result`、`table`、`limitation`、`conclusion`、`background`、`discussion`、`section`、`detail` 之一。 |
| `layout` | 模板真实版式名，例如 `Title Slide`、`Title and Content`、`Two Content`；省略时按 kind 选。 |
| `title` | 页标题，建议主张句、≤90 字符。 |
| `subtitle` | 仅标题页；作者/单位/DOI。 |
| `claim` | 本页一句完整判断。 |
| `bullets` | 字符串或 `{text, level, evidence}` 对象数组；每页建议 ≤4 条、每条 ≤16 词。 |
| `source` | 必填；可见来源，格式见下。 |
| `notes` | 讲者备注；建议 2–4 句。 |
| `figure` | 图对象，见下。 |
| `table` | 表对象，见下。 |
| `placeholders` | 可选：`{"占位符名或 idx": "文字"}`。 |
| `output_filename` | 可选：仅安全 `.pptx` 文件名；默认 `deck.pptx`。 |

## 结果页示例

```json
{
  "id": "s4",
  "kind": "result",
  "layout": "Two Content",
  "title": "The reporter signal increased by 12.5% at 10 µM compared with vehicle",
  "claim": "The reporter signal increased by 12.5% at 10 µM compared with vehicle.",
  "bullets": [
    {"text": "At 20 µM the signal reached 5.1-fold over baseline", "level": 0, "evidence": "p. 1, Results"},
    {"text": "The dose-response was monotonic from 0 to 20 µM", "level": 0, "evidence": "p. 1, Results"}
  ],
  "figure": {
    "path": "figures/fig-01-Figure-1-p1.png",
    "label": "Figure 1",
    "caption": "Figure 1 | Dose-dependent reporter signal. Values are mean ± s.d. (n = 6 per dose).",
    "source": "p. 1, Figure 1",
    "type": "data",
    "provenance": "this_paper"
  },
  "source": "p. 1, Figure 1",
  "notes": "Let the audience read Figure 1 before you speak. Explain the key values 12.5%, 10 µM, 20 µM and 5.1-fold. Evidence: p. 1, Figure 1. Transition: the next page adds another line of evidence."
}
```

## 表格页示例

```json
{
  "id": "s6",
  "kind": "table",
  "layout": "Title and Content",
  "title": "At 72 h, one background dropped below the 12.5% threshold",
  "claim": "At 72 h, one background dropped below the 12.5% threshold.",
  "bullets": [],
  "table": {
    "label": "Table 1",
    "caption": "Table 1 | Signal stability by background and time window.",
    "source": "p. 2, Table 1",
    "headers": ["Background", "24 h", "48 h", "72 h"],
    "rows": [["A", "1.13", "1.11", "1.09"]]
  },
  "source": "p. 2, Table 1",
  "notes": "Use the table as a check on the figure. Point to the 72 h row. Evidence: p. 2, Table 1. Transition: confirm the result, then mark the boundary."
}
```

## 字段细节

### `bullets`

- 字符串：`"短要点"`。
- 对象：`{"text": "短要点", "level": 0, "evidence": "p. 2, Results"}`。
- `level` 从 0 开始；`evidence` 可选，会进入 evidence map。
- 审计会数词数并检查引用/统计括号；自动草稿已去掉。

### `figure`

- `path`：相对 `work` 目录（`figures/...`）或绝对路径。
- `label`：`Figure 1` / `图 1`。
- `caption`：短图注；保留图号、数值、单位。
- `source`：`p. N, Figure M`。
- `type`：`data` 或 `schematic`。流程/架构/概念图用 `schematic`，构建器会在可见图注加 “Schematic (not data)”。
- `provenance`：`this_paper` 或 `cited`；`cited` 会加“引自其他研究”标识。
- 每页最多 1 张图；自动草稿按 claim 与图注/正文的词汇重叠、图置信度和结果句匹配选图。

### `table`

- `headers`：表头字符串数组。
- `rows`：二维字符串数组。
- `caption`：短表注；保留表号。
- `source`：`p. N, Table K`。
- `label`：`Table 1` / `表 1`。
- 表格是原生可编辑 `GraphicFrame`，不是图片。

### `source` 写法

- `p. 3, Figure 2`
- `p. 4, Table 1`
- `pp. 2-3, Methods`
- `p. 2, Results`
- 中文：`第 2 页，图 1` / `第 3 页，表 1` / `第 2 页，方法`
- 标题页：`p. 1, title page` / `第 1 页，标题页`

页码是**物理 PDF 页码**，从 1 开始。

### `layout`

- 用 `work/template.json` 中真实存在的版式名。
- 自动草稿读 `template.recommended`（title/content/two_content）；找不到时构建器回退到最接近的真实版式并记录。
- 含图+要点通常用 `Two Content`；文字页用 `Title and Content`；表格页用 `Title and Content`。

### 约束

- `slides` 数量必须符合 `inputs.json.constraints` 的 `slide_count` / `min_slides` / `max_slides`。
- 固定页数下不要用附录或重复页凑数。
- 数字、单位、`±`、`%`、`µM`、`fold` 用论文原样；审计会回查。
