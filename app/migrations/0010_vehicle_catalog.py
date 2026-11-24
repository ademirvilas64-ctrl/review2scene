"""v4.14 迁移：车型库（PLAN §5.1，方案见 docs/changes/v4.14-体验优化.md）。

- vehicle_catalog：汽车之家车型库里的每款车系（一个公开文件取全部品牌和车系，每周更新），搜索在本地做。
  on_sale 为假是停售；review_count / review_checked_at 是查到的汽车之家口碑总数和查询时刻（一周内不重查）；
  updated_at 是最近一次更新车型库时这款车还在库里的时刻。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("""
        CREATE TABLE vehicle_catalog (
            autohome_id         int         PRIMARY KEY,
            brand               text        NOT NULL,
            brand_id            int,
            factory             text        NOT NULL DEFAULT '',
            name                text        NOT NULL,
            on_sale             boolean     NOT NULL DEFAULT true,
            review_count        int,
            review_checked_at   timestamptz,
            updated_at          timestamptz NOT NULL DEFAULT now()
        )
    """)
