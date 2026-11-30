"""要点归并与主题大类（PLAN §6.4 第 2 条、§7.8，v4.8）。

上一阶段给每条体验写了一个"说法"（aspect，具体说的是哪件事），但写得很碎：
ES8 换电服务 1,529 条带场景的体验有 1,289 种说法，按字面相似度合并不起来（"颜值高"和"车身大气"一个字都不重合）。
这一步由"分类与去重"角色在每个主题内按意思把说法归并成要点，出卡以要点为单位（cards.py）。

1. 主题大类：把主题归入固定的几个大类，主题总览按大类筛选。
2. 要点：主题内的说法按出现次数降序分批送给模型，后面的批次能看到前面已经起好的要点名，保证同一主题用词一致。
   不同主题并行。车主数够不上出卡门槛的主题不会出卡，不调模型，要点就用说法本身。
3. 定要点表：分批归并后，批与批之间仍常有同义要点（ES8 外观："外观大气""外观霸气""外观好看"），
   也有好评差评起了不同名字的（"家附近换电站覆盖""换电站覆盖不足"），每个说法只出现一次的小主题更是一条一个要点
   （ES8 近 3 年：女王副驾 20 条体验 18 个要点，一个都够不上门槛）。只告诉模型"尽量不超过 N 个"不管用，所以分两步：
   - 定表：把第一轮的要点连同正负体验数交给模型，列出这个主题的最终要点表，最多 target_points 个（按体验数算，5–30）；
   - 归类：第一轮的每个要点归到表里意思相同的那一项（分批），表里没有的保留原名（多是零星说法，够不上门槛）。
4. 网关出错、熔断、Key 不对时整步抛出，由任务循环重试（已归并的批次在缓存里）；
   输出被截断就对半拆开再问；只有输出本身不合规时，这一批按说法原样作要点，研究页单独显示条数。
"""

from __future__ import annotations

import json
import logging
import math
from collections import Counter, defaultdict
from typing import Any

from app.aio import gather_limited
from app.db import aconnect
from app.llm.client import LlmConfigError, LlmError
from app.llm.config import Settings, param_int
from app.llm.roles import BadOutput, Truncated, call_json
from app.stages.cards import owner_threshold

logger = logging.getLogger(__name__)

POINT_VERSION = "m5-point-v2"
CODEBOOK_VERSION = "m5-codebook-v1"
ASSIGN_VERSION = "m5-assign-v1"
CATEGORY_VERSION = "m5-category-v1"
POINT_BATCH = 120
CATEGORY_BATCH = 150
MAX_EXISTING_POINTS = 80
CONSOLIDATE_BATCH = 150  # 定表时看体验数最多的这么多个要点；归类时每批这么多个
MIN_TARGET_POINTS, MAX_TARGET_POINTS = 5, 30

CATEGORIES = ("智能交互", "座舱舒适", "空间布局", "驾驶辅助与安全", "驾驶与底盘", "续航补能", "外观内饰", "服务与成本")
OTHER_CATEGORY = "其他"

CATEGORY_PROMPT = """\
你是汽车口碑分析员，负责给主题分大类。下面是车主口碑里的主题（体验围绕的功能或话题），每个附几个车主的说法。
请给每个主题选一个大类。

## 大类
- 智能交互：车机系统、屏幕、语音助手、导航、手机互联、App、OTA、远程控制
- 座舱舒适：座椅舒适与功能、空调、隔音、氛围灯、音响、车载冰箱、香氛等乘坐舒适和座舱配置
- 空间布局：乘坐空间、储物、后备箱、座椅布局与灵活性、上下车
- 驾驶辅助与安全：辅助驾驶、泊车辅助、影像、主动和被动安全
- 驾驶与底盘：动力、加速、操控、悬挂、刹车、底盘、驾驶模式、通过性
- 续航补能：续航、电耗或油耗、充电、换电
- 外观内饰：外观造型、颜色、车灯造型、内饰设计、做工用料
- 服务与成本：价格、性价比、销售、交付、售后、保养、权益、用车成本、品牌与社群
- 其他：以上都不合适时

## 规则
每个主题都要给出大类，原样照抄上面的大类名，i 与输入一致。

## 输出（只输出 JSON）
{"map": [{"i": 0, "category": "智能交互"}]}
"""

