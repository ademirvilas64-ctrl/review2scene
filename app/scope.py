"""研究的口碑范围（PLAN §5.1 v4.7、§5.2 v4.13）：所选车系 + 发表日期不早于 review_since + 所选来源。

review_since 为空表示全部。没有发表日期的口碑算在范围外（只在设了时间范围时）。
来源：汽车之家的口碑都算；小红书笔记只算这个研究自己搜到并保留（筛选判为车主真实体验）的，
没勾小红书的研究不含库里已有的笔记。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

YEAR_CHOICES = tuple(range(1, 9))  # 近 1 年 … 近 8 年
DEFAULT_YEARS = 3


@dataclass(frozen=True)
class Scope:
    series_ids: list[int]
    since: date | None
    years: int | None
    sources: tuple[str, ...] = ("autohome",)
    study_id: int | None = None

    def sql(self, alias: str = "r") -> tuple[str, list]:
        """WHERE 片段和参数：限定 reviews 表（别名 alias）在范围内。"""
        parts, params = [f"{alias}.series_id = ANY(%s)"], [self.series_ids]
        if self.since is not None:
            parts.append(f"{alias}.post_time >= %s")
            params.append(self.since)
        platforms = []
        if "autohome" in self.sources:
            platforms.append(f"{alias}.platform = 'autohome'")
        if "xiaohongshu" in self.sources and self.study_id is not None:
            platforms.append(
                f"{alias}.platform = 'xiaohongshu' AND EXISTS (SELECT 1 FROM xhs_study_notes xn "
                f"WHERE xn.study_id = %s AND xn.review_id = {alias}.id AND xn.status = 'kept')"
            )
            params.append(self.study_id)
        parts.append("(" + " OR ".join(f"({p})" for p in platforms) + ")" if platforms else "false")
        return " AND ".join(parts), params

    def contains(self, post_time: date | None) -> bool:
        return self.since is None or (post_time is not None and post_time >= self.since)


def since_for(years: int | None, today: date) -> date | None:
    """近 N 年的起始日期：今天往前 N 年（2 月 29 日落到 2 月 28 日）。"""
    if not years:
        return None
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def range_label(years: int | None, since: date | None) -> str:
    if not years or since is None:
        return "全部口碑"
    return f"近 {years} 年（{since.isoformat()} 起发表）"


async def load_scope(conn, study_id: int) -> Scope | None:
    cur = await conn.execute(
        "SELECT series_ids, review_since, review_years, sources FROM studies WHERE id=%s", (study_id,),
    )
    row = await cur.fetchone()
    if not row:
        return None
    return Scope(list(row[0]), row[1], row[2], tuple(row[3] or ("autohome",)), study_id)
