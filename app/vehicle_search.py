"""车型模糊搜索（PLAN §5.1 v4.14）：在本地车型库里按品牌、车系、型号片段、拼音、别名匹配。

纯函数，不碰数据库和网络；车型库的存取见 app/vehicle_catalog.py。

分档（越小越靠前）：完全匹配 > 品牌 > 前缀 > 包含 > 同音（拼音）> 别名。
同一档里：型号整段对上的在前（「M9」先出 M9、后出 M90）、在售在前、本平台研究过的在前、名字短的在前。
一个都没对上时，给「你是不是要找」：和输入只差一个字的车系，最多 5 个。
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

ALIASES_PATH = Path(__file__).parent / "vocab" / "vehicle_aliases.json"

MAX_RESULTS = 30
MAX_SUGGESTIONS = 5

TIER_EXACT, TIER_BRAND, TIER_PREFIX, TIER_CONTAINS, TIER_PINYIN, TIER_ALIAS = range(6)
TIER_NAMES = {
    TIER_EXACT: "exact", TIER_BRAND: "brand", TIER_PREFIX: "prefix", TIER_CONTAINS: "contains",
    TIER_PINYIN: "pinyin", TIER_ALIAS: "alias",
}

# 规整时去掉的字符：空白和常见连接符（「坦克 300」「DM-i」「AITO·问界」两边写法一致）
_DROP_RE = re.compile(r"[\s\-_·.・•—–/]+")
_LATIN = re.compile(r"[a-z0-9]")
_ASCII_WORD = re.compile(r"^[a-z0-9]+$")


def normalize(text: str) -> str:
    """全角转半角、字母转小写、去掉空格和连接符。"""
    return _DROP_RE.sub("", unicodedata.normalize("NFKC", text or "").lower())


@lru_cache(maxsize=4096)
def pinyin_of(text: str) -> tuple[str, str]:
    """(全拼, 首字母)，都已规整；非汉字原样保留（「问界M9」→ wenjiem9 / wjm9）。"""
    from pypinyin import Style, lazy_pinyin

    norm = normalize(text)
    if not norm:
        return "", ""
    full = normalize("".join(lazy_pinyin(norm)))
    initials = normalize("".join(lazy_pinyin(norm, style=Style.FIRST_LETTER)))
    return full, initials


def brand_tokens(brand: str) -> set[str]:
    """品牌的几种叫法：整个品牌名、空格分开的各段（「AITO 问界」→ 问界）、去掉「汽车」的（「理想汽车」→ 理想）。"""
    tokens = {normalize(brand)}
    tokens.update(normalize(part) for part in (brand or "").split())
    for t in list(tokens):
        if t.endswith("汽车") and len(t) > 3:
            tokens.add(t[:-2])
    tokens.discard("")
    return tokens


@dataclass
class Entry:
    """车型库里的一款车系，带上规整后的各种写法。"""

    id: int
    name: str
    brand: str
    on_sale: bool = True
    factory: str = ""
    name_norm: str = ""
    fulls: set[str] = field(default_factory=set)      # 车系名、「品牌 + 车系名」
    brands: set[str] = field(default_factory=set)     # 品牌的几种叫法
    py_fulls: set[str] = field(default_factory=set)
    ini_fulls: set[str] = field(default_factory=set)
    py_brands: set[str] = field(default_factory=set)

    @classmethod
    def build(cls, id: int, name: str, brand: str, on_sale: bool = True, factory: str = "") -> "Entry":
        n = normalize(name)
        tokens = brand_tokens(brand)
        fulls = {n} | {t + n for t in tokens if not n.startswith(t)}
        fulls.discard("")
        py_fulls, ini_fulls, py_brands = set(), set(), set()
        for f in fulls:
            full, ini = pinyin_of(f)
            py_fulls.add(full)
            ini_fulls.add(ini)
        for t in tokens:
            py_brands.add(pinyin_of(t)[0])
        return cls(id=id, name=name, brand=brand, on_sale=on_sale, factory=factory, name_norm=n, fulls=fulls,
                   brands=tokens, py_fulls=py_fulls - {""}, ini_fulls=ini_fulls - {""}, py_brands=py_brands - {""})


def _whole(f: str, q: str) -> bool:
    """q 在 f 里是不是整段：字母数字开头 / 结尾的输入，前后不能紧挨着别的字母数字（M9 对 M90 不算整段）。"""
    start = f.find(q)
    while start >= 0:
        end = start + len(q)
        left = start == 0 or not (_LATIN.match(q[0]) and _LATIN.match(f[start - 1]))
        right = end == len(f) or not (_LATIN.match(q[-1]) and _LATIN.match(f[end]))
        if left and right:
            return True
        start = f.find(q, start + 1)
    return False


def _text_tier(e: Entry, q: str) -> tuple[int, bool] | None:
    """文字档：(档, 是否整段)。"""
    if q in e.fulls:
        return TIER_EXACT, True
    if q in e.brands:
        return TIER_BRAND, True
    pre = [f for f in e.fulls if f.startswith(q)]
    if pre:
        return TIER_PREFIX, any(_whole(f, q) for f in pre)
    if len(q) >= 2 and any(t.startswith(q) for t in e.brands):
        return TIER_PREFIX, True
    hit = [f for f in e.fulls if q in f]
    if hit:
        return TIER_CONTAINS, any(_whole(f, q) for f in hit)
    return None


def _pinyin_tier(e: Entry, qp: str, qi: str, ascii_word: bool) -> int | None:
    """同音档里的细分：0 全拼相同 / 1 全拼前缀 / 2 首字母 / 3 全拼包含；对不上返回 None。"""
    if len(qp) < 2:
        return None
    if qp in e.py_fulls or qp in e.py_brands:
        return 0
    if len(qp) >= 3 and (any(f.startswith(qp) for f in e.py_fulls) or any(b.startswith(qp) for b in e.py_brands)):
        return 1
    if ascii_word and len(qi) >= 2 and any(f.startswith(qi) for f in e.ini_fulls):
        return 2
    if len(qp) >= 4 and any(qp in f for f in e.py_fulls):
        return 3
    return None


@lru_cache(maxsize=1)
def load_aliases(path: str = str(ALIASES_PATH)) -> dict[str, list[str]]:
    """常用叫法对照表：{别名: [汽车之家上的叫法, …]}，键已规整、长的在前。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    table: dict[str, list[str]] = {}
    for key, value in raw.items():
        if key.startswith("_"):
            continue
        targets = [value] if isinstance(value, str) else list(value)
        table[normalize(key)] = targets
    return dict(sorted(table.items(), key=lambda kv: -len(kv[0])))


