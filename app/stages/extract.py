"""体验抽取（PLAN §6.2）：每条口碑调用模型，输出全部体验，每个体验带拆招节点和逐字引文。

- 只送结构化分段，按页面原始顺序编号；追加口碑很多的口碑按分段拆成几块分别抽取。
- 输出被截断（finish_reason=length）时，把这一块按分段对半拆开重试。
- 引文校验：必须是某个分段的连续子串，通过后记下"分段序号 + 起止位置"（quotes.py）。
  校验失败只丢这个节点；"体验"节点校验失败或没有"体验"节点，丢掉整个体验。
- 结果按"模型 + 参数 + prompt 版本 + 输入"缓存在 extractions 表，同一条口碑不重复调用。
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.db import aconnect
from app.llm.client import make_cache_key
from app.llm.config import Settings
from app.llm.roles import Truncated, call_json, resolve_role
from app.stages.quotes import QuoteLocator

logger = logging.getLogger(__name__)

# 汽车之家口碑抽取
PROMPT_VERSION = "m4-v1"
CHUNK_CHARS = 3500  # 每次送给模型的分段正文上限（字）

# 小红书笔记抽取
XHS_PROMPT_VERSION = "xhs-v1"

POLARITIES = ("好评", "值得分享", "不满", "不及预期")
SHARE_SIGNALS = ("他人称赞", "主动推荐", "意外惊喜", "生活化比喻", "无")
NODE_ROLES = ("情境", "触点", "体验", "原因", "影响", "对照", "应对")

SYSTEM_PROMPT = """\
你是一名用户体验研究员，从汽车车主口碑里提取驾乘和用车体验。

## 任务
找出这位车主描述的**全部体验**。每个体验拆成若干节点，每个节点都附一段原文引文。

## 体验类型 polarity
- 好评：明确说好、满意、实用
- 值得分享：好评，且带分享信号（别人夸、主动推荐、"没想到"、"××神器"式比喻、带人物和时刻的具体叙事）
- 不满：明确说不好、头疼、后悔
- 不及预期：与预期、宣传或以前用的车相比有落差，例如"本以为…结果…""有××但还是得…"

## 节点角色 role
- 情境：谁、何时、何地、用车阶段（例如"带老人孩子出门""老小区窄车位"）
- 触点：具体的功能、配置或服务
- 体验：车主的评价本身（好、坏或落差）——每个体验必须有这个节点
- 原因：为什么好 / 为什么不好，可以有多个
- 影响：带来的后果
- 对照：与以前、别的车或预期相比
- 应对：车主自己的变通办法

## 规则
1. 每个节点的 quote 必须从口碑原文里**逐字复制**一段连续文字，不改任何字、标点和空格；section 填这段文字所在分段的 no。
2. 原文里找不到证据的节点不要输出，不要补全、不要推测。
3. 情境证据可以来自同一条口碑的任何分段（例如体验写在"智能化"段，带家人出行写在"最满意"段）。
4. 不预设"豪华感 / 面子 / 身份"框架：停车、补能、带娃、通勤、独处、空间、车机……体验来自哪里就记哪里。
5. 每条口碑的全部分段都要看：维度段（空间、驾驶感受、智能化…）和追加口碑同样重要。
   "最满意"偏正向、"最不满意"偏负向、维度分 ≤3 偏负向，只作参考，以原文为准。
6. touchpoint 是体验围绕的功能或配置的简短名称；context 是归一化的情境标签。它们只用于归类，不能代替引文。
7. 同一条口碑可以有多个体验，各自独立输出；同一件事不要重复输出。

## 输入
JSON：sections 是按页面顺序排列的分段 [{no, name, score, note, text}]；meta 是车型和购车信息。

## 输出（只输出 JSON）
{
  "experiences": [
    {
      "polarity": "好评|值得分享|不满|不及预期",
      "touchpoint": "二排座椅按摩",
      "share_signal": "他人称赞|主动推荐|意外惊喜|生活化比喻|无",
      "context": {"who": ["老人", "孩子"], "where": "全家出门", "stage_hint": "在车内 - 行驶中"},
      "nodes": [
        {"role": "体验", "text": "家人夸买得好", "quote": "原文逐字片段", "section": 0}
      ]
    }
  ]
}
"""

XHS_SYSTEM_PROMPT = """\
你是一名用户体验研究员，从小红书笔记里提取车主的用车体验。

## 任务
找出这位车主描述的**全部体验**。每个体验拆成若干节点，每个节点都附一段原文引文。

