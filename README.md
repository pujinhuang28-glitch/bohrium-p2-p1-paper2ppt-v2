# paper2ppt

把论文 PDF（或论文文本）和真实 PowerPoint 模板转成**可编辑、可放映、证据可追溯**的学术汇报 PPT。输出 `.pptx`、逐页讲稿、页级证据映射、真实渲染的 PDF/PNG 预览和结构化 `result.json`。

- 版本：P1 v2（工具版本 1.0.0）
- 运行方式：离线，不调用外部 API
- 入口：`SKILL.md`
- 面向平台：`/input` → `/app/work` → `/app/output`；Skill 安装在 `/skills/weekly-skill`

## 解决的问题

学术汇报不是把论文段落切成幻灯片。常用做法会在这些地方失败：

- 摘要/段落按顺序贴页，主线丢失；
- 图号、表号、页码与正文引用对不上；
- 示意图被当成实验数据；
- 数值、单位、误差在搬运中被改写；
- 长标题/长要点溢出文本框，或者靠缩到看不清的字号硬塞；
- 模板的标题/页脚/配色/字体被覆盖；
- 讲稿缺失，或只是把页面文字重复一遍；
- 导出 PDF 后字体替换、图被裁、换机版式崩坏。

`paper2ppt` 把这条链路做成可复跑的命令行流程，并在真实产物上做独立审计。

## 目录

```text
SKILL.md                     Agent 入口：触发条件、一条 build、三项检查
README.md                    本文件
SUBMISSION.md                本次提交说明（好任务/好作品/好效果 + 评分维度/基线）
scripts/
  paper2ppt.py               主 CLI：build 一键路径；probe/prepare/draft/assemble/render/audit
  academic_draft.py          claim-first 自动草稿（标题、要点、选图/表、讲稿）
  paper_ingest.py            输入发现、论文抽取、模板盘点
  deck_build.py              套模板、占位符、图表、备注、证据映射、构建清单
  render_check.py            LibreOffice/PDF 渲染与独立审计、result.json
  skill_common.py            公共工具、可选依赖探测
  make_demo.py               合成示例数据生成器（不是正式案例答案）
references/
  plan-schema.md             plan JSON 字段与示例
  quality-checklist.md       逐页质量检查单
  audit-outputs.md           审计项、输出文件、降级行为
  v2-validation.md           v2 本地实测记录
examples/
  README.md                  合成示例的跑法与说明
  sample_plan.json           合成示例的 8 页 plan（明确标注 example）
  baseline_no_skill.py       本地 no-Skill 基线脚本（python-pptx 直接建页）
  baseline_metrics.json      同一论文/模板的本地 no-Skill 基线对照
```

## 依赖

| 依赖 | 级别 | 用途 | 缺失时 |
|---|---|---|---|
| Python 3.10+ | 必需 | 运行全部脚本 | 无法运行 |
| `python-pptx` | 必需 | 打开模板、写占位符、生成可编辑 `.pptx` | `status: failed`，不伪造 pptx |
| `PyMuPDF`（`pymupdf`/`fitz`） | 推荐 | 页面布局、图裁剪、表格抽取、渲染回读 | 回退 `pypdf` 或 `pdftotext`，图/表缺失，`status: partial` |
| `Pillow` | 推荐 | 图片尺寸、文字测量、缩略图 | 部分版式/预览功能降级 |
| `pypdf` | 可选 | 无 PyMuPDF 时的文本抽取 | 再回退 `pdftotext` |
| LibreOffice (`soffice`/`libreoffice`) | 推荐 | `.pptx` → PDF 真实渲染 | 无真实预览，`status: partial` |
| `pdftoppm` | 可选 | 无 PyMuPDF 时的 PDF → PNG | 仅产出 PDF，`status: partial` |
| `reportlab` + `matplotlib`/`Pillow` | 仅示例 | `make_demo.py` 生成合成论文/图 | 示例生成跳过；不影响主流程 |
| `fc-list` | 可选 | 字体可用性核对 | 仅依据 PDF 嵌入字体判断替代 |

安装（有网时）：

```bash
python -m pip install python-pptx pymupdf pillow pypdf reportlab matplotlib
```

