"""需求合并、草稿与座舱 idea（PLAN §6.10–§6.11 v4.15）。出 idea 的研究里取代写卡（cards.py）。

1. 合并：故事级、线索级的原声（voices.py 判的），说的是同一个需求的合在一起（"分类与去重"角色）。
   按主题排好分批问，后面的批次能看到前面起好的需求名；批多的再整体定一次表，把意思相同的需求并掉。
2. 每个需求出一条 idea：
   - 主线车主：故事级优先、核对过的原话最多、日期新的；其他车主算"另有 N 位"，不拼成一个"我"；
   - 用车场景：原声最多的那个具体场景；都没交代具体场景的放"通用 / 特殊场景"；其他具体场景记进 also_scenes；
   - 草稿 7 栏：什么时候 / 卡在哪 / 怎么变通取主线车主的原话（没有就空着）；谁 / 痛点 / 期望的结果 / 解决后的样子
     是推导，由"写卡"角色写，同时写用户需求、2–3 个解法、3.0 方向、导出用的用户故事和场景库字段；
     "校验"角色核对草稿和故事里的事实能在原话里找到，有问题重写一次，仍有问题的记在 idea 上；
   - 也支持这一点的评价：同主题、同要点的评价级原声，挂成"评价证据"，不算进车主数。
3. 话题小结：评价级按主题汇总，说的人多的主题每个一份（常说什么、在乎什么、几位车主、两三句原话）。
4. idea 存进 cards 表（kind = idea），标记、入库候选、合并查看、导出、原文召回都沿用；写完按身份键把标记重新对上。
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.aio import gather_limited
from app.db import aconnect
from app.llm.client import BreakerOpen, LlmConfigError, LlmError
from app.llm.config import Settings, param_int
from app.llm.roles import BadOutput, RoleNotConfigured, Truncated, call_json
from app.marks import relink_marks, unique_ident
from app.stages.cards import BRANDS, DEFAULT_CARD_MAX, VALUE_THEME_NEEDS, market_of, vehicle_names_in
from app.stages.voices import CLUE, EVALUATION, STORY
from app.taxonomy import (
    AGENT_DIRECTIONS, GENERAL_MAIN_SCENE, INCUBATING_FAMILY, OTHER_VALUE_THEME, PRODUCT_CATEGORY, UNDECIDED_DIRECTION,
    Vocab, build_vocab, card_problems, feishu_tags, load_library, positioning_of, scene_order, split_multi,
)

logger = logging.getLogger(__name__)

MERGE_VERSION = "v415-need-merge-v1"
CONSOLIDATE_VERSION = "v415-need-consolidate-v2"
# 整体再并只输出要合的组；几百个需求名时也要放得下（同范围与分级）
CONSOLIDATE_MAX_TOKENS = 8192
IDEA_VERSION = "v415-idea-v1"
IDEA_VERIFY_VERSION = "v415-idea-verify-v1"
TOPIC_VERSION = "v415-topic-v1"
MERGE_BATCH = 80
MAX_EXISTING_NEEDS = 150
MAX_OTHERS_IN_PROMPT = 10
MAX_EVAL_EVIDENCE = 20
TOPIC_MAX = 12
TOPIC_MIN_OWNERS, TOPIC_MIN_PCT = 5, 2.0
DRAFT_KEYS = ("who", "when", "stuck", "cope", "pain", "expect", "after")
QUOTE_KEYS = {"when": "moment", "stuck": "stuck", "cope": "cope"}
# idea 的卡片节点：原文高亮和"看原文"用；同一个原文节点只记一次，按这个顺序优先
NODE_SPECS = [("moment", "情境", "时刻"), ("stuck", "影响", "卡在哪"), ("cope", "应对", "怎么变通"), ("exp", "体验", "原话")]
EVAL_NODE = ("eval", "体验", "评价")

DIRECTION_HINTS = {
    "日常陪伴": "自然互动、兴趣共鸣、重要时刻与回忆，让人在出行中有人陪伴",
    "身心关怀": "情绪调节与心理舒缓、精力恢复和状态重启（疲劳、腰酸、晕车、噪音烦躁）",
    "出游探索": "出游规划、途中探索与在地向导、旅拍回顾与分享",
    "亲子关怀": "儿童认知与成长、亲子互动、儿童照护",
    "工作事务": "日程与工作事务：行程管理、办公协助、提醒与跟进",
    "座舱空间服务": "出行准备与迎送、个性化乘坐服务、场景切换自适应、办公休息娱乐等场景空间，车里物品和空间的安排",
    "安全守护": "行车安全、泊车与上下车安全、舱内成员安全、驻车与离车守护、事故与异常协助",
    "用车服务": "出行服务（停车、找车、离场）、用车答疑与引导、便捷车控",
}

MERGE_PROMPT = """\
你是智能座舱场景研究员，负责归并需求。下面是从车主原声里写出的需求（need），每条附主题和用车场景。
请把说的是同一个需求的归成一组，给每条标上需求名。

## 规则
1. 同一个需求 = 在差不多的时刻、遇到同一个难处、想办成同一件事。只是涉及同一个配置、但需求不同的要分开
   （"长途开车腰背酸痛需要缓解"和"座椅加热冬天很快就热"都和座椅有关，是两个需求）。
