"""主题 → 域 → 场景单元（PLAN §6.4）。

1. 从各口碑最新一次抽取结果展开体验和拆招节点（含引文位置）；阶段重跑时整份重建。
2. 主题：触点按说法归一，再由"分类与去重"角色把同一功能的不同说法并成一个主题。
3. 场景单元：由"主题与场景单元"角色按每条体验自己的情境证据归入 主场景 › 子场景 › 用车阶段，
   代码校验父子关系；看不出场景的体验不归入，只计入主题统计。
   同时给每条体验一个 aspect（具体说的是哪件事），同一单元里说的不是一件事就拆成不同的卡。
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

from app.aio import gather_limited
from app.db import aconnect
from app.llm.config import Settings, param_int
from app.llm.client import LlmConfigError, LlmError
from app.llm.roles import BadOutput, Truncated, call_json
from app.scope import Scope, load_scope
from app.stages.extract import PROMPT_VERSION as EXTRACT_VERSION
from app.taxonomy import DIRECTIONS, Vocab, build_vocab, load_library

logger = logging.getLogger(__name__)

THEME_VERSION = "m4-theme-v1"
SCENE_VERSION = "m4-scene-v1"
THEME_BATCH = 150
SCENE_BATCH = 40
MAX_EXISTING_THEMES = 300

THEME_PROMPT = """\
你是汽车口碑分析员。下面是从车主口碑里抽出的"触点"（体验围绕的功能、配置或服务）和出现次数。
请把说的是同一个功能或话题的触点归成同一个主题，给每个触点标上主题名。

## 规则
1. 主题名是 2–8 个字的名词短语，以触点为核心，例如"车载冰箱""停车""座椅按摩""车机语音""后排空间"。
2. 同一功能的不同说法归为同一主题（"冰箱""车载冰箱""中岛冰箱" → "车载冰箱"）；
   不同功能不要合并（"座椅按摩"和"座椅通风"是两个主题）。
3. "已有主题"里有合适的就直接沿用，一字不改。
4. 每个触点都要给出主题，i 与输入一致。

## 输出（只输出 JSON）
{"map": [{"i": 0, "theme": "车载冰箱"}]}
"""

SCENE_PROMPT = """\
你是智能座舱场景研究员。根据每条体验自己的情境证据，把它归入场景库的场景单元（主场景 › 子场景 › 用车阶段），
再用一个短语概括它具体说的是哪件事。

## 场景库词表（原样照抄，包括其中的空格）
主场景：子场景
{scene_lines}
用车阶段：{stages}

## 规则
1. 只依据这条体验的情境（context 和"情境"引文）与体验内容判断场景，有依据才归入。
   看不出场景的（例如只说"冰箱制冷很快"），mainScene、subScene、stage 都填 null，不要猜。
2. 停车、补能、恶劣天气、非平整路面、新车交付等不分家庭 / 工作 / 个人的情形，用"通用 / 特殊场景"。
3. 子场景必须属于所选主场景；用车阶段选最贴切的一个
   （例如停车入位是"在车内 - 行驶中"，停好后开门下车是"在车内 - 准备下车"）。
4. aspect 用 2–10 个字概括这条体验具体说的是什么，例如"窄车位停不进""全景影像看得清""冷热饮随取"。
   同一主题下说同一件事的用完全相同的说法；原因不同或触点不同就用不同的说法。
5. 每条体验都要输出，i 与输入一致。

## 输出（只输出 JSON）
{{"items": [{{"i": 0, "mainScene": "家庭 - 中长途出游", "subScene": "大家庭满员出行", "stage": "在车内 - 行驶中", "aspect": "冷热饮随取"}},
            {{"i": 1, "mainScene": null, "subScene": null, "stage": null, "aspect": "制冷快"}}]}}
