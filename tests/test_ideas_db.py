"""端到端（要 Postgres）：出座舱 idea 的研究（PLAN §6.9–§6.11、§7.11 v4.15）用假模型跑完
抽取 → 主题与用车场景 → 范围与分级 → 要点归并 → 写草稿和 idea → 场景库比对，再查接口、导出、标记和改过的方向。

- 范围外的（提车、外观）哪儿都没有：不出 idea、不进主题总览和体验列表，只在「已过滤」里能看到；
- 评价级（油耗）不出 idea；
- 说同一件事的两条线索（长途腰酸背痛）合成一条 idea，放在通用；饭局叫代驾那条故事放在工作 - 休闲商务社交；
- 草稿的时刻、卡在哪、怎么变通是主线车主的逐字原话，接口给的 UTF-16 位置切出来和原话一样（含 emoji）；
- 重算后标记和用户改过的 3.0 方向都还在。

设置 TEST_DATABASE_URL 才跑；库名必须含 test（会清空整个库），命令见 tests/test_pipeline_db.py 开头。
"""

from __future__ import annotations

import asyncio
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
WORK = "工作 - 休闲商务社交"
ME = {"name": "小王", "code": "ab12cd34"}
FATIGUE = "长途开车腰背疲劳需要缓解"
VALET = "饭局后叫代驾要腾后备箱"

# 口碑：(series_id, 作者, [(分段名, 分数, 正文)])
REVIEWS = [
    (101, "车主甲", [("空间", 4, "四座车厢很大。经常喊代驾的时候，要把后备箱的东西清出来，放到后座上才行。所以饭局都开别的车。")]),
    (101, "车主乙", [("最不满意", None, "提车等了五个星期，销售一直让等。")]),
    (102, "车主丙", [("最不满意", None, "座椅太硬，跑长途腰都快断了😣。")]),
    (102, "车主丁", [("舒适性", 3, "高速开三个小时，下来腰背酸。"), ("外观", 5, "外观很大气，回头率高。")]),
    (101, "车主戊", [("油耗", 4, "油耗能接受，市区稍高。")]),
]

EXTRACT_SCRIPT = {
    "四座车厢很大。经常喊代驾的时候，要把后备箱的东西清出来，放到后座上才行。所以饭局都开别的车。": [
        ("不满", "后备箱空间", [("体验", "要把后备箱的东西清出来，放到后座上才行"), ("应对", "所以饭局都开别的车")])],
    "提车等了五个星期，销售一直让等。": [("不满", "提车等待", [("体验", "提车等了五个星期")])],
    "座椅太硬，跑长途腰都快断了😣。": [("不满", "座椅", [("体验", "座椅太硬，跑长途腰都快断了😣")])],
    "高速开三个小时，下来腰背酸。": [("不满", "座椅", [("情境", "高速开三个小时"), ("体验", "下来腰背酸")])],
    "外观很大气，回头率高。": [("好评", "外观", [("体验", "外观很大气")])],
    "油耗能接受，市区稍高。": [("好评", "油耗", [("体验", "油耗能接受")])],
}

# 假的原声分级：主题 → 判定
VOICE_SCRIPT = {
    "后备箱空间": {"scope": "座舱", "level": "故事级", "moment": "经常喊代驾的时候",
                "stuck": "要把后备箱的东西清出来，放到后座上才行", "cope": "所以饭局都开别的车", "need": VALET},
    "提车等待": {"scope": "范围外", "out_reason": "买车提车售后"},
    "座椅": {"scope": "座舱", "level": "线索级", "need": "长途开下来腰背酸痛，需要缓解"},
    "外观": {"scope": "范围外", "out_reason": "外观设计"},
    "油耗": {"scope": "座舱", "level": "评价级"},
}

LIBRARY = [
    {"id": "2", "title": "酒后代驾", "mainScene": WORK, "subScene": "商务宴请应酬", "stage": "远离车-  即将出发",
     "story": "[酒后代驾]\n\n喝了酒叫代驾。", "pain": "说不清车位", "insight": "向代驾描述车辆停放位置",
     "productSubcategory": "停车寻踪"},
]

