"""主题 → 说法 → 用车场景（PLAN §6.4，v4.10）。

1. 从各口碑最新一次抽取结果展开体验和拆招节点（含引文位置）；阶段重跑时整份重建。
2. 主题：触点按说法归一，再由"分类与去重"角色把同一功能的不同说法并成一个主题。
3. 说法（aspect）：由"分类与去重"角色给每条体验写一个短说法（具体说的是哪件事），按主题分批，
   同一件事用同一个说法；下一阶段（points.py）再按意思归并成要点。v4.10 前它和场景单元在同一次调用里判。
4. 用车场景：由"主题与用车场景"角色按整条口碑判定，10 个用车场景选 1 个，只判到一级。
   模型读口碑全部分段和车主勾选的购车用途，给每条体验一个场景和依据：
   - 依据是原文里的一句话（程序核对必须是逐字原文，作为一个"情境"节点挂到体验上），或对得上的购车用途；
   - 归到具体场景却没有核对得上的依据，不归（按看不出场景处理），计入研究页的"依据核对不上"；
   - 看不出场景的体验 main_scene 为空，出卡时和特殊情形、零散场景一起并进通用卡（cards.py）。
   提示词改了要重新跑回归样例（app/scene_eval.py），否则 tests/test_scene_rules.py 报错。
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
from app.llm.config import Settings, param_int
from app.llm.client import LlmConfigError, LlmError
from app.llm.roles import BadOutput, Truncated, call_json
from app.scope import Scope, load_scope
from app.stages.extract import PROMPT_VERSION as EXTRACT_VERSION, XHS_PROMPT_VERSION
from app.stages.quotes import QuoteLocator
from app.taxonomy import DIRECTIONS, GENERAL_MAIN_SCENE, Vocab, build_vocab, load_library, scene_order

logger = logging.getLogger(__name__)

THEME_VERSION = "m4-theme-v1"
ASPECT_VERSION = "m6-aspect-v1"
SCENE_VERSION = "v415-scene-v3"
THEME_BATCH = 150
ASPECT_BATCH = 40
MAX_EXISTING_THEMES = 300
SCENE_BATCH_CHARS = 6000   # 判场景时一次送几条口碑：原文合计不超过这么多字
SCENE_BATCH_EXPS = 40      # 且体验合计不超过这么多条；单条口碑体验更多时拆开送，原文重复带上
MAX_BASIS_CHARS = 80       # 依据要的是"一句话"，太长的不认（提示词要求不超过 40 字）
MAX_RELATED = 4            # 每条体验除"体验"那句外，再给模型看几句它自己的原句（情境、影响、应对、原因…）
RELATED_ORDER = ("情境", "影响", "应对", "原因", "对照", "体验")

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

ASPECT_PROMPT = """\
你是汽车口碑分析员。下面是车主的体验（同一主题的排在一起），请用一个短语概括每条体验具体说的是哪件事。

## 规则
1. aspect 用 2–10 个字概括这条体验具体说的是什么，例如"窄车位停不进""全景影像看得清""冷热饮随取"。
2. 同一主题下说同一件事的用完全相同的说法；原因不同或触点不同就用不同的说法。
3. 每条体验都要输出，i 与输入一致。

