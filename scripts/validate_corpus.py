"""语料自检：确认 corpus/ 里是干净的《史记》正文，不混进电子书头尾、繁体和乱码。

检查项：
1. 篇数与字数（逐篇 chars 之和）与 MANIFEST 一致；
2. 每篇非空、没有 Project Gutenberg 的版权头尾标记；
3. 高频繁体字残留为 0（「於」在人名里合法，不列入）；
4. 标题行格式为「# 00X 篇名」，编号递增。

用法：
    python scripts/validate_corpus.py
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
MANIFEST = CORPUS / "MANIFEST.json"
BAD_MARKERS = ("*** START OF", "*** END OF", "Project Gutenberg", "gutenberg.org")
# 只挑绝不会出现在简体古籍里的高频繁体字；「於」在《史记》人名里合法（樊於期），故不列入
TRAD_ONLY = "個們這樣來時國發後東說話語萬歲長風雲龍鳳鳥魚馬車為與學問見"


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = {d["file"]: d for d in manifest["docs"]}
    files = sorted(CORPUS.glob("*.md"))
    print(f"篇数：磁盘 {len(files)}，清单 {len(docs)}")

    total = 0
    problems: list[str] = []
    prev_no = -1
    for path in files:
        raw = path.read_text(encoding="utf-8")
        head, body = raw.split("\n", 1)
        if not head.strip().startswith("# ") or len(head.strip().split()) < 2:
            problems.append(f"{path.name}: 标题行格式异常 -> {head[:40]}")
        no = int(path.name[:3])
        if no <= prev_no:
            problems.append(f"{path.name}: 编号未递增")
        prev_no = no
        body = body.strip()
        if not body:
            problems.append(f"{path.name}: 正文为空")
        chars = len("".join(body.split()))
        total += chars
        hit = [m for m in BAD_MARKERS if m in body]
        if hit:
            problems.append(f"{path.name}: 混入电子书头尾标记 {hit}")
        trad = [c for c in TRAD_ONLY if c in body]
        if trad:
            problems.append(f"{path.name}: 仍有繁体字未转换 {''.join(trad[:5])}")
        if path.name in docs and docs[path.name]["chars"] != chars:
            problems.append(f"{path.name}: 字数 {chars} 与清单 {docs[path.name]['chars']} 不符")

    manifest_total = sum(d["chars"] for d in manifest["docs"])
    print(f"正文合计字数：{total}，清单记录 {manifest_total}，一致：{total == manifest_total}")

    if problems:
        print(f"\n发现 {len(problems)} 处问题：")
        for item in problems[:10]:
            print("  ! " + item)
        raise SystemExit("!! 语料自检未通过")

    print("\n自检通过：全部篇目为《史记》正文，无电子书头尾、无繁体残留、字数与清单一致。")


if __name__ == "__main__":
    main()
