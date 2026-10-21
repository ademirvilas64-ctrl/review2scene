"""探测逻辑里的纯函数。"""

import json

from app.probe.autohome import search_params, series_candidates
from app.probe.llm import chat_endpoint, deep_merge, models_endpoint, sanitize
from app.probe.outbound import STORY_KEYS, check_stories


def test_chat_endpoint_variants():
    assert chat_endpoint("https://gw.example.com") == "https://gw.example.com/v1/chat/completions"
    assert chat_endpoint("https://gw.example.com/v1/") == "https://gw.example.com/v1/chat/completions"
    assert chat_endpoint("https://gw.example.com/api/v1") == "https://gw.example.com/api/v1/chat/completions"
    full = "https://gw.example.com/v1/chat/completions"
    assert chat_endpoint(full) == full
    assert models_endpoint("https://gw.example.com/v1") == "https://gw.example.com/v1/models"


def test_deep_merge_keeps_nested_keys():
    merged = deep_merge({"thinking": {"type": "enabled"}}, {"thinking": {"budget_tokens": 512}, "x": 1})
    assert merged == {"thinking": {"type": "enabled", "budget_tokens": 512}, "x": 1}


def test_sanitize_masks_key():
    assert "sk-123" not in sanitize("bad key sk-123 rejected", "sk-123")


def test_search_params_put_query_into_ext():
    params = search_params("坦克 300", "uid-1")
    assert params["q"] == "坦克 300"
    assert json.loads(params["ext"])["q"] == "坦克 300"


def test_series_candidates_skip_ranking_boxes():
    payload = {"result": {"itemlist": [
        {"iteminfo": {"type": "simplify_series_figure", "data": {"seriesid": 5810, "seriesname": "坦克300", "brandname": "坦克"}}},
        {"iteminfo": {"type": "ranking_list_right", "data": {"list": [{"seriesid": 1, "seriesname": "无关车系"}]}}},
        {"iteminfo": {"type": "news", "data": {"hot_chat": {"seriesid": 0, "seriesname": ""}}}},
    ]}}
    assert series_candidates(payload) == [{"seriesid": 5810, "seriesname": "坦克300", "brand": "坦克"}]


def test_check_stories():
    item = {key: "" for key in STORY_KEYS}
    assert check_stories(json.dumps([item]))[0]
    assert not check_stories(json.dumps([{"id": 1}]))[0]
    assert not check_stories("not json")[0]