CALLS: dict[str, int] = {}


def _reply(obj) -> dict:
    return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


def _count(name: str) -> None:
    CALLS[name] = CALLS.get(name, 0) + 1


async def fake_chat(base_url, api_key, model_name, messages, **kwargs):
    system, user = messages[0]["content"], json.loads(messages[1]["content"])
    if system.startswith("你是一名用户体验研究员"):
        _count("extract")
        exps = []
        for sec in user["sections"]:
            for polarity, tp, nodes in EXTRACT_SCRIPT.get(sec["text"], []):
                exps.append({"polarity": polarity, "touchpoint": tp, "share_signal": "无", "context": {},
                             "nodes": [{"role": r, "text": q[:6], "quote": q, "section": sec["no"]} for r, q in nodes]})
        return _reply({"experiences": exps})
    if system.startswith("你是汽车口碑分析员，负责给主题分大类"):
        return _reply({"map": [{"i": t["i"], "category": "其他"} for t in user["themes"]]})
    if system.startswith("你是汽车口碑分析员，负责归并要点"):
        return _reply({"map": [{"i": a["i"], "point": a["a"]} for a in user["aspects"]]})
    if system.startswith("你是汽车口碑分析员，负责整理一个主题的要点表"):
        return _reply({"points": [p["p"] for p in user["points"]]})
    if system.startswith("你是汽车口碑分析员。下面是一个主题的最终要点表"):
        return _reply({"map": [{"i": p["i"], "point": p["p"]} for p in user["points"]]})
    if system.startswith("你是汽车口碑分析员。下面是车主的体验"):
        return _reply({"items": [{"i": it["i"], "aspect": it["touchpoint"]} for it in user["items"]]})
    if system.startswith("你是汽车口碑分析员。下面是车主常聊"):
        _count("topic")
        return _reply({"items": [{"i": t["i"], "summary": f"{t['theme']}的小结"} for t in user["topics"]]})
    if system.startswith("你是汽车口碑分析员"):
        return _reply({"map": [{"i": t["i"], "theme": t["tp"]} for t in user["touchpoints"]]})
    if system.startswith("你是智能座舱场景研究员。下面是若干条车主口碑"):
        items = []
        for review in user["reviews"]:
            for e in review["experiences"]:
                if e["theme"] == "后备箱空间":
                    items.append({"i": e["i"], "scene": WORK, "basis": "所以饭局都开别的车", "purpose": None})
                else:
                    items.append({"i": e["i"], "scene": GENERAL, "basis": None, "purpose": None})
        return _reply({"items": items})
    if system.startswith("你是智能座舱场景研究员，服务一家智能座舱模型端的策略公司。我们和主机厂聊"):
        _count("voices")
        items = []
        for review in user["reviews"]:
            for e in review["experiences"]:
                answer = dict(VOICE_SCRIPT[e["theme"]])
                if e["theme"] == "座椅":
                    answer["stuck"] = e["experience"]
                    if "高速开三个小时" in "".join(s["text"] for s in review["sections"]):
                        answer["moment"] = "高速开三个小时"
                items.append({"i": e["i"], **answer})
        return _reply({"items": items})
    if system.startswith("你是智能座舱场景研究员，负责归并需求"):
        _count("merge")
        return _reply({"map": [{"i": it["i"], "need": FATIGUE if "腰" in it["need"] else it["need"]} for it in user["items"]]})
    if system.startswith("你是智能座舱场景研究员，服务一家智能座舱模型端的策略公司：我们只做"):
        _count("write_idea")
        valet = user["need_name"] == VALET
        assert user["main"]["experience"] and isinstance(user["others"], list)
        return _reply({
            "title": "饭局后叫代驾，后备箱要当场腾空" if valet else "长途开车腰背酸痛",
            "need": "商务饭局后叫代驾，后备箱的东西得当场挪到后座，需要更好地管理车里的物品" if valet
            else "跑长途开几个小时下来腰背酸痛，需要缓解疲劳",
            "solutions": [{"text": "饭局当天提前提醒腾出后备箱"}, {"text": "车内物品分区记录"}] if valet
            else [{"text": "按连续驾驶时长调整腰托和按摩"}, {"text": "提醒活动、建议休息"}, {"text": "到站后放松一段"}],
            "direction": "座舱空间服务" if valet else "身心关怀",
            "who": "做生意的车主" if valet else "常跑长途的车主", "pain": "要当场挪东西" if valet else "腰背酸痛",
            "expect": "不用当场腾挪" if valet else "开下来不累", "after": "代驾到了直接出发" if valet else "长途也轻松",
            "story": ["那天饭局结束叫代驾。", "后备箱的东西得挪到后座。"] if valet else ["跑长途开了几个小时。", "下来腰背很酸。"],
            "mainRole": "车主 - 小生意人/中层" if valet else "车主 - 通用", "mainSeat": "主驾",
            "otherRoles": "无", "otherSeats": "无", "valueTheme": "便利效率" if valet else "身心舒适",
            "type": "概念", "productSubcategory": "代驾交接" if valet else "长途疲劳缓解",
            "conceptCategory": "概念 - 事务随行" if valet else "概念 - 身心守护",
        })
    if system.startswith("你是座舱 idea 的审核员"):
        _count("idea_verify")
        return _reply({"ok": True, "problems": []})
    raise AssertionError("未知提示词：" + system[:40])


