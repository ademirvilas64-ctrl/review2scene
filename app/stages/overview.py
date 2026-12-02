"""研究概述（PLAN §6.12 v4.17）：一段话，让产品经理在看 idea 之前先知道这款车的车主是谁、怎么用、在什么情景下用、最痛的几件事。

- 材料由平台算好给模型：各车型的口碑篇数和购车用途、车主最多的 idea（标题、需求、车主数、各车型车主数和占本车型口碑的比例）、
  交代了具体用车场景的 idea。车型之间按占本车型口碑的比例比，不按人数比（口碑多的车型人数自然多）。
- 模型只写一段话（"写卡"角色）；程序核对字数、没有数字、没有引号里的原话、没有平台术语。核不过重写一次，再不过不显示。
- 结果存进 studies.stage_notes.overview；失败不影响研究出结果（概述只是引子）。
- 补写已有研究：python -m app.stages.overview 11 12
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from app.db import aconnect
from app.llm.client import BreakerOpen, LlmConfigError, LlmError
from app.llm.config import Settings
from app.llm.roles import BadOutput, RoleNotConfigured, Truncated, call_json
from app.scenes import group_scene
from app.scope import load_scope
from app.taxonomy import GENERAL_MAIN_SCENE

logger = logging.getLogger(__name__)

OVERVIEW_VERSION = "v417-overview-v1"
MIN_CHARS, MAX_CHARS = 130, 240  # 写法要求 150–200 字，核对时留一点余地
TOP_IDEAS = 40
MIN_REVIEWS_TO_COMPARE = 30  # 口碑太少的车型不参加车型之间的比较
TOP_PURPOSES = 6
JARGON = ("故事级", "线索级", "评价级", "范围外", "要点", "拆招", "主线车主")
QUOTE_MARKS = "「」『』“”\"'‘’"
DIGITS = re.compile(r"[0-9０-９%％]")

OVERVIEW_PROMPT = """\
你在给汽车座舱产品经理写一段「研究概述」。他接下来要看这项研究整理出的几十条车主需求（idea），
这段话让他先对这款车有个整体判断：车主是谁、怎么用这辆车、在什么情景下用、用下来最痛的是哪几件事。

材料是平台从车主口碑里整理好的：各车型的口碑篇数和车主勾选的购车用途；车主最多的若干条需求
（标题、需求描述、说过的车主数、各车型的车主数、占本车型口碑的比例、用车场景）。

写法：
1. 只写一段话，150–200 个汉字，四五句。
2. 先说谁在开、怎么用、在什么情景下用（从购车用途和带具体用车场景的需求里看）；
   再说痛点：按说的人多少排，前两三件说具体（哪里难受、什么时候难受），次要的几件用一句带过。
3. 几款车一起研究时：开头一句说口碑主要来自哪款车；车型之间用法或痛点明显不同的，用一句说出来。
   比较车型时看「占本车型口碑的比例」，不看人数（口碑多的车型人数自然多）。口碑很少的车型不单独下结论。
   只研究一款车时不提车型对比。
4. 用车主的说法、口语化的短句，读起来顺；把意思相近的需求合起来说，不要逐条罗列。
5. 不写：任何数字（包括百分比和"几位车主"）；引号和车主原话；这些词：故事级、线索级、评价级、范围外、要点、拆招、主线车主；
   解决方案或建议；座舱以外的事（价格、保养售后、外观设计、品质故障）。
6. 只写材料里有的事，不编。

