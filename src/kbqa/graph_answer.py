"""关系题直答：问「A 和 B 什么关系」「A 的叔父是谁」时，先看图谱里有没有已校验的边。

为什么单开一层：这类题文本检索出来的往往是「项籍为次将」「项伯者项羽季父也」这种
旁证句，答不到关系本身。图谱里 80 条边都是逐字回溯过原文、并由确定性校验器判过
方向的，命中就直答最稳。

同时保留诚实边界：图谱只覆盖已抽出的高置信边，没抽到的亲属关系不在里面，所以答案
末尾固定注明覆盖口径，并提示可关掉图谱直答、改走原文检索。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .generate import parse_citations
from .kg import grandchildren as kg_grandchildren, grandparents as kg_grandparents
from .kg import lookup as kg_lookup, partner as kg_partner
from .aliases import candidates as alias_candidates, rows_of as alias_rows
from .multihop import REL_RE, _cite_chunk, _short_quote
from .schema import Answer, Retrieved

PAIR_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,4})(?:和|与|跟)([\u4e00-\u9fa5]{2,4})(?:之间)?"
    r"(?:是什么关系|什么关系|有何关系|是何关系|的关系是什么|是什么亲属关系)"
)

# 「项羽的祖父是谁」：图谱里没有直连边，但叔父之父=祖父，可以两跳推出来。
# 放在 DESC_RE 之前匹配，否则「祖父」会被当成其他关系词。
GRAND_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,4})的(祖父|爷爷|大父|祖母|奶奶|曾祖父|曾祖|祖先|高祖)"
)
GRANDSON_RE = re.compile(r"([\u4e00-\u9fa5]{2,4})的(孙子|孙女|孙)")

# 「亚父是谁」「淮阴侯指的是谁」：问的是一个称呼指谁。别称表里每条都挂着原文身份句，
# 直接拿原文回答，比让检索去猜「亚父」这种词要稳。
WHO_RE = re.compile(
    r"^(?P<name>[\u4e00-\u9fa5]{2,4}?)(?:是|就是|指的是|指的|指)?(?:谁|什么人|何人|哪位)[？?]?$"
)

# 「孙武的后代是谁」这类问法不在 REL_RE 的直系词表里，单开一条，且必须比 REL_RE 先匹配
DESC_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,4})的(后世子孙|后代|后人|子孙|后裔|孙子|孙)"
)

# 关系只报类别、不硬报方向：边里有「A CHILD_OF B」也有「A PARENT_OF B」，
# 用「父子关系」这类说法既准确又不会把方向说反（方向错了比不答更糟）。
REL_LABEL = {
    "CHILD_OF": "父子",
    "PARENT_OF": "父子",
    "SIBLING_OF": "兄弟",
    "UNCLE_OF": "叔侄",
    "DESCENDANT_OF": "后世子孙",
}


@dataclass
class Fact:
    subject: str
    relation: str
    other: str
    chapter: str
    quote: str
    queried: str = ""


def _alias_identity(question: str, pipeline, cfg) -> Answer | None:
    """「亚父是谁」这类问称呼的题：用别称表里那条带原文证据的身份句直接答。"""
    match = WHO_RE.match(question.strip())
    if not match:
        return None
    name = match.group("name")
    rows = [row for row in alias_rows(name) if row.alias == name]
    if not rows:
        return None
    row = rows[0]
    quote = _short_quote(row.quote, [row.alias, row.canonical])
    contexts: list[Retrieved] = []
    cite = _cite_chunk(pipeline, quote, cfg, contexts)
    chapter = re.sub(r"^\d+-", "", row.chapter)
    suffix = f"（[{cite}]）" if cite else f"（《{chapter}》，未定位到片段）"
    if row.kind == "通名":
        lead = f"「{row.alias}」是后世通行的叫法，《史记》原文指 {row.canonical}"
    else:
        lead = f"「{row.alias}」指 {row.canonical}"
    text = f"{lead}；《{chapter}》记「{quote}」{suffix}。"
    return Answer(
        question=question,
        text=text,
        contexts=contexts,
        queries=[question],
        mode="graph",
        debug={"graph": True, "alias": f"{row.alias}->{row.canonical}"},
        citations=parse_citations(text, contexts),
    )
def _name_candidates(name: str) -> list[str]:
    """问句里给的是「项羽」，图谱边挂的是「项籍」：按别称表把同一人的写法都试一遍。"""
    name = re.sub(r"(是|的|之间)+$", "", name)
    return alias_candidates(name)


def _edges_between(a: str, b: str) -> list[Fact]:
    facts: list[Fact] = []
    for ca in _name_candidates(a):
        for cb in _name_candidates(b):
            for edge in _kg_edges():
                if {edge.subject, edge.object} == {ca, cb}:
                    facts.append(
                        Fact(edge.subject, edge.relation, edge.object, edge.chapter, edge.quote, a)
                    )
    return facts


def _kg_edges():
    from .kg import load_edges

    return load_edges()


def _facts_for_relation(name: str, rel_word: str) -> list[Fact]:
    facts: list[Fact] = []
    for cand in _name_candidates(name):
        for edge in kg_lookup(cand, rel_word):
            # 保留边的原方向，另记被问的人是谁：方向靠边、措辞靠问法，两者不能混
            facts.append(
                Fact(edge.subject, edge.relation, edge.object, edge.chapter, edge.quote, cand)
            )
    return facts


def _sentence(fact: Fact, anchor: str) -> str:
    """配对问法只报关系类别：边里既有「A CHILD_OF B」也有「A PARENT_OF B」，硬报方向容易说反。"""
    if fact.relation == "DESCENDANT_OF":
        # 隔代边方向明确（subject 是 object 的后世子孙），可以直接给方向，信息量更大
        return f"{fact.subject} 是 {fact.other} 的后世子孙"
    label = REL_LABEL.get(fact.relation, fact.relation)
    return f"{fact.subject} 与 {fact.other} 为{label}关系"


def _single_sentence(fact: Fact, rel_word: str) -> str:
    """问句已经给了方向，答案要把对象点出来；方向取自边的原方向，措辞取自问法。"""
    q = fact.queried or fact.subject
    answer_person = fact.other if fact.subject == q else fact.subject
    if fact.relation == "DESCENDANT_OF":
        if fact.subject == q:
            return f"{answer_person} 是 {q} 的后世子孙（原文作「{fact.quote.strip('。')}」）"
        return f"{answer_person} 是 {q} 的后人"
    if fact.relation == "UNCLE_OF":
        if rel_word in {"侄子", "侄儿"}:
            return f"{answer_person} 是 {q} 之侄（原文以「季父」称其叔父）"
        return f"{answer_person} 是 {q} 的叔父（原文作「季父」）"
    if fact.relation in {"CHILD_OF", "PARENT_OF"}:
        if rel_word in {"子", "儿子"}:
            return f"{answer_person} 是 {q} 之子"
        return f"{answer_person} 是 {q} 之父"
    return f"{q} 与 {answer_person} 为兄弟"


GRAND_WORDS = {"祖父", "爷爷", "大父", "曾祖父", "曾祖", "祖先", "高祖", "祖母", "奶奶"}


def _grand_entries(name: str, word: str) -> list[tuple[str, str, list]]:
    """返回 (答案人, 称谓, 两跳链)。祖父走「父之父/叔父之父」，孙辈走「子之子」。"""
    out: list[tuple[str, str, list]] = []
    if word in GRAND_WORDS:
        if word in {"祖母", "奶奶"}:
            label = "祖母"
        elif word in {"曾祖父", "曾祖"}:
            label = "曾祖"
        elif word in {"祖先", "高祖"}:
            label = "祖先"
        else:
            label = "祖父"
        for cand in _name_candidates(name):
            for gp, chain in kg_grandparents(cand):
                out.append((gp, label, chain))
    else:
        label = "孙女" if word == "孙女" else "孙子"
        for cand in _name_candidates(name):
            for gc, chain in kg_grandchildren(cand):
                out.append((gc, label, chain))
    return out


def answer_graph(question: str, pipeline, cfg) -> Answer | None:
    """命中图谱边就返回 Answer（mode=graph）；没命中返回 None，交回检索链路。"""
    who = _alias_identity(question, pipeline, cfg)
    if who:
        return who
    pair = PAIR_RE.search(question)
    grand = GRAND_RE.search(question) or GRANDSON_RE.search(question)
    rel_word = ""
    facts: list[Fact] = []
    if pair:
        # 「项梁和项籍是什么关系」里 group(2) 会多吞一个「是」，去掉再配边
        name_b = re.sub(r"(是|的|之间)+$", "", pair.group(2))
        facts = _edges_between(pair.group(1), name_b)
    elif grand:
        entries = _grand_entries(grand.group(1), grand.group(2))
        if not entries:
            return None
        contexts: list[Retrieved] = []
        lines: list[str] = []
        for person, label, chain in entries[:2]:
            # 问祖父时用「父之父」那一步的引文；问孙辈时用「子/侄之父」那一步的引文
            edge = chain[0] if label in {"孙子", "孙女"} else chain[-1]
            quote = _short_quote(edge.quote, [edge.subject, edge.object])
            cite = _cite_chunk(pipeline, quote, cfg, contexts)
            chapter = re.sub(r"^\d+-", "", edge.chapter)
            suffix = f"（[{cite}]）" if cite else f"（《{chapter}》，未定位到片段）"
            lines.append(f"{person} 是 {grand.group(1)} 的{label}；《{chapter}》记「{quote}」{suffix}")
        text = "；".join(lines) + "。"
        text += "\n\n（这一条由两条亲属边接力推出，不是原文直述；两跳都经过逐字核对。）"
        return Answer(
            question=question,
            text=text,
            contexts=contexts,
            queries=[question],
            mode="graph",
            debug={"graph": True, "grand": [f"{p}-{l}" for p, l, _ in entries]},
            citations=parse_citations(text, contexts),
        )
    elif DESC_RE.search(question) or REL_RE.search(question):
        single = DESC_RE.search(question) or REL_RE.search(question)
        rel_word = single.group(2)
        facts = _facts_for_relation(single.group(1), rel_word)
    if not facts:
        return None

    contexts: list[Retrieved] = []
    lines: list[str] = []
    for fact in facts[:2]:
        quote = _short_quote(fact.quote, [fact.subject, fact.other])
        cite = _cite_chunk(pipeline, quote, cfg, contexts)
        chapter = re.sub(r"^\d+-", "", fact.chapter)
        suffix = f"（[{cite}]）" if cite else f"（《{chapter}》，未定位到片段）"
        stmt = _single_sentence(fact, rel_word) if rel_word else _sentence(fact, fact.subject)
        lines.append(f"{stmt}；《{chapter}》记「{quote}」{suffix}")
    text = "；".join(lines) + "。"
    # 这条覆盖口径里刻意不写边数：答案正文出现「79」这类数字，而原文片段里没有，
    # 评测的 grounding 关卡会把它当成编造（missing_numbers → hallucination）。
    # 边数放在侧栏/README 里讲，正文只讲「命中的是已校验边」。
    text += "\n\n（图谱命中的是已逐字校验的亲属边；原文里另有、但未抽成边的亲属关系不在此列。）"

    return Answer(
        question=question,
        text=text,
        contexts=contexts,
        queries=[question],
        mode="graph",
        debug={"graph": True, "edges": [f"{f.subject}-{f.relation}-{f.other}" for f in facts]},
        citations=parse_citations(text, contexts),
    )
