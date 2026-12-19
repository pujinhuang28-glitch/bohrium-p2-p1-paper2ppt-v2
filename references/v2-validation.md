# v2 本地验证记录

日期：2026-12-19。环境：Windows 11；Python 3.11.16；python-pptx 1.0.2；PyMuPDF；Pillow；LibreOffice。未在这台机器以外运行，未接触官方隐藏的 3 个固定案例。

## 一键 build 实测

三组 `selftest_data` 都用同一条命令（只改 `--input/--work/--out`）：

```bash
python submission/scripts/paper2ppt.py build --input selftest_data/<case> --work runs/v2_<case>/work --out runs/v2_<case>/out
```

| 数据 | 页数 | 状态 | errors / warnings | 来源 | 讲稿 | 图/表页 | 渲染 |
|---|---:|---|---:|---:|---:|---:|---|
| regular：英文 3 页；2 图 1 表；16:9；固定 8 页 | 8 | complete | 0 / 0 | 8/8 | 8/8 | 2 图 + 1 表 | PDF 8 / PNG 8 |
| boundary：12 页；4:3；3 图（1 schematic）；5 列表格 | 12 | complete | 0 / 0 | 12/12 | 12/12 | 2 图 + 1 表；schematic 有可见标注 | PDF 12 / PNG 12 |
| missing：中文 6 页；无模板、无图/表 | 6 | partial | 1 / 0（预期：无模板，使用兜底版式） | 6/6 | 6/6 | 0 | PDF 6 / PNG 6 |

三组的 `preview/contact-sheet.png` 都实际看过；未发现标题/要点/图/表溢出、空页、图被裁、表被拉伸。常规/边界最终标题为 claim 句，例如：

- `The reporter signal increased by 12.5% at 10 µM compared with vehicle`
- `The effect replicated in two of three cell backgrounds`
- `The signal was higher than vehicle in every tested dose above 0 µM`（表页）
- `The 12.5% increase at 10 µM and the 5.1-fold signal at 20 µM are reproducible`

missing 的中文标题、要点也按中文字符/词规则通过长度检查，例如 `受控报告基因实验覆盖四个剂量`、`在 10 µM 处理下，报告信号相比载体对照升高 12.5%。`

## 额外观测

- 真实 arXiv 论文 *Deep Residual Learning for Image Recognition*（1512.03385，12 页、7 图）套同一模板、固定 8 页：一键 build 得到 8 页，`status=complete`，0 error / 0 warning。自动草稿的 limitations 段为启发式回退（该论文无显式 Limitations 节），建议人工复核；这不影响“流程/模板/审计可跑通”的结论。
- regular 一键 build 用时 3 次：4.739 / 4.025 / 4.171 秒；中位数 4.171 秒（包含抽取、草稿、套版、渲染、审计）。
- 构建产物 `qa_report.json` 的 `spatial` 三组均无 `text_overflow`；`editorial` 的标题长度/要点词数/讲稿句数警告均为 0。

## 自检

7 个脚本的 `--self-test` 均退出码 0，共 24 项：`skill_common` 5、`paper_ingest` 5、`deck_build` 3、`render_check` 5、`paper2ppt` 2、`make_demo` 3、`academic_draft` 1。

## 降级探测（本地 monkeypatch）

- 禁用 PyMuPDF（`paper_ingest._fitz = lambda: None`）后跑 v2 `quality_draft_plan`：`extract.status=partial`、`backend=pypdf`、8 页 claim-first 计划、0 图、0 error、审计 `status=partial`；图/表不再被抽取，限制被保留。
- 禁用 LibreOffice（`render_check._soffice = lambda: None`）：`render.status=unavailable`，没有 `preview.pdf`，`png_count=0`，`limitations` 写明未做真实渲染；没有伪造预览。
- 这两项是本地模拟，不是平台容器环境。

## 本地 no-Skill 基线

同一篇 regular 论文 + 同一份 16:9 模板。基线是**本地可复现参考**：直接 python-pptx 拼 8 页，标题为章节标签，正文为整句摘录，无图/表、无来源、无讲稿、无字号适配；不是平台的受控 base-Agent 实验。Skill 侧是一键 build。详细数值见 `examples/baseline_metrics.json`。

| 指标 | no-Skill 参考 | Skill build |
|---|---:|---:|
| 页数 | 8 | 8 |
| 来源覆盖 | 0/8 | 8/8 |
| 讲稿覆盖 | 0/8 | 8/8 |
| 图/表页 | 0 / 0 | 2 / 1 |
| 数字一致率 | 21/21 = 100% | 50/50 = 100% |
| 数字-来源可定位率 | 0% | 100% |
| 溢出（`text_overflow`） | 0 页 / 0 处 | 0 页 / 0 处 |
| >16 词的要点 | 5/22（最长 23 词） | 0/13（最长 16 词） |
| 构建耗时 | 0.014 秒（生成）；含渲染中位数 2.747 秒 | 4.171 秒（一键，含抽取/渲染/审计） |

读数说明：数字一致率两边持平；基线没有来源，所以“数字-来源可定位率”为 0。溢出也是 0:0，不作为增益宣称。基线快于 Skill，但基线不产出页级来源、讲稿、图/表、claim 标题和审计。