输出 JSON：{"overview": "这一段话"}"""


def check_overview(text: str) -> list[str]:
    """不合规的地方；空列表表示通过。"""
    problems = []
    n = len(re.sub(r"\s", "", text))
    if not MIN_CHARS <= n <= MAX_CHARS:
        problems.append(f"字数 {n}，要在 150–200 之间")
    if DIGITS.search(text):
        problems.append("出现了数字或百分号，不要写任何数字")
    if any(ch in text for ch in QUOTE_MARKS):
        problems.append("出现了引号，不要引用车主原话")
    used = [w for w in JARGON if w in text]
    if used:
        problems.append("出现了平台术语：" + "、".join(used))
    if "\n" in text.strip():
        problems.append("只写一段话，不要分段")
    return problems


def _validate(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("overview"), str) or not data["overview"].strip():
        raise BadOutput("缺少 overview")


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "—"


async def build_material(conn, study_id: int) -> dict[str, Any] | None:
    scope = await load_scope(conn, study_id)
    if scope is None:
        return None
    where, params = scope.sql()
    cur = await conn.execute(
        f"SELECT s.name, count(*) FROM reviews r JOIN series s ON s.id = r.series_id WHERE {where} GROUP BY 1 ORDER BY 2 DESC",
        params,
    )
    reviews = dict(await cur.fetchall())
    cur = await conn.execute(
        f"SELECT s.name, p FROM reviews r JOIN series s ON s.id = r.series_id, "
        f"jsonb_array_elements_text(coalesce(r.purposes, '[]'::jsonb)) p WHERE {where}",
        params,
    )
    purposes: dict[str, Counter] = defaultdict(Counter)
    for name, purpose in await cur.fetchall():
        purposes[name][purpose] += 1

    cur = await conn.execute(
        "SELECT id, title, need, owner_count, main_scene FROM cards WHERE study_id=%s AND kind='idea' "
        "ORDER BY owner_count DESC, short_no",
        (study_id,),
    )
    ideas = await cur.fetchall()
    if not ideas:
        return None
    cur = await conn.execute(
        """
        SELECT ce.card_id, s.name, count(DISTINCT coalesce(r.author_id, r.username, 'review:' || r.id))
        FROM card_evidence ce JOIN cards c ON c.id = ce.card_id
        JOIN reviews r ON r.id = ce.review_id JOIN series s ON s.id = r.series_id
        WHERE c.study_id = %s AND c.kind = 'idea' AND ce.kind = 'support'
        GROUP BY 1, 2
        """,
        (study_id,),
    )
    by_vehicle: dict[int, dict[str, int]] = defaultdict(dict)
    for card_id, name, owners in await cur.fetchall():
        by_vehicle[card_id][name] = owners

    multi = len(reviews) > 1
    comparable = {v for v, n in reviews.items() if n >= MIN_REVIEWS_TO_COMPARE}

    def idea_row(card_id: int, title: str, need: str | None, owners: int, scene: str | None) -> dict[str, Any]:
        row: dict[str, Any] = {"标题": title, "需求": need or "", "车主数": owners, "用车场景": group_scene(scene)}
        if multi:
            row["各车型车主数"] = by_vehicle.get(card_id, {})
            row["占本车型口碑的比例"] = {
                v: _pct(n, reviews[v]) for v, n in by_vehicle.get(card_id, {}).items() if v in comparable
            }
        return row

    top = [idea_row(*r) for r in ideas[:TOP_IDEAS]]
    specific = [idea_row(*r) for r in ideas[TOP_IDEAS:] if group_scene(r[4]) != GENERAL_MAIN_SCENE]
    return {
        "研究的车型": [
            {"车型": v, "口碑篇数": n, "口碑较少，不单独下结论": n < MIN_REVIEWS_TO_COMPARE,
             "车主勾选的购车用途": dict(purposes[v].most_common(TOP_PURPOSES))}
            for v, n in reviews.items()
        ],
        "车主最多的需求": top,
        "其余交代了具体用车场景的需求": specific,
    }


async def write_overview(settings: Settings, material: dict[str, Any], semaphore=None) -> tuple[str | None, str | None]:
    """(概述, 没写成的原因)。"""
    messages = [{"role": "system", "content": OVERVIEW_PROMPT},
                {"role": "user", "content": json.dumps(material, ensure_ascii=False)}]
    try:
        data, _ = await call_json(settings, "write_card", messages, prompt_version=OVERVIEW_VERSION,
                                  semaphore=semaphore, validate=_validate)
        text = data["overview"].strip()
        problems = check_overview(text)
        if problems:
            fix = messages + [
                {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
                {"role": "user", "content": "请修正以下问题后重新输出完整 JSON：\n- " + "\n- ".join(problems)},
            ]
            data, _ = await call_json(settings, "write_card", fix, prompt_version=OVERVIEW_VERSION,
                                      semaphore=semaphore, validate=_validate, use_cache=False)
            text = data["overview"].strip()
            problems = check_overview(text)
        if problems:
            return None, "；".join(problems)
        return text, None
    except (LlmConfigError, RoleNotConfigured, BreakerOpen):
        raise
    except (BadOutput, Truncated, LlmError) as exc:
        return None, f"模型输出不合规：{exc}"[:200]


async def run_overview(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        material = await build_material(conn, study_id)
    if material is None:
        note: dict[str, Any] = {"text": None, "failed": "这个研究没有 idea，不写概述", "version": OVERVIEW_VERSION}
    else:
        text, failed = await write_overview(settings, material, semaphore)
        note = {"text": text, "failed": failed, "version": OVERVIEW_VERSION,
                "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    async with await aconnect() as conn:
        await conn.execute(
            "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('overview', %s::jsonb) WHERE id=%s",
            (json.dumps(note, ensure_ascii=False), study_id),
        )
    logger.info("研究 %d 写研究概述：%s", study_id, "完成" if note.get("text") else note.get("failed"))
    return note


async def _backfill(study_ids: list[int]) -> int:
    from app.llm.config import load as load_settings

    settings = await load_settings()
    code = 0
    for sid in study_ids:
        note = await run_overview(sid, settings)
        if note.get("text"):
            print(f"研究 {sid}：\n{note['text']}\n")
        else:
            print(f"研究 {sid} 没写成：{note.get('failed')}\n")
            code = 1
    return code


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(asyncio.run(_backfill([int(x) for x in sys.argv[1:]])))
