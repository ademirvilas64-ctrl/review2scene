"""研究的口碑范围（PLAN §5.1 v4.7）：所选车系 + 发表日期不早于 review_since。

review_since 为空表示全部。没有发表日期的口碑算在范围外（只在设了时间范围时）。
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

    def sql(self, alias: str = "r") -> tuple[str, list]:
        """WHERE 片段和参数：限定 reviews 表（别名 alias）在范围内。"""
        if self.since is None:
            return f"{alias}.series_id = ANY(%s)", [self.series_ids]
        return f"{alias}.series_id = ANY(%s) AND {alias}.post_time >= %s", [self.series_ids, self.since]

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
        "SELECT series_ids, review_since, review_years FROM studies WHERE id=%s", (study_id,),
    )
    row = await cur.fetchone()
    if not row:
        return None
    return Scope(list(row[0]), row[1], row[2])
