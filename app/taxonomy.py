"""受控词表与场景库快照（PLAN §6.4、§6.7、附录 A）。

词表来源（取值都是原始字符串，含不规则空格，如"远离车-  未出发""00.  待孵化"，照抄不修正）：
1. 飞书标签底表（app/vocab/feishu_tags.json，由 app/tags_import.py 从 Excel 导出生成）：各标签的全部取值、产品清单。
2. 子场景归属哪个主场景：SUB_GROUPS，抄自场景库网页 SUB_ORDER 的分组；飞书新增的"非平整路面"归"通用 / 特殊场景"。
3. 场景库 stories.json 里实际出现过的"主场景 + 子场景"组合，同步时补进父子关系
   （例如"小月龄宝宝出门"在场景库里也用在"家庭 - 家人日常接送"下）。

场景库同步：先取 raw.githubusercontent.com 上的 stories.json；取不到时（办公网有时连不上）
从场景库网页（GitHub Pages）里读内嵌的 STORIES 数组。结果存进 library_snapshots，取不到时用最近一次快照。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

STORIES_URL = "https://raw.githubusercontent.com/modelbest-supermate/cabin-scenario-library/main/stories.json"
PAGES_URL = "https://modelbest-supermate.github.io/cabin-scenario-library/"
TAGS_FILE = Path(__file__).parent / "vocab" / "feishu_tags.json"

# 场景库 stories.json 的 26 个字段，顺序即场景库里的顺序
FIELD_NAMES = [
    "id", "row", "market", "positioning", "mainScene", "subScene",
    "mainRole", "mainSeat", "otherRoles", "otherSeats", "stage",
    "story", "pain", "source", "insight", "valueTheme", "userValue",
    "type", "productSubcategory", "productFamily", "featureLogic",
    "productType", "computePlatform", "title", "storyboard", "oldTag",
]

GENERAL_MAIN_SCENE = "通用 / 特殊场景"
GENERAL_POSITIONING = "个人,家庭,工作"  # 场景库里"通用"卡的定位写法
INCUBATING_FAMILY = "00.  待孵化"
PRODUCT_CATEGORY = "产品（已孵化标品）"
DIRECTIONS = {"好评": "正向", "值得分享": "正向", "不满": "负向", "不及预期": "负向"}

SUB_GROUPS: dict[str, list[str]] = {
    "家庭 - 中长途出游": ["大家庭满员出行", "长途自驾回老家", "坐不住的熊孩子"],
    "家庭 - 家庭短途出游": ["小月龄宝宝出门", "孩子户外好奇心之旅"],
    "家庭 - 家人日常接送": ["接送长辈", "接送孩子", "接送伴侣"],
    "工作 - 工作代步": ["跑多地办事", "移动办公", "早晚高峰通勤", "车内办公开会"],
    "工作 - 休闲商务社交": ["商务宴请应酬", "陪同客户游玩"],
    "工作 - 正式商务接送": ["接待VIP领导/客户", "接待普通客户/团队", "车内谈生意"],
    "个人 - 城市休闲": ["商超购物", "约会社交", "带宠物出行", "日常健身"],
    "个人 - 户外探索": ["随心随性探索", "户外露营"],
    "个人 - 车内独处": ["休息小憩", "放松舒缓", "娱乐消遣", "车内休息", "车内娱乐"],
    GENERAL_MAIN_SCENE: [
        "补能场景", "复杂停车环境", "新车交付", "展厅/试驾", "危险场景", "恶劣天气", "纪念时刻", "非平整路面",
    ],
}


@lru_cache(maxsize=1)
def feishu_tags() -> dict[str, Any]:
    return json.loads(TAGS_FILE.read_text(encoding="utf-8"))


def positioning_of(main_scene: str) -> str:
    """定位由主场景前缀决定："家庭 - 中长途出游" → 家庭；通用卡写"个人,家庭,工作"。"""
    if main_scene == GENERAL_MAIN_SCENE:
        return GENERAL_POSITIONING
    return main_scene.split(" - ", 1)[0].strip()


def domain_of(main_scene: str | None) -> str:
    """界面上显示的域：家庭 / 工作 / 个人 / 通用。"""
    if not main_scene:
        return ""
    return "通用" if main_scene == GENERAL_MAIN_SCENE else positioning_of(main_scene)


def scene_label(main_scene: str | None) -> str:
    """去掉定位前缀的主场景名："家庭 - 中长途出游" → 中长途出游。"""
    if not main_scene:
        return ""
    if main_scene == GENERAL_MAIN_SCENE:
        return "通用 / 特殊场景"
    return main_scene.split(" - ", 1)[-1].strip()


def split_multi(value: Any) -> list[str]:
    return [p.strip() for p in str(value or "").split(",") if p.strip()]


@dataclass
class Vocab:
    markets: list[str]
    main_scenes: list[str]
    sub_scenes: list[str]
    stages: list[str]
    main_roles: list[str]
    other_roles: list[str]
    seats: list[str]
    value_themes: list[str]
    user_values: list[str]
    concept_categories: list[str]
    products: dict[str, dict[str, str]]          # 已孵化产品：子类名 → {family, logic, …}
    concept_names: list[str]                      # 待孵化概念名
    sub_parents: dict[str, set[str]] = field(default_factory=dict)  # 子场景 → 可用的主场景

    def subs_of(self, main_scene: str) -> list[str]:
        return [s for s in self.sub_scenes if main_scene in self.sub_parents.get(s, set())]

    def scene_ok(self, main_scene: str | None, sub_scene: str | None, stage: str | None) -> bool:
        return (
            main_scene in self.main_scenes
            and sub_scene in self.sub_scenes
            and main_scene in self.sub_parents.get(sub_scene or "", set())
            and stage in self.stages
        )

    def fix_scene(self, main_scene: Any, sub_scene: Any, stage: Any) -> tuple[str, str, str] | None:
        """校验场景单元；主场景写错但子场景只属于一个主场景时按子场景纠正。不合法返回 None。"""
        main_scene, sub_scene, stage = (str(v).strip() if v else "" for v in (main_scene, sub_scene, stage))
        parents = self.sub_parents.get(sub_scene, set())
        if main_scene not in parents and len(parents) == 1:
            main_scene = next(iter(parents))
        if self.scene_ok(main_scene, sub_scene, stage):
            return main_scene, sub_scene, stage
        return None


def build_vocab(library: list[dict[str, Any]] | None = None) -> Vocab:
    tags = feishu_tags()
    sub_scenes = list(tags["sub_scenes"])
    parents: dict[str, set[str]] = {s: set() for s in sub_scenes}
    for main, subs in SUB_GROUPS.items():
        for sub in subs:
            if sub in parents:
                parents[sub].add(main)
    for story in library or []:
        main, sub = story.get("mainScene"), story.get("subScene")
        if main in tags["main_scenes"] and sub in parents:
            parents[sub].add(main)
    products = {
        p["name"]: p for p in tags["products"] if p["family"] != INCUBATING_FAMILY
    }
    concepts = [p["name"] for p in tags["products"] if p["family"] == INCUBATING_FAMILY]
    return Vocab(
        markets=list(tags["markets"]),
        main_scenes=list(tags["main_scenes"]),
        sub_scenes=sub_scenes,
        stages=list(tags["stages"]),
        main_roles=[r for r in tags["roles"] if r.startswith("车主")],
        other_roles=[r for r in tags["roles"] if not r.startswith("车主")],
        seats=list(tags["seats"]),
        value_themes=list(tags["value_themes"]),
        user_values=list(tags["user_values"]),
        concept_categories=[c for c in tags["categories"] if c != PRODUCT_CATEGORY],
        products=products,
        concept_names=concepts,
        sub_parents=parents,
    )


def card_problems(card: dict[str, Any], vocab: Vocab) -> list[str]:
    """校验一张卡（场景库字段名）的枚举字段与父子关系，返回问题清单（空 = 全部通过）。"""
    problems: list[str] = []

    def one_of(fieldname: str, label: str, allowed: list[str], multi: bool = False) -> None:
        value = card.get(fieldname)
        parts = split_multi(value) if multi else ([str(value)] if value else [])
        if not parts:
            problems.append(f"{label}为空")
        for part in parts:
            if part not in allowed:
                problems.append(f"{label}「{part}」不在场景库词表里")

    scene = (card.get("mainScene"), card.get("subScene"), card.get("stage"))
    if not any(scene):
        # 场景未说明的卡（PLAN §6.4 v4.8）：场景四项都留空
        if card.get("positioning"):
            problems.append("场景未说明的卡，定位应留空")
    elif not vocab.scene_ok(*scene):
        problems.append(f"场景单元不合法：{card.get('mainScene')} › {card.get('subScene')} › {card.get('stage')}")
    elif card.get("positioning") != positioning_of(card["mainScene"]):
        problems.append("定位与主场景前缀不一致")
    one_of("market", "市场级别", vocab.markets, multi=True)
    one_of("mainRole", "主要角色", vocab.main_roles)
    one_of("mainSeat", "主角位置", vocab.seats)
    one_of("otherRoles", "其他角色", vocab.other_roles, multi=True)
    one_of("otherSeats", "其他位置", vocab.seats, multi=True)
    one_of("valueTheme", "价值主题", vocab.value_themes)
    one_of("userValue", "用户价值", vocab.user_values)
    if card.get("type") == "产品":
        product = vocab.products.get(card.get("productSubcategory") or "")
        if not product:
            problems.append(f"产品子类「{card.get('productSubcategory')}」不在现有产品里")
        elif card.get("productFamily") != product["family"]:
            problems.append("产品族与产品子类不一致")
    elif card.get("type") == "概念":
        if not card.get("productSubcategory"):
            problems.append("概念名为空")
        if card.get("productFamily") != INCUBATING_FAMILY:
            problems.append("概念卡的产品族应为「00.  待孵化」")
    else:
        problems.append("类型应为「产品」或「概念」")
    return problems


# ── 场景库同步 ────────────────────────────────────────────────────────────────

def stories_from_pages(html: str) -> list[dict[str, Any]]:
    """从场景库网页里取出内嵌的 STORIES 数组。"""
    at = html.index("const STORIES")
    start = html.index("[", at)
    stories, _ = json.JSONDecoder().raw_decode(html, start)
    if not isinstance(stories, list):
        raise ValueError("STORIES 不是数组")
    return stories


async def fetch_library() -> tuple[list[dict[str, Any]], str]:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        try:
            resp = await client.get(STORIES_URL)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list) and data:
                return data, "stories.json"
        except Exception as exc:
            logger.warning("取 stories.json 失败，改从场景库网页读取：%s", exc)
        resp = await client.get(PAGES_URL)
        resp.raise_for_status()
        return stories_from_pages(resp.text), "场景库网页"


async def load_library(conn, max_age: timedelta = timedelta(hours=24)) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """返回 (stories, info)。快照超过 max_age 就重新同步；同步失败用旧快照，都没有返回空列表。"""
    cur = await conn.execute(
        "SELECT stories, source, fetched_at FROM library_snapshots ORDER BY fetched_at DESC LIMIT 1"
    )
    row = await cur.fetchone()
    now = datetime.now(timezone.utc)
    if row and now - row[2] < max_age:
        return row[0], {"source": row[1], "fetched_at": row[2].isoformat(), "count": len(row[0])}
    try:
        stories, source = await fetch_library()
        await conn.execute(
            "INSERT INTO library_snapshots (source, stories) VALUES (%s, %s)",
            (source, json.dumps(stories, ensure_ascii=False)),
        )
        return stories, {"source": source, "fetched_at": now.isoformat(), "count": len(stories)}
    except Exception as exc:
        logger.warning("同步场景库失败：%s", exc)
        if row:
            return row[0], {"source": row[1], "fetched_at": row[2].isoformat(), "count": len(row[0]), "stale": True}
        return [], {"source": None, "count": 0, "error": str(exc)[:200]}