没有网络时不要现场安装；先跑 `probe`/`prepare`，缺库会在 `work/inputs.json.environment`、`result.json.uncertainty`、`qa.issues` 里显式出现。

## 快速开始

```bash
python /skills/weekly-skill/scripts/paper2ppt.py build --input /input --work /app/work --out /app/output
```

`build` 内部执行 `prepare → claim-first draft → assemble → render → audit`，不需要先手写 plan。自动生成的 plan 在 `/app/work/deck.plan.json`，只有 QA 指向具体问题时才编辑并重跑 `assemble --plan`。

完成后先看：

- `/app/output/result.json`：`status`、`limitations`、`qa.issues`
- `/app/output/qa_report.json`：逐项检查
- `/app/output/preview.pdf` 与 `/app/output/preview/slide-*.png`：真实渲染
- `/app/output/speaker_notes.md`：逐页讲稿
- `/app/output/evidence_map.csv`：页级证据映射

### 输入发现规则

`prepare` 会：

1. 读取 `case.json`、`task.md`（或 `task.txt`/`README.md`），以及输入树里的所有文件；
2. 识别论文：`case.json` 中论文/PDF 字段 → 最大 PDF → 名为 paper/article/manuscript 的文本；
3. 识别模板：`case.json` 中 template/pptx/potx 字段 → 文件名含 template/模板的演示文件 → 幻灯片最少的 `.pptx/.potx`；多个演示文件会在 `work/inputs.json.template_candidates` 列出；
4. 读取约束：`slide_count`/`max_slides`/`min_slides`、`duration_min`、`audience`、`language`，以及 `task.md` 中的 "exactly N slides" / "at most N slides" / 时长 / 听众；
5. 抽取论文并盘点模板，把结果写入 `work/`。

如果自动发现不对（例如输入里同时有模板和一个已有 deck），用 `--template` 显式指定；或在 plan 的 `meta.template` 写路径。

## 输入契约

### 论文

- 首选真实 PDF；也支持名为 paper/article/manuscript 的 `.md`/`.txt`（页码/版式能力降级）。
- 页码范围是**物理 PDF 页码**，从 1 开始。
- 扫描件、加密 PDF、无文本层不会被编造；`extract.json` 会标 `status=failed/partial` 与 `extraction_limitations`。

### 模板

- `.pptx` / `.potx`；真实 master/layout/placeholder 结构。
- 模板自带的示例幻灯片默认清掉；要保留用 `--keep-existing` 或 `meta.keep_template_slides: true`。
- 不修改 `slideMasters` / `slideLayouts` / `theme`。审计逐字节比对输入/输出的这些部件，任何差异都报 `template_parts_modified`。

### 页级 plan

完整字段见 `references/plan-schema.md`，人工核查见 `references/quality-checklist.md`。最小结构：

```json
{
  "meta": {"title": "Paper title", "language": "en", "slide_count": 8},
  "slides": [
    {"kind": "title", "title": "Paper title", "claim": "Take-home claim", "source": "p. 1, title page", "notes": "Opening."},
    {"kind": "result", "title": "Claim-style title", "claim": "Page claim", "bullets": ["Short bullet"], "source": "p. 2, Figure 1", "notes": "Transition."}
  ]
}
```

- `slide.source` 必填；支持 `p. 3, Figure 2`、`pp. 2-3, Sec. 2`、`p. 4, Table 1`、`图 1`/`表 1` 等写法。
- `figure` 支持 `path`、`label`、`caption`、`source`、`type`（`data`/`schematic`）、`provenance`（`this_paper`/`cited`）。
- `table` 支持 `headers`、`rows`、`caption`、`source`；生成原生表格。
- `bullets` 可为字符串或 `{text, level, evidence}` 对象。
- `layout` 用 `work/template.json` 里的真实版式名；省略时按 `kind` 选。
- `meta.slide_count` 必须等于 `slides` 数量；审计也读 `inputs.json.constraints`。

## 输出契约

`result.json` 的固定字段：

