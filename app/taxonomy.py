"""受控词表与场景库快照（PLAN §6.4、§6.7、附录 A）。

词表来源（取值都是原始字符串，含不规则空格，如"远离车-  未出发""00.  待孵化"，照抄不修正）：
1. 飞书标签底表（app/vocab/feishu_tags.json，由 app/tags_import.py 从 Excel 导出生成）：各标签的全部取值、产品清单。
2. 子场景归属哪个主场景：SUB_GROUPS，抄自场景库网页 SUB_ORDER 的分组；飞书新增的"非平整路面"归"通用 / 特殊场景"。
3. 场景库 stories.json 里实际出现过的"主场景 + 子场景"组合，同步时补进父子关系
   （例如"小月龄宝宝出门"在场景库里也用在"家庭 - 家人日常接送"下）。

v4.10 起平台只判到用车场景（主场景）一级，子场景、用车阶段不再判定；它们的词表和父子关系只用来校验老数据。
价值主题在场景库的 10 个值之外另加"其他"；用户价值 KANO 停用。

场景库同步：先取 raw.githubusercontent.com 上的 stories.json；取不到时（办公网有时连不上）
从场景库网页（GitHub Pages）里读内嵌的 STORIES 数组。结果存进 library_snapshots，取不到时用最近一次快照。
"""

from __future__ import annotations

import json
import logging
import re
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
# 价值主题（需求类别）都不合适时填"其他"（PLAN §6.7 v4.10）。场景库词表里没有这一项，入库前要处理（§15 第 14 条）
OTHER_VALUE_THEME = "其他"
# 按场景分组时的顺序：工作、家庭、个人在前，通用最后（PLAN §7.3 v4.10）；同一定位里按词表顺序
DOMAIN_ORDER = ("工作", "家庭", "个人", "通用")
# SuperMate 3.0 的 8 个方向（PLAN §6.11 v4.15）：座舱 idea 的标签和筛选项，不作分组；拿不准的写"待定"
AGENT_DIRECTIONS = ("日常陪伴", "身心关怀", "出游探索", "亲子关怀", "工作事务", "座舱空间服务", "安全守护", "用车服务")
UNDECIDED_DIRECTION = "待定"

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


def scene_order(main_scenes: list[str]) -> list[str]:
    """用车场景的展示顺序：工作 → 家庭 → 个人 → 通用 / 特殊场景，同一定位里保持词表顺序。"""
    return sorted(main_scenes, key=lambda m: (DOMAIN_ORDER.index(domain_of(m)) if domain_of(m) in DOMAIN_ORDER
                                              else len(DOMAIN_ORDER), main_scenes.index(m)))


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

    def main_scene(self, value: Any) -> str | None:
        """模型写的用车场景 → 词表里的原始字符串（只忽略空白差异，"通用/特殊场景"也认）；不在词表里返回 None。"""
        key = re.sub(r"\s+", "", str(value or ""))
        return next((m for m in self.main_scenes if re.sub(r"\s+", "", m) == key), None) if key else None

    @property
    def value_theme_options(self) -> list[str]:
        """写卡时价值主题的可选值：场景库的 10 个加"其他"。"""
        return [*self.value_themes, OTHER_VALUE_THEME]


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

    # 用车场景（PLAN §6.4 v4.10）：每张卡都有，定位取它的前缀；子场景、用车阶段不判定，有值时（老数据）照旧校验父子关系
    main = card.get("mainScene")
    if not main:
        problems.append("用车场景为空")
    elif main not in vocab.main_scenes:
        problems.append(f"用车场景「{main}」不在场景库词表里")
    elif card.get("positioning") != positioning_of(main):
        problems.append("定位与用车场景前缀不一致")
    elif (card.get("subScene") or card.get("stage")) and not vocab.scene_ok(main, card.get("subScene"), card.get("stage")):
        problems.append(f"场景单元不合法：{main} › {card.get('subScene')} › {card.get('stage')}")
    one_of("market", "市场级别", vocab.markets, multi=True)
    one_of("mainRole", "主要角色", vocab.main_roles)
    one_of("mainSeat", "主角位置", vocab.seats)
    one_of("otherRoles", "其他角色", vocab.other_roles, multi=True)
    one_of("otherSeats", "其他位置", vocab.seats, multi=True)
    # 价值主题 = 需求类别：必须有、只能一个，10 个值加"其他"（v4.10）。用户价值 KANO 停用，不再校验
    themes = split_multi(re.sub(r"[，、/]", ",", str(card.get("valueTheme") or "")))
    if not themes:
        problems.append("价值主题为空")
    elif len(themes) > 1:
        problems.append(f"价值主题只能填一个，现在是「{'、'.join(themes)}」")
    elif themes[0] not in vocab.value_theme_options:
        problems.append(f"价值主题「{themes[0]}」不在场景库词表里")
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
