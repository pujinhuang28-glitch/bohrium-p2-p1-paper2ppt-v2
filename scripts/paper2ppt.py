#!/usr/bin/env python3
"""paper2ppt command line entry point.

Default path
------------
    python paper2ppt.py prepare --input /input --work /app/work
    python paper2ppt.py draft --work /app/work
    # edit /app/work/deck.plan.json
    python paper2ppt.py assemble --plan /app/work/deck.plan.json --work /app/work --out /app/output

The command always works offline.  Optional PDF/PPTX/rendering libraries are
probed and reported; no external API or network call is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from skill_common import (
    TOOL_NAME,
    VERSION,
    clip_text,
    ensure_dir,
    first_sentence,
    is_cjk,
    load_json,
    norm_match,
    norm_space,
    now_iso,
    relpath,
    save_json,
    split_sentences,
    write_text,
)

try:
    from paper_ingest import prepare, extract_constraints  # type: ignore
    from deck_build import build_deck  # type: ignore
    from render_check import render_deck, audit_deck  # type: ignore
    from academic_draft import draft_plan as quality_draft_plan  # type: ignore
    HAS_DEPS = True
except Exception as exc:  # pragma: no cover
    HAS_DEPS = False
    IMPORT_ERROR = exc


# ---------------------------------------------------------------------------
# draft plan helpers
# ---------------------------------------------------------------------------

def _entity_regex(label, kind="figure"):
    s = norm_space(label)
    m = re.search(r"([A-Z]?\d+[a-z]?)\s*$", s)
    num = re.escape(m.group(1)) if m else re.escape(s)
    if s.startswith("图"):
        return r"图\s*" + num
    if s.startswith("表"):
        return r"表\s*" + num
    if kind == "table":
        return r"(?:Table|Tab\.?)\s*" + num + r"(?!\d)"
    return r"(?:Figure|Fig\.?)\s*" + num + r"(?!\d)"


def _records(extract):
    out = []
    caption_corpus = " ".join(norm_match(c.get("caption", "")) for c in (extract or {}).get("captions", []))
    for sec in (extract or {}).get("sections", []):
        title = sec.get("title", "")
        if title.strip().lower() == "preamble":
            continue
        if re.search(r"references|bibliography|acknowledg|参考文献|致谢", title, re.I):
            continue
        for seg in sec.get("segments", []):
            for sent in split_sentences(seg.get("text", "")):
                s = norm_space(sent)
                if len(s) < (12 if is_cjk(s) else 24):
                    continue
                ns = norm_match(s)
                # caption fragments are evidence for figure/table pages, not
                # standalone result claims; including them creates weak pages.
                if re.match(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?|Table|图|表)\b", s, re.I):
                    continue
                if ns and ns in caption_corpus:
                    continue
                letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", s))
                if letters < 8 or letters < 0.22 * len(s):
                    continue
                words = s.split()
                if len(words) >= 5:
                    numericish = sum(1 for w in words if re.search(r"\d", w) or w.lower().endswith("-layer") or w.lower() in ("layer", "layers", "output", "size", "input")) / float(len(words))
                    if numericish > 0.35:
                        continue
                out.append({"text": s, "page": int(seg.get("page", 1)), "section": title})
    return out


def _sentence_records_from_abstract(extract):
    abs_text = extract.get("abstract", "")
    pieces = split_sentences(abs_text)
    return [{"text": norm_space(s), "page": 1, "section": "Abstract"} for s in pieces if len(norm_space(s)) >= (12 if is_cjk(s) else 24)]


def _filter_records(records, include=(), exclude=(), keywords=None):
    inc = [x.lower() for x in include]
    exc = [x.lower() for x in exclude]
    out = []
    for r in records:
        sec = r["section"].lower()
        if inc and not any(x in sec for x in inc):
            continue
        if any(x in sec for x in exc):
            continue
        if keywords:
            score = sum(1 for k in keywords if k.lower() in r["text"].lower())
            if score == 0:
                continue
            out.append((score, r))
        else:
            out.append((0, r))
    if keywords:
        out.sort(key=lambda x: -x[0])
        return [r for _, r in out]
    return [r for _, r in out]


def _dedupe_records(records):
    seen = set()
    out = []
    for r in records:
        k = norm_space(r["text"]).lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def _short(text, limit=210):
    s = norm_space(text)
    if len(s) <= limit:
        return s
    # prefer a clause boundary without changing any numbers
    for sep in ("; ", " — ", " – ", ": "):
        idx = s.find(sep, 40, limit)
        if idx > 0:
            return s[:idx].rstrip(" ,;:.") + "..."
    return clip_text(s, limit)


def _locator(records, lang="en", label=None):
    pages = []
    for r in records:
        try:
            p = int(r.get("page", 0))
        except Exception:
            continue
        if p > 0 and p not in pages:
            pages.append(p)
    pages.sort()
    page_part = ""
    if pages:
        if len(pages) == 1:
            page_part = "第 %d 页" % pages[0] if lang == "zh" else "p. %d" % pages[0]
        elif pages == list(range(pages[0], pages[-1] + 1)) and len(pages) <= 3:
            page_part = ("第 %d-%d 页" % (pages[0], pages[-1])) if lang == "zh" else ("pp. %d-%d" % (pages[0], pages[-1]))
        elif lang == "zh":
            page_part = "、".join("第 %d 页" % p for p in pages)
        else:
            page_part = ", ".join("p. %d" % p for p in pages)
    if label:
        return (page_part + "，" if lang == "zh" else page_part + ", ") + label
    return page_part or ("第 1 页" if lang == "zh" else "p. 1")


def _notes_base(kind, lang, source, next_title=None, fig_label=None, limitation=False):
    if lang == "zh":
        if kind == "title":
            return "开场先给出论文要回答的问题，再说明为什么值得听。标题页只作定位，不要逐字念题目。\n\n证据定位：%s" % source
        if kind == "question":
            return "先指出已有研究的缺口，再落到本研究的问题；让听众能用一句话复述这个问题。\n\n证据定位：%s\n\n转场：作者用什么办法来回答它？" % source
        if kind == "method":
            return "把方法讲成一组关键选择：比较对象、控制条件和评价指标，不要逐条念试剂或参数。\n\n证据定位：%s" % source
        if kind == "result":
            note = "先让听众看图，再指向坐标轴、比较对象和效应大小；不要照读图注。"
            if limitation:
                note += "如果被问到，先说明这张图能支持到哪一步。"
            return note + ("\n\n证据定位：%s" % source) + ("\n\n转场：下一页看证据的边界。" if next_title else "")
        if kind == "limitation":
            return "在给结论之前先划清边界：哪些结论有数据支持，哪些只是作者的解释或未来工作。\n\n证据定位：%s\n\n转场：回到开场的问题。" % source
        if kind == "conclusion":
            return "用一句话回答开场的问题，并把它落回证据；不要在这一页引入新的数字或新主张。\n\n证据定位：%s" % source
        return "说明本页主张与证据的关系，并给下一页留一个明确的转场。\n\n证据定位：%s" % source
    if kind == "title":
        return "Open with the question the paper answers, not with a recital of the title. Say why the result matters.\n\nEvidence: %s" % source
    if kind == "question":
        return "State the gap first, then the question. Keep it to one sentence the audience can repeat.\n\nEvidence: %s\n\nTransition: what did the authors do to answer it?" % source
    if kind == "method":
        return "Explain the approach as a sequence of choices: comparison, control, and endpoint. Do not read the reagent list.\n\nEvidence: %s" % source
    if kind == "result":
        note = "Let the audience look at the figure before speaking. Point to the axis, the comparison, and the size of the effect; do not read the caption aloud."
        if limitation:
            note += " If asked, state what this panel can and cannot support."
        return note + ("\n\nEvidence: %s" % source) + ("\n\nTransition: the next page marks the boundary of the claim." if next_title else "")
    if kind == "limitation":
        return "Mark the boundary before stating the conclusion: which claims are supported, which are interpretation, and what remains open.\n\nEvidence: %s\n\nTransition: return to the opening question." % source
    if kind == "conclusion":
        return "Answer the opening question in one sentence and tie it back to the evidence. Do not introduce a new number here.\n\nEvidence: %s" % source
    return "Explain how this page's claim follows from the evidence, then give one clear bridge to the next page.\n\nEvidence: %s" % source


def _best(records, keywords, max_n=1, exclude=()):
    scored = []
    for r in records:
        text = r["text"].lower()
        score = sum(2 for k in keywords if k.lower() in text)
        if r["page"] and r.get("section", "").lower() in ("abstract", "introduction", "background"):
            score += 0.2
        scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    out = []
    for score, r in scored:
        if score <= 0:
            continue
        if norm_space(r["text"]).lower() in exclude:
            continue
        out.append(r)
        if len(out) >= max_n:
            break
    return out


def _result_slides(extract, template_info, lang, needed, used, work):
    results = []
    figures = [f for f in (extract.get("figures") or []) if f.get("path")]
    unique_figures = []
    seen_labels = set()
    for f in figures:
        key = norm_space(f.get("label", "")).lower()
        if key and key in seen_labels:
            continue
        seen_labels.add(key)
        unique_figures.append(f)
    figures = unique_figures
    # Only use tables that were extracted as one complete object.  Complex
    # multi-column tables are sometimes returned as several fragments with the
    # same caption label; drafting a fragment as the whole table would be wrong.
    table_all = [t for t in (extract.get("tables") or []) if t.get("headers") and t.get("rows")]
    table_counts = {}
    for t in table_all:
        label = t.get("label") or ""
        table_counts[label] = table_counts.get(label, 0) + 1
    tables = [t for t in table_all
              if t.get("confidence") == "high"
              and table_counts.get(t.get("label") or "", 0) == 1
              and len(t.get("rows", [])) >= 2
              and all(len(str(c)) <= 160 for row in (t.get("rows") or []) for c in row)
              and (t.get("caption_distance_pt") is None or t.get("caption_distance_pt") <= 80)]
    # route clear schematics to a method-like slide but preserve an explicit non-data flag
    cands = []
    # Data figures first, then compact tables, then schematic/architecture
    # figures.  A schematic is still explicitly labelled if the slide budget
    # needs it, but it is never allowed to masquerade as a result figure.
    data_figs = [f for f in figures if not f.get("schematic")]
    schematic_figs = [f for f in figures if f.get("schematic")]
    for f in data_figs:
        if f.get("confidence") == "low" and len(figures) > 2:
            continue
        cands.append(("figure", f, int(f.get("page", 1))))
    for t in tables:
        if len(t.get("rows", [])) > 8 or len(t.get("headers", [])) > 6:
            continue
        cands.append(("table", t, int(t.get("page", 1))))
    for f in schematic_figs:
        if f.get("confidence") == "low" and len(figures) > 3:
            continue
        cands.append(("figure", f, int(f.get("page", 1))))
    result_records = _filter_records(_records(extract), include=("result", "finding", "experiment", "结果"), exclude=("reference",))
    if not result_records:
        result_records = _records(extract)
    result_records = _dedupe_records(result_records)

    def add_figure(f):
        label = f.get("label") or ""
        caption = norm_space(f.get("caption") or label)
        rest = re.sub(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?)\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*", "", caption, flags=re.I)
        title_text = _short(first_sentence(rest or caption, 86), 86)
        claim_text = _short(caption, 220)
        keyword = _entity_regex(label, "figure") if label else ""
        title_record = None
        if keyword and not f.get("schematic"):
            for r in result_records:
                if re.search(keyword, r["text"], re.I) and norm_space(r["text"]).lower() not in used:
                    title_record = r
                    break
        if title_record is not None:
            title_text = _short(title_record["text"], 86)
            claim_text = _short(title_record["text"], 220)
            used.add(norm_space(title_record["text"]).lower())
        elif f.get("schematic") and not re.search(r"schematic|示意|workflow", title_text, re.I):
            title_text = ("示意图（非数据）：" if lang == "zh" else "Schematic (not data): ") + title_text
        bullets = []
        if keyword:
            for r in result_records:
                if r is title_record:
                    continue
                if re.search(keyword, r["text"], re.I) and norm_space(r["text"]).lower() not in used:
                    bullets.append(r)
                    if len(bullets) >= 2:
                        break
        # Do not fill the page with arbitrary same-page sentences.  If no
        # result sentence names this figure, the labelled figure plus caption
        # is a complete, honest page on its own.
        for b in bullets:
            used.add(norm_space(b["text"]).lower())
        source = _locator([{"page": f.get("page", 1)}], lang, label)
        slide = {
            "id": "r%d" % (len(results) + 1),
            "kind": "result",
            "title": title_text,
            "claim": claim_text,
            "bullets": [{"text": _short(b["text"], 210), "evidence": "p. %d" % b["page"]} for b in bullets[:2]],
            "figure": {
                "path": relpath(f["path"], work),
                "label": label,
                "caption": _short(caption, 220),
                "source": source,
                "type": "schematic" if f.get("schematic") else "data",
                "provenance": f.get("provenance_hint") or "this_paper",
            },
            "source": source,
            "notes": _notes_base("result", lang, source, limitation=bool(f.get("schematic"))),
        }
        if not bullets:
            slide["bullets"] = []
        return slide

    def add_table(t):
        label = t.get("label") or ""
        caption = norm_space(t.get("caption") or label)
        rest = re.sub(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?Table\s*[A-Z]?\d+[a-z]?\s*[.:|｜—–-]?\s*", "", caption, flags=re.I)
        source = _locator([{"page": t.get("page", 1)}], lang, label)
        title_text = _short(first_sentence(rest or caption, 86), 86)
        claim_text = _short(caption, 220)
        return {
            "id": "r%d" % (len(results) + 1),
            "kind": "table",
            "title": title_text,
            "claim": claim_text,
            "bullets": [],
            "table": {
                "label": label,
                "caption": _short(caption, 220),
                "source": source,
                "headers": t.get("headers", []),
                "rows": t.get("rows", []),
            },
            "source": source,
            "notes": _notes_base("result", lang, source),
        }

    used_figs = set()
    for typ, obj, page in cands:
        if len(results) >= needed:
            break
        if typ == "figure":
            results.append(add_figure(obj))
            used_figs.add(obj.get("label"))
        elif typ == "table":
            results.append(add_table(obj))
    # add text-only result slides from remaining result sentences.
    # One sentence per page keeps the page count predictable; the drafting agent
    # can merge or add supporting sentences after reading the paper.
    for r in result_records:
        if len(results) >= needed:
            break
        key = norm_space(r["text"]).lower()
        if key in used:
            continue
        used.add(key)
        source = _locator([r], lang)
        results.append({
            "id": "r%d" % (len(results) + 1),
            "kind": "result",
            "title": _short(r["text"], 86),
            "claim": _short(r["text"], 220),
            "bullets": [],
            "source": source,
            "notes": _notes_base("result", lang, source),
        })
    return results[:needed]


def _conclusion_slide(records, abstract_records, lang, include_limitations=False, limitation_records=None, layout=None):
    recs = _filter_records(records, include=("conclusion", "结论", "总结"))
    if not recs:
        recs = _filter_records(records, include=("discussion", "summary", "讨论", "小结"))
    if not recs:
        # Papers without a Conclusion section usually close the abstract with
        # their take-home sentence; prefer that over the opening paragraph.
        recs = _dedupe_records((abstract_records or [])[-1:] + (records[-2:] if records else []))
    if not recs:
        recs = limitation_records or []
    if not recs:
        source = "p. 1"
        return {
            "id": "c1", "kind": "conclusion", "layout": layout, "title": "Take-home message",
            "claim": "The extracted text did not yield a separate conclusion sentence; verify the Discussion before presenting.",
            "bullets": [{"text": "Read the Discussion section to confirm the authors' final claim.", "evidence": "not extracted"}],
            "source": source,
            "notes": _notes_base("conclusion", lang, source),
        }
    first = recs[0]
    bullets = []
    for r in recs[1:3]:
        if norm_space(r["text"]).lower() != norm_space(first["text"]).lower():
            bullets.append({"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]})
    if include_limitations and limitation_records:
        for r in limitation_records[:2]:
            bullets.append({"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]})
    source_records = [first] + recs[1:2] + ((limitation_records or [])[:2] if include_limitations else [])
    source = _locator(source_records, lang)
    slide = {
        "id": "c1",
        "kind": "conclusion",
        "layout": layout,
        "title": _short(first["text"], 86),
        "claim": _short(first["text"], 220),
        "bullets": bullets,
        "source": source,
        "notes": _notes_base("conclusion", lang, source),
    }
    if include_limitations:
        slide["kind"] = "conclusion"
    return slide


def _failed_plan(extract, prepared, constraints, lang, target):
    title = "Source paper could not be extracted"
    limitation = "; ".join((extract or {}).get("extraction_limitations") or ["No extractable paper text was available."])
    slides = [
        {
            "id": "s1",
            "kind": "title",
            "title": title,
            "subtitle": "No readable paper content",
            "claim": "The paper source could not be read, so no scientific claim is made here.",
            "source": "not available",
            "notes": "Report the extraction failure and ask for a text-layer PDF or a readable copy. Do not invent paper content.",
        }
    ]
    return {
        "schema": "paper2ppt-plan/1.0",
        "meta": {
            "title": title,
            "subtitle": "No readable paper content",
            "audience": (constraints or {}).get("audience") or "",
            "duration_min": (constraints or {}).get("duration_min"),
            "language": lang,
            "slide_count": len(slides),
            "case_id": (prepared or {}).get("case_id") or "unspecified",
            "template": (prepared.get("template") or {}).get("path") or "",
            "paper": (prepared.get("paper") or {}).get("path") or "",
            "uncertainty": [limitation],
            "limitations": [limitation],
        },
        "slides": slides,
    }


def draft_plan(work, slide_count_override=None):
    work = Path(work)
    prepared = load_json(work / "prepared.json", {}) or {}
    extract = load_json(work / "extract.json", {}) or {}
    template_info = load_json(work / "template.json", {}) or {}
    inputs = load_json(work / "inputs.json", {}) or {}
    constraints = (prepared.get("constraints") or inputs.get("constraints") or {})
    lang = extract.get("language") or "en"
    if lang not in ("zh", "en"):
        lang = "zh" if is_cjk(extract.get("title", "") + " " + extract.get("abstract", "")) else "en"
    if slide_count_override is not None:
        target = int(slide_count_override)
    else:
        target = constraints.get("slide_count")
        if target is None:
            mx = constraints.get("max_slides")
            if mx is not None:
                target = min(int(mx), 10)
            elif constraints.get("target_slides") is not None:
                target = int(constraints.get("target_slides"))
            else:
                target = 8
    target = max(1, min(int(target), 24))
    if extract.get("status") == "failed" or not (extract.get("sections") or extract.get("abstract") or extract.get("title")):
        return _failed_plan(extract, prepared, constraints, lang, target)
    all_records = _dedupe_records(_records(extract))
    abstract_records = _dedupe_records(_sentence_records_from_abstract(extract))
    if not all_records:
        all_records = abstract_records
    if not all_records:
        return _failed_plan(extract, prepared, constraints, lang, target)
    intro_records = _filter_records(all_records, include=("introduction", "background", "related work", "引言", "前言", "研究背景"))
    methods_records = _filter_records(all_records, include=("method", "methodology", "experimental", "materials", "方法", "材料", "learning", "architecture", "implementation", "network", "model", "framework", "design", "setup", "training", "protocol", "assay"))
    result_records = _filter_records(all_records, include=("result", "finding", "experiment", "结果"))
    lim_records = _filter_records(all_records, include=("limitation", "局限", "不足"))
    conc_records = _filter_records(all_records, include=("conclusion", "discussion", "结论", "总结", "讨论"))
    if not lim_records:
        lim_records = [r for r in all_records if re.search(r"limitation|limitations|future work|caveat|remains? unclear|cannot|did not|small sample|仅|局限|不足", r["text"], re.I)]
    if not conc_records:
        conc_records = _dedupe_records((abstract_records or [])[-2:] + (all_records[-2:] if all_records else []))
    if not methods_records:
        methods_records = [r for r in all_records if re.search(r"we (use|used|develop|developed|measure|measured|train|trained|perform|performed)|method|approach|protocol|dataset|sample", r["text"], re.I)]
    if not intro_records:
        intro_records = abstract_records or all_records[:4]
    used = set()
    slides = []
    title = extract.get("title") or "Academic presentation"
    subtitle_bits = []
    if extract.get("authors"):
        subtitle_bits.append(extract["authors"])
    if extract.get("doi"):
        subtitle_bits.append("DOI: " + extract["doi"])
    subtitle = " | ".join(subtitle_bits) if subtitle_bits else ("论文汇报" if lang == "zh" else "Paper presentation")
    rec_layout = (template_info.get("recommended") or {}) if isinstance(template_info.get("recommended"), dict) else {}
    title_layout = rec_layout.get("title")
    content_layout = rec_layout.get("content")
    two_layout = rec_layout.get("two_content") or content_layout
    # Keep a top title for scientific result slides; a "picture with caption"
    # layout often places the title at the bottom and is meant for photographs.
    fig_layout = content_layout

    slides.append({
        "id": "s1",
        "kind": "title",
        "layout": title_layout,
        "title": title,
        "subtitle": subtitle,
        "claim": title,
        "bullets": [],
        "source": "第 1 页，标题页" if lang == "zh" else "p. 1, title page",
        "notes": _notes_base("title", lang, "p. 1, title page"),
    })

    # question / gap
    if target >= 3:
        gap_keywords = ["question", "aim", "objective", "here we", "this study", "investigate", "examine", "remains", "unclear", "challenge", "gap", "we asked", "we test"]
        q_recs = _best(intro_records + abstract_records, gap_keywords, max_n=3)
        if not q_recs:
            q_recs = (abstract_records or intro_records or all_records)[:2]
        q_recs = q_recs[:3]
        q_source = _locator(q_recs, lang)
        slides.append({
            "id": "s2",
            "kind": "question",
            "layout": content_layout,
            "title": _short(q_recs[0]["text"], 84) if q_recs else ("研究问题" if lang == "zh" else "Research question"),
            "claim": _short(q_recs[0]["text"], 220) if q_recs else ("研究问题" if lang == "zh" else "Research question"),
            "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]} for r in q_recs[1:3]],
            "source": q_source,
            "notes": _notes_base("question", lang, q_source),
        })
        for r in q_recs:
            used.add(norm_space(r["text"]).lower())

    # methods
    if target >= 5:
        m_recs = _best(methods_records, ["we ", "method", "approach", "model", "sample", "assay", "protocol", "measure", "analysis", "design", "train", "test", "compare", "control"], max_n=4)
        if not m_recs:
            m_recs = (methods_records or abstract_records or all_records)[:3]
        m_recs = m_recs[:4]
        m_source = _locator(m_recs, lang)
        slides.append({
            "id": "s3",
            "kind": "method",
            "layout": content_layout,
            "title": _short(m_recs[0]["text"], 84) if m_recs else ("方法" if lang == "zh" else "Approach"),
            "claim": _short(m_recs[0]["text"], 220) if m_recs else ("方法" if lang == "zh" else "Approach"),
            "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]} for r in m_recs[1:4]],
            "source": m_source,
            "notes": _notes_base("method", lang, m_source),
        })
        for r in m_recs:
            used.add(norm_space(r["text"]).lower())

    # results count
    if target >= 6:
        results_needed = max(0, target - 5)
    elif target == 5:
        results_needed = 1
    elif target == 4:
        results_needed = 1
    else:
        results_needed = 0
    results = _result_slides(extract, template_info, lang, results_needed, used, work) if results_needed else []
    for s in results:
        if s.get("figure") and s.get("bullets"):
            s["layout"] = two_layout
        elif s.get("figure"):
            s["layout"] = fig_layout
        else:
            s["layout"] = content_layout
    slides.extend(results)

    # limitations and conclusion
    lim_slide = None
    if lim_records:
        l_recs = _best(lim_records, ["limitation", "limited", "future", "cannot", "remains", "small", "only", "uncertain"], max_n=3)
        if not l_recs:
            l_recs = lim_records[:3]
        l_source = _locator(l_recs, lang)
        lim_slide = {
            "id": "l1",
            "kind": "limitation",
            "layout": content_layout,
            "title": _short(l_recs[0]["text"], 84),
            "claim": _short(l_recs[0]["text"], 220),
            "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]} for r in l_recs[1:3]],
            "source": l_source,
            "notes": _notes_base("limitation", lang, l_source),
        }
    if target >= 6 and lim_slide:
        slides.append(lim_slide)
    include_lim = target in (4, 5)
    if target >= 3:
        concl = _conclusion_slide(all_records, abstract_records, lang, include_limitations=include_lim, limitation_records=lim_records, layout=content_layout)
        if include_lim and lim_slide and not concl["bullets"]:
            concl["bullets"] = lim_slide["bullets"]
        slides.append(concl)

    # remove or add to hit the requested slide budget
    if len(slides) > target:
        # keep title, question, conclusion and as many results as possible
        if target == 1:
            slides = [slides[0]]
        elif target == 2:
            slides = [slides[0], slides[-1]]
        elif target == 3:
            # title + question + conclusion
            slides = [slides[0], slides[1], slides[-1]]
        elif target == 4:
            slides = [slides[0], slides[1]] + [s for s in slides if s.get("kind") == "result"][:1] + [slides[-1]]
        elif target == 5:
            # title + question + methods + one result + conclusion
            fixed = [s for s in slides if s.get("kind") in ("title", "question", "method")]
            res = [s for s in slides if s.get("kind") == "result"][:1]
            slides = fixed[:3] + res + [slides[-1]]
        else:
            filler = [s for s in slides if s.get("kind") not in ("title", "question", "method", "result", "limitation", "conclusion")]
            keep = [s for s in slides if s.get("kind") in ("title", "question", "method", "limitation", "conclusion")]
            results = [s for s in slides if s.get("kind") == "result"]
            take = max(0, target - len(keep))
            slides = keep + results[:take] + filler
            slides = slides[:target]
    # if target is larger than constructed slides, add optional background/discussion/method-detail slides
    if len(slides) < target:
        extras = []
        # Prefer extra result/detail pages from unused paper sentences over a
        # background page that may repeat the question page.
        remaining = [r for r in result_records if norm_space(r["text"]).lower() not in used]
        remaining += [r for r in all_records if norm_space(r["text"]).lower() not in used and r not in remaining]
        for r in remaining:
            if len(slides) + len(extras) >= target:
                break
            src = _locator([r], lang)
            extras.append({
                "kind": "result", "layout": content_layout, "title": _short(r["text"], 84),
                "claim": _short(r["text"], 220),
                "bullets": [],
                "source": src, "notes": _notes_base("result", lang, src),
            })
        bg = _best(intro_records + abstract_records, ["background", "previous", "however", "recent", "known", "已有", "以往", "尚缺"], max_n=3)
        if bg and len(slides) + len(extras) < target:
            src = _locator(bg, lang)
            extras.append({
                "kind": "background", "layout": content_layout, "title": _short(bg[0]["text"], 84),
                "claim": _short(bg[0]["text"], 220),
                "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]} for r in bg[1:3]],
                "source": src, "notes": _notes_base("question", lang, src),
            })
        disc = _best(_filter_records(all_records, include=("discussion", "讨论")) or [], ["discussion", "suggest", "implication", "future", "interpret", "讨论", "提示", "局限"], max_n=3)
        if disc and len(slides) + len(extras) < target:
            src = _locator(disc, lang)
            extras.append({
                "kind": "discussion", "layout": content_layout, "title": _short(disc[0]["text"], 84),
                "claim": _short(disc[0]["text"], 220),
                "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]} for r in disc[1:3]],
                "source": src, "notes": _notes_base("result", lang, src),
            })
        # insert extras before the final conclusion
        insert_at = max(1, len(slides) - 1)
        while len(slides) < target and extras:
            slides.insert(insert_at, extras.pop(0))
            insert_at += 1
        # last resort: split a long bullet into additional detail pages from the paper, never invented text
        if len(slides) < target:
            for r in all_records:
                if len(slides) >= target:
                    break
                if norm_space(r["text"]).lower() not in used and len(r["text"]) > 40:
                    src = _locator([r], lang)
                    slides.insert(max(1, len(slides) - 1), {
                        "kind": "detail", "layout": content_layout, "title": _short(r["text"], 84),
                        "claim": _short(r["text"], 220),
                        "bullets": [{"text": _short(r["text"], 210), "evidence": "p. %d" % r["page"]}],
                        "source": src, "notes": _notes_base("result", lang, src),
                    })
                    used.add(norm_space(r["text"]).lower())
    # assign stable ids and transitions
    for i, s in enumerate(slides, 1):
        s["id"] = "s%d" % i
        s.pop("bullets" if False else "_unused", None)
    for i, s in enumerate(slides):
        s["notes"] = s.get("notes", "")
    meta = {
        "title": title,
        "subtitle": subtitle,
        "audience": constraints.get("audience") or "",
        "duration_min": constraints.get("duration_min"),
        "language": lang,
        "slide_count": len(slides),
        "case_id": prepared.get("case_id") or inputs.get("case_id") or "unspecified",
        "template": (prepared.get("template") or {}).get("path") or "",
        "paper": (prepared.get("paper") or {}).get("path") or "",
        "uncertainty": list(dict.fromkeys((extract.get("extraction_limitations") or []) + [
            "Draft sentences are extracted from the paper; verify each page claim and trim for delivery.",
        ])),
        "limitations": list(dict.fromkeys(extract.get("extraction_limitations") or [])),
    }
    plan = {"schema": "paper2ppt-plan/1.0", "meta": meta, "slides": slides}
    return plan


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

def _cmd_prepare(args):
    res = prepare(args.input, args.work)
    if not res.get("ok"):
        print("prepare failed: %s" % (res.get("inputs", {}) or {}).get("error"))
        return 1
    prep = res["prepared"]
    print("Prepared: %s" % prep["work_dir"])
    print("  case_id: %s" % prep["case_id"])
    print("  paper: %s (%s pages, status=%s)" % (prep["paper"]["path"], prep["paper"]["page_count"], prep["paper"]["status"]))
    print("  template: %s (%s layouts, status=%s)" % (prep["template"]["path"], prep["template"]["layout_count"], prep["template"]["status"]))
    print("  constraints: %s" % json.dumps(prep.get("constraints") or {}, ensure_ascii=False))
    if prep.get("notes"):
        for n in prep["notes"]:
            print("  note: %s" % n)
    print("Next: run build for the default one-command path, or inspect work/extract.json for the advanced plan path.")
    return 0


def _cmd_draft(args):
    work = Path(args.work)
    plan = quality_draft_plan(work, args.slides)
    out = Path(args.out) if args.out else work / "deck.plan.json"
    if out.exists() and not args.force:
        alt = work / "deck.plan.generated.json"
        save_json(alt, plan)
        print("Plan already exists at %s; wrote a fresh draft to %s. Use build or assemble." % (out, alt))
    else:
        save_json(out, plan)
        print("Wrote draft plan: %s (%d slides)" % (out, len(plan["slides"])))
    print("Draft titles are claims, bullets are <=16 words, and figures are matched by caption/claim overlap.")
    return 0


def _assemble_plan(plan_path, work, out, template=None, keep_existing=False):
    work = Path(work)
    out = ensure_dir(out)
    plan_path = Path(plan_path)
    if not plan_path.exists():
        print("Plan not found: %s" % plan_path)
        return 1
    # remove stale outputs that would make an old render look current
    for stale in ("preview.pdf", "result.json", "qa_report.json", "render_report.json"):
        p = out / stale
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
    try:
        manifest = build_deck(plan_path, work, out, template_path=template, keep_existing=keep_existing)
    except Exception as exc:
        print("BUILD FAILED: %s" % exc)
        save_json(out / "result.json", {
            "schema": "paper2ppt-result/1.0",
            "case_id": (load_json(work / "prepared.json", {}) or {}).get("case_id") or "unspecified",
            "status": "failed",
            "error": str(exc),
            "generated_at": now_iso(),
            "outputs": {"result_json": str((out / "result.json").resolve())},
        })
        return 1
    print("Built: %s (%d slides)" % (manifest["deck_path"], manifest["slide_count"]))
    render = render_deck(manifest["deck_path"], out)
    print("Render: %s (PDF pages=%s, PNG=%s)" % (render["status"], render.get("pdf_page_count"), render.get("png_count")))
    qa = audit_deck(plan_path, manifest["deck_path"], work, out, template_path=template, render_report=render)
    status = qa.get("status")
    print("Audit: %s (errors=%s, warnings=%s)" % (status, qa.get("hard_issue_count"), qa.get("warning_count")))
    print("Result: %s" % (out / "result.json"))
    for issue in qa.get("issues", [])[:10]:
        if issue.get("severity") in ("error", "warning"):
            print("  [%s] %s" % (issue.get("severity"), issue.get("message")))
    return 0


def _cmd_assemble(args):
    return _assemble_plan(args.plan, args.work, args.out, args.template, args.keep_existing)


def _cmd_build(args):
    """One-command path: prepare + quality draft + assemble."""
    work = Path(args.work)
    out = ensure_dir(args.out)
    res = prepare(args.input, work)
    if not res.get("ok"):
        print("prepare failed: %s" % (res.get("inputs", {}) or {}).get("error"))
        return 1
    prep = res["prepared"]
    print("Prepared: case_id=%s; paper=%s (%s pages, %s); template=%s (%s layouts)" % (
        prep.get("case_id"), (prep.get("paper") or {}).get("path"), (prep.get("paper") or {}).get("page_count"),
        (prep.get("paper") or {}).get("status"), (prep.get("template") or {}).get("path"),
        (prep.get("template") or {}).get("layout_count")))
    plan = quality_draft_plan(work, getattr(args, "slides", None))
    plan_path = work / "deck.plan.json"
    save_json(plan_path, plan)
    print("Plan: %s (%d slides; claim-first titles)" % (plan_path, len(plan["slides"])))
    return _assemble_plan(plan_path, work, out, args.template, args.keep_existing)


def _cmd_render(args):
    rep = render_deck(args.pptx, args.out)
    print("Render: %s (PDF pages=%s, PNG=%s)" % (rep["status"], rep.get("pdf_page_count"), rep.get("png_count")))
    return 0


def _cmd_audit(args):
    # audit can be run standalone; render first if no current report exists
    out = ensure_dir(args.out)
    if not (out / "render_report.json").exists():
        render_deck(args.pptx, out)
    qa = audit_deck(args.plan, args.pptx, args.work, out, template_path=args.template)
    print("Audit: %s (errors=%s, warnings=%s)" % (qa.get("status"), qa.get("hard_issue_count"), qa.get("warning_count")))
    return 0


def _cmd_probe(args):
    from paper_ingest import discover_inputs
    info = discover_inputs(args.input)
    if not info.get("ok"):
        print(info.get("error"))
        return 1
    save_json(Path(args.work) / "inputs.json", info)
    print(json.dumps({k: info.get(k) for k in ("case_id", "paper", "template", "constraints", "notes")}, ensure_ascii=False, indent=2))
    return 0


def selftest_main() -> int:
    checks = []

    def check(name, fn):
        try:
            fn()
            checks.append((name, True, ""))
        except Exception as exc:
            checks.append((name, False, "%s: %s" % (type(exc).__name__, exc)))

    def t_draft():
        with __import__("tempfile").TemporaryDirectory() as d:
            d = Path(d)
            work = ensure_dir(d / "work")
            extract = {
                "status": "complete", "language": "en", "title": "A synthetic title", "authors": "A. Author", "doi": "",
                "abstract": "We ask whether the signal rises with dose. Here we show that it does. The response is measured at three doses.",
                "page_count": 4,
                "sections": [
                    {"title": "Abstract", "page": 1, "segments": [{"page": 1, "text": "We ask whether the signal rises with dose. Here we show that it does."}]},
                    {"title": "Introduction", "page": 1, "segments": [{"page": 1, "text": "Whether the signal rises with dose remains unclear. Here we investigate this question. Previous work used a single dose."}]},
                    {"title": "Methods", "page": 2, "segments": [{"page": 2, "text": "We used a controlled assay. We measured the response at three doses. We compared treated and control samples."}]},
                    {"title": "Results", "page": 2, "segments": [{"page": 2, "text": "The signal increased by 12.5% at the middle dose. This effect was replicated in the independent cohort. The highest dose showed a plateau."}]},
                    {"title": "Limitations", "page": 3, "segments": [{"page": 3, "text": "This study is limited to one cell line. Future work should test other models."}]},
                    {"title": "Conclusion", "page": 4, "segments": [{"page": 4, "text": "The signal rises with dose in this model. The finding supports further testing."}]},
                ],
                "figures": [], "tables": [], "extraction_limitations": [],
            }
            save_json(work / "extract.json", extract)
            save_json(work / "prepared.json", {"case_id": "self", "constraints": {"slide_count": 8}, "template": {}, "paper": {}})
            save_json(work / "inputs.json", {"constraints": {"slide_count": 8}})
            save_json(work / "template.json", {"recommended": {}})
            plan = quality_draft_plan(work)
            assert len(plan["slides"]) == 8, len(plan["slides"])
            assert all(s.get("notes") for s in plan["slides"])
            assert all(s.get("source") for s in plan["slides"])
            # no fabricated numbers: the 12.5% claim must come from the synthetic extract
            joined = " ".join(s.get("claim", "") for s in plan["slides"])
            assert "12.5" in joined

    def t_locator():
        r = [{"page": 2}, {"page": 3}, {"page": 3}]
        assert _locator(r, "en") == "pp. 2-3", _locator(r, "en")
        assert _locator([{"page": 2}], "zh", "图 1") == "第 2 页，图 1"

    for name, fn in [("draft generation", t_draft), ("source locator", t_locator)]:
        check(name, fn)
    failed = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + name + ((" :: " + detail) if detail else ""))
    print("paper2ppt self-test: %d passed, %d failed" % (len(checks) - len(failed), len(failed)))
    return 1 if failed else 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="paper2ppt: convert a paper plus a PowerPoint template into an editable, evidence-mapped academic deck.",
    )
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("--self-test", action="store_true", help="run built-in checks and exit")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("probe", help="inventory input files and task constraints without extracting")
    p.add_argument("--input", required=True, help="input directory")
    p.add_argument("--work", required=True, help="work directory")
    p.set_defaults(func=_cmd_probe)

    p = sub.add_parser("prepare", help="discover the paper/template, extract text and inspect the template")
    p.add_argument("--input", required=True, help="input directory (for example /input)")
    p.add_argument("--work", required=True, help="work directory (for example /app/work)")
    p.set_defaults(func=_cmd_prepare)

    p = sub.add_parser("draft", help="write a claim-first page-plan draft from the extracted paper")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--slides", type=int, help="override the target number of slides")
    p.add_argument("--out", help="optional output plan path")
    p.add_argument("--force", action="store_true", help="overwrite an existing plan")
    p.set_defaults(func=_cmd_draft)

    p = sub.add_parser("assemble", help="build the deck, render previews, audit and write result.json")
    p.add_argument("--plan", required=True, help="deck plan JSON")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--out", required=True, help="output directory (for example /app/output)")
    p.add_argument("--template", help="optional explicit template path (defaults to prepared.json)")
    p.add_argument("--keep-existing", action="store_true", help="keep slides already present in the template")
    p.set_defaults(func=_cmd_assemble)

    p = sub.add_parser("build", help="one-command path: prepare + claim-first draft + assemble + render + audit")
    p.add_argument("--input", required=True, help="input directory with case.json/task.md and the paper/template")
    p.add_argument("--work", required=True, help="work directory (for example /app/work)")
    p.add_argument("--out", required=True, help="output directory (for example /app/output)")
    p.add_argument("--slides", type=int, help="optional override for the target slide count")
    p.add_argument("--template", help="optional explicit template path (defaults to the input case)")
    p.add_argument("--keep-existing", action="store_true", help="keep slides already present in the template")
    p.set_defaults(func=_cmd_build)

    p = sub.add_parser("render", help="render a .pptx to preview.pdf and PNG previews only")
    p.add_argument("--pptx", required=True, help=".pptx path")
    p.add_argument("--out", required=True, help="output directory")
    p.set_defaults(func=_cmd_render)

    p = sub.add_parser("audit", help="audit a built deck and write result.json (renders first when needed)")
    p.add_argument("--plan", required=True, help="deck plan JSON")
    p.add_argument("--pptx", required=True, help=".pptx path")
    p.add_argument("--work", required=True, help="work directory from prepare")
    p.add_argument("--out", required=True, help="output directory")
    p.add_argument("--template", help="optional explicit template path")
    p.set_defaults(func=_cmd_audit)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print("%s %s" % (TOOL_NAME, VERSION))
        return 0
    if args.self_test:
        return selftest_main()
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    if not HAS_DEPS:
        print("Required local modules could not be imported: %s" % IMPORT_ERROR)
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
