"""v4.15 迁移：范围与分级、座舱 idea、话题小结、小红书新搜索词（PLAN §6.9–§6.11、§7.11，
方案见 docs/changes/v4.15-场景idea与草稿.md）。

- studies.pipeline：这个研究出什么。v4.15 前发起的研究是 cards（场景卡），之后新发起的是 ideas（座舱 idea）。
- experiences：范围（in_scope / out_reason）、等级（level：故事 / 线索 / 评价）、一句话需求（need），
  时刻、卡在哪、现在的办法三句原话的节点（moment_node / pain_node / workaround_node），判定版本 voice_version。
  场景卡研究里这些列都是空的。
- cards：idea 和场景卡同表（标记、入库候选、合并查看、导出、原文召回都沿用）。kind = idea 时另有
  用户需求（need）、解法（solutions）、草稿 7 栏（draft）、3.0 方向（agent_direction）、证据（evidence_level）、
  也出现在的场景（also_scenes）、主线车主那条口碑（main_review_id）、也支持这一点的评价条数（eval_count）。
- idea_directions：用户在草稿页改过的 3.0 方向，按「研究 + 身份键」记，重算后不丢。
- topic_summaries：话题小结（评价级按主题汇总）。
- 阶段任务唯一索引加上 voices、write_idea 两个新阶段。
- run_params.xhs_scene_words：还是 v4.13 默认词的换成新词表（有人改过的不动）。
"""

import json

import psycopg

OLD_WORDS = ["家庭长途", "家庭短途", "家庭日常接送", "工作", "商务", "城市休闲", "户外探索", "车内独处"]
NEW_WORDS = ["真实感受", "用了半年", "吐槽", "长途自驾", "带娃", "带爸妈", "接客户", "车里午休", "冬天用车"]


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE studies ADD COLUMN pipeline text NOT NULL DEFAULT 'ideas'")
    conn.execute("UPDATE studies SET pipeline = 'cards'")

    for ddl in (
        "ADD COLUMN in_scope boolean",
        "ADD COLUMN out_reason text",
        "ADD COLUMN level text",
        "ADD COLUMN need text",
        "ADD COLUMN moment_node bigint",
        "ADD COLUMN pain_node bigint",
        "ADD COLUMN workaround_node bigint",
        "ADD COLUMN voice_version text",
    ):
        conn.execute(f"ALTER TABLE experiences {ddl}")

    for ddl in (
        "ADD COLUMN kind text NOT NULL DEFAULT 'card'",
        "ADD COLUMN need text",
        "ADD COLUMN solutions jsonb NOT NULL DEFAULT '[]'",
        "ADD COLUMN draft jsonb NOT NULL DEFAULT '{}'",
        "ADD COLUMN agent_direction text",
        "ADD COLUMN evidence_level text",
        "ADD COLUMN also_scenes jsonb NOT NULL DEFAULT '[]'",
        "ADD COLUMN main_review_id bigint",
        "ADD COLUMN eval_count int NOT NULL DEFAULT 0",
    ):
        conn.execute(f"ALTER TABLE cards {ddl}")

    conn.execute("""
        CREATE TABLE idea_directions (
            study_id    bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            ident       text        NOT NULL,
            direction   text        NOT NULL,
            changed_by  text        NOT NULL DEFAULT '',
            changed_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (study_id, ident)
        )
    """)
    conn.execute("""
        CREATE TABLE topic_summaries (
            id          bigserial   PRIMARY KEY,
            study_id    bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            theme       text        NOT NULL,
            category    text,
            summary     text        NOT NULL DEFAULT '',
            owners      int         NOT NULL DEFAULT 0,
            positive    int         NOT NULL DEFAULT 0,
            negative    int         NOT NULL DEFAULT 0,
            quotes      jsonb       NOT NULL DEFAULT '[]',
            sort_order  int         NOT NULL DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX topic_summaries_study_idx ON topic_summaries (study_id, sort_order)")

    conn.execute("DROP INDEX tasks_stage_once_idx")
    conn.execute("""
        CREATE UNIQUE INDEX tasks_stage_once_idx ON tasks (study_id, task_type)
        WHERE task_type IN ('theme_cell', 'voices', 'points', 'write_card', 'write_idea', 'relate')
    """)

    row = conn.execute("SELECT value FROM run_params WHERE key = 'xhs_scene_words'").fetchone()
    try:
        current = json.loads(row[0]) if row else None
    except (TypeError, ValueError):
        current = None
    if current == OLD_WORDS:
        conn.execute(
            "UPDATE run_params SET value=%s, description=%s, updated_at=now() WHERE key='xhs_scene_words'",
            (json.dumps(NEW_WORDS, ensure_ascii=False),
             "小红书搜索词：每款车搜「车型名 + 每个词」，用车主自己会写的话（v4.15）"),
        )
