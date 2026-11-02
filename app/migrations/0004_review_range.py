"""v4.7 迁移：研究的口碑时间范围（PLAN §5.1）。

review_years 为空表示全部；review_since 是发起时换算出的起始日期，研究之后只认这个日期。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE studies ADD COLUMN review_years int")
    conn.execute("ALTER TABLE studies ADD COLUMN review_since date")
