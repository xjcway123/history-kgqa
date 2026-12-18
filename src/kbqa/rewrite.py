"""查询改写：多查询扩展 + 指代消解。

两类改写分别解决两个真实失败：
1. 口语化提问 vs 制度书面语 —— 用同义改写扩大召回面；
2. 多轮追问里的「那…呢」「它」—— 用历史对话把指代补全，否则检索必然跑偏。
"""

from __future__ import annotations

import re

from .llm import LLMClient, extract_json_array
from .text import tokenize
from .aliases import canonical_of, find_names, group

PRONOUNS = ("它", "这个", "那个", "该", "上述", "这项", "那条", "此")
FOLLOWUP_MARKERS = ("那", "还有", "另外", "呢")

REWRITE_PROMPT = (
    "你是古籍检索助手。把用户的白话问题改写成 {n} 条适合检索《史记》原文的查询，要求：\n"
    "1. 补全指代（结合对话历史）；2. 用史书里的表述（如「卒」「伐」「季父」「曰」），而不是白话；\n"
    "3. 不要臆造答案，不要包含「请问」这类客套词；4. 每条控制在 20 字以内。\n"
    "只输出 JSON 数组，例如 [\"项梁 季父 项羽\",\"项羽 叔父\"]。"
)


def _history_lines(history: list[dict] | None, limit: int = 4) -> str:
    if not history:
        return ""
    lines = []
    for item in history[-limit:]:
        role = "用户" if item.get("role") == "user" else "助手"
        lines.append(f"{role}：{item.get('content', '')[:200]}")
    return "\n".join(lines)


class QueryRewriter:
    def __init__(self, llm: LLMClient | None = None, num: int = 3):
        self.llm = llm
        self.num = max(1, num)

    # ------------------------------------------------------------------ rules
    def _rule_variants(self, question: str, history: list[dict] | None) -> list[str]:
        variants = [question]
        needs_context = any(p in question for p in PRONOUNS) or any(
            question.strip().startswith(m) for m in FOLLOWUP_MARKERS
        )
        if history and needs_context:
            last_user = next(
                (h.get("content", "") for h in reversed(history) if h.get("role") == "user"), ""
            )
            if last_user:
                resolved = f"{last_user.strip('？?')}，{question}"
                variants.append(re.sub(r"^那|^还有|^另外", "", resolved).strip())
        return [v for v in variants if v.strip()]

    # -------------------------------------------------------------------- llm
    def _llm_variants(self, question: str, history: list[dict] | None) -> list[str]:
        if self.llm is None or not self.llm.available:
            return []
        messages = [
            {"role": "system", "content": REWRITE_PROMPT.format(n=self.num)},
            {
                "role": "user",
                "content": (
                    f"对话历史：\n{_history_lines(history) or '（无）'}\n\n当前问题：{question}"
                ),
            },
        ]
        try:
            out = self.llm.chat(messages, temperature=0.2, max_tokens=300)
        except Exception:
            return []
        return extract_json_array(out)[: self.num]

    def rewrite(self, question: str, history: list[dict] | None = None) -> list[str]:
        variants = self._llm_variants(question, history)
        if not variants:
            variants = self._rule_variants(question, history)
        else:
            variants = [question, *variants]
        # 口语化提问补上书面术语，让检索能在制度原文里对上号
        expansion = expand_query(question)
        if expansion:
            variants.append(f"{question} {expansion}")
        # 别称扩展只放在图谱作答与多跳的实体识别里：实测把它做成额外查询条，
        # 会让融合排序被低质片段摊薄（MRR 0.648→0.627），得不偿失。
        # 去重（保序）
        seen: set[str] = set()
        out: list[str] = []
        for item in variants:
            key = item.strip()
            if key and key not in seen:
                seen.add(key)
                out.append(key)
        return out


def keyword_query(question: str) -> str:
    """关键词式查询，只喂给 BM25：向量模型对「空格分隔的关键词串」不敏感，喂进去只会引入噪声。"""
    return " ".join(tokenize(question))


# 白话 → 文言扩展表，文言（史记原文）与用户提问几乎不用同一批词，
# 这里只做「补词」不做改写：命中即把史书里的说法追加到查询，扩大召回面。
# 例：问「项羽的叔叔是谁」，原文写的是「其季父项梁」，不补词 BM25 一个都对不上。
EXPANSIONS: list[tuple[str, str]] = [
    ("叔叔|叔父|大伯|伯父|舅舅", "季父 叔父 父"),
    ("父亲|爸爸|其父|老爸", "父 考 先"),
    ("儿子|孩子|继承人", "子 太子 嗣"),
    ("死|去世|亡故|丧命|怎么死的", "卒 崩 薨 诛 杀 自杀 死"),
    ("打仗|战争|交战|出兵|打起来", "伐 攻 击 破 战 围"),
    ("官职|职务|当什么官|任命|拜官", "为 拜 丞相 将 相 御史"),
    ("哪一年|哪年|几年|什么年份|年代|什么时候", "元年 年 岁 立"),
    ("消灭|灭掉|亡国|被灭", "灭 亡 虏 破"),
    ("说过|说|讲了|回答说", "曰 谓 言 对曰"),
    ("逃跑|跑了|逃走|逃", "走 亡 遁 去"),
    ("造反|反叛|背叛|叛变", "反 叛 畔"),
    ("分封|封为|封侯|封王", "封 王 侯 立"),
    ("都城|国都|首都|定都", "都 咸阳 徙"),
    ("宴会|酒席|请客|喝酒", "宴 会 酒 置酒"),
    ("陵墓|坟墓|陪葬", "葬 陵 冢"),
    ("身高|长相|容貌|相貌", "长 状貌 美 大"),
    ("军队|兵马|士兵", "兵 军 卒 骑"),
    ("计谋|主意|献策", "计 谋 说 策"),
    ("谁|什么人|何人", "谁 何人 其"),
]

