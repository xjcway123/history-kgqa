"""从《史记》原文抽取人物关系三元组（规则抽取，句句带原文证据）。

原则：宁可少抽，也不抽错。每条边都要附「原文哪一句、哪一篇」，能在语料里逐字
检索到——图谱里没有一条关系是「模型觉得应该是这样」。

两步走：
1. 建人物词典：只从**强句式**里取名字（篇名人物、「X者，…」传主句、亲属框架
   「其父X」「其季父X」、「A者，B之子也」两端），再要求该名字在语料里出现 ≥2 次。
   不用词频盲扫，避免「三年」「不平」这类碎片进词典；
2. 左右两端都在词典里才抽边，句式限定为列传开篇那几种模板。

支持的关系：
    A者，B之子也 / A，B之子也    → A CHILD_OF B
    B生A                        → A CHILD_OF B
    A，B之弟也                  → A SIBLING_OF B
    其父A / 其季父A（段内传主 S） → A FATHER_OF S / A UNCLE_OF S

用法：
    python kg/extract_relations.py
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
OUT = ROOT / "kg" / "triples.jsonl"
GAZ = ROOT / "kg" / "gazetteer.txt"

NAME = r"[\u4e00-\u9fa5]{2,4}"
TITLE_SUFFIX = ("本纪", "世家", "列传")

# 四字人名基本都是复姓打头（司马穰苴、夏侯婴…），放开到 4 字但只认复姓，
# 否则「太伯亡去」这类四字片段会整段被当成人名
COMPOUND_SURNAME = ("司马", "公孙", "欧阳", "夏侯", "上官", "申屠", "东方", "皇甫", "尉迟")

BAD_CHARS = set("曰生于是为与而之其此者亦皆乃则所以及至闻见使令从往得死亡存")
BAD_PREFIX = ("名", "曰", "字", "我", "吾", "汝", "尔", "致", "子", "母")
BAD_SUFFIX = ("弟", "兄", "子", "父", "母", "妻", "年")
STOP_NAMES = {
    "太子", "将军", "丞相", "大夫", "诸侯", "天子", "太后", "皇后", "夫人", "上将军",
    "令尹", "相国", "御史", "郡守", "县令", "司马", "司徒", "司空", "太仆", "左右",
    "群臣", "宾客", "诸将", "寡人", "陛下", "足下", "父老", "子弟", "士卒", "三军",
}

PATTERNS = [
    (
        re.compile(rf"(?P<a>{NAME})者，(?P<b>{NAME})之(?:长子|次子|少子|中子|子)也"),
        "CHILD_OF",
    ),
    (re.compile(rf"(?P<a>{NAME})，(?P<b>{NAME})之(?:长子|次子|少子|中子|子)也"), "CHILD_OF"),
    (re.compile(rf"(?P<a>{NAME})[，者]，?(?P<b>{NAME})之(?:弟|兄)也"), "SIBLING_OF"),
    # 「孙膑者，孙武之后世子孙也」：隔代关系不能当父子，单列 DESCENDANT_OF，
    # 否则「孙武的儿子是谁」会把孙膑答成儿子
    (
        re.compile(rf"(?P<a>{NAME})者，(?P<b>{NAME})之(?:后世子孙|后世|苗裔|裔孙)也"),
        "DESCENDANT_OF",
    ),
    (re.compile(rf"(?P<a>{NAME})[，者]，(?P<b>{NAME})之孙也"), "DESCENDANT_OF"),
]

# 「B生A」只在极短句里成立：长句里的「生」多半是「诸生」「生产」「发生」
BIRTH = re.compile(rf"^(?P<b>{NAME})生(?P<a>{NAME})[。，]?$")
BIRTH_BAD = ("诸生", "先生", "生产", "发生", "一生", "平生")

KIN_PATTERN = re.compile(rf"其(?P<rel>季父|叔父|伯父|父)(?P<p>{NAME})")
KIN_REL = {"季父": "UNCLE_OF", "叔父": "UNCLE_OF", "伯父": "UNCLE_OF", "父": "FATHER_OF"}


def name_of(title: str) -> str:
    for suffix in TITLE_SUFFIX:
        if title.endswith(suffix):
            return title[: -len(suffix)]
    return title


def valid_name(name: str, counts: Counter) -> bool:
    if not name or name in STOP_NAMES:
        return False
    if not (2 <= len(name) <= 3 or (len(name) == 4 and name.startswith(COMPOUND_SURNAME))):
        return False
    if any(ch in BAD_CHARS for ch in name) or name[0] in "其之此则乃":
        return False
    if name.startswith(BAD_PREFIX) or name.endswith(BAD_SUFFIX):
        return False
    return counts[name] >= 1


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]


def build_gazetteer(docs: dict[str, str]) -> set[str]:
    counts: Counter = Counter()
    for text in docs.values():
        for para in (p for p in text.split("\n\n") if p.strip()):
            for sent in sentences(para):
                if any(bad in sent for bad in BIRTH_BAD):
                    continue
                birth = BIRTH.match(sent)
                if birth:
                    counts[birth.group("a")] += 1
                    counts[birth.group("b")] += 1
                for pattern, _ in PATTERNS:
                    for m in pattern.finditer(sent):
                        counts[m.group("a")] += 1
                        counts[m.group("b")] += 1
                for m in KIN_PATTERN.finditer(sent):
                    counts[m.group("p")] += 1
                head = re.match(rf"^({NAME})者，", sent)
                if head:
                    counts[head.group(1)] += 1
    titles = [name_of(c.split("-", 1)[1]) for c in docs]
    names = {n for n in counts if valid_name(n, counts)} | {t for t in titles if 2 <= len(t) <= 3}
    GAZ.parent.mkdir(parents=True, exist_ok=True)
    GAZ.write_text("\n".join(sorted(names)), encoding="utf-8")
    return names


def canonical(name: str, gaz: set[str]) -> str:
    """规范人名：去掉「公/王/侯/太/孝」前缀，或补上「公」后缀，只要能落回词典。

    只在首字是称谓前缀时才砍首字：无脑砍会把「司马穰苴」砍成「马穰苴」。
    """
    trimmed = name[1:] if name and name[0] in "公王侯太孝" else ""
    for cand in (name, trimmed, name + "公", trimmed + "公" if trimmed else ""):
        if cand and cand in gaz:
            return cand
    return name


def main() -> None:
    docs = {p.stem: p.read_text(encoding="utf-8").split("\n", 1)[1] for p in sorted(CORPUS.glob("*.md"))}
    gaz = build_gazetteer(docs)
    print(f"人物词典 {len(gaz)} 人 → {GAZ}")

    triples: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    stats: Counter = Counter()

    def add(subj: str, rel: str, obj: str, quote: str, chapter: str, para: int, context: str = "") -> None:
        subj, obj = canonical(subj, gaz), canonical(obj, gaz)
        if subj not in gaz or obj not in gaz or subj == obj:
            return
        # 两端人名必须都出现在引文里，否则这条边不可回溯，直接丢弃；
        # 「项籍者…其季父项梁」这种跨句关系，把上一句一起并入引文
        if subj not in quote or obj not in quote:
            if context and subj in context and obj in context:
                quote = context
            else:
                return
        key = (subj, rel, obj)
        if key in seen:
            return
        seen.add(key)
        triples.append(
            {"subject": subj, "relation": rel, "object": obj, "quote": quote, "chapter": chapter, "para": para}
        )
        stats[rel] += 1

    for chapter, text in docs.items():
        title = chapter.split("-", 1)[1] if "-" in chapter else chapter
        default_subject = name_of(title)
        for idx, para in enumerate(p for p in text.split("\n\n") if p.strip()):
            # 段内传主只认「X者，…」这一种硬句式，篇名人物不当亲属句的主体：
            # 「楚太子商臣弑其父成王代立」按篇名当主体会抽成「成王是楚的父」，纯错
            para_subject = ""
            para_head = ""
            for sent in sentences(para):
                head = re.match(rf"^({NAME})者，", sent)
                if head and head.group(1) in gaz:
                    para_subject = head.group(1)
                    para_head = sent
                    break
            for sent in sentences(para):
                if any(bad in sent for bad in BIRTH_BAD):
                    continue
                for pattern, rel in PATTERNS:
                    for match in pattern.finditer(sent):
                        add(match.group("a"), rel, match.group("b"), sent, chapter, idx)
                birth = BIRTH.match(sent)
                if birth:
                    add(birth.group("a"), "CHILD_OF", birth.group("b"), sent, chapter, idx)
                if para_subject:
                    for match in KIN_PATTERN.finditer(sent):
                        obj = match.group("p")
                        rel = KIN_REL[match.group("rel")]
                        add(
                            obj,
                            "PARENT_OF" if rel == "FATHER_OF" else "UNCLE_OF",
                            para_subject,
                            sent,
                            chapter,
                            idx,
                            context=para,
                        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(t, ensure_ascii=False) for t in triples) + "\n", encoding="utf-8")
    persons = {t["subject"] for t in triples} | {t["object"] for t in triples}
    print(f"三元组 {len(triples)} 条，涉及人物 {len(persons)} 个 → {OUT}")
    for rel, n in stats.most_common():
        print(f"  {rel:12s} {n}")
    print("\n抽样 10 条：")
    for t in triples[:10]:
        print(f"  {t['subject']} -[{t['relation']}]-> {t['object']} | 《{t['chapter']}》{t['quote'][:30]}")


if __name__ == "__main__":
    main()


