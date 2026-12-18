"""Streamlit 前端：上传文档 → 建索引 → 多轮问答 → 查看引用与检索过程。

启动：streamlit run app/streamlit_app.py

界面取舍：首屏先讲清"能答什么 / 不答什么"，给四个可一键试的示例问题；
默认只露出答案与一行式引用摘要，检索过程收进折叠区，参数与上传收进侧栏折叠区。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

# 云端按「热重跑脚本」更新代码，进程不重启。历史做法还会删 sys.modules 里的
# kbqa 再 rerun，实测会抛 KeyError: 'kbqa.index.vector_store'，也可能卡在冷启动，
# 已去掉。现在只做一件事：版本变了就清一次 cache_resource，让旧流水线（连同它的
# 索引）被释放，避免新旧两份同时驻留顶爆 1GB 上限；模块本身靠云端重启加载。
CODE_VERSION = "2026-12-18-era1-timeline"
if st.session_state.get("_code_version") != CODE_VERSION:
    st.cache_resource.clear()
    # 云端热重跑只重执行本脚本、不换进程，上一版 import 过的 kbqa.* 会留在
    # sys.modules 里，于是「代码更新了但行为没变」。这里把整包清掉让下面的
    # import 重新加载；先清 cache_resource，避免旧流水线对象还攥着旧类。
    try:
        import importlib

        for _name in [m for m in list(sys.modules) if m == "kbqa" or m.startswith("kbqa.")]:
            del sys.modules[_name]
        importlib.invalidate_caches()
    except Exception:  # 清不动就照旧跑，云端重启后会自然生效
        pass
    st.session_state["_code_version"] = CODE_VERSION


def _seed_env_from_secrets() -> None:
    """云端（Streamlit Cloud / Space）把配置放在 secrets 里，这里转进环境变量。

    Settings.from_env() 只读 os.environ，若不转，云端就没法用 secrets 覆盖
    rerank 后端或 LLM 端点。已存在的环境变量优先，不覆盖。
    """
    keys = (
        "KBQA_RERANK_BACKEND",
        "KBQA_EMBED_BACKEND",
        "KBQA_LLM_MODEL",
        "KBQA_LLM_BASE_URL",
        "KBQA_LLM_API_KEY",
        "KBQA_REWRITE_BACKEND",
        "KBQA_ROUTER",
    )
    try:
        secrets = dict(st.secrets)
    except Exception:
        return
    for key in keys:
        if key not in os.environ and key in secrets:
            os.environ[key] = str(secrets[key])


_seed_env_from_secrets()

# 重排后端固定为词面重排：文言语料上 cross-encoder 反而更差（全量评测
# miss 0.639 vs 词面 0.833），云端 secrets 里若还留着 auto 会盖掉 .env。
os.environ["KBQA_RERANK_BACKEND"] = "lexical"

from kbqa.config import RunConfig, Settings  # noqa: E402
from kbqa.ingest.loader import save_upload  # noqa: E402
from kbqa.rag import RagPipeline  # noqa: E402

st.set_page_config(
    page_title="《史记》原文知识库问答",
    page_icon="📘",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# 示例问题：(按钮短标签, 实际提问)
# 前四条是「两问合一」的复杂问题，需要拆成多跳分别检索再合并；单跳系统只会答到一半
EXAMPLES = [
    ("侄子 + 巨鹿之战", "项梁的侄子是谁？这个人在巨鹿之战做了什么？"),
    ("侄子 + 杀宋义", "项梁的侄子是谁？他为什么杀死宋义？"),
    ("叔父 + 立楚王", "项羽的叔父是谁？项梁起兵时立了谁为楚王？"),
    ("先祖 + 秦人起源", "恶来的父亲是谁？秦人自认祖先出自哪里？"),
]


def inject_css() -> None:
    st.markdown(
        """