def js_slice(text: str, start: int, end: int) -> str:
    return text.encode("utf-16-le")[2 * start: 2 * end].decode("utf-16-le")


@pytest.fixture
def ideas(monkeypatch, make_client):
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
        conn.execute("INSERT INTO series (id, autohome_id, name, brand) VALUES (101, 101, 'Panamera', '保时捷'), (102, 102, '迈巴赫S级', '奔驰')")
        study_id = conn.execute(
            "INSERT INTO studies (short_id, series_ids) VALUES ('R2S-11', '{101,102}') RETURNING id").fetchone()[0]
        review_ids = []
        for i, (series_id, author, sections) in enumerate(REVIEWS):
            rid = conn.execute(
                "INSERT INTO reviews (autohome_id, series_id, show_id, spec_name, post_time, username, author_id, buy_price, raw_html) "
                "VALUES (%s,%s,%s,'2024款',%s,%s,%s,'120万','<html></html>') RETURNING id",
                (i + 1, series_id, f"show{i}", date(2026, 3, i + 1), author, f"uid{i}"),
            ).fetchone()[0]
            for seq, (name, score, body) in enumerate(sections):
                conn.execute("INSERT INTO review_sections (review_id, seq, name, score, body) VALUES (%s,%s,%s,%s,%s)",
                             (rid, seq, name, score, body))
            review_ids.append(rid)

    import app.llm.roles as roles
    import app.taxonomy as taxonomy

    async def fake_library():
        return LIBRARY, "测试"

    monkeypatch.setattr(roles, "chat", fake_chat)
    monkeypatch.setattr(taxonomy, "fetch_library", fake_library)
    CALLS.clear()

    async def run_all(from_stage: str = "extract") -> None:
        from app.stages.extract import extract_review
        from app.stages.ideas import run_write_ideas
        from app.stages.points import run_points
        from app.stages.relate import run_relate
        from app.stages.theme_cell import run_theme_cell
        from app.stages.voices import run_voices

        settings = await llm_config.load()
        if from_stage == "extract":
            async with await psycopg.AsyncConnection.connect(TEST_URL, autocommit=True) as conn:
                for rid in review_ids:
                    cur = await conn.execute("SELECT seq, name, score, note, body FROM review_sections WHERE review_id=%s ORDER BY seq", (rid,))
                    sections = [dict(zip(["seq", "name", "score", "note", "body"], r)) for r in await cur.fetchall()]
                    await extract_review(review_id=rid, sections=sections, meta={}, settings=settings)
        if from_stage in ("extract", "theme_cell"):
            await run_theme_cell(study_id, settings)
            await run_voices(study_id, settings)
            await run_points(study_id, settings)
        await run_write_ideas(study_id, settings)
        await run_relate(study_id)

    asyncio.run(run_all())
    client = make_client(DATABASE_URL=TEST_URL, MODEL_SECRET_KEY=os.environ["MODEL_SECRET_KEY"])
    return {"study_id": study_id, "client": client, "run_all": run_all, "review_ids": review_ids}


