"""M1 逻辑单元测试：加密、引文校验与定位、汽车之家分段解析、搜索变体展开、JSON 解析。"""

import json

from app.llm.crypto import decrypt, encrypt, generate_key
from app.llm.roles import parse_json_text
from app.sources.autohome import normalize_query, parse_sections
from app.stages.extract import verify_and_locate


# ── 加密 ─────────────────────────────────────────────────────────────────────

def test_encrypt_decrypt(monkeypatch):
    import os, base64
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
    monkeypatch.setenv("MODEL_SECRET_KEY", key)
    plaintext = "sk-test-key-12345"
    enc = encrypt(plaintext)
    assert enc != plaintext
    assert decrypt(enc) == plaintext


def test_generate_key_roundtrip(monkeypatch):
    import os, base64
    key = generate_key()
    monkeypatch.setenv("MODEL_SECRET_KEY", key)
    assert decrypt(encrypt("hello")) == "hello"


# ── 引文校验与定位（M4 起每个节点都要有引文，并记下分段和位置） ─────────────

def _sections(*bodies):
    return [{"seq": i, "name": f"段{i}", "score": None, "body": b} for i, b in enumerate(bodies)]


def test_verify_quotes_passes_valid():
    sections = _sections("驾驶感受非常棒，方向盘很轻")
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "方向盘轻", "quote": "方向盘很轻", "section": 0},
        {"role": "原因", "text": "电动助力", "quote": "驾驶感受非常棒", "section": 0},
    ]}]
    result = verify_and_locate(exps, sections)
    assert len(result) == 1
    assert [(n["section"], n["start"], n["end"]) for n in result[0]["nodes"]] == [(0, 8, 13), (0, 0, 7)]


def test_verify_quotes_drops_bad_supporting_node():
    sections = _sections("驾驶感受非常棒")
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "很好", "quote": "驾驶感受非常棒"},
        {"role": "原因", "text": "电动助力", "quote": "电动助力精准"},  # 不在原文里
    ]}]
    result = verify_and_locate(exps, sections)
    assert len(result) == 1
    assert len(result[0]["nodes"]) == 1  # 原因被丢掉，体验留着


def test_verify_quotes_drops_whole_exp_if_experience_node_bad():
    sections = _sections("方向盘很轻")
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "不在原文里", "quote": "驾驶感受超好"},
    ]}]
    assert verify_and_locate(exps, sections) == []


def test_verify_quotes_empty_quote_is_dropped():
    # PLAN §6.5：每个节点至少有 1 条逐字引文；体验节点没有引文，整个体验丢掉
    sections = _sections("很好")
    exps = [{"polarity": "好评", "touchpoint": "空间", "nodes": [
        {"role": "体验", "text": "好", "quote": ""},
    ]}]
    assert verify_and_locate(exps, sections) == []


def test_verify_quotes_rejects_cross_section_quote():
    # 引文必须是某一个分段的连续子串，不能跨段拼接
    sections = _sections("后排很宽敞", "座椅很舒服")
    exps = [{"polarity": "好评", "touchpoint": "后排", "nodes": [
        {"role": "体验", "text": "宽敞舒服", "quote": "后排很宽敞座椅很舒服"},
    ]}]
    assert verify_and_locate(exps, sections) == []


def test_verify_quotes_rejects_unknown_polarity():
    sections = _sections("方向盘很轻")
    exps = [{"polarity": "很好", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "轻", "quote": "方向盘很轻"},
    ]}]
    assert verify_and_locate(exps, sections) == []


# ── 分段解析（详见 test_parse_sections.py 的页面样本） ──────────────────────────

def test_parse_sections_basic():
    html = """<html><body>
    <div class="space kb-item"><h1>最满意 </h1><p class="kb-item-msg">座椅很舒适</p></div>
    <div class="space kb-item"><h1>空间 <div class="athm-star"></div><span class="star-num">5</span></h1>
    <p class="kb-item-msg">后排腿部空间充足</p></div>
    </body></html>"""
    sections = parse_sections(html)
    assert [(s["name"], s["score"], s["body"]) for s in sections] == [
        ("最满意", None, "座椅很舒适"), ("空间", 5, "后排腿部空间充足"),
    ]


# ── 搜索变体展开 ──────────────────────────────────────────────────────────────

def test_normalize_query_adds_spaced_variant():
    variants = normalize_query("坦克300")
    assert "坦克300" in variants
    assert "坦克 300" in variants


def test_normalize_query_trims_spaces():
    variants = normalize_query("  奔驰S级  ")
    assert "奔驰S级" in variants[0]


def test_normalize_query_already_spaced():
    variants = normalize_query("坦克 300")
    assert "坦克 300" in variants
    assert "坦克300" in variants


# ── JSON 解析 ─────────────────────────────────────────────────────────────────

def test_parse_response_plain_json():
    raw = json.dumps({"experiences": [{"polarity": "好评", "touchpoint": "冰箱"}]})
    assert parse_json_text(raw)["experiences"][0]["polarity"] == "好评"


def test_parse_response_code_fenced():
    raw = '```json\n{"experiences": [{"polarity": "不满"}]}\n```'
    assert parse_json_text(raw)["experiences"][0]["polarity"] == "不满"


def test_parse_response_with_leading_text():
    raw = '好的，结果如下：{"experiences": []} 以上。'
    assert parse_json_text(raw) == {"experiences": []}


def test_purpose_names():
    from app.sources.autohome import purpose_names

    assert purpose_names({"purposes": [{"id": 1, "name": "上下班"}, {"id": 4, "name": " 自驾游 "}, {"id": 1, "name": "上下班"}]}) == [
        "上下班", "自驾游"]
    assert purpose_names({"purposes": []}) == []
    assert purpose_names({}) is None and purpose_names({"purposes": "上下班"}) is None


def test_model_pause_notices_are_recognized():
    """模型相关的暂停提示（熔断、Key 不对、角色没配）要能认出来，调模型成功时才清得掉；汽车之家的暂停不算。"""
    import pytest

    from app.llm.client import LlmConfigError
    from app.llm.config import Settings
    from app.llm.roles import RoleNotConfigured, resolve_role
    from app.worker.loop import BREAKER_NOTICE, config_notice, is_model_notice, role_notice

    with pytest.raises(RoleNotConfigured) as missing:
        resolve_role(Settings(), "write_card")
    assert is_model_notice(BREAKER_NOTICE)
    assert is_model_notice(config_notice(LlmConfigError("401 访问秘钥无效")))
    assert is_model_notice(role_notice(missing.value))
    assert not is_model_notice("汽车之家采集暂停：遇到验证码") and not is_model_notice(None)
