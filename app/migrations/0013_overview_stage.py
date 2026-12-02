"""v4.17 迁移：研究概述是一个新的分析阶段（PLAN §6.12），阶段任务的唯一索引加上 overview。概述本身存在 studies.stage_notes.overview。"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("DROP INDEX tasks_stage_once_idx")
    conn.execute("""
        CREATE UNIQUE INDEX tasks_stage_once_idx ON tasks (study_id, task_type)
        WHERE task_type IN ('theme_cell', 'voices', 'points', 'write_card', 'write_idea', 'relate', 'overview')
    """)