POINT_PROMPT = """\
你是汽车口碑分析员，负责归并要点。下面是同一个主题下，车主体验的"说法"（每条体验具体说的是哪件事）和出现次数。
请按意思把说的是同一件事的说法归成同一个"要点"，给每个说法标上要点名。

## 规则
1. 要点是车主具体评价的那件事：一个功能、一个属性或一个原因。
   例如主题"换电服务"下可以有"免费换电权益""换电速度""换电站覆盖""换电排队""电池衰减顾虑"。
2. 按意思归并，不看字面：
   - "终身免费换电零花费""免费换电省钱""每月六次免费换电" → "免费换电权益"；
   - "颜值高""车身大气""前脸霸气"说的都是外观整体给人的观感，可以归成同一个要点。
3. 要点名不带好坏：用"换电站覆盖"，不用"换电站少"或"换电站多"，让同一件事的好评和差评归到同一个要点。
4. 说的不是一件事就分开：对象不同或原因不同（"开机速度"和"语音识别"、"座椅包裹性"和"座椅通风"）是不同的要点。
5. 粒度：一个要点要具体到能写成一个用户故事；不要用"整体满意""体验好"这种笼统的要点收容一切。
   整个主题的要点总数尽量不超过 target_points 个。只出现一两次的说法，意思和已有要点相近就并入它
   （"起步迅猛""百公里加速快""超车推背感强"都并入"加速表现"）；只有确实是另一件事才单独成要点。
6. existing_points 是这个主题前面已经起好的要点，意思相同就直接沿用，一字不改。
7. 要点名 2–10 个字。每个说法都要给出要点，i 与输入一致。

## 输出（只输出 JSON）
{"map": [{"i": 0, "point": "免费换电权益"}]}
"""


CODEBOOK_PROMPT = """\
你是汽车口碑分析员，负责整理一个主题的要点表。下面是同一个主题下初步归并出的要点，附正向、负向体验数和几个原始说法。
它们是分批归并的，有很多意思相同、只是说法不同的要点。请整理出这个主题的最终要点表。

## 规则
1. 要点表最多 target_points 个，按体验数从多到少排；体验数多的要点一定要在表里有对应项。
2. 意思相同的合成一项："外观大气""外观霸气""外观好看" → "整体造型观感"；"起步加速""百公里加速""超车加速" → "加速表现"；
   "零重力模式""一键躺倒""一键放平" → "一键躺平"。
3. 要点名不带好坏、多少、快慢、高低：用"换电站覆盖""换电速度""座椅软硬度"，不用"不足""快""偏硬"，
   让同一件事的好评和差评落在同一项。
4. 说的不是一件事就分开：对象不同或原因不同（"前脸辨识度"和"车漆颜色"、"冬季续航衰减"和"实际续航与标称差距"）。
5. 每一项要具体到能写成一个用户故事；不要列"整体满意""体验好""其他"这种笼统的项。
6. 要点名 2–10 个字。

## 输出（只输出 JSON）
{"points": ["换电站覆盖", "换电速度"]}
"""

ASSIGN_PROMPT = """\
你是汽车口碑分析员。下面是一个主题的最终要点表（final_points），以及这个主题下初步归并出的要点（附几个原始说法）。
请把每个初步要点归到最终要点表里意思相同的那一项。

## 规则
1. 只能填 final_points 里的名字，原样照抄。
2. 意思相同或是它的细分说法就归进去（"百公里加速"归"加速表现"，"换电站少"归"换电站覆盖"）；好评和差评归同一项。
3. 表里确实没有说同一件事的项，填 null。

## 输出（只输出 JSON）
{"map": [{"i": 0, "point": "换电站覆盖"}, {"i": 1, "point": null}]}
"""


def _clean(value: Any, limit: int) -> str:
    return "".join(str(value or "").split())[:limit]


def _validate_map(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("map"), list):
        raise BadOutput("输出缺少 map 数组")


