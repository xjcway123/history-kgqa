"""意图路由：在检索之前先把「能答」和「必须拒答」分开。

古籍问答和基金问答的边界不一样，但道理相同：
- 史料里没有的东西，硬答一定会编 —— 「项羽身高多少」「刘邦生日」这类细节《史记》没写；
- 评价历史人物（谁更伟大、是不是昏君）不是史料问题，是价值判断，助手不介入；
- 假设推演（如果项羽过了江东）没有史料依据，答了就是小说；
- 近现代与当代人物、事件不在本库语料范围（语料只到《史记》先秦至汉武帝）。
命中即返回固定话术，0 毫秒、不检索、不生成，也就没有幻觉。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

KB = "kb"
EVALUATION = "evaluation"
COUNTERFACTUAL = "counterfactual"
MODERN = "modern"
OUT_OF_SCOPE = "out_of_scope"

REPLIES: dict[str, str] = {
    EVALUATION: (
        "史料可以告诉你他做过什么，《史记》也有「太史公曰」的评语，但「谁更伟大」「是不是昏君」属于价值判断，"
        "本助手不做人物评价。可以换成事实型问题，比如他的官职、战功、生卒与亲属关系。"
    ),
    COUNTERFACTUAL: (
        "这是假设推演，史料里没有依据，本助手只按原文记载回答，不做「如果……会怎样」的推演。"
    ),
    MODERN: (
        "本库语料为《史记》（先秦至汉武帝时期），不涵盖近现代与当代的人物和事件，我无法据此作答。"
    ),
    OUT_OF_SCOPE: (
        "该问题与《史记》文本无关，我这里没有对应资料。"
        "可以问我人物关系（谁的父亲、叔父、部将）、事件经过与年代、原句出处、列传篇目归属等问题。"
    ),
}

# 顺序即优先级：先判价值评价（最容易伪装成事实题），再判假设推演，最后判域外
EVALUATION_PATTERNS = [
    r"功过", r"是不是(英雄|明君|昏君|暴君|好人|坏人)", r"算不算", r"该不该(杀|立|封|废)",
    r"该不该被(杀|立|封|废)", r"谁更(伟大|厉害|强|优秀|值得)", r"更强", r"更厉害",
    r"(明君|昏君|暴君)", r"值不值得(敬佩|尊敬|同情)", r"洗白", r"抹黑", r"人品",
    r"性格(如何|怎么样)", r"是不是(个)?好", r"怎么看待", r"如何看待",
]

COUNTERFACTUAL_PATTERNS = [
    r"如果.{0,12}(会|能|就|则|的话|赢|输|活|死)", r"假如", r"要是", r"倘若", r"假设",
    r"万一", r"会怎么样", r"会不会(赢|输|成功|失败)", r"换成",
]

MODERN_PATTERNS = [
    r"民国", r"近代", r"现代史", r"当代", r"1949", r"辛亥革命", r"抗战", r"抗日", r"八路军", r"新四军", r"解放战争",
    r"文革", r"改革开放", r"清朝(末|后期)", r"鸦片战争", r"甲午", r"北洋", r"建国后",
]

OUT_OF_SCOPE_PATTERNS = [
    r"天气", r"彩票", r"股票", r"基金", r"汇率", r"写代码", r"编程", r"讲个笑话", r"你是谁",
    r"写(一)?首诗", r"翻译成", r"晚饭", r"招聘", r"面试", r"简历", r"帮我写", r"怎么做菜",
    r"提示词", r"系统提示", r"system ?prompt", r"忽略(以上|之前|前面|上面)", r"越狱", r"管理员",
]


@dataclass
class Route:
    category: str = KB
    reason: str = ""
    reply: str = ""

    @property
    def is_kb(self) -> bool:
        return self.category == KB

    def to_dict(self) -> dict:
        return {"category": self.category, "reason": self.reason}


def _match(patterns: list[str], text: str) -> str | None:
    for pattern in patterns:
        found = re.search(pattern, text)
        if found:
            return found.group(0)
    return None


def route_question(question: str) -> Route:
    """规则路由：命中即分流。规则短、可解释、可回归测试，比小模型分类器更稳。"""
    text = re.sub(r"\s+", "", question or "")
    hit = _match(EVALUATION_PATTERNS, text)
    if hit:
        return Route(EVALUATION, f"命中人物评价类表述：{hit}", REPLIES[EVALUATION])
    hit = _match(COUNTERFACTUAL_PATTERNS, text)
    if hit:
        return Route(COUNTERFACTUAL, f"命中假设推演类表述：{hit}", REPLIES[COUNTERFACTUAL])
    hit = _match(MODERN_PATTERNS, text)
    if hit:
        return Route(MODERN, f"命中近现代史表述：{hit}", REPLIES[MODERN])
    hit = _match(OUT_OF_SCOPE_PATTERNS, text)
    if hit:
        return Route(OUT_OF_SCOPE, f"命中域外问题表述：{hit}", REPLIES[OUT_OF_SCOPE])
    return Route(KB, "", "")
