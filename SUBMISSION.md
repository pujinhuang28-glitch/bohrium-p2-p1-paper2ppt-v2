# paper2ppt：论文转学术 PPT

## 好任务

学术组会/答辩前，研究者手里通常是一篇 PDF 加一份单位或会议的 `.pptx` 模板。真实难点不是“生成几张幻灯片”，而是同时守住四件事：

1. 主线是论文自己的问题—方法—证据—限制，而不是摘要和段落的顺序切块；
2. 每一页的主张都能回到论文的页码、图号、表号或章节，数字和单位不被改写；
3. 模板的母版、版式、占位符、主题字体和主题色被真实继承，而不是用默认版式重画；
4. 导出 PDF 后，字体替换、文字溢出、图片裁切能被发现，而不是等讲者到现场才发现。

这四件事决定了一份 PPT 能不能进入真实科研流程。`paper2ppt` 把它们串成一条可复跑的离线流程：给定论文、模板和任务约束，产出可编辑 `.pptx`、逐页讲稿、页级证据映射、真实渲染的 PDF/PNG 和结构化 `result.json`。它不负责论文精读结论生成，也不重新画科研图；它负责把已有论文内容变成**可讲、可核验、可编辑、可套版**的学术汇报。

## 好作品

### 入口与职责

- `SKILL.md`：Agent 入口。开头是触发条件、一条 `build` 命令和三个检查项（`status` / `qa_report` / `limitations`）；逐页检查单和 plan 字段移到 `references/`，全文 6.4 KB / 73 行。
- `scripts/paper2ppt.py`：主 CLI，`build` 一键路径（prepare → claim-first draft → assemble → render → audit）以及 `probe / prepare / draft / assemble / render / audit`。
- `scripts/academic_draft.py`：v2 的 claim-first 自动草稿：标题改写、要点压缩、按 claim/图注重叠选图、方法 schematic、表页、2–4 句讲稿、每页 source。
- `scripts/paper_ingest.py`：输入发现、约束抽取、PDF 文本/章节/图注/图裁剪/表格抽取、模板母版/版式/占位符/主题盘点。
- `scripts/deck_build.py`：套真实模板建 `.pptx`，填占位符，插入无裁切图片、原生表格、来源定位和备注，记录每页文本框与模板部件哈希。
- `scripts/render_check.py`：LibreOffice 导出 PDF，PyMuPDF/pdftoppm 生成 PNG，再读真实 PDF 做审计，写 `qa_report.json` 与 `result.json`。
- `scripts/skill_common.py`：公共工具与可选依赖探测。
- `scripts/make_demo.py`：合成示例数据生成器，仅用于本地验证/示例，不冒充正式案例。
- `references/`：`plan-schema.md`、`quality-checklist.md`、`audit-outputs.md`、`v2-validation.md`。
- `examples/`：最小调用示例、明确标注 `example` 的 8 页 plan，以及本地 no-Skill 基线读数 `baseline_metrics.json`。

### 默认流程（一条 build）

```bash
python /skills/weekly-skill/scripts/paper2ppt.py build --input /input --work /app/work --out /app/output
```

`build` 内自动执行 `prepare → claim-first draft → assemble → render → audit`，直接从 `/input` 得到 `/app/output/deck.pptx` 及讲稿、证据映射、`preview.pdf`/PNG、`qa_report.json`、`result.json`。默认路径**不需要 Agent 先读 plan 再手写**：先跑 build，再读 `result.json` 的 `status`、`qa_report.json` 和 `limitations`。只有 QA 指向具体版式/图/表/页数问题时，才编辑 `/app/work/deck.plan.json` 并重跑 `assemble`（高级路径）。

### v2 默认草稿的质量来源

v1 的主要问题是：默认路径要求 Agent 按 10 点检查单手改 plan；如果评测 Agent 没改，就会交付“论文原句直接当标题、整段当要点”的草稿。v2 把质量前移到自动草稿：

