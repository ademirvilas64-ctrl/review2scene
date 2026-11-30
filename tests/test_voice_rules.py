"""原声范围与分级（PLAN §6.9 v4.15）：考题、规则指纹、模型回答的整理、按口碑装批、打分。

考题本身要用真实模型考（python -m app.voice_eval，见 app/voice_eval.py）。这里不调模型，检查：
- 考题写得对：编号不重、期望结果合法、考的那条体验在口碑里找得到；各组条数和用户打标一致；
- 规则改了就要重考：当前提示词的指纹必须等于考题文件里记下的"上次全部过线时的指纹"；
- 模型的回答怎么整理：范围外要有五类之一的原因，原话要能在原文里找到，故事级一句原话都核对不上就降为线索级；
- 过线标准按方案 v4.15 验收表算。
"""

from __future__ import annotations

from collections import Counter

from app.stages.voices import (
    CLUE, EVALUATION, OUT_REASONS, STORY, VoiceExp, VoiceResult, VoiceReview, normalize_level, normalize_reason,
    prompt_fingerprint, resolve_item, voice_batches,
)
from app.voice_eval import case_key, case_reviews, load_cases, score

DATA = load_cases()


def test_cases_are_well_formed():
    cases = DATA["cases"]
    assert len(cases) == 74
    assert len({c["no"] for c in cases}) == len(cases)
    for c in cases:
        assert c["expect"]["result"] in ("story", "clue", "eval", "out"), c["no"]
        if c["expect"]["result"] == "out":
            assert set(c["expect"]["reasons"]) <= set(OUT_REASONS), c["no"]
        case_key(DATA, c)  # 考的那条体验能在口碑里对上
    labels = Counter(c["label"] for c in cases)
    assert labels == {"不要": 30, "只当证据": 20, "补一补能写": 16, "能写成草稿": 8}  # 能写成草稿含 F-377
    results = Counter(c["expect"]["result"] for c in cases)
    assert results == {"out": 28, "eval": 22, "clue": 16, "story": 8}
    # 和用户原标不一样的几条（定稿口径，标准第 6 节）
    expect = {c["no"]: c["expect"]["result"] for c in cases}
    assert expect["F-004"] == expect["F-465"] == expect["F-360"] == "eval"
    assert expect["F-101"] == "out" and expect["F-377"] == "story"


def test_prompt_was_evaluated():
    """判断规则一改，就要用真实模型重考，全部过线后把新指纹写进考题文件。"""
    passed = DATA["passed_prompt_sha"]
    current = prompt_fingerprint()
    assert passed == current, (
        f"原声分级的判断规则改过了（当前指纹 {current}，上次考过线时是 {passed or '未记录'}）。"
        "先用真实模型重考：docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.voice_eval，"
        "全部过线后把打印的指纹写进 app/vocab/voice_cases.json 的 passed_prompt_sha"
    )


def _review(*texts: str) -> VoiceReview:
    sections = [{"seq": i, "name": f"段{i}", "body": t} for i, t in enumerate(texts)]
    return VoiceReview(sections, [VoiceExp(1, "座椅", "不满", "座椅", [{"role": "体验", "quote": texts[-1][:6]}])])


def test_normalize():
    assert normalize_reason("品质故障") == "品质故障"
    assert normalize_reason("买车、提车、售后") == "买车提车售后"
    assert normalize_reason("车机卡顿") == "品质故障"
    assert normalize_reason("") is None and normalize_reason("别的") is None
    assert normalize_level("故事") == STORY and normalize_level("线索级") == CLUE and normalize_level("x") is None


def test_resolve_out_of_scope_and_evaluation():
    review = _review("提车等了五个星期。")
    out = resolve_item({"i": 0, "scope": "范围外", "out_reason": "买车提车售后"}, review)
    assert not out.in_scope and out.out_reason == "买车提车售后" and out.outcome == "out"
    # 模型没写"范围外"但给了原因：按范围外算
    implicit = resolve_item({"i": 0, "scope": "", "out_reason": "外观设计"}, review)
    assert implicit.outcome == "out"
    evaluation = resolve_item({"i": 0, "scope": "座舱", "level": "评价级", "moment": "提车等了五个星期"}, review)
    assert evaluation.level == EVALUATION and not evaluation.quotes and evaluation.need is None
    # 座舱里的事却没给等级：按评价级
    assert resolve_item({"i": 0, "scope": "座舱"}, review).outcome == "eval"


