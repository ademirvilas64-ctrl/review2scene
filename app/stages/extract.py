"""体验抽取：每条口碑一次 LLM 调用，输出 experiences[]，含拆招节点和逐字引文。

引文校验：每条 quote 必须是所在分段文本的连续子串。校验失败丢节点，
"体验"节点本身校验失败则丢整个体验。
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from app.llm.client import chat, make_cache_key, save_extraction
from app.llm.config import ModelConfig

logger = logging.getLogger(__name__)

PROMPT_VERSION = "m1-v1"

SYSTEM_PROMPT = """\
你是一名专业的用户体验研究员，擅长从汽车口碑中提取驾乘体验。

你的任务：从以下分段口碑中，提取这位车主描述的**全部体验**。

## 体验类型（polarity）
- 好评：明确说好、满意、实用
- 值得分享：好评，且带分享信号（别人夸、主动推荐、"没想到"、"××神器"式比喻、带人物和时刻的具体叙事）
- 不满：明确说不好、头疼、后悔
- 不及预期：与预期、宣传或以前用的车相比有落差

## 节点角色（role）
情境、触点、体验、原因、影响、对照、应对 之一

## 规则
1. 每个节点必须有 quote：从口碑原文里逐字复制一段（子串，不改动任何字符）
2. 没有原文证据的节点不要输出
3. touchpoint 和 context 是归一化标签（不含引号），不能代替 quote
4. 同一条口碑可有多个体验，每个体验独立输出

## 口碑分段说明
输入为 JSON，字段：
- sections: {段名: {text, score}} 其中段名如"最满意""最不满意""空间"等
- meta: {spec_name, syear, post_time, username, distance, buy_price}

## 输出格式（JSON）
{
  "experiences": [
    {
      "polarity": "好评|值得分享|不满|不及预期",
      "touchpoint": "具体功能或配置",
      "share_signal": "他人称赞|主动推荐|意外惊喜|生活化比喻|无",
      "context": {"who": [], "where": "", "stage_hint": ""},
      "nodes": [
        {"role": "体验|情境|触点|原因|影响|对照|应对", "text": "归一化描述", "quote": "原文子串"}
      ]
    }
  ]
}
"""


def _build_input(sections: dict[str, Any], meta: dict[str, Any]) -> str:
    return json.dumps({"sections": sections, "meta": meta}, ensure_ascii=False)


def _verify_quotes(experiences: list[dict], sections: dict[str, Any]) -> list[dict]:
    """校验每个节点的 quote 必须出现在某个分段文本里；不通过则丢节点或整个体验。"""
    all_text = "\n".join(v.get("text", "") for v in sections.values() if isinstance(v, dict))
    verified: list[dict] = []
    for exp in experiences:
        nodes_ok: list[dict] = []
        exp_node_ok = False
        skip_exp = False
        for node in exp.get("nodes") or []:
            quote = node.get("quote") or ""
            in_text = not quote or quote in all_text
            if node.get("role") == "体验":
                if not in_text:
                    skip_exp = True
                    break
                exp_node_ok = True
                nodes_ok.append(node)
            elif in_text:
                nodes_ok.append(node)
            else:
                logger.debug("引文校验失败，丢弃节点 role=%s quote=%r", node.get("role"), quote[:60])
        if not skip_exp and (exp_node_ok or nodes_ok):
            verified.append({**exp, "nodes": nodes_ok})
    return verified


def _parse_response(raw: str) -> list[dict]:
    cleaned = raw.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", cleaned)
    if m:
        cleaned = m.group(1)
    data = json.loads(cleaned)
    return data.get("experiences") or []


async def extract_review(
    *,
    review_id: int,
    sections: dict[str, Any],
    meta: dict[str, Any],
    model_cfg: ModelConfig,
) -> tuple[list[dict], str | None]:
    """抽取一条口碑的全部体验。返回 (experiences, error)。"""
    input_text = _build_input(sections, meta)
    cache_key = make_cache_key(
        model_cfg.service.base_url,
        model_cfg.model_name,
        model_cfg.thinking_off,
        PROMPT_VERSION,
        input_text,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": input_text},
    ]

    t0 = time.perf_counter()
    raw = ""
    finish_reason = ""
    in_tok = out_tok = None
    error: str | None = None
    experiences: list[dict] = []

    try:
        resp = await chat(
            model_cfg.service.base_url,
            model_cfg.service.api_key,
            model_cfg.model_name,
            messages,
            max_tokens=4096,
            thinking=False,
            thinking_off_params=model_cfg.thinking_off,
            json_mode=model_cfg.json_mode,
        )
        choice = (resp.get("choices") or [{}])[0]
        raw = (choice.get("message") or {}).get("content") or ""
        finish_reason = choice.get("finish_reason") or ""
        usage = resp.get("usage") or {}
        in_tok = usage.get("prompt_tokens")
        out_tok = usage.get("completion_tokens")

        if finish_reason == "length":
            error = "finish_reason=length，输出截断"
            logger.warning("review_id=%d 抽取输出被截断", review_id)
        else:
            parsed = _parse_response(raw)
            experiences = _verify_quotes(parsed, sections)

    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:500]
        logger.warning("review_id=%d 抽取失败：%s", review_id, error)

    latency_ms = round((time.perf_counter() - t0) * 1000)
    await save_extraction(
        review_id=review_id,
        model_config_id=model_cfg.id,
        prompt_version=PROMPT_VERSION,
        cache_key=cache_key,
        result=experiences or None,
        raw_output=raw,
        finish_reason=finish_reason,
        input_tokens=in_tok,
        output_tokens=out_tok,
        latency_ms=latency_ms,
        error=error,
    )
    return experiences, error
