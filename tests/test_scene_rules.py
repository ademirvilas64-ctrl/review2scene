"""用车场景判定规则（PLAN §6.4 v4.10）：回归样例、提示词指纹、依据核对、按口碑装批。

回归样例本身要用真实模型跑（python -m app.scene_eval，见 app/scene_eval.py）。这里不调模型，检查：
- 样例写得对：期望的场景在词表里、体验引文和依据片段都在原文里、每个用车场景都有样例、有足够的反例；
- 提示词改了就要重新跑回归：当前提示词的指纹必须等于样例文件里记下的"上次全部通过时的指纹"；
- 模型的回答怎么整理：依据要能在原文里找到，购车用途要是车主勾过的，归具体场景却没依据的不归。
"""

from __future__ import annotations

from app.scene_eval import case_review, check, load_cases
from app.stages.theme_cell import (
    SCENE_SIGNALS, SceneExp, SceneResult, SceneReview, prompt_fingerprint, resolve_item, scene_batches, scene_prompt,
)
from app.taxonomy import GENERAL_MAIN_SCENE, build_vocab

VOCAB = build_vocab()


def test_cases_are_well_formed():
    cases = load_cases()["cases"]
    assert len(cases) >= 20
    assert len({c["no"] for c in cases}) == len(cases)
    for c in cases:
        text = "".join(s["text"] for s in c["sections"])
        assert c["experience"]["quote"] in text, c["no"]
        assert c["expect"]["scene"] in VOCAB.main_scenes, c["no"]
        for fragment in c["expect"].get("basis") or []:
            assert fragment in text, (c["no"], fragment)
        if c["expect"].get("purpose"):
            assert c["expect"]["purpose"] in c["purposes"], c["no"]
    # 每个用车场景都有样例，该归通用的反例不少于 8 条
    assert {c["expect"]["scene"] for c in cases} == set(VOCAB.main_scenes)
    negatives = [c for c in cases if c["expect"]["scene"] == GENERAL_MAIN_SCENE and not c["expect"].get("basis")]
    assert len(negatives) >= 8


def test_prompt_was_evaluated():
    """判定提示词（含典型线索）一改，就要用真实模型重跑回归样例，全部对上后把新指纹写进样例文件。"""
    passed = load_cases()["passed_prompt_sha"]
    current = prompt_fingerprint(VOCAB)
    assert passed == current, (
        f"用车场景判定的提示词改过了（当前指纹 {current}，上次回归通过时是 {passed or '未记录'}）。"
        "先用真实模型跑回归：docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.scene_eval，"
        "全部对上后把打印的指纹写进 app/vocab/scene_cases.json 的 passed_prompt_sha"
    )


def test_prompt_lists_every_scene_with_signals():
    prompt = scene_prompt(VOCAB)
    assert set(SCENE_SIGNALS) == set(VOCAB.main_scenes)
    for scene in VOCAB.main_scenes:
        assert f"- {scene}：" in prompt
    # 用户定的口径写进了提示词
    assert "日常出行、日常代步" in SCENE_SIGNALS["工作 - 工作代步"]
    assert "高尔夫" in SCENE_SIGNALS["工作 - 休闲商务社交"]
    assert prompt.index("工作 - 工作代步") < prompt.index("家庭 - 中长途出游") < prompt.index("个人 - 城市休闲")


def _review(*texts: str, purposes=()) -> SceneReview:
    sections = [{"seq": i, "name": f"段{i}", "note": None, "body": t} for i, t in enumerate(texts)]
    return SceneReview(sections, list(purposes), [SceneExp(1, "续航", "好评", "续航", texts[-1][:6])])