2. 需求名 8–20 个字，用人的状态写，不用配置名写，例如"长途开车腰背疲劳需要缓解""叫代驾时后备箱要临时腾空"。
3. existing_needs 是前面已经起好的需求名，意思相同就直接沿用，一字不改。
4. 每条都要给出需求名，i 与输入一致。

## 输出（只输出 JSON）
{"map": [{"i": 0, "need": "长途开车腰背疲劳需要缓解"}]}
"""

CONSOLIDATE_PROMPT = """\
你是智能座舱场景研究员。下面是分批归并出来的需求名，附原声条数和几条原始需求。批与批之间常有意思相同、只是说法不同的需求。
请把意思相同的合成一项：同一个时刻、同一个难处、想办成同一件事的才合；只是涉及同一个配置的不合。

## 输出（只输出 JSON）
只列要合并的组：每组 items 是要合在一起的需求编号（i，至少 2 个），need 是合并后的需求名（8–20 个字，可沿用其中一个）。
不用合的需求不要列出来；一个编号只能出现在一组里。没有要合的就输出 {"groups": []}。
{"groups": [{"need": "长途开车腰背疲劳需要缓解", "items": [0, 7, 15]}]}
"""

IDEA_PROMPT = """\
你是智能座舱场景研究员，服务一家智能座舱模型端的策略公司：我们只做座舱里能做的事——感知、交互、调节车内环境、
调用车控、提供内容和服务、安排车里的物品和空间；不做改硬件、外观、售后。
下面是一组车主原声，说的是同一个需求。请把它续写成一份草稿，再凝练成一条座舱 idea（用户需求 + 解决方案）。

## 输入
- scene：已确定的用车场景（不要改）；need_name：这组原声的需求名。
- main：主线车主（以他为准写故事和草稿）：moment 时刻、stuck 卡在哪、cope 怎么变通都是他的原话（可能为空），
  experience 是他的体验原句，related 是同一条体验的其他原句。
- others：说了类似事情的其他车主（最多 10 位），others_count 是其他车主的总数。
- vehicle_rule：能不能写车型名。

## 写作规则
1. 只用原话里的事实，不编造时间、地点、人物、数字；原话没说到的，宁可不写。
2. need（用户需求）：一两句，先说场景，再说现象，最后说需要什么；用人的状态写，不用配置名写。
   例如"商务饭局后叫代驾，后备箱的东西得当场挪到后座，需要更好地管理车里的物品"。
3. title：不超过 16 个字，点明时刻和难处，例如"饭局后叫代驾，后备箱要当场腾空"。
4. solutions：2–3 个思路不同的解法（介入方式拉开：告知、引导、代劳、连接、恢复、克制），第一个最推荐；
   每个一两句、不超过 80 个字，写座舱在那个时刻做什么；不写改硬件（加大后备箱、换软座椅）、不写售后和外观。
5. 草稿（都是推导，一句话即可）：
   - who：谁，哪类车主、和谁在一起（"做生意的车主，和客户吃完饭"）；
   - pain：痛点，卡在哪、为什么难受；
   - expect：期望的结果，车主想要什么样；
   - after：解决后的样子，那个时刻变成什么样。
6. story：以主线车主为准，第一人称 2–3 段：那一次的情境 → 卡在哪、怎么变通 → 期望。不要把几位车主的经历拼成一个"我"，
   不要在段落里写标题。
7. direction：从下面 3.0 方向里选一个（名称原样照抄），都不合适写"待定"：
{directions}
8. 枚举字段只能从下面的列表里选，原样照抄（包括空格）。多个值用英文逗号连接、不加空格；没有就填"无"。
   - mainRole（主要角色）：{main_roles}。看不出车主属于哪类人时用"车主 - 通用"。
   - mainSeat / otherSeats（位置）：{seats}
   - otherRoles（其他角色）：{other_roles}
   - valueTheme（需求类别）：只填一个，回答"车主在这里想要什么"，都不合适时填"其他"：
{value_themes}
9. type：需求能对上下面"现有产品"中的某一个时填"产品"，productSubcategory 填该产品名（原样）；
   否则填"概念"，productSubcategory 写一个简短的概念名，conceptCategory 从 {concept_categories} 里选。
   现有产品（产品名：功能逻辑）：
{products}

## 输出（只输出 JSON）
{{
  "title": "…", "need": "…",
  "solutions": [{{"text": "…"}}, {{"text": "…"}}],
  "direction": "…",
  "who": "…", "pain": "…", "expect": "…", "after": "…",
  "story": ["…", "…"],
  "mainRole": "…", "mainSeat": "…", "otherRoles": "…", "otherSeats": "…",
  "valueTheme": "…",
  "type": "概念", "productSubcategory": "…", "conceptCategory": "…"
}}
"""

IDEA_VERIFY_PROMPT = """\
你是座舱 idea 的审核员。核对草稿和用户故事：写到的具体事实（人物、时间、地点、做了什么、数字）是否都能在车主原话里找到。

- 需求、期望的结果、解决后的样子可以是推导，但不能写出原话里没有的具体事实。
- 用户故事只能用主线车主（main）的经历，不能把其他车主的事实写进同一个"我"。
- 按 vehicle_rule 检查车型名。只挑真正的问题：措辞不同但意思有原话支撑的，不算问题。

