"""引文定位与位置换算（PLAN §6.2、§7.1）。

- 模型给的每条引文都要在口碑分段里找到连续子串，记下"分段序号 + 起止位置"。
- 先找逐字子串；找不到时忽略空白、全角/半角、弯直引号的差异再找。命中后存原文里的那一段，
  所以入库的引文永远是原文的逐字子串，模型改动过的空白和标点不会进库。
- 位置按 Python 字符下标（code point）存；接口输出时换算成浏览器字符串用的 UTF-16 下标
  （emoji 等增补平面字符在 UTF-16 里占 2 个单位，不换算高亮会错位）。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

MIN_QUOTE_CHARS = 2  # 折叠后少于 2 个字的引文没法可靠定位

_EXTRA_FOLD = {
    "“": '"', "”": '"', "„": '"', "「": '"', "」": '"', "『": '"', "』": '"',
    "‘": "'", "’": "'",
}


def _fold_char(ch: str) -> str:
    if ch.isspace():
        return ""
    if ch in _EXTRA_FOLD:
        return _EXTRA_FOLD[ch]
    folded = unicodedata.normalize("NFKC", ch)
    return folded.lower() if len(folded) == 1 else ch


def fold(text: str) -> tuple[str, list[int]]:
    """折叠后的文本，以及折叠文本每个字符在原文里的下标。"""
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text):
        f = _fold_char(ch)
        if f:
            chars.append(f)
            index.append(i)
    return "".join(chars), index


@dataclass(frozen=True)
class Located:
    section_pos: int  # 在传入的 bodies 列表里的位置
    start: int
    end: int


class QuoteLocator:
    """在一条口碑的各分段里定位引文；分段折叠结果按需缓存。"""

    def __init__(self, bodies: list[str]) -> None:
        self.bodies = bodies
        self._folded: dict[int, tuple[str, list[int]]] = {}

    def _fold_body(self, pos: int) -> tuple[str, list[int]]:
        if pos not in self._folded:
            self._folded[pos] = fold(self.bodies[pos])
        return self._folded[pos]

    def locate(self, quote: str, hint: int | None = None) -> Located | None:
        """hint：模型标注的分段位置，优先在这一段里找。"""
        order = list(range(len(self.bodies)))
        if hint is not None and 0 <= hint < len(order):
            order.remove(hint)
            order.insert(0, hint)

        q = (quote or "").strip()
        folded_q, _ = fold(q)
        if len(folded_q) < MIN_QUOTE_CHARS:
            return None
        for pos in order:
            at = self.bodies[pos].find(q)
            if at >= 0:
                return Located(pos, at, at + len(q))
        for pos in order:
            folded_body, index = self._fold_body(pos)
            at = folded_body.find(folded_q)
            if at >= 0:
                return Located(pos, index[at], index[at + len(folded_q) - 1] + 1)
        return None


# ── UTF-16 换算 ───────────────────────────────────────────────────────────────

def utf16_units(ch: str) -> int:
    return 2 if ord(ch) > 0xFFFF else 1


class Utf16Index:
    """把同一段文本的 Python 下标批量换算成 UTF-16 下标。"""

    def __init__(self, text: str) -> None:
        prefix = [0]
        for ch in text:
            prefix.append(prefix[-1] + utf16_units(ch))
        self._prefix = prefix

    def __call__(self, cp_index: int) -> int:
        return self._prefix[cp_index]

    @property
    def length(self) -> int:
        return self._prefix[-1]


def to_utf16(text: str, cp_index: int) -> int:
    return sum(utf16_units(ch) for ch in text[:cp_index])


# ── 摘要片段：命中句前后各约 30 字 ────────────────────────────────────────────

SNIPPET_CONTEXT = 30
# 同一句话命中多个节点时的着色优先级（PLAN §7.5）；摘要片段以优先级最高的那个节点所在分段为准
ROLE_PRIORITY = {"原因": 0, "体验": 1, "影响": 2, "应对": 3, "对照": 4, "触点": 5, "情境": 6}


def snippet(body: str, spans: list[tuple[int, int, str]], context: int = SNIPPET_CONTEXT) -> dict:
    """以第一个命中为中心截取摘要。

    spans：[(start, end, key)]，Python 下标。返回的 marks 是相对摘要文本的 UTF-16 位置；
    lead / tail 表示前后是否有省略（省略号由前端另外画，不占位置，避免偏移）。
    """
    if not spans:
        text = body[: context * 2]
        return {"text": text, "lead": False, "tail": len(body) > len(text), "marks": []}
    spans = sorted(spans)
    first_start, first_end, _ = spans[0]
    lo = max(0, first_start - context)
    hi = min(len(body), max(first_end, first_start) + context)
    text = body[lo:hi]
    idx = Utf16Index(text)
    marks = []
    for start, end, key in spans:
        s, e = max(start, lo), min(end, hi)
        if s >= e:
            continue
        marks.append({"start": idx(s - lo), "end": idx(e - lo), "key": key})
    return {"text": text, "lead": lo > 0, "tail": hi < len(body), "marks": marks}
