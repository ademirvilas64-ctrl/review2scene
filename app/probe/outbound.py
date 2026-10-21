"""③ 其他外网：小红书、场景库网页与 stories.json、GitHub、国内公网基线。

只访问固定地址，不接受页面传入的 URL。
"""

import asyncio
import json
import time
from typing import Any

import httpx
from fastapi import APIRouter

from app.probe import jobs

router = APIRouter()

STORY_KEYS = [
    "id", "row", "market", "positioning", "mainScene", "subScene", "mainRole", "mainSeat", "otherRoles",
    "otherSeats", "stage", "story", "pain", "source", "insight", "valueTheme", "userValue", "type",
    "productSubcategory", "productFamily", "featureLogic", "productType", "computePlatform", "title",
    "storyboard", "oldTag",
]
TARGETS = [
    ("小红书网页", "https://www.xiaohongshu.com/explore", None),
    ("场景库网页（GitHub Pages）", "https://modelbest-supermate.github.io/cabin-scenario-library/", None),
    ("场景库数据 stories.json",
     "https://raw.githubusercontent.com/modelbest-supermate/cabin-scenario-library/main/stories.json", "stories"),
    ("GitHub", "https://github.com/", None),
    ("百度（国内公网基线）", "https://www.baidu.com/", None),
]


def check_stories(text: str) -> tuple[bool, str]:
    try:
        items = json.loads(text)
    except ValueError:
        return False, "不是合法 JSON"
    if not isinstance(items, list) or not items:
        return False, "不是非空数组"
    keys_ok = all(isinstance(it, dict) and list(it.keys()) == STORY_KEYS for it in items)
    return keys_ok, f"{len(items)} 条；26 个字段{'一致' if keys_ok else '不一致'}"


async def _check(client: httpx.AsyncClient, name: str, url: str, parse: str | None) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        resp = await client.get(url)
    except httpx.HTTPError as exc:
        return {"case": name, "url": url, "pass": False, "latency_ms": round((time.perf_counter() - started) * 1000),
                "note": f"{type(exc).__name__}: {exc}"[:300]}
    step: dict[str, Any] = {"case": name, "url": url, "http": resp.status_code,
                            "latency_ms": round((time.perf_counter() - started) * 1000),
                            "pass": resp.status_code < 400, "note": f"{len(resp.content)} 字节，最终地址 {resp.url.host}"}
    if parse == "stories" and resp.status_code == 200:
        ok, note = check_stories(resp.text)
        step.update(**{"pass": ok, "note": note})
    return step


@router.post("/outbound")
async def start_outbound_probe() -> dict:
    async def work(job: jobs.Job) -> None:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"}
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0), headers=headers, follow_redirects=True) as client:
            for step in await asyncio.gather(*[_check(client, *t) for t in TARGETS]):
                job.add(step)
        job.summary = {"passed": sum(1 for s in job.steps if s.get("pass")), "total": len(job.steps)}

    return jobs.start("outbound", work).as_dict()
