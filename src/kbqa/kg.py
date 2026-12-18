"""图谱辅助：把 `kg/triples.jsonl`（91 条经校验的亲属边）读进内存，供多跳第一跳用。

只做确定性查询：把「A 的叔父」这种问法映射成边的方向与关系类型，查到就直接
回原文引文；查不到返回空，交回文本检索，绝不补猜。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# 问「A 的 X 是谁」时，X 对应哪条边、A 在边的哪一端
REL_QUERY: dict[str, tuple[str, str]] = {
    "叔父": ("UNCLE_OF", "object"),   # 边 subject=叔父, object=A
    "季父": ("UNCLE_OF", "object"),
    "伯父": ("UNCLE_OF", "object"),
    "侄子": ("UNCLE_OF", "subject"),  # 边 subject=A, object=侄子
    "侄儿": ("UNCLE_OF", "subject"),
    "父": ("CHILD_OF", "subject"),    # 边 subject=A, object=父
    "父亲": ("CHILD_OF", "subject"),
    "子": ("CHILD_OF", "object"),     # 边 object=A, subject=子
    "儿子": ("CHILD_OF", "object"),
    "弟": ("SIBLING_OF", ""),
    "兄": ("SIBLING_OF", ""),
    "兄弟": ("SIBLING_OF", ""),
    # 隔代/远祖不能当父子：「孙膑是孙武的后世子孙」若按 CHILD_OF 答就会说成儿子
    "孙": ("DESCENDANT_OF", "object"),
    "孙子": ("DESCENDANT_OF", "object"),
    "后裔": ("DESCENDANT_OF", "object"),
    "后代": ("DESCENDANT_OF", "object"),
    "后人": ("DESCENDANT_OF", "object"),
    "子孙": ("DESCENDANT_OF", "object"),
    "后世子孙": ("DESCENDANT_OF", "object"),
}

REL_LABEL = {
    "UNCLE_OF": "叔父（季父）",
    "CHILD_OF": "父子",
    "PARENT_OF": "父子",
    "SIBLING_OF": "兄弟",
    "DESCENDANT_OF": "后世子孙",
}


@dataclass
class Edge:
    subject: str
    relation: str
    object: str
    quote: str
    chapter: str
    para: int


@lru_cache(maxsize=1)
def load_edges() -> tuple[Edge, ...]:
    root = Path(__file__).resolve().parents[2]
    path = root / "kg" / "triples.jsonl"
    if not path.exists():
        return ()
    edges: list[Edge] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        edges.append(
            Edge(
                subject=row["subject"],
                relation=row["relation"],
                object=row["object"],
                quote=row.get("quote", ""),
                chapter=row.get("chapter", ""),
                para=int(row.get("para", 0)),
            )
        )
    return tuple(edges)


def lookup(name: str, rel_word: str) -> list[Edge]:
    """返回满足「name 的 rel_word」的边；关系不在表里或查不到时返回空。"""
    spec = REL_QUERY.get(rel_word)
    if not spec or not name:
        return []
    relation, anchor = spec
    hits: list[Edge] = []
    for edge in load_edges():
        if edge.relation != relation:
            continue
        if anchor == "object" and edge.object == name:
            hits.append(edge)
        elif anchor == "subject" and edge.subject == name:
            hits.append(edge)
        elif anchor == "" and (edge.subject == name or edge.object == name):
            hits.append(edge)
    return hits


def partner(edge: Edge, name: str) -> str:
    return edge.object if edge.subject == name else edge.subject