<style>
:root {
  --ink: #1F2937;
  --muted: #5B6776;
  --line: #E3E9EF;
  --accent: #0E7490;
  --accent-soft: #EDF6F8;
}
.block-container {
  max-width: 1060px;
  padding-top: 2.4rem;
  padding-bottom: 3.2rem;
}
.hero {
  border-radius: 16px;
  border: 1px solid var(--line);
  background: linear-gradient(135deg, #F7FBFC 0%, #EDF6F8 100%);
  padding: 1.5rem 1.6rem 1.4rem;
  margin-bottom: 1.1rem;
}
.hero-eyebrow {
  font-size: 0.72rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--accent);
  font-weight: 600;
  margin-bottom: 0.55rem;
}
.hero-title {
  font-size: 1.72rem !important;
  line-height: 1.32 !important;
  margin: 0 0 0.6rem 0 !important;
  color: var(--ink);
  font-weight: 700;
}
.hero-sub {
  margin: 0;
  color: var(--muted);
  font-size: 0.94rem;
  line-height: 1.7;
}
.scope-grid { display: flex; gap: 0.8rem; margin: 0 0 1.3rem 0; flex-wrap: wrap; }
.scope-card {
  flex: 1 1 260px;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 0.85rem 1rem;
  background: #FFFFFF;
}
.scope-k { font-weight: 600; font-size: 0.86rem; margin-bottom: 0.35rem; }
.scope-card.ok .scope-k { color: #0F766E; }
.scope-card.no .scope-k { color: #B45309; }
.scope-card p { margin: 0; color: var(--muted); font-size: 0.86rem; line-height: 1.65; }
.section-label {
  font-size: 0.78rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--muted);
  font-weight: 600;
  margin: 0.2rem 0 0.6rem 0;
}
div[data-testid="stButton"] button {
  border-radius: 10px;
  border: 1px solid var(--line);
  background: #FFFFFF;
  color: var(--ink);
  font-size: 0.88rem;
  text-align: left;
  justify-content: flex-start;
  padding: 0.55rem 0.85rem;
  line-height: 1.4;
  min-height: 3rem;
  width: 100%;
}
div[data-testid="stButton"] button:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
.stChatMessage {
  border-radius: 14px;
  border: 1px solid var(--line);
  background: #FFFFFF;
  padding: 0.35rem 0.55rem;
}
[data-testid="stChatMessageContent"] p { line-height: 1.75; }
div[data-testid="stExpander"] {
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #FCFDFE;
}
div[data-testid="stExpander"] summary { font-size: 0.85rem; }
footer, #MainMenu { visibility: hidden; }
@media (max-width: 640px) {
  .block-container { padding-top: 1.1rem; padding-left: 0.9rem !important; padding-right: 0.9rem !important; }
  .hero { padding: 1.1rem 1.05rem 1rem; }
  .hero-title { font-size: 1.32rem !important; }
  .hero-sub { font-size: 0.86rem; }
  .scope-grid { flex-direction: column; gap: 0.6rem; }
  .scope-card { flex: 1 1 auto; padding: 0.7rem 0.85rem; }
}
</style>
        """,
        unsafe_allow_html=True,
    )


@st.cache_resource(show_spinner="加载向量模型与索引…")
def get_pipeline(corpus_dir: str, code_version: str) -> RagPipeline:
    settings = Settings.from_env()
    settings.corpus_dir = corpus_dir
    pipeline = RagPipeline(settings)
    try:
        pipeline.load()
        if pipeline.stale:
            pipeline.build()
    except FileNotFoundError:
        pipeline.build()
    return pipeline


def render_hero() -> None:
    st.markdown(
        """
<div class="hero">
  <div class="hero-eyebrow">多跳检索 · 原文 RAG · 图谱关系 · 引用溯源</div>
  <h1 class="hero-title">《史记》原文知识库问答</h1>
  <p class="hero-sub">一个句子里问了两件事时会拆成多跳：先定人（命中图谱关系就直接给原文），
  再查事，两跳各自检索后合并作答；每条都带篇名与原文片段，可以逐条点开核对。</p>
</div>
<div class="scope-grid">
  <div class="scope-card ok">
    <div class="scope-k">能答</div>
    <p>人物关系（谁是谁的叔父/侄子/之子）· 事件经过 · 原话与典故出处 · 纪年与在位 · 一句话里的两问（先定人、再问事）</p>
  </div>
  <div class="scope-card no">
    <div class="scope-k">不答</div>
    <p>给历史人物打分 / 该不该杀他 · 「如果项羽过了江东会怎样」 · 近现代史 · 原文没写的细节 —— 一律固定话术，不检索、不生成</p>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )


def render_examples() -> None:
    st.markdown('<div class="section-label">试试这几个问题</div>', unsafe_allow_html=True)
    for row_start in range(0, len(EXAMPLES), 2):
        cols = st.columns(2, gap="small")
        for offset, col in enumerate(cols):
            idx = row_start + offset
            if idx >= len(EXAMPLES):
                continue
            label, question = EXAMPLES[idx]
            with col:
                if st.button(label, key=f"example_{idx}", use_container_width=True):
                    st.session_state["pending_question"] = question


def render_sources(answer) -> None:
    if not answer.contexts:
        return
    st.caption(f"引用 {len(answer.contexts)} 条 · 点开可看原文片段")
    for idx, item in enumerate(answer.contexts, start=1):
        chunk = item.chunk
        badge = f"《{chunk.doc_title}》"
        with st.expander(f"{badge}　[{idx}]　{chunk.doc_title} · {chunk.section}"):
            try:
                rerank_txt = f"{float(item.rerank_score):.2f}"
            except (TypeError, ValueError):
                rerank_txt = str(item.rerank_score)
            st.caption(
                f"score {item.score:.3f}　chunk_id={chunk.chunk_id}　"
                f"向量={item.vector_score:.3f}　BM25={item.bm25_score:.3f}　重排={rerank_txt}"
            )
            st.text(chunk.text[:900])
            if chunk.page:
                st.caption(f"页码：第 {chunk.page} 页")


def render_debug(answer) -> None:
    dbg = answer.debug or {}
    if not dbg:
        return
    with st.expander("检索过程（改写后的 query / 候选打分 / 各段耗时）"):
        st.markdown("**改写后的检索 query**")
        for q in dbg.get("queries", []):
            st.code(q, language="text")
        st.markdown("**候选 chunk 打分**")
        st.dataframe(dbg.get("candidates", []), use_container_width=True)
        st.caption(
            f"改写 {dbg.get('rewrite_ms', 0)} ms ｜ 检索 {dbg.get('retrieve_ms', 0)} ms ｜ "
            f"生成 {dbg.get('generate_ms', 0)} ms"
        )


def render_answer(answer) -> None:
    if answer.mode == "multihop":
        hops = (answer.debug or {}).get("hops", [])
        st.caption(f"多跳作答：拆成 {len(hops)} 跳分别检索后合并，每跳只从自己那批片段取原文。")
    st.markdown(answer.text)
    if getattr(answer, "warnings", None):
        st.warning(
            "引用回查未通过，答案里的数字与所引片段不一致，建议人工复核：\n"
            + "\n".join(f"- {w}" for w in answer.warnings)
        )
    if answer.mode == "graph":
        if (answer.debug or {}).get("alias"):
            st.caption("别称直答：这个称呼在原文里的身份句，附篇名可点开核对。")
        else:
            st.caption("图谱直答：命中已逐字校验的亲属边，附原文句与篇名，可点开核对。")
    if answer.mode == "extractive":
        st.caption("抽取式作答：直接从命中片段里摘取原文，不做改写。")
    render_sources(answer)