def _ideas(client, study_id):
    return {c["title"]: c for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]}


def test_scope_levels_and_ideas(ideas):
    client, study_id, rids = ideas["client"], ideas["study_id"], ideas["review_ids"]
    with psycopg.connect(TEST_URL) as conn:
        rows = conn.execute(
            "SELECT theme, in_scope, out_reason, level FROM experiences WHERE study_id=%s ORDER BY id", (study_id,)
        ).fetchall()
        notes = conn.execute("SELECT stage_notes FROM studies WHERE id=%s", (study_id,)).fetchone()[0]
    assert rows == [
        ("后备箱空间", True, None, "故事级"), ("提车等待", False, "买车提车售后", None),
        ("座椅", True, None, "线索级"), ("座椅", True, None, "线索级"), ("外观", False, "外观设计", None),
        ("油耗", True, None, "评价级"),
    ]
    assert notes["voices"]["story"] == 1 and notes["voices"]["clue"] == 2 and notes["voices"]["eval"] == 1
    assert notes["voices"]["out"] == 2 and notes["voices"]["out_reasons"] == {"买车提车售后": 1, "外观设计": 1}

    data = client.get(f"/api/studies/{study_id}/cards").json()
    assert data["pipeline"] == "ideas" and data["study"]["pipeline"] == "ideas" and data["total"] == 2
    items = {c["title"]: c for c in data["items"]}
    assert set(items) == {"饭局后叫代驾，后备箱要当场腾空", "长途开车腰背酸痛"}
    valet, fatigue = items["饭局后叫代驾，后备箱要当场腾空"], items["长途开车腰背酸痛"]
    assert valet["kind"] == "idea" and valet["scene"] == WORK and valet["evidence_level"] == "story"
    assert valet["agent_direction"] == "座舱空间服务" and valet["solutions"][0]["text"] == "饭局当天提前提醒腾出后备箱"
    assert valet["owner_count"] == 1 and valet["relation"] == "有相关"
    # 两条说长途腰酸背痛的线索合成一条，放在通用（车主都没交代具体场景）
    assert fatigue["scene"] == GENERAL and fatigue["owner_count"] == 2 and fatigue["evidence_level"] == "clue"
    assert [v["name"] for v in fatigue["vehicles"]] == ["迈巴赫S级"]
    # 场景卡那一套没跑：没有场景卡，也没调写卡
    assert all(c["kind"] == "idea" for c in data["items"]) and "write_card" not in CALLS
    # 编号顺序：工作在前，通用在后
    assert [c["title"] for c in data["items"]] == ["饭局后叫代驾，后备箱要当场腾空", "长途开车腰背酸痛"]
    assert data["topics"] == []  # 评价级只有 1 位车主，够不上话题小结
    assert rids  # 口碑都在


