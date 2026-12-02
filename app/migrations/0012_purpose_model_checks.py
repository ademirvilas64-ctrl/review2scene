"""v4.16 迁移：研究用途、模型最近一次测试结果（PLAN §8.1、§10.3，方案见 docs/changes/v4.16-平台改名与交互升级.md）。

- studies.purpose：发起时选填的研究用途，研究库卡片上显示。
- model_checks：每个模型最近一次「测试连接」的结果，设置页「运行状态」里显示。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE studies ADD COLUMN purpose text")
    conn.execute("""
        CREATE TABLE model_checks (
            model_id    bigint      PRIMARY KEY REFERENCES model_configs ON DELETE CASCADE,
            ok          boolean     NOT NULL,
            note        text        NOT NULL DEFAULT '',
            checked_at  timestamptz NOT NULL DEFAULT now()
        )
    """)
