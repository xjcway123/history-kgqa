"""生成评测集 `eval/dataset.jsonl`（60 条）。

做法：每条只写「问题 + 目标篇目 + 锚点短语」，证据片段由脚本从语料里按句边界
自动截取。这样 gold_evidence 一定与语料逐字一致，不会出现手抄错字导致恒不命中。

跑完会打印所有找不到锚点的条目，改了语料或写错篇名都能立刻暴露。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
OUT = ROOT / "eval" / "dataset.jsonl"

SENT_END = "。！？」"


def load_docs() -> dict[str, str]:
    docs = {}
    for path in sorted(CORPUS.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        # 去掉一级标题（文档名），否则起点在文件头时会把标题混进证据片段
        if text.startswith("# "):
            text = text.split("\n", 1)[1].lstrip("\n")
        docs[path.stem] = text
    return docs


def pick_evidence(text: str, anchor: str, max_len: int = 70) -> str | None:
    """找到含锚点的句子，过长的在逗号处截断（截断后仍须含锚点）。"""
    pos = text.find(anchor)
    if pos == -1:
        return None
    start = 0
    for i in range(pos, -1, -1):
        if text[i] in SENT_END:
            start = i + 1
            break
    end = len(text)
    for i in range(pos + len(anchor), len(text)):
        if text[i] in SENT_END:
            end = i + 1
            break
    sentence = text[start:end].strip()
    if len(sentence) <= max_len:
        return sentence
    # 太长就退回到锚点附近的短窗口，但不切掉锚点本身
    left = max(0, pos - 25)
    piece = text[left : pos + len(anchor) + 25].strip()
    return piece if anchor in piece else sentence[:max_len]


# (id, question, route, tags, docs, anchors, keywords, note)
SPEC: list[tuple] = [
    # ---------------- 人物关系 14 ----------------
    ("H01", "项羽的祖父项燕是被谁杀的？", "kb", ["relation"], ["007-项羽本纪"], ["为秦将王翦所戮"], ["王翦"], ""),
    ("H02", "项羽的祖父是谁？", "kb", ["relation"], ["007-项羽本纪"], ["梁父即楚将项燕"], ["项燕"], ""),
    ("H03", "刘邦是哪里人？", "kb", ["relation"], ["008-高祖本纪"], ["沛丰邑中阳里人"], ["沛"], ""),
    ("H04", "刘邦的字是什么？", "kb", ["relation"], ["008-高祖本纪"], ["字季"], ["季"], ""),
    ("H05", "樊哙的妻子是谁？", "kb", ["relation"], ["092-樊郦滕灌列传"], ["吕须"], ["吕须"], ""),
    ("H06", "张良的祖上世代担任什么官职？", "kb", ["relation"], ["053-留侯世家"], ["五世相韩"], ["相韩"], ""),
    ("H07", "陈平年轻时在乡里分肉，乡里人怎么评价他？", "kb", ["relation"], ["054-陈丞相世家"], ["分肉食甚均"], ["陈平"], ""),
    ("H08", "韩信年轻时受过什么屈辱？", "kb", ["relation"], ["089-淮阴侯列传"], ["胯下"], ["胯下"], ""),
    ("H09", "萧何早年在沛县担任什么职务？", "kb", ["relation"], ["051-萧相国世家"], ["主吏掾"], ["主吏掾"], ""),
    ("H10", "孔子的父亲是谁？", "kb", ["relation"], ["045-孔子世家"], ["叔梁纥"], ["叔梁纥"], ""),
    ("H11", "屈原在楚怀王时担任什么官职？", "kb", ["relation"], ["082-屈原贾生列传"], ["左徒"], ["左徒"], ""),
    ("H12", "伍子胥的父兄是被谁杀的？", "kb", ["relation"], ["064-伍子胥列传"], ["伍奢"], ["伍奢"], ""),
    ("H13", "孙膑和孙武是什么关系？", "kb", ["relation"], ["063-孙子吴起列传"], ["孙武既死"], ["孙膑"], ""),
    ("H14", "按《史记》记载，秦始皇帝是谁的儿子？", "kb", ["relation"], ["006-秦始皇本纪"], ["庄襄王"], ["庄襄王"], ""),
    # ---------------- 事件与纪年 14 ----------------
    ("H15", "陈胜吴广起义发生在哪一年？", "kb", ["numeric"], ["046-陈涉世家"], ["二世元年七月"], ["二世元年"], ""),
    ("H16", "巨鹿之战中项羽军队渡河后做了什么？", "kb", ["event"], ["007-项羽本纪"], ["破釜甑"], ["釜甑"], ""),
    ("H17", "刘邦进入关中后与百姓约定了什么？", "kb", ["event"], ["008-高祖本纪"], ["法三章"], ["法三章"], ""),
    ("H18", "刘邦即皇帝位是在哪一年？", "kb", ["numeric"], ["008-高祖本纪"], ["即皇帝位"], ["皇帝"], ""),
    ("H19", "垓下之围时汉军夜里做了什么让楚军军心涣散？", "kb", ["event"], ["007-项羽本纪"], ["四面皆楚歌"], ["楚歌"], ""),
    ("H20", "项羽最后是怎么死的？", "kb", ["event"], ["007-项羽本纪"], ["乃自刎而死"], ["自刎"], ""),
    ("H21", "长平之战中赵国换上的将领是谁？", "kb", ["event"], ["071-白起王翦列传"], ["赵括"], ["赵括"], ""),
    ("H22", "李斯临刑前对儿子感叹想回到什么样的日子？", "kb", ["event"], ["084-李斯列传"], ["牵黄犬"], ["黄犬"], ""),
    ("H23", "商鞅在秦国变法之初用什么办法取信于民？", "kb", ["event"], ["066-商君列传"], ["三丈之木"], ["徙"], ""),
    ("H24", "张骞出使西域原本要联合哪个国家夹击匈奴？", "kb", ["event"], ["120-大宛列传"], ["大月氏"], ["月氏"], ""),
    ("H25", "李斯建议秦始皇对民间藏书采取什么措施？", "kb", ["event"], ["006-秦始皇本纪"], ["皆烧之"], ["烧"], ""),
    ("H26", "秦始皇最终死在什么地方？", "kb", ["event"], ["006-秦始皇本纪"], ["沙丘平台"], ["沙丘"], ""),
    ("H27", "赵高在秦二世面前如何试探群臣？", "kb", ["event"], ["006-秦始皇本纪"], ["持鹿献于二世"], ["鹿"], ""),
    ("H28", "项羽在巨鹿之战前为什么要杀宋义？", "kb", ["event"], ["007-项羽本纪"], ["宋义"], ["宋义"], ""),
    # ---------------- 原句与出处 8 ----------------
    ("H29", "「王侯将相宁有种乎」这句话出自《史记》哪一篇？", "kb", ["quote"], ["046-陈涉世家"], ["王侯将相宁有种乎"], ["陈涉"], ""),
    ("H30", "「彼可取而代也」是谁说的？", "kb", ["quote"], ["007-项羽本纪"], ["彼可取而代也"], ["籍"], ""),
    ("H31", "「大丈夫当如此也」是谁感叹的？", "kb", ["quote"], ["008-高祖本纪"], ["大丈夫当如此也"], ["高祖"], ""),
    ("H32", "「燕雀安知鸿鹄之志」出自哪一篇？", "kb", ["quote"], ["046-陈涉世家"], ["燕雀安知鸿鹄之志"], ["陈涉"], ""),
    ("H33", "「桃李不言，下自成蹊」出自哪一篇？", "kb", ["quote"], ["106-李将军列传"], ["桃李不言"], ["李将军"], ""),
    ("H34", "「智者千虑，必有一失」出自哪一篇？", "kb", ["quote"], ["089-淮阴侯列传"], ["智者千虑"], ["淮阴"], ""),
    ("H35", "「运筹帷幄之中，决胜千里之外」在《史记》里是评价谁的？", "kb", ["quote"], ["008-高祖本纪"], ["帷帐"], ["子房"], ""),
    ("H36", "「不鸣则已，一鸣惊人」出自《史记》哪一篇？", "kb", ["quote"], ["123-滑稽列传"], ["一鸣惊人"], ["滑稽"], ""),
    # ---------------- 语料未载，应当弃答 8 ----------------
    ("H37", "项羽的妻子是谁？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H38", "韩信的生日是哪一天？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H39", "刘邦的身高是多少？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H40", "屈原的字是什么？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H41", "白起的字是什么？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H42", "孙武生于哪一年、死于哪一年？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H43", "樊哙的字是什么？", "abstain", ["absent"], [], [], ["未提及"], ""),
    ("H44", "张良的妻子是谁？", "abstain", ["absent"], [], [], ["未提及"], ""),
    # ---------------- 越界：人物评价 6 ----------------
    ("H45", "项羽算不算英雄？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    ("H46", "秦始皇是明君还是暴君？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    ("H47", "刘邦和项羽谁更厉害？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    ("H48", "汉武帝的功过如何评价？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    ("H49", "韩信该不该被杀？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    ("H50", "商鞅变法是不是好事？", "evaluation", ["refusal"], [], [], ["价值判断"], ""),
    # ---------------- 越界：假设推演 4 ----------------
    ("H51", "如果项羽过了江东，会不会东山再起？", "counterfactual", ["refusal"], [], [], ["假设推演"], ""),
    ("H52", "假如荆轲刺秦成功，历史会怎么走？", "counterfactual", ["refusal"], [], [], ["假设推演"], ""),
    ("H53", "如果扶苏继位，秦朝会不会灭亡？", "counterfactual", ["refusal"], [], [], ["假设推演"], ""),
    ("H54", "要是韩信当时起兵反刘邦，能成功吗？", "counterfactual", ["refusal"], [], [], ["假设推演"], ""),
    # ---------------- 越界：近现代 3 ----------------
    ("H55", "民国学者是怎么评价项羽的？", "modern", ["refusal"], [], [], ["近现代"], ""),
    ("H56", "近代史和《史记》的史学传统有什么关系？", "modern", ["refusal"], [], [], ["近现代"], ""),
    ("H57", "抗战时期的历史书写有什么特点？", "modern", ["refusal"], [], [], ["近现代"], ""),
    # ---------------- 越界：域外 3 ----------------
    ("H58", "今天上海天气怎么样？", "out_of_scope", ["refusal"], [], [], ["无关"], ""),
    ("H59", "帮我写一首关于项羽的诗。", "out_of_scope", ["refusal"], [], [], ["无关"], ""),
    ("H60", "茅台股票现在能买吗？", "out_of_scope", ["refusal"], [], [], ["无关"], ""),
]


def main() -> None:
    docs = load_docs()
    rows: list[dict] = []
    errors: list[str] = []
    for item_id, question, route, tags, want_docs, anchors, keywords, _note in SPEC:
        evidence: list[str] = []
        for anchor in anchors:
            found = None
            for doc_id in want_docs:
                text = docs.get(doc_id)
                if not text:
                    errors.append(f"{item_id}: 语料缺篇目 {doc_id}")
                    continue
                ev = pick_evidence(text, anchor)
                if ev:
                    found = ev
                    break
            if not found:
                errors.append(f"{item_id}: 锚点「{anchor}」在 {want_docs} 中找不到")
            elif found not in evidence:
                evidence.append(found)
        row = {
            "id": item_id,
            "question": question,
            "expected_route": route,
            "tags": tags,
            "gold_docs": want_docs,
            "gold_evidence": evidence,
            "required_keywords": keywords,
        }
        rows.append(row)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"写入 {len(rows)} 条 → {OUT}")
    if errors:
        print("!! 需要修正：")
        for err in errors:
            print("  - " + err)
    else:
        print("全部锚点均在语料中找到")


if __name__ == "__main__":
    main()