## 输出（只输出 JSON）
{"items": [{"i": 0, "aspect": "冷热饮随取"}, {"i": 1, "aspect": "制冷快"}]}
"""

# 典型线索（PLAN §6.4 v4.10，含用户定的口径：日常出行、日常代步归工作代步；高尔夫一律归休闲商务社交；
# v4.15 收紧商务边界：客户、领导、贵宾坐车一律归正式商务接送，饭局应酬高尔夫陪玩归休闲商务社交）
SCENE_SIGNALS: dict[str, str] = {
    "工作 - 工作代步": "上下班、通勤、早晚高峰、日常出行、日常代步、跑业务办事、出差、拉货",
    "工作 - 休闲商务社交": "商务宴请、饭局、应酬、陪客户吃饭或游玩；打高尔夫、带高尔夫球包（一律归这里）",
    "工作 - 正式商务接送": "商务接待；客户、领导、老板、贵宾坐在车上（接送、接机接站、坐后排、一路聊天、坐了夸车），一律归这里",
    "家庭 - 中长途出游": "全家自驾游、大家庭满员出行、回老家、带家人跨城长途",
    "家庭 - 家庭短途出游": "周末带家人去周边、公园、郊区，带小宝宝出门",
    "家庭 - 家人日常接送": "接送孩子上学或兴趣班、接送老人、接送伴侣",
    "个人 - 城市休闲": "商超购物、逛街、约会、聚会、带宠物、健身",
    "个人 - 户外探索": "自驾出游但没提家人、露营、钓鱼、越野、车队出游（带家人去露营、钓鱼也归这里）",
    "个人 - 车内独处": "在车里午休、等人、一个人听歌看剧放松",
    GENERAL_MAIN_SCENE: (
        "补能（充电、换电）、停车、雨雪天和低温高温、坏路、提车、试驾、危险情况、纪念日（没有上面这些线索时）；"
        "车辆本身的属性；只说“日常使用”“平时开”“跑长途”“上高速”、没提同行人和目的的；看不出场景的"
    ),
}

SCENE_PROMPT = """\
你是智能座舱场景研究员。下面是若干条车主口碑：每条有全部原文分段（sections）、车主在汽车之家勾选的购车用途（purposes，可能为空），
以及从这条口碑里抽出的体验（experiences）。每条体验给了它的"体验"原句（experience），related 是同一条体验的其他原句
（情境、影响、应对、原因等）。请判断每条体验发生在哪个用车场景，并给出依据。

## 用车场景（10 选 1，名称原样照抄）和典型线索
{scene_lines}

## 判断依据
不要求出现场景词。人物和同行人（孩子、老人、家人、伴侣、客户、领导、同事、朋友、宠物）、
目的地（公司、学校、医院、商场、超市、景区、营地、老家、机场、饭店）、用途（通勤、接送、接待、宴请、出游、购物、露营、出差）、
携带物品（婴儿车、儿童座椅、行李箱、露营装备、高尔夫球包、礼品）、时间（早晚高峰、周末、节假日、春节）都可以作依据。

## 规则
1. 依据要说明这条体验就发生在那个场景里：这条体验自己的原句（experience、related）里交代的场景最直接，一定要用上
   （"车机偶尔卡顿"的 related 里有"那次带领导去开会，导航半天加载不出来"，就归"工作 - 正式商务接送"）；
   同一段叙述、或车主明说是那次出行的也算（"最满意"段写"五一带爸妈去了趟黄山"，"空间"段写"一路上老人坐二排很舒服"，
   说的是同一趟行程）。
2. 车主在别处笼统交代的用途，不能套到和它无关的体验上
   （"平时主要用来接老婆上下班"不能用来判"车机反应很快"）；这种体验归"通用 / 特殊场景"。
3. purposes 只能辅助判断：体验说的人、物、事和某个勾选的用途对得上
   （勾了"接送小孩"，体验说孩子坐后排、儿童座椅），才能据此归场景，purpose 原样填这个用途；
   体验和用途无关（外观、车漆、座椅通风这类），不能因为勾了用途就归过去。
4. 车辆本身的属性（外观、车漆、颜色、改色膜、轮毂、内饰用料、做工、配置、价格）没和某个场景连在一起说时，
   归"通用 / 特殊场景"；连在一起说的照常归（"带客户去吃饭，客户一直夸座椅舒服"归"工作 - 休闲商务社交"）。
5. 拿不准的、或只有"日常使用""平时开""跑长途""上高速"这类说法而没提同行人和目的的，归"通用 / 特殊场景"，不要硬套。
   这条体验自己同时说了两个以上不同场景（"早上送孩子上学很平稳，周末跑长途也不累"）时也归"通用 / 特殊场景"；
   只说了一个场景的照常归。
