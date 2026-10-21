"""汽车之家采集：搜索车系 → 翻页口碑列表 → 抓详情页分段。

接口写法来自 sou.autohome.com.cn 前端（v4.4 实测），分段解析来自 k.autohome.com.cn 详情页。
限速：默认 1.5 秒 + 0–0.5 秒抖动，可由调用方传入。
"""

from __future__ import annotations

import asyncio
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

SECTION_TITLES = [
    "最满意", "最不满意", "空间", "驾驶感受", "续航",
    "外观", "内饰", "性价比", "智能化", "配置", "舒适性", "油耗", "电耗", "追加口碑",
]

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

    async def _get(self, url: str, *, params: dict | None = None, referer: str) -> tuple[int, str]:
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
            text = resp.text
            if resp.status_code in (403, 429) or any(s in text[:3000] for s in BLOCK_SIGNALS):
                raise AutohomeBlocked(
                    f"HTTP {resp.status_code}，疑似被汽车之家风控拦截，已暂停采集"
                )
            if resp.status_code >= 500:
                last_err = RuntimeError(f"HTTP {resp.status_code}")
                continue
            return resp.status_code, text
        raise last_err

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

    async def fetch_review_detail(self, show_id: str) -> tuple[str, dict[str, Any]]:
        """返回 (raw_html, sections)；sections = {段名: {text, score}}。"""
        await self._pause()
        url = DETAIL_URL.format(show_id=show_id)
        _, html = await self._get(url, referer="https://k.autohome.com.cn/")
        sections = self._parse_sections(html)
        return html, sections

    @staticmethod
    def _parse_sections(html: str) -> dict[str, Any]:
        """从服务端渲染的详情页里解析分段正文和分数。"""
        # 去掉 script / style
        clean = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
        plain = re.sub(r"<[^>]+>", "\n", clean)
        import html as html_mod
        plain = html_mod.unescape(plain)
        lines = [ln.strip() for ln in plain.split("\n") if ln.strip()]

        sections: dict[str, Any] = {}
        i = 0
        while i < len(lines):
            title = lines[i]
            if title in SECTION_TITLES:
                score: int | None = None
                text_parts: list[str] = []
                j = i + 1
                while j < len(lines) and lines[j] not in SECTION_TITLES:
                    tok = lines[j]
                    # 汽车之家分段里紧跟在标题后的纯数字是维度分（1-5）
                    if score is None and re.fullmatch(r"[1-5]", tok) and not text_parts:
                        score = int(tok)
                    else:
                        text_parts.append(tok)
                    j += 1
                text = " ".join(text_parts).strip()
                if text:
                    sections[title] = {"text": text, "score": score}
                i = j
            else:
                i += 1
        return sections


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
