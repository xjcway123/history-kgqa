"""溯源校验：证明语料是「真实公版文本」而不是写出来的。

三道闸，任何一道不过都直接报错退出：
1. 源文件 sha256 与清单一致 —— 防止悄悄换源；
2. 用源文件重新跑一遍转换，与 corpus 下的文件逐字节比对 —— 只要有人手改一个字、补一句话，这里立刻不一致；
3. 评测集的每条 gold_evidence 必须在语料里逐字存在，gold_docs 必须真实存在 —— 防止「答案自己编的」。

用法：
    python scripts/verify_provenance.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_corpus import MANIFEST, OUT, SRC, sha256_of, split_sections, strip_gutenberg  # noqa: E402
from opencc import OpenCC  # noqa: E402

DATASET = ROOT / "eval" / "dataset.jsonl"


def rebuild_in_memory() -> dict[str, str]:
    """按 build_corpus.py 的完全相同规则重建每篇内容，不落盘。"""
    cc = OpenCC("t2s")
    body = strip_gutenberg(SRC.read_text(encoding="utf-8"))
    docs: dict[str, str] = {}
    for idx, (title_t, paras_t) in enumerate(split_sections(body), start=1):
        title = cc.convert(title_t)
        if title.endswith("表"):
            continue
        paras = [cc.convert(p) for p in paras_t]
        if sum(len(p) for p in paras) < 200:
            continue
        name = f"{idx:03d}-{title}.md"
        docs[name] = f"# 史记·{title}\n\n" + "\n\n".join(paras) + "\n"
    return docs


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    print("== 1. 源文件校验 ==")
    recorded = manifest["source"]["file_sha256"]
    actual = sha256_of(SRC)
    print(f"源：{manifest['source']['id']}")
    print(f"URL：{manifest['source']['url']}")
    print(f"sha256 记录={recorded[:16]}… 实际={actual[:16]}…")
    if recorded != actual:
        raise SystemExit("!! 源文件与清单不一致：语料来源已被替换")

    print("\n== 2. 逐字节重建比对 ==")
    rebuilt = rebuild_in_memory()
    disk = {p.name: p.read_text(encoding="utf-8") for p in OUT.glob("*.md")}
    missing = sorted(set(rebuilt) - set(disk))
    extra = sorted(set(disk) - set(rebuilt))
    diff = [name for name in rebuilt if name in disk and rebuilt[name] != disk[name]]
    print(f"重建 {len(rebuilt)} 篇，磁盘 {len(disk)} 篇，缺失 {len(missing)}，多出 {len(extra)}，内容不一致 {len(diff)}")
    if missing or extra or diff:
        for name in (missing + extra + diff)[:5]:
            print("  ! " + name)
        raise SystemExit("!! 语料与源文件重建结果不一致：存在人工改写")

    total = sum(
        len(v.split("\n", 1)[1].replace("\n", "")) for v in disk.values()
    )
    recorded_chars = manifest["build"]["chars"]
    print(f"正文合计 {total} 字，与清单记录 {recorded_chars} 字一致：{total == recorded_chars}")
    if total != recorded_chars:
        raise SystemExit("!! 正文字数与清单不一致")

    print("\n== 3. 评测集证据校验 ==")
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    corpus_text = "\n".join(disk.values())
    bad = []
    checked = 0
    for row in rows:
        for doc_id in row.get("gold_docs") or []:
            if doc_id not in {p.stem for p in OUT.glob("*.md")}:
                bad.append(f"{row['id']}: gold_doc 不存在 {doc_id}")
        for ev in row.get("gold_evidence") or []:
            checked += 1
            if ev not in corpus_text:
                bad.append(f"{row['id']}: 证据不在语料中：{ev[:30]}")
    print(f"条目 {len(rows)} 条，逐字核对证据 {checked} 段，问题 {len(bad)} 处")
    if bad:
        for item in bad[:5]:
            print("  ! " + item)
        raise SystemExit("!! 评测集存在与语料不符的证据")

    print("\n== 4. 图谱关系边溯源 ==")
    triples_path = ROOT / "kg" / "triples.jsonl"
    if triples_path.exists():
        rows = [json.loads(line) for line in triples_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        bad = []
        for row in rows:
            if row["quote"] not in corpus_text:
                bad.append(f"{row['subject']}-{row['relation']}-{row['object']}: 引文不在语料")
                continue
            if row["subject"] not in row["quote"] or row["object"] not in row["quote"]:
                bad.append(f"{row['subject']}-{row['relation']}-{row['object']}: 两端名字不在引文里")
        print(f"关系边 {len(rows)} 条，引文与两端人名全部可回溯：{len(rows) - len(bad)}/{len(rows)}")
        if bad:
            for item in bad[:5]:
                print("  ! " + item)
            raise SystemExit("!! 图谱关系边存在不可回溯的项")
    else:
        print("尚未生成 kg/triples.jsonl，跳过")

    print("\n全部校验通过：语料来自 Project Gutenberg #24226，未做人工改写；评测证据与图谱引文均可逐字回溯到原文。")


if __name__ == "__main__":
    main()
