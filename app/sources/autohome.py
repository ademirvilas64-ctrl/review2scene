"""汽车之家采集：搜索车系 → 翻页口碑列表 → 抓详情页分段。

接口写法来自 sou.autohome.com.cn 前端（v4.4 实测），分段解析来自 k.autohome.com.cn 详情页。
限速：默认 1.5 秒 + 0–0.5 秒抖动，可由调用方传入。
"""

from __future__ import annotations

import asyncio
import html as html_mod
import json
import logging
import random
import re
import urllib.parse
import uuid
from typing import Any

import httpx

logger = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
SEARCH_URL = "https://sou.api.autohome.com.cn/v1/search"
LIST_URL = "https://koubeiipv6.app.autohome.com.cn/pc/series/list"
DETAIL_URL = "https://k.autohome.com.cn/detail/view_{show_id}.html"
# 车型库（v4.14）：汽车之家车型对比页加载的公开文件，一次带出全部品牌、厂商、车系（GBK 编码的 JS）
CATALOG_URL = "https://car.autohome.com.cn/javascript/NewSpecCompare.js"
STOPPED_SUFFIX = "(停售)"

# 识别验证码 / 拦截页的关键词
BLOCK_SIGNALS = ["safety.autohome.com.cn", "验证码", "captcha"]


class AutohomeBlocked(RuntimeError):
    """遇到风控或验证码，采集已暂停。"""


class AutohomeClient:
    def __init__(
        self,
        interval_ms: int = 1500,
        jitter_ms: int = 500,
        max_retries: int = 3,
    ) -> None:
        self.interval_ms = interval_ms
        self.jitter_ms = jitter_ms
        self.max_retries = max_retries
        self._uid = str(uuid.uuid4())
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "AutohomeClient":
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0),
            headers={"User-Agent": UA},
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # ── 限速 ───────────────────────────────────────────────────────────────

    async def _pause(self) -> None:
        delay = (self.interval_ms + random.randint(0, self.jitter_ms)) / 1000
        await asyncio.sleep(delay)

    # ── GET 封装（重试 + 拦截检测） ────────────────────────────────────────

    async def _request(self, url: str, *, params: dict | None = None, referer: str) -> httpx.Response:
        assert self._client is not None
        last_err: Exception = RuntimeError("未请求")
        for attempt in range(self.max_retries):
            if attempt:
                await asyncio.sleep(2 ** attempt)
            try:
                resp = await self._client.get(url, params=params, headers={"Referer": referer})
            except httpx.HTTPError as exc:
                last_err = exc
                logger.warning("请求失败（第 %d 次）：%s", attempt + 1, exc)
                continue
            head = resp.text[:3000]
            if resp.status_code in (403, 429) or any(s in head for s in BLOCK_SIGNALS) \
                    or "safety.autohome.com.cn" in str(resp.url):
                raise AutohomeBlocked(
                    f"HTTP {resp.status_code}，疑似被汽车之家风控拦截，已暂停采集"
                )
            if resp.status_code >= 500:
                last_err = RuntimeError(f"HTTP {resp.status_code}")
                continue
            return resp
        raise last_err

    async def _get(self, url: str, *, params: dict | None = None, referer: str) -> tuple[int, str]:
        resp = await self._request(url, params=params, referer=referer)
        return resp.status_code, resp.text

    # ── 车型库（v4.14）─────────────────────────────────────────────────────

    async def fetch_catalog(self) -> list[dict[str, Any]]:
        """取汽车之家车型库：全部品牌和车系，一次请求（PLAN §5.1 v4.14）。"""
        resp = await self._request(CATALOG_URL, referer="https://www.autohome.com.cn/")
        if resp.status_code != 200:
            raise RuntimeError(f"车型库返回 HTTP {resp.status_code}")
        rows = parse_catalog(resp.content)
        logger.info("车型库：%d 款车系", len(rows))
        return rows

    async def series_review_count(self, series_id: int) -> int:
        """这款车在汽车之家上的口碑总数（口碑列表第 1 页的 rowcount）。"""
        result = await self.fetch_review_list_page(series_id, 1)
        return int(result.get("rowcount") or 0)

    # ── 车系搜索 ───────────────────────────────────────────────────────────

    def _search_params(self, q: str) -> dict[str, Any]:
        ext = {
            "chl": "", "plat": "pc", "pf": "h5", "bbsId": "", "q": q,
            "offset": 0, "size": 10, "modify": "0", "cityid": "110100",
            "perscont": "1", "version": "1.0.3", "box_count": 0,
        }
        return {
            "uuid": self._uid, "source": "pc", "is_base_exp": 0,
            "modify": 0, "pid": 90300023, "q": q,
            "offset": 0, "size": 10, "page": 1,
            "ext": json.dumps(ext, ensure_ascii=False, separators=(",", ":")),
        }

    @staticmethod
    def _series_from_payload(payload: dict) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen: set[int] = set()

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                sid = node.get("seriesid")
                name = node.get("seriesname")
                if isinstance(sid, int) and sid > 0 and name and sid not in seen:
                    # 排行榜模块里的车系和查询词无关，跳过
                    seen.add(sid)
                    found.append({"seriesid": sid, "seriesname": name, "brand": node.get("brandname") or ""})
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node[:50]:
                    walk(v)

        for item in (payload.get("result") or {}).get("itemlist") or []:
            kind = str(((item or {}).get("iteminfo") or {}).get("type") or "")
            if "ranking" in kind:
                continue
            walk(item)
        return found

    async def search_series(self, query: str) -> list[dict[str, Any]]:
        """按名称搜索，返回候选车系列表。"""
        _, text = await self._get(
            SEARCH_URL,
            params=self._search_params(query),
            referer="https://sou.autohome.com.cn/",
        )
        payload = json.loads(text)
        results = self._series_from_payload(payload)
        logger.info("搜索「%s」→ %d 个候选", query, len(results))
        return results

    # ── 口碑列表 ───────────────────────────────────────────────────────────

    async def fetch_review_list_page(self, series_id: int, page: int) -> dict[str, Any]:
        """获取一页口碑列表，返回包含 rowcount / pagecount / list 的 result 对象。"""
        await self._pause()
        params = {
            "pm": 3, "seriesId": series_id, "pageIndex": page,
            "pageSize": 20, "yearid": 0, "ge": 0, "seriesSummaryKey": 0, "order": 0,
        }
        _, text = await self._get(LIST_URL, params=params, referer="https://k.autohome.com.cn/")
        data = json.loads(text)
        result = data.get("result") or {}
        if data.get("returncode") != 0:
            raise RuntimeError(f"口碑列表接口异常：returncode={data.get('returncode')}")
        return result

    # ── 口碑详情 HTML 解析 ─────────────────────────────────────────────────

    async def fetch_review_detail(self, show_id: str) -> tuple[str, list[dict[str, Any]]]:
        """返回 (raw_html, sections)；sections 按页面原始顺序排列，见 parse_sections。"""
        await self._pause()
        url = DETAIL_URL.format(show_id=show_id)
        _, html = await self._get(url, referer="https://k.autohome.com.cn/")
        html = html.replace("\x00", "")  # 个别页面含 NUL 字符，Postgres 的 text 存不了
        sections = parse_sections(html)
        if not sections:
            logger.warning("口碑 %s 没有解析出分段，页面结构可能变了", show_id)
        return html, sections


