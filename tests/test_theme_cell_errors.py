"""主题与场景单元：模型出错时不能把一整批体验悄悄当成"看不出场景"。

- 网关出错、熔断、Key 不对：整步抛出，由任务循环重试或等待（已判定的批次在缓存里）；
- 输出被截断：对半拆开再问；
- 模型输出本身不合规：这一批暂不归入场景，并计数显示在研究页上。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.llm.client import LlmConfigError, LlmRetryError
from app.llm.config import Settings
from app.llm.roles import BadOutput, Truncated
from app.stages import theme_cell
from app.taxonomy import build_vocab

SCENE = {"mainScene": "家庭 - 中长途出游", "subScene": "大家庭满员出行", "stage": "在车内 - 行驶中"}


def _exps(n: int) -> list[dict]:
    return [{"id": 100 + i, "theme": "冰箱", "polarity": "好评", "touchpoint": "冰箱", "context": {},
             "nodes": [{"role": "体验", "quote": f"冰箱好用{i}"}]} for i in range(n)]


def _run_scenes(monkeypatch, fake, n: int = 7):
    monkeypatch.setattr(theme_cell, "SCENE_BATCH", 4)
    monkeypatch.setattr(theme_cell, "call_json", fake)
    return asyncio.run(theme_cell._assign_scenes(Settings(), build_vocab(), _exps(n), None))


def _answer(messages) -> dict:
    items = json.loads(messages[1]["content"])["items"]
    return {"items": [{"i": it["i"], **SCENE, "aspect": "冷饮"} for it in items]}


def test_truncated_batches_are_split(monkeypatch):
    sizes = []

    async def fake(settings, role, messages, **kw):
        n = len(json.loads(messages[1]["content"])["items"])
        sizes.append(n)
        if n > 1:
            raise Truncated("截断")
        return _answer(messages), None

    results, skipped = _run_scenes(monkeypatch, fake)
    assert skipped == 0
    assert len(results) == 7 and all(scene for scene, _ in results.values())
    assert max(sizes) == 4 and sizes.count(1) == 7


@pytest.mark.parametrize("exc", [LlmRetryError("503"), LlmConfigError("401 Key 不正确")])
def test_service_errors_fail_the_step(monkeypatch, exc):
    async def fake(settings, role, messages, **kw):
        raise exc

    with pytest.raises(type(exc)):
        _run_scenes(monkeypatch, fake)


def test_bad_output_is_counted_not_hidden(monkeypatch):
    async def fake(settings, role, messages, **kw):
        items = json.loads(messages[1]["content"])["items"]
        if items[0]["体验"] == ["冰箱好用0"]:
            raise BadOutput("两次输出都不是合法 JSON")
        return _answer(messages), None

    results, skipped = _run_scenes(monkeypatch, fake)
    assert skipped == 4 and len(results) == 3


def test_theme_split_keeps_names_consistent(monkeypatch):
    seen_existing = []

    async def fake(settings, role, messages, **kw):
        payload = json.loads(messages[1]["content"])
        seen_existing.append(payload["existing_themes"])
        if len(payload["touchpoints"]) > 2:
            raise Truncated("截断")
        return {"map": [{"i": t["i"], "theme": "车载冰箱"} for t in payload["touchpoints"]]}, None

    monkeypatch.setattr(theme_cell, "call_json", fake)
    tps = [(f"k{i}", f"冰箱{i}", 1) for i in range(4)]
    themes, fallback = asyncio.run(theme_cell._assign_themes(Settings(), tps, None))
    assert fallback == 0 and set(themes.values()) == {"车载冰箱"}
    # 拆开后的后一半能看到前一半起的主题名
    assert seen_existing[-1] == ["车载冰箱"]
