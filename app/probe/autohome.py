"""③ 汽车之家：搜索 6 个历史上解析失败的车型名 → 抓口碑列表第 1 页 → 抓 1 条口碑详情。

共 8 次请求，间隔 1.5–2.0 秒；遇到 403 / 429、跳转 safety.autohome.com.cn 或验证码页立即停止，不绕过。
同一时间只允许一个汽车之家探测任务。
"""

import asyncio
import json
import random
import re
import time
import uuid
from typing import Any

import httpx
from fastapi import APIRouter

from app.probe import jobs

router = APIRouter()

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
NAMES = ["坦克300", "坦克 300", "奔驰S", "奔驰s级", "奔驰S级", "保时捷911"]
SEARCH_URL = "https://sou.api.autohome.com.cn/v1/search"
LIST_URL = "https://koubeiipv6.app.autohome.com.cn/pc/series/list"
DETAIL_URL = "https://k.autohome.com.cn/detail/view_{show_id}.html"
SEGMENT_TITLES = ["最满意", "最不满意", "空间", "驾驶感受", "续航", "外观", "内饰", "性价比", "智能化", "配置", "舒适性", "油耗", "电耗"]


class Blocked(Exception):
    pass


def search_params(q: str, uid: str, size: int = 10) -> dict[str, Any]:
    """与 sou.autohome.com.cn 前端一致：查询词同时放在 q 和 ext 里，只放 q 时接口收不到。"""
    ext = {
        "chl": "", "plat": "pc", "pf": "h5", "bbsId": "", "q": q, "offset": 0, "size": size,
        "modify": "0", "cityid": "110100", "perscont": "1", "version": "1.0.3", "box_count": 0,
    }
    return {
        "uuid": uid, "source": "pc", "is_base_exp": 0, "modify": 0, "pid": 90300023, "q": q,
        "offset": 0, "size": size, "page": 1, "ext": json.dumps(ext, ensure_ascii=False, separators=(",", ":")),
    }


def series_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """从搜索结果里找车系（seriesid + seriesname），跳过排行榜之类与查询无关的模块。"""
    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            sid, name = node.get("seriesid"), node.get("seriesname")
            if isinstance(sid, int) and sid > 0 and name and sid not in seen:
                seen.add(sid)
                found.append({"seriesid": sid, "seriesname": name, "brand": node.get("brandname") or ""})
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for item in (payload.get("result") or {}).get("itemlist") or []:
        kind = str(((item or {}).get("iteminfo") or {}).get("type") or "")
        if "ranking" in kind:
            continue
        walk(item)
    return found


def block_reason(resp: httpx.Response, text: str) -> str | None:
    if resp.status_code in (403, 429):
        return f"HTTP {resp.status_code}"
    if "safety.autohome" in resp.url.host or "safety.autohome.com.cn" in text[:5000]:
        return "跳转到汽车之家安全验证页"
    if "验证码" in text and not any(t in text for t in SEGMENT_TITLES) and not text.lstrip().startswith("{"):
        return "页面要求输入验证码"
    return None


async def _get(client: httpx.AsyncClient, url: str, *, params: dict | None = None, referer: str) -> tuple[httpx.Response, str, int]:
    started = time.perf_counter()
    resp = await client.get(url, params=params, headers={"Referer": referer})
    text = resp.text
    latency = round((time.perf_counter() - started) * 1000)
    reason = block_reason(resp, text)
    if reason:
        raise Blocked(reason)
    return resp, text, latency


async def _pause() -> None:
    await asyncio.sleep(1.5 + random.random() * 0.5)


async def run_probe(job: jobs.Job) -> None:
    uid = str(uuid.uuid4())
    first_series: dict[str, Any] | None = None
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0), headers={"User-Agent": UA}, follow_redirects=True) as client:
        try:
            for i, name in enumerate(NAMES):
                if i:
                    await _pause()
                resp, text, latency = await _get(client, SEARCH_URL, params=search_params(name, uid),
                                                 referer="https://sou.autohome.com.cn/")
                candidates = series_candidates(json.loads(text)) if resp.status_code == 200 else []
                job.add({"case": f"搜索「{name}」", "http": resp.status_code, "latency_ms": latency,
                         "pass": bool(candidates),
                         "note": " / ".join(f"{c['seriesname']}（{c['seriesid']}）" for c in candidates[:3]) or "无车系候选"})
                if candidates and not first_series:
                    first_series = candidates[0]

            if not first_series:
                return
            await _pause()
            params = {"pm": 3, "seriesId": first_series["seriesid"], "pageIndex": 1, "pageSize": 20,
                      "yearid": 0, "ge": 0, "seriesSummaryKey": 0, "order": 0}
            resp, text, latency = await _get(client, LIST_URL, params=params, referer="https://k.autohome.com.cn/")
            result = (json.loads(text).get("result") or {}) if resp.status_code == 200 else {}
            items = result.get("list") or []
            job.add({"case": f"口碑列表（{first_series['seriesname']}）", "http": resp.status_code, "latency_ms": latency,
                     "pass": bool(items),
                     "note": f"共 {result.get('rowcount')} 条、{result.get('pagecount')} 页；本页 {len(items)} 条"})
            show_id = next((it.get("showId") for it in items if it.get("showId")), None)
            if not show_id:
                return

            await _pause()
            resp, text, latency = await _get(client, DETAIL_URL.format(show_id=show_id), referer="https://k.autohome.com.cn/")
            plain = re.sub(r"<[^>]+>", "\n", re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S))
            lines = [ln.strip() for ln in plain.split("\n") if ln.strip()]
            titles = [t for t in SEGMENT_TITLES if t in lines]
            job.add({"case": "口碑详情（服务端渲染）", "http": resp.status_code, "latency_ms": latency,
                     "pass": resp.status_code == 200 and len(titles) >= 2,
                     "note": f"{len(text)} 字节；识别到分段：{'、'.join(titles) or '无'}"})
        except Blocked as exc:
            job.add({"case": "被拦截，已停止", "pass": False, "note": str(exc)})
            job.summary["blocked"] = str(exc)
    job.summary.update(passed=sum(1 for s in job.steps if s.get("pass") is True), total=len(job.steps))


@router.post("/autohome")
async def start_autohome_probe() -> dict:
    existing = jobs.running("autohome")
    return (existing or jobs.start("autohome", run_probe)).as_dict()
