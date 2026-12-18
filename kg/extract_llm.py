"""用本地 Qwen3-4B 从《史记》段落里抽亲属关系，再由确定性校验器卡关。

分工是硬性的：
    - 模型只负责「这段里有没有亲属关系、是谁和谁」；
    - 关系能不能进图谱，由 kg/validate.py 四条规则决定（引文必须逐字存在 / 两端
      人名必须都在引文里 / 关系必须在白名单 / 名字必须合规）。

所以模型编出来的东西进不了图谱：编的引文在语料里搜不到，名字也可能不在引文里。

用法：
    python kg/extract_llm.py --limit 60          # 先跑 60 段看质量
    python kg/extract_llm.py                     # 全量（约 372 段，可断点续跑）
    python kg/extract_llm.py --merge             # 合并到 kg/triples.jsonl

输出：
    kg/triples_llm.jsonl     校验通过的边（每行一条）
    kg/triples_llm_reject.jsonl  被校验器拒掉的候选（留证据，便于复查）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import Corpus, validate_triple  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "kg" / "triples_llm.jsonl"
REJECT = ROOT / "kg" / "triples_llm_reject.jsonl"
RULES = ROOT / "kg" / "triples.jsonl"
MANUAL = ROOT / "kg" / "triples_manual.jsonl"

BASE_URL = "http://127.0.0.1:11434/v1/chat/completions"
MODEL = "qwen3:4b-instruct-2507-q4_K_M"

CAND = re.compile(r"(季父|叔父|伯父|之子也|之弟也|之兄也|之孙也|之曾孙|苗裔|后世子孙|之少子|之长子|之庶子|其父|生[\u4e00-\u9fa5]{2,3}[。，])")

PROMPT = """你在读《史记》原文。请只根据下面这段原文，找出其中**明确写出**的亲属关系。

关系类型只能用这四个：
- CHILD_OF：A 是 B 的子/女（原文如「A，B之子也」「B生A」）
- PARENT_OF：A 是 B 的父/母
- SIBLING_OF：A 和 B 是兄弟/姐妹
- UNCLE_OF：A 是 B 的叔父/季父/伯父
- DESCENDANT_OF：A 是 B 的后世子孙/苗裔/孙（隔代或更远，**不要**写成 CHILD_OF）

要求：
1. quote 必须是原文里**一字不差**的一段连续文字（可以直接复制的片段，不要改写、不要加标点）。
2. subject 和 object 必须都在 quote 里出现过，用原文里的称呼。
3. 只输出原文明确写了的关系；推测、常识补全、跨段合并一律不要。
4. 没有就返回空数组。

只输出 JSON，格式：
{{"triples":[{{"subject":"","relation":"CHILD_OF","object":"","quote":""}}]}}

