"""原声：范围与分级（PLAN §6.9 v4.15，标准见 docs/changes/第0步-声音分级标准.md）。

每个出 idea 的研究在"主题与用车场景"之后多这一道判断。按口碑分批，模型读整条口碑（全部分段；小红书是标题和正文）
和这条口碑的全部体验，给每条体验判两件事：

1. 是不是座舱里的事。范围外的五类：买车提车售后、外观设计、品质故障、补能站服务、智驾表现。
   配置本身不算，但它在某个用车时刻给人留下的状态算（"座椅太硬"按"长途疲劳需要缓解"判）；
   故障和品质问题修好就没了，哪怕场景很好也算范围外。
2. 等级：故事级 / 线索级 / 评价级。续航电耗本身、同车人晕车、只有一句情绪的，都是评价级。

故事级、线索级另取三句原话（时刻、卡在哪、现在的办法）和一句话需求。原话由程序逐字核对，核对不上的不用；
判成故事级却一句原话都核对不上的，降为线索级。原话挂成这条体验的节点（和已有节点是同一段原文时直接用那个节点），
idea 的草稿和原文高亮都靠它。

判断规则改了要用真实模型重考用户标的 74 条（app/voice_eval.py），否则 tests/test_voice_rules.py 报错。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from app.aio import gather_limited
from app.db import aconnect
from app.llm.client import LlmConfigError, LlmError
from app.llm.config import Settings, param_int
from app.llm.roles import BadOutput, Truncated, call_json
from app.stages.quotes import QuoteLocator

logger = logging.getLogger(__name__)

VOICE_VERSION = "v415-voice-v1"
VOICE_BATCH_CHARS = 6000   # 一次送几条口碑：原文合计不超过这么多字
VOICE_BATCH_EXPS = 20      # 且体验合计不超过这么多条（每条要写需求和三句原话，输出比判场景长）
VOICE_MAX_TOKENS = 8192
MAX_QUOTE_CHARS = 80       # 原话要的是"一句"，太长的不认（提示词要求不超过 60 字）
MAX_RELATED = 6

IN_SCOPE, OUT_OF_SCOPE = "座舱", "范围外"
OUT_REASONS = ("买车提车售后", "外观设计", "品质故障", "补能站服务", "智驾表现")
STORY, CLUE, EVALUATION = "故事级", "线索级", "评价级"
LEVELS = (STORY, CLUE, EVALUATION)
RELATED_ORDER = ("情境", "影响", "应对", "原因", "对照", "触点", "体验")
# 原话挂成节点时用的角色：和已有节点重合就用那个节点
QUOTE_ROLES = {"moment": "情境", "stuck": "影响", "cope": "应对"}

VOICE_PROMPT = """\
你是智能座舱场景研究员，服务一家智能座舱模型端的策略公司。我们和主机厂聊的是座舱里的场景：座舱能感知什么、
怎么和人交互、怎么调节车内环境、怎么调用车控、怎么提供内容和服务、怎么管理车里的物品和空间。
主机厂的后市场、外观设计、配置和供应商选择，我们都不涉及。

下面是若干条车主口碑（或小红书笔记）：每条有全部原文分段（sections），以及从中抽出的体验（experiences）。
每条体验给了"体验"原句（experience），related 是同一条体验的其他原句（情境、影响、应对、原因等）。
请对每条体验判断两件事，并取出原话。

## 第一关：是不是座舱里的事（scope）
范围外：scope 填"范围外"，out_reason 填下面五类之一（名称原样照抄）：
- 买车提车售后：买车、订车、提车、等车、交付、价格优惠、落地价、销售和客服、售后维修、保养、4S 店、选哪款车、上牌限号
- 外观设计：外观造型、颜色车漆、改色贴膜、轮毂、车标、车灯和大灯本身好不好看；外观被夸"有面子、回头率高"也算这一类。
  尾翼、底盘、尾门这些部件的功能好不好用、在什么路况天气下用得上，不算外观设计，按座舱里的事判
