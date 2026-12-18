"""多跳问答：把「一个句子里问了两件事」的复杂问题拆成多跳，每跳独立检索，
再按原文证据分步作答。

为什么要这一层：单跳检索只给一次 top-k。「项梁的侄子是谁？这个人在巨鹿之战做
了什么？」这种问题，第一跳的答案（人名）和第二跳的答案通常不在同一段里，一次
检索必然漏一半。这里做四件事：

1. 切分：按问号/分号把问题切成多问；
2. 第一跳先查图谱（80 条已校验亲属边）：命中「A 的叔父/侄子/子」就直接给出
   原文引文与人名，查不到再回落到文本检索；
3. 代词补全：把「他/此人/其」换成上一跳确定的实体，让第二跳可独立检索；
4. 合成：每跳只从自己那批片段里抽短句原文，标各自引用编号，最后按全局编号
   输出。不做跨跳推演——只陈述「原文里这两句分别写了什么」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .generate import ABSTAIN, _extractive
from .schema import Answer, Retrieved
from .kg import lookup as kg_lookup, partner as kg_partner
from .aliases import canonical_of
from .aliases import expand as alias_expand, find_names as alias_names, index as alias_index

SPLIT_RE = re.compile(r"[？?]+|；|;|\n")
Q_WORD_RE = re.compile(r"谁|什么|哪|几|多少|何|何处|哪里|怎样|如何|怎么|为何|为什么|是否|有没有")
PRONOUN_RE = re.compile(r"他|她|其|此人|这个人|那人|对方|二人|两人")

# 「A 的叔父」/「A 的侄子」这类关系链问法：第一跳能直接落到图谱边上
REL_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,3})的(叔父|季父|伯父|侄子|侄儿|父亲|父|儿子|子|兄弟|弟|兄)"
)

# 检索时的别名扩展：问「项籍」的人，原文其实写作「项羽」，不扩就召回不到。
# 表本身在 kg/aliases.jsonl，每条别称都挂着可逐字回溯的原文句，不再手写在这里。
ALIASES: dict[str, list[str]] = alias_index()

MIN_HOP_CHARS = 6

# 检索前去掉的疑问/口语成分：文言语料里「做了什么」没有信息量，却会把 BM25 的
# 词频权重摊薄，实测「项籍在巨鹿之战做了什么」召回到的是「闻项梁在薛」，
# 去掉填充词、只留「项羽 巨鹿之战」才命中破釜沉舟那一段。
FILLER_RE = re.compile(
    r"做了(什么|哪些|何事)|做了什么|干了什么|是什么|是谁|有哪些|怎么样|怎样|为什么|为何|"
    r"何处|哪里|哪儿|如何|怎么|多少|几次|最后|后来|之后|当时|请问|其中|分别|又|还|吗|呢|吧|了|的"
)


@dataclass
class Hop:
    index: int
    question: str
    raw: str
    resolved: list[str] = field(default_factory=list)


@dataclass
class Plan:
    question: str
    hops: list[Hop]

    def __len__(self) -> int:
        return len(self.hops)


def _clean(part: str) -> str:
    return part.strip(" ，,。、：:")


def split_question(question: str) -> list[str]:
    parts = [_clean(p) for p in SPLIT_RE.split(question or "")]
    return [p for p in parts if len(p) >= MIN_HOP_CHARS and Q_WORD_RE.search(p)]


def load_person_names(kb_root: Path | None = None) -> list[str]:
    root = kb_root or Path(__file__).resolve().parents[2]
    path = root / "kg" / "persons.txt"
    if path.exists():
        names = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    else:
        names = []
    return sorted(set(names), key=len, reverse=True)


def expand_alias(query: str) -> str:
    extra = alias_expand(query)
    return f"{query} {' '.join(extra)}" if extra else query


def focus_query(hop: str) -> str:
    """去掉疑问/口语填充词，只留实体与事件词；清空了就退回原句。"""
    trimmed = FILLER_RE.sub(" ", hop)
    trimmed = re.sub(r"[，,。？?、]", " ", trimmed).strip()
    trimmed = re.sub(r"\s+", " ", trimmed)
    return trimmed if len(trimmed.replace(" ", "")) >= 3 else hop


FUNC_TOKENS = {"在", "上", "中", "里", "后", "时", "做", "干", "去", "来", "是", "又", "还", "也"}


def build_query(hop: str, entities: list[str]) -> str:
    """拼检索词：事件词在前，实体名（含别名）单列在后。

    实测「项籍在巨鹿之战 项羽」这种把实体混在句中的写法，BM25 会拽到《高祖本纪》
    的「闻项梁在薛」；拆成「巨鹿之战 项籍 项羽」就稳稳命中破釜沉舟那一段。
    """
    base = focus_query(hop)
    # 单个「在/于」黏在事件词左边会把整串变成一个噪声 token（实测「在巨鹿之战」
    # 召回到《高祖本纪》，去掉「在」后「巨鹿之战」才排到第一）
    base = re.sub(r"[在于]", " ", base)
    # 本跳问句自带实体时以问句为准；只有代词被替换进来的实体才需要额外补
    raw: list[str] = []
    used = [n for n in entities if n and n in base]
    if not used:
        # 问句里自带人名时以问句为准，用别名表认出它（项羽/项王/鲁公 都归到项籍）
        raw = alias_names(base)
        used = [n for n in dict.fromkeys(canonical_of(r) for r in raw) if n in ALIASES]
    if not used:
        used = list(entities)
        raw = []
    for name in (raw or used):
        base = base.replace(name, " ")
    terms = [tok for tok in re.split(r"\s+", base) if tok and tok not in FUNC_TOKENS]
    alias_extra = [alias for name in used for alias in ALIASES.get(name, [])]
    query = " ".join([*terms, *used, *alias_extra])
    return query.strip() or hop


def plan_hops(question: str) -> Plan | None:
    parts = split_question(question)
    if len(parts) < 2:
        return None
    return Plan(question=question, hops=[Hop(index=i + 1, question=p, raw=p) for i, p in enumerate(parts)])


def resolve_pronoun(hop: str, previous: list[str]) -> tuple[str, list[str]]:
    """把代词换成上一跳确定的人名；没有确定的人名就不换，宁可答未提及也不猜。"""
    if not previous or not PRONOUN_RE.search(hop):
        return hop, []
    name = previous[0]
    return PRONOUN_RE.sub(name, hop), [name]


def _cite_chunk(pipeline, quote: str, cfg, all_contexts: list[Retrieved]) -> int | None:
    """把图谱引文回落到具体 chunk，拿到全局引用编号；找不到就返回 None。"""
    if not quote:
        return None
    try:
        contexts = pipeline.retrieve([quote], cfg.with_overrides(top_k=3))
    except Exception:
        return None
    flat_quote = re.sub(r"[\s，。、]", "", quote)
    for item in contexts:
        if flat_quote and flat_quote in re.sub(r"[\s，。、]", "", item.chunk.text):
            for i, exist in enumerate(all_contexts, start=1):
                if exist.chunk.chunk_id == item.chunk.chunk_id:
                    return i
            all_contexts.append(item)
            return len(all_contexts)
    return None


def _short_quote(quote: str, names: list[str]) -> str:
    """引文压到含两个人名的最短一句，整段列传塞进答案读者没法核对。"""
    for piece in re.split(r"(?<=[。！？])", quote or ""):
        body = piece.strip()
        if body and all(n in body for n in names):
            return body
    return (quote or "").strip()[:120]


def _kg_answer(pipeline, hop: Hop, cfg, all_contexts: list[Retrieved]) -> dict | None:
    m = REL_RE.search(hop.question)
    if not m:
        return None
    name, rel = m.group(1), m.group(2)
    # 图谱里存的是「项籍」，用户可能写「项羽」，两边都试一遍再决定查不到
    candidates = [name, *ALIASES.get(name, [])]
    candidates += [canonical for canonical, aliases in ALIASES.items() if name in aliases]
    hits: list[tuple[str, object]] = []
    for cand in dict.fromkeys(candidates):
        for edge in kg_lookup(cand, rel):
            hits.append((cand, edge))
    if not hits:
        return None
    parts: list[str] = []
    targets: list[str] = []
    for anchor, edge in hits[:2]:
        other = kg_partner(edge, anchor)
        targets.append(other)
        quote = _short_quote(edge.quote, [anchor, other])
        cite = _cite_chunk(pipeline, quote, cfg, all_contexts)
        chapter = re.sub(r"^\d+-", "", edge.chapter)
        suffix = f"（[{cite}]）" if cite else f"（《{chapter}》，未定位到片段）"
        parts.append(f"《{chapter}》记「{quote}」，{anchor} 与 {other} 为{rel}关系{suffix}")
    return {"answer": "；".join(parts) + "。", "entities": targets, "graph": True}


def answer_multihop(
    pipeline,
    question: str,
    cfg,
    history: list[dict] | None = None,
) -> Answer | None:
    plan = plan_hops(question)
    if plan is None:
        return None

    all_contexts: list[Retrieved] = []
    hop_rows: list[dict] = []
    prev_entities: list[str] = []
    queries: list[str] = []
    # 多跳已自己做了查询构造，再让改写层扩写会把「巨鹿之战」稀释掉，关掉改写
    hop_cfg = cfg.with_overrides(top_k=3, use_rewrite=False)

    for hop in plan.hops:
        if hop.index > 1:
            hop.question, hop.resolved = resolve_pronoun(hop.question, prev_entities)
        queries.append(hop.question)

        graph = _kg_answer(pipeline, hop, cfg, all_contexts)
        if graph is not None:
            hop_rows.append(
                {
                    "index": hop.index,
                    "question": hop.question,
                    "raw": hop.raw,
                    "resolved": hop.resolved,
                    "answer": graph["answer"],
                    "chunks": [],
                    "graph": True,
                }
            )
            prev_entities = graph["entities"]
            continue

        contexts = pipeline.retrieve([build_query(hop.question, prev_entities)], hop_cfg)
        local_map: list[int] = []
        for item in contexts:
            dup = next(
                (i for i, exist in enumerate(all_contexts, start=1) if exist.chunk.chunk_id == item.chunk.chunk_id),
                None,
            )
            if dup is None:
                all_contexts.append(item)
                local_map.append(len(all_contexts))
            else:
                local_map.append(dup)
        hop_evidence = [all_contexts[i - 1] for i in local_map]
        anchors = [*prev_entities, *[a for n in prev_entities for a in ALIASES.get(n, [])]]
        body = _extractive(
            hop.question,
            hop_evidence,
            limit=2,
            max_unit_chars=90,
            anchor_terms=anchors,
        )

        def _remap(match: re.Match, mapping=local_map) -> str:
            n = int(match.group(1))
            return f"[{mapping[n - 1]}]" if 1 <= n <= len(mapping) else match.group(0)

        body = re.sub(r"\[(\d+)\]", _remap, body)
        if body == ABSTAIN and anchors:
            body = f"检索到的片段里没有出现「{'、'.join(anchors)}」的原文句子，这一跳不作答。"
        hop_rows.append(
            {
                "index": hop.index,
                "question": hop.question,
                "raw": hop.raw,
                "resolved": hop.resolved,
                "answer": body,
                "chunks": local_map,
            }
        )
        # 下一跳的代词优先落在这一跳原文里出现最多的已知人名上
        prev_entities = _rank_entities(" ".join(item.chunk.text for item in hop_evidence[:2]))

    answered = [row for row in hop_rows if row["answer"] and row["answer"] != ABSTAIN]
    if not answered:
        return Answer(question=question, text=ABSTAIN, contexts=all_contexts, mode="extractive")

    lines = []
    for row in hop_rows:
        title = row["question"]
        if row["resolved"]:
            title = f"{title}（承接上文：{'、'.join(row['resolved'])}）"
        lines.append(f"第{row['index']}跳｜{title}：{row['answer'] or ABSTAIN}")
    text = "\n\n".join(lines)

    debug = {
        "multihop": True,
        "hops": [
            {"index": r["index"], "question": r["question"], "chunks": r["chunks"], "graph": r.get("graph", False)}
            for r in hop_rows
        ],
    }
    from .generate import parse_citations

    return Answer(
        question=question,
        text=text,
        contexts=all_contexts,
        queries=queries,
        mode="multihop",
        debug=debug,
        citations=parse_citations(text, all_contexts),
    )


def _rank_entities(text: str) -> list[str]:
    names = load_person_names()
    counts = [(text.count(name), name) for name in names if text.count(name) >= 2]
    counts.sort(key=lambda x: (-x[0], -len(x[1])))
    return [name for _, name in counts[:2]]
