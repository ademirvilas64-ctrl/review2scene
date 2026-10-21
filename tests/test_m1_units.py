"""M1 逻辑单元测试：加密、引文校验、汽车之家分段解析、搜索变体展开。"""

import json

from app.llm.crypto import decrypt, encrypt, generate_key
from app.sources.autohome import AutohomeClient, normalize_query
from app.stages.extract import _parse_response, _verify_quotes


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


# ── 引文校验 ──────────────────────────────────────────────────────────────────

def test_verify_quotes_passes_valid():
    sections = {"最满意": {"text": "驾驶感受非常棒，方向盘很轻", "score": 5}}
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "方向盘轻", "quote": "方向盘很轻"},
        {"role": "原因", "text": "电动助力", "quote": "驾驶感受非常棒"},
    ]}]
    result = _verify_quotes(exps, sections)
    assert len(result) == 1
    assert len(result[0]["nodes"]) == 2


def test_verify_quotes_drops_bad_supporting_node():
    sections = {"最满意": {"text": "驾驶感受非常棒", "score": 5}}
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "很好", "quote": "驾驶感受非常棒"},
        {"role": "原因", "text": "电动助力", "quote": "电动助力精准"},  # 不在原文里
    ]}]
    result = _verify_quotes(exps, sections)
    assert len(result) == 1
    assert len(result[0]["nodes"]) == 1  # 原因被丢掉，体验留着


def test_verify_quotes_drops_whole_exp_if_experience_node_bad():
    sections = {"最满意": {"text": "方向盘很轻", "score": 5}}
    exps = [{"polarity": "好评", "touchpoint": "方向盘", "nodes": [
        {"role": "体验", "text": "不在原文里", "quote": "驾驶感受超好"},  # 不在原文
    ]}]
    assert _verify_quotes(exps, sections) == []


def test_verify_quotes_empty_quote_passes():
    sections = {"最满意": {"text": "很好", "score": 5}}
    exps = [{"polarity": "好评", "touchpoint": "空间", "nodes": [
        {"role": "体验", "text": "好", "quote": ""},  # 空 quote 也算通过
    ]}]
    result = _verify_quotes(exps, sections)
    assert len(result) == 1


# ── 分段解析 ──────────────────────────────────────────────────────────────────

def test_parse_sections_basic():
    html = """<html><body>
    <div>最满意</div><div>5</div><p>座椅很舒适</p>
    <div>最不满意</div><p>导航不好用</p>
    </body></html>"""
    sections = AutohomeClient._parse_sections(html)
    assert "最满意" in sections
    assert sections["最满意"]["score"] == 5
    assert "座椅很舒适" in sections["最满意"]["text"]
    assert "最不满意" in sections
    assert "导航" in sections["最不满意"]["text"]


def test_parse_sections_no_score():
    html = "<div>空间</div><p>后排腿部空间充足，成年人坐着也不挤。</p>"
    sections = AutohomeClient._parse_sections(html)
    assert sections.get("空间", {}).get("score") is None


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
    exps = _parse_response(raw)
    assert exps[0]["polarity"] == "好评"


def test_parse_response_code_fenced():
    raw = '```json\n{"experiences": [{"polarity": "不满"}]}\n```'
    exps = _parse_response(raw)
    assert exps[0]["polarity"] == "不满"