- 品质故障：异响、异味和新车气味、做工瑕疵、轮胎鼓包爆胎、变速箱顿挫，以及某个配置难用、卡顿、死机、失灵——修好就没了的问题
- 补能站服务：换电站、充电站本身的排队、覆盖、价格、服务
- 智驾表现：辅助驾驶、自动泊车、车道保持这些驾驶表现的好坏（涉及座舱怎么和人沟通的除外，比如接管提醒让人紧张）

座舱里的事：scope 填"座舱"。车主在某个用车时刻的状态和需要——累、烦、冷热、紧张、无聊、不方便、
想照顾同车的人、想办成某件事——座舱能感知、调节、帮忙或陪伴的。
关键：配置本身不是我们的事，但它在某个用车时刻给人留下的状态是我们的事：
- "运动座椅偏硬，开几个小时高速下来腰背发酸" → 座舱（长途疲劳需要缓解），不是在评座椅软硬
- "一上高速车里风噪胎噪很吵" → 座舱（噪音影响心情，需要降噪和缓解）
- "后备箱放不下，每次装行李都得把后排放倒" → 座舱（车里物品和空间怎么安排）
- "下大雪的山路上升高底盘很管用" → 座舱（坏路时在座舱里怎么调用车辆功能）
- "夏天出门前用手机提前开空调" → 座舱（出门前把车准备好）
反过来，故障和品质问题修好就没了，留不下持续的需求：哪怕车主交代了很好的场景（"接领导时车机突然死机"），
也算范围外（品质故障）。
续航、电耗、油耗、能耗本身不是范围外：scope 填"座舱"，等级是评价级（它们会汇成话题小结）。
哪怕车主讲了某次出差、长途时电量不够的焦虑，也还是评价级；只有车主自己说了希望车帮他做什么
（比如"要是能提前帮我算好在哪充电就好了"），才往上走。

## 第二关：等级（level），只给"座舱"的体验判；"范围外"的 level 填 null
先看是不是评价级。下面这些都是评价级：
1. 只是对车的一个评价或态度，引不出一个新的座舱需求（"空间够用""开出去很有面子""油耗能接受"）。
2. 续航、电耗、油耗本身的好坏，哪怕讲了某次出差、长途时电量不够的焦虑（除非车主自己说了希望车帮他做什么）。
3. 同车的人晕车。
4. 只有一句情绪、没有时刻和细节的（"堵车很烦"）；抱怨的是车外的事（堵车、限号、路况本身），
   没说在车里怎么难受、需要什么的，哪怕车主说了怎么躲开（"只好错开高峰"）。
5. 只抱怨车身尺寸大、不好停车，没讲具体是哪一次、也没说车主怎么应付的。
6. 已经被满足的好评：夸空间大、座椅舒服、车子体面有档次、客户坐了都说好、接送客户很舒服、签单率变高、
   谈生意顺利，夸语音助手、屏幕、音乐互动让人心情好——没有讲具体的某一次经历，没有车主自己动手的办法，
   也没说哪里还不够（"后排很宽敞，来访的客户坐了都说好""公司接待用这台车，客户都很满意""听歌时屏幕跟着节奏动，下班听着挺解压"）。

不是评价级的，再分：
- 故事级：有具体的时刻或场合（哪一次、做什么的时候、和谁、去哪），看得出车主想办成什么或处在什么状态，
  并且说了卡在哪，或者他现在怎么办（自己变通、自己动手操作、或者直接说希望有什么功能）。好评、差评都可以。
  好评要进故事级，得有具体的某一次经历（和谁、去哪、发生了什么），或者车主自己动手的办法
  （"出门前先用手机把空调打开"），或者讲清了在什么路况、天气下要用某个功能、座舱可以在那时主动帮忙调用。
- 线索级：需求和痛点是清楚的，但"谁、什么时候"说得很少，或者只有感受、没有做法（例如"长途开下来腰酸背痛"）。

