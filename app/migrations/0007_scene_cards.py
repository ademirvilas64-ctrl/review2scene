"""v4.11 迁移：场景卡门槛（PLAN §6.6、§8.1）。

场景卡按"主题 × 用车场景"出，至少几位车主是固定人数，不按范围内车主的比例；
按主题分组时每个主题默认露出的已经是"卡"不再是"要点"（v4.11 起每个要点只有一张通用卡），说明跟着改。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("""
        INSERT INTO run_params (key, value, description) VALUES
          ('scene_card_min_owners', '2', '场景卡门槛：同一主题、同一用车场景、同一方向至少几位车主（固定人数，不按比例）')
        ON CONFLICT DO NOTHING
    """)
    conn.execute(
        "UPDATE run_params SET description = '场景卡按主题分组时，每个主题默认露出几张卡（其余折叠）' "
        "WHERE key = 'theme_visible_points'"
    )
    conn.execute(
        "UPDATE run_params SET description = '通用卡门槛：同一要点、同一方向至少几位车主' WHERE key = 'card_min_owners'"
    )
