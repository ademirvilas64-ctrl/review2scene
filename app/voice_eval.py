"""原声范围与分级的考题（PLAN §6.9 v4.15）：用真实模型考用户标的 74 条（app/vocab/voice_cases.json），按过线标准打分。

用法（要能连上数据库读模型设置，例如本机的 worker 容器）：
    docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.voice_eval

走的是研究里同一套判定（提示词、装批、原话核对）。考题里每条口碑的全部体验都一起送（研究里也是这样），
只给用户标过的那几条打分。全部过线时打印规则指纹：写进 voice_cases.json 的 passed_prompt_sha。
规则改了而指纹没更新，tests/test_voice_rules.py 会报错。同样的提示词和输入会命中模型调用缓存，重考不再花调用。

过线标准（方案 v4.15 验收表）：
- 标"不要"的 30 条都不进 idea（判成评价级或范围外）；按定稿口径属于范围外的 28 条，至少 25 条判成范围外且原因对；
- 故事级 8 条都进 idea（故事级或线索级），其中至少 6 条判成故事级；
- 线索级 16 条至少 13 条进 idea；
- 只当证据 20 条至少 16 条不进 idea。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.stages.voices import VoiceExp, VoiceResult, VoiceReview, judge_voices, prompt_fingerprint

CASES_FILE = Path(__file__).parent / "vocab" / "voice_cases.json"
IN_IDEA = ("story", "clue")


def load_cases() -> dict[str, Any]:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))


def case_reviews(data: dict[str, Any]) -> list[VoiceReview]:
    reviews = []
    for r in data["reviews"]:
        sections = [{"seq": s["seq"], "name": s["name"], "body": s["text"]} for s in r["sections"]]
        review = VoiceReview(sections)
        for i, e in enumerate(r["experiences"]):
            review.exps.append(VoiceExp(f"{r['key']}:{i}", e["theme"] or e["touchpoint"], e["polarity"], e["touchpoint"],
                                        [dict(n) for n in e["nodes"]]))
        reviews.append(review)
    return reviews


def case_key(data: dict[str, Any], case: dict[str, Any]) -> str:
    """考题对应的体验：同一条口碑里"体验"原句和触点都对得上的那一条。"""
    review = next(r for r in data["reviews"] if r["key"] == case["review"])
    for i, e in enumerate(review["experiences"]):
        quotes = [n["quote"] for n in e["nodes"] if n["role"] == "体验"]
        if quotes and quotes[0] == case["experience"] and e["touchpoint"] == case["touchpoint"]:
            return f"{case['review']}:{i}"
    raise KeyError(case["no"])


def score(data: dict[str, Any], results: dict[str, VoiceResult | None]) -> tuple[list[dict[str, Any]], bool]:
    """按过线标准打分。results：考题编号 → 判定结果（None 是没判出来）。返回 (各项, 是否全部过线)。"""
    cases = data["cases"]
    outcome = {c["no"]: (results.get(c["no"]).outcome if results.get(c["no"]) else None) for c in cases}

    def group(pred) -> list[dict[str, Any]]:
        return [c for c in cases if pred(c)]

    rejected = group(lambda c: c["label"] == "不要")
    out_expected = group(lambda c: c["expect"]["result"] == "out")
    story = group(lambda c: c["expect"]["result"] == "story")
    clue = group(lambda c: c["label"] == "补一补能写")
    evidence = group(lambda c: c["label"] == "只当证据")

    def reason_ok(c: dict[str, Any]) -> bool:
        r = results.get(c["no"])
        return bool(r) and not r.in_scope and r.out_reason in c["expect"]["reasons"]

    checks = [
        {"name": "标「不要」的都不进 idea", "got": sum(outcome[c["no"]] not in IN_IDEA and outcome[c["no"]] is not None
                                                 for c in rejected), "need": len(rejected), "of": len(rejected)},
        {"name": "范围外判对原因", "got": sum(reason_ok(c) for c in out_expected), "need": len(out_expected) - 3,
         "of": len(out_expected)},
        {"name": "故事级都进 idea", "got": sum(outcome[c["no"]] in IN_IDEA for c in story), "need": len(story),
         "of": len(story)},
        {"name": "故事级判成故事级", "got": sum(outcome[c["no"]] == "story" for c in story), "need": len(story) - 2,
         "of": len(story)},
        {"name": "线索级进 idea", "got": sum(outcome[c["no"]] in IN_IDEA for c in clue), "need": len(clue) - 3,
         "of": len(clue)},
        {"name": "只当证据不进 idea", "got": sum(outcome[c["no"]] not in IN_IDEA and outcome[c["no"]] is not None
                                            for c in evidence), "need": len(evidence) - 4, "of": len(evidence)},
    ]
    for c in checks:
        c["pass"] = c["got"] >= c["need"]
    return checks, all(c["pass"] for c in checks)


async def run() -> int:
    from app.llm.config import load as load_settings

    data = load_cases()
    settings = await load_settings()
    judged, skipped = await judge_voices(settings, case_reviews(data), None)
    results: dict[str, VoiceResult | None] = {c["no"]: judged.get(case_key(data, c)) for c in data["cases"]}
    names = {"story": "故事级", "clue": "线索级", "eval": "评价级", "out": "范围外"}
    for c in data["cases"]:
        res = results[c["no"]]
        got = res.outcome if res else None
        want = c["expect"]["result"]
        ok = (got in IN_IDEA) == (want in IN_IDEA) if got else False
        if want == "out" and got == "out":
            ok = res.out_reason in c["expect"]["reasons"]
        detail = names.get(got, "没判出来")
        if res and not res.in_scope:
            detail += f"（{res.out_reason or '原因没对上'}）"
        if res and res.need:
            detail += f"：{res.need}"
        print(f"{'✓' if ok else '✗'} {c['no']} [{c['label']}→{names[want]}] {c['experience'][:40]} → {detail}")
    checks, passed = score(data, results)
    print()
    for ch in checks:
        print(f"{'✓' if ch['pass'] else '✗'} {ch['name']}：{ch['got']}/{ch['of']}（至少 {ch['need']}）")
    if skipped:
        print(f"{skipped} 条体验因模型输出不合规没判定")
    sha = prompt_fingerprint()
    if not passed:
        print("\n没过线：先改判断规则，再重考。")
        return 1
    print(f"\n全部过线。规则指纹 {sha}：写进 app/vocab/voice_cases.json 的 passed_prompt_sha。")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