def purpose_names(item: dict[str, Any]) -> list[str] | None:
    """列表里车主勾选的购车用途（PLAN §5.1 v4.10）：[{"id": 1, "name": "上下班"}, …] → ["上下班", …]。

    2024 年起发表的口碑这一项是空列表（汽车之家不再收集）；接口里没有这个字段时返回 None，不覆盖已存的值。
    """
    raw = item.get("purposes")
    if not isinstance(raw, list):
        return None
    names = []
    for p in raw:
        name = str(p.get("name") or "").strip() if isinstance(p, dict) else ""
        if name and name not in names:
            names.append(name)
    return names


# ── 口碑详情 HTML 解析 ─────────────────────────────────────────────────────────

# 页面里标签内的空白并不规整（实测有 `<div  class="kb-conplus">`），正则都按空白宽松匹配。
# 正文分段：<div class="space kb-item"> 里第一个元素是 <h1>标题 [星级 <span class="star-num">分</span>]</h1>，
# 紧跟 <p class="kb-item-msg">正文</p>。只认这个容器：页面下方"相关车系推荐"之类也有 <h1> 和同名段落。
_MSG_OPEN = r'<p\s+class="kb-item-msg"\s*>'
# 标题部分不许跨过 </h1>：否则别处的 <h1>（例如脚本字符串里的）会一路连到后面真正的分段
_SECTION_RE = re.compile(
    r'<div\s+class="[^"]*\bkb-item\b[^"]*"\s*>\s*<h1\s*>(?P<head>(?:(?!</h1>).)*)</h1>\s*'
    + _MSG_OPEN + r"(?P<body>.*?)</p>",
    re.S,
)
# 追加口碑：<div class="kb-conplus"> … <span>购车1年2个月后追加口碑 | 2026-08-29</span> … <p class="kb-item-msg">
_APPEND_START_RE = re.compile(r'<div\s+class="kb-conplus"\s*>')
_APPEND_HEAD_RE = re.compile(r"<span\s*>(?P<head>[^<]*追加口碑[^<]*)</span>")
_MSG_RE = re.compile(_MSG_OPEN + r"(?P<body>.*?)</p>", re.S)
_SCORE_RE = re.compile(r'class="star-num"\s*>\s*([1-5])\s*<')