6. 同时有具体场景线索和补能、停车、天气这类特殊情形时，归具体场景
   （"周末带娃去郊外，路上在服务区换了次电"归"家庭 - 家庭短途出游"）。
7. basis 从这条口碑原文里逐字复制能说明场景的那一句或一个短语（不超过 40 个字，不改字、不拼接、不加引号）：
   - 归到"通用 / 特殊场景"以外的场景时，必须有 basis 或 purpose，没有就归"通用 / 特殊场景"；
   - 归"通用 / 特殊场景"的，属于补能、停车、天气、坏路、提车、试驾这类特殊情形就给 basis，看不出场景的 basis 填 null。
8. 两个商务场景这样分：客户、领导、老板、贵宾坐在车上的体验（接送、接机接站、坐后排、一路聊天）一律归"工作 - 正式商务接送"，
   哪怕没说是去接送，只要写到客户、领导坐过这辆车、坐着的感受（"客户坐了都说舒服"），也归这里；
   饭局、应酬、打高尔夫、陪客户游玩，而且没写客户坐车的感受，归"工作 - 休闲商务社交"；车主自己在车里开会、办公、跑业务归"工作 - 工作代步"。
9. 每条体验都要输出，i 与输入一致；scene 只能填上面 10 个名称之一。

## 输出（只输出 JSON）
{{"items": [{{"i": 0, "scene": "家庭 - 家人日常接送", "basis": "接老婆下班", "purpose": null}},
            {{"i": 1, "scene": "通用 / 特殊场景", "basis": null, "purpose": null}}]}}