def test_resolve_specific_scene_needs_basis():
    review = _review("国庆全家自驾去了海南。", "这趟路上续航很扎实，一点不焦虑。")
    ok = resolve_item({"i": 0, "scene": "家庭 - 中长途出游", "basis": "国庆全家自驾去了海南"}, review, VOCAB)
    assert ok.scene == "家庭 - 中长途出游" and ok.basis == (0, 0, 10) and ok.basis_quote == "国庆全家自驾去了海南"
    # 依据带了引号、空白不一致也能找到，存的是原文那一段
    loose = resolve_item({"i": 0, "scene": "家庭 - 中长途出游", "basis": "「国庆 全家自驾」"}, review, VOCAB)
    assert loose.basis_quote == "国庆全家自驾"
    # 依据在原文里找不到、也没有购车用途：不归具体场景，记为"依据核对不上"
    bad = resolve_item({"i": 0, "scene": "家庭 - 中长途出游", "basis": "带孩子去了三亚"}, review, VOCAB)
    assert bad.scene is None and bad.rejected and bad.raw_scene == "家庭 - 中长途出游"
    no_basis = resolve_item({"i": 0, "scene": "家庭 - 中长途出游", "basis": None}, review, VOCAB)
    assert no_basis.scene is None and no_basis.rejected
    too_long = resolve_item({"i": 0, "scene": "家庭 - 中长途出游", "basis": "国庆全家自驾去了海南。" * 10}, review, VOCAB)
    assert too_long.scene is None


def test_resolve_purpose_must_be_one_the_owner_ticked():
    review = _review("后排装两个儿童座椅还很宽松。", purposes=["上下班", "接送小孩"])
    ok = resolve_item({"i": 0, "scene": "家庭 - 家人日常接送", "basis": None, "purpose": "购车用途：接送小孩"}, review, VOCAB)
    assert ok.scene == "家庭 - 家人日常接送" and ok.purpose == "接送小孩" and ok.basis is None
    bad = resolve_item({"i": 0, "scene": "家庭 - 家人日常接送", "basis": None, "purpose": "自驾游"}, review, VOCAB)
    assert bad.scene is None and bad.rejected


def test_resolve_general_and_unknown():
    review = _review("零下二十度，续航掉了一半。")
    special = resolve_item({"i": 0, "scene": "通用/特殊场景", "basis": "零下二十度"}, review, VOCAB)
    assert special.scene == GENERAL_MAIN_SCENE and special.basis_quote == "零下二十度"
    # 通用却没有依据：就是看不出场景（不是"依据核对不上"）
    unstated = resolve_item({"i": 0, "scene": GENERAL_MAIN_SCENE, "basis": None}, review, VOCAB)
    assert unstated.scene is None and not unstated.rejected
    unknown = resolve_item({"i": 0, "scene": "家庭 - 自驾", "basis": "零下二十度"}, review, VOCAB)
    assert unknown.scene is None and not unknown.rejected


def test_batches_pack_reviews_and_split_big_ones():
    small = [_review("短短一句话。") for _ in range(5)]
    assert [len(b) for b in scene_batches(small, max_chars=20, max_exps=40)] == [3, 2]
    big = SceneReview([{"seq": 0, "name": "x", "note": None, "body": "很长" * 10}], [])
    big.exps = [SceneExp(i, "t", "好评", "tp", "很长") for i in range(5)]
    batches = scene_batches([big, *small[:1]], max_chars=1000, max_exps=2)
    # 体验多的口碑拆成几份，每份都带原文；下一条口碑不和上一份挤在一起超出上限
    assert [[len(exps) for _, exps in b] for b in batches] == [[2], [2], [1, 1]]


def test_eval_check():
    cases = {c["no"]: c for c in load_cases()["cases"]}
    commute, negative, purpose = cases[1], cases[26], cases[34]
    assert case_review(commute).exps[0].key == 1
    right = SceneResult("工作 - 工作代步", (0, 0, 9), "每天上下班单程 40", None)
    assert check(commute, right) is None
    assert "依据应含" in check(commute, SceneResult("工作 - 工作代步", (0, 0, 2), "一周", None))
    assert "应归「工作 - 工作代步」" in check(commute, SceneResult(None, None, None, None, rejected=True))
    # 该归通用的反例：判成通用或看不出场景都算对，被塞进具体场景算错
    assert check(negative, None) is None and check(negative, SceneResult(None, None, None, None)) is None
    assert "应归通用" in check(negative, SceneResult("个人 - 城市休闲", (0, 0, 2), "车漆", None))
    assert check(purpose, SceneResult("家庭 - 家人日常接送", None, None, "接送小孩")) is None
    assert "购车用途" in check(purpose, SceneResult("家庭 - 家人日常接送", (0, 0, 4), "儿童座椅", None))