| 字段 | 内容 |
|---|---|
| `case_id` | 来自 `case.json`，否则输入目录名/`unspecified` |
| `status` | `complete` / `partial` / `failed` |
| `summary` | 页数、来源数、模板/渲染状态、错误/警告计数 |
| `slides` | 页级结构、主张、版式、来源、图表、备注是否存在 |
| `sources` | 每页来源定位 |
| `template` | 模板路径、SHA-256、是否真实使用、部件哈希、移除的示例页数 |
| `render` | `preview.pdf`、页数、PNG 列表、渲染器、限制 |
| `qa` | 完整审计：模板/占位符/来源/备注/数字/图/渲染/字体 |
| `uncertainty` / `limitations` | 显式限制与不确定项 |
| `changes` | 构建问题、模板清理、兜底等变更记录 |
| `version` | 工具版本、输入/模板/产物 SHA-256、时间 |
| `environment` | Python、库、外部工具探测 |
| `output_contract` | 原样保留输入契约 |
| `outputs` | 所有产物的绝对路径 |

`result.json` 还会把 `output_contract` 中每个字段提升到顶层。常见别名（`pptx_path`、`speaker_notes_path`、`evidence_map_path`、`preview_pdf_path`、`preview_png_paths`、`slide_count`、`template_used`、`status` 等）会被自动映射；映射方式在 `contract_fill`，未识别的字段在 `contract_unresolved`（保留键，值为 `null`，不编造）。

### 输出文件

| 文件 | 说明 |
|---|---|
| `deck.pptx`（或 plan 的 `output_filename`） | 可编辑演示文件，使用模板版式/占位符 |
| `speaker_notes.md` | 逐页讲稿；内容也写入幻灯片的备注页 |
| `evidence_map.csv` / `.md` / `.json` | 页级证据映射 |
| `outline.json` | 规范化后的 plan（含实际 figure/table 数据） |
| `preview.pdf` | LibreOffice 真实导出 |
| `preview/slide-01.png` … | 逐页 PNG 预览 |
| `preview/contact-sheet.png` | 两张以上时的总览图（用于检查节奏/溢出/空页） |
| `build_manifest.json` | 页/占位符/文本框/图片/字体适配/模板部件哈希 |
| `render_report.json` | 渲染器、页数、PNG、限制 |
| `qa_report.json` | 独立审计逐项结果 |
| `change_log.md` | 构建与修改记录 |
| `result.json` | 结构化结果与契约字段 |

## 构建规则

- `build` 默认先生成 claim-first 草稿：标题是从结果句/结论句/图注提取的主张（≤90 字符，去 `Here we investigate…`/`We compared … using…` 开头）；要点 ≤4 条、每条 ≤16 词；讲稿 2–4 句；每页有可见来源。
- 自动选图：claim 与图注/正文词汇重叠 + 图置信度；每页最多 1 图；方法/流程页可用 schematic 并标注；表格页用原生表。自动草稿可直接交付，出现 QA 具体问题时才人工改 plan。
- 标题、正文、副标题、图注优先使用模板占位符；图表为可编辑的原生图片/表格；来源定位为每页可见的小文本。
- 大标题/长正文触发布局容纳时，只下调字号并在 `build_manifest.json.fit_adjustments` 记录；主题字体、颜色、加粗层级不变。
- 图：无裁切、保持长宽比、fit 进目标区域；`schematic` 图在可见图注前加“示意图（非数据）”；`cited` 图标注“引自其他研究”。
- 表：原生表格，按行数/列数/文字长度选字号；可用区域不足时审计报溢出。
- 来源定位：`Source: p. 2, Figure 1`（英文）或 `来源：第 2 页，图 1`（中文），由 `language` 决定前缀。
- 讲稿：页面 `notes` 写入 PowerPoint 备注；审计检查是否过短、是否与页面文字高度重复。

## 审计项

审计读取**真实 `.pptx`** 和**真实渲染出的 PDF**，不依赖构建时的声明：

