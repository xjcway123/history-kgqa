"""人物年表：把某个人出场、且原文明确写了纪年的句子，按公元年排成一条线。

只做「摘句 + 排序 + 换算」，不推断任何原文没写的年份：
- 句子必须同时含这个人（含别名）和一个**明确纪年**（「二世元年」「汉五年」这种带朝代/帝号的）；
- 句首裸纪年（「五年，…」）不取——同一篇里可能秦纪年、汉纪年并存，排年表时错一位就整条乱；
- 公元年是换算结果，界面上与原文分开标注，不当成原文。

语料仍是 Gutenberg #24226 的 118 篇正文，逐句来自原文，没有一句是生成的。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from kbqa.aliases import candidates
from kbqa.era import find_era

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
HEADER = re.compile(r"^#\s*(?P<title>.+)$", re.M)
SENT_SPLIT = re.compile(r"(?<=[。！？])")


@lru_cache(maxsize=1)
def _chapters() -> list[tuple[str, str, str]]:
    """[(doc_id, 篇名, 正文)]，正文是去掉标题行后的原文。"""
    out: list[tuple[str, str, str]] = []
    for path in sorted(CORPUS.glob("*.md")):
        raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        match = HEADER.search(raw)
        title = match.group("title").strip() if match else path.stem
        body = "\n".join(line for line in raw.splitlines() if not line.startswith("# "))
        out.append((path.stem, title, body))
    return out


def person_timeline(name: str, limit: int = 40) -> list[dict]:
    """返回 [{'bce', 'era', 'chapter', 'doc_id', 'sentence'}]，按公元年升序。"""
    names = candidates(name) or [name]
    names = [n for n in dict.fromkeys(names) if n and len(n) >= 2]
    if not names:
        return []
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for doc_id, title, body in _chapters():
        for sentence in SENT_SPLIT.split(body):
            text = re.sub(r"\s+", "", sentence)
            if len(text) < 6 or not any(n in text for n in names):
                continue
            found = find_era(text)
            if not found:
                continue
            era, bce = found
            key = (doc_id, text)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                {"bce": bce, "era": era, "chapter": title, "doc_id": doc_id, "sentence": text}
            )
    rows.sort(key=lambda row: (row["bce"], row["chapter"]))
    return rows[:limit]
