"""别称归一：把「项羽/项王/鲁公」「沛公/汉王/刘季/高祖」这类同一人的不同写法并到一处。

为什么需要它：《史记》里同一个人在不同篇里有不同称呼（名、字、封号、谥号），
用户却按后世的通名来问。不做归一，问「项王」时图谱边挂的是「项籍」，第一跳就断。

数据来源是 `kg/aliases.jsonl`：每条别称都必须附一句能逐字回溯的原文，且注明是哪一类
（字 / 名 / 称号 / 封号 / 姓 / 通名）。`scripts/verify_provenance.py` 会逐条校验引文
确实存在于对应篇目，所以这张表不是「模型凭记忆写的同义词」，而是有原文依据的索引。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# 「通名」是后世才通行的叫法（刘邦、嬴政、商鞅、范雎），《史记》原文一次都没出现过，
# 只能靠原文的身份句（姓氏、名、封号）建立关联。这类条目在界面与文档里都单独标出。
CONVENTION = "通名"


@dataclass(frozen=True)
class Alias:
    alias: str
    canonical: str
    kind: str
    chapter: str
    quote: str
    note: str


@lru_cache(maxsize=1)
def load() -> tuple[Alias, ...]:
    path = Path(__file__).resolve().parents[2] / "kg" / "aliases.jsonl"
    if not path.exists():
        return ()
    out: list[Alias] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        out.append(
            Alias(
                alias=row["alias"],
                canonical=row["canonical"],
                kind=row.get("kind", ""),
                chapter=row.get("chapter", ""),
                quote=row.get("quote", ""),
                note=row.get("note", ""),
            )
        )
    return tuple(out)


@lru_cache(maxsize=1)
def _groups() -> dict[str, list[str]]:
    """按「同一人」把名字并组：别称、正名、正名的别称都在一个组里（并查集）。"""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for row in load():
        union(row.canonical, row.alias)

    buckets: dict[str, list[str]] = {}
    for name in list(parent):
        buckets.setdefault(find(name), []).append(name)

    # 组内正名：优先取「自己不是任何人的别称」的那个名字（链头），没有就取最短的
    aliases_of = {row.alias for row in load()}
    canonicals = {row.canonical for row in load()}
    out: dict[str, list[str]] = {}
    for names in buckets.values():
        heads = [n for n in names if n in canonicals and n not in aliases_of]
        head = heads[0] if heads else sorted(names, key=len)[0]
        out[head] = sorted(names, key=lambda n: (n != head, -len(n)))
    return out


@lru_cache(maxsize=1)
def _name_to_head() -> dict[str, str]:
    table: dict[str, str] = {}
    for head, names in _groups().items():
        for name in names:
            table[name] = head
    return table


@lru_cache(maxsize=1)
def _by_length() -> tuple[str, ...]:
    return tuple(sorted(_name_to_head(), key=len, reverse=True))


def canonical_of(name: str) -> str:
    """顺着别称链一路走到正名；不在表里就原样返回。"""
    return _name_to_head().get(name, name)


def group(name: str) -> list[str]:
    """同一人的全部写法，正名排第一，其余按长度降序。"""
    head = _name_to_head().get(name)
    return list(_groups().get(head, [name])) if head else [name]


def candidates(name: str) -> list[str]:
    """图谱/检索要试的名字：先给问句原词，再给这一组里的其他写法。"""
    return group(name)


def find_names(text: str) -> list[str]:
    """找出文本里出现的全部别名/正名，长名优先，避免「孙子」吞掉「孙子武」。"""
    hits: list[str] = []
    taken: list[tuple[int, int]] = []
    for name in _by_length():
        for match in re.finditer(re.escape(name), text):
            start, end = match.span()
            if any(start < e and s < end for s, e in taken):
                continue
            taken.append((start, end))
            hits.append(name)
    return hits


def expand(text: str) -> list[str]:
    """把文本里出现的人名换成同组其他写法，用于检索补词。"""
    extra: list[str] = []
    for name in find_names(text):
        for other in group(name):
            if other != name and other not in text:
                extra.append(other)
    return list(dict.fromkeys(extra))


def index() -> dict[str, list[str]]:
    """正名 → 同组其他写法，供多跳/检索沿用旧的字典式接口。"""
    return {head: [n for n in names if n != head] for head, names in _groups().items()}


def rows_of(name: str) -> list[Alias]:
    """某个人名相关、且来源可查的别名证据行，供界面展示。"""
    head = canonical_of(name)
    return [row for row in load() if canonical_of(row.alias) == head or row.alias == head]