- **标题是主张，不是论文原句**：从结果句/结论句/图注句中提取，去 `Here we investigate…`、`We compared … using…` 等开头；≤90 字符，不用省略号截断；方法/表格页也生成可判定句（如 `The study uses…`、`At 72 h, one background dropped...`）。
- **要点 ≤4 条、每条 ≤16 词**：去引用、去括号统计，保留数字/单位；中英文分别按词/字估算，短句不截断。
- **选图有依据**：按 claim 与图注/正文的词汇重叠、图置信度和结果句匹配；每页最多 1 图；方法/流程页可带 schematic；表格页使用原生表。
- **讲稿 2–4 句、每页 source**：讲稿写“先说什么/指哪个证据/数字怎么解释/如何转场”，不复述标题；`source` 每页可见（标题页也要有）。
- **直接可交付**：默认 build 的 regular 8 页实测 `status=complete`、0 error / 0 warning、8/8 来源、8/8 讲稿、13 条要点全部 ≤16 词；标题最大 82 字符。

### 关键设计

**1. 论文主线与页级证据**

每页 plan 同时有 `title`、`claim`、`bullets[].evidence`、`source`。`source` 必填并写入每页可见的来源行，还进入 `evidence_map.csv/.md/.json`。抽取的图注/表格/章节都带物理 PDF 页码；审计回查页码是否越界、图/表标签是否能在抽取结果中找到。数字还会与论文正文/图注/表格比对，找不到的列在 `qa.checks.numeric`。

**2. 模板真实套用**

构建器只读取模板的 master/layout/theme，从真实 layout 建页，标题/正文/图注优先写入占位符。模板的 `slideMasters`、`slideLayouts`、`theme` XML 部件在构建前后做 SHA-256 比对；任何改动都会报 `template_parts_modified`。模板自带的示例幻灯片默认移除，避免残留占位文字；要保留时必须显式 `--keep-existing`。

**3. 图表与数值纪律**

- 图来自 PDF 裁剪，不重画；保留图号；不裁切、不拉伸，审计检查图片 crop、长宽比和越界。
- `schematic` 图（包括抽取器识别出的 architecture、building block、workflow）可见地标注“示意图（非数据）/ Schematic (not data)”；`cited` 图标注“引自其他研究”。
- 表格用 `headers/rows` 生成原生可编辑表格；抽取器产生的多块碎片不会自动伪装成整表。
- 复杂论文的图内文字/表格单元不会进入正文句子抽取，避免把坐标轴标签当“研究发现”。

**4. 讲稿与备注**

`notes` 写入 PowerPoint 备注页，并生成 `speaker_notes.md`。`SKILL.md` 要求备注写讲解顺序、证据指向、数字解释、被问到的补充与转场；审计检查是否缺失、是否过短、是否与页面文字高度重复。

**5. 真实渲染与回读**

`assemble` 用 LibreOffice 导出 `preview.pdf`，再生成逐页 PNG；审计重新打开 PDF：
- 应有文字是否缺失（`rendered_text_missing`）
- 每个 span 是否越出预设文本框/幻灯片（`text_overflow`）
- 图片是否裁切/变形/越界
- 字体替换（区分已知度量兼容替代）
- 备注、页数、PNG 数、来源可见性

**6. 优雅降级**

- 无模板：内置 16:9 兜底版式，`template.fallback=true`，`status=partial`，不冒充模板。
- 无 PyMuPDF：回退 `pypdf`/`pdftotext`；图/表/版式能力显式标 `partial`，不编造图。
- 无 LibreOffice：`render.status=unavailable`，不伪造 PDF/PNG。
- 缺图：`missing_figure` + `figure_missing_from_deck`，不伪造图。
- PDF 加密/扫描件：不编造正文。
- 缺 `python-pptx`：无法生成可编辑 `.pptx`，`status=failed`。

**7. 可复核的输出**

`deck.pptx`、`speaker_notes.md`、`evidence_map.*`、`preview.pdf`、`preview/slide-*.png`、`build_manifest.json`、`render_report.json`、`qa_report.json`、`change_log.md`、`result.json`。`result.json` 保留 `case_id`、`status`、`slides`、`sources`、`template`、`render`、`qa`、`uncertainty`、`limitations`、`changes`、`version`，并把 `output_contract` 的每个字段提升到顶层。

### 适用条件与边界

适用于：论文 PDF（或论文文本）+ 真实 `.pptx/.potx` 模板 + `task.md/case.json` 的学术汇报，页数/听众/时长/语言可约束；中英文论文；16:9 或 4:3 模板。
不适用于：扫描件 OCR、图片公式识别、重新绘制科研图、论文精读结论生成、要求外部数据库/网页补全的任务。

## 好效果

