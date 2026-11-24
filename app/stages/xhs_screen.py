"""小红书笔记筛选（PLAN §5.2 v4.13）：只留车主真实体验，筛掉的都留下理由。

- 规则筛（不调模型）：视频、正文太短、发布时间不在研究的口碑时间范围内；和本研究已收笔记内容重复的
  由调用方查库判断（xhs_collect.py）。
- 模型筛：用「分类与去重」角色的模型读标题、正文、作者昵称，判成 6 类之一并写一句理由，只留「车主真实体验」。
  判定结果写在 reviews 上（screen_verdict / screen_reason / screen_version），同一篇、同一版提示词不重复判。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.llm.config import Settings
from app.llm.roles import BadOutput, call_json
from app.scope import Scope

SCREEN_PROMPT_VERSION = "xhs-screen-v1"
CONTENT_LIMIT = 2000  # 送给模型的正文上限（字）

KEEP_VERDICT = "车主真实体验"
VERDICTS = ("车主真实体验", "软广 / 商单", "销售 / 门店号", "媒体评测 / 试驾", "只晒提车、没有体验", "和这款车无关")
_BY_KEY = {v.replace(" ", ""): v for v in VERDICTS}

SCREEN_PROMPT = """你是汽车口碑分析专家。现在要判断一篇小红书笔记是否为车主的真实用车体验。

# 笔记信息
**车型**：{model_name}
**标题**：{title}
**正文**：
{content}
**作者昵称**：{author_nickname}

# 判定类别

从以下 6 类中选 1 类，并写一句理由（30 字内）：

1. **车主真实体验**：本人或家人在用这款车，讲的是实际用车中的事
2. **软广 / 商单**：通篇卖点话术、和品牌合作的口吻、引导私信或留资料
3. **销售 / 门店号**：报价、优惠、到店、"订车找我"
4. **媒体评测 / 试驾**：博主或媒体的评测、对比、试驾体验，不是自己的车
5. **只晒提车、没有体验**：提车照、选配清单，没有用车内容
6. **和这款车无关**：说的是别的车、求购咨询、二手转卖

# 输出格式

只输出 JSON，不要其他内容：
```json
{{
  "verdict": "车主真实体验",
  "reason": "作者讲述了自驾游的实际体验"
}}
```
"""


def normalize_verdict(value: Any) -> str | None:
    """模型偶尔少写空格（"软广/商单"），按去掉空格后的字面对回 6 类。"""
    return _BY_KEY.get(str(value or "").replace(" ", "").strip())


def rule_filter(*, note_type: str, content: str, post_time: date | None, scope: Scope | None,
                min_length: int) -> str | None:
    """规则筛：不通过返回理由，通过返回 None。"""
    if note_type == "video":
        return "视频笔记（内容在视频里，读不到）"
    if len(content.strip()) < min_length:
        return f"正文不到 {min_length} 字（内容多半在图片里，读不到）"
    if scope is not None and not scope.contains(post_time):
        if post_time is None:
            return "没有发布时间，判断不了是否在研究的口碑时间范围内"
        return f"发布于 {post_time.isoformat()}，不在研究的口碑时间范围内"
    return None


def _validate(data: Any) -> None:
    if not isinstance(data, dict) or normalize_verdict(data.get("verdict")) is None:
        raise BadOutput("判定结果不在 6 类之内")


async def judge_note(
    settings: Settings, *, vehicle: str, title: str, content: str, author: str | None, semaphore=None,
) -> tuple[str, str]:
    """模型判定一篇笔记，返回（判定，理由）。"""
    prompt = SCREEN_PROMPT.format(
        model_name=vehicle,
        title=title or "（无标题）",
        content=content[:CONTENT_LIMIT],
        author_nickname=author or "（未知）",
    )
    data, _ = await call_json(
        settings, "classify", [{"role": "user", "content": prompt}],
        prompt_version=SCREEN_PROMPT_VERSION, semaphore=semaphore, validate=_validate,
    )
    return normalize_verdict(data["verdict"]), str(data.get("reason") or "").strip()[:200]
