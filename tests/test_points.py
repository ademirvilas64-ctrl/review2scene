"""要点归并与主题大类（PLAN §6.4 第 2 条、§7.8）：模型出错时不能悄悄吞掉。

- 同一主题分批时，后面的批次能看到前面起好的要点名；输出被截断就对半拆开再问；
- 网关出错、Key 不对：整步抛出，由任务循环重试或等待；
- 模型输出本身不合规：这一批按说法原样作要点，并计数；大类不在列表里的算"其他"。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.llm.client import LlmConfigError, LlmRetryError
from app.llm.config import Settings
from app.llm.roles import BadOutput, Truncated
from app.stages import points

ASPECTS = [("终身免费换电", 5), ("免费换电省钱", 3), ("换电五分钟", 2), ("换电站少", 1)]


def _merge(monkeypatch, fake, aspects=ASPECTS, batch=2):
    monkeypatch.setattr(points, "POINT_BATCH", batch)
    monkeypatch.setattr(points, "call_json", fake)
    return asyncio.run(points._merge_theme(Settings(), "换电服务", aspects, None))


def _answer(payload) -> dict:
    def name(a: str) -> str:
        return "免费换电权益" if "免费" in a else "换电速度" if "分钟" in a else "换电站覆盖"
    return {"map": [{"i": x["i"], "point": name(x["a"])} for x in payload["aspects"]]}


def test_batches_share_point_names(monkeypatch):
    seen = []

    async def fake(settings, role, messages, **kw):
        payload = json.loads(messages[1]["content"])
        assert role == "classify" and payload["theme"] == "换电服务"
        seen.append(payload["existing_points"])
        return _answer(payload), None

    mapping, fallback = _merge(monkeypatch, fake)
    assert fallback == 0
    assert mapping == {"终身免费换电": "免费换电权益", "免费换电省钱": "免费换电权益",
                       "换电五分钟": "换电速度", "换电站少": "换电站覆盖"}
    assert seen == [[], ["免费换电权益"]]  # 第二批能看到第一批起的要点名


def test_truncated_batches_are_split(monkeypatch):
    sizes = []

    async def fake(settings, role, messages, **kw):
        payload = json.loads(messages[1]["content"])
        sizes.append(len(payload["aspects"]))
        if len(payload["aspects"]) > 1:
            raise Truncated("截断")
        return _answer(payload), None

    mapping, fallback = _merge(monkeypatch, fake, batch=4)
    assert fallback == 0 and len(mapping) == 4 and sizes.count(1) == 4


@pytest.mark.parametrize("exc", [LlmRetryError("503"), LlmConfigError("401 Key 不正确")])
def test_service_errors_fail_the_step(monkeypatch, exc):
    async def fake(settings, role, messages, **kw):
        raise exc

    with pytest.raises(type(exc)):
        _merge(monkeypatch, fake)


def test_bad_output_falls_back_to_aspect_and_is_counted(monkeypatch):
    async def fake(settings, role, messages, **kw):
        payload = json.loads(messages[1]["content"])
        if payload["aspects"][0]["a"] == "换电五分钟":
            raise BadOutput("两次输出都不是合法 JSON")
        return _answer(payload), None

    mapping, fallback = _merge(monkeypatch, fake)
    assert mapping["换电五分钟"] == "换电五分钟" and mapping["换电站少"] == "换电站少"
    assert fallback == 3  # 这一批两个说法共 3 条体验


def test_categories_must_be_in_list(monkeypatch):
    async def fake(settings, role, messages, **kw):
        payload = json.loads(messages[1]["content"])
        answer = {"车机系统": "智能交互", "换电服务": "补能"}  # "补能"不在大类里
        return {"map": [{"i": t["i"], "category": answer.get(t["theme"], "")} for t in payload["themes"]]}, None

    monkeypatch.setattr(points, "call_json", fake)
    cats, failed = asyncio.run(points._categorize(
        Settings(), [("车机系统", ["开机慢"]), ("换电服务", ["免费"]), ("外观", ["好看"])], None,
    ))
    assert cats == {"车机系统": "智能交互", "换电服务": "其他", "外观": "其他"}
    assert failed == 0  # 模型答了，只是答得不对，按"其他"算；没答才算没归类


def test_aspect_key_falls_back_to_touchpoint():
    assert points.aspect_key(" 换电 五分钟 ", "换电") == "换电五分钟"
    assert points.aspect_key(None, "车载 冰箱") == "车载冰箱"
    assert points.aspect_key("", "") == "未概括"


def _codebook_fake(codebook, seen, assign=None):
    async def fake(settings, role, messages, **kw):
        system, payload = messages[0]["content"], json.loads(messages[1]["content"])
        seen.append(payload)
        if "要点表" in system and "final_points" not in payload:
            return {"points": codebook}, None
        rule = assign or (lambda p: "整体造型观感" if p.startswith("外观") else None)
        return {"map": [{"i": x["i"], "point": rule(x["p"])} for x in payload["points"]]}, None
    return fake


def test_consolidate_builds_codebook_then_assigns(monkeypatch):
    seen = []
    monkeypatch.setattr(points, "call_json", _codebook_fake(["整体造型观感", "车漆颜色"], seen))
    rounds = [("外观大气", 176, 0, ["车身大气"]), ("外观霸气", 168, 2, []), ("车漆颜色", 150, 9, ["颜色好看"]),
              ("轮毂样式", 3, 0, [])]
    mapping, ok = asyncio.run(points._consolidate(Settings(), "外观", rounds, None))
    # 车漆颜色模型没归（null）就保留原名；轮毂样式同理
    assert ok and mapping == {"外观大气": "整体造型观感", "外观霸气": "整体造型观感"}
    assert seen[0]["target_points"] == 30 and seen[0]["points"][0] == {"p": "外观大气", "pos": 176, "neg": 0, "ex": ["车身大气"]}
    assert seen[1]["final_points"] == ["整体造型观感", "车漆颜色"]


def test_codebook_is_capped_and_unknown_names_ignored(monkeypatch):
    seen = []
    book = [f"要点{i}" for i in range(12)]
    monkeypatch.setattr(points, "call_json", _codebook_fake(book, seen, assign=lambda p: "表里没有的名字"))
    rounds = [(f"说法{i}", 1, 0, []) for i in range(20)]  # 20 条体验 → 目标 7 个
    mapping, ok = asyncio.run(points._consolidate(Settings(), "女王副驾", rounds, None))
    assert seen[1]["final_points"] == book[:7]
    assert ok and mapping == {}


def test_assign_runs_in_batches_over_all_points(monkeypatch):
    seen = []
    monkeypatch.setattr(points, "call_json", _codebook_fake(["加速表现"], seen, assign=lambda p: "加速表现"))
    monkeypatch.setattr(points, "CONSOLIDATE_BATCH", 3)
    rounds = [(f"加速{i}", 1, 0, []) for i in range(7)]
    mapping, ok = asyncio.run(points._consolidate(Settings(), "动力性能", rounds, None))
    assert ok and len(mapping) == 7 and set(mapping.values()) == {"加速表现"}
    assert [len(x["points"]) for x in seen] == [3, 3, 3, 1]  # 定表看前 3 个，归类分 3 批覆盖全部


def test_target_points_grow_with_experiences():
    assert [points.target_points(n) for n in (5, 82, 300, 952)] == [5, 14, 26, 30]


def test_consolidate_keeps_first_round_on_bad_output(monkeypatch):
    async def fake(settings, role, messages, **kw):
        raise BadOutput("不是 JSON")

    monkeypatch.setattr(points, "call_json", fake)
    mapping, ok = asyncio.run(points._consolidate(Settings(), "外观", [("a", 1, 0, []), ("b", 1, 0, [])], None))
    assert mapping == {} and not ok  # 沿用第一轮的要点，研究页计数
