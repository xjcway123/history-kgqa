"""把语料、关系三元组导入 Neo4j（阶段二图谱）。

节点：
    (:Book)      《史记》
    (:Chapter)   篇，属性 id/title/index
    (:Passage)   chunk 级片段，属性 id/text/chapter，带原文，可回溯
    (:Person)    人名，来自 kg/gazetteer.txt（篇名人物 + 强句式抽取）
    (:Event)     纪年句，属性 era（如「秦二世元年七月」）/chapter/passage_id

边：
    (:Book)-[:HAS]->(:Chapter)
    (:Chapter)-[:CONTAINS]->(:Passage)
    (:Passage)-[:MENTIONS {count}]->(:Person)
    (:Person)-[:REL {type, quote, chapter}]->(:Person)   type ∈ CHILD_OF/SIBLING_OF/PARENT_OF/UNCLE_OF
    (:Event)-[:IN]->(:Chapter)

所有关系边都带 quote（原文那句），可在语料里逐字检索验证；图谱里没有「模型
推断出来的关系」。

用法：
    python kg/load_neo4j.py                      # 默认 bolt://localhost:7687
    NEO4J_URI=bolt://... NEO4J_USER=neo4j NEO4J_PASSWORD=... python kg/load_neo4j.py
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
INDEX = ROOT / "storage" / "index"
TRIPLES = ROOT / "kg" / "triples.jsonl"
GAZ = ROOT / "kg" / "gazetteer.txt"
ALIAS_FILE = ROOT / "kg" / "aliases.jsonl"

URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
USER = os.getenv("NEO4J_USER", "neo4j")
PASSWORD = os.getenv("NEO4J_PASSWORD", "shiji2026")

ERA = re.compile(r"(秦二世元年|汉元年|汉五年|孝文|孝景|孝武|高祖|文帝|景帝|武帝|二世|始皇)[^，。]{0,4}年")


def chapters() -> list[tuple[str, str, int]]:
    rows = []
    for path in sorted(CORPUS.glob("*.md")):
        stem = path.stem
        prefix, title = stem.split("-", 1)
        rows.append((stem, title, int(prefix)))
    return rows


def passages() -> list[dict]:
    chunks = json.loads((INDEX / "chunks.json").read_text(encoding="utf-8"))
    return chunks


def events(chunks: list[dict]) -> list[dict]:
    out = []
    for chunk in chunks:
        for sent in re.split(r"(?<=[。！？])", chunk["text"]):
            m = ERA.search(sent)
            if m:
                out.append(
                    {"era": m.group(0), "chapter": chunk["doc_id"], "passage_id": chunk["chunk_id"], "sentence": sent.strip()[:120]}
                )
    return out


def main() -> None:
    driver = GraphDatabase.driver(URI, auth=(USER, PASSWORD))
    triple_rows = [json.loads(line) for line in TRIPLES.read_text(encoding="utf-8").splitlines() if line.strip()]
    aliases = [json.loads(line) for line in ALIAS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    gaz = [n for n in GAZ.read_text(encoding="utf-8").split() if n]
    chs = chapters()
    psgs = passages()
    evs = events(psgs)
    print(f"导入：篇 {len(chs)} / 片段 {len(psgs)} / 人物 {len(gaz)} / 关系 {len(triple_rows)} / 纪年事件 {len(evs)}")

    with driver.session() as s:
        s.run("MATCH (n) DETACH DELETE n")
        s.run("CREATE CONSTRAINT person_name IF NOT EXISTS FOR (p:Person) REQUIRE p.name IS UNIQUE")
        s.run("CREATE CONSTRAINT chapter_id IF NOT EXISTS FOR (c:Chapter) REQUIRE c.id IS UNIQUE")
        s.run("CREATE CONSTRAINT passage_id IF NOT EXISTS FOR (p:Passage) REQUIRE p.id IS UNIQUE")

        s.run("MERGE (b:Book {name:'史记'})")

        s.run(
            "UNWIND $rows AS r MERGE (c:Chapter {id:r.id}) SET c.title=r.title, c.index=r.idx "
            "WITH c MATCH (b:Book {name:'史记'}) MERGE (b)-[:HAS]->(c)",
            rows=[{"id": i, "title": t, "idx": n} for i, t, n in chs],
        )

        s.run(
            "UNWIND $rows AS r MERGE (p:Passage {id:r.id}) SET p.text=r.text, p.chapter=r.doc, p.seq=r.seq "
            "WITH p, r MATCH (c:Chapter {id:r.doc}) MERGE (c)-[:CONTAINS]->(p)",
            rows=[{"id": c["chunk_id"], "text": c["text"], "doc": c["doc_id"], "seq": c.get("seq", 0)} for c in psgs],
        )

        s.run("UNWIND $names AS n MERGE (:Person {name:n})", names=gaz)

        # 人物别称落到节点属性上：(:Person {name:'项籍', aliases:['项羽','项王','鲁公']})
        # 别名与正名的对应关系来自 kg/aliases.jsonl，每条都带原文身份句，接口可按需查证。
        groups: dict[str, list[str]] = {}
        for row in aliases:
            groups.setdefault(row["canonical"], []).append(row["alias"])
        s.run(
            "UNWIND $rows AS r MERGE (p:Person {name:r.name}) SET p.aliases=r.aliases",
            rows=[{"name": k, "aliases": sorted(v)} for k, v in groups.items()],
        )

        # 片段 → 人物：人名在片段里出现就建边，count 记出现次数（可回溯到原文）
        mentions = []
        for c in psgs:
            text = c["text"]
            for name in gaz:
                cnt = text.count(name)
                if cnt:
                    mentions.append({"pid": c["chunk_id"], "name": name, "cnt": cnt})
        s.run(
            "UNWIND $rows AS r MATCH (p:Passage {id:r.pid}), (pe:Person {name:r.name}) MERGE (p)-[m:MENTIONS]->(pe) SET m.count=r.cnt",
            rows=mentions,
        )

        # 关系边两端的人物若不在规则词典里（LLM 抽出来的新名字），先补建节点
        s.run(
            "UNWIND $names AS n MERGE (:Person {name:n})",
            names=sorted({n for t in triple_rows for n in (t["subject"], t["object"])} - set(gaz)),
        )

        s.run(
            "UNWIND $rows AS r MATCH (a:Person {name:r.s}), (b:Person {name:r.o}) "
            "MERGE (a)-[e:REL {type:r.rel}]->(b) SET e.quote=r.q, e.chapter=r.ch",
            rows=[{"s": t["subject"], "o": t["object"], "rel": t["relation"], "q": t["quote"], "ch": t["chapter"]} for t in triple_rows],
        )

        s.run(
            "UNWIND $rows AS r MERGE (e:Event {passage_id:r.passage_id, era:r.era}) SET e.sentence=r.sentence "
            "WITH e, r MATCH (c:Chapter {id:r.chapter}) MERGE (e)-[:IN]->(c)",
            rows=evs,
        )

        counts = s.run(
            "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY n DESC"
        ).data()
    driver.close()
    print("节点统计：", ", ".join(f"{r['label']}={r['n']}" for r in counts))
    print("关系统计：")
    with GraphDatabase.driver(URI, auth=(USER, PASSWORD)) as d:
        with d.session() as s:
            for r in s.run("MATCH ()-[e]->() RETURN type(e) AS t, count(*) AS n ORDER BY n DESC").data():
                print(f"  {r['t']:10s} {r['n']}")


if __name__ == "__main__":
    main()
