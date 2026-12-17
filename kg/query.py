"""Neo4j 图谱查询 CLI（阶段二）。

用法：
    python kg/query.py relations 项梁        # 这个人的亲属/被亲属关系，带原文
    python kg/query.py mentions 项梁         # 他在哪些篇、哪些片段里出现
    python kg/query.py chapter 009           # 某篇的纪年事件与高频人物
    python kg/query.py path 项梁 项籍        # 两节点间最短路径

所有结果都带 quote / chapter，可回到原文核对。
"""

from __future__ import annotations

import argparse
import os

from neo4j import GraphDatabase

URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
USER = os.getenv("NEO4J_USER", "neo4j")
PASSWORD = os.getenv("NEO4J_PASSWORD", "shiji2026")


def driver():
    return GraphDatabase.driver(URI, auth=(USER, PASSWORD))


def relations(name: str) -> None:
    cypher = """
    MATCH (a:Person {name:$name})-[r:REL]-(b:Person)
    RETURN a.name AS a, type(r) AS _t, r.type AS rel, b.name AS b, r.chapter AS chapter, r.quote AS quote
    UNION
    MATCH (a:Person {name:$name})-[r:REL]->(b:Person)
    RETURN a.name AS a, type(r) AS _t, r.type AS rel, b.name AS b, r.chapter AS chapter, r.quote AS quote
    """
    with driver() as d, d.session() as s:
        rows = s.run(cypher, name=name).data()
    if not rows:
        print(f"图谱里没有「{name}」的关系边（该人物可能只出现在正文、未形成高置信亲属句）")
        return
    for r in rows:
        print(f"{r['a']} —[{r['rel']}]→ {r['b']}　《{r['chapter']}》")
        print(f"    原文：{r['quote'][:70]}")


def mentions(name: str) -> None:
    cypher = """
    MATCH (p:Passage)-[m:MENTIONS]->(pe:Person {name:$name})-[:MENTIONS]-(p2:Passage)
    WITH p, m ORDER BY m.count DESC LIMIT 8
    RETURN p.chapter AS chapter, p.id AS pid, m.count AS cnt, p.text AS text
    """
    cypher = """
    MATCH (p:Passage)-[m:MENTIONS]->(pe:Person {name:$name})
    RETURN p.chapter AS chapter, p.id AS pid, m.count AS cnt
    ORDER BY m.count DESC LIMIT 10
    """
    with driver() as d, d.session() as s:
        rows = s.run(cypher, name=name).data()
        total = s.run(
            "MATCH (p:Passage)-[m:MENTIONS]->(:Person {name:$name}) RETURN count(m) AS n, sum(m.count) AS c",
            name=name,
        ).single()
    print(f"「{name}」出现在 {total['n']} 个片段，共 {total['c']} 次；按片段命中次数排序：")
    for r in rows:
        print(f"  《{r['chapter']}》 {r['pid']} 出现 {r['cnt']} 次")


def chapter(cid: str) -> None:
    cypher = """
    MATCH (c:Chapter) WHERE c.id STARTS WITH $cid
    OPTIONAL MATCH (c)-[:CONTAINS]->(p:Passage)<-[:MENTIONS]-(pe:Person)
    WITH c, pe, count(p) AS n ORDER BY n DESC LIMIT 8
    RETURN c.id AS chapter, c.title AS title, collect(pe.name + '(' + n + ')') AS top_persons
    """
    with driver() as d, d.session() as s:
        row = s.run(cypher, cid=cid).single()
        events = s.run(
            "MATCH (c:Chapter) WHERE c.id STARTS WITH $cid MATCH (e:Event)-[:IN]->(c) "
            "RETURN e.era AS era, e.sentence AS sentence LIMIT 10",
            cid=cid,
        ).data()
    if not row:
        print("没有这一篇")
        return
    print(f"《{row['title']}》（{row['chapter']}）高频人物：{', '.join(row['top_persons'])}")
    print("纪年句：")
    for e in events:
        print(f"  {e['era']}  {e['sentence'][:50]}")


def path(a: str, b: str) -> None:
    cypher = """
    MATCH (x:Person {name:$a}), (y:Person {name:$b}), p = shortestPath((x)-[*..4]-(y))
    RETURN [n IN nodes(p) | coalesce(n.name, n.title, n.id)] AS nodes,
           [r IN relationships(p) | coalesce(r.type, type(r))] AS rels
    """
    with driver() as d, d.session() as s:
        rows = s.run(cypher, a=a, b=b).data()
    if not rows:
        print("4 跳内没有路径")
        return
    for r in rows:
        chain = r["nodes"][0]
        for rel, nxt in zip(r["rels"], r["nodes"][1:]):
            chain += f" -[{rel}]-> {nxt}"
        print(chain)


def main() -> None:
    parser = argparse.ArgumentParser(description="史记知识图谱查询")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("relations")
    p1.add_argument("name")
    p2 = sub.add_parser("mentions")
    p2.add_argument("name")
    p3 = sub.add_parser("chapter")
    p3.add_argument("cid")
    p4 = sub.add_parser("path")
    p4.add_argument("a")
    p4.add_argument("b")
    args = parser.parse_args()
    if args.cmd == "relations":
        relations(args.name)
    elif args.cmd == "mentions":
        mentions(args.name)
    elif args.cmd == "chapter":
        chapter(args.cid)
    elif args.cmd == "path":
        path(args.a, args.b)


if __name__ == "__main__":
    main()
