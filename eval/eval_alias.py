"""别称归一验收：用同一人的不同写法问同一件事，答案必须一致。

这批题覆盖三类别称——名/字（项籍↔项羽）、封号（淮阴侯→韩信）、后世通名（刘邦→高祖）。
期望值都取自原文，不是我们自己定的口径：改的不是答案，而是能不能认出问的是谁。

用法：
    python eval/eval_alias.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kbqa.config import RunConfig, Settings  # noqa: E402
from kbqa.rag import RagPipeline  # noqa: E402

CASES: list[tuple[str, list[str], str]] = [
    # 问句, 答案里必须出现的词（全部命中才算过）, 说明
    ("项王的叔父是谁？", ["项梁"], "封号称谓 → 项籍 → 叔父边"),
    ("项羽的叔父是谁？", ["项梁"], "字号称谓 → 项籍 → 叔父边"),
    ("项梁的侄子是谁？", ["项籍"], "反向问侄子"),
    ("亚父是谁？", ["范增"], "称号身份句"),
    ("淮阴侯是谁？", ["韩信"], "封号身份句"),
    ("留侯指的是谁？", ["张良"], "封号身份句"),
    ("陈涉是谁？", ["陈胜"], "字→名"),
    ("英布是谁？", ["黥布"], "后世通名→原文名"),
    ("刘邦是谁？", ["高祖"], "后世通名→原文称谓"),
    ("项羽的祖父是谁？", ["项燕"], "两跳：叔父之父"),
    ("项燕的孙子是谁？", ["项籍"], "两跳反向"),
    ("项梁和项籍是什么关系？", ["叔侄"], "配对关系"),
]


def main() -> int:
    settings = Settings.from_env()
    pipeline = RagPipeline(settings)
    pipeline.load()
    if pipeline.stale:
        print("索引与语料不一致，先 build 再跑验收")
        return 2
    cfg = RunConfig()
    failed = []
    print(f"{'问句':<22}{'结果':<6}答案")
    print("-" * 88)
    for question, expect, note in CASES:
        answer = pipeline.answer(question, cfg=cfg)
        text = answer.text.replace("\n", " ")
        ok = all(word in text for word in expect)
        print(f"{question:<22}{'PASS' if ok else 'FAIL':<6}{text[:64]}")
        if not ok:
            failed.append((question, expect, note, text[:120]))
    print("-" * 88)
    print(f"{len(CASES) - len(failed)}/{len(CASES)} 通过")
    for question, expect, note, text in failed:
        print(f"  ! {question} 期望含 {expect}（{note}）：{text}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
