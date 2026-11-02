"""口碑时间范围与体验搜索的纯函数（PLAN §5.1、§10.3 v4.7）。"""

from datetime import date

from app.api.studies import search_terms
from app.scope import Scope, range_label, since_for


def test_since_for_counts_back_whole_years():
    assert since_for(3, date(2026, 10, 25)) == date(2023, 10, 25)
    assert since_for(1, date(2028, 2, 29)) == date(2027, 2, 28)
    assert since_for(None, date(2026, 10, 25)) is None
    assert since_for(0, date(2026, 10, 25)) is None


def test_scope_contains_and_sql():
    everything = Scope([1, 2], None, None)
    assert everything.contains(None) and everything.contains(date(2010, 1, 1))
    assert everything.sql() == ("r.series_id = ANY(%s)", [[1, 2]])

    recent = Scope([1], date(2023, 10, 25), 3)
    assert recent.contains(date(2023, 10, 25))
    assert not recent.contains(date(2023, 10, 24))
    assert not recent.contains(None)  # 没有发表日期的算在范围外
    where, params = recent.sql("x")
    assert where == "x.series_id = ANY(%s) AND x.post_time >= %s"
    assert params == [[1], date(2023, 10, 25)]


def test_range_label():
    assert range_label(None, None) == "全部口碑"
    assert range_label(3, date(2023, 10, 25)) == "近 3 年（2023-10-25 起发表）"


def test_search_terms():
    assert search_terms(" 换电　排队  换电 ") == ["换电", "排队"]
    assert search_terms(None) == []
    assert len(search_terms(" ".join(str(i) for i in range(20)))) == 10