以下结果都在本机实际运行过（Windows 11、Python 3.11.16、python-pptx 1.0.2、LibreOffice、PyMuPDF、Pillow；**未在 Linux 平台评测容器运行过**）。本地没有做平台受控的 base-Agent 实验；做的是一个可复现的 no-Skill 参考基线（见“与基线对照”和 `examples/baseline_metrics.json`）。这里只报告可复核的本地运行结果，不报告官方分数或自评分数。

### 1. 七个脚本的 `--self-test` 全部退出码 0

| 脚本 | 结果 |
|---|---|
| `skill_common.py --self-test` | 5 passed, 0 failed |
| `paper_ingest.py --self-test` | 5 passed, 0 failed |
| `deck_build.py --self-test` | 3 passed, 0 failed |
| `render_check.py --self-test` | 5 passed, 0 failed |
| `paper2ppt.py --self-test` | 2 passed, 0 failed |
| `make_demo.py --self-test` | 3 passed, 0 failed |
| `academic_draft.py --self-test` | 1 passed, 0 failed |

合计 24 项脚本内自检全部通过。

### 2. 三组自造数据端到端

每组都从 `make_demo.py` 生成论文/图/表/模板/任务，再从空工作目录跑 v2 的一键 `build --input ... --work ... --out ...`（内部是 prepare → claim-first draft → assemble → render → audit）。

| 数据 | 覆盖 | 实测结果 |
|---|---|---|
| 常规 | 3 页英文论文；2 图 1 表；16:9 模板；固定 8 页；10 分钟 | 8 页；`status=complete`；0 error / 0 warning；8/8 页有来源与讲稿；claim 标题；13 条要点全部 ≤16 词；PDF 8 页；PNG 8 张；模板部件哈希一致 |
| 边界 | 12 页；4:3 模板；3 图（含 1 张 schematic）；5 列表格；混合听众；15 分钟 | 12 页；`status=complete`；0 error / 0 warning；12/12 页有来源与讲稿；claim 标题；PDF 12 页；PNG 12 张；schematic 图可见标注；表格为 5 列原生表格 |
| 含缺失/异常 | 6 页中文；无模板；无图/表；无显式 limitations 段；8 分钟 | 6 页；`status=partial`；1 条预期内 error（无模板，使用兜底版式）；6/6 页有来源与讲稿；中文标题/要点通过长度检查；PDF 6 页；PNG 6 张；未编造缺失数据 |

常规案例的图表页码/标签和数字（`12.5%`、`5.1-fold`、`n = 6`、`mean ± s.d.`）都能回到合成论文；边界案例的 `schematic` 图有可见的非数据说明；缺失案例没有伪造模板或数据。

### 3. 人工改写示例与异常图

- `examples/sample_plan.json`（合成常规论文的人工改写 8 页 plan，已按 v2 的 2–4 句/16 词/claim 标题规则更新）：`status=complete`，0 error / 0 warning，PDF/PNG 各 8 页；用于演示短标题、页级主张、图表、讲稿和 `schematic`/`cited` 字段。
- 在常规 plan 中把一张图改成不存在的路径：仍产出 8 页与 8 张 PNG，`status=partial`，精确报出 `Slide 4 has a figure in the plan but no figure shape in the deck` 与 `Slide 4 references a figure file that does not exist`，没有崩溃，也没有伪造图。

### 4. 真实论文稳健性（额外测试，不是官方固定案例）

用公开的 arXiv 论文 *Deep Residual Learning for Image Recognition*（1512.03385，12 页，双栏，7 张图，含矢量架构图与多块表格）跑完整流程，固定 8 页、套用同一份 16:9 模板：

- 抽取：12 页、7 张图、15 个抽取章节（含 Preamble 与 References）；题名/作者能对上 PDF 首页；矢量架构图、曲线图、图注与表格都能抽取。
- v2 一键 `build`：8 页，`status=complete`，0 error / 0 warning，PDF/PNG 各 8 页；结果页标题（如 `The deeper network has higher training error, and thus test error`、`An ensemble of these residual nets achieves 3.57% error on the ImageNet test set`）自动改为 claim 句，方法页选到架构示意图并可见标注。
- 渲染回读确认：无文字缺失、无文字越界、无图片裁切/变形；母版/版式/主题部件未改。
- 说明：该论文没有显式的 Limitations 段，自动草稿的 limitations 页是启发式回退，建议人工复核；这仍是本地真实论文的额外测试，不是官方固定案例，也不代表所有真实论文的自动草稿都无需复核。