def test_draft_detail_and_highlights(ideas):
    client, study_id, rids = ideas["client"], ideas["study_id"], ideas["review_ids"]
    items = _ideas(client, study_id)
    valet = client.get(f"/api/cards/{items['饭局后叫代驾，后备箱要当场腾空']['no']}").json()
    assert valet["kind"] == "idea" and valet["idea"]["evidence"] == "story"
    draft = {r["key"]: r for r in valet["idea"]["draft"]}
    assert list(draft) == ["who", "when", "stuck", "cope", "pain", "expect", "after"]
    assert draft["when"] == {"key": "when", "label": "什么时候", "text": "经常喊代驾的时候", "source": "原话", "review_id": rids[0]}
    assert draft["stuck"]["text"] == "要把后备箱的东西清出来，放到后座上才行" and draft["stuck"]["source"] == "原话"
    assert draft["cope"]["text"] == "所以饭局都开别的车"
    assert draft["who"]["source"] == "推导" and draft["pain"]["text"] == "要当场挪东西"
    assert valet["idea"]["solutions"] == ["饭局当天提前提醒腾出后备箱", "车内物品分区记录"]
    assert valet["idea"]["direction"] == "座舱空间服务" and "身心关怀" in valet["idea"]["directions"]
    # v4.17：抽屉里的口碑原文走证据列表，主线车主在前，整段带高亮；长条上露的原声只有高亮部分
    ev = client.get(f"/api/cards/{valet['no']}/evidence").json()
    first = ev["items"][0]
    assert first["review_id"] == rids[0] and first["main"] is True
    sec = first["sections"][0]
    assert {(m["label"], js_slice(sec["text"], m["start"], m["end"])) for m in sec["marks"]} >= {
        ("时刻", "经常喊代驾的时候"), ("卡在哪", "要把后备箱的东西清出来，放到后座上才行"), ("怎么变通", "所以饭局都开别的车")}
    preview = items["饭局后叫代驾，后备箱要当场腾空"]["voice_preview"]
    assert preview and all(piece in sec["text"] for piece in preview[0]["pieces"])
    assert "经常喊代驾的时候" in "".join(preview[0]["pieces"])
    assert valet["fields"]["insight"].startswith("商务饭局后叫代驾") and valet["fields"]["featureLogic"] == "饭局当天提前提醒腾出后备箱"

    # 主线车主那条口碑：时刻、卡在哪、怎么变通三处高亮，UTF-16 位置切出来和原话一样
    review = client.get(f"/api/reviews/{rids[0]}", params={"card": valet["no"]}).json()
    text = review["sections"][0]["text"]
    hits = {h["key"]: js_slice(text, h["start"], h["end"]) for h in review["hits"]}
    assert hits["moment"] == "经常喊代驾的时候"
    assert hits["stuck"] == "要把后备箱的东西清出来，放到后座上才行"
    assert hits["cope"] == "所以饭局都开别的车"

    # 含 emoji 的口碑：卡在哪和体验是同一句，记一次（卡在哪优先），位置照样对
    fatigue = client.get(f"/api/cards/{items['长途开车腰背酸痛']['no']}").json()
    review = client.get(f"/api/reviews/{rids[2]}", params={"card": fatigue["no"]}).json()
    text = review["sections"][0]["text"]
    assert [(h["key"], js_slice(text, h["start"], h["end"])) for h in review["hits"]] == [("stuck", "座椅太硬，跑长途腰都快断了😣")]
    ev = client.get(f"/api/cards/{fatigue['no']}/evidence").json()
    assert ev["total"] == 2 and {n["key"] for n in ev["facets"]["nodes"]} >= {"stuck", "moment"}


def test_out_of_scope_is_nowhere_but_filtered(ideas):
    client, study_id = ideas["client"], ideas["study_id"]
    filtered = client.get(f"/api/studies/{study_id}/filtered").json()
    assert filtered["total"] == 2
    assert {g["reason"]: g["count"] for g in filtered["reasons"]} == {"买车提车售后": 1, "外观设计": 1}
    assert {it["quote"] for g in filtered["reasons"] for it in g["items"]} == {"提车等了五个星期", "外观很大气"}
    themes = {t["theme"] for t in client.get(f"/api/studies/{study_id}/themes").json()["themes"]}
    assert themes == {"后备箱空间", "座椅", "油耗"}
    exps = client.get(f"/api/studies/{study_id}/experiences").json()
    assert exps["total"] == 4 and {e["touchpoint"] for e in exps["items"]} == {"后备箱空间", "座椅", "油耗"}
    progress = client.get(f"/api/studies/{study_id}/progress").json()
    assert progress["pipeline"] == "ideas" and progress["notes"]["write_idea"]["written"] == 2


