#!/usr/bin/env python3
"""Automatic academic slide-plan drafting.

This module is deliberately deterministic and offline.  It turns the extracted
paper into a talk outline whose titles are claims, whose bullets are short, and
whose figures/tables are chosen by lexical overlap between a result claim and
the figure/table caption plus nearby body text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

from skill_common import (
    TOOL_NAME,
    VERSION,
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
)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "these", "those", "from", "into",
    "were", "was", "are", "is", "been", "being", "have", "has", "had", "their",
    "they", "them", "than", "then", "also", "such", "using", "used", "use",
    "show", "shows", "shown", "found", "find", "finds", "result", "results",
    "study", "paper", "article", "here", "our", "its", "can", "may", "might",
    "will", "would", "could", "should", "not", "but", "however", "more", "most",
    "less", "least", "between", "among", "across", "after", "before", "during",
    "under", "over", "about", "same", "other", "different", "only", "very",
    "significant", "significantly", "compare", "compared", "comparison",
    "method", "methods", "approach", "figure", "figures", "fig", "table",
    "tables", "data", "value", "values", "level", "levels", "group", "groups",
    "present", "presented", "respectively", "well", "observed", "observations",
    "report", "reported", "reports", "study", "studies", "experiment", "experiments",
    "control", "controls", "treated", "baseline", "mean", "standard", "deviation",
}

RESULT_VERBS = (
    "increase", "increased", "increases", "decrease", "decreased", "decreases",
    "improve", "improved", "improves", "reduce", "reduced", "reduces", "rise",
    "rises", "rose", "fall", "falls", "fell", "gain", "gained", "outperform",
    "outperformed", "achieve", "achieved", "reaches", "reached", "predict",
    "predicted", "associated", "correlate", "correlated", "enhance", "enhanced",
    "suppress", "suppressed", "remain", "remained", "stabilize", "stabilized",
    "exceed", "exceeded", "drop", "dropped", "yield", "yielded", "double",
    "doubled", "halve", "halved", "lower", "lowered", "higher", "stable",
    "support", "supports", "demonstrate", "demonstrated", "indicate", "indicated",
    "reveal", "revealed", "suggest", "suggested",
)

METHOD_STEMS = re.compile(
    r"^(?:here,?\s+)?(?:we|our\s+(?:study|work|analysis))\s+"
    r"(?:used|use|employed|applied|compared|compare|measured|measure|tested|test|"
    r"performed|perform|conducted|conduct|analy[sz]ed|analy[sz]e|assessed|assess|"
    r"investigated|investigate|asked|ask|examined|examine|aimed|aim|"
    r"developed|develop|built|build|trained|train|modeled|modelled)\b",
    re.I,
)

EMPTY_END = {"and", "or", "but", "with", "of", "to", "in", "on", "for", "by", "at", "from", "that", "which", "while", "where", "as"}


# ---------------------------------------------------------------------------
# text utilities
# ---------------------------------------------------------------------------

def _clean_inline(text, strip_stats=True):
    s = norm_space(text)
    # Keep the micro sign (µ) and other unit characters; only repair common PDF
    # ligatures and compatibility forms.
    s = (s.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("ﬀ", "ff")
           .replace("ﬃ", "ffi").replace("ﬄ", "ffl").replace("ﬅ", "ft"))
    s = unicodedata.normalize("NFC", s)
    if not s:
        return ""
    s = re.sub(r"\[[^\]]{0,100}\]", "", s)
    if strip_stats:
        def _paren(m):
            c = m.group(1)
            low = c.lower()
            if re.search(r"(?:^|\W)(?:n|p|t|f)\s*[=<>]\s*\d", low):
                return ""
            if (re.search(r"\b(?:mean|median|s\.?\s?d\.?|sd|sem|ci|confidence|two-sided|one-sided|one-way|two-way|anova|figure|fig\.?|table|data not shown|not shown|respectively|p\s*[<=>])\b", low)
                    or re.search(r"\b(?:95|99)\s*%\s*ci\b", low)
                    or re.search(r"n\s*=\s*\d", low)):
                return ""
            return m.group(0)
        s = re.sub(r"\(([^()]{0,220})\)", _paren, s)
        s = re.sub(r"\s*,?\s*\b(?:p|P)\s*[<=>]\s*0?\.\d+\b", "", s)
        s = re.sub(r"\s*,?\s*\b(?:95|99)\s*%\s*CI\b[^.;]*", "", s, flags=re.I)
        s = re.sub(r"\s*,?\s*\bn\s*=\s*\d+\b", "", s, flags=re.I)
        s = re.sub(r"^using\s+(?:a\s+)?(?:two-sided|one-sided|one-way|two-way)\b[^,]*,\s*", "", s, flags=re.I)
        s = re.sub(r"\s*,?\s*using\s+(?:a\s+)?(?:two-sided|one-sided|one-way|two-way)\b.*$", "", s, flags=re.I)
        s = re.sub(r"\s*,?\s*mean\s*±\s*s\.?\s*d\.?", "", s, flags=re.I)
        s = re.sub(r"\s*,?\s*from\s+\w+\s+independent\s+experiments\.?", "", s, flags=re.I)
        s = re.sub(r"\s*,?\s*and\s+report\b.*$", "", s, flags=re.I)
    s = re.sub(r"^(?:Moreover|In addition|Furthermore|However|Interestingly|Notably|Specifically|In contrast|By contrast|Together|Overall|In summary|In particular|Consequently|Therefore|Thus),?\s+", "", s, flags=re.I)
    s = re.sub(r"^(?:As we discussed in the introduction|As discussed (?:above|earlier)|It is worth noticing that|It should be noted that|It is important to note that),?\s+", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    return s


def _strip_ellipsis(s):
    return re.sub(r"(?:\s*(?:\.\.\.|…))+\s*$", "", str(s or "")).strip()


def _strip_leading_claims(s):
    s = _strip_ellipsis(norm_space(s))
    s = re.sub(r"^(?:Figure|Fig\.?|Table)\s*[A-Z]?\d+[a-z]?\s*(?:shows?|illustrates?|presents?|reports?|summari[sz]es?|indicates?|depicts?|is|are|was|were)?\s*[:.,|｜\-–—]?\s*", "", s, flags=re.I)
    s = re.sub(r"^(?:Here,?\s+)?we\s+(?:show|find|demonstrate|report|observe|reveal|provide evidence)\s+(?:that\s+)?", "", s, flags=re.I)
    s = re.sub(r"^(?:Our|These|The)\s+(?:results?|data|findings?|measurements?)\s+(?:show|indicate|suggest|demonstrate|reveal|confirm)\s+(?:that\s+)?", "", s, flags=re.I)
    s = re.sub(r"^(?:Together|Collectively),?\s+(?:these\s+)?(?:results?|data|findings?)\s+(?:show|indicate|suggest|demonstrate)\s+(?:that\s+)?", "", s, flags=re.I)
    return s.strip()


def _claim_clean(text):
    s = _strip_learning(_strip_leading_claims(_clean_inline(text))).strip()
    if s:
        s = s[0].upper() + s[1:]
    return s


def _strip_learning(s):
    s = re.sub(r"\s*,?\s*(?:which|that)\s+(?:is|are|was|were)\s+[^.;]+$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _no_stem(text):
    s = norm_space(text)
    if not s:
        return False
    if METHOD_STEMS.match(s):
        return False
    if re.search(r"\b(?:here,?\s+we|this study|the present study|in this paper)\b.*\b(?:investigate|investigated|ask|asked|examine|examined|test|tested|aim|aimed)\b", s, re.I):
        return False
    if re.search(r"\b(?:using a two-sided test|using a one-way test|we used|we measured|we performed|we conducted)\b", s, re.I):
        return False
    if re.match(r"^we\s+compared\b", s, re.I):
        return False
    return True


def _word_tokens(s):
    s = str(s or "")
    return re.findall(r"[A-Za-z0-9µμ][A-Za-z0-9µμ%+./\-–—]*|[\u3400-\u9fff]", s)


def _word_count(s):
    # English words count one each; for Chinese, two characters are treated as
    # one word (a CJK "word" is normally 1-2 characters), so a 16-word limit
    # does not truncate a short Chinese sentence after 16 characters.
    cjk = len(re.findall(r"[\u3400-\u9fff]", str(s or "")))
    latin = len(re.findall(r"[A-Za-z0-9µμ][A-Za-z0-9µμ%+./\-–—]*", str(s or "")))
    return latin + (cjk + 1) // 2


def _sentence_count(s):
    return len(split_sentences(s))


def _numeric_tokens(s):
    out = []
    pat = re.compile(
        r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?\s*(?:%|‰|-?fold|µM|μM|nM|mM|M|mg/L|mg/mL|mg|kg|g|µg|ng|mL|L|h|hours?|days?|weeks?|months?|years?|小时|分钟|秒|天|周|个月|年|倍|°C|K|Pa|kPa|MPa|Hz|kHz|MHz|GHz|nm|µm|μm|mm|cm|m|s|ms|V|mV|A|Ω|IU/L|U/L)?(?![A-Za-z])"
        r"(?:\s+(?:at|by|to|from|in|after|over|per|vs\.?|versus)\s+\d[\d,.]*\s*(?:%|‰|-?fold|µM|μM|mg/L|mg|g|h|hours?|days?|weeks?|months?|years?|°C)?)?",
    )
    for m in pat.finditer(str(s or "")):
        tok = norm_space(m.group(0)).strip(" ,;:")
        if not tok or tok in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
            # keep single digits only when attached to a unit; plain small counts
            # (for example "two-sided") are not useful in notes.
            if re.search(r"(?:%|fold|µM|μM|mg|kg|g|mL|L|h|day|week|month|year|°C)", tok, re.I):
                pass
            else:
                continue
        if tok not in out:
            out.append(tok)
    return out


def _numbers_phrase(texts, limit=5):
    candidates = []
    for text in texts:
        # Preserve a dose/time list as one phrase: "0, 5, 10 and 20 µM".
        for m in re.finditer(r"\d+(?:\.\d+)?(?:\s*[,、]\s*\d+(?:\.\d+)?)*(?:\s*,?\s*(?:and|和)\s+\d+(?:\.\d+)?)?\s*(?:µM|μM|nM|mM|mg/L|mg|g|h|hours?|days?|weeks?|months?|years?|小时|分钟|秒|天|周|个月|年|倍|%|-?fold)(?![A-Za-z0-9])", text or "", re.I):
            phrase = norm_space(m.group(0)).strip(" ,;:")
            if phrase and phrase not in candidates:
                candidates.append(phrase)
        for tok in _numeric_tokens(text):
            if tok and tok not in candidates:
                candidates.append(tok)
    # Drop a short value when it is already embedded in a longer phrase
    # (for example "12.5%" inside "12.5% at 10 µM").
    kept = []
    for cand in sorted(candidates, key=len, reverse=True):
        if any(cand in longer for longer in kept):
            continue
        kept.append(cand)
    ordered = [c for c in candidates if c in kept]
    return ", ".join(ordered[:limit])


def _shorten_to_words(text, max_words=16):
    s = _clean_inline(text)
    s = _strip_ellipsis(s).rstrip(" .;:,")
    if not s:
        return ""
    if _word_count(s) <= max_words:
        return s
    # prefer a clause that carries a number or result verb
    parts = re.split(r"\s*[;:]\s*|\s+[—–]\s+|\s*,\s*(?=(?:but|while|whereas|although|though|compared with|relative to|and yet)\b)|\s+and\s+(?=(?:whether|which|that|while|whereas|at|after|before|in|on|for|from|with|by|the)\b)", s, flags=re.I)
    chosen = None
    for part in parts:
        p = part.strip(" ,;:.")
        if not p:
            continue
        if _word_count(p) <= max_words and (re.search(r"\d", p) or re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), p, re.I)):
            chosen = p
            break
    if chosen is None:
        for part in parts:
            p = part.strip(" ,;:.")
            if 3 <= _word_count(p) <= max_words:
                chosen = p
                break
    if chosen is not None:
        s = chosen
    if _word_count(s) <= max_words:
        return s
    # Remove a trailing subordinate phrase, then take a bounded prefix.
    s = re.sub(r"\s*,\s*(?:which|that|while|whereas|although|though|because|since|compared with|relative to)\b.*$", "", s, flags=re.I)
    if _word_count(s) <= max_words:
        return s
    matches = list(re.finditer(r"[A-Za-z0-9µμ][A-Za-z0-9µμ%+./\-–—]*|[\u3400-\u9fff]", s))
    cjk_n = len(re.findall(r"[\u3400-\u9fff]", s))
    latin_n = len(matches) - cjk_n
    limit_units = max_words * 2 if cjk_n > latin_n else max_words
    if len(matches) <= limit_units:
        return s.rstrip(" ,;:.")
    idx = limit_units
    while idx > 1:
        end = matches[idx].start()
        tail = matches[idx - 1].group(0).lower().strip(".,;:")
        if tail not in EMPTY_END:
            return s[:end].rstrip(" ,;:.")
        idx -= 1
    return s[:matches[max_words - 1].end()].rstrip(" ,;:.")


def _claim_title(text, limit=90, kind="result"):
    s = _claim_clean(text)
    s = _strip_ellipsis(s).rstrip(" .;:,")
    if not s:
        return None
    if kind != "question" and not _no_stem(s):
        return None
    if len(s) <= limit and "..." not in s and "…" not in s:
        return s
    # Try clauses that keep a numeric result or result verb.
    parts = re.split(r"\s*[;:]\s*|\s+[—–]\s+|\s*,\s*(?=(?:but|while|whereas|although|though|compared with|relative to|and yet)\b)|\s+and\s+(?=(?:whether|which|that|while|whereas)\b)", s, flags=re.I)
    for part in parts:
        p = part.strip(" ,;:.")
        if 4 <= _word_count(p) and len(p) <= limit and (re.search(r"\d", p) or re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), p, re.I)):
            return p
    # Drop a final subordinate modifier, which is common in captions.
    p = re.sub(r"\s*,\s*(?:which|that|while|whereas|although|though|because|since)\b.*$", "", s, flags=re.I)
    p = re.sub(r"\s+(?:compared with|relative to)\s+[^.;]+$", "", p, flags=re.I)
    p = re.sub(r"\s+(?:under|across|in|for the|with)\s+[^.;]+$", "", p, flags=re.I)
    p = p.strip(" ,;:.")
    if len(p) <= limit and _word_count(p) >= 4:
        return p
    # Last-resort word-boundary cut.  No ellipsis: the title must not look like
    # a truncated paragraph.
    words = _word_tokens(s)
    cut = words[:limit]
    while cut and len(" ".join(cut)) > limit:
        cut.pop()
    while cut and cut[-1].lower().strip(".,;:") in EMPTY_END:
        cut.pop()
    return " ".join(cut).rstrip(" ,;:.") or None


def _strip_label_prefix(text, label=""):
    s = norm_space(text)
    if label:
        s = re.sub(r"^\s*" + re.escape(label) + r"\s*[.:|｜\-–—]?\s*", "", s, flags=re.I)
    return s


def _caption_title(caption, label=""):
    s = _clean_inline(_strip_label_prefix(caption, label))
    parts = [p.strip() for p in split_sentences(s) if p.strip()]
    if not parts:
        return ""
    best = None
    best_score = -99.0
    for idx, part in enumerate(parts):
        t = _claim_title(_strip_leading_claims(part), 90)
        if not t:
            continue
        low = t.lower()
        score = 0.0
        if re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), t, re.I):
            score += 2.0
        if re.search(r"\d", t):
            score += 0.8
        if re.search(r"\b(?:higher|lower|more|less|greater|smaller|higher|lower)\b", t, re.I):
            score += 1.0
        if re.match(r"^(?:values|bars|thin|left|right|schematic|error bars|data are|points|curves|the left|the right)\b", low):
            score -= 2.0
        if idx == 0:
            score += 0.5
        if len(t) <= 90:
            score += 0.3
        if score > best_score:
            best = t
            best_score = score
    if best:
        return best
    s = _strip_leading_claims(s)
    s = first_sentence(s, 260)
    return _claim_title(s, 90) or _shorten_to_words(s, 12)


def _caption_text(caption, limit=260):
    s = norm_space(caption)
    if len(s) <= limit:
        return s
    s = first_sentence(s, limit)
    if len(s) <= limit:
        return s
    s = _shorten_to_words(s, 28)
    return s


# ---------------------------------------------------------------------------
# record selection
# ---------------------------------------------------------------------------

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
                if re.match(r"^(?:(?:Extended\s+Data|Supplementary)\s+)?(?:Figure|Fig\.?|Table|图|表)\b", s, re.I):
                    continue
                if ns and ns in caption_corpus:
                    continue
                letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", s))
                if letters < 8 or letters < 0.22 * len(s):
                    continue
                out.append({"text": s, "page": int(seg.get("page", 1)), "section": title})
    return out


def _abstract_records(extract):
    pieces = split_sentences((extract or {}).get("abstract", ""))
    return [{"text": norm_space(s), "page": 1, "section": "Abstract"} for s in pieces if len(norm_space(s)) >= (12 if is_cjk(s) else 24)]


def _dedupe(records):
    seen = set()
    out = []
    for r in records:
        key = norm_space(r["text"]).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _filter(records, include=(), exclude=()):
    inc = [x.lower() for x in include]
    exc = [x.lower() for x in exclude]
    out = []
    for r in records:
        sec = r.get("section", "").lower()
        if inc and not any(x in sec for x in inc):
            continue
        if any(x in sec for x in exc):
            continue
        out.append(r)
    return out


def _has_number(text):
    return bool(re.search(r"\d", str(text or "")))


def _result_rank(r):
    t = r.get("text", "")
    score = 0.0
    if _has_number(t):
        score += 3.0
    if re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), t, re.I):
        score += 2.0
    if re.search(r"\b(?:figure|fig\.?|table)\s*[A-Z]?\d+", t, re.I):
        score += 2.0
    if len(t) <= 140:
        score += 0.5
    return score


def _dedupe_tokens(text, limit=3000):
    s = norm_space(str(text or ""))[:limit].lower()
    words = re.findall(r"[a-z][a-z0-9\-]{2,}|[\u3400-\u9fff]", s)
    return {w for w in words if w not in STOPWORDS}


def _overlap(a, b):
    if not a or not b:
        return 0.0
    return 2.0 * len(a & b) / float(len(a) + len(b))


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


def _section_label(recs, default=""):
    if not recs:
        return default
    sec = norm_space(recs[0].get("section", ""))
    if re.search(r"result|finding|experiment|evaluation|benchmark|analysis|classification|结果", sec, re.I):
        return "Results"
    if re.search(r"method|methodology|materials|learning|architecture|implementation|network|model|framework|design|setup|training|protocol|assay|方法|材料", sec, re.I):
        return "Methods"
    if re.search(r"introduction|background|related work|motivation|引言|前言|研究背景", sec, re.I):
        return "Introduction"
    if re.search(r"discussion|讨论|小结", sec, re.I):
        return "Discussion"
    if re.search(r"limitation|局限|不足", sec, re.I):
        return "Limitations"
    if re.search(r"conclusion|结论|总结", sec, re.I):
        return "Conclusion"
    return default


def _pages(recs):
    pages = []
    for r in recs:
        try:
            p = int(r.get("page", 0))
        except Exception:
            continue
        if p > 0 and p not in pages:
            pages.append(p)
    return sorted(pages)


def _locator(pages, lang, label="", section=""):
    pages = sorted(set(int(p) for p in pages if p))
    if pages:
        if len(pages) == 1:
            page_part = ("第 %d 页" % pages[0]) if lang == "zh" else ("p. %d" % pages[0])
        elif pages == list(range(pages[0], pages[-1] + 1)) and len(pages) <= 3:
            page_part = ("第 %d-%d 页" % (pages[0], pages[-1])) if lang == "zh" else ("pp. %d-%d" % (pages[0], pages[-1]))
        elif lang == "zh":
            page_part = "、".join("第 %d 页" % p for p in pages)
        else:
            page_part = ", ".join("p. %d" % p for p in pages)
    else:
        page_part = "第 1 页" if lang == "zh" else "p. 1"
    if lang == "zh":
        label = re.sub(r"^Figure\s+", "图 ", str(label or ""))
        label = re.sub(r"^Table\s+", "表 ", str(label or ""))
        section = {
            "Introduction": "引言", "Methods": "方法", "Results": "结果",
            "Discussion": "讨论", "Limitations": "局限", "Conclusion": "结论",
        }.get(section, section)
    if label:
        return (page_part + "，" if lang == "zh" else page_part + ", ") + label
    if section:
        return (page_part + "，" if lang == "zh" else page_part + ", ") + section
    return page_part


# ---------------------------------------------------------------------------
# figure/table selection
# ---------------------------------------------------------------------------

def _figure_profile(f, claim_records):
    label = f.get("label", "")
    regex = _entity_regex(label, "figure") if label else ""
    mentions = [r for r in claim_records if regex and re.search(regex, r.get("text", ""), re.I)]
    caption = _clean_inline(f.get("caption", ""), strip_stats=False)
    profile = caption + " " + " ".join(r.get("text", "") for r in mentions)
    return {
        "label": label,
        "mentions": mentions,
        "caption": caption,
        "tokens": _dedupe_tokens(profile),
    }


def _table_profile(t):
    label = t.get("label", "")
    regex = _entity_regex(label, "table") if label else ""
    mentions = []
    caption = _clean_inline(t.get("caption", ""), strip_stats=False)
    rows = " ".join(" ".join(str(c) for c in row) for row in (t.get("rows") or [])[:3])
    headers = " ".join(str(c) for c in (t.get("headers") or []))
    profile = caption + " " + headers + " " + rows
    return {
        "label": label,
        "mentions": mentions,
        "caption": caption,
        "tokens": _dedupe_tokens(profile),
    }


def _best_claim_for(obj, profile, claim_records, used_claims):
    best = None
    best_score = -1.0
    regex = _entity_regex(profile.get("label", ""), "figure" if "rows" not in obj else "table")
    for r in claim_records:
        key = norm_space(r["text"]).lower()
        if key in used_claims:
            continue
        if regex and re.search(regex, r["text"], re.I):
            mention = 1.0
        else:
            mention = 0.0
        token_overlap = _overlap(_dedupe_tokens(r["text"]), profile.get("tokens", set()))
        score = 3.0 * token_overlap + 1.8 * mention + (0.5 if _has_number(r["text"]) else 0.0)
        if score > best_score:
            best = r
            best_score = score
    return best, best_score


def _score_figures(extract, claim_records, used_claims, work):
    figures = []
    for f in (extract or {}).get("figures", []):
        if not f.get("path"):
            continue
        if f.get("confidence") == "low":
            continue
        if f.get("schematic"):
            continue
        label = f.get("label", "")
        cap_title = _caption_title(f.get("caption", ""), label)
        if not cap_title:
            continue
        profile = _figure_profile(f, claim_records)
        claim, cs = _best_claim_for(f, profile, claim_records, used_claims)
        conf = {"high": 1.0, "medium": 0.55}.get(f.get("confidence"), 0.2)
        score = cs + conf + 0.3 * min(3, len(profile["mentions"])) + (0.5 if _has_number(profile["caption"]) else 0.0)
        figures.append({
            "kind": "figure",
            "obj": f,
            "label": label,
            "page": int(f.get("page", 1)),
            "score": score,
            "claim": claim,
            "claim_score": cs,
            "caption_title": cap_title,
            "profile": profile,
        })
    figures.sort(key=lambda x: (-x["score"], x["page"]))
    return figures


def _score_tables(extract, claim_records, used_claims):
    table_all = [t for t in (extract or {}).get("tables") or [] if t.get("headers") and t.get("rows")]
    counts = {}
    for t in table_all:
        counts[t.get("label", "")] = counts.get(t.get("label", ""), 0) + 1
    tables = [t for t in table_all
              if t.get("confidence") == "high"
              and counts.get(t.get("label", ""), 0) == 1
              and 2 <= len(t.get("rows", [])) <= 8
              and 2 <= len(t.get("headers", [])) <= 6
              and all(len(str(c)) <= 160 for row in (t.get("rows") or []) for c in row)
              and (t.get("caption_distance_pt") is None or t.get("caption_distance_pt") <= 80)]
    out = []
    for t in tables:
        profile = _table_profile(t)
        cap_title = _caption_title(t.get("caption", ""), t.get("label", ""))
        if not cap_title:
            continue
        claim, cs = _best_claim_for(t, profile, claim_records, used_claims)
        conf = {"high": 1.0, "medium": 0.55}.get(t.get("confidence"), 0.2)
        out.append({
            "kind": "table",
            "obj": t,
            "label": t.get("label", ""),
            "page": int(t.get("page", 1)),
            "score": cs + conf + (0.5 if _has_number(profile["caption"]) else 0.0),
            "claim": claim,
            "claim_score": cs,
            "caption_title": cap_title,
            "profile": profile,
        })
    out.sort(key=lambda x: (-x["score"], x["page"]))
    return out


def _schematic_text_records(extract, records):
    pats = []
    for f in (extract or {}).get("figures", []):
        if f.get("schematic") and f.get("label"):
            pats.append(_entity_regex(f.get("label"), "figure"))
    cap_tokens = []
    for f in (extract or {}).get("figures", []):
        if f.get("schematic") and f.get("caption"):
            cap_tokens.append(_dedupe_tokens(f.get("caption", "")))
    out = []
    for r in records:
        t = r.get("text", "")
        if re.search(r"\bschematic\b|not (?:a )?new dataset|conceptual workflow", t, re.I):
            continue
        if any(p and re.search(p, t, re.I) for p in pats):
            continue
        if any(_overlap(_dedupe_tokens(t), ct) >= 0.20 for ct in cap_tokens):
            continue
        out.append(r)
    return out


def _schematic_candidates(extract):
    out = []
    for f in (extract or {}).get("figures", []):
        if f.get("schematic") and f.get("path") and f.get("confidence") != "low":
            out.append(f)
    return out


# ---------------------------------------------------------------------------
# notes
# ---------------------------------------------------------------------------

def _notes(kind, lang, source, label="", numbers="", next_kind="", title=""):
    """Return exactly four spoken sentences (action, explain, evidence, transition)."""
    if lang == "zh":
        if kind == "title":
            s1 = "开场先给出论文要回答的问题，不要逐字念标题。"
            s2 = "说明听众听完后应该记住的一个判断。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：从研究缺口开始。"
        elif kind == "question":
            s1 = "先指出已有研究没有分开的地方，再把问题压缩成一句话。"
            s2 = "点出听众必须记住的那个未解问题。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：下一页看作者用什么设计来检验它。"
        elif kind == "method":
            s1 = "按比较对象、控制条件和评价指标讲方法，不要逐条念参数。"
            s2 = ("说明关键设置：%s；解释它为什么能让结果可解释。" % numbers) if numbers else "说清什么被改变、什么被固定，方法为什么能把效应分离出来。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：下一页看主要读数。"
        elif kind == "table":
            s1 = "把表格当作图的核对，不要另起一个故事。"
            s2 = ("指向承载主张的那一行，只读关键数值：%s。" % numbers) if numbers else "指向承载主张的那一行，只读关键数值。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：用表格确认后，再看证据的边界。"
        elif kind == "result":
            s1 = "先让听众看图，再指向承载主张的比较。" if label else "先给判断，再指向支持它的结果。"
            s2 = ("解释关键数值：%s；说清方向、大小和条件，而不只是显著性。" % numbers) if numbers else "说清效应的方向、大小和条件，而不只是显著性。"
            s3 = "证据定位：%s。" % source
            s4 = _zh_transition(next_kind, "result")
        elif kind == "limitation":
            s1 = "在给结论之前先划清边界。"
            s2 = "说清哪些结论有数据支持，哪些还只是解释。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：回到开场的问题。"
        elif kind == "conclusion":
            s1 = "用一句话回答开场的问题，并保持结论的范围。"
            s2 = "复述效应大小，但不要在这一页引入新结果。"
            s3 = "证据定位：%s。" % source
            s4 = "在这里收束；后续验证属于论文之外的下一步。"
        elif kind == "homework":
            s1 = "把这一页当作追问的入口，而不是新结论。"
            s2 = "说明它和主张之间的关系。"
            s3 = "证据定位：%s。" % source
            s4 = "转场：回到主线。"
        else:
            s1 = "先说明这一页在主线中的位置。"
            s2 = "指向支撑它的证据；不要复述标题。"
            s3 = "证据定位：%s。" % source
            s4 = _zh_transition(next_kind, kind)
    else:
        if kind == "title":
            s1 = "Open with the question the paper answers, not a recital of the title."
            s2 = "Say what the audience should remember after the talk."
            s3 = "Evidence: %s." % source
            s4 = "Transition: start with the unresolved gap."
        elif kind == "question":
            s1 = "Frame the gap before you state the question, and keep it to one sentence the audience can repeat."
            s2 = "Point to the comparison that prior work did not make."
            s3 = "Evidence: %s." % source
            s4 = "Transition: the next page shows the design that makes the question testable."
        elif kind == "method":
            s1 = "Walk through the comparison and the control, not the reagent list."
            if numbers:
                s2 = "The design sets %s; explain why that makes the effect interpretable." % numbers
            else:
                s2 = "Make clear what was varied and what was held fixed."
            s3 = "Evidence: %s." % source
            s4 = "Transition: go to the primary readout."
        elif kind == "table":
            s1 = "Use the table as a check on the figure, not as a second story."
            if numbers:
                s2 = "Point to the row that carries the claim and read only its key value: %s." % numbers
            else:
                s2 = "Point to the row that carries the claim and read only its key value."
            s3 = "Evidence: %s." % source
            s4 = "Transition: confirm the result, then mark the boundary."
        elif kind == "result":
            if label:
                s1 = "Let the audience read %s before you speak, then point to the comparison that carries the claim." % label
            else:
                s1 = "Start with the claim, then point to the result that supports it."
            if numbers:
                s2 = "Explain the key values (%s); state direction, size and condition, not just significance." % numbers
            else:
                s2 = "State the direction and size of the effect, not just significance."
            s3 = "Evidence: %s." % source
            s4 = _en_transition(next_kind, "result")
        elif kind == "limitation":
            s1 = "Name the boundary before the conclusion."
            s2 = "Say which claim is supported and what remains open."
            s3 = "Evidence: %s." % source
            s4 = "Transition: return to the opening question."
        elif kind == "conclusion":
            s1 = "Answer the opening question in one sentence and keep the scope."
            s2 = "Restate the effect size, but do not introduce a new result."
            s3 = "Evidence: %s." % source
            s4 = "Close here; the next step belongs to the paper's own follow-up."
        else:
            s1 = "Explain where this page sits in the argument."
            s2 = "Point to the evidence; do not repeat the title."
            s3 = "Evidence: %s." % source
            s4 = _en_transition(next_kind, kind)
    return " ".join([x for x in (s1, s2, s3, s4) if x])


def _en_transition(next_kind, current_kind=""):
    if next_kind == "limitation":
        return "Transition: the next page marks the boundary of the claim."
    if next_kind == "conclusion":
        return "Transition: return to the opening question."
    if next_kind == "table":
        return "Transition: use the table to check the figure."
    if next_kind == "result":
        return "Transition: the next page adds another line of evidence."
    if next_kind == "method":
        return "Transition: the next page shows how the design works."
    if next_kind == "question":
        return "Transition: the next page states the question."
    return "Transition: carry this claim into the next page."


def _zh_transition(next_kind, current_kind=""):
    if next_kind == "limitation":
        return "转场：下一页看证据的边界。"
    if next_kind == "conclusion":
        return "转场：回到开场的问题。"
    if next_kind == "table":
        return "转场：用表格核对这个结果。"
    if next_kind == "result":
        return "转场：下一页再增加一条证据。"
    if next_kind == "method":
        return "转场：下一页看方法如何工作。"
    if next_kind == "question":
        return "转场：下一页给出研究问题。"
    return "转场：把这个判断带到下一页。"


# ---------------------------------------------------------------------------
# plan assembly
# ---------------------------------------------------------------------------

def _source_for(records, lang, label="", section=""):
    pages = _pages(records) or [1]
    return _locator(pages, lang, label=label, section=section)


def _make_bullets(records, used, exclude_text="", max_bullets=3, max_words=16, title=""):
    out = []
    seen = set()
    for r in records:
        key = norm_space(r["text"]).lower()
        if key in used or key in seen:
            continue
        if exclude_text and norm_match(r["text"]) == norm_match(exclude_text):
            continue
        b = _shorten_to_words(r["text"], max_words)
        if not b or _word_count(b) < 3:
            continue
        out.append({"text": b, "evidence": _locator([r["page"]], "en", section=_section_label([r]))})
        seen.add(key)
        if len(out) >= max_bullets:
            break
    return out


def _make_slide(kind, title, claim, source, bullets=None, layout="Title and Content", notes=None, figure=None, table=None):
    return {
        "id": "s1",
        "kind": kind,
        "layout": layout,
        "title": title,
        "claim": claim,
        "bullets": bullets or [],
        "figure": figure,
        "table": table,
        "source": source,
        "notes": notes or "",
    }


def _page_order(slide):
    m = re.search(r"(?:p\.?|第)\s*(\d+)", slide.get("source", ""))
    return int(m.group(1)) if m else 999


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
    if extract.get("status") == "failed" or not (extract.get("title") or extract.get("sections") or extract.get("abstract")):
        return _failed_plan(extract, prepared, constraints, lang)

    all_records = _dedupe(_records(extract))
    abstract_records = _dedupe(_abstract_records(extract))
    if not all_records:
        all_records = abstract_records
    if not all_records:
        return _failed_plan(extract, prepared, constraints, lang)
    intro_records = _filter(all_records, include=("introduction", "background", "related work", "引言", "前言", "研究背景"))
    methods_records = _filter(all_records, include=("method", "methodology", "experimental", "materials", "方法", "材料", "learning", "architecture", "implementation", "network", "model", "framework", "design", "setup", "training", "protocol", "assay"))
    result_records = _filter(all_records, include=("result", "finding", "experiment", "结果"))
    lim_records = _filter(all_records, include=("limitation", "局限", "不足"))
    conc_records = _filter(all_records, include=("conclusion", "结论", "总结"))
    discussion_records = _filter(all_records, include=("discussion", "讨论", "小结"))
    if not lim_records:
        lim_records = [r for r in all_records if re.search(r"limitation|limitations|future work|caveat|remains? unclear|cannot|did not|small sample|仅|局限|不足", r["text"], re.I)]
    if not conc_records:
        conc_records = (abstract_records[-1:] if abstract_records else []) + (discussion_records[-2:] if discussion_records else [])
    if not methods_records:
        methods_records = [r for r in all_records if re.search(r"we (use|used|develop|developed|measure|measured|train|trained|perform|performed)|method|approach|protocol|dataset|sample", r["text"], re.I)]
    if not intro_records:
        intro_records = abstract_records or all_records[:4]
    result_records = _dedupe(_schematic_text_records(extract, result_records))
    result_ranked = sorted(result_records, key=_result_rank, reverse=True)
    claim_pool = _dedupe(_schematic_text_records(extract, result_records + abstract_records + conc_records))
    claim_pool = sorted(claim_pool, key=_result_rank, reverse=True)

    used = set()
    used_claims = set()
    slides = []
    title = extract.get("title") or ("学术汇报" if lang == "zh" else "Academic presentation")
    title_claim = _claim_title(title, 90, kind="title") or _shorten_to_words(title, 14) or title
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
    fig_layout = content_layout

    title_source = "p. 1, title page" if lang != "zh" else "第 1 页，标题页"
    title_slide = _make_slide(
        "title", title_claim, title_claim, title_source, layout=title_layout,
        notes=_notes("title", lang, title_source, title=title_claim),
    )
    title_slide["subtitle"] = subtitle
    slides.append(title_slide)

    # Question / gap
    if target >= 3:
        gap_keywords = ["whether", "remains unclear", "remains unknown", "remains unresolved", "unclear", "unknown", "question", "aim", "investigate", "ask", "gap", "challenge"]
        scored = []
        for r in intro_records + abstract_records:
            score = sum(2.0 for k in gap_keywords if k in r["text"].lower())
            if "?" in r["text"]:
                score += 6.0
            if re.search(r"question arises|we ask whether|whether .* remains", r["text"], re.I):
                score += 3.0
            if re.search(r"\b(?:previous|prior|earlier|few|little)\b", r["text"], re.I):
                score += 0.8
            if _has_number(r["text"]):
                score += 0.3
            scored.append((score, r))
        scored.sort(key=lambda x: -x[0])
        q_recs = [r for _, r in scored[:3]]
        if not q_recs:
            q_recs = (abstract_records or intro_records or all_records)[:2]
        q_title_rec = q_recs[0] if q_recs else None
        q_title = _question_title(q_title_rec["text"]) if q_title_rec else ("研究问题" if lang == "zh" else "Research question")
        q_source = _source_for(q_recs, lang, section=_section_label(q_recs, "Introduction"))
        q_bullets = _make_bullets(q_recs[1:3], used, exclude_text=q_title_rec["text"] if q_title_rec else "", max_bullets=2)
        slides.append(_make_slide(
            "question", q_title, _claim_clean(q_title_rec["text"]) if q_title_rec else q_title,
            q_source, bullets=q_bullets, layout=content_layout,
            notes=_notes("question", lang, q_source, next_kind="method"),
        ))
        for r in q_recs:
            used.add(norm_space(r["text"]).lower())
        if q_title_rec:
            used_claims.add(norm_space(q_title_rec["text"]).lower())

    # Method + optional schematic
    method_slide = None
    if target >= 5:
        method_claim_records = sorted(methods_records, key=_method_rank, reverse=True)
        if not method_claim_records:
            method_claim_records = _dedupe(abstract_records + all_records)[:4]
        m_recs = method_claim_records[:4]
        method_title_pool = _dedupe(abstract_records + methods_records + intro_records)
        m_title = _method_title(method_title_pool, lang) or ("方法" if lang == "zh" else "Approach")
        m_claim_rec = m_recs[0] if m_recs else None
        m_claim = _claim_clean(m_claim_rec["text"])[:240] if m_claim_rec else m_title
        m_bullets = _make_bullets(m_recs[1:4], used, exclude_text=m_claim_rec["text"] if m_claim_rec else "", max_bullets=3)
        m_source = _source_for(m_recs, lang, section=_section_label(m_recs, "Methods"))
        fig = None
        schematic = _pick_schematic(extract, m_recs, m_title)
        if schematic is not None:
            sf = _figure_dict(schematic, work, lang)
            fig = sf
            fsrc = _locator([int(schematic.get("page", 1))], lang, label=schematic.get("label", ""))
            m_source = m_source + "; " + fsrc
            if len(m_bullets) > 2:
                m_bullets = m_bullets[:2]
        method_slide = _make_slide(
            "method", m_title, m_claim, m_source, bullets=m_bullets,
            layout=(two_layout if fig and m_bullets else content_layout if not fig else two_layout),
            figure=fig,
            notes=_notes("method", lang, m_source, label=(fig or {}).get("label", ""), numbers=_numbers_phrase([m_title] + [b["text"] for b in m_bullets])),
        )
        slides.append(method_slide)
        for r in m_recs:
            used.add(norm_space(r["text"]).lower())
        if m_claim_rec:
            used_claims.add(norm_space(m_claim_rec["text"]).lower())

    # Results
    results_needed = 0
    if target >= 6:
        # A deck without a limitation page has one more slot for evidence.
        fixed = 5 if lim_records else 4
        results_needed = min(max(0, target - fixed), 5)
    elif target in (4, 5):
        results_needed = 1
    if results_needed:
        results = _build_results(
            extract, template_info, lang, work, results_needed, used, used_claims,
            result_records, claim_pool, result_ranked, two_layout, fig_layout, content_layout,
            _dedupe(abstract_records + intro_records + methods_records + discussion_records + result_records),
        )
        slides.extend(results)

    # Limitations / conclusion
    lim_slide = None
    if lim_records:
        lim_ranked = sorted(lim_records, key=_result_rank, reverse=True)
        l_recs = lim_ranked[:3]
        l_title = _claim_title(l_recs[0]["text"], 90, kind="limitation") or _shorten_to_words(l_recs[0]["text"], 12)
        l_source = _source_for(l_recs, lang, section="Limitations")
        l_bullets = _make_bullets(l_recs[1:3], used, exclude_text=l_recs[0]["text"], max_bullets=2)
        lim_slide = _make_slide(
            "limitation", l_title, _claim_clean(l_recs[0]["text"])[:240], l_source,
            bullets=l_bullets, layout=content_layout,
            notes=_notes("limitation", lang, l_source, next_kind="conclusion"),
        )
        for r in l_recs:
            used.add(norm_space(r["text"]).lower())
        if target >= 6:
            slides.append(lim_slide)

    include_lim = target in (4, 5)
    if target >= 3:
        c_recs = sorted(conc_records or (abstract_records[-1:] if abstract_records else []), key=_result_rank, reverse=True)
        if not c_recs:
            c_recs = lim_records[:1]
        if c_recs:
            c0 = c_recs[0]
            c_title = _claim_title(c0["text"], 90, kind="conclusion") or _shorten_to_words(c0["text"], 12)
            c_bullets = _make_bullets(c_recs[1:3], used, exclude_text=c0["text"], max_bullets=2)
            if include_lim and lim_slide and not c_bullets:
                c_bullets = lim_slide["bullets"][:2]
            c_records = [c0] + c_recs[1:2]
            c_source = _source_for(c_records, lang, section="Conclusion")
            if include_lim and lim_records:
                c_source = _source_for(c_records + lim_records[:1], lang, section="")
            slides.append(_make_slide(
                "conclusion", c_title, _claim_clean(c0["text"])[:240], c_source,
                bullets=c_bullets, layout=content_layout,
                notes=_notes("conclusion", lang, c_source),
            ))
            for r in c_recs:
                used.add(norm_space(r["text"]).lower())
        else:
            source = _source_for([], lang) if lang != "zh" else "第 1 页"
            slides.append(_make_slide(
                "conclusion", "Take-home message" if lang != "zh" else "结论",
                "The extracted text did not yield a separate conclusion sentence.",
                source, bullets=[], layout=content_layout,
                notes=_notes("conclusion", lang, source),
            ))

    # Fill remaining pages with background/discussion/method detail/extra results.
    slides = _fill_extras(
        slides, target, extract, lang, all_records, intro_records, abstract_records,
        methods_records, result_records, discussion_records, used, used_claims,
        content_layout, two_layout, lim_slide, method_slide,
    )

    # Trim to the fixed budget, preserving title/question/method/conclusion.
    slides = _trim_to_target(slides, target)

    # Assign ids and notes (four sentences, with the actual next page kind).
    for i, s in enumerate(slides, 1):
        s["id"] = "s%d" % i
    for i, s in enumerate(slides):
        next_kind = slides[i + 1]["kind"] if i + 1 < len(slides) else ""
        s["notes"] = _notes(
            s["kind"] if s["kind"] in ("title", "question", "method", "result", "table", "limitation", "conclusion") else ("result" if s["kind"] == "detail" else "question" if s["kind"] == "background" else "result"),
            lang, s["source"], label=(s.get("figure") or {}).get("label", ""),
            numbers=_numbers_phrase([s.get("title", "")] + [b["text"] for b in s.get("bullets", [])] + [((s.get("figure") or {}).get("caption", ""))]),
            next_kind=next_kind, title=s.get("title", ""),
        )

    meta = {
        "title": title_claim,
        "subtitle": subtitle,
        "audience": constraints.get("audience") or "",
        "duration_min": constraints.get("duration_min"),
        "language": lang,
        "slide_count": len(slides),
        "case_id": prepared.get("case_id") or inputs.get("case_id") or "unspecified",
        "template": (prepared.get("template") or {}).get("path") or "",
        "paper": (prepared.get("paper") or {}).get("path") or "",
        "uncertainty": list(dict.fromkeys((extract.get("extraction_limitations") or []) + [
            "Draft titles are cleaned claims; verify each title and note against the paper before formal publication.",
        ])),
        "limitations": list(dict.fromkeys(extract.get("extraction_limitations") or [])),
    }
    return {"schema": "paper2ppt-plan/1.0", "meta": meta, "slides": slides}


def _method_rank(r):
    t = r["text"]
    score = 0.0
    if re.search(r"\bwe\s+(?:used|used|employ|employed|apply|applied|develop|developed|construct|constructed|build|built|design|designed|propose|proposed|present|presented|introduce|introduced)\b", t, re.I):
        score += 4.0
    if re.search(r"\b(?:method|approach|framework|model|assay|protocol|design|setup|dataset|sample|cohort|simulation|architecture)\b", t, re.I):
        score += 1.5
    if re.search(r"\b(?:we\s+(?:compared|measure|measured|tested|analy[sz]ed))\b", t, re.I):
        score += 0.3
    if _has_number(t):
        score += 0.6
    return score


def _method_clause(prefix, obj):
    obj = str(obj or "").strip(" .;:,")
    if not obj:
        return prefix.strip()
    if not re.match(r"^[A-Z]{2,}", obj):
        obj = obj[0].lower() + obj[1:]
    return prefix + obj


def _method_title(records, lang):
    if not records:
        return "方法" if lang == "zh" else "Approach"
    if lang == "zh":
        for r in records:
            s = _clean_inline(r["text"])
            m = re.match(r"^(?:我们|本研究|本文)\s*(?:使用|采用|利用)\s*([^，。；]+)(?:[，。；]\s*(.*))?$", s)
            if m:
                obj = m.group(1).strip()
                dm = re.search(r"([一二三四五六七八九十两\d]+)\s*个?\s*剂量", s)
                t = obj + ("覆盖%s个剂量" % dm.group(1) if dm else "")
                t = _claim_title(t, 90)
                if t:
                    return t
    for r in records:
        s = _clean_inline(r["text"])
        m = re.match(r"^We\s+(used|used|employ|employed|apply|applied|develop|developed|construct|constructed|build|built|design|designed|propose|proposed|present|presented|introduce|introduced)\s+(.+)$", s, flags=re.I)
        if m:
            obj = m.group(2).strip(" .;:,")
            if re.search(r"\bto\s+", obj) and len(obj) > 65:
                obj = re.split(r"\s+to\s+", obj)[0].strip(" .;:,")
            verb = m.group(1).lower()
            if verb in ("used", "use", "employ", "employed", "apply", "applied"):
                prefix = "The study uses "
            elif verb in ("present", "presented", "propose", "proposed", "introduce", "introduced"):
                prefix = "The study presents "
            else:
                prefix = "The study develops "
            cand = _method_clause(prefix, obj)
            if len(cand) > 90:
                continue
            t = _claim_title(cand, 90)
            if t:
                return t
        m = re.match(r"^We\s+(compared|compare)\s+(.+)$", s, flags=re.I)
        if m:
            obj = re.split(r"\s+using\s+|\s+with\s+", m.group(2))[0].strip(" .;:,")
            cand = _method_clause("The study compares ", obj)
            if len(cand) > 90:
                continue
            t = _claim_title(cand, 90)
            if t:
                return t
        m = re.match(r"^We\s+(measured|measure)\s+(.+)$", s, flags=re.I)
        if m:
            obj = re.split(r"\s+at\s+", m.group(2))[0].strip(" .;:,")
            cand = _method_clause("The study measures ", obj)
            if len(cand) > 90:
                continue
            t = _claim_title(cand, 90)
            if t:
                return t
        m = re.match(r"^(.+?)\s+(?:was|were|is|are)\s+(?:used|measured|tested|compared)\b", s, flags=re.I)
        if m:
            cand = _method_clause("The study uses ", m.group(1))
            if len(cand) > 90:
                continue
            t = _claim_title(cand, 90)
            if t:
                return t
    fallback = _claim_title(records[0]["text"], 90, kind="method")
    if fallback:
        return fallback
    return "方法" if lang == "zh" else "Approach"


def _question_title(text):
    s = _claim_clean(text)
    s = _strip_ellipsis(s).rstrip(" .;:,")
    # "Driven by ..., a question arises: Is X?" -> "Is X?"
    if "?" in s and ":" in s:
        tail = s.rsplit(":", 1)[1].strip()
        if "?" in tail:
            s = tail
    if s.endswith("?"):
        return s if len(s) <= 90 else _claim_title(s, 90, kind="question")
    # "Here we investigate whether X" -> "Whether X remains open"
    s2 = re.sub(r"^(?:Here,?\s+)?we\s+(?:investigate|ask|examine|test|explore)\s+(.+)$", r"\1", s, flags=re.I)
    s2 = s2.strip(" .;:,")
    if s2.lower().startswith("whether "):
        if not re.search(r"\b(?:remains?|is|are|was|were)\b", s2, re.I):
            s2 = s2 + " remains an open question"
        s2 = s2[0].upper() + s2[1:]
    elif re.match(r"^whether\b", s2, re.I):
        s2 = s2[0].upper() + s2[1:]
    if not s2:
        s2 = s
    t = _claim_title(s2, 90, kind="question")
    if t:
        return t
    if "whether" in s.lower() and "unclear" in s.lower():
        return _shorten_to_words(s, 14)
    return _shorten_to_words(s, 14) or ("研究问题" if is_cjk(s) else "Research question")


def _figure_dict(f, work, lang="en"):
    label = f.get("label", "")
    caption = _caption_text(f.get("caption", "") or label)
    return {
        "path": relpath(f["path"], work),
        "label": label,
        "caption": caption,
        "source": _locator([int(f.get("page", 1))], lang, label=label),
        "type": "schematic" if f.get("schematic") else "data",
        "provenance": f.get("provenance_hint") or "this_paper",
    }


def _pick_schematic(extract, method_records, method_title):
    schematics = _schematic_candidates(extract)
    if not schematics:
        return None
    method_tokens = _dedupe_tokens(" ".join(r["text"] for r in method_records) + " " + method_title)
    best = None
    best_score = -1.0
    for f in schematics:
        tokens = _dedupe_tokens((f.get("caption", "") + " " + f.get("label", "")))
        score = _overlap(method_tokens, tokens)
        if re.search(r"schematic|workflow|study design|experimental design|architecture|framework|pipeline|building block", f.get("caption", ""), re.I):
            score += 0.15
        if f.get("confidence") == "high":
            score += 0.05
        if score > best_score:
            best = f
            best_score = score
    if best is not None and best_score >= 0.10:
        return best
    return None


def _build_results(extract, template_info, lang, work, needed, used, used_claims,
                   result_records, claim_pool, result_ranked, two_layout, fig_layout, content_layout,
                   fallback_records=None):
    results = []
    table_candidates = _score_tables(extract, claim_pool, used_claims)
    figure_candidates = _score_figures(extract, claim_pool, used_claims, work)
    selected_tables = []
    selected_figures = []
    if table_candidates and needed >= 2:
        selected_tables = [table_candidates[0]]
    remaining_slots = needed - len(selected_tables)
    selected_figures = figure_candidates[:max(0, remaining_slots)]
    # If there are no figures and a table exists, use the table even for one slot.
    if not selected_figures and not selected_tables and table_candidates:
        selected_tables = [table_candidates[0]]

    def future_slots():
        return max(0, needed - len(results) - 1)

    def choose_bullets(records, title_text, limit=2):
        if not records:
            return []
        out = []
        for r in records:
            key = norm_space(r["text"]).lower()
            if key in used:
                continue
            if norm_match(r["text"]) == norm_match(title_text):
                continue
            b = _shorten_to_words(r["text"], 16)
            if not b or _word_count(b) < 3:
                continue
            out.append({"text": b, "evidence": _locator([r["page"]], lang, section=_section_label([r], "Results"))})
            used.add(key)
            if len(out) >= limit:
                break
        return out

    def add_figure(item):
        f = item["obj"]
        label = item["label"]
        claim_rec = item["claim"]
        title_text = None
        claim_text = None
        regex = _entity_regex(label, "figure") if label else ""
        use_claim = bool(
            claim_rec is not None
            and (not regex or re.search(regex, claim_rec["text"], re.I)
                 or (claim_rec in result_records and item["claim_score"] >= 0.50))
        )
        title_claim = claim_rec if use_claim else None
        if use_claim:
            title_text = _claim_title(claim_rec["text"], 90)
            claim_text = _claim_clean(claim_rec["text"])[:240]
            if title_text:
                used.add(norm_space(claim_rec["text"]).lower())
                used_claims.add(norm_space(claim_rec["text"]).lower())
        if not title_text:
            title_text = item["caption_title"]
            claim_text = _caption_text(f.get("caption", "") or label)
        # Supporting bullets: the result sentence that carries the figure, its
        # immediate neighbours in the results narrative, then other label mentions.
        candidates = []
        if title_claim is not None and title_claim in result_records:
            idx = result_records.index(title_claim)
            for offset in (1, -1, 2, -2):
                j = idx + offset
                if 0 <= j < len(result_records):
                    candidates.append(result_records[j])
        for r in result_records:
            if regex and re.search(regex, r["text"], re.I) and r not in candidates:
                candidates.append(r)
        if not candidates:
            cap_tokens = _dedupe_tokens(item["profile"]["caption"])
            for r in result_ranked:
                if _overlap(_dedupe_tokens(r["text"]), cap_tokens) >= 0.18:
                    candidates.append(r)
        # Respect the page budget: keep enough records for future result slides.
        available = len([r for r in result_records if norm_space(r["text"]).lower() not in used and r is not title_claim])
        allow = min(2, max(0, available - future_slots()))
        bullets = choose_bullets(candidates, title_text, limit=allow)
        for b in bullets:
            used.add(norm_space(b["text"]).lower())
        figure = _figure_dict(f, work, lang)
        figure["source"] = _locator([int(f.get("page", 1))], lang, label=label)
        source = figure["source"]
        slide = _make_slide(
            "result", title_text, claim_text, source, bullets=bullets,
            layout=(two_layout if bullets else fig_layout), figure=figure,
            notes=_notes("result", lang, source, label=label,
                         numbers=_numbers_phrase([title_text, claim_text] + [b["text"] for b in bullets])),
        )
        slide["_order"] = int(f.get("page", 1))
        results.append(slide)

    def add_table(item):
        t = item["obj"]
        label = item["label"]
        title_text = item["caption_title"] or _shorten_to_words(t.get("caption", "") or label, 12)
        claim_text = _caption_text(_strip_label_prefix(t.get("caption", "") or label, label))
        use_claim = False
        # Prefer a result claim that the table actually supports over the
        # caption topic.  Skip statements that merely say "summarized in Table".
        table_tokens = item["profile"].get("tokens", set())
        best = None
        best_score = -1.0
        for r in result_records:
            key = norm_space(r["text"]).lower()
            if key in used:
                continue
            if re.search(r"\b(?:summari[sz]ed|shown|listed|reported|presented)\s+in\s+Table\b", r["text"], re.I):
                continue
            if not (_has_number(r["text"]) or re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), r["text"], re.I)):
                continue
            mention = 1.0 if label and re.search(_entity_regex(label, "table"), r["text"], re.I) else 0.0
            score = 3.0 * _overlap(_dedupe_tokens(r["text"]), table_tokens) + 1.5 * mention
            if score > best_score:
                best = r
                best_score = score
        if best_score < 0.12:
            for r in claim_pool:
                key = norm_space(r["text"]).lower()
                if key in used or key in used_claims:
                    continue
                if re.search(r"\b(?:summari[sz]ed|shown|listed|reported|presented)\s+in\s+Table\b", r["text"], re.I):
                    continue
                if not (_has_number(r["text"]) or re.search(r"\b(?:%s)\b" % "|".join(RESULT_VERBS), r["text"], re.I)):
                    continue
                mention = 1.0 if label and re.search(_entity_regex(label, "table"), r["text"], re.I) else 0.0
                score = 3.0 * _overlap(_dedupe_tokens(r["text"]), table_tokens) + 1.5 * mention
                if score > best_score:
                    best = r
                    best_score = score
        if best is not None and best_score >= 0.12:
            candidate = _claim_title(best["text"], 90)
            if candidate:
                title_text = candidate
                claim_text = _claim_clean(best["text"])[:240]
                used.add(norm_space(best["text"]).lower())
                used_claims.add(norm_space(best["text"]).lower())
                use_claim = True
        if not use_claim:
            used_claims.add(norm_space(claim_text).lower())
        candidates = [r for r in result_records if re.search(_entity_regex(label, "table"), r["text"], re.I)] if label else []
        if use_claim:
            bullets = []
        else:
            available = len([r for r in result_records if norm_space(r["text"]).lower() not in used])
            allow = min(2, max(0, available - future_slots()))
            bullets = choose_bullets(candidates, title_text, limit=allow)
            for b in bullets:
                used.add(norm_space(b["text"]).lower())
        table = {
            "label": label,
            "caption": _caption_text(t.get("caption", "") or label),
            "source": _locator([int(t.get("page", 1))], lang, label=label),
            "headers": t.get("headers", []),
            "rows": t.get("rows", []),
        }
        slide = _make_slide(
            "table", title_text, claim_text, table["source"], bullets=bullets,
            layout=content_layout, table=table,
            notes=_notes("table", lang, table["source"], label=label,
                         numbers=_numbers_phrase([title_text, claim_text] + [b["text"] for b in bullets])),
        )
        slide["_order"] = int(t.get("page", 1))
        results.append(slide)

    # Page order matters: assignment of claims and supporting bullets must not
    # let a later figure steal the result sentences that belong to an earlier one.
    for item in sorted(selected_tables + selected_figures, key=lambda x: (x["page"], 0 if x["kind"] == "table" else 1)):
        if item["kind"] == "table":
            add_table(item)
        else:
            add_figure(item)

    # Text-only result pages from remaining result sentences.
    for r in result_ranked:
        if len(results) >= needed:
            break
        key = norm_space(r["text"]).lower()
        if key in used:
            continue
        title_text = _claim_title(r["text"], 90)
        if not title_text:
            title_text = _shorten_to_words(r["text"], 12)
        claim_text = _claim_clean(r["text"])[:240]
        if not title_text:
            continue
        # Supporting bullets, with a reserve for later result pages.
        later = [x for x in result_ranked if norm_space(x["text"]).lower() not in used and x["text"] != r["text"]]
        allow = min(2, max(0, len(later) - future_slots()))
        bullets = []
        used.add(key)
        if allow:
            chosen = sorted(later, key=lambda x: (-_overlap(_dedupe_tokens(x["text"]), _dedupe_tokens(r["text"])), 0))[:allow]
            for x in chosen:
                b = _shorten_to_words(x["text"], 16)
                if b and _word_count(b) >= 3:
                    bullets.append({"text": b, "evidence": _locator([x["page"]], lang, section=_section_label([x], "Results"))})
                    used.add(norm_space(x["text"]).lower())
        # Never leave a title-only text page: on the final result page, fall
        # back to the closest unused sentence in the paper.
        if not bullets and future_slots() == 0:
            base_tokens = _dedupe_tokens(r["text"])
            pool = [x for x in (fallback_records or []) if norm_space(x["text"]).lower() not in used]
            pool.sort(key=lambda x: (-_overlap(_dedupe_tokens(x["text"]), base_tokens), -_result_rank(x)))
            for x in pool[:2]:
                b = _shorten_to_words(x["text"], 16)
                if b and _word_count(b) >= 3:
                    bullets.append({"text": b, "evidence": _locator([x["page"]], lang, section=_section_label([x], "Results"))})
                    used.add(norm_space(x["text"]).lower())
        used_claims.add(key)
        source = _locator([r["page"]], lang, section=_section_label([r], "Results"))
        slide = _make_slide(
            "result", title_text, claim_text, source, bullets=bullets,
            layout=content_layout,
            notes=_notes("result", lang, source, numbers=_numbers_phrase([title_text, claim_text] + [b["text"] for b in bullets])),
        )
        slide["_order"] = int(r.get("page", 1))
        results.append(slide)

    # If still short, add the remaining paper sentences as result pages.
    for r in result_ranked:
        if len(results) >= needed:
            break
        key = norm_space(r["text"]).lower()
        if key in used:
            continue
        title_text = _claim_title(r["text"], 90) or _shorten_to_words(r["text"], 12)
        if not title_text:
            continue
        used.add(key)
        used_claims.add(key)
        source = _locator([r["page"]], lang, section=_section_label([r], "Results"))
        slide = _make_slide(
            "result", title_text, _claim_clean(r["text"])[:240], source, bullets=[],
            layout=content_layout,
            notes=_notes("result", lang, source, numbers=_numbers_phrase([title_text])),
        )
        slide["_order"] = int(r.get("page", 1))
        results.append(slide)

    results.sort(key=lambda s: (s.get("_order", 999), 0 if s.get("figure") else 1 if s.get("table") else 2))
    for s in results:
        s.pop("_order", None)
    return results[:needed]


def _fill_extras(slides, target, extract, lang, all_records, intro_records, abstract_records,
                 methods_records, result_records, discussion_records, used, used_claims,
                 content_layout, two_layout, lim_slide, method_slide):
    if len(slides) >= target:
        return slides
    extras = []
    no_lim = lim_slide is None
    # If there is no limitations page, first add one more result rather than a
    # background page that may merely repeat the question.
    if no_lim:
        for r in sorted(result_records, key=_result_rank, reverse=True):
            if norm_space(r["text"]).lower() in used:
                continue
            title_text = _claim_title(r["text"], 90) or _shorten_to_words(r["text"], 12)
            if not title_text:
                continue
            b = _make_bullets([r], used, max_bullets=1)
            used.add(norm_space(r["text"]).lower())
            src = _locator([r["page"]], lang, section=_section_label([r], "Results"))
            extras.append(_make_slide("result", title_text, _claim_clean(r["text"])[:240], src, bullets=b, layout=content_layout))
            break

    # Background
    bg = [r for r in intro_records + abstract_records if norm_space(r["text"]).lower() not in used]
    bg = sorted(bg, key=_result_rank, reverse=True)
    if bg:
        recs = bg[:3]
        title_text = _claim_title(recs[0]["text"], 90) or _shorten_to_words(recs[0]["text"], 12)
        src = _locator(_pages(recs), lang, section="Introduction")
        bullets = _make_bullets(recs[1:3], used, exclude_text=recs[0]["text"], max_bullets=2)
        extras.append(_make_slide("background", title_text, _claim_clean(recs[0]["text"])[:240], src, bullets=bullets, layout=content_layout))
        for r in recs:
            used.add(norm_space(r["text"]).lower())

    # Discussion
    disc = sorted([r for r in discussion_records if norm_space(r["text"]).lower() not in used], key=_result_rank, reverse=True)
    if disc:
        recs = disc[:3]
        title_text = _claim_title(recs[0]["text"], 90) or _shorten_to_words(recs[0]["text"], 12)
        src = _locator(_pages(recs), lang, section="Discussion")
        bullets = _make_bullets(recs[1:3], used, exclude_text=recs[0]["text"], max_bullets=2)
        extras.append(_make_slide("discussion", title_text, _claim_clean(recs[0]["text"])[:240], src, bullets=bullets, layout=content_layout))
        for r in recs:
            used.add(norm_space(r["text"]).lower())

    # Method detail
    md = sorted([r for r in methods_records if norm_space(r["text"]).lower() not in used], key=_method_rank, reverse=True)
    if md:
        recs = md[:3]
        title_text = _method_title(recs, lang) or _shorten_to_words(recs[0]["text"], 12)
        src = _locator(_pages(recs), lang, section="Methods")
        bullets = _make_bullets(recs[1:3], used, exclude_text=recs[0]["text"], max_bullets=2)
        extras.append(_make_slide("method", title_text, _claim_clean(recs[0]["text"])[:240], src, bullets=bullets, layout=content_layout))
        for r in recs:
            used.add(norm_space(r["text"]).lower())

    # Extra result / detail pages from everything else.
    for r in sorted(all_records, key=_result_rank, reverse=True):
        if norm_space(r["text"]).lower() in used:
            continue
        title_text = _claim_title(r["text"], 90) or _shorten_to_words(r["text"], 12)
        if not title_text:
            continue
        used.add(norm_space(r["text"]).lower())
        src = _locator([r["page"]], lang, section=_section_label([r], "Discussion"))
        extras.append(_make_slide("detail", title_text, _claim_clean(r["text"])[:240], src, bullets=[], layout=content_layout))

    insert_at = max(1, len(slides) - 1)
    while len(slides) < target and extras:
        slides.insert(insert_at, extras.pop(0))
        insert_at += 1
    return slides


def _trim_to_target(slides, target):
    if len(slides) <= target:
        return slides
    if target <= 1:
        return slides[:1]
    title = slides[0]
    conclusion = slides[-1]
    if target == 2:
        return [title, conclusion]
    if target == 3:
        q = [s for s in slides if s.get("kind") == "question"][:1]
        return [title] + q + [conclusion]
    if target == 4:
        q = [s for s in slides if s.get("kind") == "question"][:1]
        r = [s for s in slides if s.get("kind") in ("result", "table")][:1]
        return [title] + q + r + [conclusion]
    if target == 5:
        q = [s for s in slides if s.get("kind") == "question"][:1]
        m = [s for s in slides if s.get("kind") == "method"][:1]
        r = [s for s in slides if s.get("kind") in ("result", "table")][:1]
        return [title] + q + m + r + [conclusion]
    keep = [s for s in slides if s.get("kind") in ("title", "question", "method", "limitation", "conclusion")]
    results = [s for s in slides if s.get("kind") in ("result", "table")]
    others = [s for s in slides if s not in keep and s not in results]
    need = max(0, target - len(keep))
    out = keep[:]
    out.extend(results[:need])
    if len(out) < target:
        out.extend(others[:target - len(out)])
    return out[:target]


def _failed_plan(extract, prepared, constraints, lang):
    title = "Source paper could not be extracted"
    limitation = "; ".join((extract or {}).get("extraction_limitations") or ["No extractable paper text was available."])
    slides = [{
        "id": "s1", "kind": "title", "title": title, "subtitle": "No readable paper content",
        "claim": "The paper source could not be read, so no scientific claim is made here.",
        "source": "not available", "bullets": [],
        "notes": "Report the extraction failure and ask for a text-layer PDF or a readable copy. Do not invent paper content.",
    }]
    return {
        "schema": "paper2ppt-plan/1.0",
        "meta": {
            "title": title, "subtitle": "No readable paper content",
            "audience": (constraints or {}).get("audience") or "",
            "duration_min": (constraints or {}).get("duration_min"),
            "language": lang, "slide_count": 1,
            "case_id": (prepared or {}).get("case_id") or "unspecified",
            "template": (prepared.get("template") or {}).get("path") or "",
            "paper": (prepared.get("paper") or {}).get("path") or "",
            "uncertainty": [limitation], "limitations": [limitation],
        },
        "slides": slides,
    }


# ---------------------------------------------------------------------------
# CLI and self-test
# ---------------------------------------------------------------------------

def write_draft(work, out=None, slides=None, force=False):
    plan = draft_plan(work, slides)
    out_path = Path(out) if out else Path(work) / "deck.plan.json"
    if out_path.exists() and not force:
        alt = Path(work) / "deck.plan.generated.json"
        save_json(alt, plan)
        return alt, plan
    save_json(out_path, plan)
    return out_path, plan


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        work = ensure_dir(Path(d) / "work")
        extract = {
            "status": "complete", "language": "en", "title": "A synthetic title", "authors": "A. Author", "doi": "",
            "abstract": "Whether the signal rises with dose remains unclear. Here we investigate this question. Here we show that the signal increases by 12.5% at 10 uM.",
            "page_count": 4,
            "sections": [
                {"title": "Abstract", "page": 1, "segments": [{"page": 1, "text": "Whether the signal rises with dose remains unclear. Here we investigate this question. Here we show that the signal increases by 12.5% at 10 uM."}]},
                {"title": "Introduction", "page": 1, "segments": [{"page": 1, "text": "Whether the signal rises with dose remains unclear. Previous work used a single dose."}]},
                {"title": "Methods", "page": 2, "segments": [{"page": 2, "text": "We used a controlled assay in three cell lines. Each dose has six samples. We compared treated and control groups using a two-sided test."}]},
                {"title": "Results", "page": 2, "segments": [{"page": 2, "text": "The signal increased by 12.5% at 10 uM compared with vehicle (Figure 1). At 20 uM the signal reached 5.1-fold over baseline."}]},
                {"title": "Limitations", "page": 3, "segments": [{"page": 3, "text": "This study is limited to three cell lines. Future work should test other models."}]},
                {"title": "Conclusion", "page": 4, "segments": [{"page": 4, "text": "The signal rises with dose in the tested cell lines."}]},
            ],
            "figures": [], "tables": [], "captions": [], "extraction_limitations": [],
        }
        save_json(work / "extract.json", extract)
        save_json(work / "prepared.json", {"case_id": "self", "constraints": {"slide_count": 8}, "template": {}, "paper": {}})
        save_json(work / "inputs.json", {"constraints": {"slide_count": 8}})
        save_json(work / "template.json", {"recommended": {}})
        plan = draft_plan(work)
        assert len(plan["slides"]) == 8, len(plan["slides"])
        for s in plan["slides"]:
            assert s.get("source")
            assert len(s["title"]) <= 90, (s["title"], len(s["title"]))
            assert "..." not in s["title"]
            assert len(s.get("bullets", [])) <= 4
            for b in s.get("bullets", []):
                assert _word_count(b["text"]) <= 16, (b["text"], _word_count(b["text"]))
            assert 2 <= _sentence_count(s["notes"]) <= 4, (s["notes"], _sentence_count(s["notes"]))
        assert any("12.5" in s["title"] for s in plan["slides"])
    print("academic_draft self-test: PASS")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Automatic academic slide-plan drafting (quality-first extractive mode).")
    parser.add_argument("--work", help="work directory from prepare")
    parser.add_argument("--out", help="optional plan output path")
    parser.add_argument("--slides", type=int, help="override slide count")
    parser.add_argument("--force", action="store_true", help="overwrite an existing plan")
    parser.add_argument("--self-test", action="store_true", help="run built-in checks and exit")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    args = parser.parse_args(argv)
    if args.version:
        print("%s %s" % (TOOL_NAME, VERSION))
        return 0
    if args.self_test:
        return selftest()
    if not args.work:
        parser.error("--work is required")
    path, plan = write_draft(args.work, args.out, args.slides, args.force)
    print("Wrote draft plan: %s (%d slides)" % (path, len(plan["slides"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