### 5. 缺库与降级实测（通过本地 monkeypatch 模拟）

- 把 PyMuPDF 入口替换为不可用（v2 `quality_draft_plan`）：`extract.status=partial`、`backend=pypdf`、8 页 claim-first 计划、0 图、0 条 error、审计 `status=partial`；图/表不再被抽取，限制被如实保留。
- 把 LibreOffice 入口替换为不可用：`render.status=unavailable`，没有生成 `preview.pdf`，`png_count=0`，`limitations` 写明未做真实渲染；没有伪造预览。
- 这两项是本地 monkeypatch，不是平台容器环境；平台实际缺库行为可能受安装差异影响。

### 6. 模板 / 占位符 / 样式核验

在常规、边界、真实论文和人工示例运行中：

- 模板 `slideMasters`、`slideLayouts`、`theme` 部件哈希与输入一致；
- 标题/正文/图注走真实占位符；占位符里没有显式 font-family / color / bold 覆盖；
- 文字放不下时只做字号适配并在 `build_manifest.json.fit_adjustments` 记录，最终渲染无 `text_overflow`；
- 审计的 `placeholder_style_inherited` 与 `template_parts_intact` 为通过信息。

### 7. 仍未覆盖 / 已知限制

- 没有在官方隐藏的 3 个固定案例上运行，也没有官方分数；上述结果全部来自本地合成数据与一篇公开论文。
- 没有在 Linux 评测容器实测字体集合、LibreOffice 版本差异或中文缺字；字体替代只按渲染 PDF 实际嵌入字体判断。
- 扫描版 PDF 不做 OCR；图片型公式不解析；跨页图/图注在上方的图的裁剪需要人工复核。
- 复杂多列表格可能被 PyMuPDF 拆成多块；draft 会跳过碎片表，需要人工按论文抄关键行列。
- 没有验证 Microsoft PowerPoint 桌面版的逐像素外观；本地真实渲染使用 LibreOffice，`.pptx` 用 python-pptx 打开/生成并可在其中逐页编辑。
- 没有做平台受控的 base-Agent 对照，也没有做人工排版耗时统计；本地只做了一个可复现的 no-Skill 参考基线（见下节），用于对比产物完整度，不等同于平台评测。

## 与评分维度的对应

### 实际效果

- `regular`（8 页、2 图 1 表、16:9）：一键 `build` 实测 `status=complete`、0 error / 0 warning；来源 8/8、讲稿 8/8；PDF 8 页、PNG 8 张；模板/版式/主题部件哈希一致。见 `references/v2-validation.md` 第 1 节。
- `boundary`（12 页、4:3、3 图含 1 张 schematic、5 列表格）：`status=complete`、0 error / 0 warning；来源 12/12、讲稿 12/12；schematic 可见标注；表为 5 列原生表。见同文件第 1 节。
- `missing`（6 页中文、无模板、无图/表）：`status=partial`，1 条预期内 `template_fallback` error；来源/讲稿仍 6/6，未编造模板、图或表。见同文件第 1 节。

### 使用增益

- **默认路径从 4 步变 1 步**：v1 需要 `prepare → draft → 手改 plan → assemble`；v2 默认一条 `build --input /input --work /app/work --out /app/output`，`SKILL.md` 从 15.1 KB / 188 行压到 6.4 KB / 73 行，默认 CLI 不需要手写 plan。见 `SKILL.md` 与 `scripts/paper2ppt.py`。
- **来源与讲稿从无到有**：同一 regular 论文/模板下，no-Skill 基线来源 0/8、讲稿 0/8；Skill 为 8/8、8/8。见 `examples/baseline_metrics.json`。
- **短要点与图表**：基线 22 条要点中 5 条 >16 词、最长 23 词；Skill 13 条全部 ≤16 词、最长 16 词；基线 0 图 0 表，Skill 2 图 + 1 表。见同 JSON。

### 创新增益

