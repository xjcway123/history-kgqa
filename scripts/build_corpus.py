"""把公版《史记》（Project Gutenberg #24226）转成项目语料。

流程：剥掉 Gutenberg 版权头尾 → 按「史記 X」篇名行切篇 → 段落还原（行首两个
全角空格视为新段）→ 繁转简 → 写成 `corpus/序号-篇名.md`。

保留繁体原文不动，只在落盘时转简体：检索端和用户提问都是简体，不转会导致
BM25 词面完全对不上（「項羽」对「项羽」串不起来）。

用法：
    python scripts/build_corpus.py
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from opencc import OpenCC

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "shiji_gutenberg.txt"
OUT = ROOT / "corpus"
MANIFEST = OUT / "MANIFEST.json"

SOURCE_URL = "https://www.gutenberg.org/cache/epub/24226/pg24226.txt"
SOURCE_ID = "Project Gutenberg eBook #24226（史記，司馬遷；Release date 2008-01-10）"
SOURCE_LICENSE = (
    "Project Gutenberg License：美国境内公有领域，可自由复制、赠送、再使用；"
    "仅在再分发时保留 Gutenberg 头尾声明。本项目未做任何改写，仅繁→简字符转换。"
)

HEAD = re.compile(r"^史記\s+(\S+)$")
PARA_INDENT = "\u3000\u3000"

# 十表是侯者名册，句子级检索价值低、噪声高，阶段一先不纳入
SKIP_SUFFIX = ("表",)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def strip_gutenberg(text: str) -> str:
    start = text.find("*** START OF THE PROJECT GUTENBERG EBOOK")
    end = text.rfind("*** END OF THE PROJECT GUTENBERG EBOOK")
    if start == -1 or end == -1:
        raise SystemExit("找不到 Gutenberg 正文边界")
    body = text[start:end]
    body = body.split("\n", 1)[1]
    return body


def split_sections(body: str) -> list[tuple[str, list[str]]]:
    docs: dict[str, list[str]] = {}
    order: list[str] = []
    title: str | None = None
    paras: list[str] = []
    buf: list[str] = []

    def flush_para() -> None:
        if buf:
            text = "".join(buf).strip()
            if text:
                paras.append(text)
            buf.clear()

    def flush_doc() -> None:
        nonlocal paras
        flush_para()
        if title and paras:
            if title not in docs:
                docs[title] = []
                order.append(title)
            docs[title].extend(paras)
        paras = []

    for raw in body.splitlines():
        line = raw.rstrip("\n")
        stripped = line.strip()
        match = HEAD.match(stripped)
        if match:
            flush_doc()
            title = match.group(1).strip()
            continue
        if title is None:
            continue
        if not stripped:
            flush_para()
            continue
        if stripped.startswith(PARA_INDENT):
            flush_para()
            buf.append(stripped.replace(PARA_INDENT, "", 1))
        else:
            buf.append(stripped)
    flush_doc()
    return [(t, docs[t]) for t in order]


def main() -> None:
    cc = OpenCC("t2s")
    body = strip_gutenberg(SRC.read_text(encoding="utf-8"))
    sections = split_sections(body)

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.md"):
        old.unlink()

    kept = 0
    total_chars = 0
    report: list[tuple[str, int, int]] = []
    for idx, (title_t, paras_t) in enumerate(sections, start=1):
        title = cc.convert(title_t)
        if title.endswith(SKIP_SUFFIX) and "世表" in title or title.endswith("表"):
            continue
        paras = [cc.convert(p) for p in paras_t]
        chars = sum(len(p) for p in paras)
        if chars < 200:
            continue
        name = f"{idx:03d}-{title}.md"
        content = f"# 史记·{title}\n\n" + "\n\n".join(paras) + "\n"
        (OUT / name).write_text(content, encoding="utf-8")
        kept += 1
        total_chars += chars
        report.append((name, len(paras), chars))

    print(f"篇目 {len(sections)} 个，写入 {kept} 篇，正文 {total_chars} 字")
    for name, n_paras, chars in report[:5]:
        print(f"  {name} 段{n_paras} {chars}字")
    print(f"  ...")
    for name, n_paras, chars in report[-3:]:
        print(f"  {name} 段{n_paras} {chars}字")

    # 溯源清单：任何一个字被改过，这里记录的 sha256 就对不上源文件重建结果
    manifest = {
        "source": {
            "id": SOURCE_ID,
            "url": SOURCE_URL,
            "license": SOURCE_LICENSE,
            "file": SRC.name,
            "file_sha256": sha256_of(SRC),
            "file_bytes": SRC.stat().st_size,
        },
        "build": {
            "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "script": "scripts/build_corpus.py",
            "conversion": "opencc t2s（仅繁简字符映射，不改字、不补句、不删段）",
            "paragraph_rule": "行首两个全角空格为新段起点，其余行视为同段续行",
            "docs": kept,
            "chars": total_chars,
            "skipped": "十表（侯者名册）与不足 200 字的残篇",
        },
        "docs": [
            {"file": name, "paragraphs": n_paras, "chars": chars, "sha256": sha256_of(OUT / name)}
            for name, n_paras, chars in report
        ],
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"溯源清单 → {MANIFEST}")


if __name__ == "__main__":
    main()