def test_resolve_quotes_are_verified_and_story_needs_one():
    review = _review("去年国庆全家自驾去海南。", "开了五个小时腰酸背痛，只好每两小时停一次。")
    ok = resolve_item({"i": 0, "scope": "座舱", "level": "故事级", "moment": "去年国庆全家自驾去海南",
                       "stuck": "开了五个小时腰酸背痛", "cope": "只好每两小时停一次", "need": "长途开车 腰酸"}, review)
    assert ok.level == STORY and not ok.downgraded
    assert ok.quotes["moment"] == (0, 0, 11, "去年国庆全家自驾去海南")
    assert ok.quotes["cope"][3] == "只好每两小时停一次" and ok.need == "长途开车 腰酸"
    # 原话带引号、空白不一致也能找到，存的是原文那一段
    loose = resolve_item({"i": 0, "scope": "座舱", "level": "线索级", "stuck": "「开了 五个小时」"}, review)
    assert loose.quotes["stuck"][3] == "开了五个小时"
    # 原话在原文里找不到的不用；故事级一句原话都核对不上，降为线索级
    bad = resolve_item({"i": 0, "scope": "座舱", "level": "故事级", "moment": "带孩子去了三亚", "stuck": None}, review)
    assert bad.level == CLUE and bad.downgraded and not bad.quotes and bad.outcome == "clue"
    too_long = resolve_item({"i": 0, "scope": "座舱", "level": "线索级", "moment": "去年国庆全家自驾去海南。" * 8}, review)
    assert "moment" not in too_long.quotes


def test_batches_pack_reviews_and_split_big_ones():
    small = [_review("短短一句话。") for _ in range(5)]
    assert [len(b) for b in voice_batches(small, max_chars=20, max_exps=20)] == [3, 2]
    big = VoiceReview([{"seq": 0, "name": "x", "body": "很长" * 10}])
    big.exps = [VoiceExp(i, "t", "好评", "tp", [{"role": "体验", "quote": "很长"}]) for i in range(5)]
    batches = voice_batches([big, *small[:1]], max_chars=1000, max_exps=2)
    assert [[len(exps) for _, exps in b] for b in batches] == [[2], [2], [1, 1]]


def test_case_reviews_cover_every_experience():
    reviews = case_reviews(DATA)
    assert len(reviews) == len(DATA["reviews"])
    keys = {e.key for r in reviews for e in r.exps}
    assert all(case_key(DATA, c) in keys for c in DATA["cases"])


def test_score_thresholds():
    expect = {c["no"]: c for c in DATA["cases"]}

    def answer(no: str) -> VoiceResult:
        want = expect[no]["expect"]
        if want["result"] == "out":
            return VoiceResult(False, want["reasons"][0], None)
        level = {"story": STORY, "clue": CLUE}.get(want["result"], EVALUATION)
        return VoiceResult(True, None, level)

    perfect = {no: answer(no) for no in expect}
    checks, passed = score(DATA, perfect)
    assert passed and all(c["pass"] for c in checks)
    # 标"不要"的哪怕一条进了 idea 就不过线
    leaked = {**perfect, "F-300": VoiceResult(True, None, CLUE)}
    assert not score(DATA, leaked)[1]
    # 故事级判成线索级两条以内还算过线，三条不过
    softer = {**perfect, **{no: VoiceResult(True, None, CLUE) for no in ("F-327", "F-366")}}
    assert score(DATA, softer)[1]
    softest = {**softer, "F-367": VoiceResult(True, None, CLUE)}
    assert not score(DATA, softest)[1]
    # 没判出来的不算过
    assert not score(DATA, {**perfect, "F-383": None})[1]
