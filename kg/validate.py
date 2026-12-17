"""确定性校验器：LLM 只负责「提候选」，能不能进图谱由这里说了算。

四条硬规则（任何一条不满足就丢弃）：
1. quote 必须逐字出现在对应篇的语料里（不是「大致一样」，是 `in` 判定）；
2. subject 与 object 都必须出现在 quote 里（否则这条边没有原文支撑）；
3. relation 必须在白名单内；
4. 两个名字都必须是 2–5 个汉字，且不是「之/其/是」这类虚词开头，且不在停用表里。

用法（脚本内 import）：
    from kg.validate import Corpus, validate_triple
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"

RELATIONS = {
    "CHILD_OF",      # A 是 B 的孩子
    "PARENT_OF",     # A 是 B 的父母
    "SIBLING_OF",    # A 与 B 同辈（兄弟/姐妹）
    "UNCLE_OF",      # A 是 B 的叔父/季父/伯父
    "GRANDPARENT_OF",  # A 是 B 的祖父/祖母
}

NAME_RE = re.compile(r"^[\u4e00-\u9fa5]{2,5}$")
# 上古单字名（尧舜禹鲧契稷益等）在《史记》里合法，单独放行，其余单字名一律拒
SINGLE_OK = {"尧", "舜", "禹", "鲧", "契", "稷", "益", "羿", "汤", "发", "启", "癸", "桀", "纣"}
BAD_HEAD = ("之", "其", "是", "此", "则", "乃", "而", "以", "为", "所")
STOP = {
    "三年", "元年", "诸生", "先生", "天下", "诸侯", "百姓", "群臣", "太子", "王后",
    "公子", "将军", "丞相", "御史", "大夫", "元年", "正月", "二世", "始皇",
}


@dataclass
class Corpus:
    docs: dict[str, str]

    @classmethod
    def load(cls) -> "Corpus":
        return cls({p.stem: p.read_text(encoding="utf-8") for p in sorted(CORPUS.glob("*.md"))})

    def contains(self, chapter: str, quote: str) -> bool:
        text = self.docs.get(chapter, "")
        return bool(quote) and quote in text


def _ok_name(name: str) -> bool:
    if len(name or "") == 1:
        return name in SINGLE_OK
    if not NAME_RE.match(name or ""):
        return False
    if name.startswith(BAD_HEAD) or name in STOP:
        return False
    return True


def validate_triple(triple: dict, corpus: Corpus) -> tuple[bool, str]:
    subj = (triple.get("subject") or "").strip()
    obj = (triple.get("object") or "").strip()
    rel = (triple.get("relation") or "").strip().upper()
    quote = (triple.get("quote") or "").strip()
    chapter = (triple.get("chapter") or "").strip()

    if rel not in RELATIONS:
        return False, f"关系不在白名单：{rel}"
    if not _ok_name(subj) or not _ok_name(obj):
        return False, f"名字不合规：{subj}/{obj}"
    if subj == obj:
        return False, "两端同名"
    if not corpus.contains(chapter, quote):
        return False, "引文不在该篇语料里"
    if subj not in quote:
        return False, f"主体「{subj}」不在引文里"
    if obj not in quote:
        return False, f"客体「{obj}」不在引文里"
    return True, ""


def main() -> None:
    """自检：把 kg/triples*.jsonl 全过一遍校验器，报告通过率。"""
    import json

    corpus = Corpus.load()
    for path in sorted(ROOT.glob("kg/triples*.jsonl")):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        bad = [(r, validate_triple(r, corpus)) for r in rows]
        fails = [(r, why) for r, (ok, why) in bad if not ok]
        print(f"{path.name}: {len(rows)} 条，通过 {len(rows) - len(fails)}，不通过 {len(fails)}")
        for r, why in fails[:8]:
            print(f"  ! {r.get('subject')}-{r.get('relation')}-{r.get('object')}：{why}")


if __name__ == "__main__":
    main()
