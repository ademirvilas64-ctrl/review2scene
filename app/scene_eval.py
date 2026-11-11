"""用车场景判定的回归样例（PLAN §6.4 v4.10）：用真实模型跑 app/vocab/scene_cases.json，逐条核对。

用法（要能连上数据库读模型设置，例如本机的 worker 容器）：
    docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.scene_eval

走的是研究里同一套判定（提示词、装批、依据核对）。全部对上时打印判定提示词的指纹：
把它写进 scene_cases.json 的 passed_prompt_sha。提示词改了而指纹没更新，tests/test_scene_rules.py 会报错，
提醒先跑一遍回归。同样的提示词和输入会命中模型调用缓存，重跑不再花调用。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.stages.theme_cell import SceneExp, SceneResult, SceneReview, judge_scenes, prompt_fingerprint
from app.taxonomy import GENERAL_MAIN_SCENE, build_vocab

CASES_FILE = Path(__file__).parent / "vocab" / "scene_cases.json"


def load_cases() -> dict[str, Any]:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))


def case_review(case: dict[str, Any]) -> SceneReview:
    sections = [{"seq": i, "name": s["name"], "note": None, "body": s["text"]} for i, s in enumerate(case["sections"])]
    e = case["experience"]
    return SceneReview(sections, list(case.get("purposes") or []),
                       [SceneExp(case["no"], e["theme"], e["polarity"], e["touchpoint"], e["quote"], list(e.get("related") or []))])


def check(case: dict[str, Any], result: SceneResult | None) -> str | None:
    """对上返回 None，对不上返回原因。"""
    expect = case["expect"]
    want, got = expect["scene"], result.scene if result else None
    if want == GENERAL_MAIN_SCENE and not expect.get("basis"):
        # 该归通用的反例：判成通用或看不出场景都对，只要没被硬塞进具体场景
        return None if got in (None, GENERAL_MAIN_SCENE) else f"应归通用，实际归了「{got}」（依据 {result.basis_quote!r}）"
    if got != want:
        raw = result.raw_scene if result else None
        why = "依据核对不上" if result and result.rejected else f"模型填「{raw}」"
        return f"应归「{want}」，实际 {got or '看不出场景'}（{why}）"
    basis = expect.get("basis") or []
    if basis and not any(b in (result.basis_quote or "") for b in basis):
        return f"依据应含「{'」或「'.join(basis)}」，实际 {result.basis_quote!r}"
    if expect.get("purpose") and result.purpose != expect["purpose"]:
        return f"应据购车用途「{expect['purpose']}」判断，实际 {result.purpose!r}"
    return None


async def run() -> int:
    from app.llm.config import load as load_settings

    data = load_cases()
    vocab = build_vocab()
    settings = await load_settings()
    results, skipped = await judge_scenes(settings, vocab, [case_review(c) for c in data["cases"]], None)
    failed = 0
    for case in data["cases"]:
        res = results.get(case["no"])
        problem = check(case, res)
        failed += problem is not None
        got = (res.scene if res else None) or "看不出场景"
        basis = res.basis_quote or (f"购车用途：{res.purpose}" if res and res.purpose else "") if res else ""
        line = f"{'✓' if problem is None else '✗'} {case['no']:>2} {case['experience']['quote']} → {got}"
        print(line + (f"（依据 {basis}）" if basis else "") + (f"\n     {problem}" if problem else ""))
    sha = prompt_fingerprint(vocab)
    total = len(data["cases"])
    print(f"\n{total - failed}/{total} 条对上" + (f"；{skipped} 条因模型输出不合规没判定" if skipped else ""))
    if failed or skipped:
        print("有没对上的样例：先改提示词或样例，再重跑。")
        return 1
    print(f"全部对上。提示词指纹 {sha}：写进 app/vocab/scene_cases.json 的 passed_prompt_sha。")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