def alias_queries(q: str, aliases: dict[str, list[str]]) -> list[tuple[str, str, str]]:
    """输入以别名开头的，换成汽车之家上的叫法：[(换后的输入, 别名, 叫法)]。"""
    out = []
    for key, targets in aliases.items():
        if key and q.startswith(key):
            out.extend((normalize(t) + q[len(key):], key, t) for t in targets)
            break  # 只换最长的那个别名
    return out


@dataclass
class Hit:
    entry: Entry
    tier: int
    sub: int = 0
    whole: bool = True
    reason: str = ""


class CatalogIndex:
    """车型库的内存索引。"""

    def __init__(self, entries: Iterable[Entry]):
        self.entries = list(entries)
        self.by_id = {e.id: e for e in self.entries}

    @classmethod
    def from_rows(cls, rows: Iterable[dict[str, Any]]) -> "CatalogIndex":
        return cls(
            Entry.build(r["seriesid"], r["name"], r["brand"], r.get("on_sale", True), r.get("factory") or "")
            for r in rows
        )

    def search(
        self,
        query: str,
        studied: set[int] | frozenset[int] = frozenset(),
        aliases: dict[str, list[str]] | None = None,
        limit: int = MAX_RESULTS,
    ) -> tuple[list[Hit], int]:
        """返回 (排好序的前 limit 个, 一共对上几个)。"""
        q = normalize(query)
        if not q:
            return [], 0
        best: dict[int, Hit] = {}

        def keep(hit: Hit) -> None:
            old = best.get(hit.entry.id)
            if old is None or (hit.tier, hit.sub, not hit.whole) < (old.tier, old.sub, not old.whole):
                best[hit.entry.id] = hit

        for e in self.entries:
            t = _text_tier(e, q)
            if t:
                keep(Hit(e, t[0], 0, t[1]))
        qp, qi = pinyin_of(q)
        ascii_word = bool(_ASCII_WORD.match(q))
        for e in self.entries:
            if e.id in best:
                continue
            sub = _pinyin_tier(e, qp, qi, ascii_word)
            if sub is not None:
                keep(Hit(e, TIER_PINYIN, sub, True, "按读音匹配"))
        for q2, key, target in alias_queries(q, aliases if aliases is not None else load_aliases()):
            for e in self.entries:
                t = _text_tier(e, q2)
                if t:
                    keep(Hit(e, TIER_ALIAS, t[0], t[1], f"「{key}」按「{target}」找"))

        hits = sorted(best.values(), key=lambda h: _rank(h, studied))
        return hits[:limit], len(hits)

    def suggest(
        self, query: str, studied: set[int] | frozenset[int] = frozenset(), limit: int = MAX_SUGGESTIONS,
    ) -> list[Entry]:
        """你是不是要找：和输入只差一个字的车系（错一个、多一个、少一个都算）。"""
        q = normalize(query)
        if len(q) < 2:
            return []
        found = []
        for e in self.entries:
            if any(_near(q, f) for f in e.fulls | {e.name_norm}):
                found.append(e)
        found.sort(key=lambda e: (not e.on_sale, e.id not in studied, len(e.name), e.name))
        return found[:limit]