# ── 1. 主题大类 ──────────────────────────────────────────────────────────────

async def _categorize(
    settings: Settings, themes: list[tuple[str, list[str]]], semaphore,
) -> tuple[dict[str, str], int]:
    """[(主题, 几个说法)] → ({主题: 大类}, 没能归类的主题数)。"""
    out: dict[str, str] = {}
    failed = 0

    async def ask(batch: list[tuple[str, list[str]]]) -> dict[int, str]:
        payload = {"themes": [{"i": i, "theme": t, "examples": ex[:4]} for i, (t, ex) in enumerate(batch)]}
        messages = [
            {"role": "system", "content": CATEGORY_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            data, _ = await call_json(
                settings, "classify", messages, prompt_version=CATEGORY_VERSION,
                semaphore=semaphore, validate=_validate_map,
            )
        except Truncated:
            if len(batch) < 2:
                raise
            mid = len(batch) // 2
            left, right = await ask(batch[:mid]), await ask(batch[mid:])
            return {**left, **{mid + i: c for i, c in right.items()}}
        mapped: dict[int, str] = {}
        for item in data["map"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
                cat = _clean(item.get("category"), 10)
                mapped[item["i"]] = cat if cat in CATEGORIES else OTHER_CATEGORY
        return mapped

    for start in range(0, len(themes), CATEGORY_BATCH):
        batch = themes[start: start + CATEGORY_BATCH]
        try:
            mapped = await ask(batch)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("主题大类的模型输出不合规，这一批归入「其他」：%s", exc)
            mapped = {}
        for i, (theme, _) in enumerate(batch):
            if i not in mapped:
                failed += 1
            out[theme] = mapped.get(i, OTHER_CATEGORY)
    return out, failed


# ── 2. 要点 ──────────────────────────────────────────────────────────────────

def target_points(experiences: int) -> int:
    """一个主题大约该有几个要点：体验数开方的 1.5 倍，限在 5–30。"""
    return max(MIN_TARGET_POINTS, min(MAX_TARGET_POINTS, math.ceil(1.5 * math.sqrt(experiences))))


async def _merge_batch(
    settings: Settings, theme: str, batch: list[tuple[str, int]], existing: list[str], semaphore,
    target: int = MAX_TARGET_POINTS,
) -> dict[int, str]:
    """一批说法 → {批内序号: 要点}。输出被截断就对半拆开，后一半能看到前一半起的要点名。"""
    payload = {
        "theme": theme,
        "target_points": target,
        "existing_points": existing[:MAX_EXISTING_POINTS],
        "aspects": [{"i": i, "a": a, "n": n} for i, (a, n) in enumerate(batch)],
    }
    messages = [
        {"role": "system", "content": POINT_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    try:
        data, _ = await call_json(
            settings, "classify", messages, prompt_version=POINT_VERSION,
            semaphore=semaphore, validate=_validate_map,
        )
    except Truncated:
        if len(batch) < 2:
            raise
        mid = len(batch) // 2
        left = await _merge_batch(settings, theme, batch[:mid], existing, semaphore, target)
        more = [p for p in dict.fromkeys(left.values()) if p not in existing]
        right = await _merge_batch(settings, theme, batch[mid:], existing + more, semaphore, target)
        return {**left, **{mid + i: p for i, p in right.items()}}
    mapped: dict[int, str] = {}
    for item in data["map"]:
        if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
            label = _clean(item.get("point"), 16)
            if label:
                mapped[item["i"]] = label
    return mapped


async def _merge_theme(
    settings: Settings, theme: str, aspects: list[tuple[str, int]], semaphore,
) -> tuple[dict[str, str], int]:
    """一个主题的 [(说法, 次数)]（按次数降序）→ ({说法: 要点}, 按说法原样作要点的体验数)。"""
    points: dict[str, str] = {}
    known: Counter[str] = Counter()
    fallback = 0
    target = target_points(sum(n for _, n in aspects))
    for start in range(0, len(aspects), POINT_BATCH):
        batch = aspects[start: start + POINT_BATCH]
        existing = [p for p, _ in known.most_common(MAX_EXISTING_POINTS)]
        try:
            mapped = await _merge_batch(settings, theme, batch, existing, semaphore, target)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("主题「%s」要点归并的模型输出不合规，这一批按说法原样作要点：%s", theme, exc)
            mapped = {}
        for i, (aspect, n) in enumerate(batch):
            point = mapped.get(i)
            if not point:
                point = aspect
                fallback += n
            points[aspect] = point
            known[point] += n
    return points, fallback


def _validate_codebook(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("points"), list):
        raise BadOutput("输出缺少 points 数组")


async def _consolidate(
    settings: Settings, theme: str, points: list[tuple[str, int, int, list[str]]], semaphore,
) -> tuple[dict[str, str], bool]:
    """一个主题第一轮的 [(要点, 正向体验数, 负向体验数, 几个原始说法)]（按体验数降序）→ ({要点: 最终要点}, 是否成功)。

    先定要点表，再把第一轮的每个要点归到表里（分批）。模型输出不合规时那一步照旧（第一轮的结果仍然可用），
    返回 False 让研究页计数。
    """
    target = target_points(sum(pos + neg for _, pos, neg, _ in points))
    head = points[:CONSOLIDATE_BATCH]
    payload = {
        "theme": theme, "target_points": target,
        "points": [{"p": p, "pos": pos, "neg": neg, "ex": ex[:2]} for p, pos, neg, ex in head],
    }
    try:
        data, _ = await call_json(
            settings, "classify",
            [{"role": "system", "content": CODEBOOK_PROMPT},
             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            prompt_version=CODEBOOK_VERSION, semaphore=semaphore, validate=_validate_codebook,
        )
    except LlmConfigError:
        raise
    except (BadOutput, Truncated, LlmError) as exc:
        logger.warning("主题「%s」定要点表的模型输出不合规，沿用第一轮的要点：%s", theme, exc)
        return {}, False
    codebook = list(dict.fromkeys(_clean(p, 16) for p in data["points"] if _clean(p, 16)))[:target]
    if not codebook:
        return {}, False

    mapping: dict[str, str] = {}
    ok = True
    for start in range(0, len(points), CONSOLIDATE_BATCH):
        batch = points[start: start + CONSOLIDATE_BATCH]
        payload = {
            "theme": theme, "final_points": codebook,
            "points": [{"i": i, "p": p, "ex": ex[:2]} for i, (p, _, _, ex) in enumerate(batch)],
        }
        try:
            data, _ = await call_json(
                settings, "classify",
                [{"role": "system", "content": ASSIGN_PROMPT},
                 {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                prompt_version=ASSIGN_VERSION, semaphore=semaphore, validate=_validate_map,
            )
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("主题「%s」要点归类的模型输出不合规，这一批沿用第一轮的要点：%s", theme, exc)
            ok = False
            continue
        for item in data["map"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
                label = _clean(item.get("point"), 16)
                if label in codebook:
                    mapping[batch[item["i"]][0]] = label
    return mapping, ok


def aspect_key(aspect: str | None, touchpoint: str) -> str:
    """体验的说法；写说法时没给出的（模型输出不合规的那几批）用触点代替。"""
    return _clean(aspect, 16) or _clean(touchpoint, 16) or "未概括"


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def run_points(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            """
            SELECT e.id, e.theme, e.aspect, e.touchpoint, e.direction,
                   coalesce(r.author_id, r.username, 'review:' || r.id)
            FROM experiences e JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme IS NOT NULL AND e.in_scope IS NOT FALSE  -- 范围外的不归要点（v4.15）
            ORDER BY e.id
            """,
            (study_id,),
        )
        rows = await cur.fetchall()

    total_owners = len({r[5] for r in rows})
    threshold = owner_threshold(total_owners, settings.params)

    by_theme: dict[str, list[tuple[int, str]]] = defaultdict(list)
    owners_by_dir: dict[tuple[str, str], set[str]] = defaultdict(set)
    aspect_dirs: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for exp_id, theme, aspect, touchpoint, direction, owner in rows:
        key = aspect_key(aspect, touchpoint)
        by_theme[theme].append((exp_id, key))
        owners_by_dir[(theme, direction)].add(owner)
        aspect_dirs[(theme, key)][direction] += 1

    aspect_counts = {t: Counter(a for _, a in items) for t, items in by_theme.items()}
    # 两个方向都够不上门槛的主题不会出卡：不调模型，要点就用说法本身（主题总览里照样列出）
    mergeable = [
        t for t in by_theme
        if max(len(owners_by_dir.get((t, d), ())) for d in ("正向", "负向")) >= threshold
    ]

    # 主题大类：按体验数降序，每个主题附最常见的几个说法
    ordered = sorted(by_theme, key=lambda t: (-len(by_theme[t]), t))
    categories, category_failed = await _categorize(
        settings, [(t, [a for a, _ in aspect_counts[t].most_common(4)]) for t in ordered], semaphore,
    )

    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    results = await gather_limited(
        (_merge_theme(settings, t, aspect_counts[t].most_common(), semaphore) for t in mergeable), limit,
    )
    merged = dict(zip(mergeable, results))
    fallback = sum(f for _, f in merged.values())

    # 二次合并：每个主题第一轮的要点整体再看一遍
    def first_round(theme: str) -> list[tuple[str, int, int, list[str]]]:
        pos: Counter[str] = Counter()
        neg: Counter[str] = Counter()
        examples: dict[str, list[str]] = defaultdict(list)
        for aspect, n in aspect_counts[theme].most_common():
            point = merged[theme][0].get(aspect, aspect)
            pos[point] += aspect_dirs[(theme, aspect)]["正向"]
            neg[point] += aspect_dirs[(theme, aspect)]["负向"]
            if aspect != point and len(examples[point]) < 2:
                examples[point].append(aspect)
        order = sorted(pos.keys() | neg.keys(), key=lambda p: (-(pos[p] + neg[p]), p))
        return [(p, pos[p], neg[p], examples[p]) for p in order]

    rounds = {t: first_round(t) for t in mergeable}
    to_consolidate = [t for t in mergeable if len(rounds[t]) > 1]
    finals = await gather_limited(
        (_consolidate(settings, t, rounds[t], semaphore) for t in to_consolidate), limit,
    )
    consolidated = dict(zip(to_consolidate, finals))
    consolidate_fallback = sum(1 for _, ok in finals if not ok)
    for theme, (final, _) in consolidated.items():
        mapping = merged[theme][0]
        for aspect, point in mapping.items():
            mapping[aspect] = final.get(point, point)

    ids: list[int] = []
    points: list[str] = []
    distinct: set[tuple[str, str]] = set()
    for theme, items in by_theme.items():
        mapping = merged[theme][0] if theme in merged else {}
        for exp_id, aspect in items:
            point = mapping.get(aspect, aspect)
            ids.append(exp_id)
            points.append(point)
            distinct.add((theme, point))

    async with await aconnect() as conn:
        async with conn.transaction():
            await conn.execute(
                "UPDATE experiences e SET point = v.point "
                "FROM (SELECT unnest(%s::bigint[]) AS id, unnest(%s::text[]) AS point) v WHERE e.id = v.id",
                (ids, points),
            )
            await conn.execute("DELETE FROM study_themes WHERE study_id=%s", (study_id,))
            async with conn.cursor() as c:
                await c.executemany(
                    "INSERT INTO study_themes (study_id, theme, category) VALUES (%s,%s,%s)",
                    [(study_id, t, categories.get(t, OTHER_CATEGORY)) for t in by_theme],
                )
            notes = {
                "themes": len(by_theme),
                "merged_themes": len(mergeable),
                "aspects": sum(len(c) for c in aspect_counts.values()),
                "points": len(distinct),
                "threshold": threshold,
                "owners": total_owners,
                # 模型输出不合规、按说法原样作要点的体验数；没能归类、算作"其他"的主题数
                "point_fallback": fallback,
                "consolidate_fallback": consolidate_fallback,
                "category_fallback": category_failed,
            }
            await conn.execute(
                "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('points', %s::jsonb) WHERE id=%s",
                (json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 要点归并完成：%s", study_id, notes)
    return notes