## 体验类型 polarity
- 好评：明确说好、满意、实用
- 值得分享：好评，且带分享信号（别人夸、主动推荐、"没想到"、"××神器"式比喻、带人物和时刻的具体叙事）
- 不满：明确说不好、头疼、后悔
- 不及预期：与预期、宣传或以前用的车相比有落差，例如"本以为…结果…""有××但还是得…"

## 节点角色 role
- 情境：谁、何时、何地、用车阶段（例如"带老人孩子出门""老小区窄车位"）
- 触点：具体的功能、配置或服务
- 体验：车主的评价本身（好、坏或落差）——每个体验必须有这个节点
- 原因：为什么好 / 为什么不好，可以有多个
- 影响：带来的后果
- 对照：与以前、别的车或预期相比
- 应对：车主自己的变通办法

## 规则
1. **只抽和这款车有关的体验**。小红书笔记里可能夹杂风景、美食、穿搭等内容，只看和用车相关的部分。
2. 每个节点的 quote 必须从笔记原文里**逐字复制**一段连续文字，不改任何字、标点、空格和 emoji；section 填这段文字所在分段的 no。
3. 原文里找不到证据的节点不要输出，不要补全、不要推测。
4. 标题也是原文的一部分，可以作为引文来源（section 填标题所在的分段序号）。
5. 不预设"豪华感 / 面子 / 身份"框架：停车、补能、带娃、通勤、独处、空间、车机……体验来自哪里就记哪里。
6. touchpoint 是体验围绕的功能或配置的简短名称；context 是归一化的情境标签。它们只用于归类，不能代替引文。
7. 同一篇笔记可以有多个体验，各自独立输出；同一件事不要重复输出。
8. 小红书笔记的写法比较随意，会有 emoji、话题标签（#...#）、换行符等，引文时照抄，不要删除或改写。

## 输入
JSON：sections 是笔记的标题和正文 [{no, name, text}]；meta 是车型信息。