只输出 JSON：{"ok": true, "problems": []} 或 {"ok": false, "problems": ["用户故事第2段：'…' 在原话里找不到"]}
"""

TOPIC_PROMPT = """\
你是汽车口碑分析员。下面是车主常聊、但只是评价的话题，每个附车主数、正负车主数、常说的要点和几句原话。
请给每个话题写一句小结（不超过 80 个字）：车主常说什么、在乎的是什么。只根据给的内容写，不编数字。

## 输出（只输出 JSON；i 与输入一致）
{"items": [{"i": 0, "summary": "多数车主说油耗比预期低、能接受；吐槽集中在市区堵车。在乎的是用车成本可控。"}]}
"""


def idea_prompt(vocab: Vocab) -> str:
    products = "\n".join(f"   - {name}：{p['logic'][:40]}" for name, p in vocab.products.items())
    return IDEA_PROMPT.format(
        directions="\n".join(f"   - {d}：{DIRECTION_HINTS[d]}" for d in AGENT_DIRECTIONS),
        main_roles="、".join(vocab.main_roles),
        seats="、".join(vocab.seats),
        other_roles="、".join(vocab.other_roles),
        value_themes="\n".join(f"     - {v}：{VALUE_THEME_NEEDS.get(v, '')}" for v in vocab.value_theme_options),
        concept_categories="、".join(vocab.concept_categories),
        products=products,
    )


# ── 数据 ──────────────────────────────────────────────────────────────────────

@dataclass
class Node:
    id: int
    role: str
    quote: str


@dataclass
class Voice:
    id: int
    review_id: int
    series_id: int
    series_name: str
    platform: str
    show_id: str
    polarity: str
    direction: str
    theme: str
    point: str
    scene: str | None
    level: str
    need: str
    owner: str
    post_time: date | None
    buy_price: str | None
    nodes: list[Node] = field(default_factory=list)
    quote_nodes: dict[str, int] = field(default_factory=dict)   # moment / stuck / cope → 节点 id

    @property
    def exp_quote(self) -> str:
        return next((n.quote for n in self.nodes if n.role == "体验"), "")

    def quote(self, key: str) -> str | None:
        nid = self.quote_nodes.get(key)
        return next((n.quote for n in self.nodes if n.id == nid), None) if nid else None

    @property
    def stable_key(self) -> str:
        """主线车主这条原声的稳定键：平台 + 口碑编号 + 体验原句；研究重算、体验重建后不变。"""
        digest = hashlib.sha1(self.exp_quote.encode()).hexdigest()[:12]
        return f"{self.platform}:{self.show_id}:{digest}"

    def related(self, limit: int = 4) -> list[str]:
        used = {self.exp_quote, *(self.quote(k) for k in ("moment", "stuck", "cope"))}
        return [n.quote[:80] for n in self.nodes if n.quote not in used][:limit]


@dataclass
class Group:
    name: str
    voices: list[Voice]
    evals: list[Voice] = field(default_factory=list)

    @property
    def owners(self) -> set[str]:
        return {v.owner for v in self.voices}

    @property
    def reviews(self) -> set[int]:
        return {v.review_id for v in self.voices}

    @property
    def main(self) -> Voice:
        return self.voices[0]

    @property
    def has_story(self) -> bool:
        return any(v.level == STORY for v in self.voices)


def main_voice_rank(v: Voice) -> tuple:
    """主线车主：故事级优先、核对过的原话多的、体验原句长的、日期新的。"""
    return (0 if v.level == STORY else 1, -len(v.quote_nodes), -len(v.exp_quote),
            -(v.post_time or date.min).toordinal(), v.id)


def _scene_rank() -> dict[str, int]:
    return {m: i for i, m in enumerate(scene_order(list(feishu_tags()["main_scenes"])))}


def place_scene(voices: list[Voice]) -> tuple[str, list[dict[str, Any]]]:
    """放在原声最多（按车主数）的那个具体场景；都没交代具体场景的放通用。返回 (场景, 也出现在的其他具体场景)。"""
    owners: dict[str, set[str]] = defaultdict(set)
    for v in voices:
        if v.scene and v.scene != GENERAL_MAIN_SCENE:
            owners[v.scene].add(v.owner)
    if not owners:
        return GENERAL_MAIN_SCENE, []
    rank = _scene_rank()
    ordered = sorted(owners.items(), key=lambda kv: (-len(kv[1]), rank.get(kv[0], 99), kv[0]))
    return ordered[0][0], [{"scene": s, "owners": len(o)} for s, o in ordered[1:]]


def order_ideas(groups: list[Group]) -> list[Group]:
    """编号顺序：用车场景（工作 → 家庭 → 个人 → 通用），场景内有故事的在前，再按车主数。"""
    rank = _scene_rank()
    return sorted(groups, key=lambda g: (rank.get(place_scene(g.voices)[0], 99), 0 if g.has_story else 1,
                                         -len(g.owners), g.name))


# ── 1. 合并需求 ───────────────────────────────────────────────────────────────

def _validate_map(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("map"), list):
        raise BadOutput("输出缺少 map 数组")


def _validate_groups(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise BadOutput("输出缺少 groups 数组")


def _clean_name(value: Any, limit: int = 30) -> str:
    return re.sub(r"\s+", "", str(value or ""))[:limit]


def consolidated_names(names: list[str], groups: list[Any]) -> dict[str, str]:
    """整体再并的结果 → {原需求名: 合并后的需求名}。只认至少 2 个有效编号的组；一个编号出现在几组里时按第一组。"""
    final: dict[str, str] = {}
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("items"), list):
            continue
        target = _clean_name(group.get("need"))
        members = [i for i in dict.fromkeys(group["items"])
                   if isinstance(i, int) and 0 <= i < len(names) and names[i] not in final]
        if not target or len(members) < 2:
            continue
        for i in members:
            final[names[i]] = target
    return final


async def merge_needs(settings: Settings, voices: list[Voice], semaphore) -> tuple[dict[int, str], int]:
    """voices → {原声 id: 需求名}。返回 (结果, 因模型输出不合规按原需求单独成组的原声数)。"""
    ordered = sorted(voices, key=lambda v: (v.theme, v.id))
    names: dict[int, str] = {}
    known: Counter[str] = Counter()
    fallback = 0

    async def ask(batch: list[Voice], existing: list[str]) -> dict[int, str]:
        payload = {
            "existing_needs": existing[:MAX_EXISTING_NEEDS],
            "items": [{"i": i, "need": v.need, "theme": v.theme, "scene": v.scene or GENERAL_MAIN_SCENE}
                      for i, v in enumerate(batch)],
        }
        messages = [{"role": "system", "content": MERGE_PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        try:
            data, _ = await call_json(settings, "classify", messages, prompt_version=MERGE_VERSION,
                                      semaphore=semaphore, validate=_validate_map)
        except Truncated:
            if len(batch) < 2:
                raise
            mid = len(batch) // 2
            left = await ask(batch[:mid], existing)
            more = [n for n in dict.fromkeys(left.values()) if n not in existing]
            right = await ask(batch[mid:], existing + more)
            return {**left, **right}
        out: dict[int, str] = {}
        for item in data["map"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
                name = _clean_name(item.get("need"))
                if name:
                    out[batch[item["i"]].id] = name
        return out

    for start in range(0, len(ordered), MERGE_BATCH):
        batch = ordered[start: start + MERGE_BATCH]
        try:
            mapped = await ask(batch, [n for n, _ in known.most_common(MAX_EXISTING_NEEDS)])
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("需求归并的模型输出不合规，这一批按原需求单独成组：%s", exc)
            mapped = {}
        for v in batch:
            name = mapped.get(v.id)
            if not name:
                name = _clean_name(v.need) or v.theme
                fallback += 1
            names[v.id] = name
            known[name] += 1

    # 批多了，批与批之间常有同义的需求名：整体再并一次
    if len(ordered) > MERGE_BATCH and len(known) > 1:
        groups = [n for n, _ in known.most_common()]
        examples: dict[str, list[str]] = defaultdict(list)
        for v in ordered:
            if len(examples[names[v.id]]) < 3:
                examples[names[v.id]].append(v.need)
        payload = {"needs": [{"i": i, "need": g, "count": known[g], "examples": examples[g]} for i, g in enumerate(groups)]}
        try:
            data, _ = await call_json(
                settings, "classify",
                [{"role": "system", "content": CONSOLIDATE_PROMPT},
                 {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                prompt_version=CONSOLIDATE_VERSION, max_tokens=CONSOLIDATE_MAX_TOKENS, semaphore=semaphore,
                validate=_validate_groups,
            )
            final = consolidated_names(groups, data["groups"])
            names = {vid: final.get(n, n) for vid, n in names.items()}
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("需求定表的模型输出不合规，保留分批归并的结果：%s", exc)
    return names, fallback


def build_groups(voices: list[Voice], names: dict[int, str], evals: list[Voice]) -> list[Group]:
    """同一需求名的原声成一组，主线车主排第一；同主题、同要点的评价级原声挂成评价证据。"""
    by_name: dict[str, list[Voice]] = defaultdict(list)
    for v in voices:
        by_name[names.get(v.id) or v.need or v.theme].append(v)
    evals_by_point: dict[tuple[str, str], list[Voice]] = defaultdict(list)
    for e in evals:
        if e.point:
            evals_by_point[(e.theme, e.point)].append(e)
    groups = []
    for name, members in by_name.items():
        members = sorted(members, key=main_voice_rank)
        points = {(v.theme, v.point) for v in members if v.point}
        member_reviews = {v.review_id for v in members}
        attached = {e.id: e for p in points for e in evals_by_point.get(p, []) if e.review_id not in member_reviews}
        ev = sorted(attached.values(), key=lambda e: (-(e.post_time or date.min).toordinal(), e.id))[:MAX_EVAL_EVIDENCE]
        groups.append(Group(name, members, ev))
    return groups


# ── 2. 写草稿和 idea ──────────────────────────────────────────────────────────

@dataclass
class IdeaDraft:
    group: Group
    scene: str
    also: list[dict[str, Any]]
    title: str
    need: str
    solutions: list[dict[str, str]]
    direction: str
    draft: dict[str, Any]
    fields: dict[str, Any]
    category: str
    issues: list[str]


def vehicle_rule(voices: list[Voice]) -> tuple[str | None, str]:
    """主线车主的车型可以写进故事；其他车型名都不写（故事以主线车主为准）。"""
    name = voices[0].series_name
    return name, f"故事以主线车主为准，可以提到{name}；不要出现其他车型或品牌名。"


def _voice_payload(v: Voice, main: bool) -> dict[str, Any]:
    item: dict[str, Any] = {"vehicle": v.series_name, "polarity": v.polarity, "experience": v.exp_quote[:160]}
    for key in ("moment", "stuck", "cope"):
        q = v.quote(key)
        if q:
            item[key] = q
    if main:
        rel = v.related()
        if rel:
            item["related"] = rel
    else:
        item["need"] = v.need
    return item


def _validate_idea(data: Any) -> None:
    if not isinstance(data, dict):
        raise BadOutput("输出不是对象")
    if not data.get("title") or not data.get("need") or not isinstance(data.get("solutions"), list):
        raise BadOutput("缺少 title、need 或 solutions")


def assemble(g: Group, data: dict[str, Any], vocab: Vocab, vehicle_names: list[str]) -> IdeaDraft:
    scene, also = place_scene(g.voices)
    main = g.main
    title = re.sub(r"[\[\]【】]", "", str(data.get("title") or "")).strip()
    need = re.sub(r"\s+", " ", str(data.get("need") or "")).strip()
    solutions = []
    for s in data.get("solutions") or []:
        text = str(s.get("text") if isinstance(s, dict) else s or "").strip()
        if text and text not in (x["text"] for x in solutions):
            solutions.append({"text": text})
    solutions = solutions[:3]
    direction = str(data.get("direction") or "").strip()
    if direction not in AGENT_DIRECTIONS:
        direction = UNDECIDED_DIRECTION

    draft: dict[str, Any] = {}
    for key in DRAFT_KEYS:
        if key in QUOTE_KEYS:
            nid = main.quote_nodes.get(QUOTE_KEYS[key])
            q = main.quote(QUOTE_KEYS[key])
            draft[key] = {"text": q, "node": nid, "source": "原话"} if q else None
        else:
            text = str(data.get(key) or "").strip()
            draft[key] = {"text": text, "source": "推导"} if text else None

    paragraphs = [re.sub(r"\n{2,}", "\n", str(p).strip()) for p in data.get("story") or [] if str(p).strip()]
    card_type = data.get("type") if data.get("type") in ("产品", "概念") else "概念"
    subcat = str(data.get("productSubcategory") or "").strip() or title
    if card_type == "产品":
        family = vocab.products.get(subcat, {}).get("family", "")
        category = PRODUCT_CATEGORY
    else:
        family = INCUBATING_FAMILY
        cc = str(data.get("conceptCategory") or "")
        category = cc if cc in vocab.concept_categories else ""
    pain = (draft["pain"] or {}).get("text") or ""
    expect = (draft["expect"] or {}).get("text") or ""
    fields = {
        "market": market_of(list({v.review_id: v.buy_price for v in g.voices}.values())),
        "positioning": positioning_of(scene), "mainScene": scene, "subScene": "", "stage": "",
        "mainRole": str(data.get("mainRole") or "").strip(),
        "mainSeat": str(data.get("mainSeat") or "").strip(),
        "otherRoles": re.sub(r"\s*[,，、]\s*", ",", str(data.get("otherRoles") or "").strip()),
        "otherSeats": re.sub(r"\s*[,，、]\s*", ",", str(data.get("otherSeats") or "").strip()),
        "story": f"[{title}]\n\n" + "\n\n".join(paragraphs),
        "pain": pain + (f"\n期望：{expect}" if expect else ""),
        "insight": need,
        "featureLogic": solutions[0]["text"] if solutions else "",
        "title": title,
        "source": "社区论坛",
        "valueTheme": str(data.get("valueTheme") or "").strip(),
        "userValue": "",
        "type": card_type,
        "productSubcategory": subcat,
        "productFamily": family,
    }
    issues = card_problems(fields, vocab)
    themes = split_multi(re.sub(r"[，、/]", ",", fields["valueTheme"]))
    if len(themes) == 1 and themes[0] in vocab.value_theme_options:
        fields["valueTheme"] = themes[0]
    else:
        fields["valueTheme"] = OTHER_VALUE_THEME
        issues = [f"{i}，记为「{OTHER_VALUE_THEME}」" if i.startswith("价值主题") else i for i in issues]
    if card_type == "概念" and not category:
        issues.append("概念类别不在飞书类别里")
    if not title:
        issues.append("标题为空")
    elif len(title) > 20:
        issues.append(f"标题超过 20 个字：{title}")
    if len(solutions) < 2:
        issues.append(f"解法应为 2–3 个，现在是 {len(solutions)} 个")
    if not 2 <= len(paragraphs) <= 3:
        issues.append(f"用户故事应为 2–3 段，现在是 {len(paragraphs)} 段")
    allowed, _ = vehicle_rule(g.voices)
    text_all = " ".join([title, need, fields["story"], fields["pain"]] + [s["text"] for s in solutions])
    bad_names = vehicle_names_in(text_all, vehicle_names, allowed)
    if bad_names:
        issues.append("出现了不该写的车型或品牌名：" + "、".join(bad_names))
    return IdeaDraft(g, scene, also, title, need, solutions, direction, draft, fields, category, issues)


def _verify_payload(d: IdeaDraft, main_payload: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "draft": {k: (v or {}).get("text") for k, v in d.draft.items() if v and v.get("source") == "推导"},
        "story": [p for p in d.fields["story"].split("\n\n")[1:] if p],
        "main": main_payload,
        "others": others,
        "vehicle_rule": vehicle_rule(d.group.voices)[1],
    }


async def write_idea(g: Group, settings: Settings, vocab: Vocab, vehicle_names: list[str], semaphore) -> IdeaDraft:
    scene, _ = place_scene(g.voices)
    main_payload = _voice_payload(g.main, True)
    others = [_voice_payload(v, False) for v in g.voices[1: 1 + MAX_OTHERS_IN_PROMPT]]
    payload = {
        "scene": scene, "need_name": g.name, "main": main_payload, "others": others,
        "others_count": len(g.owners - {g.main.owner}), "vehicle_rule": vehicle_rule(g.voices)[1],
    }
    messages = [{"role": "system", "content": idea_prompt(vocab)},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    draft: IdeaDraft | None = None
    for attempt in range(2):
        data, _ = await call_json(settings, "write_card", messages, prompt_version=IDEA_VERSION,
                                  semaphore=semaphore, validate=_validate_idea)
        draft = assemble(g, data, vocab, vehicle_names)
        problems = list(draft.issues)
        try:
            verdict, _ = await call_json(
                settings, "verify",
                [{"role": "system", "content": IDEA_VERIFY_PROMPT},
                 {"role": "user", "content": json.dumps(_verify_payload(draft, main_payload, others), ensure_ascii=False)}],
                prompt_version=IDEA_VERIFY_VERSION, semaphore=semaphore,
            )
            if isinstance(verdict, dict) and verdict.get("ok") is False:
                problems += [str(p) for p in verdict.get("problems") or []][:5]
        except Exception as exc:
            logger.warning("idea 校验调用失败，跳过事实核对：%s", exc)
        draft.issues = problems
        if not problems or attempt == 1:
            break
        messages = messages + [
            {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
            {"role": "user", "content": "请修正以下问题后重新输出完整 JSON：\n- " + "\n- ".join(problems)},
        ]
    assert draft is not None
    return draft


# ── 3. 话题小结 ───────────────────────────────────────────────────────────────

def topic_candidates(evals: list[Voice], total_owners: int) -> list[dict[str, Any]]:
    """评价级按主题汇总：说的人多的主题（至少 max(5, 范围内车主 2%) 位），车主多的在前，最多 TOPIC_MAX 个。"""
    threshold = max(TOPIC_MIN_OWNERS, math.ceil(total_owners * TOPIC_MIN_PCT / 100 - 1e-9))
    by_theme: dict[str, list[Voice]] = defaultdict(list)
    for e in evals:
        by_theme[e.theme].append(e)
    topics = []
    for theme, items in by_theme.items():
        owners = {e.owner for e in items}
        if len(owners) < threshold:
            continue
        pos = {e.owner for e in items if e.direction == "正向"}
        neg = {e.owner for e in items if e.direction == "负向"}
        points: dict[str, dict[str, set[str]]] = defaultdict(lambda: {"正向": set(), "负向": set()})
        for e in items:
            points[e.point or e.theme][e.direction].add(e.owner)
        top_points = sorted(points.items(), key=lambda kv: -(len(kv[1]["正向"]) + len(kv[1]["负向"])))[:5]
        quotes, used = [], set()
        for point, _ in top_points:
            pick = next((e for e in sorted(items, key=lambda e: (-(e.post_time or date.min).toordinal(), e.id))
                         if (e.point or e.theme) == point and e.owner not in used and 8 <= len(e.exp_quote) <= 120), None)
            if pick:
                used.add(pick.owner)
                quotes.append({"review_id": pick.review_id, "quote": pick.exp_quote, "vehicle": pick.series_name,
                               "platform": pick.platform, "date": pick.post_time.strftime("%Y-%m") if pick.post_time else ""})
            if len(quotes) == 3:
                break
        topics.append({
            "theme": theme, "owners": len(owners), "positive": len(pos), "negative": len(neg),
            "points": [{"point": p, "positive": len(d["正向"]), "negative": len(d["负向"])} for p, d in top_points],
            "quotes": quotes,
        })
    return sorted(topics, key=lambda t: (-t["owners"], t["theme"]))[:TOPIC_MAX]


def _validate_items(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BadOutput("输出缺少 items 数组")


def fallback_summary(topic: dict[str, Any]) -> str:
    points = "、".join(p["point"] for p in topic["points"][:3])
    return f"车主常说：{points}。" if points else ""


async def summarize_topics(settings: Settings, topics: list[dict[str, Any]], semaphore) -> list[str]:
    if not topics:
        return []
    payload = {"topics": [{"i": i, "theme": t["theme"], "owners": t["owners"], "positive": t["positive"],
                           "negative": t["negative"], "points": t["points"], "quotes": [q["quote"] for q in t["quotes"]]}
                          for i, t in enumerate(topics)]}
    try:
        data, _ = await call_json(
            settings, "classify",
            [{"role": "system", "content": TOPIC_PROMPT}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            prompt_version=TOPIC_VERSION, semaphore=semaphore, validate=_validate_items,
        )
        by_i = {item["i"]: str(item.get("summary") or "").strip()[:160]
                for item in (data.get("items") or []) if isinstance(item, dict) and isinstance(item.get("i"), int)}
    except LlmConfigError:
        raise
    except (BadOutput, Truncated, LlmError) as exc:
        logger.warning("话题小结的模型输出不合规，用要点代替：%s", exc)
        by_i = {}
    return [by_i.get(i) or fallback_summary(t) for i, t in enumerate(topics)]


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def _load(conn, study_id: int) -> tuple[list[Voice], list[Voice], int]:
    """(故事级 + 线索级原声, 座舱里的评价级原声, 范围内车主数)。"""
    cur = await conn.execute(
        """
        SELECT e.id, e.review_id, e.series_id, s.name, r.platform, r.show_id, e.polarity, e.direction,
               coalesce(e.theme, e.touchpoint), coalesce(e.point, ''), e.main_scene, e.level, coalesce(e.need, ''),
               coalesce(r.author_id, r.username, 'review:' || r.id), r.post_time, r.buy_price,
               e.moment_node, e.pain_node, e.workaround_node, e.in_scope
        FROM experiences e
        JOIN reviews r ON r.id = e.review_id
        JOIN series s ON s.id = e.series_id
        WHERE e.study_id = %s
        ORDER BY e.id
        """,
        (study_id,),
    )
    rows = await cur.fetchall()
    total_owners = len({r[13] for r in rows})
    voices: dict[int, Voice] = {}
    for r in rows:
        if r[19] is not True or r[11] not in (STORY, CLUE, EVALUATION):
            continue
        quote_nodes = {k: n for k, n in (("moment", r[16]), ("stuck", r[17]), ("cope", r[18])) if n}
        voices[r[0]] = Voice(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10] or None, r[11], r[12],
                             r[13], r[14], r[15], quote_nodes=quote_nodes)
    cur = await conn.execute(
        """
        SELECT n.id, n.experience_id, n.role, n.quote FROM experience_nodes n
        JOIN experiences e ON e.id = n.experience_id WHERE e.study_id = %s ORDER BY n.section_seq, n.start_pos, n.id
        """,
        (study_id,),
    )
    for nid, exp_id, role, quote in await cur.fetchall():
        if exp_id in voices:
            voices[exp_id].nodes.append(Node(nid, role, quote))
    main = [v for v in voices.values() if v.level in (STORY, CLUE)]
    evals = [v for v in voices.values() if v.level == EVALUATION]
    return main, evals, total_owners


async def run_write_ideas(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        voices, evals, total_owners = await _load(conn, study_id)
        library, _ = await load_library(conn)
        cur = await conn.execute(
            "SELECT DISTINCT s.name, coalesce(s.brand, '') FROM series s "
            "JOIN studies st ON s.id = ANY(st.series_ids) WHERE st.id = %s",
            (study_id,),
        )
        study_series = await cur.fetchall()
        cur = await conn.execute("SELECT theme, category FROM study_themes WHERE study_id=%s", (study_id,))
        categories = dict(await cur.fetchall())
    vocab = build_vocab(library)
    vehicle_names = sorted({n for row in study_series for n in row if n} | set(BRANDS), key=len, reverse=True)

    names, merge_fallback = await merge_needs(settings, voices, semaphore) if voices else ({}, 0)
    groups = build_groups(voices, names, evals)
    cap = max(1, param_int(settings.params, "card_max", DEFAULT_CARD_MAX))
    chosen = order_ideas(groups)[:cap]

    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    results = await gather_limited(
        (write_idea(g, settings, vocab, vehicle_names, semaphore) for g in chosen), limit, return_exceptions=True,
    )
    drafts = [r for r in results if isinstance(r, IdeaDraft)]
    failed = [r for r in results if not isinstance(r, IdeaDraft)]
    for r in failed:
        if isinstance(r, (BreakerOpen, LlmConfigError, RoleNotConfigured)):
            raise r
    if chosen and len(failed) > 0.2 * len(chosen):
        raise RuntimeError(f"{len(failed)}/{len(chosen)} 条 idea 写失败，例如：{failed[0]}")

    topics = topic_candidates(evals, total_owners)
    summaries = await summarize_topics(settings, topics, semaphore)

    async with await aconnect() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM cards WHERE study_id=%s", (study_id,))
            seen: dict[str, int] = {}
            for short_no, d in enumerate(drafts, 1):
                await _insert_idea(conn, study_id, short_no, d, seen)
            await relink_marks(conn, study_id)
            await conn.execute("DELETE FROM topic_summaries WHERE study_id=%s", (study_id,))
            async with conn.cursor() as c:
                await c.executemany(
                    "INSERT INTO topic_summaries (study_id, theme, category, summary, owners, positive, negative, quotes, "
                    "sort_order) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    [(study_id, t["theme"], categories.get(t["theme"]), s, t["owners"], t["positive"], t["negative"],
                      json.dumps(t["quotes"], ensure_ascii=False), i) for i, (t, s) in enumerate(zip(topics, summaries))],
                )
            scenes = Counter(d.scene for d in drafts)
            notes = {
                "voices": len(voices), "evals": len(evals), "needs": len(groups), "cap": cap,
                "selected": len(chosen), "written": len(drafts), "failed": len(failed),
                "story": sum(1 for d in drafts if d.group.has_story),
                "clue": sum(1 for d in drafts if not d.group.has_story),
                "with_issues": sum(1 for d in drafts if d.issues),
                "scenes": dict(scenes), "topics": len(topics),
                # 需求归并的模型输出不合规、按原需求单独成组的原声数
                "merge_fallback": merge_fallback,
                "warning": None if groups else "没有故事级、线索级的原声，这个研究出不了 idea；话题小结仍可在 Idea 页底部看。",
            }
            await conn.execute(
                "UPDATE studies SET card_count=%s, "
                "stage_notes = stage_notes || jsonb_build_object('write_idea', %s::jsonb) WHERE id=%s",
                (len(drafts), json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 写 idea 完成：%s", study_id, notes)
    return notes


async def _insert_idea(conn, study_id: int, short_no: int, d: IdeaDraft, seen_idents: dict[str, int]) -> None:
    g, f = d.group, d.fields
    main = g.main
    ident = unique_ident(f"i|{main.stable_key}", seen_idents)
    dates = [v.post_time for v in g.voices if v.post_time]
    theme = Counter(v.theme for v in g.voices).most_common(1)[0][0]
    cur = await conn.execute(
        """
        INSERT INTO cards
          (study_id, short_no, card_no, theme, point, polarity, direction,
           market, positioning, main_scene, sub_scene, stage, main_role, main_seat, other_roles, other_seats,
           story, pain, insight, feature_logic, title, source, value_theme, user_value,
           card_type, product_subcategory, product_family, category,
           review_count, owner_count, point_owner_count, counter_count, no_scene_count, scene_note,
           first_post, last_post, issues, ident,
           kind, need, solutions, draft, agent_direction, evidence_level, also_scenes, main_review_id, eval_count)
        VALUES (%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s, %s,%s,%s,%s,%s,%s, %s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING id
        """,
        (
            study_id, short_no, f"R2S-{study_id}-{short_no:02d}", theme, None, main.polarity, main.direction,
            f["market"], f["positioning"], f["mainScene"], None, None, f["mainRole"],
            f["mainSeat"], f["otherRoles"], f["otherSeats"], f["story"], f["pain"], f["insight"],
            f["featureLogic"], f["title"], f["source"], f["valueTheme"], None,
            f["type"], f["productSubcategory"], f["productFamily"], d.category,
            len(g.reviews), len(g.owners), 0, 0, 0, json.dumps({}),
            min(dates) if dates else None, max(dates) if dates else None,
            json.dumps(d.issues, ensure_ascii=False), ident,
            "idea", d.need, json.dumps(d.solutions, ensure_ascii=False), json.dumps(d.draft, ensure_ascii=False),
            d.direction, "story" if g.has_story else "clue", json.dumps(d.also, ensure_ascii=False), main.review_id,
            len({e.review_id for e in g.evals}),
        ),
    )
    card_id = (await cur.fetchone())[0]

    owners: dict[str, set[str]] = defaultdict(set)
    reviews: dict[str, set[int]] = defaultdict(set)
    evidence: list[tuple[int, int, str, str, int]] = []
    for v in g.voices:
        for key, _, _ in NODE_SPECS[:3]:
            nid = v.quote_nodes.get(key)
            if nid:
                evidence.append((card_id, nid, key, "support", v.review_id))
                owners[key].add(v.owner)
                reviews[key].add(v.review_id)
        for n in v.nodes:
            if n.role == "体验":
                evidence.append((card_id, n.id, "exp", "support", v.review_id))
                owners["exp"].add(v.owner)
                reviews["exp"].add(v.review_id)
    for e in g.evals:
        for n in e.nodes:
            if n.role == "体验":
                evidence.append((card_id, n.id, EVAL_NODE[0], "evaluation", e.review_id))
                owners[EVAL_NODE[0]].add(e.owner)
                reviews[EVAL_NODE[0]].add(e.review_id)
    texts = {"moment": (d.draft.get("when") or {}).get("text"), "stuck": (d.draft.get("stuck") or {}).get("text"),
             "cope": (d.draft.get("cope") or {}).get("text"), "exp": main.exp_quote, "eval": "也支持这一点的评价"}
    async with conn.cursor() as c:
        node_rows = [
            (card_id, key, role, label, texts.get(key) or label, len(owners[key]), len(reviews[key]), order)
            for order, (key, role, label) in enumerate([*NODE_SPECS, EVAL_NODE]) if owners.get(key)
        ]
        await c.executemany(
            "INSERT INTO card_nodes (card_id, node_key, role, label, text, owner_count, review_count, sort_order) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            node_rows,
        )
        # 同一个原文节点只记一次：时刻、卡在哪、怎么变通优先于"原话"
        await c.executemany(
            "INSERT INTO card_evidence (card_id, experience_node_id, node_key, kind, review_id) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            evidence,
        )
        vehicles: dict[int, dict[str, set]] = defaultdict(lambda: {"reviews": set(), "owners": set()})
        for v in g.voices:
            vehicles[v.series_id]["reviews"].add(v.review_id)
            vehicles[v.series_id]["owners"].add(v.owner)
        await c.executemany(
            "INSERT INTO card_vehicles (card_id, series_id, review_count, owner_count) VALUES (%s,%s,%s,%s)",
            [(card_id, sid, len(x["reviews"]), len(x["owners"])) for sid, x in vehicles.items()],
        )
