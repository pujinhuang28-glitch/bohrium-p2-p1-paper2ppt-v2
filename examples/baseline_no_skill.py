#!/usr/bin/env python3
"""Local no-Skill reference baseline for the regular synthetic paper.

This is a reproducible reference, not a controlled platform base-Agent run.
It builds an 8-page text-only deck with python-pptx directly: section-label
titles, whole-sentence bullets, no figures/table, no source line, no speaker
notes and no font fitting.  It imports only the measurement helpers from the
Skill (renderer + spatial audit); it does not call the Skill builder, ingestion
or claim-first draft.

Run:
  python examples/baseline_no_skill.py \
    --paper selftest_data/regular/paper.pdf \
    --template selftest_data/regular/template.pptx \
    --work runs/v2_regular/work \
    --out baseline_out
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER

HERE = Path(__file__).resolve()
SUBMISSION = HERE.parents[1]
sys.path.insert(0, str(SUBMISSION / "scripts"))

from render_check import (  # noqa: E402
    _editorial_word_count,
    _number_found,
    _number_value_set,
    _numbers,
    _pdf_text_by_page,
    _spatial_checks,
    render_deck,
)
from skill_common import load_json, save_json  # noqa: E402

TITLE = "Dose-dependent activation of a synthetic reporter in human cells"
AUTHORS = "A. Researcher, B. Scientist, C. Colleague"

SLIDES = [
    ("Background and question", [
        "Synthetic reporter circuits are often tested at a single dose, which makes it difficult to distinguish a monotonic response from a threshold effect.",
        "Whether the reporter remains predictable across a dose range is therefore unresolved.",
        "Previous work used a single dose and did not compare treated and vehicle conditions side by side.",
    ]),
    ("Materials and methods", [
        "We used a controlled reporter assay in three cell backgrounds.",
        "We measured the normalized signal at 0, 5, 10 and 20 µM, with six independent samples per dose.",
        "We compared treated and control groups using a two-sided test and report mean ± s.d. from three independent experiments.",
    ]),
    ("Results: dose response", [
        "The reporter signal increased by 12.5% at 10 µM compared with vehicle (Figure 1).",
        "At 20 µM the signal reached 5.1-fold over baseline.",
        "The dose-response was monotonic from 0 to 20 µM in the primary cell background.",
        "No signal increase was observed at 5 µM.",
    ]),
    ("Results: replication", [
        "The effect replicated in two of three cell backgrounds (Figure 2).",
        "The third background showed a weaker response, but the direction was consistent.",
        "The response remained stable after 24 h in the primary background.",
    ]),
    ("Results: cohort and safety", [
        "The cohort-level measurements are summarized in Table 1.",
        "The signal was higher than vehicle in every tested dose above 0 µM.",
        "No cytotoxicity was detected at the tested doses.",
    ]),
    ("Limitations", [
        "This study is limited to three cell backgrounds and a 24 h observation window.",
        "We did not test in vivo conditions.",
        "Future work should test additional backgrounds and a longer time course.",
    ]),
    ("Conclusion", [
        "The 12.5% increase at 10 µM and the 5.1-fold signal at 20 µM are reproducible under the reported conditions.",
        "These findings support further testing but do not establish in vivo performance.",
        "In the tested cell backgrounds, the synthetic reporter responds monotonically to dose.",
    ]),
]


def _text(shape):
    if not getattr(shape, "has_text_frame", False):
        return ""
    return shape.text_frame.text.strip()


def _remove_template_slides(prs):
    sld_ids = prs.slides._sldIdLst
    for sld_id in list(sld_ids):
        prs.part.drop_rel(sld_id.rId)
        sld_ids.remove(sld_id)


def _bbox(shape):
    return {
        "x": float(shape.left) / 914400.0,
        "y": float(shape.top) / 914400.0,
        "w": float(shape.width) / 914400.0,
        "h": float(shape.height) / 914400.0,
    }


def _role(shape):
    if not getattr(shape, "is_placeholder", False):
        return "body"
    try:
        pht = shape.placeholder_format.type
    except Exception:
        return "body"
    if pht in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
        return "title"
    if pht == PP_PLACEHOLDER.SUBTITLE:
        return "subtitle"
    return "body"


def build(paper_pdf, template, out, work=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    prs = Presentation(str(template))
    _remove_template_slides(prs)

    title_layout = prs.slide_layouts[0]
    s = prs.slides.add_slide(title_layout)
    s.shapes.title.text = TITLE
    if len(s.placeholders) > 1:
        s.placeholders[1].text = AUTHORS

    content_layout = None
    for layout in prs.slide_layouts:
        if layout.name.strip().lower() == "title and content":
            content_layout = layout
            break
    if content_layout is None:
        content_layout = prs.slide_layouts[1]

    for title, sentences in SLIDES:
        s = prs.slides.add_slide(content_layout)
        s.shapes.title.text = title
        body = s.placeholders[1]
        tf = body.text_frame
        tf.text = sentences[0]
        for sent in sentences[1:]:
            p = tf.add_paragraph()
            p.text = sent

    deck = out / "baseline.pptx"
    prs.save(str(deck))
    build_s = time.perf_counter() - t0

    # Render and measure with the same independent renderer/spatial checker used
    # for the Skill.  This is measurement only: the deck above was built without
    # the Skill builder.
    t1 = time.perf_counter()
    report = render_deck(str(deck), str(out))
    pdf = Path(report.get("preview_pdf") or out / "preview.pdf")
    pages = _pdf_text_by_page(pdf)
    manifest = {
        "slide_width_in": float(prs.slide_width) / 914400.0,
        "slide_height_in": float(prs.slide_height) / 914400.0,
        "slides": [],
    }
    source_slides = 0
    note_slides = 0
    figure_pages = 0
    table_pages = 0
    all_text = []
    for i, slide in enumerate(prs.slides, 1):
        targets = []
        slide_text_parts = []
        for shape in slide.shapes:
            text = _text(shape)
            if text:
                targets.append({
                    "role": _role(shape),
                    "text": text,
                    "bbox": _bbox(shape),
                    "shape_id": shape.shape_id,
                })
                slide_text_parts.append(text)
            if getattr(shape, "has_table", False):
                table_pages += 1
        if any(getattr(shape, "shape_type", None) == 13 for shape in slide.shapes):
            figure_pages += 1
        joined = "\n".join(slide_text_parts)
        all_text.append(joined)
        if "source:" in joined.lower() or "来源" in joined:
            source_slides += 1
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        if notes:
            note_slides += 1
        manifest["slides"].append({
            "index": i,
            "text_targets": targets,
            "template_static_text": [],
        })
    spatial_rows, spatial_issues, spatial_summary = _spatial_checks(
        manifest, pages, manifest["slide_width_in"], manifest["slide_height_in"],
    )
    overflow_rows = [r for r in spatial_rows if r.get("overflow")]
    overflow_count = sum(len(r.get("overflow", [])) for r in overflow_rows)
    outside = [x for x in spatial_issues if x.get("code") == "text_outside_slide"]

    # Numeric consistency against the same paper.
    work = Path(work).resolve() if work else Path(paper_pdf).resolve().parent
    extract = load_json(work / "extract.json", {}) or {}
    corpus_parts = [p.get("text", "") for p in extract.get("pages", [])]
    corpus_parts += [f.get("caption", "") for f in extract.get("figures", [])]
    corpus_parts += [" ".join(t.get("headers", [])) for t in extract.get("tables", [])]
    corpus_parts += [" ".join(" ".join(r) for r in t.get("rows", [])) for t in extract.get("tables", [])]
    haystack = _number_value_set("\n".join(corpus_parts))
    numeric_total = 0
    numeric_found = 0
    for text in all_text:
        for item in _numbers(text):
            numeric_total += 1
            if _number_found(item["raw"], item["value"], haystack):
                numeric_found += 1
    total_s = time.perf_counter() - t0

    bullets = sum(len(sentences) for _, sentences in SLIDES)
    bullet_words = [_editorial_word_count(sent) for _, sentences in SLIDES for sent in sentences]
    metrics = {
        "scope": "local no-Skill reference: same synthetic paper and same template, direct python-pptx, text-only",
        "slide_count": len(prs.slides),
        "page_count": len(prs.slides),
        "source_coverage_rate": round(source_slides / float(len(prs.slides)), 4),
        "sources_on_slides": source_slides,
        "notes_coverage_rate": round(note_slides / float(len(prs.slides)), 4),
        "notes_on_slides": note_slides,
        "numeric_consistency_rate": round(numeric_found / float(numeric_total), 4) if numeric_total else 1.0,
        "numeric_tokens": numeric_total,
        "numeric_tokens_found": numeric_found,
        "numeric_source_grounded_rate": 0.0,
        "overflow_slides": len(overflow_rows),
        "overflow_instances": overflow_count,
        "max_overflow_in": spatial_summary.get("max_overflow_in"),
        "text_outside_slide_slides": len({x.get("slide") for x in outside if x.get("slide")}),
        "figure_pages": figure_pages,
        "table_pages": table_pages,
        "bullet_count": bullets,
        "bullets_over_16_words": sum(1 for n in bullet_words if n > 16),
        "avg_bullet_words": round(sum(bullet_words) / float(len(bullet_words)), 2) if bullet_words else 0,
        "max_bullet_words": max(bullet_words) if bullet_words else 0,
        "titles": [TITLE] + [t for t, _ in SLIDES],
        "elapsed_build_seconds": round(build_s, 3),
        "elapsed_total_seconds": round(total_s, 3),
        "render_status": report.get("status"),
        "render_pdf_pages": report.get("pdf_page_count"),
        "render_png_count": report.get("png_count"),
        "outputs": {
            "pptx": str(deck.resolve()),
            "preview_pdf": str(pdf.resolve()),
            "preview_dir": str((out / "preview").resolve()),
        },
    }
    save_json(out / "metrics.json", metrics)
    save_json(out / "spatial_rows.json", spatial_rows)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the local no-Skill text-only baseline deck.")
    parser.add_argument("--paper", required=True, help="path to the same paper PDF")
    parser.add_argument("--template", required=True, help="path to the same template .pptx")
    parser.add_argument("--work", help="the Skill work directory whose extract.json is used for measurement")
    parser.add_argument("--out", required=True, help="output directory")
    args = parser.parse_args(argv)
    build(args.paper, args.template, args.out, args.work)


if __name__ == "__main__":
    main()
