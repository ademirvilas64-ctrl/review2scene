"""覆盖分布与偏斜提示（PLAN §6.3）。v4.8 起只作提示，不影响出卡。

v4.10：分布里"用车阶段"换成"用车场景"；价值主题即需求类别。定位的偏斜只在归到具体场景的卡里比，
通用卡（外观、内饰这类车辆属性话题大多在这里）不算在内。v4.10 前"场景未说明"的卡按通用算。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.taxonomy import GENERAL_MAIN_SCENE

FACE_THEMES = ("身份地位", "品质品味", "社交价值")


def coverage(cards: list[dict[str, Any]], sections: Counter[str] | None = None) -> dict[str, Any]:
    """cards：[{direction, value_theme, domain, scene}]；sections：支撑引文按来源分段计数。"""
    total = len(cards)

    def dist(key: str, empty: str = "未填") -> list[dict[str, Any]]:
        counts = Counter(c.get(key) or empty for c in cards)
        return [{"name": k, "count": v} for k, v in counts.most_common()]

    warnings: list[str] = []
    if total:
        face = sum(1 for c in cards if c.get("value_theme") in FACE_THEMES)
        if face / total > 0.3:
            warnings.append(
                f"身份地位、品质品味、社交价值三类合计占 {face / total:.0%}，超过 30%（场景库现有卡片里约 9%）"
            )
        domains = Counter(c.get("domain") for c in cards if c.get("domain") and c.get("domain") != "通用")
        scened = sum(domains.values())
        if scened:
            top_domain, n = domains.most_common(1)[0]
            if n / scened > 0.6:
                warnings.append(f"归到具体场景的卡里「{top_domain}」定位占 {n / scened:.0%}，超过 60%")
        directions = Counter(c.get("direction") for c in cards)
        for d in ("正向", "负向"):
            if directions[d] / total < 0.2:
                warnings.append(f"{d}卡只占 {directions[d] / total:.0%}，低于 20%")
    return {
        "total": total,
        "direction": dist("direction"),
        "value_theme": dist("value_theme"),
        "domain": dist("domain", "通用"),
        "scene": dist("scene", GENERAL_MAIN_SCENE),
        "section": [{"name": k, "count": v} for k, v in (sections or Counter()).most_common()],
        "warnings": warnings,
    }
