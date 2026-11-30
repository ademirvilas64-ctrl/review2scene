"""小红书接入的纯函数（PLAN §5.2 v4.13）：只读白名单、返回解析、报错归类、搜索词与分配、规则筛、链接。"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from pathlib import Path

import pytest

from app.export import review_url
from app.scope import Scope
from app.sources import xiaohongshu as xhs
from app.stages.xhs_collect import allocate, build_queries, default_search_name, scene_words
from app.stages.xhs_screen import VERDICTS, normalize_verdict, rule_filter

APP = Path(__file__).resolve().parent.parent / "app"


def test_only_read_only_calls_exist_in_code():
    """只读：代码里不能出现发布、评论、点赞、收藏的接口（组件程序里有这些路由）。"""
    assert xhs.READ_ONLY_CALLS == {
        ("GET", "/api/v1/login/status"), ("GET", "/api/v1/login/qrcode"), ("DELETE", "/api/v1/login/cookies"),
        ("POST", "/api/v1/feeds/search"), ("POST", "/api/v1/feeds/detail"),
    }
    write_routes = re.compile(r"/feeds/(comment|like|favorite|reply)|/publish|/api/v1/user/")
    for path in APP.rglob("*.py"):
        assert not write_routes.search(path.read_text(encoding="utf-8")), f"{path} 里出现了写操作接口"


def test_request_refuses_calls_outside_whitelist():
    with pytest.raises(ValueError):
        asyncio.run(xhs._request("POST", "/api/v1/feeds/comment", {"content": "x"}, 5.0))
    with pytest.raises(ValueError):
        asyncio.run(xhs._request("GET", "/api/v1/feeds/search", None, 5.0))  # 方法不对也不行


def test_request_without_component_url(monkeypatch):
    from app.config import get_settings

    monkeypatch.delenv("XHS_MCP_URL", raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(xhs.XhsNotConfigured):
            asyncio.run(xhs._request("GET", xhs.STATUS_PATH, None, 5.0))
    finally:
        get_settings.cache_clear()


def test_parse_search_keeps_notes_and_ranks():
    data = {"feeds": [
        {"id": "n1", "xsecToken": "t1", "modelType": "note", "noteCard": {
            "type": "normal", "displayTitle": "ES8 带娃出游🚗", "user": {"userId": "u1", "nickname": "小王"},
            "interactInfo": {"likedCount": "1.2万", "collectedCount": "300", "commentCount": "12"}}},
        {"id": "q1", "modelType": "hot_query"},          # 混在结果里的热搜词，不要
        {"id": "n2", "xsecToken": "t2", "modelType": "note", "noteCard": {
            "type": "video", "displayTitle": "试驾", "user": {"userId": "u2", "nickName": "老李"}}},
        {"modelType": "note"},                            # 没编号
    ]}
    notes = xhs.parse_search(data)
    assert [n["note_id"] for n in notes] == ["n1", "n2"]
    assert [n["rank"] for n in notes] == [1, 2]
    assert notes[0]["title"] == "ES8 带娃出游🚗" and notes[0]["author_name"] == "小王"
    assert notes[0]["stats"] == {"likes": "1.2万", "collects": "300", "comments": "12"}
    assert notes[1]["type"] == "video" and notes[1]["author_name"] == "老李"  # 视频留着，由调用方记成筛掉
    assert xhs.parse_search({}) == []


def test_parse_detail_both_nestings_and_timestamps():
    note = {"noteId": "n1", "type": "normal", "title": "后备箱 #蔚来ES8[话题]#", "desc": "第一行\n第二行😂",
            "time": 1754006400000, "user": {"userId": "u1", "nickname": "小王"}, "ipLocation": "上海"}
    nested = xhs.parse_detail({"feed_id": "n1", "data": {"note": note, "comments": {"list": []}}})
    flat = xhs.parse_detail({"note": {**note, "time": 1754006400}})
    for parsed in (nested, flat):
        assert parsed["note_id"] == "n1"
        assert parsed["title"] == "后备箱 #蔚来ES8[话题]#" and parsed["content"] == "第一行\n第二行😂"  # 原文一字不改
        assert parsed["post_date"] == date(2025, 8, 1)  # 北京时间
        assert parsed["author_id"] == "u1" and parsed["author_name"] == "小王"
    assert xhs.to_date(None) is None and xhs.to_date("abc") is None and xhs.to_date(0) is None


@pytest.mark.parametrize("text, kind", [
    ("小红书要求安全验证：当前会话被判定可疑，已重定向到安全验证页。", xhs.XhsBlocked),
    ("redirected to /website-login/captcha", xhs.XhsBlocked),
    ("未登录或登录态已失效：请求被重定向到登录页，请重新扫码登录", xhs.XhsNotLoggedIn),
    ("页面状态里没有未读数，可能未登录或页面结构已变化", xhs.XhsNotLoggedIn),
    ("笔记不可访问（未知原因）", xhs.XhsUnavailable),
    ("当前笔记暂时无法浏览", xhs.XhsUnavailable),
    ("该内容因违规已被删除", xhs.XhsUnavailable),
    ("工具 search_feeds 执行时发生内部错误", xhs.XhsError),
])
def test_classify_error(text, kind):
    exc = xhs.classify_error(text)
    assert type(exc) is kind
    # 被拦、登录失效要停下整个小红书；这一篇看不了、其他错误只记这一个
    assert isinstance(exc, xhs.XhsStopped) == (kind in (xhs.XhsBlocked, xhs.XhsNotLoggedIn))


def test_search_words_and_names():
    assert default_search_name("蔚来", "ES8") == "蔚来ES8"
    assert default_search_name("蔚来", "蔚来ES8") == "蔚来ES8"
    assert default_search_name(None, "坦克300") == "坦克300"
    words = scene_words({"xhs_scene_words": '["家庭长途", " 工作 ", "工作", ""]'})
    assert words == ["家庭长途", "工作"]
    assert len(scene_words({})) == 9 and len(scene_words({"xhs_scene_words": "坏了"})) == 9
    assert "接客户" in scene_words({}) and "家庭长途" not in scene_words({})
    # v4.15 起不再只搜车型名：每个词搜「车型名 + 词」
    queries = build_queries("蔚来ES8", ["真实感受", "接客户"])
    assert queries == [(1, "真实感受", "蔚来ES8 真实感受"), (2, "接客户", "蔚来ES8 接客户")]


def test_allocate_round_robin_dedup_and_cap():
    notes = [
        {"note_id": "a", "hits": {"q1": 1, "q2": 2}},
        {"note_id": "b", "hits": {"q1": 2}},
        {"note_id": "c", "hits": {"q1": 3}},
        {"note_id": "d", "hits": {"q2": 1}},
        {"note_id": "e", "hits": {"q2": 3}},
    ]
    picked, over = allocate(notes, ["q1", "q2"], cap=10)
    assert picked == ["a", "d", "b", "e", "c"] and over == []
    # 上限 3：q1 第 1、q2 第 1、q1 第 2；跨词去重（a 不会被 q2 再取一次）
    picked, over = allocate(notes, ["q1", "q2"], cap=3)
    assert picked == ["a", "d", "b"] and sorted(over) == ["c", "e"]
    assert allocate([], ["q1"], 5) == ([], [])


def test_rule_filter():
    scope = Scope([1], date(2023, 11, 12), 3)
    ok = dict(note_type="normal", content="带娃出去玩了一趟，后排空间够用，冰箱放了一路的酸奶和水果，孩子很开心。",
              post_time=date(2025, 1, 1), scope=scope, min_length=30)
    assert rule_filter(**ok) is None
    assert "视频" in rule_filter(**{**ok, "note_type": "video"})
    assert "不到 30 字" in rule_filter(**{**ok, "content": "  提车啦！  "})
    assert "不在研究的口碑时间范围内" in rule_filter(**{**ok, "post_time": date(2022, 1, 1)})
    assert "没有发布时间" in rule_filter(**{**ok, "post_time": None})
    assert rule_filter(**{**ok, "post_time": None, "scope": Scope([1], None, None)}) is None


def test_verdicts():
    assert len(VERDICTS) == 6
    assert normalize_verdict("软广/商单") == "软广 / 商单"
    assert normalize_verdict("车主真实体验") == "车主真实体验"
    assert normalize_verdict("广告") is None and normalize_verdict(None) is None


def test_review_url_for_both_platforms():
    assert review_url("autohome", "abc") == "https://k.autohome.com.cn/detail/view_abc.html"
    assert review_url("xiaohongshu", "n1", "tok") == (
        "https://www.xiaohongshu.com/explore/n1?xsec_token=tok&xsec_source=pc_search")
