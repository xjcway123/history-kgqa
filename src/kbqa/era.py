"""纪年换算：把原文的「汉五年」「二世元年」这类纪年，换成公元前后的公元年。

为什么单独一层、且只做「附加注释」：原文写的是帝王纪年，直接答「哪一年」时读者
算不出来；但公元年是**换算结果**、不是《史记》原文，所以：

1. 只在问句明确问年份时才加（「哪一年」「哪年」「什么时候」）；
2. 一律标「按通行年表」，与原文引文分开放，不混进引文里；
3. 年表（`kg/era_table.json`）是外部通行纪年，注释里写明它不属于语料。

没有前缀的「五年」「三年」不换算——同一篇里可能同时存在秦纪年与汉纪年，猜错比不答更糟。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ERA_PATH = Path(__file__).resolve().parents[2] / "kg" / "era_table.json"

# 问句是否在问年份
YEAR_ASK = re.compile(r"(哪一年|哪年|什么年|几年|公元|什么时候)")

_NUM = "元|二|三|四|五|六|七|八|九|十|十一|十二|十三|十四|十五|十六|十七|十八|十九|二十|二十一|二十二|二十三|二十四|二十五|二十六|二十七|二十八|二十九|三十"
CN_DIGITS = {"元": 1, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


@lru_cache(maxsize=1)
def load_eras() -> dict[str, int]:
    """返回 {纪年名: 元年对应的公元前年数（负数）}。"""
    rows = json.loads(ERA_PATH.read_text(encoding="utf-8"))["eras"]
    return {row["era"]: int(row["start_bce"]) for row in rows}


def cn_to_int(text: str) -> int:
    """把「元/二/十二/二十一」这类中文数字转成整数。"""
    if text in CN_DIGITS:
        return CN_DIGITS[text]
    if text.startswith("十"):
        return 10 + CN_DIGITS.get(text[1:], 0)
    if "十" in text:
        head, _, tail = text.partition("十")
        return CN_DIGITS[head] * 10 + (CN_DIGITS.get(tail, 0) if tail else 0)
    return CN_DIGITS.get(text, 0)


def _fmt(bce: int) -> str:
    return f"前{-bce}年" if bce < 0 else f"{bce}年"


def _era_regex() -> re.Pattern[str]:
    eras = sorted(load_eras(), key=len, reverse=True)
    alt = "|".join(eras)
    # 「汉五年」「秦二世元年」「孝文二年」：朝代/帝号可有可无，但纪年名必须命中
    return re.compile(rf"(?:秦|汉|孝|高)?(?P<era>{alt})(?P<num>{_NUM})年")


def find_era(text: str) -> tuple[str, int] | None:
    """在正文里找第一个可换算的纪年，返回（原文写法, 公元年）。"""
    match = _era_regex().search(text or "")
    if match:
        era = match.group("era")
        start = load_eras().get(era)
        num = cn_to_int(match.group("num"))
        if start is not None and num > 0:
            return match.group(0), start + num - 1
    # 「汉五年」这种只写朝代、不写帝号的：汉初纪年承高祖，秦则承始皇帝。
    # 只认「汉/秦 + 年数」，且年数在 1–12 之间（再往后就跨帝了，不能猜）。
    bare = re.search(rf"(?P<dyn>汉|秦)(?P<num>{_NUM})年", text or "")
    if bare:
        anchor = "高祖" if bare.group("dyn") == "汉" else "始皇帝"
        num = cn_to_int(bare.group("num"))
        start = load_eras().get(anchor)
        if start is not None and 1 <= num <= 12:
            return bare.group(0), start + num - 1
    return None


# 试过、已回退的方案（留个记号，别再走一遍）：
# 「答案里没有纪年时，去召回片段里找同段/同句带纪年的句子补一条」——不行。
# 实测把「刘邦即皇帝位」配上了《孝文本纪》的「高祖十一年」（段里有「高祖」，但不是同一件事），
# 又把「项羽自刎」配成「秦二世三年」。年份错比没有更糟，所以只保留「答案里本来就有纪年」这一条路。


def annotate(question: str, answer: str) -> str:
    """问句在问年份、且答案正文里本来就有纪年时，追加一行公元年换算。"""
    if not answer or not YEAR_ASK.search(question or ""):
        return answer
    found = find_era(answer)
    if not found:
        return answer
    raw, bce = found
    return f"{answer}\n\n（按通行年表换算：原文「{raw}」约为{_fmt(bce)}；年表为外部纪年，非《史记》原文。）"

