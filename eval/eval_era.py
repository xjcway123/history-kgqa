"""纪年验收：只认「答案句自己带依据」的年份。

三类：
1. 句中有显式纪年 → 直接换算（陈涉世家「二世元年」→ 前209）；
2. 句首裸纪年 → 同篇有「汉元年」才推，且必须写明是推定（高祖本纪「五年」→ 前202）；
3. 句中、句首都没纪年 → 不许编（刘邦即皇帝位、项羽自刎）。

第 3 类是重点：这轮之前试过跨段/跨篇去凑年份，把「即皇帝位」配成前180、
把「自刎」配成前209，错得比不答更糟。

用法：
    python eval/eval_era.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kbqa.config import RunConfig, Settings  # noqa: E402
from kbqa.rag import RagPipeline  # noqa: E402

# (问句, 必须出现的串, 必须不出现的串, 说明)
CASES: list[tuple[str, list[str], list[str], str]] = [
    ("陈胜吴广起义发生在哪一年？", ["前209", "二世元年"], [], "显式纪年：二世元年"),
    ("垓下之围发生在哪一年？", ["前202", "推定"], [], "句首裸纪年：汉五年"),
    ("刘邦即皇帝位是哪一年？", [], ["前180", "前202"], "句内无纪年，不许凑年份"),
    ("项羽是在哪一年自刎的？", [], ["前209", "前202"], "句内无纪年，不许凑年份"),
    ("鸿门宴发生在哪一年？", [], ["前206"], "句内无纪年，不许凑年份"),
]


def main() -> int:
    pipeline = RagPipeline(Settings.from_env())
    pipeline.load()
    if pipeline.stale:
        print("索引与语料不一致，先 build 再跑验收")
        return 2
    cfg = RunConfig()
    failed = []
    for question, must, must_not, note in CASES:
        text = pipeline.answer(question, cfg=cfg).text.replace("\n", " ")
        ok = all(w in text for w in must) and not any(w in text for w in must_not)
        print(f"{'PASS' if ok else 'FAIL'}  {question}  {note}")
        if not ok:
            tail = text[-110:]
            failed.append((question, must, must_not, tail))
    print(f"\n{len(CASES) - len(failed)}/{len(CASES)} 通过")
    for question, must, must_not, tail in failed:
        print(f"  ! {question} 需含 {must} / 不得含 {must_not}：…{tail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
