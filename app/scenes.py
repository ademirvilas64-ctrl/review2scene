"""卡片上的用车场景说明（PLAN §6.4、§7.3、§7.7，v4.10）：卡片列表、详情、导出共用。

- 分组用的场景：卡的用车场景；v4.10 前"场景未说明"的卡（场景为空）归到通用组。
- 卡面"场景未说明"：v4.10 前场景为空的卡；v4.10 起是通用卡里多数车主没说明场景的。只作卡面说明，不是分组。
- 场景依据（cards.scene_note.basis）：原文句子，或对得上的购车用途。
"""

from __future__ import annotations

from typing import Any

from app.taxonomy import GENERAL_MAIN_SCENE, scene_label

NO_SCENE_TEXT = "车主未说明场景"


def scene_text(main: str | None, sub: str | None = None, stage: str | None = None) -> str:
    """卡或体验的场景写法：v4.10 起只有用车场景；之前的卡是场景单元，或"场景未说明"（场景为空）。"""
    if not main:
        return "场景未说明"
    return f"{scene_label(main)} › {sub} › {stage}" if sub else main


def group_scene(main_scene: str | None) -> str:
    return main_scene or GENERAL_MAIN_SCENE


def no_scene(main_scene: str | None, note: dict[str, Any] | None, owner_count: int) -> bool:
    if not main_scene:
        return True
    return main_scene == GENERAL_MAIN_SCENE and 2 * int((note or {}).get("no_scene") or 0) > owner_count


def basis_label(basis: dict[str, Any]) -> str:
    if basis.get("kind") == "purpose":
        return f"购车用途：{basis.get('purpose')}"
    return f"「{basis.get('quote')}」"


def scene_note_text(main_scene: str | None, note: dict[str, Any] | None) -> str:
    """导出的"场景说明"列：具体场景的卡写依据；通用卡写没说明场景的、特殊情形的车主数和零散场景。"""
    if not main_scene:
        return NO_SCENE_TEXT  # v4.10 前"场景未说明"的卡
    note = note or {}
    parts = []
    if main_scene == GENERAL_MAIN_SCENE:
        if note.get("no_scene"):
            parts.append(f"{note['no_scene']} 位车主未说明场景")
        if note.get("general"):
            parts.append(f"{note['general']} 位属于补能、停车等特殊情形")
        scattered = note.get("scattered") or []
        if scattered:
            parts.append("零散场景：" + "、".join(f"{s['main']} {s['owners']} 位" for s in scattered[:5]))
    basis = note.get("basis") or []
    if basis:
        parts.append("依据：" + "；".join(basis_label(b) for b in basis[:3]))
    return "；".join(parts)