# 「鸿门宴」这三个字《史记》里一次都没出现，原文只写「至鸿门」「军霸上」。
# 这类后人给事件起的名字，是古籍问答最典型的词面鸿沟：不补别名，检索必空。
EVENT_ALIASES: list[tuple[str, str]] = [
    ("鸿门宴", "鸿门 项王 沛公 樊哙 玦"),
    ("巨鹿之战|巨鹿", "巨鹿 项羽 章邯 釜 甑"),
    ("垓下|四面楚歌|乌江自刎", "垓下 楚歌 乌江 项王"),
    ("长平之战|长平", "长平 白起 赵括"),
    ("焚书坑儒|坑儒", "焚书 坑 术士 儒"),
    ("沙丘之变|沙丘", "沙丘 始皇 崩 赵高"),
    ("指鹿为马", "鹿 马 赵高 二世"),
    ("荆轲|刺秦王", "荆轲 匕首 秦王 督亢"),
    ("完璧归赵|负荆请罪|将相和", "蔺相如 廉颇 璧 谢罪"),
    ("陈胜吴广|大泽乡起义|揭竿而起", "陈涉 吴广 大泽 起义"),
    ("楚汉相争|楚汉之争", "楚汉 项王 汉王 相持"),
    ("秦灭六国|统一六国|灭六国", "灭 六国 秦王 并天下"),
    ("卧薪尝胆|勾践灭吴", "勾践 吴王 夫差 会稽"),
    ("商鞅变法|商鞅", "商鞅 变法 秦 卫鞅"),
    ("管鲍之交|管仲", "管仲 鲍叔 齐"),
    ("赵氏孤儿", "赵 屠岸贾 程婴 杵臼"),
    ("缇萦救父|缇萦", "缇萦 淳于 肉刑 文帝"),
    ("张骞出使西域|张骞", "张骞 大月氏 西域 凿空"),
    ("韩信|胯下之辱|淮阴侯", "韩信 淮阴 胯下 齐王"),
    ("萧何月下追韩信|萧何", "萧何 韩信 追 丞相"),
    ("毛遂自荐|毛遂", "毛遂 平原君 楚"),
]

# 人名消歧：用户用后世通名（刘邦、秦始皇），《史记》原文用另一套称谓（高祖、沛公、始皇帝）。
# 这是古籍检索最硬的一道坎——不补称谓，问「刘邦」在原文里几乎一个字都对不上。
PERSON_ALIASES: list[tuple[str, str]] = [
    ("刘邦|汉高祖", "高祖 沛公 汉王 刘季"),
    ("秦始皇|嬴政", "始皇帝 秦王政 秦始皇帝"),
    ("秦二世|胡亥", "二世 胡亥"),
    ("陈胜", "陈涉"),
    ("项羽", "项籍 项王"),
    ("张良", "子房 留侯"),
    ("英布", "黥布"),
    ("吕后|吕雉", "吕太后 吕后"),
    ("汉武帝|刘彻", "孝武 今上"),
    ("汉文帝|刘恒", "孝文 代王"),
    ("汉景帝|刘启", "孝景 太子"),
    ("孔子|孔丘", "仲尼 孔子"),
    ("屈原", "屈平"),
    ("李广", "李将军"),
    ("卫青", "卫将军 大将军"),
    ("霍去病", "骠骑 霍"),
    ("范雎", "范睢"),
    ("信陵君|魏无忌", "魏公子 信陵君"),
    ("孟尝君|田文", "孟尝君 田文"),
    ("平原君|赵胜", "平原君"),
    ("春申君|黄歇", "春申君"),
    ("周勃", "绛侯 周勃"),
    ("陈平", "陈丞相 陈平"),
]


def expand_query(question: str) -> str:
    """返回补词后的查询；没有命中扩展表时返回空串。"""
    extra: list[str] = []
    for pattern, terms in (*EXPANSIONS, *EVENT_ALIASES, *PERSON_ALIASES):
        if re.search(pattern, question):
            extra.append(terms)
    return " ".join(dict.fromkeys(extra))


def alias_variants(question: str, limit: int = 2) -> list[str]:
    """把问句里的人名换成同一人的另一种写法，返回独立查询条（当前未接入检索）。

    留作后续实验入口：单独成条不稀释原问句的 BM25，但要接到重排之后再融合才有收益。
    """
    out: list[str] = []
    for name in find_names(question):
        canon = canonical_of(name)
        target = canon if canon != name else next((n for n in group(name) if n != name), "")
        if not target or target in question:
            continue
        variant = question.replace(name, target)
        if variant != question and variant not in out:
            out.append(variant)
        if len(out) >= limit:
            break
    return out