def test_export_ideas(ideas):
    from openpyxl import load_workbook

    client, study_id = ideas["client"], ideas["study_id"]
    items = _ideas(client, study_id)
    ids = ",".join(str(c["id"]) for c in items.values())
    r = client.get(f"/api/studies/{study_id}/export", params={"format": "xlsx", "cards": ids})
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content))["场景卡"]
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    header, body = rows[0], rows[1:]
    got = {row[header.index("标题")]: dict(zip(header, row)) for row in body}
    valet = got["饭局后叫代驾，后备箱要当场腾空"]
    assert valet["体验类型"] == "座舱 idea" and valet["3.0 方向"] == "座舱空间服务" and valet["证据"] == "有故事"
    assert valet["用车场景"] == WORK and valet["车型定位"] == "工作"
    assert valet["需求洞察"].startswith("商务饭局后叫代驾") and valet["功能逻辑"] == "饭局当天提前提醒腾出后备箱"
    assert valet["痛点/期望"] == "要当场挪东西\n期望：不用当场腾挪"
    assert valet["场景说明"] == "主线车主：「经常喊代驾的时候」"
    assert valet["典型原声 1"].startswith("…") or "经常喊代驾的时候" in valet["典型原声 1"]
    fatigue = got["长途开车腰背酸痛"]
    assert fatigue["其他解法"] == "2. 提醒活动、建议休息\n3. 到站后放松一段"
    data = json.loads(client.get(f"/api/studies/{study_id}/export", params={"format": "json", "cards": ids}).content)
    assert {d["_idea"]["direction"] for d in data} == {"座舱空间服务", "身心关怀"}


def test_rerun_keeps_marks_and_direction(ideas):
    client, study_id = ideas["client"], ideas["study_id"]
    items = _ideas(client, study_id)
    valet, fatigue = items["饭局后叫代驾，后备箱要当场腾空"], items["长途开车腰背酸痛"]
    assert client.post("/api/marks", json={"card_ids": [valet["id"]], **ME}).status_code == 200
    r = client.post(f"/api/cards/{fatigue['no']}/direction", json={"direction": "用车服务", "by": "小王"})
    assert r.status_code == 200 and r.json() == {"direction": "用车服务", "changed": True}
    assert client.post(f"/api/cards/{fatigue['no']}/direction", json={"direction": "外观"}).status_code == 400
    assert client.post(f"/api/cards/{valet['no']}/direction", json={"direction": "身心关怀"}).status_code == 200
    # 改回模型标的那个：不算改过
    r = client.post(f"/api/cards/{valet['no']}/direction", json={"direction": "座舱空间服务"})
    assert r.json() == {"direction": "座舱空间服务", "changed": False}

    calls = dict(CALLS)
    asyncio.run(ideas["run_all"]("theme_cell"))
    # 同样的输入命中缓存：不再调分级、合并、写 idea
    for name in ("voices", "merge", "write_idea"):
        assert CALLS.get(name) == calls.get(name), name

    after = _ideas(client, study_id)
    new_valet, new_fatigue = after["饭局后叫代驾，后备箱要当场腾空"], after["长途开车腰背酸痛"]
    assert new_valet["id"] != valet["id"]  # 体验重建、idea 重写了
    assert new_fatigue["agent_direction"] == "用车服务" and new_fatigue["direction_changed"] is True
    assert new_valet["agent_direction"] == "座舱空间服务" and new_valet["direction_changed"] is False
    marks = client.get("/api/marks/by-study", params={"studies": str(study_id)}).json()
    assert [m["card_id"] for m in marks["marks"]] == [new_valet["id"]]
