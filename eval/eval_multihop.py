"""多跳评测：不判「答案像不像人话」，只判两件可核对的事。

1. 每一跳是否给出了原文依据（不是「未提及」「不作答」）；
2. 该跳的期望词是否出现在该跳作答里（词来自原文，不是模型生成的）。

为什么不用 hit@5 那套指标：多跳的答案分散在两跳里，用单跳的命中口径去算只会
把「第一跳答对了、第二跳没答」判成全错。这里逐跳判，跳级指标更能反映真实能力。
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from kbqa.config import RunConfig, Settings  # noqa: E402
from kbqa.rag import build_pipeline  # noqa: E402

DATA = ROOT / "eval" / "multihop.jsonl"
HOP_RE = re.compile(r"第(\d+)跳｜.*?：(.+)$", re.M)


def main() -> None:
    rows = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]
    pipeline = build_pipeline(Settings.from_env())
    cfg = RunConfig()
    hop_total = hop_ok = term_total = term_ok = 0
    latency: list[float] = []
    failures: list[str] = []

    for row in rows:
        t0 = time.perf_counter()
        answer = pipeline.answer(row["question"], cfg=cfg)
        latency.append((time.perf_counter() - t0) * 1000)
        if answer.mode != "multihop":
            failures.append(f'{row["id"]} 未走多跳（mode={answer.mode}）')
            continue
        bodies = {int(m.group(1)): m.group(2) for m in HOP_RE.finditer(answer.text)}
        for idx, terms in enumerate(row["hops"], start=1):
            hop_total += 1
            body = bodies.get(idx, "")
            answered = bool(body) and "未提及" not in body and "不作答" not in body
            hop_ok += int(answered)
            term_total += 1
            hit = any(term in body for term in terms)
            term_ok += int(hit)
            if not (answered and hit):
                failures.append(f'{row["id"]} 第{idx}跳 {"未作答" if not answered else "缺期望词"}：{body[:60]}')

    print(f"多跳题 {len(rows)} 条")
    print(f"逐跳有依据率 {hop_ok}/{hop_total} = {hop_ok / max(hop_total, 1):.3f}")
    print(f"逐跳期望词命中 {term_ok}/{term_total} = {term_ok / max(term_total, 1):.3f}")
    print(f"平均耗时 {sum(latency) / len(latency):.0f} ms/题")
    for line in failures:
        print("  -", line)

    out = ROOT / "eval" / "results" / "multihop_report.json"
    out.write_text(
        json.dumps(
            {
                "items": len(rows),
                "hop_basis_rate": round(hop_ok / max(hop_total, 1), 3),
                "hop_term_rate": round(term_ok / max(term_total, 1), 3),
                "avg_ms": round(sum(latency) / max(len(latency), 1), 1),
                "failures": failures,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("明细 ->", out)


if __name__ == "__main__":
    main()
