"""确定性校验器：LLM 只负责「提候选」，能不能进图谱由这里说了算。

四条硬规则（任何一条不满足就丢弃）：
1. quote 必须逐字出现在对应篇的语料里（不是「大致一样」，是 `in` 判定）；
2. subject 与 object 都必须出现在 quote 里（否则这条边没有原文支撑）；
3. relation 必须在白名单内；
4. 两个名字都必须是 2–5 个汉字，且不是「之/其/是」这类虚词开头，且不在停用表里。

用法（脚本内 import）：
    from kg.validate import Corpus, validate_triple
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"

RELATIONS = {
    "CHILD_OF",      # A 是 B 的孩子
    "PARENT_OF",     # A 是 B 的父母
    "SIBLING_OF",    # A 与 B 同辈（兄弟/姐妹）
    "UNCLE_OF",      # A 是 B 的叔父/季父/伯父
    "GRANDPARENT_OF",  # A 是 B 的祖父/祖母
}

NAME_RE = re.compile(r"^[\u4e00-\u9fa5]{2,5}$")
# 上古单字名（尧舜禹鲧契稷益等）在《史记》里合法，单独放行，其余单字名一律拒
SINGLE_OK = {"尧", "舜", "禹", "鲧", "契", "稷", "益", "羿", "汤", "发", "启", "癸", "桀", "纣"}
BAD_HEAD = ("之", "其", "是", "此", "则", "乃", "而", "以", "为", "所")
KIN_WORDS = {"昆弟", "四男", "一女", "二女", "两女", "少子", "长子", "中子", "次子", "庶子", "诸子", "爱子", "本王", "诸王"}
STOP = {
    "三年", "元年", "诸生", "先生", "天下", "诸侯", "百姓", "群臣", "太子", "王后",
    "公子", "将军", "丞相", "御史", "大夫", "元年", "正月", "二世", "始皇",
}


@dataclass
class Corpus:
    docs: dict[str, str]

    @classmethod
    def load(cls) -> "Corpus":
        return cls({p.stem: p.read_text(encoding="utf-8") for p in sorted(CORPUS.glob("*.md"))})

    def contains(self, chapter: str, quote: str) -> bool:
        text = self.docs.get(chapter, "")
        return bool(quote) and quote in text


def _ok_name(name: str) -> bool:
    if len(name or "") == 1:
        return name in SINGLE_OK
    if not NAME_RE.match(name or ""):
        return False
    if name.startswith(BAD_HEAD) or name in STOP:
        return False
    return True


def validate_triple(triple: dict, corpus: Corpus) -> tuple[bool, str]:
    subj = (triple.get("subject") or "").strip()
    obj = (triple.get("object") or "").strip()
    rel = (triple.get("relation") or "").strip().upper()
    quote = (triple.get("quote") or "").strip()
    chapter = (triple.get("chapter") or "").strip()

    if rel not in RELATIONS:
        return False, f"关系不在白名单：{rel}"
    if not _ok_name(subj) or not _ok_name(obj):
        return False, f"名字不合规：{subj}/{obj}"
    if subj == obj:
        return False, "两端同名"
    if not corpus.contains(chapter, quote):
        return False, "引文不在该篇语料里"
    if subj not in quote:
        return False, f"主体「{subj}」不在引文里"
    if obj not in quote:
        return False, f"客体「{obj}」不在引文里"
    # 「立灵公季父悼子，是为简公」：原文说悼子就是简公，同一个人不能互为叔侄
    for name in (subj, obj):
        if f"是为{name}" in quote or f"是为{name}，" in quote:
            return False, f"「{name}」在引文里被指为同一人的别名（是为…），关系自指"
    # 「大业取少典之子，曰女华」是婚姻不是生育；PARENT_OF 必须在引文里有「生」或「子/女」直陈
    if rel == "PARENT_OF" and ("娶" in quote or "取" in quote) and "生" not in quote:
        return False, "引文是婚姻关系（娶/取），不是生育关系"
    # 「子家生箕，字子京」：字X 说明 X 是同一人的字，不是两个人的关系
    for name in (subj, obj):
        if f"字{name}" in quote or f"{name}，字" in quote:
            return False, f"「{name}」是同一人的字（字…），关系自指"
    # 亲属称谓不是人名
    if subj in KIN_WORDS or obj in KIN_WORDS:
        return False, "亲属称谓被当成人名"
    # 复合称谓被当成人名：「赵高昆弟」「庄公有宠妾」「韩生孙商」
    if any(w in subj or w in obj for w in ("昆弟", "兄弟", "宠妾", "孙商", "本王", "本", "诸", "两女")):
        return False, f"复合称谓不是人名：{subj}/{obj}"
    # 「康王宠弟公子围」是兄弟，不是父子（弟/兄 修饰的是主体，不是客体）
    if rel == "CHILD_OF":
        for name in (subj, obj):
            if re.search(rf"(宠)?(弟|兄|季父|叔父|伯父){name}", quote):
                return False, f"引文明说是「弟/兄/季父{name}」，是兄弟/叔侄，不是父子"
    # 「樗里子者，名疾，秦惠王之弟也」：X之弟说明 X 是弟，关系方向反了
    if rel in ("PARENT_OF", "CHILD_OF"):
        for name in (subj, obj):
            if f"{name}之弟" in quote or f"{name}之兄" in quote:
                return False, f"引文说「{name}之弟/之兄」，是兄弟不是父子"
    # 「武公生女为鲁惠公夫人，生鲁桓公」：生的是女儿，鲁桓公是外孙
    if rel == "PARENT_OF" and re.search(r"生女为|女为.*夫人", quote):
        return False, "引文是「生女为…夫人」，隔了一代，不是直系"
    # 「夷吾母，重耳母女弟也」是两家母亲互为姐妹，不是父子关系
    if ("女弟" in quote or "母女弟" in quote) and rel in ("PARENT_OF", "CHILD_OF"):
        return False, "引文是「母女弟」（母亲互为姐妹），不是直接亲属"
    return True, ""


def main() -> None:
    """自检：把 kg/triples*.jsonl 全过一遍校验器，报告通过率。"""
    import json

    corpus = Corpus.load()
    for path in sorted(ROOT.glob("kg/triples*.jsonl")):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        bad = [(r, validate_triple(r, corpus)) for r in rows]
        fails = [(r, why) for r, (ok, why) in bad if not ok]
        print(f"{path.name}: {len(rows)} 条，通过 {len(rows) - len(fails)}，不通过 {len(fails)}")
        for r, why in fails[:8]:
            print(f"  ! {r.get('subject')}-{r.get('relation')}-{r.get('object')}：{why}")


if __name__ == "__main__":
    main()
