"""v4.12 迁移：卡片标记与入库候选（PLAN §7.1、§7.9）。

- cards.ident：卡的身份键，不随重算变化（卡片编号会变）；给现有卡补上。
- card_marks：标记单独存，不动卡片本身。「研究 + 身份键」唯一；card_id 是当前对上的卡，卡被删时自动置空、
  标记不跟着删；snap_* 是标记时（或上次对上时）的编号、标题、场景、主题，原卡不在了仍能显示。
  removed_at 非空是已取消（留着供撤销）；change / change_from 是重算后待确认的变化。
"""

import psycopg

from app.marks import IDENT_ROWS_SQL, assign_idents


def upgrade(conn: psycopg.Connection) -> None:
    conn.execute("ALTER TABLE cards ADD COLUMN ident text")
    studies = [r[0] for r in conn.execute("SELECT DISTINCT study_id FROM cards").fetchall()]
    for study_id in studies:
        rows = conn.execute(IDENT_ROWS_SQL, (study_id,)).fetchall()
        for card_id, ident in assign_idents(rows).items():
            conn.execute("UPDATE cards SET ident=%s WHERE id=%s", (ident, card_id))
    conn.execute("CREATE INDEX cards_study_ident_idx ON cards (study_id, ident)")
    conn.execute("""
        CREATE TABLE card_marks (
            id           bigserial PRIMARY KEY,
            study_id     bigint      NOT NULL REFERENCES studies ON DELETE CASCADE,
            ident        text        NOT NULL,
            card_id      bigint      REFERENCES cards ON DELETE SET NULL,
            snap_no      text        NOT NULL,
            snap_title   text        NOT NULL DEFAULT '',
            snap_scene   text,
            snap_theme   text,
            marker_name  text        NOT NULL DEFAULT '',   -- 自愿填写的称呼
            marker_code  text        NOT NULL DEFAULT '',   -- 浏览器随机代号
            marked_at    timestamptz NOT NULL DEFAULT now(),
            exported_at  timestamptz,
            change       text,                              -- renumbered | rewritten
            change_from  text,
            removed_at   timestamptz,
            UNIQUE (study_id, ident)
        )
    """)
    conn.execute("CREATE INDEX card_marks_card_idx ON card_marks (card_id)")
