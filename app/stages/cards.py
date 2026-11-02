"""写卡（PLAN §6.4–§6.7，v4.8）。

一张卡 = 同一主题、同一要点、同一体验方向的一组体验在某个场景版本下的集合。
1. 门槛：按"主题 × 要点 × 方向"数车主，达到 max(最少车主数, 范围内车主 × 最低占比) 才出卡。
   场景不是门槛：没说明场景的体验同样算数（v4.8 前它们一开始就出局，外观、车机这类话题因此一张卡都没有）。
2. 拆场景版本：车主数也达到门槛的场景单元单独成卡；其余（没说明场景的、场景零散的）合成一张"场景未说明"的卡，
   车主数同样要达到门槛。每张卡都不低于门槛，每个达到门槛的要点至少一张卡。
3. 数量按证据定，不设正负、定位、阶段配额（§6.6）；超过上限时先保证每个要点一张，再按车主数补其余版本。
4. 写卡："写卡"角色按受控词表生成；代码校验枚举、父子关系、段落引用、车型名；
   "校验"角色核对故事里的事实能否在引用的节点里找到。有问题重写一次，仍有问题的记在卡上。
5. 证据：每张卡关联全部支撑引文；同一主题、方向相反的体验记为反向声音；
   原因按提到的车主数排序编号，只有 1 位车主的是孤证（界面据 owner_count 显示）。
"""

from __future__ import annotations

import asyncio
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
from app.llm.config import Settings, param_int
from app.llm.client import BreakerOpen, LlmConfigError
from app.llm.roles import BadOutput, RoleNotConfigured, call_json
from app.taxonomy import (
    INCUBATING_FAMILY, PRODUCT_CATEGORY, Vocab, build_vocab, card_problems, domain_of,
    load_library, positioning_of,
)

logger = logging.getLogger(__name__)

CARD_VERSION = "m5-card-v2"
VERIFY_VERSION = "m5-verify-v1"
MAX_EXPS_IN_PROMPT = 40
MAX_VERIFY_QUOTES = 30  # 校验时每类节点最多给几条原文
DEFAULT_MIN_OWNERS, DEFAULT_MIN_PCT, DEFAULT_CARD_MAX = 3, 1.0, 300

ROLE_KEYS = {"情境": "ctx", "触点": "tp", "体验": "exp", "影响": "imp", "对照": "cmp", "应对": "cope"}
KEY_ROLES = {v: k for k, v in ROLE_KEYS.items()}
NODE_ORDER = ["ctx", "tp", "exp", "r", "imp", "cmp", "cope", "ins"]
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩"
OPPOSITE = {"正向": "负向", "负向": "正向"}
MAIN_ORDER_HINT = ["家庭", "工作", "个人", "通用"]

# 研究车型名之外再查一遍常见品牌，检查多车型卡的故事里有没有写进车型（PLAN §7.2）。
# 理想、大众、小米、红旗、长安、深蓝、坦克也是常用词（"效果不理想""大众化"），只按带型号的写法查。
BRANDS = [
    "问界", "蔚来", "小鹏", "极氪", "仰望", "腾势", "比亚迪", "特斯拉", "智己", "阿维塔",
    "哈弗", "魏牌", "领克", "吉利", "岚图", "极狐", "零跑", "哪吒", "埃安", "广汽",
    "奔驰", "宝马", "奥迪", "保时捷", "迈巴赫", "雷克萨斯", "丰田", "本田", "别克", "凯迪拉克",
    "沃尔沃", "路虎", "揽胜", "林肯", "捷途", "奇瑞", "星途", "方程豹", "享界", "尊界", "智界",
    "理想L", "理想i", "理想MEGA", "大众ID", "小米SU7", "小米YU7", "红旗H", "红旗E",
    "长安启源", "深蓝S", "深蓝G", "坦克300", "坦克400", "坦克500", "坦克700",
]


# ── 数据 ──────────────────────────────────────────────────────────────────────

@dataclass
class Node:
    id: int
    role: str
    text: str
    quote: str


@dataclass
class Exp:
    id: int
    review_id: int
    series_id: int
    series_name: str
    polarity: str
    direction: str
    theme: str
    scene: tuple[str, str, str] | None
    aspect: str
    share_signal: str
    owner: str
    post_time: date | None
    buy_price: str | None
    point: str = ""
    nodes: list[Node] = field(default_factory=list)

    @property
    def point_key(self) -> str:
        """要点；要点归并之前的老研究没有要点，按说法算。"""
        return self.point or self.aspect or self.theme


