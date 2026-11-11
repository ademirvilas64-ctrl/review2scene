"""入库候选页的量测（PLAN §7.9 v4.12 验收：3000 张规模首屏 1 秒内）。不是测试，手动跑：

    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/r2s_test uv run python tests/bench_marks.py

往测试库（库名必须含 test，会被清空）放 30 个研究 × 100 张卡、3000 个标记，量几个接口的耗时。
"""

import os
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]  # 仓库根（app）和 tests（test_marks_db）

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
STUDIES, CARDS = 30, 100


def timed(label: str, call, rounds: int = 7) -> None:
    spans = []
    for _ in range(rounds):
        start = time.perf_counter()
        res = call()
        spans.append((time.perf_counter() - start) * 1000)
        assert res.status_code == 200, res.text
    size = len(res.content) / 1024
    print(f"{label:<34} 中位 {statistics.median(spans):6.0f} ms   最慢 {max(spans):6.0f} ms   {size:7.0f} KB")


def main() -> None:
    if not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1]:
        sys.exit("先设 TEST_DATABASE_URL（库名含 test）")
    os.environ["DATABASE_URL"] = TEST_URL

    import psycopg
    from fastapi.testclient import TestClient

    from app.main import app
    from app.migrations import run as migrate
    from test_marks_db import seed_study

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    migrate()

    with TestClient(app) as client:
        total = 0
        for n in range(1, STUDIES + 1):
            study_id = seed_study(f"R2S-{n}", CARDS, (101,) if n % 3 else (101, 102))
            ids = [c["id"] for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]]
            out = client.post("/api/marks", json={"card_ids": ids, "name": f"同事{n % 4}", "code": "bench000"}).json()
            total += len(out["marked"])
        print(f"{STUDIES} 个研究 × {CARDS} 张卡，标记 {total} 张\n")

        timed("候选页首批（100 行）", lambda: client.get("/api/marks"))
        timed("候选页第 15 批", lambda: client.get("/api/marks", params={"cursor": 1400}))
        timed("按口碑数排序", lambda: client.get("/api/marks", params={"sort": "reviews"}))
        timed("按来源车型筛选", lambda: client.get("/api/marks", params={"veh": 102}))
        timed("顶部导航的数字", lambda: client.get("/api/marks/summary"))
        timed("单个研究的标记", lambda: client.get("/api/marks/by-study", params={"studies": "7"}))
        merged = ",".join(map(str, range(1, 21)))
        timed("合并查看 20 个研究（2000 张）", lambda: client.get("/api/merged/cards", params={"studies": merged}), 3)
        timed("导出全部 3000 张 XLSX", lambda: client.post("/api/marks/export", json={}), 1)


if __name__ == "__main__":
    main()