另外两条：
- 一条体验里，车主顺带讲的做法或场景比他评价的配置更有价值时，按那个做法或场景判，不按配置判。
  例如评续航时顺带说"每天出门前都先用手机把座椅加热和空调开好"：按"出门前备车"判故事级，cope 取那一句。
- 人数不重要：只有一位车主说的好故事照样是故事级。差评、好评都按上面的标准看。

## 取原话和需求（只给故事级、线索级；评价级、范围外都填 null）
- moment：交代时刻或场合的那一句或短语；
- stuck：说卡在哪、哪里不行的那一句；
- cope：说他现在怎么办（变通、自己操作、说希望有什么）的那一句。
  三句都从这条口碑原文里逐字复制（不超过 60 个字，不改字、不拼接、不加引号），可以来自任何分段；原文里没有就填 null，不要补。
- need：一句话写这条体验背后的需求（不超过 40 个字）：先说场景，再说现象，最后说需要什么；
  用人的状态写，不用配置名写。例如"冬天早上出门车里冰冷，要提前用手机开暖风，需要车能按出门时间自己备好"。

## 输出（只输出 JSON；每条体验都要输出，i 与输入一致）
{"items": [{"i": 0, "scope": "座舱", "out_reason": null, "level": "故事级", "moment": "…", "stuck": "…", "cope": "…", "need": "…"},
           {"i": 1, "scope": "范围外", "out_reason": "买车提车售后", "level": null, "moment": null, "stuck": null, "cope": null, "need": null}]}