def _plain(fragment: str) -> str:
    text = html_mod.unescape(re.sub(r"<[^>]+>", "", fragment))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in text.split("\n")]
    return "\n".join(lines).strip()


def parse_sections(html: str) -> list[dict[str, Any]]:
    """按页面原始顺序解析口碑分段：[{name, score, body, note}]。

    只认分段的固定结构，不在全文里找标题词（页面别处的"QQ 空间"分享按钮之类会被误认）。
    追加口碑单独成段，name 为"追加口碑"，note 保留"购车1年2个月后追加口碑 | 2026-08-29"。
    """
    sections: list[dict[str, Any]] = []
    for m in _SECTION_RE.finditer(html):
        head = m.group("head")
        name = _plain(head.split("<", 1)[0])
        body = _plain(m.group("body"))
        if not name or not body:
            continue
        score_m = _SCORE_RE.search(head)
        sections.append({
            "name": name,
            "score": int(score_m.group(1)) if score_m else None,
            "body": body,
            "note": None,
        })
    starts = [m.start() for m in _APPEND_START_RE.finditer(html)]
    for i, start in enumerate(starts):
        block = html[start: starts[i + 1] if i + 1 < len(starts) else len(html)]
        head_m = _APPEND_HEAD_RE.search(block)
        msg = _MSG_RE.search(block)  # 每次追加只有一段正文；只取第一段，免得把页面后面的内容带进来
        body = _plain(msg.group("body")) if msg else ""
        if body:
            sections.append({
                "name": "追加口碑",
                "score": None,
                "body": body,
                "note": _plain(head_m.group("head")) if head_m else None,
            })
    return sections


# ── 车型库解析（v4.14）─────────────────────────────────────────────────────────

_CATALOG_RE = re.compile(r"=\s*(\[.*\])\s*;?\s*$", re.S)


def parse_catalog(raw: bytes) -> list[dict[str, Any]]:
    """解析车型库文件：`var listCompare$100=[{I 品牌编号, N 品牌, List:[{I 厂商编号, N 厂商, List:[{I, N}]}]}]`。

    返回 [{seriesid, name, brand, brand_id, factory, on_sale}]；车系名带「(停售)」的去掉后缀、记成停售。
    同一车系出现在两个厂商下时只留第一次。"""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", errors="replace")
    m = _CATALOG_RE.search(text)
    if not m:
        raise ValueError("车型库文件格式变了：找不到车系列表")
    rows: list[dict[str, Any]] = []
    seen: set[int] = set()
    for brand in json.loads(m.group(1)):
        for factory in brand.get("List") or []:
            for series in factory.get("List") or []:
                sid, name = series.get("I"), str(series.get("N") or "").strip()
                if not isinstance(sid, int) or sid <= 0 or not name or sid in seen:
                    continue
                seen.add(sid)
                stopped = name.endswith(STOPPED_SUFFIX)
                rows.append({
                    "seriesid": sid,
                    "name": name[: -len(STOPPED_SUFFIX)].strip() if stopped else name,
                    "brand": str(brand.get("N") or "").strip(),
                    "brand_id": brand.get("I"),
                    "factory": str(factory.get("N") or "").strip(),
                    "on_sale": not stopped,
                })
    return rows


# ── 便利函数（供 stages 里使用）─────────────────────────────────────────────

def normalize_query(name: str) -> list[str]:
    """把用户输入的车型名扩展成几种写法，提高搜索命中率。"""
    variants: list[str] = [name]
    # "坦克300" ↔ "坦克 300"
    spaced = re.sub(r"([^\d])(\d)", r"\1 \2", name)
    if spaced != name:
        variants.append(spaced)
    compact = re.sub(r"\s+", "", name)
    if compact != name:
        variants.append(compact)
    return list(dict.fromkeys(variants))  # 去重保序