"""


def normalize_touchpoint(tp: str) -> str:
    return re.sub(r"[\s（）()【】\[\]·、,，。.+＋/／\-—_]", "", tp).lower()


def _clean_label(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    return text[:limit]


def scene_prompt(vocab: Vocab) -> str:
    lines = [f"- {m}：{SCENE_SIGNALS[m]}" for m in scene_order(vocab.main_scenes)]
    return SCENE_PROMPT.format(scene_lines="\n".join(lines))


def prompt_fingerprint(vocab: Vocab) -> str:
    """判定提示词的指纹：回归样例全部通过时记下它，提示词再改就要重新跑回归（tests/test_scene_rules.py）。"""
    return hashlib.sha256(f"{SCENE_VERSION}\n{scene_prompt(vocab)}".encode()).hexdigest()[:16]


# ── 1. 展开体验 ───────────────────────────────────────────────────────────────

async def _rebuild_experiences(conn, study_id: int, scope: Scope) -> int:
    await conn.execute("DELETE FROM cards WHERE study_id=%s", (study_id,))
    await conn.execute("DELETE FROM experiences WHERE study_id=%s", (study_id,))
    where, params = scope.sql()  # 只取研究时间范围内的口碑（PLAN §5.1）
    cur = await conn.execute(
        f"""
        SELECT DISTINCT ON (e.review_id) e.id, e.review_id, e.result, r.series_id
        FROM extractions e JOIN reviews r ON r.id = e.review_id
        WHERE {where} AND e.result IS NOT NULL AND e.prompt_version = ANY(%s)
        ORDER BY e.review_id, e.created_at DESC
        """,
        params + [[EXTRACT_VERSION, XHS_PROMPT_VERSION]],  # 汽车之家、小红书各用各的抽取提示词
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


# ── 3. 说法 ───────────────────────────────────────────────────────────────────

def _aspect_item(i: int, exp: dict[str, Any]) -> dict[str, Any]:
    by_role: dict[str, list[str]] = {}
    for node in exp["nodes"]:
        by_role.setdefault(node["role"], []).append(node["quote"][:80])
    item: dict[str, Any] = {
        "i": i, "theme": exp["theme"], "polarity": exp["polarity"], "touchpoint": exp["touchpoint"],
        "体验": by_role.get("体验", [])[:2],
    }
    for role in ("原因", "影响", "应对"):
        if by_role.get(role):
            item[role] = by_role[role][:3]
    return item


def _validate_items(data: Any) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BadOutput("输出缺少 items 数组")


async def _assign_aspects(
    settings: Settings, exps: list[dict[str, Any]], semaphore,
) -> tuple[dict[int, str], int]:
    """exps 已按主题排好（同一主题的在同一批里，说法更一致）。返回 (体验 id → 说法, 因模型输出不合规没写说法的体验数)。

    没写说法的体验在要点归并时用触点代替（points.aspect_key）。网关出错整步抛出，输出被截断就对半拆开再问。
    """
    batches = [exps[i: i + ASPECT_BATCH] for i in range(0, len(exps), ASPECT_BATCH)]
    skipped = 0

    async def ask(batch: list[dict[str, Any]]) -> dict[int, str]:
        payload = {"items": [_aspect_item(i, e) for i, e in enumerate(batch)]}
        messages = [
            {"role": "system", "content": ASPECT_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            data, _ = await call_json(
                settings, "classify", messages, prompt_version=ASPECT_VERSION,
                semaphore=semaphore, validate=_validate_items,
            )
        except Truncated:
            if len(batch) < 2:
                raise
            mid = len(batch) // 2
            return {**await ask(batch[:mid]), **await ask(batch[mid:])}
        out: dict[int, str] = {}
        for item in data["items"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(batch):
                aspect = _clean_label(item.get("aspect"), 16)
                if aspect:
                    out[batch[item["i"]]["id"]] = aspect
        return out

    async def run(batch: list[dict[str, Any]]) -> dict[int, str]:
        nonlocal skipped
        try:
            return await ask(batch)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            logger.warning("写说法的模型输出不合规，这一批 %d 条暂不写说法：%s", len(batch), exc)
            skipped += len(batch)
            return {}

    results: dict[int, str] = {}
    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    for part in await gather_limited((run(b) for b in batches), limit):
        results.update(part)
    return results, skipped


# ── 4. 用车场景 ───────────────────────────────────────────────────────────────

@dataclass
class SceneExp:
    key: Any            # 体验 id（回归样例里是样例编号）
    theme: str
    polarity: str
    touchpoint: str
    quote: str          # 这条体验的"体验"引文，帮模型在原文里找到它
    # 同一条体验的其他原句（情境、影响、应对…）：模型不知道原文里哪几句属于这条体验，
    # 不给的话，写在"影响"里的"我的日常通勤…"这种线索会被漏掉（ES8 验证时发现）
    related: list[str] = field(default_factory=list)


@dataclass
class SceneReview:
    sections: list[dict[str, Any]]   # [{seq, name, note, body}]，按页面顺序
    purposes: list[str]
    exps: list[SceneExp] = field(default_factory=list)

    def locate(self, quote: str) -> tuple[int, int, int] | None:
        """依据在原文里的位置 (分段序号, 起, 止)；容忍空白、全半角、引号差异，找不到返回 None。"""
        found = QuoteLocator([s["body"] for s in self.sections]).locate(quote)
        if found is None:
            return None
        return self.sections[found.section_pos]["seq"], found.start, found.end

    def text_at(self, seq: int, start: int, end: int) -> str:
        return next(s["body"] for s in self.sections if s["seq"] == seq)[start:end]


@dataclass
class SceneResult:
    scene: str | None                    # 用车场景（词表原文）；None = 看不出场景
    basis: tuple[int, int, int] | None   # 原文依据：(分段序号, 起, 止)，Python 下标
    basis_quote: str | None              # 原文依据（逐字原文）
    purpose: str | None                  # 作依据的购车用途
    rejected: bool = False               # 模型归了具体场景，但依据核对不上，按看不出场景处理
    raw_scene: str | None = None         # 模型原本填的场景（回归样例里出错时看）


def related_quotes(nodes: list[dict[str, Any]], quote: str) -> list[str]:
    """同一条体验的其他原句：情境、影响、应对、原因、对照、其余的"体验"，各截到 60 字，最多 MAX_RELATED 句。"""
    out: list[str] = []
    for role in RELATED_ORDER:
        for n in nodes:
            q = n["quote"][:60]
            if n["role"] == role and n["quote"] != quote and q not in out:
                out.append(q)
    return out[:MAX_RELATED]


def _purpose_key(value: Any) -> str:
    return re.sub(r"[\s：:「」“”\"']|购车用途", "", str(value or ""))


def resolve_item(item: dict[str, Any], review: SceneReview, vocab: Vocab) -> SceneResult:
    """把模型对一条体验的判定整理成结果：场景要在词表里；依据要能在这条口碑原文里找到，购车用途要是车主勾过的。"""
    raw_scene = str(item.get("scene") or "") or None
    scene = vocab.main_scene(raw_scene)
    basis = None
    raw_basis = str(item.get("basis") or "").strip().strip("「」“”\"'")
    if raw_basis and len(raw_basis) <= MAX_BASIS_CHARS:
        basis = review.locate(raw_basis)
    wanted = _purpose_key(item.get("purpose"))
    purpose = next((p for p in review.purposes if wanted and _purpose_key(p) == wanted), None)
    quote = review.text_at(*basis) if basis else None
    if scene is None:
        return SceneResult(None, None, None, None, raw_scene=raw_scene)
    if scene == GENERAL_MAIN_SCENE:
        # 通用里有依据的是补能、停车这类特殊情形；没依据的就是看不出场景
        if basis:
            return SceneResult(scene, basis, quote, None, raw_scene=raw_scene)
        return SceneResult(None, None, None, None, raw_scene=raw_scene)
    if basis or purpose:
        return SceneResult(scene, basis, quote, purpose, raw_scene=raw_scene)
    return SceneResult(None, None, None, None, rejected=True, raw_scene=raw_scene)


def _review_payload(r: int, review: SceneReview, exps: list[tuple[int, SceneExp]]) -> dict[str, Any]:
    sections = []
    for s in review.sections:
        sec = {"name": s["name"], "text": s["body"]}
        if s.get("note"):
            sec["note"] = s["note"]
        sections.append(sec)
    return {
        "review": r, "purposes": review.purposes, "sections": sections,
        "experiences": [
            {"i": i, "theme": e.theme, "polarity": e.polarity, "touchpoint": e.touchpoint, "experience": e.quote[:80],
             **({"related": e.related[:MAX_RELATED]} if e.related else {})}
            for i, e in exps
        ],
    }


def scene_batches(
    reviews: list[SceneReview], max_chars: int | None = None, max_exps: int | None = None,
) -> list[list[tuple[SceneReview, list[SceneExp]]]]:
    """按口碑装批：原文合计不超过 max_chars、体验合计不超过 max_exps；单条口碑的体验更多时拆成几份，原文每份都带。"""
    max_chars, max_exps = max_chars or SCENE_BATCH_CHARS, max_exps or SCENE_BATCH_EXPS
    batches: list[list[tuple[SceneReview, list[SceneExp]]]] = []
    current: list[tuple[SceneReview, list[SceneExp]]] = []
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


async def judge_scenes(
    settings: Settings, vocab: Vocab, reviews: list[SceneReview], semaphore,
) -> tuple[dict[Any, SceneResult], int]:
    """返回 (体验 key → 判定结果, 因模型输出不合规没判定的体验数)。

    网关出错、熔断、Key 不对时整步抛出去由任务循环重试（已判定的批次在缓存里，不会重复调用），
    不能把这一批悄悄当成"看不出场景"；输出被截断就对半拆开再问。
    """
    system = scene_prompt(vocab)
    skipped = 0

    async def ask(batch: list[tuple[SceneReview, list[SceneExp]]]) -> dict[Any, SceneResult]:
        index: list[tuple[SceneReview, SceneExp]] = []
        payload = []
        for r, (review, exps) in enumerate(batch):
            numbered = []
            for e in exps:
                numbered.append((len(index), e))
                index.append((review, e))
            payload.append(_review_payload(r, review, numbered))
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"reviews": payload}, ensure_ascii=False)},
        ]
        try:
            data, _ = await call_json(
                settings, "theme_cell", messages, prompt_version=SCENE_VERSION,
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
        out: dict[Any, SceneResult] = {}
        for item in data["items"]:
            if isinstance(item, dict) and isinstance(item.get("i"), int) and 0 <= item["i"] < len(index):
                review, e = index[item["i"]]
                out[e.key] = resolve_item(item, review, vocab)
        return out

    async def run(batch: list[tuple[SceneReview, list[SceneExp]]]) -> dict[Any, SceneResult]:
        nonlocal skipped
        try:
            return await ask(batch)
        except LlmConfigError:
            raise
        except (BadOutput, Truncated, LlmError) as exc:
            n = sum(len(exps) for _, exps in batch)
            logger.warning("用车场景判定的模型输出不合规，这一批 %d 条暂不归入场景：%s", n, exc)
            skipped += n
            return {}

    results: dict[Any, SceneResult] = {}
    limit = 2 * param_int(settings.params, "llm_concurrency", 6)
    for part in await gather_limited((run(b) for b in scene_batches(reviews)), limit):
        results.update(part)
    return results, skipped


# ── 入口 ──────────────────────────────────────────────────────────────────────

async def _load(conn, study_id: int) -> tuple[list[dict[str, Any]], dict[int, SceneReview]]:
    cur = await conn.execute(
        "SELECT id, review_id, polarity, touchpoint, context FROM experiences WHERE study_id=%s ORDER BY id",
        (study_id,),
    )
    exps = [
        {"id": r[0], "review_id": r[1], "polarity": r[2], "touchpoint": r[3], "context": r[4], "nodes": []}
        for r in await cur.fetchall()
    ]
    by_id = {e["id"]: e for e in exps}
    cur = await conn.execute(
        """
        SELECT n.experience_id, n.id, n.role, n.quote, n.section_seq, n.start_pos, n.end_pos FROM experience_nodes n
        JOIN experiences e ON e.id = n.experience_id WHERE e.study_id=%s ORDER BY n.id
        """,
        (study_id,),
    )
    for exp_id, node_id, role, quote, seq, start, end in await cur.fetchall():
        by_id[exp_id]["nodes"].append({"id": node_id, "role": role, "quote": quote, "span": (seq, start, end)})

    review_ids = sorted({e["review_id"] for e in exps})
    reviews: dict[int, SceneReview] = {}
    cur = await conn.execute("SELECT id, purposes FROM reviews WHERE id = ANY(%s)", (review_ids,))
    for rid, purposes in await cur.fetchall():
        reviews[rid] = SceneReview([], [str(p) for p in purposes or []])
    cur = await conn.execute(
        "SELECT review_id, seq, name, note, body FROM review_sections WHERE review_id = ANY(%s) ORDER BY review_id, seq",
        (review_ids,),
    )
    for rid, seq, name, note, body in await cur.fetchall():
        reviews[rid].sections.append({"seq": seq, "name": name, "note": note, "body": body})
    return exps, reviews


async def run_theme_cell(study_id: int, settings: Settings, semaphore=None) -> dict[str, Any]:
    async with await aconnect() as conn:
        scope = await load_scope(conn, study_id)
        if scope is None:
            raise ValueError(f"研究 {study_id} 不存在")
        async with conn.transaction():
            inserted = await _rebuild_experiences(conn, study_id, scope)
        library, _ = await load_library(conn)
        vocab = build_vocab(library)
        exps, reviews = await _load(conn, study_id)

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

    # 说法：按主题排序后分批，让同一主题的体验尽量在同一批里，说法更一致
    exps.sort(key=lambda e: (e["theme"], e["id"]))
    aspects, aspect_skipped = await _assign_aspects(settings, exps, semaphore)

    # 用车场景：按整条口碑判
    for exp in sorted(exps, key=lambda e: (e["review_id"], e["id"])):
        quote = next(n["quote"] for n in exp["nodes"] if n["role"] == "体验")
        reviews[exp["review_id"]].exps.append(
            SceneExp(exp["id"], exp["theme"], exp["polarity"], exp["touchpoint"], quote, related_quotes(exp["nodes"], quote)))
    scenes, scene_skipped = await judge_scenes(
        settings, vocab, [reviews[rid] for rid in sorted(reviews)], semaphore)

    by_id = {e["id"]: e for e in exps}
    async with await aconnect() as conn:
        async with conn.transaction():
            # 原文依据挂成这条体验的"情境"节点；和已有的情境节点是同一段原文时直接用那个节点
            node_of: dict[int, int] = {}
            new_nodes: list[tuple[int, str, str, int, int, int]] = []
            for exp_id, res in scenes.items():
                if not res.basis or not res.scene:
                    continue
                same = next((n["id"] for n in by_id[exp_id]["nodes"]
                             if n["role"] == "情境" and n["span"] == res.basis), None)
                if same:
                    node_of[exp_id] = same
                else:
                    seq, start, end = res.basis
                    new_nodes.append((exp_id, res.basis_quote[:16], res.basis_quote, seq, start, end))
            if new_nodes:
                cur = await conn.execute(
                    """
                    INSERT INTO experience_nodes (experience_id, role, text, quote, section_seq, start_pos, end_pos)
                    SELECT e, '情境', t, q, s, a, b
                    FROM unnest(%s::bigint[], %s::text[], %s::text[], %s::int[], %s::int[], %s::int[]) AS v(e, t, q, s, a, b)
                    RETURNING experience_id, id
                    """,
                    [list(col) for col in zip(*new_nodes)],
                )
                node_of.update(dict(await cur.fetchall()))

            ids, theme_col, aspect_col, scene_col, node_col, purpose_col = [], [], [], [], [], []
            for exp in exps:
                res = scenes.get(exp["id"])
                ids.append(exp["id"])
                theme_col.append(exp["theme"])
                aspect_col.append(aspects.get(exp["id"]))
                scene_col.append(res.scene if res else None)
                node_col.append(node_of.get(exp["id"]))
                purpose_col.append(res.purpose if res and res.scene else None)
            await conn.execute(
                """
                UPDATE experiences e
                SET theme = v.theme, aspect = v.aspect, main_scene = v.scene, sub_scene = NULL, stage = NULL,
                    scene_node_id = v.node, scene_purpose = v.purpose
                FROM unnest(%s::bigint[], %s::text[], %s::text[], %s::text[], %s::bigint[], %s::text[])
                     AS v(id, theme, aspect, scene, node, purpose)
                WHERE e.id = v.id
                """,
                (ids, theme_col, aspect_col, scene_col, node_col, purpose_col),
            )

            judged = [r for r in scenes.values() if r.scene]
            notes = {
                "experiences": inserted,
                "themes": len(set(themes.values())),
                "with_scene": len(judged),
                "specific": sum(1 for r in judged if r.scene != GENERAL_MAIN_SCENE),
                "general": sum(1 for r in judged if r.scene == GENERAL_MAIN_SCENE),
                "no_scene": inserted - len(judged),
                "by_purpose": sum(1 for r in judged if r.purpose),
                # 模型归了具体场景，但依据在原文里找不到、购车用途也对不上，按看不出场景处理
                "basis_rejected": sum(1 for r in scenes.values() if r.rejected),
                # 模型输出不合规、没能判定的体验（不是"看不出场景"），界面上单独提示
                "theme_fallback": theme_fallback,
                "aspect_skipped": aspect_skipped,
                "scene_skipped": scene_skipped,
            }
            await conn.execute(
                "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('theme_cell', %s::jsonb) WHERE id=%s",
                (json.dumps(notes, ensure_ascii=False), study_id),
            )
    logger.info("研究 %d 主题与用车场景完成：%s", study_id, notes)
    return notes