"""


def prompt_fingerprint() -> str:
    """判断规则的指纹：考题全部过线时记下它，规则再改就要重考（tests/test_voice_rules.py）。"""
    return hashlib.sha256(f"{VOICE_VERSION}\n{VOICE_PROMPT}".encode()).hexdigest()[:16]


# ── 数据 ──────────────────────────────────────────────────────────────────────

@dataclass
class VoiceExp:
    key: Any                       # 体验 id（考题里是"口碑键:序号"）
    theme: str
    polarity: str
    touchpoint: str
    nodes: list[dict[str, Any]]    # [{id, role, quote, span: (seq, start, end)}]；考题里没有 id、span

    @property
    def quote(self) -> str:
        return next((n["quote"] for n in self.nodes if n["role"] == "体验"), "")

    def related(self) -> list[str]:
        out: list[str] = []
        for role in RELATED_ORDER:
            for n in self.nodes:
                q = n["quote"][:80]
                if n["role"] == role and n["quote"] != self.quote and q not in out:
                    out.append(q)
        return out[:MAX_RELATED]


@dataclass
class VoiceReview:
    sections: list[dict[str, Any]]   # [{seq, name, body}]，按页面顺序
    exps: list[VoiceExp] = field(default_factory=list)

    def locate(self, quote: str) -> tuple[int, int, int] | None:
        found = QuoteLocator([s["body"] for s in self.sections]).locate(quote)
        if found is None:
            return None
        return self.sections[found.section_pos]["seq"], found.start, found.end

    def text_at(self, seq: int, start: int, end: int) -> str:
        return next(s["body"] for s in self.sections if s["seq"] == seq)[start:end]


@dataclass
class VoiceResult:
    in_scope: bool
    out_reason: str | None
    level: str | None                         # 故事级 / 线索级 / 评价级；范围外为 None
    need: str | None = None
    quotes: dict[str, tuple[int, int, int, str]] = field(default_factory=dict)  # moment/stuck/cope → (seq, 起, 止, 原文)
    downgraded: bool = False                  # 判成故事级但一句原话都核对不上，降为线索级
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def outcome(self) -> str:
        """story / clue / eval / out：考题和统计用。"""
        if not self.in_scope:
            return "out"
        return {STORY: "story", CLUE: "clue"}.get(self.level or "", "eval")


# ── 整理模型的回答 ────────────────────────────────────────────────────────────

def _norm(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def normalize_reason(value: Any) -> str | None:
    text = _norm(value)
    if not text:
        return None
    for reason in OUT_REASONS:
        if reason in text or text in reason:
            return reason
    hints = {
        "买车提车售后": ("提车", "售后", "价格", "购车", "交付", "保养", "4S", "销售"),
        "外观设计": ("外观", "轮毂", "车标", "车漆", "大灯"),
        "品质故障": ("品质", "故障", "异响", "气味", "卡顿", "质量"),
        "补能站服务": ("补能", "换电站", "充电站"),
        "智驾表现": ("智驾", "辅助驾驶", "泊车"),
    }
    return next((r for r, words in hints.items() if any(w in text for w in words)), None)


def normalize_level(value: Any) -> str | None:
    text = _norm(value)
    for level in LEVELS:
        if level[:2] in text:
            return level
    return None


def resolve_item(item: dict[str, Any], review: VoiceReview) -> VoiceResult:
    scope = _norm(item.get("scope"))
    reason = normalize_reason(item.get("out_reason"))
    out = OUT_OF_SCOPE in scope or ("座舱" not in scope and reason is not None)
    if out:
        return VoiceResult(False, reason, None, raw=item)
    level = normalize_level(item.get("level")) or EVALUATION
    if level == EVALUATION:
        return VoiceResult(True, None, EVALUATION, raw=item)
    quotes: dict[str, tuple[int, int, int, str]] = {}
    for key in ("moment", "stuck", "cope"):
        raw = str(item.get(key) or "").strip().strip("「」“”\"'")
        if not raw or len(raw) > MAX_QUOTE_CHARS:
            continue
        span = review.locate(raw)
        if span:
            quotes[key] = (*span, review.text_at(*span))
    downgraded = level == STORY and not quotes
    need = re.sub(r"\s+", " ", str(item.get("need") or "")).strip()[:80] or None
    return VoiceResult(True, None, CLUE if downgraded else level, need, quotes, downgraded, raw=item)


# ── 调模型 ────────────────────────────────────────────────────────────────────

def _review_payload(r: int, review: VoiceReview, exps: list[tuple[int, VoiceExp]]) -> dict[str, Any]:
    return {
        "review": r,
        "sections": [{"name": s["name"], "text": s["body"]} for s in review.sections],
        "experiences": [
            {"i": i, "theme": e.theme, "polarity": e.polarity, "touchpoint": e.touchpoint, "experience": e.quote[:120],
             **({"related": e.related()} if e.related() else {})}
            for i, e in exps
        ],
    }


def voice_batches(reviews: list[VoiceReview], max_chars: int = VOICE_BATCH_CHARS,
                  max_exps: int = VOICE_BATCH_EXPS) -> list[list[tuple[VoiceReview, list[VoiceExp]]]]:
    """按口碑装批：原文合计不超过 max_chars、体验合计不超过 max_exps；单条口碑的体验更多时拆成几份，原文每份都带。"""
    batches: list[list[tuple[VoiceReview, list[VoiceExp]]]] = []
    current: list[tuple[VoiceReview, list[VoiceExp]]] = []
    chars = count = 0
    for review in reviews:
        size = sum(len(s["body"]) for s in review.sections)
        for start in range(0, len(review.exps), max_exps):
            part = review.exps[start: start + max_exps]
            if current and (chars + size > max_chars or count + len(part) > max_exps):
                batches.append(current)
                current, chars, count = [], 0, 0
            current.append((review, part))
            chars += size
            count += len(part)
    if current:
        batches.append(current)
    return batches


def _validate_items(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BadOutput("输出缺少 items 数组")


async def judge_voices(settings: Settings, reviews: list[VoiceReview], semaphore) -> tuple[dict[Any, VoiceResult], int]:
    """返回 (体验 key → 判定结果, 因模型输出不合规没判定的体验数)。

    网关出错、熔断、Key 不对时整步抛出去由任务循环重试（已判定的批次在缓存里，不会重复调用）；
    输出被截断就对半拆开再问。
    """
    skipped = 0

    async def ask(batch: list[tuple[VoiceReview, list[VoiceExp]]]) -> dict[Any, VoiceResult]:
        index: list[tuple[VoiceReview, VoiceExp]] = []
        payload = []
        for r, (review, exps) in enumerate(batch):
            numbered = []
            for e in exps:
                numbered.append((len(index), e))
                index.append((review, e))
            payload.append(_review_payload(r, review, numbered))
        messages = [
            {"role": "system", "content": VOICE_PROMPT},
            {"role": "user", "content": json.dumps({"reviews": payload}, ensure_ascii=False)},
        ]
        try:
            data, _ = await call_json(
                settings, "theme_cell", messages, prompt_version=VOICE_VERSION, max_tokens=VOICE_MAX_TOKENS,
                semaphore=semaphore, validate=_validate_items,
            )
        except Truncated:
            if len(index) < 2:
                raise
            if len(batch) > 1:
                mid = len(batch) // 2
                return {**await ask(batch[:mid]), **await ask(batch[mid:])}
            review, exps = batch[0]
            mid = len(exps) // 2
            return {**await ask([(review, exps[:mid])]), **await ask([(review, exps[mid:])])}
        out: dict[Any, VoiceResult] = {}
        for item in data["items"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(index):
                review, e = index[item["i"]]
                out[e.key] = resolve_item(item, review)
        return out

    async def run(batch: list[tuple[VoiceReview, list[VoiceExp]]]) -> dict[Any, VoiceResult]:
        nonlocal skipped
        try:
            return await ask(batch)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            n = sum(len(exps) for _, exps in batch)
            logger.warning("原声分级的模型输出不合规，这一批 %d 条暂不判定：%s", n, exc)
            skipped += n
            return {}

    results: dict[Any, VoiceResult] = {}
    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    for part in await gather_limited((run(b) for b in voice_batches(reviews)), limit):
        results.update(part)
    return results, skipped


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def _load(conn, study_id: int) -> dict[int, VoiceReview]:
    cur = await conn.execute(
        "SELECT id, review_id, coalesce(theme, touchpoint), polarity, touchpoint FROM experiences "
        "WHERE study_id=%s ORDER BY review_id, id",
        (study_id,),
    )
    exps = {r[0]: (r[1], VoiceExp(r[0], r[2], r[3], r[4], [])) for r in await cur.fetchall()}
    cur = await conn.execute(
        """
        SELECT n.experience_id, n.id, n.role, n.quote, n.section_seq, n.start_pos, n.end_pos FROM experience_nodes n
        JOIN experiences e ON e.id = n.experience_id WHERE e.study_id=%s ORDER BY n.section_seq, n.start_pos, n.id
        """,
        (study_id,),
    )
    for exp_id, node_id, role, quote, seq, start, end in await cur.fetchall():
        exps[exp_id][1].nodes.append({"id": node_id, "role": role, "quote": quote, "span": (seq, start, end)})
    review_ids = sorted({rid for rid, _ in exps.values()})
    reviews: dict[int, VoiceReview] = {rid: VoiceReview([]) for rid in review_ids}
    cur = await conn.execute(
        "SELECT review_id, seq, name, body FROM review_sections WHERE review_id = ANY(%s) ORDER BY review_id, seq",
        (review_ids,),
    )
    for rid, seq, name, body in await cur.fetchall():
        reviews[rid].sections.append({"seq": seq, "name": name, "body": body})
    for rid, e in exps.values():
        if any(n["role"] == "体验" for n in e.nodes):
            reviews[rid].exps.append(e)
    return reviews


async def run_voices(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        reviews = await _load(conn, study_id)
    results, skipped = await judge_voices(settings, [reviews[r] for r in sorted(reviews)], semaphore)
    by_key = {e.key: e for r in reviews.values() for e in r.exps}

    async with await aconnect() as conn:
        async with conn.transaction():
            # 原话挂成节点：和这条体验已有节点是同一段原文时直接用那个节点
            node_of: dict[tuple[int, str], int] = {}
            new_nodes: list[tuple[int, str, str, str, int, int, int]] = []
            for exp_id, res in results.items():
                for key, (seq, start, end, quote) in res.quotes.items():
                    same = next((n["id"] for n in by_key[exp_id].nodes if n["span"] == (seq, start, end)), None)
                    if same:
                        node_of[(exp_id, key)] = same
                    else:
                        new_nodes.append((exp_id, key, QUOTE_ROLES[key], quote[:16], quote, seq, start, end))
            # 同一条体验的两句原话可能是同一段原文：只插一次
            unique: dict[tuple[int, int, int, int], list[tuple[int, str]]] = {}
            rows: list[tuple[int, str, str, str, int, int, int]] = []
            for exp_id, key, role, text, quote, seq, start, end in new_nodes:
                span_key = (exp_id, seq, start, end)
                if span_key not in unique:
                    unique[span_key] = []
                    rows.append((exp_id, role, text, quote, seq, start, end))
                unique[span_key].append((exp_id, key))
            if rows:
                cur = await conn.execute(
                    """
                    INSERT INTO experience_nodes (experience_id, role, text, quote, section_seq, start_pos, end_pos)
                    SELECT e, r, t, q, s, a, b
                    FROM unnest(%s::bigint[], %s::text[], %s::text[], %s::text[], %s::int[], %s::int[], %s::int[])
                         AS v(e, r, t, q, s, a, b)
                    RETURNING id, experience_id, section_seq, start_pos, end_pos
                    """,
                    [list(col) for col in zip(*rows)],
                )
                for node_id, exp_id, seq, start, end in await cur.fetchall():
                    for _, key in unique.get((exp_id, seq, start, end), []):
                        node_of[(exp_id, key)] = node_id

            ids, scope_col, reason_col, level_col, need_col, moment_col, pain_col, cope_col = ([] for _ in range(8))
            for exp_id in by_key:
                res = results.get(exp_id)
                ids.append(exp_id)
                scope_col.append(res.in_scope if res else None)
                reason_col.append(res.out_reason if res else None)
                level_col.append(res.level if res else None)
                need_col.append(res.need if res else None)
                moment_col.append(node_of.get((exp_id, "moment")))
                pain_col.append(node_of.get((exp_id, "stuck")))
                cope_col.append(node_of.get((exp_id, "cope")))
            await conn.execute(
                """
                UPDATE experiences e
                SET in_scope = v.scope, out_reason = v.reason, level = v.level, need = v.need,
                    moment_node = v.moment, pain_node = v.pain, workaround_node = v.cope, voice_version = %s
                FROM unnest(%s::bigint[], %s::boolean[], %s::text[], %s::text[], %s::text[],
                            %s::bigint[], %s::bigint[], %s::bigint[])
                     AS v(id, scope, reason, level, need, moment, pain, cope)
                WHERE e.id = v.id
                """,
                (VOICE_VERSION, ids, scope_col, reason_col, level_col, need_col, moment_col, pain_col, cope_col),
            )
            outcomes = Counter(r.outcome for r in results.values())
            notes = {
                "experiences": len(by_key),
                "story": outcomes["story"], "clue": outcomes["clue"], "eval": outcomes["eval"], "out": outcomes["out"],
                "out_reasons": dict(Counter(r.out_reason or "其他" for r in results.values() if not r.in_scope)),
                # 判成故事级但一句原话都核对不上，降为线索级的条数
                "downgraded": sum(1 for r in results.values() if r.downgraded),
                # 模型输出不合规、没能判定的体验：不出 idea，也不算范围外
                "skipped": skipped,
                "version": VOICE_VERSION,
            }
            await conn.execute(
                "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('voices', %s::jsonb) WHERE id=%s",
                (json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 原声分级完成：%s", study_id, notes)
    return notes