@dataclass
class Candidate:
    theme: str
    point: str
    direction: str
    scene: tuple[str, str, str] | None  # None = 场景未说明（含零散、不够单独成卡的场景）
    exps: list[Exp]
    point_owners: int = 0  # 同主题、同要点、同方向的车主数（全部场景版本）
    rank: int = 0          # 在同一要点的场景版本里按车主数的名次，0 = 代表卡

    @property
    def owners(self) -> set[str]:
        return {e.owner for e in self.exps}

    @property
    def reviews(self) -> set[int]:
        return {e.review_id for e in self.exps}

    @property
    def positioning(self) -> str:
        return domain_of(self.scene[0]) if self.scene else ""

    def scene_note(self) -> dict[str, Any]:
        """场景未说明的卡：多少位车主没说明场景，另有哪些零散的场景（各几位车主）。"""
        if self.scene is not None:
            return {}
        scattered: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        for e in self.exps:
            if e.scene:
                scattered[e.scene].add(e.owner)
        return {
            "no_scene": len({e.owner for e in self.exps if not e.scene}),
            "scattered": [
                {"main": m, "sub": s, "stage": st, "owners": len(o)}
                for (m, s, st), o in sorted(scattered.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            ],
        }


# ── 门槛、拆卡与上限 ──────────────────────────────────────────────────────────

def bigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text or "")
    return {t[i: i + 2] for i in range(len(t) - 1)} or ({t} if t else set())


