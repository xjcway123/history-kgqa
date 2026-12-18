"""图谱辅助：把 `kg/triples.jsonl`（80 条经校验的亲属边）读进内存，供多跳第一跳用。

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


def parents(name: str) -> list[tuple[str, Edge]]:
    """返回 (父/母, 边)。亲子方向靠边本身：CHILD_OF 的 object、PARENT_OF 的 subject。"""
    out: list[tuple[str, Edge]] = []
    for edge in load_edges():
        if edge.relation == "CHILD_OF" and edge.subject == name:
            out.append((edge.object, edge))
        elif edge.relation == "PARENT_OF" and edge.object == name:
            out.append((edge.subject, edge))
    return out


def children(name: str) -> list[tuple[str, Edge]]:
    out: list[tuple[str, Edge]] = []
    for edge in load_edges():
        if edge.relation == "CHILD_OF" and edge.object == name:
            out.append((edge.subject, edge))
        elif edge.relation == "PARENT_OF" and edge.subject == name:
            out.append((edge.object, edge))
    return out


def uncles(name: str) -> list[tuple[str, Edge]]:
    """「A 的叔父是 B」记成 B UNCLE_OF A。"""
    return [(e.subject, e) for e in load_edges() if e.relation == "UNCLE_OF" and e.object == name]


def grandparents(name: str) -> list[tuple[str, list[Edge]]]:
    """两跳推祖父：父之父；《史记》里更常见的是「叔父之父」——季父与父同父，同样成立。"""
    chains: dict[str, list[Edge]] = {}
    for parent, edge1 in parents(name):
        for gp, edge2 in parents(parent):
            chains.setdefault(gp, [edge1, edge2])
    for uncle, edge1 in uncles(name):
        for gp, edge2 in parents(uncle):
            chains.setdefault(gp, [edge1, edge2])
    return list(chains.items())


def grandchildren(name: str) -> list[tuple[str, list[Edge]]]:
    """孙辈：先走「子之子」；再反查谁把 name 当祖父（叔父之父这条链反过来同样成立）。"""
    chains: dict[str, list[Edge]] = {}
    for child, edge1 in children(name):
        for gc, edge2 in children(child):
            chains.setdefault(gc, [edge1, edge2])
    people = {e.subject for e in load_edges()} | {e.object for e in load_edges()}
    for person in people:
        if person == name:
            continue
        for gp, chain in grandparents(person):
            if gp == name:
                chains.setdefault(person, chain)
    return list(chains.items())