- **claim-first 自动草稿**：不是把论文原句直接当标题；v2 从结果句/结论句/图注中提取并去掉 `Here we investigate…`/`We compared…` 开头，标题≤90 字符；方法/表格页也生成可判定句。见 `scripts/academic_draft.py` 与 `references/quality-checklist.md`。
- **按证据选图/表**：用 claim 与图注/正文词汇重叠 + 图置信度选图，每页最多 1 图；方法/流程页可带 schematic；表格页原生表格。见 `scripts/academic_draft.py` 中 `_score_figures`/`_score_tables`/`_pick_schematic`。
- **审计从“能生成”推进到“能核验”**：模板部件 SHA-256、占位符、来源、数字、图裁切/变形、渲染回读、讲稿句数/重复、标题/要点词数，都会进入 `qa_report.json`。见 `scripts/render_check.py` 与 `references/audit-outputs.md`。

### 可靠体验

- **24 项脚本内自检全部通过**：7 个脚本的 `--self-test` 退出码 0（5+5+3+5+2+3+1）。见 `references/v2-validation.md` 与 `README.md` 自检节。
- **异常不编造**：`missing` 无模板时用兜底版式并报 `template_fallback`；缺 PyMuPDF 时 `extract.status=partial`、8 页文本型计划、0 图、0 error；缺 LibreOffice 时 `render.status=unavailable` 且不产出假 PDF。见 `references/v2-validation.md` 的“降级探测”。
- **可交付的可视检查**：三组 `preview/contact-sheet.png` 都实际看过；无标题/要点/图/表溢出、无空页、无图裁切；`spatial` 三组均无 `text_overflow`。见 `references/v2-validation.md`。

### 生态贡献

- **离线、文本型提交**：只依赖 Python 标准库与探测到的可选库；不联网、不调外部 API；不依赖作者本机绝对路径。见 `README.md` 依赖节与 `SKILL.md`。
- **可复用的接口**：`plan-schema.md`、`quality-checklist.md`、`audit-outputs.md`、`examples/` 与 `baseline_metrics.json` 都在提交内；CLI `--help`、`--self-test`、`--template`、`--keep-existing` 可用。见 `README.md` 目录。
- **降级路径可见**：无模板/无 PyMuPDF/无 LibreOffice/缺图/缺表/缺 `python-pptx` 都有明确的 `status`、`limitations` 或 `issues`，不把“没做”说成“已做”。见 `references/audit-outputs.md` 与 `references/v2-validation.md`。

## 与基线对照

基线不是平台受控的 base-Agent；它是本地可复现的 **no-Skill 参考实现**：同一篇 regular 论文、同一份 16:9 模板，直接用 python-pptx 拼 8 页，text-only，章节标签标题，整句摘录，无图/表、无来源、无讲稿、无字号适配。Skill 侧是同题的一键 `build`。基线的生成脚本是 `examples/baseline_no_skill.py`，读数在 `examples/baseline_metrics.json`，实验记录在 `references/v2-validation.md`。

| 指标 | no-Skill 参考 | Skill `build` |
|---|---:|---:|
| 页数 | 8 | 8 |
| 来源覆盖 | 0/8 = 0% | 8/8 = 100% |
| 讲稿覆盖 | 0/8 = 0% | 8/8 = 100% |
| 数字一致率 | 21/21 = 100% | 50/50 = 100% |
| 数字-来源可定位率 | 0% | 100% |
| 溢出（`text_overflow`） | 0 页 / 0 处 | 0 页 / 0 处 |
| 图 / 表页 | 0 / 0 | 2 / 1 |
| >16 词要点 | 5/22（最长 23 词） | 0/13（最长 16 词） |
| 构建耗时 | 0.014 秒（纯生成）；含同一渲染器总耗时中位数 2.747 秒 | 4.171 秒（一键，含抽取/草稿/套版/渲染/审计） |

读法：

- **页数**相同，都是 8；**数字一致率**相同，都是 100%，因为基线直接抄整句没有编造数字。
- **来源、讲稿、数字-来源可定位率**是主要增益：0% → 100%；基线没有来源行，所以数字无法定位到页。
- **溢出**同为 0，不作为增益宣称；基线用整句也放得进模板正文框。
- **耗时**基线更快（0.014 秒生成；含渲染 2.747 秒），Skill 4.171 秒，但 Skill 的 4 秒包含抽取、claim 草稿、图/表、来源/讲稿和审计；基线没有这些产出。
- 基线的章节标签标题与 Skill 的 claim 标题形成对照；例如 Skill 的结果页是 `The reporter signal increased by 12.5% at 10 µM compared with vehicle`，基线对应页标题是 `Results: dose response`。

以上没有官方分数，也没有受控的 base-Agent 数据；所有数字来自本机同一轮的实测。