def _rank(h: Hit, studied: set[int] | frozenset[int]) -> tuple:
    e = h.entry
    return (h.tier, h.sub, not h.whole, not e.on_sale, e.id not in studied, len(e.name), e.name, e.id)


def _within_one(a: str, b: str) -> bool:
    """编辑距离是否不超过 1。"""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = 0
    while i < la and a[i] == b[i]:
        i += 1
    if la == lb:
        return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


def _near(q: str, f: str) -> bool:
    """q 和 f 整体只差一个字；q 不短于 3 个字时，q 和 f 里的某一段只差一个字也算（「es9」→ 蔚来ES8）。"""
    if _within_one(q, f):
        return True
    if len(q) < 3:
        return False
    for size in (len(q) - 1, len(q), len(q) + 1):
        for start in range(0, max(0, len(f) - size) + 1):
            part = f[start: start + size]
            if len(part) == size and _within_one(q, part) and _whole(f, part):
                return True
    return False


def hit_dict(h: Hit) -> dict[str, Any]:
    e = h.entry
    return {
        "seriesid": e.id, "seriesname": e.name, "brand": e.brand, "on_sale": e.on_sale,
        "match": TIER_NAMES[h.tier], "reason": h.reason,
    }


def match_studies(query: str, studies: list[dict[str, Any]]) -> list[int]:
    """研究记录搜索（PLAN §10.3 v4.14）：车型用同一套匹配规则，另外按研究编号（「R2S-6」「6」）、发起人、
    研究用途（v4.16）搜。

    studies：[{id, short_id, initiator, purpose, series: [(车系编号, 车系名, 品牌)]}]；返回对上的研究 id，顺序不变。"""
    q = normalize(query)
    if not q:
        return [s["id"] for s in studies]
    entries = {sid: Entry.build(sid, name, brand or "") for s in studies for sid, name, brand in s["series"]}
    hits, _ = CatalogIndex(entries.values()).search(query, limit=len(entries) or 1)
    series_hit = {h.entry.id for h in hits}
    ascii_word = bool(_ASCII_WORD.match(q))
    out = []
    for s in studies:
        who = normalize(s.get("initiator") or "")
        purpose = normalize(s.get("purpose") or "")
        by_id = normalize(s["short_id"]).startswith(q) or (q.isdigit() and int(q) == s["id"])
        by_who = bool(who) and (q in who or (ascii_word and len(q) >= 2 and q in pinyin_of(who)[0]))
        by_purpose = bool(purpose) and q in purpose
        if by_id or by_who or by_purpose or any(sid in series_hit for sid, _, _ in s["series"]):
            out.append(s["id"])
    return out