"""


def normalize_touchpoint(tp: str) -> str:
    return re.sub(r"[\s（）()【】\[\]·、,，。.+＋/／\-—_]", "", tp).lower()


def _clean_label(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    return text[:limit]


def scene_prompt(vocab: Vocab) -> str:
    lines = []
    for main in vocab.main_scenes:
        subs = vocab.subs_of(main)
        if subs:
            lines.append(f"- {main}：" + "、".join(subs))
    return SCENE_PROMPT.format(scene_lines="\n".join(lines), stages="、".join(vocab.stages))


# ── 1. 展开体验 ───────────────────────────────────────────────────────────────

async def _rebuild_experiences(conn, study_id: int, scope: Scope) -> int:
    await conn.execute("DELETE FROM cards WHERE study_id=%s", (study_id,))
    await conn.execute("DELETE FROM experiences WHERE study_id=%s", (study_id,))
    where, params = scope.sql()  # 只取研究时间范围内的口碑（PLAN §5.1）
    cur = await conn.execute(
        f"""
        SELECT DISTINCT ON (e.review_id) e.id, e.review_id, e.result, r.series_id
        FROM extractions e JOIN reviews r ON r.id = e.review_id
        WHERE {where} AND e.result IS NOT NULL AND e.prompt_version = %s
        ORDER BY e.review_id, e.created_at DESC
        """,
        params + [EXTRACT_VERSION],
    )
    inserted = 0
    for extraction_id, review_id, result, series_id in await cur.fetchall():
        for exp_no, exp in enumerate(result or []):
            nodes = [n for n in exp.get("nodes") or [] if isinstance(n.get("start"), int)]
            if not any(n["role"] == "体验" for n in nodes):
                continue
            cur2 = await conn.execute(
                """
                INSERT INTO experiences
                  (study_id, review_id, extraction_id, series_id, exp_no, polarity, direction,
                   touchpoint, share_signal, context)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                """,
                (
                    study_id, review_id, extraction_id, series_id, exp_no, exp["polarity"],
                    DIRECTIONS[exp["polarity"]], exp["touchpoint"], exp.get("share_signal"),
                    json.dumps(exp.get("context") or {}, ensure_ascii=False),
                ),
            )
            exp_id = (await cur2.fetchone())[0]
            async with conn.cursor() as c:
                await c.executemany(
                    """
                    INSERT INTO experience_nodes
                      (experience_id, role, text, quote, section_seq, start_pos, end_pos)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    """,
                    [(exp_id, n["role"], n["text"], n["quote"], n["section"], n["start"], n["end"]) for n in nodes],
                )
            inserted += 1
    return inserted


# ── 2. 主题 ───────────────────────────────────────────────────────────────────

def _validate_map(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("map"), list):
        raise BadOutput("输出缺少 map 数组")


async def _classify(
    settings: Settings, batch: list[tuple[str, str, int]], existing: list[str], semaphore,
) -> dict[int, str]:
    """一批触点 → {批内序号: 主题}。输出被截断就对半拆开再问，后一半能看到前一半起的主题名。"""
    payload = {
        "existing_themes": existing[:MAX_EXISTING_THEMES],
        "touchpoints": [{"i": i, "tp": shown, "n": n} for i, (_, shown, n) in enumerate(batch)],
    }
    messages = [
        {"role": "system", "content": THEME_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        data, _ = await call_json(
            settings, "classify", messages, prompt_version=THEME_VERSION,
            semaphore=semaphore, validate=_validate_map,
        )
    except Truncated:
        if len(batch) < 2:
            raise
        mid = len(batch) // 2
        left = await _classify(settings, batch[:mid], existing, semaphore)
        more = [t for t in dict.fromkeys(left.values()) if t not in existing]
        right = await _classify(settings, batch[mid:], existing + more, semaphore)
        return {**left, **{mid + i: t for i, t in right.items()}}
    mapped: dict[int, str] = {}
    for item in data["map"]:
        if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
            label = _clean_label(item.get("theme"), 16)
            if label:
                mapped[item["i"]] = label
    return mapped


async def _assign_themes(
    settings: Settings, touchpoints: list[tuple[str, str, int]], semaphore,
) -> tuple[dict[str, str], int]:
    """touchpoints：[(归一键, 显示用的说法, 次数)]，按次数降序。返回 (归一键 → 主题, 按触点原样作主题的体验数)。

    网关出错、熔断、Key 不对时整步抛出去，由任务循环重试或等待；只有模型输出本身不合规时，
    这一批才按触点原样作主题（体验照样往下走，只是主题没归并）。
    """
    themes: dict[str, str] = {}
    known: Counter[str] = Counter()
    fallback = 0
    for start in range(0, len(touchpoints), THEME_BATCH):
        batch = touchpoints[start: start + THEME_BATCH]
        existing = [t for t, _ in known.most_common(MAX_EXISTING_THEMES)]
        try:
            mapped = await _classify(settings, batch, existing, semaphore)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("主题归并的模型输出不合规，这一批按触点原样作主题：%s", exc)
            mapped = {}
        for i, (key, shown, n) in enumerate(batch):
            theme = mapped.get(i)
            if not theme:
                theme = shown
                fallback += n
            themes[key] = theme
            known[theme] += n
    return themes, fallback


# ── 3. 场景单元 ───────────────────────────────────────────────────────────────

def _scene_item(i: int, exp: dict[str, Any]) -> dict[str, Any]:
    by_role: dict[str, list[str]] = {}
    for node in exp["nodes"]:
        by_role.setdefault(node["role"], []).append(node["quote"][:80])
    item: dict[str, Any] = {
        "i": i, "theme": exp["theme"], "polarity": exp["polarity"], "touchpoint": exp["touchpoint"],
        "context": exp["context"] or {}, "体验": by_role.get("体验", [])[:2],
    }
    for role in ("情境", "原因", "影响", "应对"):
        if by_role.get(role):
            item[role] = by_role[role][:3]
    return item


def _validate_items(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BadOutput("输出缺少 items 数组")


async def _assign_scenes(
    settings: Settings, vocab: Vocab, exps: list[dict[str, Any]], semaphore,
) -> tuple[dict[int, tuple[tuple[str, str, str] | None, str]], int]:
    """返回 (体验 id → (场景单元或 None, aspect), 因模型输出不合规没判定的体验数)。

    网关出错、熔断、Key 不对时整步抛出去由任务循环重试（已判定的批次在缓存里，不会重复调用），
    不能把这一批悄悄当成"看不出场景"；输出被截断就对半拆开再问。
    """
    system = scene_prompt(vocab)
    batches = [exps[i: i + SCENE_BATCH] for i in range(0, len(exps), SCENE_BATCH)]
    skipped = 0

    async def ask(batch: list[dict[str, Any]]) -> dict[int, tuple[tuple[str, str, str] | None, str]]:
        payload = {"items": [_scene_item(i, e) for i, e in enumerate(batch)]}
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            data, _ = await call_json(
                settings, "theme_cell", messages, prompt_version=SCENE_VERSION,
                semaphore=semaphore, validate=_validate_items,
            )
        except Truncated:
            if len(batch) < 2:
                raise
            mid = len(batch) // 2
            return {**await ask(batch[:mid]), **await ask(batch[mid:])}
        out: dict[int, tuple[tuple[str, str, str] | None, str]] = {}
        for item in data["items"]:
            if not isinstance(item, dict) or not isinstance(item.get("i"), int) or not 0 <= item["i"] < len(batch):
                continue
            exp = batch[item["i"]]
            scene = None
            if item.get("mainScene"):
                scene = vocab.fix_scene(item.get("mainScene"), item.get("subScene"), item.get("stage"))
            out[exp["id"]] = (scene, _clean_label(item.get("aspect"), 16))
        return out

    async def run(batch: list[dict[str, Any]]) -> dict[int, tuple[tuple[str, str, str] | None, str]]:
        nonlocal skipped
        try:
            return await ask(batch)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("场景单元判定的模型输出不合规，这一批 %d 条暂不归入场景：%s", len(batch), exc)
            skipped += len(batch)
            return {}

    results: dict[int, tuple[tuple[str, str, str] | None, str]] = {}
    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    for part in await gather_limited((run(b) for b in batches), limit):
        results.update(part)
    return results, skipped


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def run_theme_cell(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        scope = await load_scope(conn, study_id)
        if scope is None:
            raise ValueError(f"研究 {study_id} 不存在")
        async with conn.transaction():
            inserted = await _rebuild_experiences(conn, study_id, scope)
        library, _ = await load_library(conn)
        vocab = build_vocab(library)

        cur = await conn.execute(
            "SELECT id, polarity, touchpoint, context FROM experiences WHERE study_id=%s ORDER BY id",
            (study_id,),
        )
        exps = [
            {"id": r[0], "polarity": r[1], "touchpoint": r[2], "context": r[3], "nodes": []}
            for r in await cur.fetchall()
        ]
        by_id = {e["id"]: e for e in exps}
        cur = await conn.execute(
            """
            SELECT n.experience_id, n.role, n.quote FROM experience_nodes n
            JOIN experiences e ON e.id = n.experience_id WHERE e.study_id=%s ORDER BY n.id
            """,
            (study_id,),
        )
        for exp_id, role, quote in await cur.fetchall():
            by_id[exp_id]["nodes"].append({"role": role, "quote": quote})

    # 主题
    counts: Counter[str] = Counter()
    shown: dict[str, str] = {}
    for exp in exps:
        key = normalize_touchpoint(exp["touchpoint"]) or exp["touchpoint"]
        exp["tp_key"] = key
        counts[key] += 1
        shown.setdefault(key, exp["touchpoint"])
    ordered = [(k, shown[k], n) for k, n in counts.most_common()]
    themes, theme_fallback = await _assign_themes(settings, ordered, semaphore)
    for exp in exps:
        exp["theme"] = themes.get(exp["tp_key"], exp["touchpoint"])

    # 场景单元：按主题排序后分批，让同一主题的体验尽量在同一批里，aspect 说法更一致
    exps.sort(key=lambda e: (e["theme"], e["id"]))
    scenes, scene_skipped = await _assign_scenes(settings, vocab, exps, semaphore)

    with_scene = 0
    async with await aconnect() as conn:
        async with conn.transaction():
            async with conn.cursor() as c:
                rows = []
                for exp in exps:
                    scene, aspect = scenes.get(exp["id"], (None, ""))
                    if scene:
                        with_scene += 1
                    rows.append((
                        exp["theme"], scene[0] if scene else None, scene[1] if scene else None,
                        scene[2] if scene else None, aspect or None, exp["id"],
                    ))
                await c.executemany(
                    "UPDATE experiences SET theme=%s, main_scene=%s, sub_scene=%s, stage=%s, aspect=%s WHERE id=%s",
                    rows,
                )
            notes = {
                "experiences": inserted,
                "themes": len(set(themes.values())),
                "with_scene": with_scene,
                "no_scene": inserted - with_scene,
                # 模型输出不合规、没能判定的体验（不是"看不出场景"），界面上单独提示
                "theme_fallback": theme_fallback,
                "scene_skipped": scene_skipped,
            }
            await conn.execute(
                "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('theme_cell', %s::jsonb) WHERE id=%s",
                (json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 主题与场景单元完成：%s", study_id, notes)
    return notes
