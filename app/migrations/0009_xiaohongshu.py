"""v4.13 迁移：接入小红书笔记（PLAN §5.2，方案见 docs/changes/v4.13-小红书笔记接入.md）。

- reviews：一篇小红书笔记存成一条口碑（platform='xiaohongshu'，show_id 是笔记编号，作者写在 author_id / username，
  发布日期写在 post_time）。autohome_id 允许为空；show_id 的唯一约束改成「平台 + 编号」。
  title 标题；xhs_token 打开笔记要带的访问参数；xhs_stats 点赞、收藏、评论数；
  xhs_raw 详情接口的原始返回（含顺带返回的评论，只留存，不分析、不展示）；
  screen_verdict / screen_reason / screen_version 模型对这篇笔记的判定、理由和判定用的提示词版本，同一篇不重复判。
- xhs_account：全员共用的那一个账号。state 取 unbound（没绑定）/ ok / expired（登录过期）/ blocked（被拦或连续出错）；
  当日用量按北京时间的日期记；last_op_at 是上一次操作的时刻，限速用；fail_streak 是连续失败次数。
- studies.xhs_search_names：每款车搜索用的车型名 {车系 id: 名称}。
- xhs_queries：一个研究里每款车的每个搜索词，word 为空的那条是只搜车型名。
- xhs_study_notes：一个研究搜到的每篇笔记：被哪些词搜到（hits：搜索词 → 在该词结果里的名次）、处理到哪一步、
  筛掉的理由。筛掉的也留着。status 取 found（搜到）/ queued（等取详情）/ over_cap（超过每车上限没取）/
  stopped（小红书停了没取到）/ failed / rule_out（规则筛掉）/ judging（等模型判定）/ model_out（模型筛掉）/ kept（保留）。
- run_params：场景词表（JSON 数组）、每车详情上限、每日详情上限、操作间隔、正文最短字数。
"""

import json

import psycopg

SCENE_WORDS = ["家庭长途", "家庭短途", "家庭日常接送", "工作", "商务", "城市休闲", "户外探索", "车内独处"]


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE reviews ALTER COLUMN autohome_id DROP NOT NULL")
    conn.execute("ALTER TABLE reviews DROP CONSTRAINT reviews_show_id_key")
    conn.execute("ALTER TABLE reviews ADD CONSTRAINT reviews_platform_show_id_key UNIQUE (platform, show_id)")
    conn.execute("ALTER TABLE reviews ADD COLUMN title text")
    conn.execute("ALTER TABLE reviews ADD COLUMN xhs_token text")
    conn.execute("ALTER TABLE reviews ADD COLUMN xhs_stats jsonb")
    conn.execute("ALTER TABLE reviews ADD COLUMN xhs_raw jsonb")
    conn.execute("ALTER TABLE reviews ADD COLUMN screen_verdict text")
    conn.execute("ALTER TABLE reviews ADD COLUMN screen_reason text")
    conn.execute("ALTER TABLE reviews ADD COLUMN screen_version text")

    conn.execute("""
        CREATE TABLE xhs_account (
            id          smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            state       text        NOT NULL DEFAULT 'unbound',
            reason      text,
            username    text,
            checked_at  timestamptz,
            usage_date  date,
            searches    integer     NOT NULL DEFAULT 0,
            details     integer     NOT NULL DEFAULT 0,
            last_op_at  timestamptz,
            fail_streak integer     NOT NULL DEFAULT 0,
            updated_at  timestamptz NOT NULL DEFAULT now()
        )
    """)
    conn.execute("INSERT INTO xhs_account (id) VALUES (1)")

    conn.execute("ALTER TABLE studies ADD COLUMN xhs_search_names jsonb")
    conn.execute("""
        CREATE TABLE xhs_queries (
            id          bigserial   PRIMARY KEY,
            study_id    bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            series_id   bigint      NOT NULL REFERENCES series,
            seq         integer     NOT NULL,
            word        text,
            query       text        NOT NULL,
            status      text        NOT NULL DEFAULT 'pending',   -- pending | done | failed | stopped
            found       integer     NOT NULL DEFAULT 0,
            error       text,
            finished_at timestamptz,
            UNIQUE (study_id, series_id, seq)
        )
    """)
    conn.execute("""
        CREATE TABLE xhs_study_notes (
            study_id    bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            series_id   bigint      NOT NULL REFERENCES series,
            note_id     text        NOT NULL,
            xsec_token  text,
            title       text,
            author_id   text,
            author_name text,
            note_type   text,
            hits        jsonb       NOT NULL DEFAULT '{}',
            status      text        NOT NULL DEFAULT 'found',
            verdict     text,
            reason      text,
            review_id   bigint      REFERENCES reviews ON DELETE SET NULL,
            updated_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (study_id, series_id, note_id)
        )
    """)
    conn.execute("CREATE INDEX xhs_study_notes_review_idx ON xhs_study_notes (review_id)")

    params = [
        ("xhs_scene_words", json.dumps(SCENE_WORDS, ensure_ascii=False),
         "小红书搜索的用车场景词：每款车搜「车型名」和「车型名 + 每个场景词」"),
        ("xhs_max_notes_per_vehicle", "120", "小红书每款车最多取多少篇笔记的详情；超过时各搜索词轮流取"),
        ("xhs_max_daily_details", "300", "小红书账号每天最多取多少篇笔记的详情"),
        ("xhs_interval_seconds", "3", "小红书两次操作之间至少间隔多少秒"),
        ("xhs_min_content_length", "30", "小红书笔记正文少于这么多字的不要（内容多半在图片里，读不到）"),
    ]
    for key, value, description in params:
        conn.execute(
            "INSERT INTO run_params (key, value, description) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (key, value, description),
        )
