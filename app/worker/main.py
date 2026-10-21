"""worker 进程。

M0 只写心跳：每 10 秒更新一次 m0_heartbeat，验证 worker 组件能经内网连到同一个数据库。
M1 起在这里实现任务循环（PLAN §4）。
"""

import logging
import signal
import socket
import threading
from datetime import datetime, timezone

from app.db import connect

logger = logging.getLogger(__name__)

HEARTBEAT_DDL = """
CREATE TABLE IF NOT EXISTS m0_heartbeat (
    worker text PRIMARY KEY,
    started_at timestamptz NOT NULL,
    beat_at timestamptz NOT NULL,
    beats bigint NOT NULL DEFAULT 1
)
"""
HEARTBEAT_UPSERT = """
INSERT INTO m0_heartbeat (worker, started_at, beat_at) VALUES (%s, %s, now())
ON CONFLICT (worker) DO UPDATE SET beat_at = now(), beats = m0_heartbeat.beats + 1
"""
INTERVAL_S = 10


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from app.worker.loop import run as run_loop
    run_loop()
