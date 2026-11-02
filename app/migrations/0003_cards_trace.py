"""M3 + M4 迁移：口碑分段、体验与拆招节点（含引文位置）、场景卡与证据关联、场景库快照、LLM 缓存。

对应 PLAN §7.1 的数据模型。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    # ── 口碑 ────────────────────────────────────────────────────────────────
    # 分段按页面原始顺序单独存（reviews.sections 是 jsonb，键顺序会被打乱，不再使用）
    conn.execute("""
        CREATE TABLE review_sections (
            review_id   bigint  NOT NULL REFERENCES reviews ON DELETE CASCADE,
            seq         int     NOT NULL,   -- 分段序号：页面原始顺序，从 0 起
            name        text    NOT NULL,   -- 最满意 / 最不满意 / 空间 … / 追加口碑
            score       int,                -- 维度分 1–5
            note        text,               -- 追加口碑的时间说明，如"购车4个月后追加口碑 | 2025-11-05"
            body        text    NOT NULL,
            PRIMARY KEY (review_id, seq)
        )
    """)
    conn.execute("ALTER TABLE reviews ADD COLUMN author_id text")  # 平台用户 ID，算车主数用
    conn.execute("ALTER TABLE reviews ADD COLUMN platform text NOT NULL DEFAULT 'autohome'")
    _backfill_sections(conn)

    # ── 体验与拆招节点（每次研究展开一份，阶段重跑时整份重建） ──────────────
    conn.execute("""
        CREATE TABLE experiences (
            id              bigserial   PRIMARY KEY,
            study_id        bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            review_id       bigint      NOT NULL REFERENCES reviews,
            extraction_id   bigint      NOT NULL REFERENCES extractions,
            series_id       bigint      NOT NULL REFERENCES series,
            exp_no          int         NOT NULL,   -- 在这条口碑抽取结果里的序号
            polarity        text        NOT NULL,   -- 好评 | 值得分享 | 不满 | 不及预期
            direction       text        NOT NULL,   -- 正向 | 负向
            touchpoint      text        NOT NULL,
            share_signal    text,
            context         jsonb,
            theme           text,                   -- 主题（归一化后的触点）
            main_scene      text,                   -- 场景单元；为空 = 整条口碑看不出场景
            sub_scene       text,
            stage           text,
            aspect          text                    -- 同一场景单元里说的是哪件事
        )
    """)
    conn.execute("CREATE INDEX experiences_study_theme_idx ON experiences (study_id, theme)")
    conn.execute("CREATE INDEX experiences_review_idx ON experiences (review_id)")

    conn.execute("""
        CREATE TABLE experience_nodes (
            id              bigserial   PRIMARY KEY,
            experience_id   bigint      NOT NULL REFERENCES experiences ON DELETE CASCADE,
            role            text        NOT NULL,   -- 情境 触点 体验 原因 影响 对照 应对
            text            text        NOT NULL,   -- 摘要
            quote           text        NOT NULL,   -- 逐字引文，恒等于 分段正文[start_pos:end_pos]
            section_seq     int         NOT NULL,
            start_pos       int         NOT NULL,   -- Python 字符下标；接口输出时换算成 UTF-16
            end_pos         int         NOT NULL
        )
    """)
    conn.execute("CREATE INDEX experience_nodes_exp_idx ON experience_nodes (experience_id)")

    # ── 场景卡 ──────────────────────────────────────────────────────────────
    conn.execute("""
        CREATE TABLE cards (
            id                  bigserial   PRIMARY KEY,
            study_id            bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            short_no            int         NOT NULL,   -- 研究内序号，界面显示 R2S-{序号}
            card_no             text        NOT NULL UNIQUE,  -- R2S-{研究号}-{序号}，导出时的 id
            theme               text        NOT NULL,
            polarity            text        NOT NULL,   -- 卡片的体验类型
            direction           text        NOT NULL,   -- 正向 | 负向
            aspect              text,

            -- 场景库字段（row / storyboard / oldTag / productType / computePlatform 按 PLAN §6.7 留空，不存）
            market              text,
            positioning         text,
            main_scene          text,
            sub_scene           text,
            stage               text,
            main_role           text,
            main_seat           text,
            other_roles         text,
            other_seats         text,
            story               text,
            pain                text,
            insight             text,
            feature_logic       text,
            title               text,
            source              text        NOT NULL DEFAULT '社区论坛',
            value_theme         text,
            user_value          text,
            card_type           text,                   -- 产品 | 概念
            product_subcategory text,
            product_family      text,
            category            text,                   -- 飞书"类别"：产品（已孵化标品）| 概念 - …

            relation            text        NOT NULL DEFAULT '新卡',   -- 新卡 | 有相关 | 补证据
            relation_refs       jsonb       NOT NULL DEFAULT '[]',     -- [{id, title, score}]

            -- 写卡时物化的统计（PLAN §7.1 计数口径）
            review_count        int         NOT NULL DEFAULT 0,   -- 指向此卡的口碑
            owner_count         int         NOT NULL DEFAULT 0,
            counter_count       int         NOT NULL DEFAULT 0,   -- 反向声音口碑数
            no_scene_count      int         NOT NULL DEFAULT 0,   -- 同主题但没说明场景的口碑数
            first_post          date,
            last_post           date,
            issues              jsonb       NOT NULL DEFAULT '[]', -- 校验没通过的问题
            created_at          timestamptz NOT NULL DEFAULT now(),
            UNIQUE (study_id, short_no)
        )
    """)

    conn.execute("""
        CREATE TABLE card_nodes (
            card_id         bigint      NOT NULL REFERENCES cards ON DELETE CASCADE,
            node_key        text        NOT NULL,   -- ctx tp exp r1 r2 … imp cmp cope ins
            role            text        NOT NULL,
            label           text        NOT NULL,   -- 情境 / 原因① / 洞察 …
            text            text        NOT NULL,
            owner_count     int         NOT NULL DEFAULT 0,
            review_count    int         NOT NULL DEFAULT 0,
            sort_order      int         NOT NULL,
            PRIMARY KEY (card_id, node_key)
        )
    """)

    conn.execute("""
        CREATE TABLE card_evidence (
            card_id             bigint  NOT NULL REFERENCES cards ON DELETE CASCADE,
            experience_node_id  bigint  NOT NULL REFERENCES experience_nodes ON DELETE CASCADE,
            node_key            text    NOT NULL,   -- 反向声音为 counter
            kind                text    NOT NULL,   -- support | counter
            review_id           bigint  NOT NULL REFERENCES reviews,
            PRIMARY KEY (card_id, experience_node_id)
        )
    """)
    conn.execute("CREATE INDEX card_evidence_review_idx ON card_evidence (review_id)")
    conn.execute("CREATE INDEX card_evidence_card_kind_idx ON card_evidence (card_id, kind, node_key)")

    conn.execute("""
        CREATE TABLE card_vehicles (
            card_id         bigint  NOT NULL REFERENCES cards ON DELETE CASCADE,
            series_id       bigint  NOT NULL REFERENCES series,
            review_count    int     NOT NULL,
            owner_count     int     NOT NULL,
            PRIMARY KEY (card_id, series_id)
        )
    """)

    conn.execute("""
        CREATE TABLE story_refs (
            card_id     bigint  NOT NULL REFERENCES cards ON DELETE CASCADE,
            para_no     int     NOT NULL,           -- 故事正文段落序号（不含首行 [标题]），从 0 起
            node_keys   text[]  NOT NULL DEFAULT '{}',  -- 为空 = 推导段
            PRIMARY KEY (card_id, para_no)
        )
    """)

    # ── 场景库快照与 LLM 缓存 ────────────────────────────────────────────────
    conn.execute("""
        CREATE TABLE library_snapshots (
            id          bigserial   PRIMARY KEY,
            fetched_at  timestamptz NOT NULL DEFAULT now(),
            source      text        NOT NULL,   -- stories.json | 场景库网页
            stories     jsonb       NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE llm_cache (
            cache_key       text        PRIMARY KEY,
            role            text        NOT NULL,
            prompt_version  text        NOT NULL,
            model_name      text        NOT NULL,
            result          jsonb       NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now()
        )
    """)

    # ── 研究与任务 ──────────────────────────────────────────────────────────
    conn.execute("ALTER TABLE studies ADD COLUMN card_count int NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE studies ADD COLUMN stage_notes jsonb NOT NULL DEFAULT '{}'")
    # 阶段任务每个研究只建一次：几个任务同时做完、同时推进下一阶段时不会重复插入
    conn.execute("""
        CREATE UNIQUE INDEX tasks_stage_once_idx ON tasks (study_id, task_type)
        WHERE task_type IN ('theme_cell', 'write_card', 'relate')
    """)
    # 记下是哪个 worker 领的任务：worker 重启或消失后，它手里"进行中"的任务要放回队列（续跑）
    conn.execute("ALTER TABLE tasks ADD COLUMN claimed_by text")


def _backfill_sections(conn: psycopg.Connection) -> None:
    """已抓的口碑都存了原始网页，按新解析器补出分段，不用重抓。"""
    from app.sources.autohome import parse_sections

    rows = conn.execute("SELECT id, raw_html FROM reviews WHERE raw_html IS NOT NULL").fetchall()
    for review_id, raw_html in rows:
        for seq, sec in enumerate(parse_sections(raw_html)):
            conn.execute(
                "INSERT INTO review_sections (review_id, seq, name, score, note, body) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (review_id, seq, sec["name"], sec["score"], sec["note"], sec["body"]),
            )