## 输出（只输出 JSON）
{
  "experiences": [
    {
      "polarity": "好评|值得分享|不满|不及预期",
      "touchpoint": "后备箱空间",
      "share_signal": "他人称赞|主动推荐|意外惊喜|生活化比喻|无",
      "context": {"who": ["朋友"], "where": "自驾游", "stage_hint": "车外 - 上下车"},
      "nodes": [
        {"role": "体验", "text": "后备箱够用", "quote": "原文逐字片段（含 emoji）", "section": 1}
      ]
    }
  ]
}
"""


def _section_payload(sec: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {"no": sec["seq"], "name": sec["name"], "score": sec.get("score"), "text": sec["body"]}
    if sec.get("note"):
        item["note"] = sec["note"]
    return item


def build_input(sections: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    return json.dumps({"sections": [_section_payload(s) for s in sections], "meta": meta}, ensure_ascii=False)


def chunk_sections(sections: list[dict[str, Any]], limit: int = CHUNK_CHARS) -> list[list[dict[str, Any]]]:
    """按分段顺序装块，每块正文不超过 limit 字；单个超长分段自成一块。"""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for sec in sections:
        n = len(sec["body"])
        if current and size + n > limit:
            chunks.append(current)
            current, size = [], 0
        current.append(sec)
        size += n
    if current:
        chunks.append(current)
    return chunks


def verify_and_locate(experiences: list[dict[str, Any]], sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """校验模型输出并给每个节点定位。sections 是这条口碑的全部分段（不只是本块）。"""
    locator = QuoteLocator([s["body"] for s in sections])
    pos_by_seq = {s["seq"]: i for i, s in enumerate(sections)}
    verified: list[dict[str, Any]] = []
    for exp in experiences:
        if not isinstance(exp, dict):
            continue
        polarity = exp.get("polarity")
        touchpoint = str(exp.get("touchpoint") or "").strip()
        if polarity not in POLARITIES or not touchpoint:
            continue
        nodes: list[dict[str, Any]] = []
        seen: set[tuple[str, int, int, int]] = set()
        drop = False
        for node in exp.get("nodes") or []:
            if not isinstance(node, dict) or node.get("role") not in NODE_ROLES:
                continue
            role = node["role"]
            hint = pos_by_seq.get(node.get("section")) if isinstance(node.get("section"), int) else None
            found = locator.locate(str(node.get("quote") or ""), hint)
            if found is None:
                if role == "体验":
                    drop = True
                    break
                logger.debug("引文定位失败，丢弃节点 role=%s quote=%r", role, str(node.get("quote"))[:60])
                continue
            sec = sections[found.section_pos]
            key = (role, sec["seq"], found.start, found.end)
            if key in seen:
                continue
            seen.add(key)
            nodes.append({
                "role": role,
                "text": str(node.get("text") or "").strip() or sec["body"][found.start: found.end],
                "quote": sec["body"][found.start: found.end],
                "section": sec["seq"],
                "start": found.start,
                "end": found.end,
            })
        if drop or not any(n["role"] == "体验" for n in nodes):
            continue
        share = exp.get("share_signal")
        context = exp.get("context") if isinstance(exp.get("context"), dict) else {}
        verified.append({
            "polarity": polarity,
            "touchpoint": touchpoint,
            "share_signal": share if share in SHARE_SIGNALS else "无",
            "context": context,
            "nodes": nodes,
        })
    return verified


def _validate_shape(data: Any) -> None:
    from app.llm.roles import BadOutput

    if not isinstance(data, dict) or not isinstance(data.get("experiences"), list):
        raise BadOutput("输出缺少 experiences 数组")


async def _extract_chunk(
    settings: Settings,
    chunk: list[dict[str, Any]],
    meta: dict[str, Any],
    semaphore,
    depth: int = 0,
    platform: str = "autohome",
) -> list[dict[str, Any]]:
    """抽取一块分段的体验

    Args:
        platform: "autohome" 或 "xiaohongshu"
    """
    # 根据平台选择提示词
    if platform == "xiaohongshu":
        system_prompt = XHS_SYSTEM_PROMPT
        prompt_version = XHS_PROMPT_VERSION
    else:
        system_prompt = SYSTEM_PROMPT
        prompt_version = PROMPT_VERSION

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": build_input(chunk, meta)},
    ]
    try:
        data, _ = await call_json(
            settings, "extract", messages, prompt_version=prompt_version,
            semaphore=semaphore, validate=_validate_shape,
        )
    except Truncated:
        if len(chunk) <= 1 or depth >= 3:
            raise
        half = len(chunk) // 2
        logger.info("抽取输出被截断，按分段拆成 %d + %d 段重试", half, len(chunk) - half)
        return (await _extract_chunk(settings, chunk[:half], meta, semaphore, depth + 1, platform)
                + await _extract_chunk(settings, chunk[half:], meta, semaphore, depth + 1, platform))
    return data.get("experiences") or []


async def extract_review(
    *, review_id: int, sections: list[dict[str, Any]], meta: dict[str, Any],
    settings: Settings, semaphore=None, platform: str = "autohome",
) -> list[dict[str, Any]]:
    """抽取一条口碑的全部体验，结果写入 extractions。同样的输入已抽过就直接复用。

    Args:
        platform: "autohome" 或 "xiaohongshu"
    """
    # 根据平台选择提示词版本
    if platform == "xiaohongshu":
        prompt_version = XHS_PROMPT_VERSION
    else:
        prompt_version = PROMPT_VERSION

    rc = resolve_role(settings, "extract")
    mc = rc.primary
    assert mc is not None
    full_input = build_input(sections, meta)
    cache_key = make_cache_key(
        mc.service.base_url, mc.model_name, mc.thinking_off, prompt_version, full_input,
    )
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT result FROM extractions WHERE cache_key=%s AND result IS NOT NULL", (cache_key,),
        )
        row = await cur.fetchone()
    if row is not None:
        return row[0]

    t0 = time.perf_counter()
    raw_experiences: list[dict[str, Any]] = []
    error: str | None = None
    failure: Exception | None = None
    try:
        for chunk in chunk_sections(sections):
            raw_experiences += await _extract_chunk(settings, chunk, meta, semaphore, platform=platform)
    except Exception as exc:  # 记下失败原因，再原样抛给任务循环（熔断要按类型区别处理）
        failure = exc
        error = f"{type(exc).__name__}: {exc}"[:500]
    experiences = verify_and_locate(raw_experiences, sections) if error is None else []
    latency_ms = round((time.perf_counter() - t0) * 1000)

    async with await aconnect() as conn:
        await conn.execute(
            """
            INSERT INTO extractions
              (review_id, model_config_id, prompt_version, cache_key, result, raw_output, latency_ms, error)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (cache_key) DO UPDATE
              SET result=EXCLUDED.result, raw_output=EXCLUDED.raw_output,
                  latency_ms=EXCLUDED.latency_ms, error=EXCLUDED.error, created_at=now()
            """,
            (
                review_id, mc.id, prompt_version, cache_key,
                json.dumps(experiences, ensure_ascii=False) if error is None else None,
                json.dumps(raw_experiences, ensure_ascii=False)[:200_000],
                latency_ms, error,
            ),
        )
    if failure is not None:
        raise failure
    return experiences
