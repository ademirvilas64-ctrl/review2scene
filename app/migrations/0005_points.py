"""v4.8 迁移：要点、主题大类、按证据出卡（PLAN §6.4、§6.6、§7.8）。

- experiences.point：同一主题里意思相同的说法归并成的要点。
- study_themes：每个研究里主题归入哪个大类（主题总览用）。
- cards：要点、要点同方向的车主数、"场景未说明"卡里零散的场景。
- 新阶段 points（要点归并）也只建一次任务。
- 运行参数：去掉"目标场景卡数"，加出卡门槛、出卡上限、每主题露出的要点数、每分钟请求上限。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE experiences ADD COLUMN point text")
    conn.execute("CREATE INDEX experiences_study_point_idx ON experiences (study_id, theme, point)")
    # 体验列表按主题、要点筛选时，从抽取结果里的第几个体验找回研究里的那条体验
    conn.execute("CREATE INDEX experiences_extraction_idx ON experiences (extraction_id, exp_no)")

    conn.execute("""
        CREATE TABLE study_themes (
            study_id    bigint  NOT NULL REFERENCES studies ON DELETE CASCADE,
            theme       text    NOT NULL,
            category    text    NOT NULL,   -- 大类：智能交互 / 座舱舒适 / … / 其他
            PRIMARY KEY (study_id, theme)
        )
    """)

    conn.execute("ALTER TABLE cards ADD COLUMN point text")
    conn.execute("ALTER TABLE cards ADD COLUMN point_owner_count int NOT NULL DEFAULT 0")  # 同主题同要点同方向
    # 场景未说明的卡：{"no_scene": 没说明场景的车主数, "scattered": [{scene, owners}]} 零散、没单独成卡的场景
    conn.execute("ALTER TABLE cards ADD COLUMN scene_note jsonb NOT NULL DEFAULT '{}'")

    conn.execute("DROP INDEX tasks_stage_once_idx")
    conn.execute("""
        CREATE UNIQUE INDEX tasks_stage_once_idx ON tasks (study_id, task_type)
        WHERE task_type IN ('theme_cell', 'points', 'write_card', 'relate')
    """)

    conn.execute("DELETE FROM run_params WHERE key = 'target_cards'")
    conn.execute("""
        INSERT INTO run_params (key, value, description) VALUES
          ('card_min_owners',      '3',   '出卡门槛：同一要点、同一方向至少几位车主'),
          ('card_min_owner_pct',   '1',   '出卡门槛：至少占范围内车主的百分之几（与上一项取较大者）'),
          ('card_max',             '300', '单次研究最多写几张卡'),
          ('theme_visible_points', '10',  '场景卡按主题分组时，每个主题默认露出几个要点（其余折叠）'),
          ('llm_rpm',              '45',  'LLM 每分钟请求上限（llm-center 每个 Key 每分钟 50 次；0 表示不限）')
        ON CONFLICT DO NOTHING
    """)
