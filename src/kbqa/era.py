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
CORPUS = Path(__file__).resolve().parents[2] / "corpus"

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
# 1. 「答案里没有纪年时，去召回片段里找带纪年的句子补一条」——跨篇，串事件：
#    把「刘邦即皇帝位」配成《孝文本纪》的「高祖十一年」，把「项羽自刎」配成「秦二世三年」。
# 2. 「按答案句在段内的位置，找同段上文最近的纪年」——段可能横跨几十年，
#    《高祖本纪》有的段从汉五年一直写到高后八年，于是「即皇帝位」被配成高后八年。
# 结论：只认「答案句自己带着的纪年」。句首裸纪年（「五年，…」）另算，且必须
# 同篇出现过「汉元年」才按汉纪年推，并明确写成推定。


@lru_cache(maxsize=200)
def chapter_text(doc_id: str) -> str:
    path = CORPUS / f"{doc_id}.md"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _bare_year_at_start(sentence: str) -> tuple[str, int] | None:
    """句首的裸纪年：「五年，高祖与诸侯兵共击楚军，与项羽决胜垓下」。"""
    match = re.match(rf"^(?P<num>{_NUM})年[，、]", (sentence or "").strip())
    if not match:
        return None
    num = cn_to_int(match.group("num"))
    if not 1 <= num <= 12:
        return None
    return f"{match.group('num')}年", num


def _chapter_of(contexts) -> str:
    for item in contexts or []:
        chunk = getattr(item, "chunk", None)
        if chunk is not None:
            return getattr(chunk, "doc_id", "") or ""
    return ""


def annotate(question: str, answer: str, contexts=None) -> str:
    """问年份时补一行公元年，依据只取答案句自己。

    1. 句中有显式纪年（「二世元年」「汉五年」）——直接换算；
    2. 句首是裸纪年（「五年，…」）——同篇有「汉元年」才按汉纪年推，并写明是推断。
    """
    if not answer or not YEAR_ASK.search(question or ""):
        return answer
    found = find_era(answer)
    if found:
        raw, bce = found
        return f"{answer}\n\n（按通行年表换算：原文「{raw}」约为{_fmt(bce)}；年表为外部纪年，非《史记》原文。）"
    doc_id = _chapter_of(contexts)
    if not doc_id or "汉元年" not in chapter_text(doc_id):
        return answer
    for sentence in re.split(r"(?<=[。！？])", answer):
        bare = _bare_year_at_start(sentence)
        if not bare:
            continue
        raw, num = bare
        bce = load_eras()["高祖"] + num - 1
        return (
            f"{answer}\n\n"
            f"（答案句首只写「{raw}」，未写朝代；本篇以「汉元年」起纪年，"
            f"按通行年表推为汉{raw}，约为{_fmt(bce)}。这是依同篇纪年体例推定，非原句直书；"
            f"年表为外部纪年，非原文。）"
        )
    return answer
