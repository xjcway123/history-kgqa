"""在语料里找出「别称 + 正名」同句共现的句子，作为别名表的证据。

只做一件事：把候选别名对丢进全部 118 篇原文，返回真正同一句里同时出现两个称谓的句子。
找不到同句共现的对，一律不写进别名表——宁可少，不猜。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"

PAIRS = [
    ("项羽", "项籍"), ("项羽", "项王"), ("刘邦", "沛公"), ("刘邦", "汉王"),
    ("刘邦", "高祖"), ("刘邦", "刘季"), ("张良", "留侯"), ("范增", "亚父"),
    ("陈平", "陈丞相"), ("周勃", "绛侯"), ("灌婴", "颍阴侯"), ("韩信", "淮阴侯"),
    ("英布", "黥布"), ("陈胜", "陈涉"), ("屈原", "屈平"), ("秦始皇", "秦王政"),
    ("秦始皇", "始皇帝"), ("孔子", "仲尼"), ("李广", "李将军"), ("卫青", "卫将军"),
    ("吕后", "吕太后"), ("汉武帝", "孝武"), ("汉文帝", "孝文"), ("汉景帝", "孝景"),
    ("信陵君", "魏无忌"), ("孟尝君", "田文"), ("春申君", "黄歇"), ("平原君", "赵胜"),
    ("伍子胥", "伍胥"), ("申包胥", "包胥"), ("管仲", "管夷吾"), ("商鞅", "卫鞅"),
    ("孙武", "孙子"), ("孙膑", "孙"), ("苏秦", "苏子"), ("张仪", "张子"),
]


def sentences():
    for path in sorted(CORPUS.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        body = "\n".join(line for line in text.splitlines() if not line.startswith("# "))
        for sent in re.split(r"(?<=[。！？」])", body):
            sent = sent.strip()
            if 6 <= len(sent) <= 120:
                yield path.name, sent


def main() -> None:
    sents = list(sentences())
    for canon, alias in PAIRS:
        hits = [(name, s) for name, s in sents if canon in s and alias in s]
        print(f"\n=== {canon} / {alias}  同句 {len(hits)} 条")
        for name, s in hits[:3]:
            print(f"  [{name}] {s}")


if __name__ == "__main__":
    sys.exit(main())