- 模板部件（`slideMasters`、`slideLayouts`、`theme`）是否逐字节未变
- 版式是否来自模板，标题/正文/图注是否填进占位符
- 占位符里是否存在显式 font-family/color/bold 覆盖（字号适配单独记录）
- 页数是否满足固定/上下限
- 每页是否真的有可见来源；页码/图号/表号能否对上抽取结果
- 每页是否有备注；备注是否过短或高度复述页面
- 标题是否 >90 字符/带省略号/像研究开头；要点是否 >4 条或 >16 词；讲稿是否 2–4 句（editorial 警告）
- 页面数字是否能在论文正文/图注/表格中找到
- 图片是否被裁切、长宽比是否失真、是否越界
- 渲染 PDF 页数/PNG 数是否一致
- 渲染文字是否缺失、是否越出预设文本框、是否越出幻灯片
- 字体是否被替换（已知度量兼容替代另记）
- `schematic`/`cited` 图是否有可见的非数据/来源标签

## 降级行为

| 情况 | 结果 |
|---|---|
| 无模板 | 内置 16:9 兜底版式，`template.fallback=true`，`status=partial`（不冒充模板） |
| 无 PyMuPDF | 文本兜底可用；无图/表裁剪、无版式几何，`extract.status=partial`，`status=partial` |
| 无 LibreOffice | 没有真实 PDF/PNG，`render.status=unavailable`，`status=partial` |
| 缺图文件 | 该页不伪造图；构建记 `missing_figure`，审计报 `figure_missing_from_deck`，`status=partial` |
| 加密/扫描 PDF | 不编造正文；`extract.status=failed` 或 `partial`，`draft` 给失败说明页 |
| 固定页数不匹配 | `slide_count_mismatch`，`status=partial`，不自动用空页补 |
| 文字放不下 | 先降到可读字号下限；仍溢出则 `text_overflow`，需要改 plan |

## 自检

每个脚本都带 `--self-test`，退出码 0 表示通过：

```bash
python scripts/skill_common.py --self-test
python scripts/paper_ingest.py --self-test
python scripts/deck_build.py --self-test
python scripts/render_check.py --self-test
python scripts/paper2ppt.py --self-test
python scripts/academic_draft.py --self-test
python scripts/make_demo.py --self-test
```

各脚本 `--help`：

```bash
python scripts/skill_common.py --help
python scripts/paper_ingest.py --help
python scripts/deck_build.py --help
python scripts/render_check.py --help
python scripts/paper2ppt.py --help
python scripts/academic_draft.py --help
python scripts/make_demo.py --help
```

## 合成示例

```bash
python scripts/make_demo.py --out demo_data
python scripts/paper2ppt.py build --input demo_data/regular --work demo_work --out demo_output
```

`make_demo.py` 生成 3 组合成数据：`regular`（8 页、两张图、一张表、16:9 模板）、`boundary`（12 页、3 张图其中 1 张 schematic、5 列表格、4:3 模板）、`missing`（6 页、中文、无模板、无图表、无显式 limitations 段）。这些都是**合成示例数据**，不是官方固定案例，也不应作为正式案例答案提交。

`examples/sample_plan.json` 是 `regular` 合成案例的人工改写版 8 页 plan，用于说明接口和完整流程；文件内 `"example": true`，不是预制正式答案。

## 已知限制

- 扫描版 PDF 不做 OCR；图片型公式不解析。
- 复杂多列表格可能被 PyMuPDF 拆成多个对象；草稿会跳过碎片表，需要人工按论文抄关键行列。
- 图裁剪基于版面启发式（图形/文字/图注聚类）；极端双栏、跨页图、图注在上方的图需要人工看图复核。
- 字体替代只能检测 PDF 中实际嵌入的字体；不能保证安装缺失字体后与源机器逐像素一致。
- 自动草稿的讲稿是逐页生成的 2–4 句讲解（证据、数字、转场），但真实论文的措辞仍建议人工过一遍；`assemble` 使用 plan 的 `notes`。
- 不生成新的科研图，不改写数据，不做论文精读结论生成。
- 只对给定输入负责；不联网补论文、不调用外部 API。

## 维护

- 版本：P1 v2（工具版本 1.0.0）
- 入口：`paper2ppt.py`
- 变更记录：`change_log.md`（每次构建）
- 建议每次修改后跑全部 `--self-test`，再用 `make_demo.py` 跑 `regular`/`boundary`/`missing` 三组。
