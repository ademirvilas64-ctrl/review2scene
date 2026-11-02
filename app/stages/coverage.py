"""覆盖分布与偏斜提示（PLAN §6.3）。v4.8 起只作提示，不影响出卡。"""

from __future__ import annotations

from collections import Counter
from typing import Any

FACE_THEMES = ("身份地位", "品质品味", "社交价值")


def coverage(cards: list[dict[str, Any]], sections: Counter[str] | None = None) -> dict[str, Any]:
    """cards：[{direction, value_theme, domain, stage}]；sections：支撑引文按来源分段计数。"""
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
        # 定位只在说明了场景的卡里比（场景未说明的卡没有定位，v4.8）
        domains = Counter(c.get("domain") for c in cards if c.get("domain"))
        scened = sum(domains.values())
        if scened:
            top_domain, n = domains.most_common(1)[0]
            if n / scened > 0.6:
                warnings.append(f"说明了场景的卡里「{top_domain}」定位占 {n / scened:.0%}，超过 60%")
        directions = Counter(c.get("direction") for c in cards)
        for d in ("正向", "负向"):
            if directions[d] / total < 0.2:
                warnings.append(f"{d}卡只占 {directions[d] / total:.0%}，低于 20%")
    return {
        "total": total,
        "direction": dist("direction"),
        "value_theme": dist("value_theme"),
        "domain": dist("domain", "场景未说明"),
        "stage": dist("stage", "场景未说明"),
        "section": [{"name": k, "count": v} for k, v in (sections or Counter()).most_common()],
        "warnings": warnings,
    }
