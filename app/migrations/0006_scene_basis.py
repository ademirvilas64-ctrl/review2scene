"""v4.10 迁移：用车场景只判一级、场景依据、购车用途（PLAN §5.1、§6.4、§7.1）。

- reviews.purposes：汽车之家列表里车主勾选的购车用途，如 ["上下班", "接送小孩"]。
  只有 2023 年及以前发表的口碑才有；NULL 表示还没在 v4.10 之后翻到过这条口碑。
- experiences.scene_node_id：作场景依据的原文句子，是这条体验的一个"情境"节点。
  不加外键：删体验时节点跟着级联删除，再回头把同一批体验的这一列置空会和级联撞在一起。
- experiences.scene_purpose：作场景依据的购车用途。
- 体验的子场景、用车阶段两列保留（v4.10 之前的研究有值），之后不再写入。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE reviews ADD COLUMN purposes jsonb")
    conn.execute("ALTER TABLE experiences ADD COLUMN scene_node_id bigint")
    conn.execute("ALTER TABLE experiences ADD COLUMN scene_purpose text")
