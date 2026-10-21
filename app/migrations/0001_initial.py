"""0001 基础表：模型服务、模型、角色、车系、研究、口碑、任务队列。

M1 最小子集：不含小红书账号（M5）、场景卡（M3）、体验关联（M3）。
"""

import psycopg


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("""
        CREATE TABLE model_services (
            id          bigserial PRIMARY KEY,
            name        text        NOT NULL,
            base_url    text        NOT NULL,
            api_key_enc text        NOT NULL,   -- 用主密钥加密
            is_active   boolean     NOT NULL DEFAULT true,
            created_at  timestamptz NOT NULL DEFAULT now(),
            updated_at  timestamptz NOT NULL DEFAULT now()
        )
    """)

    conn.execute("""
        CREATE TABLE model_configs (
            id              bigserial PRIMARY KEY,
            service_id      bigint      NOT NULL REFERENCES model_services,
            model_name      text        NOT NULL,
            thinking_on     jsonb,               -- 附加参数，开启思考时合并
            thinking_off    jsonb,               -- 附加参数，关闭思考时合并
            json_mode       boolean     NOT NULL DEFAULT true,
            is_active       boolean     NOT NULL DEFAULT true,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now()
        )
    """)

    conn.execute("""
        CREATE TABLE role_configs (
            role            text        PRIMARY KEY,
            primary_model   bigint      REFERENCES model_configs,
            fallback_model  bigint      REFERENCES model_configs,
            thinking        boolean     NOT NULL DEFAULT false,
            max_tokens      int         NOT NULL DEFAULT 4096,
            temperature     real        NOT NULL DEFAULT 0,
            updated_at      timestamptz NOT NULL DEFAULT now()
        )
    """)

    conn.execute("""
        CREATE TABLE run_params (
            key         text PRIMARY KEY,
            value       text NOT NULL,
            description text,
            updated_at  timestamptz NOT NULL DEFAULT now()
        )
    """)
    conn.execute("""
        INSERT INTO run_params (key, value, description) VALUES
          ('max_concurrent_vehicles',  '2',    '同时进行的车型数'),
          ('llm_concurrency',          '6',    'LLM 全局并发上限'),
          ('autohome_interval_ms',     '1500', '汽车之家请求间隔（ms），建议 1000–3000'),
          ('autohome_interval_jitter', '500',  '随机抖动（ms），实际间隔 = interval + rand(jitter)'),
          ('target_cards',             '120',  '单次研究目标场景卡数')
        ON CONFLICT DO NOTHING
    """)

    conn.execute("""
        CREATE TABLE series (
            id          bigserial PRIMARY KEY,
            autohome_id int         NOT NULL UNIQUE,
            name        text        NOT NULL,
            brand       text,
            fetched_at  timestamptz,
            review_count int
        )
    """)

    conn.execute("""
        CREATE TABLE studies (
            id              bigserial PRIMARY KEY,
            short_id        text        NOT NULL UNIQUE,
            initiator       text,                -- 自愿填写的发起人姓名
            series_ids      bigint[]    NOT NULL,
            sources         text[]      NOT NULL DEFAULT '{autohome}',
            status          text        NOT NULL DEFAULT 'pending',
            model_snapshot  jsonb,               -- 发起时的角色配置快照（不含 Key）
            params_snapshot jsonb,               -- 发起时的 run_params 快照
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now()
        )
    """)
    conn.execute("CREATE INDEX ON studies (status)")

    conn.execute("""
        CREATE TABLE reviews (
            id              bigserial PRIMARY KEY,
            autohome_id     bigint      NOT NULL,
            series_id       bigint      NOT NULL REFERENCES series,
            show_id         text        NOT NULL UNIQUE,
            spec_name       text,
            syear           int,
            post_time       date,
            username        text,
            is_auth         boolean,
            distance        text,
            buy_price       text,
            bought_date     text,
            ownership_period text,
            score_list      jsonb,
            helpful_count   int,
            view_count      int,
            sections        jsonb,      -- {段名: {text, score}} 解析后的分段
            raw_html        text,       -- 详情页原始 HTML
            fetched_at      timestamptz
        )
    """)
    conn.execute("CREATE INDEX ON reviews (series_id, post_time DESC)")
    conn.execute("CREATE INDEX ON reviews (autohome_id)")

    conn.execute("""
        CREATE TABLE extractions (
            id              bigserial PRIMARY KEY,
            review_id       bigint      NOT NULL REFERENCES reviews,
            model_config_id bigint      REFERENCES model_configs,
            prompt_version  text        NOT NULL,
            cache_key       text        NOT NULL UNIQUE,
            result          jsonb,      -- 校验通过后的 experiences[]
            raw_output      text,
            finish_reason   text,
            input_tokens    int,
            output_tokens   int,
            latency_ms      int,
            error           text,
            created_at      timestamptz NOT NULL DEFAULT now()
        )
    """)
    conn.execute("CREATE INDEX ON extractions (review_id)")

    conn.execute("""
        CREATE TABLE tasks (
            id              bigserial PRIMARY KEY,
            study_id        bigint      NOT NULL REFERENCES studies,
            series_id       bigint      REFERENCES series,
            task_type       text        NOT NULL,   -- fetch_list|fetch_detail|extract|theme_cell|cards
            payload         jsonb,
            status          text        NOT NULL DEFAULT 'pending',
            attempts        int         NOT NULL DEFAULT 0,
            last_error      text,
            scheduled_at    timestamptz NOT NULL DEFAULT now(),
            started_at      timestamptz,
            finished_at     timestamptz
        )
    """)
    conn.execute("CREATE INDEX ON tasks (status, scheduled_at) WHERE status IN ('pending', 'retry')")
    conn.execute("CREATE INDEX ON tasks (study_id, task_type)")
