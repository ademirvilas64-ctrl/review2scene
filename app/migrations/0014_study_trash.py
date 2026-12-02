"""v4.18 迁移：删除研究（PLAN v4.18，方案 docs/changes/v4.18-删除研究.md）。

删除先放进「最近删除」：studies.deleted_at 记删除时间、deleted_by 记谁删的（浏览器的称呼或代号）；
3 天内可恢复，到期由 worker 彻底删除（app/trash.py）。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE studies ADD COLUMN deleted_at timestamptz")
    conn.execute("ALTER TABLE studies ADD COLUMN deleted_by text")
    conn.execute("CREATE INDEX studies_deleted_idx ON studies (deleted_at) WHERE deleted_at IS NOT NULL")