原文段落：
{para}"""


def call_model(para: str, timeout: int = 120) -> str:
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": PROMPT.format(para=para)}],
        "temperature": 0,
        "max_tokens": 400,
        "stream": False,
    }
    req = urllib.request.Request(
        BASE_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def parse_triples(raw: str) -> list[dict]:
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return []
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    rows = obj.get("triples", []) if isinstance(obj, dict) else obj
    return [r for r in rows if isinstance(r, dict)]


def candidates(corpus: Corpus) -> list[tuple[str, int, str]]:
    out = []
    for chapter, text in corpus.docs.items():
        body = text.split("\n", 1)[1] if "\n" in text else text
        for idx, para in enumerate(p for p in body.split("\n\n") if p.strip()):
            if CAND.search(para) and len(para) <= 320:
                out.append((chapter, idx, para.strip()))
    return out


def load_done() -> set[tuple[str, int]]:
    done = set()
    for path in (OUT, REJECT):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            done.add((row["chapter"], row["para"]))
    return done


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--merge", action="store_true")
    args = parser.parse_args()

    if args.merge:
        merge()
        return

    corpus = Corpus.load()
    cands = candidates(corpus)
    done = load_done()
    todo = [c for c in cands if (c[0], c[1]) not in done]
    if args.limit:
        todo = todo[: args.limit]
    print(f"候选段落 {len(cands)} 段，已完成 {len(done)} 段，本次跑 {len(todo)} 段")

    kept = rejected = 0
    t0 = time.time()
    with OUT.open("a", encoding="utf-8") as fo, REJECT.open("a", encoding="utf-8") as fr:
        for n, (chapter, idx, para) in enumerate(todo, start=1):
            try:
                raw = call_model(para)
            except Exception as exc:  # noqa: BLE001
                print(f"  [{n}] 调用失败：{exc}")
                continue
            for triple in parse_triples(raw):
                triple.update({"chapter": chapter, "para": idx, "source": "llm"})
                ok, why = validate_triple(triple, corpus)
                if ok:
                    fo.write(json.dumps(triple, ensure_ascii=False) + "\n")
                    fo.flush()
                    kept += 1
                else:
                    triple["reject_reason"] = why
                    fr.write(json.dumps(triple, ensure_ascii=False) + "\n")
                    fr.flush()
                    rejected += 1
            if n % 10 == 0:
                rate = (time.time() - t0) / n
                print(f"  {n}/{len(todo)} 通过 {kept} 拒 {rejected} 平均 {rate:.1f}s/段", flush=True)

    print(f"\n完成：通过 {kept} 条，拒 {rejected} 条 → {OUT.name} / {REJECT.name}")


def merge() -> None:
    """把规则边 + LLM 校验通过的边 + 人工逐句核对过的边合并去重，写回 kg/triples.jsonl。"""
    gaz = {l.strip() for l in (ROOT / "kg" / "gazetteer.txt").read_text(encoding="utf-8").splitlines() if l.strip()}
    seen: set[tuple[str, str, str]] = set()
    rows: list[dict] = []
    dropped: list[dict] = []
    for path in (MANUAL, OUT, RULES):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = (row["subject"], row["relation"], row["object"])
            if key in seen:
                continue
            if not _plausible(row, gaz):
                dropped.append(row)
                continue
            seen.add(key)
            rows.append(row)
    rows = _apply_exclusions(rows, dropped)

    RULES.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"合并后 {len(rows)} 条，判掉 {len(dropped)} 条 → {RULES.name}")
    for row in dropped[:12]:
        print(f"  剔除 {row['subject']} -[{row['relation']}]-> {row['object']}")


def _apply_exclusions(rows: list[dict], dropped: list[dict]) -> list[dict]:
    """按 kg/excluded_edges.txt 做人工复核后的剔除与改向，保留原引文不动。"""
    path = ROOT / "kg" / "excluded_edges.txt"
    if not path.exists():
        return rows
    drop: set[tuple[str, str, str]] = set()
    fix: dict[tuple[str, str, str], str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 4:
            continue
        subject, relation, obj, action = parts[0], parts[1], parts[2], parts[3]
        key = (subject, relation, obj)
        if action == "drop":
            drop.add(key)
        elif action.startswith("fix:"):
            fix[key] = action.split(":", 1)[1]

    out: list[dict] = []
    fixed = 0
    seen: dict[tuple[str, str, str], int] = {}
    for row in rows:
        key = (row["subject"], row["relation"], row["object"])
        if key in drop:
            dropped.append(row)
            continue
        if key in fix:
            row = {**row, "relation": fix[key]}
            fixed += 1
            key = (row["subject"], row["relation"], row["object"])
        if key in seen:
            continue  # 改向之后可能和原有边撞在一起，这里再按新键去一次重
        seen[key] = 1
        out.append(row)
    print(f"人工复核清单：剔除 {len(drop)} 条、改向 {fixed} 条")
    return out


def _plausible(row: dict, gaz: set[str]) -> bool:
    """合并前的最后一道人工规则：只判那些「一看就不是人名/方向说反」的边。

    这两类错在 103 条边上实打实出现过：
      - 名字不是人：「雒阳贾人」「大将军姊」——原文里的身份短语被当成名字；
      - 方向反了：「吕臣为司徒，其父吕青为令尹」被抽成 吕臣 PARENT_OF 吕青。
    宁可少一条边，也不要一条说反的亲属关系。
    """
    subject, obj, relation = row["subject"], row["object"], row["relation"]
    quote = row.get("quote", "")

    for name in (subject, obj):
        if name in gaz:
            continue
        if name.endswith(("人", "姊", "妹", "母", "妻", "兄", "弟")):
            return False

    # 「A为…，其父B…」：A 是子、B 是父；抽成 A PARENT_OF B 就是方向反了
    flipped = re.search(rf"{re.escape(subject)}为.{{0,12}}其父{re.escape(obj)}", quote)
    if flipped and relation == "PARENT_OF":
        return False
    flipped2 = re.search(rf"{re.escape(obj)}为.{{0,12}}其父{re.escape(subject)}", quote)
    if flipped2 and relation == "CHILD_OF":
        return False
    return True


if __name__ == "__main__":
    main()
