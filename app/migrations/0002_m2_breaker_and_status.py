"""M2 迁移：熔断状态表 + 研究状态追踪列。"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    # 熔断器状态持久化（跨进程共享）
    conn.execute("""
        CREATE TABLE breaker_state (
            key         text PRIMARY KEY,
            fails       int  NOT NULL DEFAULT 0,
            opened_at   timestamptz,
            updated_at  timestamptz NOT NULL DEFAULT now()
        )
    """)
    conn.execute("""
        INSERT INTO breaker_state (key, fails) VALUES ('llm', 0)
    """)

    # 研究状态：pending → running → done / failed
    # M1 里 status 列已存在，这里只加索引和 review_count 字段
    conn.execute("ALTER TABLE studies ADD COLUMN IF NOT EXISTS error_summary text")
    conn.execute("CREATE INDEX IF NOT EXISTS studies_created_at_idx ON studies (created_at DESC)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS tasks_study_active_idx ON tasks (study_id, status) "
        "WHERE status NOT IN ('done', 'failed')"
    )
