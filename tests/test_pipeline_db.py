"""端到端（要 Postgres）：用假模型跑完 抽取 → 主题与用车场景 → 要点归并 → 写卡 → 场景库比对 → 接口与导出。

M4 验收"高亮与引文逐字一致（含 emoji 样例）"的后端部分：接口给出的每个 UTF-16 位置，
按浏览器的切法切出来都必须和库里的逐字引文一样。

设置 TEST_DATABASE_URL 才跑；库名必须含 test（会清空整个库）：
    docker run -d --rm --name r2s-test-pg -e POSTGRES_PASSWORD=test -e POSTGRES_DB=r2s_test \\
        -p 127.0.0.1:55432:5432 docker.m.daocloud.io/library/postgres:16-bookworm
    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/r2s_test uv run pytest -q tests/test_pipeline_db.py
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
from datetime import date

import psycopg
import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）",
)

GENERAL = "通用 / 特殊场景"
TRIP = "家庭 - 中长途出游"
# 假的用车场景判定：主题 → (场景, 依据)。冰箱的依据按口碑原文取（第 2 条口碑的"带全家出门"和抽取出的情境节点是同一段）
SCENE_BASIS = {"停车": (GENERAL, ("停车太难了", "老小区窄车位", "停车很轻松")),
               "车载冰箱": (TRIP, ("带全家出门", "带娃神器")), "后排空间": (GENERAL, ())}

# 口碑：(series_id, 作者, 购车价, [(分段名, 分数, 正文)])
REVIEWS = [
    (101, "千纸鹤飞飞0", "49.98万", [
        ("最满意", None, "冰箱真是带娃神器👍🏻夏天冰镇可乐，冬天温个奶瓶。"),
        ("最不满意", None, "😂😂停车太难了，车身太宽，两边只剩十几公分。"),
    ]),
    (101, "fg小文", "52.8万", [
        ("最满意", None, "带全家出门，冰箱冷热两用很方便。"),
        ("最不满意", None, "老小区窄车位，车身太宽，下车开门很难。"),
    ]),
    (102, "蔚来车主A", "45万", [
        ("最不满意", None, "停车太难了，车身太宽，只能停最边上。"),
        ("空间", 5, "7⃣后排两个孩子坐着很宽松。"),
    ]),
    (102, "蔚来车主B", "46万", [("最满意", None, "停车很轻松，全景影像看得清。")]),
]

# 假抽取：分段正文 → 体验。故意放一个半角逗号的引文（要按原文全角逗号入库）和一个原文里没有的引文（要丢掉）
EXTRACT_SCRIPT = {
    "冰箱真是带娃神器👍🏻夏天冰镇可乐，冬天温个奶瓶。": [("值得分享", "车载冰箱", [
        ("体验", "冰箱真是带娃神器👍🏻"), ("原因", "夏天冰镇可乐,冬天温个奶瓶"), ("对照", "瞎编的对照"),
    ])],
    "😂😂停车太难了，车身太宽，两边只剩十几公分。": [("不满", "停车", [
        ("体验", "停车太难了"), ("原因", "车身太宽"), ("影响", "两边只剩十几公分"),
    ])],
    "带全家出门，冰箱冷热两用很方便。": [("好评", "冰箱", [
        ("情境", "带全家出门"), ("体验", "冰箱冷热两用很方便"), ("原因", "冷热两用"),
    ])],
    "老小区窄车位，车身太宽，下车开门很难。": [("不满", "停车", [
        ("情境", "老小区窄车位"), ("原因", "车身太宽"), ("体验", "下车开门很难"),
    ])],
    "停车太难了，车身太宽，只能停最边上。": [("不满", "停车", [
        ("体验", "停车太难了"), ("原因", "车身太宽"), ("应对", "只能停最边上"),
    ])],
    "7⃣后排两个孩子坐着很宽松。": [("好评", "后排空间", [("体验", "后排两个孩子坐着很宽松")])],
    "停车很轻松，全景影像看得清。": [("好评", "停车", [("体验", "停车很轻松"), ("原因", "全景影像看得清")])],
}

LIBRARY = [
    {"id": "68", "title": "停进狭小的车位", "mainScene": "通用 / 特殊场景", "subScene": "复杂停车环境",
     "stage": "在车内 - 准备下车", "story": "[停进狭小的车位]\n\n车位很窄。", "pain": "车位窄", "insight": "停车辅助",
     "productSubcategory": "泊车安全"},
]

CALLS: dict[str, int] = {}


def _reply(obj) -> dict:
    return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


async def fake_chat(base_url, api_key, model_name, messages, **kwargs):
    system, user = messages[0]["content"], json.loads(messages[1]["content"])  # 重写时末尾会多一条文字说明
    if system.startswith("你是一名用户体验研究员"):
        CALLS["extract"] = CALLS.get("extract", 0) + 1
        exps = []
        for sec in user["sections"]:
            for polarity, tp, nodes in EXTRACT_SCRIPT.get(sec["text"], []):
                exps.append({"polarity": polarity, "touchpoint": tp, "share_signal": "无", "context": {},
                             "nodes": [{"role": r, "text": q[:6], "quote": q, "section": sec["no"]} for r, q in nodes]})
        return _reply({"experiences": exps})
    if system.startswith("你是汽车口碑分析员，负责给主题分大类"):
        CALLS["category"] = CALLS.get("category", 0) + 1
        cats = {"停车": "驾驶辅助与安全", "车载冰箱": "座舱舒适", "后排空间": "空间布局"}
        return _reply({"map": [{"i": t["i"], "category": cats.get(t["theme"], "其他")} for t in user["themes"]]})
    if system.startswith("你是汽车口碑分析员，负责归并要点"):
        CALLS["point"] = CALLS.get("point", 0) + 1
        names = {"窄车位下车难": "窄车位下车", "影像看得清": "全景影像", "冷热饮随取": "冷热饮", "宽松": "后排宽敞度"}
        return _reply({"map": [{"i": a["i"], "point": names.get(a["a"], a["a"])} for a in user["aspects"]]})
    if system.startswith("你是汽车口碑分析员，负责整理一个主题的要点表"):
        CALLS["codebook"] = CALLS.get("codebook", 0) + 1
        return _reply({"points": [p["p"] for p in user["points"]]})
    if system.startswith("你是汽车口碑分析员。下面是一个主题的最终要点表"):
        CALLS["assign"] = CALLS.get("assign", 0) + 1
        return _reply({"map": [{"i": p["i"], "point": p["p"]} for p in user["points"]]})
    if system.startswith("你是汽车口碑分析员。下面是车主的体验"):
        CALLS["aspect"] = CALLS.get("aspect", 0) + 1
        items = []
        for it in user["items"]:
            if it["theme"] == "停车":
                aspect = "窄车位下车难" if it["polarity"] in ("不满", "不及预期") else "影像看得清"
            else:
                aspect = "冷热饮随取" if it["theme"] == "车载冰箱" else "宽松"
            items.append({"i": it["i"], "aspect": aspect})
        return _reply({"items": items})
    if system.startswith("你是汽车口碑分析员"):
        CALLS["classify"] = CALLS.get("classify", 0) + 1
        return _reply({"map": [{"i": t["i"], "theme": "车载冰箱" if "冰箱" in t["tp"] else t["tp"]}
                               for t in user["touchpoints"]]})
    if system.startswith("你是智能座舱场景研究员。下面是若干条车主口碑"):
        CALLS["scene"] = CALLS.get("scene", 0) + 1
        items = []
        for review in user["reviews"]:
            text = "".join(s["text"] for s in review["sections"])
            assert isinstance(review["purposes"], list)
            for e in review["experiences"]:
                scene, bases = SCENE_BASIS[e["theme"]]
                basis = next((b for b in bases if b in text), None)
                items.append({"i": e["i"], "scene": scene, "basis": basis, "purpose": None})
        return _reply({"items": items})
    if system.startswith("你是智能座舱场景研究员，把一组车主体验写成"):
        CALLS["write_card"] = CALLS.get("write_card", 0) + 1
        by_role: dict[str, list[str]] = {}
        for review in user["evidence"]:
            for n in review["nodes"]:
                by_role.setdefault(n["role"], []).append(n["id"])
        fridge = user["theme"] == "车载冰箱"
        p1 = ["ctx"] if "情境" in by_role else ["exp"]
        titles = {"车载冰箱": "长途带娃路上的冷饮与温水", "后排空间": "后排两个孩子也宽松"}
        title = titles.get(user["theme"]) or ("窄车位停好后，家人下车难" if user["direction"] == "负向" else "大车停车，全景影像帮大忙")
        if user["theme"] == "后排空间":
            assert user["scene"] == {"mainScene": GENERAL, "positioning": "个人,家庭,工作", "note": "车主大多没有交代具体场景"}
        else:
            assert "note" not in user["scene"] and "user_value_hint" not in user
        return _reply({
            "title": title,
            "paragraphs": [{"text": "带着家人出门。", "refs": p1}, {"text": "体验和原因。", "refs": ["exp", "r1"]},
                           {"text": "希望以后更好。", "refs": []}],
            "pain": "痛点或期望", "insight": "需求洞察", "featureLogic": "概念介绍",
            "breakdown": {"exp": {"text": "体验概括", "ids": by_role.get("体验", [])},
                          "reasons": [{"text": "原因概括", "ids": by_role.get("原因", [])}]},
            "mainRole": "车主 - 中年家长", "mainSeat": "主驾", "otherRoles": "孩子", "otherSeats": "二排",
            "valueTheme": "关怀陪伴" if fridge else "安全安心",
            "type": "概念", "productSubcategory": "出行补给管家" if fridge else "泊车安全",
            "conceptCategory": "概念 - 出游探索" if fridge else "概念 - 全场景安全",
        })
    if system.startswith("你是场景卡审核员"):
        CALLS["verify"] = CALLS.get("verify", 0) + 1
        return _reply({"ok": True, "problems": []})
    raise AssertionError("未知提示词：" + system[:30])


def js_slice(text: str, start: int, end: int) -> str:
    return text.encode("utf-16-le")[2 * start: 2 * end].decode("utf-16-le")


@pytest.fixture
def pipeline(monkeypatch, make_client):
    from app.config import get_settings
    from app.llm import config as llm_config
    from app.llm.crypto import encrypt, generate_key

    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    monkeypatch.setenv("MODEL_SECRET_KEY", generate_key())
    get_settings.cache_clear()
    llm_config.invalidate()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    from app.migrations import run as migrate
    migrate()

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO model_services (id, name, base_url, api_key_enc) VALUES (1, 'fake', 'http://fake', %s)",
                     (encrypt("k"),))
        conn.execute("INSERT INTO model_configs (id, service_id, model_name, thinking_off, json_mode) VALUES (1, 1, 'fake', '{}', true)")
        conn.execute("INSERT INTO role_configs (role, primary_model) VALUES ('extract', 1)")
        # 样例只有 4 位车主：门槛放到 1 位，让每个要点都出卡（门槛本身在 test_cards_logic 里测）
        conn.execute("UPDATE run_params SET value='1' WHERE key='card_min_owners'")
        conn.execute("INSERT INTO series (id, autohome_id, name, brand) VALUES (101, 101, '问界M9', '问界'), (102, 102, '蔚来ES8', '蔚来')")
        study_id = conn.execute(
            "INSERT INTO studies (short_id, series_ids, pipeline) VALUES ('R2S-1', '{101,102}', 'cards') RETURNING id").fetchone()[0]
        review_ids = []
        for i, (series_id, author, price, sections) in enumerate(REVIEWS):
            rid = conn.execute(
                "INSERT INTO reviews (autohome_id, series_id, show_id, spec_name, post_time, username, author_id, buy_price, raw_html) "
                "VALUES (%s,%s,%s,'2026款',%s,%s,%s,%s,'<html></html>') RETURNING id",
                (i + 1, series_id, f"show{i}", date(2026, 7, i + 1), author, f"uid{i}", price),
            ).fetchone()[0]
            for seq, (name, score, body) in enumerate(sections):
                conn.execute("INSERT INTO review_sections (review_id, seq, name, score, body) VALUES (%s,%s,%s,%s,%s)",
                             (rid, seq, name, score, body))
            review_ids.append(rid)
        conn.execute("UPDATE reviews SET purposes = '[\"接送小孩\"]' WHERE id = %s", (review_ids[2],))

    import app.llm.roles as roles
    import app.taxonomy as taxonomy

    async def fake_library():
        return LIBRARY, "测试"

    monkeypatch.setattr(roles, "chat", fake_chat)
    monkeypatch.setattr(taxonomy, "fetch_library", fake_library)
    CALLS.clear()

    async def run_all() -> None:
        from app.stages.cards import run_write_cards
        from app.stages.extract import extract_review
        from app.stages.points import run_points
        from app.stages.relate import run_relate
        from app.stages.theme_cell import run_theme_cell

        settings = await llm_config.load()
        async with await psycopg.AsyncConnection.connect(TEST_URL, autocommit=True) as conn:
            for rid in review_ids:
                cur = await conn.execute("SELECT seq, name, score, note, body FROM review_sections WHERE review_id=%s ORDER BY seq", (rid,))
                sections = [dict(zip(["seq", "name", "score", "note", "body"], r)) for r in await cur.fetchall()]
                await extract_review(review_id=rid, sections=sections, meta={}, settings=settings)
        await run_theme_cell(study_id, settings)
        await run_points(study_id, settings)
        await run_write_cards(study_id, settings)
        await run_relate(study_id)

    asyncio.run(run_all())
    client = make_client(DATABASE_URL=TEST_URL, MODEL_SECRET_KEY=os.environ["MODEL_SECRET_KEY"])
    return {"study_id": study_id, "client": client, "run_all": run_all, "review_ids": review_ids}


def test_pipeline_quotes_and_highlights(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    with psycopg.connect(TEST_URL) as conn:
        quotes = {q for (q,) in conn.execute("SELECT quote FROM experience_nodes")}
    # 半角逗号的引文按原文全角逗号入库；原文里没有的引文丢掉
    assert "夏天冰镇可乐，冬天温个奶瓶" in quotes and "瞎编的对照" not in quotes

    listing = client.get(f"/api/studies/{study_id}/cards").json()
    titles = {c["title"]: c for c in listing["items"]}
    assert set(titles) == {"窄车位停好后，家人下车难", "长途带娃路上的冷饮与温水", "大车停车，全景影像帮大忙",
                           "后排两个孩子也宽松"}
    park = titles["窄车位停好后，家人下车难"]
    assert park["review_count"] == 3 and park["owner_count"] == 3 and park["counter_count"] == 1
    assert park["point"] == "窄车位下车" and park["point_owners"] == 3 and not park["no_scene"]
    assert [v["name"] for v in park["vehicles"]] == ["问界M9", "蔚来ES8"]
    assert park["relation"] == "有相关" or park["relation"] == "补证据"
    assert park["scene"] == GENERAL and park["scene_basis"] in {"「停车太难了」", "「老小区窄车位」"}
    space = titles["后排两个孩子也宽松"]
    # 车主没说明场景：归通用，卡面写"场景未说明"
    assert space["no_scene"] and space["scene"] == GENERAL and space["main_scene"] == GENERAL
    assert space["point"] == "后排宽敞度" and space["scene_basis"] is None
    fridge = titles["长途带娃路上的冷饮与温水"]
    assert fridge["scene"] == TRIP and fridge["owner_count"] == 2 and fridge["sub_scene"] is None
    # 场景卡（v4.11）：主题 × 场景，2 位车主够门槛，不按要点切，卡上列出包含的要点
    assert fridge["point"] is None and fridge["points"] == [{"point": "冷热饮", "owners": 2}]
    assert park["points"] is None and space["points"] is None
    assert fridge["user_value"] is None and fridge["value_theme"] == "关怀陪伴"
    assert listing["scene_order"][0] == "工作 - 工作代步" and listing["scene_order"][-1] == GENERAL
    assert listing["coverage"]["total"] == 4
    assert {"name": GENERAL, "count": 3} in listing["coverage"]["scene"]
    assert listing["themes"]["停车"] == {"category": "驾驶辅助与安全", "owners": 4}
    assert listing["visible_points"] == 10

    checked = 0
    for card in listing["items"]:
        detail = client.get(f"/api/cards/{card['no']}").json()
        assert detail["nodes"][0]["key"] in ("ctx", "exp")
        assert all(set(p["refs"]) <= {n["key"] for n in detail["nodes"]} for p in detail["story"]["paragraphs"])
        # 用户原声（v4.14）：片段是原文逐字子串，高亮位置按浏览器的切法切出来就是引文；不带昵称
        for kind in ("support", "counter"):
            for voice in detail["voices"][kind]:
                review = client.get(f"/api/reviews/{voice['review_id']}", params={"card": card["no"]}).json()
                assert any(voice["text"] in s["text"] for s in review["sections"])
                assert voice["marks"]
                for mark in voice["marks"]:
                    assert js_slice(voice["text"], mark["start"], mark["end"]) in quotes
                    checked += 1
        assert len(detail["voices"]["counter"]) <= 3 and "千纸鹤飞飞0" not in json.dumps(detail["voices"], ensure_ascii=False)
        assert len({v["review_id"] for v in detail["voices"]["support"]}) == len(detail["voices"]["support"])
        for view in ("support", "counter"):
            ev = client.get(f"/api/cards/{card['no']}/evidence", params={"view": view}).json()
            for item in ev["items"]:
                for mark in item["snippet"]["marks"]:
                    assert js_slice(item["snippet"]["text"], mark["start"], mark["end"]) in quotes
                review = client.get(f"/api/reviews/{item['review_id']}", params={"card": card["no"]}).json()
                texts = {s["seq"]: s["text"] for s in review["sections"]}
                for hit in review["hits"]:
                    assert js_slice(texts[hit["section"]], hit["start"], hit["end"]) in quotes
                    checked += 1
                assert "千纸鹤飞飞0" not in json.dumps(review, ensure_ascii=False)  # 平台内只显示脱敏昵称
    assert checked >= 10

    # emoji 口碑：Python 下标 8，UTF-16 下标 10
    rid = pipeline["review_ids"][0]
    review = client.get(f"/api/reviews/{rid}", params={"card": park["no"]}).json()
    hit = next(h for h in review["hits"] if h["label"] == "原因①")
    assert (hit["section"], hit["start"], hit["end"]) == (1, 10, 14)


def test_node_filter_and_also_supports(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    listing = client.get(f"/api/studies/{study_id}/cards").json()
    park = next(c for c in listing["items"] if c["title"] == "窄车位停好后，家人下车难")
    # 情境节点：抽取出的"老小区窄车位"（也是第 2 条口碑的场景依据），加上另两条口碑的场景依据
    ev = client.get(f"/api/cards/{park['no']}/evidence", params={"node": "ctx"}).json()
    assert ev["total"] == 3 and all(m["key"] == "ctx" for i in ev["items"] for m in i["snippet"]["marks"])
    facets = {f["key"]: f["reviews"] for f in ev["facets"]["nodes"]}
    assert facets["exp"] == 3 and facets["r1"] == 3
    veh = client.get(f"/api/cards/{park['no']}/evidence", params={"vehicle": 102}).json()
    assert veh["total"] == 1
    # 第一条口碑同时支撑停车卡和冰箱卡
    review = client.get(f"/api/reviews/{pipeline['review_ids'][0]}", params={"card": park["no"]}).json()
    assert [c["title"] for c in review["also_supports"]] == ["长途带娃路上的冷饮与温水"]


def test_exports(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    ids = ",".join(str(c["id"]) for c in client.get(f"/api/studies/{study_id}/cards").json()["items"])
    resp = client.get(f"/api/studies/{study_id}/export", params={"format": "csv", "cards": ids})
    assert resp.status_code == 200 and "attachment" in resp.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert rows[0][:3] == ["编号", "标题", "用户故事"] and "千纸鹤飞飞0" not in resp.text
    with_names = client.get(f"/api/studies/{study_id}/export", params={"format": "csv", "cards": ids, "nickname": "true"})
    assert "千纸鹤飞飞0" in with_names.content.decode("utf-8-sig")
    xlsx = client.get(f"/api/studies/{study_id}/export", params={"format": "xlsx", "cards": ids})
    assert xlsx.content[:2] == b"PK"
    stories = json.loads(client.get(f"/api/studies/{study_id}/export", params={"format": "json", "cards": ids}).content)
    assert all(len([k for k in s if not k.startswith("_")]) == 26 for s in stories)
    card_no = client.get(f"/api/studies/{study_id}/cards").json()["items"][0]["no"]
    ev_csv = client.get(f"/api/cards/{card_no}/evidence.csv")
    assert ev_csv.status_code == 200 and "引文" in ev_csv.content.decode("utf-8-sig").splitlines()[0]


def test_rerun_is_idempotent_and_cached(pipeline):
    before = dict(CALLS)
    asyncio.run(pipeline["run_all"]())
    with psycopg.connect(TEST_URL) as conn:
        cards = conn.execute("SELECT count(*) FROM cards").fetchone()[0]
        evidence = conn.execute("SELECT count(*) FROM card_evidence").fetchone()[0]
    assert cards == 4 and evidence > 0
    assert CALLS == before  # 重跑全部命中缓存，不再调用模型


def test_experience_search(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    url = f"/api/studies/{study_id}/experiences"
    everything = client.get(url).json()["total"]
    # 空格分隔表示同时包含：搜触点、概括和原文引文
    both = client.get(url, params={"q": "停车 老小区"}).json()
    assert both["total"] == 1 and both["terms"] == ["停车", "老小区"]
    assert client.get(url, params={"q": "停车 车身太宽"}).json()["total"] == 3
    assert client.get(url, params={"q": "停车"}).json()["total"] == 4
    # 和类型筛选叠加
    neg = client.get(url, params={"q": "停车", "polarity": "好评"}).json()
    assert neg["total"] == 1
    # 搜引文里的 emoji；搜不到；LIKE 通配符按字面
    assert client.get(url, params={"q": "👍🏻"}).json()["total"] == 1
    assert client.get(url, params={"q": "不存在的词"}).json()["total"] == 0
    assert client.get(url, params={"q": "%"}).json()["total"] == 0
    assert client.get(url, params={"q": "_"}).json()["total"] == 0
    assert client.get(url, params={"q": "  "}).json()["total"] == everything


def test_review_time_range(pipeline):
    """时间范围（PLAN §5.1）：范围外的口碑不进体验列表、不进主题与写卡；进度页分开计数。"""
    client, study_id = pipeline["client"], pipeline["study_id"]
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        # 4 条口碑发表于 2026-07-01 … 07-04；只要 07-03 起的（第 3、4 条，都是蔚来ES8）
        conn.execute("UPDATE studies SET review_years=1, review_since='2026-07-03' WHERE id=%s", (study_id,))
    progress = client.get(f"/api/studies/{study_id}/progress").json()
    assert (progress["reviews_listed"], progress["reviews_fetched"], progress["reviews_extracted"]) == (4, 2, 2)
    assert progress["review_range"] == "近 1 年（2026-07-03 起发表）"
    items = client.get(f"/api/studies/{study_id}/experiences").json()["items"]
    assert items and {it["series_id"] for it in items} == {102}

    asyncio.run(pipeline["run_all"]())
    with psycopg.connect(TEST_URL) as conn:
        assert {s for (s,) in conn.execute("SELECT DISTINCT series_id FROM experiences WHERE study_id=%s", (study_id,))} == {102}
        assert conn.execute(
            "SELECT count(*) FROM card_evidence ce JOIN reviews r ON r.id = ce.review_id "
            "JOIN cards c ON c.id = ce.card_id WHERE c.study_id=%s AND r.post_time < '2026-07-03'", (study_id,),
        ).fetchone()[0] == 0


def test_create_study_with_range(pipeline):
    client = pipeline["client"]
    body = {"series_ids": [101], "autohome_ids": [101], "names": ["问界M9"]}
    default = client.post("/api/studies", json=body).json()
    everything = client.post("/api/studies", json={**body, "review_years": 0}).json()
    assert client.post("/api/studies", json={**body, "review_years": 9}).status_code == 422
    with psycopg.connect(TEST_URL) as conn:
        rows = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT id, review_years, review_since FROM studies WHERE id = ANY(%s)", ([default["id"], everything["id"]],),
        ).fetchall()}
    years, since = rows[default["id"]]
    assert years == 3 and since is not None and 1094 <= (date.today() - since).days <= 1097  # 默认近 3 年
    assert rows[everything["id"]] == (None, None)
    listing = {s["id"]: s for s in client.get("/api/studies").json()}
    assert listing[everything["id"]]["review_range"] == "全部口碑"


def test_theme_overview(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    data = client.get(f"/api/studies/{study_id}/themes").json()
    assert data["totals"] == {"experiences": 7, "reviews": 4, "owners": 4, "themes": 3, "threshold": 1}
    by_theme = {t["theme"]: t for t in data["themes"]}
    assert [t["theme"] for t in data["themes"]][0] == "停车"  # 提及车主最多的在前
    park = by_theme["停车"]
    assert (park["owners"], park["pos_owners"], park["neg_owners"], park["neg_experiences"]) == (4, 1, 3, 3)
    assert park["scene_rate"] == 1 and park["points"] == 2 and park["passing_points"] == 2 and park["cards"] == 2
    assert by_theme["后排空间"]["scene_rate"] == 0 and by_theme["后排空间"]["cards"] == 1
    assert data["categories"] == ["座舱舒适", "空间布局", "驾驶辅助与安全"]

    detail = client.get(f"/api/studies/{study_id}/theme", params={"name": "停车"}).json()
    points = {p["point"]: p for p in detail["points"]}
    assert points["窄车位下车"]["neg_owners"] == 3 and points["窄车位下车"]["neg_passing"]
    assert points["窄车位下车"]["neg_quote"] in {"停车太难了", "下车开门很难"}
    assert [c["title"] for c in points["全景影像"]["cards"]] == ["大车停车，全景影像帮大忙"]
    # 场景卡挂到它包含的要点下面
    fridge = client.get(f"/api/studies/{study_id}/theme", params={"name": "车载冰箱"}).json()
    linked = fridge["points"][0]["cards"]
    assert [(c["scene_card"], c["point_owners"], c["owners"]) for c in linked] == [(True, 2, 2)]
    assert fridge["unlinked_cards"] == []
    assert detail["scenes"][0]["owners"] == 4 and detail["no_scene_owners"] == 0
    assert client.get(f"/api/studies/{study_id}/theme", params={"name": "不存在"}).status_code == 404


def test_experiences_filter_by_theme_and_point(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    url = f"/api/studies/{study_id}/experiences"
    assert client.get(url, params={"theme": "停车"}).json()["total"] == 4
    hit = client.get(url, params={"theme": "停车", "point": "窄车位下车"}).json()
    assert hit["total"] == 3 and all(i["touchpoint"] == "停车" for i in hit["items"])
    assert client.get(url, params={"theme": "停车", "q": "老小区"}).json()["total"] == 1


def test_card_detail_versions_and_scene_note(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    items = client.get(f"/api/studies/{study_id}/cards").json()["items"]
    space = next(c for c in items if c["title"] == "后排两个孩子也宽松")
    detail = client.get(f"/api/cards/{space['no']}").json()
    assert detail["no_scene"] and detail["scene"] == GENERAL
    assert detail["scene_note"] == {"no_scene": 1, "general": 0, "stated": 0, "scattered": [], "basis": []}
    assert detail["point"] == "后排宽敞度" and detail["versions"] == []
    resp = client.get(f"/api/studies/{study_id}/export", params={"format": "csv", "cards": str(space["id"])})
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    row = dict(zip(rows[0], rows[1]))
    assert row["场景说明"] == "1 位车主未说明场景" and row["用车场景"] == GENERAL and row["要点"] == "后排宽敞度"
    assert row["车型定位"] == "个人,家庭,工作" and row["子场景（可拓展）"] == "" and row["用户价值KANO"] == ""

    fridge = next(c for c in items if c["title"] == "长途带娃路上的冷饮与温水")
    detail = client.get(f"/api/cards/{fridge['no']}").json()
    assert detail["kind"] == "scene" and detail["scene_points"] == [{"point": "冷热饮", "owners": 2}]
    assert client.get(f"/api/cards/{space['no']}").json()["kind"] == "general"
    assert not detail["no_scene"] and detail["scene_note"]["stated"] == 2
    assert sorted(b["label"] for b in detail["scene_note"]["basis"]) == ["「带全家出门」", "「带娃神器」"]
    assert all(b["kind"] == "text" and b["review"] in pipeline["review_ids"] for b in detail["scene_note"]["basis"])
    resp = client.get(f"/api/studies/{study_id}/export", params={"format": "csv", "cards": str(fridge["id"])})
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    row = dict(zip(rows[0], rows[1]))
    assert row["用车场景"] == TRIP and row["车型定位"] == "家庭" and row["用车阶段"] == "" and row["要点"] == "冷热饮"
    assert row["场景说明"].startswith("依据：「") and row["用户价值KANO"] == ""


def test_scene_basis_nodes(pipeline):
    """场景依据挂成体验的"情境"节点：和抽取出的情境节点是同一段原文时直接用那个节点，不重复插入。"""
    client = pipeline["client"]
    with psycopg.connect(TEST_URL) as conn:
        rows = conn.execute(
            "SELECT e.theme, e.main_scene, n.role, n.quote FROM experiences e "
            "LEFT JOIN experience_nodes n ON n.id = e.scene_node_id ORDER BY e.id").fetchall()
        dup = conn.execute(
            "SELECT count(*) FROM (SELECT experience_id, section_seq, start_pos, end_pos FROM experience_nodes "
            "WHERE role = '情境' GROUP BY 1, 2, 3, 4 HAVING count(*) > 1) d").fetchone()[0]
    stated = [(theme, scene, role, quote) for theme, scene, role, quote in rows if quote]
    assert ("车载冰箱", TRIP, "情境", "带全家出门") in stated and ("车载冰箱", TRIP, "情境", "带娃神器") in stated
    assert ("后排空间", None, None, None) in rows and dup == 0
    review = client.get(f"/api/reviews/{pipeline['review_ids'][2]}").json()
    assert review["purposes"] == ["接送小孩"]
    with psycopg.connect(TEST_URL) as conn:
        notes = conn.execute("SELECT stage_notes->'theme_cell' FROM studies WHERE id=%s", (pipeline["study_id"],)).fetchone()[0]
    assert (notes["specific"], notes["general"], notes["no_scene"], notes["basis_rejected"]) == (2, 4, 1, 0)


def test_needs_summary(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    needs = {n["value_theme"]: n for n in client.get(f"/api/studies/{study_id}/themes").json()["needs"]}
    assert needs["安全安心"]["cards"] == 3 and needs["安全安心"]["pos_cards"] == 2 and needs["安全安心"]["neg_cards"] == 1
    assert needs["关怀陪伴"]["cards"] == 1 and needs["关怀陪伴"]["owners"] == 2
    assert needs["安全安心"]["themes"][0] == {"theme": "停车", "cards": 2}