def similarity(a: str, b: str) -> float:
    x, y = bigrams(a), bigrams(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def param_float(params: dict[str, str], key: str, default: float) -> float:
    try:
        return float(params.get(key, default))
    except (TypeError, ValueError):
        return default


def owner_threshold(total_owners: int, params: dict[str, str]) -> int:
    """出卡门槛（PLAN §6.6）：max(最少车主数, 范围内车主数 × 最低占比)，默认 max(3, 1%)。"""
    minimum = max(1, param_int(params, "card_min_owners", DEFAULT_MIN_OWNERS))
    pct = max(0.0, param_float(params, "card_min_owner_pct", DEFAULT_MIN_PCT))
    return max(minimum, math.ceil(total_owners * pct / 100 - 1e-9))


def build_cards(exps: list[Exp], threshold: int) -> list[Candidate]:
    """按"主题 × 要点 × 方向"数车主，达到门槛的再拆场景版本（PLAN §6.4 第 5 条）。"""
    groups: dict[tuple[str, str, str], list[Exp]] = defaultdict(list)
    for e in exps:
        groups[(e.theme, e.point_key, e.direction)].append(e)
    cards: list[Candidate] = []
    for (theme, point, direction), members in groups.items():
        owners = {e.owner for e in members}
        if len(owners) < threshold:
            continue
        by_scene: dict[tuple[str, str, str] | None, list[Exp]] = defaultdict(list)
        for e in sorted(members, key=lambda x: x.id):
            by_scene[e.scene].append(e)
        versions: list[Candidate] = []
        rest: list[Exp] = []
        for scene, items in by_scene.items():
            if scene is not None and len({e.owner for e in items}) >= threshold:
                versions.append(Candidate(theme, point, direction, scene, items))
            else:
                rest += items
        # 没说明场景的和零散的场景合成一张；没有场景版本单独成卡时，rest 就是整个要点，必然够门槛
        if rest and len({e.owner for e in rest}) >= threshold:
            versions.append(Candidate(theme, point, direction, None, sorted(rest, key=lambda x: x.id)))
        versions.sort(key=lambda c: (-len(c.owners), c.scene is None, c.scene or ()))
        for rank, c in enumerate(versions):
            c.point_owners, c.rank = len(owners), rank
        cards += versions
    return cards


def apply_cap(cards: list[Candidate], cap: int) -> list[Candidate]:
    """超过上限时先保证每个要点有一张（车主最多的版本），再按车主数补其余场景版本。

    要点多于上限时按主题轮流取：先取每个主题车主最多的要点，再取每个主题的第二个……
    只按车主数取的话，大主题靠后的要点会把小主题的头几个要点挤掉（ES8：外观第 21 个要点挤掉了车机的第 5 个）。
    """
    if len(cards) <= cap:
        return cards
    leads = [c for c in cards if c.rank == 0]
    by_theme: dict[str, list[Candidate]] = defaultdict(list)
    for c in sorted(leads, key=lambda c: (-c.point_owners, c.point, c.direction)):
        by_theme[c.theme].append(c)
    place = {id(c): i for group in by_theme.values() for i, c in enumerate(group)}
    ranked = sorted(leads, key=lambda c: (place[id(c)], -c.point_owners, c.theme, c.point))
    ranked += sorted((c for c in cards if c.rank > 0), key=lambda c: (-len(c.owners), c.theme, c.point))
    return ranked[:cap]


def order_for_numbering(cards: list[Candidate], theme_owners: dict[str, int]) -> list[Candidate]:
    """编号顺序：主题按提及车主数降序；主题内按要点车主数降序，同一要点的场景版本挨着，代表卡在前。"""
    return sorted(cards, key=lambda c: (
        -theme_owners.get(c.theme, 0), c.theme, -c.point_owners, c.point,
        0 if c.direction == "正向" else 1, c.rank,
    ))


# ── 卡片层面的推导 ────────────────────────────────────────────────────────────

BANDS = [
    (10, "经济（10万内）"), (20, "主流（10-20万）"), (30, "中高端（20-30万）"),
    (50, "高端（30-50万）"), (math.inf, "豪华（50万+）"),
]


def price_wan(text: str | None) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*万", text or "")
    return float(m.group(1)) if m else None


def market_of(prices: list[str | None]) -> str:
    """按车主购车价映射价格段，可以多档（占比 ≥15% 的档都列上）；没有价格时为全市场。"""
    bands: Counter[str] = Counter()
    for p in prices:
        v = price_wan(p)
        if v is None:
            continue
        for limit, name in BANDS:
            if v < limit:
                bands[name] += 1
                break
    total = sum(bands.values())
    if not total:
        return "全市场（通用）"
    keep = [name for _, name in BANDS if bands[name] / total >= 0.15]
    return ",".join(keep)


def card_polarity(c: Candidate) -> str:
    counts = Counter(e.polarity for e in c.exps)
    if c.direction == "正向":
        return "值得分享" if counts["值得分享"] >= counts["好评"] else "好评"
    return "不及预期" if counts["不及预期"] >= counts["不满"] else "不满"


def user_value_hint(c: Candidate) -> str:
    owners = len(c.owners)
    level = "高需求" if owners >= 5 else "中需求" if owners >= 2 else "弱需求"
    if c.direction == "负向":
        return f"必备 - {level}" if owners >= 5 else f"期望 - {level}"
    shared = any(e.polarity == "值得分享" or e.share_signal not in ("", "无", None) for e in c.exps)
    return f"魅力 - {level}" if shared else f"期望 - {level}"


def vehicle_rule(c: Candidate) -> tuple[str | None, str]:
    """70% 以上证据来自同一车型时故事里可以写这款车，否则不写任何车型名（PLAN §7.2）。"""
    counts = Counter(e.series_name for e in c.exps)
    name, top = counts.most_common(1)[0]
    dist = "、".join(f"{n} {k} 条" for n, k in counts.most_common())
    if top / len(c.exps) >= 0.7:
        return name, f"证据来自 {dist}：70% 以上来自{name}，故事里可以提到{name}，不要出现其他车型或品牌名。"
    return None, f"证据来自 {dist}：故事、标题、痛点、洞察里都不要出现任何车型名或品牌名。"


def vehicle_names_in(text: str, names: list[str], allowed: str | None) -> list[str]:
    found = []
    for name in names:
        if name and name in text and not (allowed and (name in allowed or allowed.startswith(name))):
            found.append(name)
    return sorted(set(found))


# ── 提示词 ────────────────────────────────────────────────────────────────────

CARD_PROMPT = """\
你是智能座舱场景研究员，把一组车主体验写成一张场景卡（对齐场景库的字段）。

## 输入
- card_type / direction：卡片的体验类型和方向；theme：主题；point：这组体验说的是哪件事（要点）。
- scene：已确定的场景单元（不要改）；为 null 表示车主没有交代具体场景。
- evidence：每条口碑的拆招节点，节点 id 形如 n12，role 是节点角色，quote 是原文引文。
- vehicle_rule：能不能写车型名。user_value_hint：用户价值的参考初值。

## 写作规则
1. 只用给定节点里的事实，不编造、不补全；口碑里没提到的不要写。
2. paragraphs：第一人称 2–3 段，依次是 情境 → 体验与原因 → 期望。
   scene 为 null 时不要编造时间、地点、同行人，改为：遇到了什么、为什么 → 带来的影响、怎么应对或和以前比怎样
   （证据里没有影响、应对、对照节点时，这一段写体验细节，refs 填 exp 和用到的原因）→ 期望；
   证据里有情境节点时可以照实写。每段的 refs 列出它依据的节点键
   （ctx 情境、tp 触点、exp 体验、r1/r2… 原因、imp 影响、cmp 对照、cope 应对）。
   除最后的期望段外每段至少引用 1 个节点；期望段没有直接证据时 refs 为空。不要在段落里写标题。
3. title：不超过 16 个字，点明场景（有的话）和体验，例如"长途带娃路上的冷饮与温水""车机开机要等好几秒"。
4. pain：负向卡写痛点；正向卡写期望（车主看重、希望延续或推广的体验），有对照证据时补一句以前的麻烦。
5. insight：一句话需求洞察（由节点推导）。featureLogic：产品卡写功能逻辑，概念卡写概念介绍，一两句。
6. breakdown：
   - ctx / tp / exp / imp / cmp / cope：各用一句话概括这类节点，ids 列出归入它的节点（只能放同角色的节点）；没有这类节点就省略。
   - reasons：把意思相同的"原因"节点归成一组，每组一句话概括；每个原因节点只放进一组，尽量全部归组。
     段落 refs 里的 r1、r2… 按 reasons 的顺序编号。
7. 枚举字段只能从下面的列表里选，原样照抄（包括空格）。多个值用英文逗号连接、不加空格；没有就填"无"。
   - mainRole（主要角色）：{main_roles}。看不出车主属于哪类人时用"车主 - 通用"。
   - mainSeat / otherSeats（位置）：{seats}
   - otherRoles（其他角色）：{other_roles}
   - valueTheme（价值主题）：{value_themes}
   - userValue（用户价值）：{user_values}
   角色、位置要有情境证据；没有证据时 otherRoles、otherSeats 填"无"。
8. type：需求能对上下面"现有产品"中的某一个时填"产品"，productSubcategory 填该产品名（原样）；
   否则填"概念"，productSubcategory 写一个简短的概念名（可以沿用"已有概念"），conceptCategory 从 {concept_categories} 里选。
   现有产品（产品名：功能逻辑）：
{products}
   已有概念：{concepts}

## 输出（只输出 JSON）
{{
  "title": "…",
  "paragraphs": [{{"text": "…", "refs": ["ctx", "exp"]}}, {{"text": "…", "refs": ["r1", "cope"]}}, {{"text": "…", "refs": []}}],
  "pain": "…", "insight": "…", "featureLogic": "…",
  "breakdown": {{"ctx": {{"text": "…", "ids": ["n1"]}}, "exp": {{"text": "…", "ids": ["n2"]}},
                 "reasons": [{{"text": "…", "ids": ["n3", "n7"]}}]}},
  "mainRole": "…", "mainSeat": "…", "otherRoles": "…", "otherSeats": "…",
  "valueTheme": "…", "userValue": "…",
  "type": "概念", "productSubcategory": "…", "conceptCategory": "…"
}}
"""

VERIFY_PROMPT = """\
你是场景卡审核员。逐段核对用户故事：每段里写到的事实，是否都能在它引用的证据（节点概括和原文引文）中找到。

- 期望段（refs 为空）可以是由证据推导的期望，但不能写出证据里没有的具体事实。
- 按 vehicle_rule 检查车型名。
- 只挑真正的问题：措辞不同但意思有证据的，不算问题。

只输出 JSON：{"ok": true, "problems": []} 或 {"ok": false, "problems": ["第2段：'…' 在引用的证据里找不到"]}
"""


def card_prompt(vocab: Vocab) -> str:
    products = "\n".join(f"   - {name}：{p['logic'][:40]}" for name, p in vocab.products.items())
    return CARD_PROMPT.format(
        main_roles="、".join(vocab.main_roles),
        seats="、".join(vocab.seats),
        other_roles="、".join(vocab.other_roles),
        value_themes="、".join(vocab.value_themes),
        user_values="、".join(vocab.user_values),
        concept_categories="、".join(vocab.concept_categories),
        products=products,
        concepts="、".join(vocab.concept_names),
    )


# ── 单张卡 ────────────────────────────────────────────────────────────────────

@dataclass
class Draft:
    cand: Candidate
    fields: dict[str, Any]          # 场景库字段名
    category: str
    nodes: list[dict[str, Any]]     # [{key, role, label, text, ids}]
    paragraphs: list[dict[str, Any]]  # [{text, refs}]
    issues: list[str]


def node_sort_key(node: dict[str, Any]) -> tuple[int, int]:
    """拆招链顺序：情境 触点 体验 原因①② … 影响 对照 应对 洞察。"""
    m = re.fullmatch(r"r(\d+)", node["key"])
    if m:
        return NODE_ORDER.index("r"), int(m.group(1))
    return NODE_ORDER.index(node["key"]), 0


def _prompt_evidence(c: Candidate) -> tuple[list[dict[str, Any]], dict[str, Node]]:
    """挑最多 MAX_EXPS_IN_PROMPT 条体验给模型看（节点多的优先），返回 (evidence, 短 id → 节点)。"""
    shown = sorted(c.exps, key=lambda e: (-len(e.nodes), e.id))[:MAX_EXPS_IN_PROMPT]
    by_review: dict[int, dict[str, Any]] = {}
    ids: dict[str, Node] = {}
    for e in shown:
        entry = by_review.setdefault(e.review_id, {"review": len(by_review) + 1, "vehicle": e.series_name, "nodes": []})
        for n in e.nodes:
            short = f"n{len(ids) + 1}"
            ids[short] = n
            entry["nodes"].append({"id": short, "role": n.role, "text": n.text, "quote": n.quote[:120]})
    return list(by_review.values()), ids


def _validate_card_shape(data: Any) -> None:
    if not isinstance(data, dict):
        raise BadOutput("输出不是对象")
    if not isinstance(data.get("paragraphs"), list) or not data.get("title"):
        raise BadOutput("缺少 title 或 paragraphs")


def _assemble(c: Candidate, data: dict[str, Any], short_ids: dict[str, Node], vocab: Vocab,
              vehicle_names: list[str]) -> Draft:
    """把模型输出整理成卡：节点归属以代码为准，模型只提供概括和原因分组。"""
    all_nodes = [n for e in c.exps for n in e.nodes]
    owner_of = {n.id: e.owner for e in c.exps for n in e.nodes}
    review_of = {n.id: e.review_id for e in c.exps for n in e.nodes}
    breakdown = data.get("breakdown") if isinstance(data.get("breakdown"), dict) else {}

    nodes: list[dict[str, Any]] = []
    for role, key in ROLE_KEYS.items():
        members = [n for n in all_nodes if n.role == role]
        if not members:
            continue
        summary = breakdown.get(key) if isinstance(breakdown.get(key), dict) else {}
        text = str(summary.get("text") or "").strip() or Counter(n.text for n in members).most_common(1)[0][0]
        nodes.append({"key": key, "role": role, "label": role, "text": text, "ids": [n.id for n in members]})

    # 原因：按模型的分组；没分到组的原因节点并入最像的组，没有像的就自成一组
    reason_nodes = [n for n in all_nodes if n.role == "原因"]
    groups: list[dict[str, Any]] = []
    used: set[int] = set()
    for g in breakdown.get("reasons") or []:
        if not isinstance(g, dict):
            groups.append({"text": "", "ids": []})
            continue
        members = []
        for sid in g.get("ids") or []:
            n = short_ids.get(str(sid))
            if n and n.role == "原因" and n.id not in used:
                members.append(n.id)
                used.add(n.id)
        groups.append({"text": str(g.get("text") or "").strip(), "ids": members})
    llm_order = list(range(len(groups)))
    for n in reason_nodes:
        if n.id in used:
            continue
        best, score = None, 0.0
        for g in groups:
            if g["ids"]:
                s = max(similarity(n.text, g["text"]), similarity(n.quote, g["text"]))
                if s > score:
                    best, score = g, s
        if best is not None and score >= 0.2:
            best["ids"].append(n.id)
        else:
            groups.append({"text": n.text, "ids": [n.id]})
        used.add(n.id)
    for g in groups:
        if g["ids"] and not g["text"]:
            g["text"] = next(n.text for n in reason_nodes if n.id == g["ids"][0])

    def owners(ids: list[int]) -> int:
        return len({owner_of[i] for i in ids})

    ranked = sorted(
        [(i, g) for i, g in enumerate(groups) if g["ids"]],
        key=lambda x: (-owners(x[1]["ids"]), -len({review_of[i] for i in x[1]["ids"]}), x[0]),
    )
    remap: dict[str, str] = {}
    for new_no, (old_index, g) in enumerate(ranked, 1):
        key = f"r{new_no}"
        if old_index in llm_order:
            remap[f"r{old_index + 1}"] = key
        label = "原因" + (CIRCLED[new_no - 1] if new_no <= len(CIRCLED) else str(new_no))
        nodes.append({"key": key, "role": "原因", "label": label, "text": g["text"], "ids": g["ids"]})

    insight = str(data.get("insight") or "").strip()
    if insight:
        nodes.append({"key": "ins", "role": "洞察", "label": "洞察", "text": insight, "ids": []})
    nodes.sort(key=node_sort_key)

    valid_keys = {n["key"] for n in nodes if n["ids"]}
    paragraphs = []
    for p in data.get("paragraphs") or []:
        if not isinstance(p, dict):
            continue
        text = re.sub(r"\n{2,}", "\n", str(p.get("text") or "").strip())
        if not text:
            continue
        refs: list[str] = []
        for r in p.get("refs") or []:
            r = str(r)
            if re.fullmatch(r"r\d+", r):
                r = remap.get(r, "")  # 模型的原因编号换成按车主数排序后的编号；指向空组的丢掉
            if r in valid_keys and r not in refs:
                refs.append(r)
        paragraphs.append({"text": text, "refs": refs})

    title = re.sub(r"[\[\]【】]", "", str(data.get("title") or "")).strip()
    main, sub, stage = c.scene or ("", "", "")
    card_type = data.get("type") if data.get("type") in ("产品", "概念") else "概念"
    subcat = str(data.get("productSubcategory") or "").strip()
    if card_type == "产品":
        family = vocab.products.get(subcat, {}).get("family", "")
        category = PRODUCT_CATEGORY
    else:
        family = INCUBATING_FAMILY
        cc = str(data.get("conceptCategory") or "")
        category = cc if cc in vocab.concept_categories else ""
    fields = {
        "market": market_of(list({e.review_id: e.buy_price for e in c.exps}.values())),
        "positioning": positioning_of(main) if main else "",
        "mainScene": main, "subScene": sub, "stage": stage,
        "mainRole": str(data.get("mainRole") or "").strip(),
        "mainSeat": str(data.get("mainSeat") or "").strip(),
        "otherRoles": re.sub(r"\s*[,，、]\s*", ",", str(data.get("otherRoles") or "").strip()),
        "otherSeats": re.sub(r"\s*[,，、]\s*", ",", str(data.get("otherSeats") or "").strip()),
        "story": f"[{title}]\n\n" + "\n\n".join(p["text"] for p in paragraphs),
        "pain": str(data.get("pain") or "").strip(),
        "insight": insight,
        "featureLogic": str(data.get("featureLogic") or "").strip(),
        "title": title,
        "source": "社区论坛",
        "valueTheme": str(data.get("valueTheme") or "").strip(),
        "userValue": str(data.get("userValue") or "").strip(),
        "type": card_type,
        "productSubcategory": subcat,
        "productFamily": family,
    }

    issues = card_problems(fields, vocab)
    if card_type == "概念" and not category:
        issues.append("概念类别不在飞书类别里")
    if not title:
        issues.append("标题为空")
    elif len(title) > 20:
        issues.append(f"标题超过 20 个字：{title}")
    if not 2 <= len(paragraphs) <= 3:
        issues.append(f"故事应为 2–3 段，现在是 {len(paragraphs)} 段")
    for i, p in enumerate(paragraphs[:-1], 1):
        if not p["refs"]:
            issues.append(f"第{i}段没有引用任何节点")
    allowed, _ = vehicle_rule(c)
    text_all = " ".join([title, fields["story"], fields["pain"], fields["insight"]])
    bad_names = vehicle_names_in(text_all, vehicle_names, allowed)
    if bad_names:
        issues.append("出现了不该写的车型或品牌名：" + "、".join(bad_names))
    if not any(n["key"] == "exp" for n in nodes):
        issues.append("没有体验节点")
    return Draft(c, fields, category, nodes, paragraphs, issues)


def _verify_payload(d: Draft, nodes_by_id: dict[int, Node], shown: set[int]) -> dict[str, Any]:
    """校验看的原文要和写卡时模型看到的一样（shown）：卡大时（一个要点几百位车主）
    只取每类节点的前几条，校验模型会把写卡依据的原文当成"找不到"。"""
    evidence = {}
    for n in d.nodes:
        if not n["ids"]:
            continue
        seen = [i for i in n["ids"] if i in shown] or n["ids"]
        evidence[n["key"]] = {
            "label": n["label"], "summary": n["text"],
            "quotes": [nodes_by_id[i].quote[:200] for i in seen[:MAX_VERIFY_QUOTES]],
        }
    return {
        "paragraphs": [{"no": i + 1, "text": p["text"], "refs": p["refs"]} for i, p in enumerate(d.paragraphs)],
        "evidence": evidence,
        "vehicle_rule": vehicle_rule(d.cand)[1],
    }


async def write_one(
    c: Candidate, settings: Settings, vocab: Vocab, vehicle_names: list[str], semaphore,
) -> Draft:
    evidence, short_ids = _prompt_evidence(c)
    nodes_by_id = {n.id: n for e in c.exps for n in e.nodes}
    shown = {n.id for n in short_ids.values()}
    _, rule = vehicle_rule(c)
    scene = None
    if c.scene:
        scene = {"positioning": positioning_of(c.scene[0]), "mainScene": c.scene[0],
                 "subScene": c.scene[1], "stage": c.scene[2]}
    payload = {
        "card_type": card_polarity(c), "direction": c.direction, "theme": c.theme, "point": c.point,
        "scene": scene, "vehicle_rule": rule, "user_value_hint": user_value_hint(c),
        "evidence": evidence,
    }
    messages = [
        {"role": "system", "content": card_prompt(vocab)},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    draft: Draft | None = None
    for attempt in range(2):
        data, _ = await call_json(
            settings, "write_card", messages, prompt_version=CARD_VERSION,
            semaphore=semaphore, validate=_validate_card_shape,
        )
        draft = _assemble(c, data, short_ids, vocab, vehicle_names)
        problems = list(draft.issues)
        try:
            verdict, _ = await call_json(
                settings, "verify",
                [{"role": "system", "content": VERIFY_PROMPT},
                 {"role": "user", "content": json.dumps(_verify_payload(draft, nodes_by_id, shown), ensure_ascii=False)}],
                prompt_version=VERIFY_VERSION, semaphore=semaphore,
            )
            if isinstance(verdict, dict) and verdict.get("ok") is False:
                problems += [str(p) for p in verdict.get("problems") or []][:5]
        except Exception as exc:
            logger.warning("校验调用失败，跳过事实核对：%s", exc)
        draft.issues = problems
        if not problems or attempt == 1:
            break
        messages = messages + [
            {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
            {"role": "user", "content": "请修正以下问题后重新输出完整 JSON：\n- " + "\n- ".join(problems)},
        ]
    assert draft is not None
    return draft


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def _load(conn, study_id: int) -> list[Exp]:
    cur = await conn.execute(
        """
        SELECT e.id, e.review_id, e.series_id, s.name, e.polarity, e.direction, e.theme,
               e.main_scene, e.sub_scene, e.stage, coalesce(e.aspect, ''), coalesce(e.share_signal, '无'),
               coalesce(r.author_id, r.username, 'review:' || r.id), r.post_time, r.buy_price,
               coalesce(e.point, '')
        FROM experiences e
        JOIN reviews r ON r.id = e.review_id
        JOIN series s ON s.id = e.series_id
        WHERE e.study_id = %s AND e.theme IS NOT NULL
        ORDER BY e.id
        """,
        (study_id,),
    )
    exps = {}
    for row in await cur.fetchall():
        scene = (row[7], row[8], row[9]) if row[7] else None
        exps[row[0]] = Exp(row[0], row[1], row[2], row[3], row[4], row[5], row[6], scene,
                           row[10], row[11], row[12], row[13], row[14], point=row[15])
    cur = await conn.execute(
        """
        SELECT n.id, n.experience_id, n.role, n.text, n.quote FROM experience_nodes n
        JOIN experiences e ON e.id = n.experience_id WHERE e.study_id = %s ORDER BY n.id
        """,
        (study_id,),
    )
    for nid, exp_id, role, text, quote in await cur.fetchall():
        if exp_id in exps:
            exps[exp_id].nodes.append(Node(nid, role, text, quote))
    return list(exps.values())


async def run_write_cards(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        exps = await _load(conn, study_id)
        library, _ = await load_library(conn)
        cur = await conn.execute(
            "SELECT DISTINCT s.name, coalesce(s.brand, '') FROM series s "
            "JOIN studies st ON s.id = ANY(st.series_ids) WHERE st.id = %s",
            (study_id,),
        )
        study_series = await cur.fetchall()
    vocab = build_vocab(library)
    vehicle_names = sorted({n for row in study_series for n in row if n} | set(BRANDS), key=len, reverse=True)

    total_owners = len({e.owner for e in exps})
    threshold = owner_threshold(total_owners, settings.params)
    cap = max(1, param_int(settings.params, "card_max", DEFAULT_CARD_MAX))
    theme_owners: dict[str, set[str]] = defaultdict(set)
    for e in exps:
        theme_owners[e.theme].add(e.owner)

    built = build_cards(exps, threshold)
    chosen = order_for_numbering(apply_cap(built, cap), {t: len(o) for t, o in theme_owners.items()})

    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    results = await gather_limited(
        (write_one(c, settings, vocab, vehicle_names, semaphore) for c in chosen), limit, return_exceptions=True,
    )
    drafts = [r for r in results if isinstance(r, Draft)]
    failed = [r for r in results if not isinstance(r, Draft)]
    for r in failed:
        # 熔断、Key 不对、角色没配：交给任务循环等待后重来（写好的卡在缓存里），不能当成个别卡写失败
        if isinstance(r, (BreakerOpen, LlmConfigError, RoleNotConfigured)):
            raise r
    if chosen and len(failed) > 0.2 * len(chosen):
        # 大面积失败多半是模型服务出了问题：整个任务重试（已写好的卡在缓存里，不会重复调用）
        raise RuntimeError(f"{len(failed)}/{len(chosen)} 张卡写卡失败，例如：{failed[0]}")

    # 反向声音；同一要点、同一方向里没说明场景的口碑
    by_theme_dir: dict[tuple[str, str], list[Exp]] = defaultdict(list)
    no_scene_reviews: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for e in exps:
        by_theme_dir[(e.theme, e.direction)].append(e)
        if not e.scene:
            no_scene_reviews[(e.theme, e.point_key, e.direction)].add(e.review_id)

    points = {(c.theme, c.point, c.direction) for c in built}
    async with await aconnect() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM cards WHERE study_id=%s", (study_id,))
            for short_no, d in enumerate(drafts, 1):
                await _insert_card(conn, study_id, short_no, d, by_theme_dir, no_scene_reviews)
            notes = {
                "owners": total_owners, "threshold": threshold, "cap": cap,
                "points": len(points), "versions": len(built), "selected": len(chosen),
                "written": len(drafts), "failed": len(failed),
                "no_scene": sum(1 for d in drafts if d.cand.scene is None),
                "with_issues": sum(1 for d in drafts if d.issues),
                "warning": _warning(threshold, len(points), len(built), len(chosen), exps),
            }
            await conn.execute(
                "UPDATE studies SET card_count=%s, "
                "stage_notes = stage_notes || jsonb_build_object('write_card', %s::jsonb) WHERE id=%s",
                (len(drafts), json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 写卡完成：%s", study_id, notes)
    return notes


def _warning(threshold: int, n_points: int, n_built: int, n_chosen: int, exps: list[Exp]) -> str | None:
    if not n_points:
        reviews = len({e.review_id for e in exps})
        return (
            f"{reviews} 条口碑里没有哪个要点达到出卡门槛（{threshold} 位车主）。"
            "可以放宽口碑时间范围、加竞品车型或小红书来源补充证据，各主题的要点仍可在主题总览里看。"
        )
    if n_chosen < n_built and n_points > n_chosen:
        return (
            f"{n_points} 个要点达到门槛（共 {n_built} 个场景版本），超过单次上限 {n_chosen} 张："
            f"按主题轮流取（先取每个主题车主最多的要点），写了 {n_chosen} 个要点各一张，其余要点没写卡，在主题总览里能看到。"
            "可以在设置页调高出卡门槛或上限。"
        )
    if n_chosen < n_built:
        return (
            f"达到门槛的场景版本共 {n_built} 个，超过单次上限，只写了 {n_chosen} 张："
            "每个要点都写了车主最多的一张，其余场景版本按车主数取。上限可在设置页调整。"
        )
    return None


async def _insert_card(conn, study_id: int, short_no: int, d: Draft,
                       by_theme_dir: dict[tuple[str, str], list[Exp]],
                       no_scene_reviews: dict[tuple[str, str, str], set[int]]) -> None:
    c, f = d.cand, d.fields
    support_reviews = c.reviews
    counter_exps = by_theme_dir.get((c.theme, OPPOSITE[c.direction]), [])
    counter_reviews = {e.review_id for e in counter_exps}
    dates = [e.post_time for e in c.exps if e.post_time]
    cur = await conn.execute(
        """
        INSERT INTO cards
          (study_id, short_no, card_no, theme, point, polarity, direction,
           market, positioning, main_scene, sub_scene, stage, main_role, main_seat, other_roles, other_seats,
           story, pain, insight, feature_logic, title, source, value_theme, user_value,
           card_type, product_subcategory, product_family, category,
           review_count, owner_count, point_owner_count, counter_count, no_scene_count, scene_note,
           first_post, last_post, issues)
        VALUES (%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s, %s,%s,%s,%s,%s,%s, %s,%s,%s)
        RETURNING id
        """,
        (
            study_id, short_no, f"R2S-{study_id}-{short_no:02d}", c.theme, c.point, card_polarity(c), c.direction,
            f["market"], f["positioning"] or None, f["mainScene"] or None, f["subScene"] or None,
            f["stage"] or None, f["mainRole"],
            f["mainSeat"], f["otherRoles"], f["otherSeats"], f["story"], f["pain"], f["insight"],
            f["featureLogic"], f["title"], f["source"], f["valueTheme"], f["userValue"],
            f["type"], f["productSubcategory"], f["productFamily"], d.category,
            len(support_reviews), len(c.owners), c.point_owners, len(counter_reviews),
            len(no_scene_reviews.get((c.theme, c.point, c.direction), set()) - support_reviews),
            json.dumps(c.scene_note(), ensure_ascii=False),
            min(dates) if dates else None, max(dates) if dates else None,
            json.dumps(d.issues, ensure_ascii=False),
        ),
    )
    card_id = (await cur.fetchone())[0]

    owner_of = {n.id: e.owner for e in c.exps for n in e.nodes}
    review_of = {n.id: e.review_id for e in c.exps for n in e.nodes}
    evidence_rows = []
    async with conn.cursor() as cur2:
        node_rows = []
        for order, n in enumerate(d.nodes):
            node_rows.append((
                card_id, n["key"], n["role"], n["label"], n["text"],
                len({owner_of[i] for i in n["ids"]}), len({review_of[i] for i in n["ids"]}), order,
            ))
            evidence_rows += [(card_id, i, n["key"], "support", review_of[i]) for i in n["ids"]]
        await cur2.executemany(
            "INSERT INTO card_nodes (card_id, node_key, role, label, text, owner_count, review_count, sort_order) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            node_rows,
        )
        evidence_rows += [(card_id, n.id, "counter", "counter", e.review_id) for e in counter_exps for n in e.nodes]
        await cur2.executemany(
            "INSERT INTO card_evidence (card_id, experience_node_id, node_key, kind, review_id) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            evidence_rows,
        )
        vehicles: dict[int, dict[str, set]] = defaultdict(lambda: {"reviews": set(), "owners": set()})
        for e in c.exps:
            vehicles[e.series_id]["reviews"].add(e.review_id)
            vehicles[e.series_id]["owners"].add(e.owner)
        await cur2.executemany(
            "INSERT INTO card_vehicles (card_id, series_id, review_count, owner_count) VALUES (%s,%s,%s,%s)",
            [(card_id, sid, len(v["reviews"]), len(v["owners"])) for sid, v in vehicles.items()],
        )
        await cur2.executemany(
            "INSERT INTO story_refs (card_id, para_no, node_keys) VALUES (%s,%s,%s)",
            [(card_id, i, p["refs"]) for i, p in enumerate(d.paragraphs)],
        )
