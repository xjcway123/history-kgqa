"""人物年表验收：年头必须来自原文那句话，且不许靠猜朝代。

四条：
1. 陈胜 → 原文「秦二世元年」→ 前209；
2. 项羽 → 汉元年封诸侯王 → 前206；
3. 商鞅 → 不许出现「秦十年」这种算不实的年份（秦十年可能是孝公十年，也可能是始皇十年）；
4. 每一条句子的原文都能在自己的篇目里逐字找到。

用法：
    python eval/eval_timeline.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kbqa.timeline import CORPUS, _chapters, person_timeline  # noqa: E402


def main() -> int:
    failed: list[str] = []

    def check(ok: bool, note: str) -> None:
        print(f"{'PASS' if ok else 'FAIL'}  {note}")
        if not ok:
            failed.append(note)

    chen = person_timeline("陈胜")
    check(any(r["bce"] == -209 for r in chen), "陈胜：秦二世元年 → 前209")

    xiang = person_timeline("项羽")
    check(any(r["bce"] == -206 for r in xiang), "项羽：汉元年封诸侯王 → 前206")
    # 注意符号：前206 记作 -206，比 -202 更早，所以「不晚于前202」是 bce <= -202
    check(all(r["bce"] <= -202 for r in xiang), "项羽：没有晚于前202的纪年（本人前202自刎）")

    shang = person_timeline("商鞅")
    check(not any(r["era"] == "秦十年" for r in shang), "商鞅：不把「秦十年」当成始皇十年")

    body_by_doc = {doc_id: body for doc_id, _title, body in _chapters()}
    missing = 0
    total = 0
    for who in ("项羽", "刘邦", "韩信", "陈胜"):
        for row in person_timeline(who):
            total += 1
            body = body_by_doc.get(row["doc_id"], "")
            if row["sentence"] not in body.replace(" ", "").replace("\n", ""):
                missing += 1
                print(f"  ! 找不到：{who} 《{row['chapter']}》 {row['sentence'][:30]}")
    check(missing == 0, f"逐字回查：{total} 条句子全部能在原文定位（缺 {missing} 条）")

    print(f"\n{'全部通过' if not failed else f'{len(failed)} 项未过'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