def render_sidebar(pipeline: RagPipeline, settings: Settings) -> tuple[RunConfig, bool]:
    meta = pipeline.meta or {}
    with st.sidebar:
        st.markdown("**知识库**")
        st.caption(
            f"{meta.get('docs', 0)} 篇文档 · {meta.get('chunks', 0)} 个切块"
        )
        st.caption(f"重排 {pipeline.reranker.name} · 向量库 {meta.get('vector_backend')}")

        with st.expander("检索参数"):
            top_k = st.slider("返回片段数", 1, 10, settings.top_k)
            use_rerank = st.checkbox("启用重排", value=True)
            use_bm25 = st.checkbox("启用关键词混合检索", value=True)
            show_debug = st.checkbox("显示检索过程", value=False)

        with st.expander("上传文档"):
            uploaded = st.file_uploader(
                "PDF / Markdown", type=["pdf", "md", "markdown", "txt"]
            )
            if uploaded is not None and st.button("加入知识库并重建索引"):
                save_upload(uploaded.getvalue(), uploaded.name, settings.corpus_dir)
                pipeline.build()
                st.cache_resource.clear()
                st.success(f"已加入 {uploaded.name} 并重建索引")
                st.rerun()

        with st.expander("人物年表"):
            person = st.text_input("人物", key="timeline_input", placeholder="项羽 / 韩信 / 商鞅")
            if st.button("按原文纪年排年表", use_container_width=True) and person.strip():
                st.session_state["timeline_person"] = person.strip()
                st.rerun()

        st.divider()
        st.caption("语料为 Project Gutenberg #24226 公版《史记》，仅做繁转简，未改写原文。")

    cfg = RunConfig(use_bm25=use_bm25, use_rerank=use_rerank, top_k=top_k)
    return cfg, show_debug


def run_turn(pipeline: RagPipeline, question: str, cfg: RunConfig, show_debug: bool) -> None:
    history = st.session_state.setdefault("history", [])
    history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    prior = [{"role": t["role"], "content": t["content"]} for t in history[:-1]]
    with st.chat_message("assistant"):
        with st.spinner("检索与作答中…"):
            answer = pipeline.answer(question, history=prior, cfg=cfg, debug=True)
        render_answer(answer)
        if show_debug:
            render_debug(answer)

    history.append({"role": "assistant", "content": answer.text, "answer": answer})


def render_timeline(name: str) -> None:
    from kbqa.timeline import person_timeline

    st.markdown('<div class="section-label">人物年表</div>', unsafe_allow_html=True)
    rows = person_timeline(name, limit=20)
    if not rows:
        st.caption(
            f"原文里没有同时写着「{name}」和明确纪年的句子，这类人物排不出年表——"
            "不做推算，只把原文有的东西摆出来。"
        )
    else:
        st.caption(
            f"《史记》原文里同时出现「{name}」和明确纪年（如「秦二世元年」）的句子，按公元年排序；"
            "公元年是通行年表换算，不是原文。同一件事在不同篇里各记一次时，会分别列出。"
        )
        for row in rows:
            bce = row["bce"]
            year = f"前{-bce}" if bce < 0 else str(bce)
            st.markdown(f"**{year}**　原文「{row['era']}」　《{row['chapter']}》")
            st.markdown(f"> {row['sentence']}")
    if st.button("收起年表", key="close_timeline"):
        st.session_state.pop("timeline_person", None)
        st.rerun()
    st.divider()


def main() -> None:
    settings = Settings.from_env()
    inject_css()
    pipeline = get_pipeline(settings.corpus_dir, CODE_VERSION)
    cfg, show_debug = render_sidebar(pipeline, settings)

    person = st.session_state.get("timeline_person")
    if person:
        render_timeline(person)

    history = st.session_state.setdefault("history", [])
    if not history:
        render_hero()
        render_examples()
        st.markdown("")

    for turn in history:
        with st.chat_message(turn["role"]):
            if turn["role"] == "assistant" and turn.get("answer"):
                render_answer(turn["answer"])
                if show_debug:
                    render_debug(turn["answer"])
            else:
                st.markdown(turn["content"])

    question = st.chat_input("问点什么，例如：项梁的侄子是谁？这个人在巨鹿之战做了什么？")
    if question is None:
        question = st.session_state.pop("pending_question", None)
    else:
        st.session_state.pop("pending_question", None)
    if question:
        run_turn(pipeline, question, cfg, show_debug)
        # 答完重跑一次，让首屏介绍与示例按钮收起（历史里有缓存好的答案，不会重复推理）
        st.rerun()


if __name__ == "__main__":
    main()
