"""座舱 idea 的原声挑法和长条片段（PLAN §7.7、§7.11 v4.17）。"""

from datetime import date

from app.export import highlight_pieces, idea_voice_fits, order_idea_reviews, pick_idea_voices


def review(rid: int, keys: set[str], pols: set[str], owner: str, levels: set[str] | None = None,
           day: date | None = None) -> dict:
    return {"id": rid, "keys": keys, "pols": pols, "levels": levels or {"线索级"}, "owner": owner,
            "date": day or date(2025, 1, 1)}


def test_fits_needs_stuck_or_complaint():
    assert idea_voice_fits(review(1, {"stuck"}, {"好评"}, "a"))
    assert idea_voice_fits(review(2, {"exp"}, {"不满"}, "b"))
    assert not idea_voice_fits(review(3, {"exp", "moment"}, {"好评"}, "c"))


def test_main_first_unless_it_is_praise_without_stuck():
    praise_main = review(1, {"exp", "moment"}, {"好评"}, "a")
    stuck = review(2, {"stuck", "exp"}, {"不满"}, "b")
    assert [r["id"] for r in order_idea_reviews([praise_main, stuck], first=1)] == [2, 1]
    good_main = review(3, {"exp"}, {"不满"}, "c")
    better = review(4, {"stuck", "exp", "cope", "moment"}, {"不满"}, "d", {"故事级"})
    assert [r["id"] for r in order_idea_reviews([better, good_main], first=3)] == [3, 4]


def test_second_voice_ranks_by_fit_not_by_vehicle():
    main = review(1, {"stuck", "exp"}, {"不满"}, "a")
    praise = review(2, {"exp", "moment", "cope"}, {"好评"}, "b")  # 命中多但是夸的
    clue = review(3, {"exp"}, {"不及预期"}, "c")
    story = review(4, {"stuck", "moment", "cope"}, {"不满"}, "d", {"故事级"})
    assert [r["id"] for r in pick_idea_voices([main, praise, clue, story], 2, first=1)] == [1, 4]


def test_no_fitting_second_voice_gives_one():
    main = review(1, {"stuck"}, {"不满"}, "a")
    praise = review(2, {"exp"}, {"好评"}, "b")
    same_owner = review(3, {"stuck"}, {"不满"}, "a")
    assert [r["id"] for r in pick_idea_voices([main, praise, same_owner], 2, first=1)] == [1]
    assert pick_idea_voices([], 2) == []


def test_highlight_pieces_bridge_short_gaps_only():
    body = "座椅硬的像坐钢板，16向调节一点用没，必须配上头枕和腰靠才能勉强舒适。不然开高速全给我断腰。座椅通风功能导致全是小孔。"
    a, b = body.index("座椅硬"), body.index("一点用没") + 4
    c, d = body.index("必须"), body.index("舒适") + 2
    e, f = body.index("开高速"), body.index("断腰") + 2
    g, h = body.index("全是小孔"), body.index("全是小孔") + 4
    hits = [{"seq": 1, "start": a, "end": b}, {"seq": 1, "start": c, "end": d}, {"seq": 1, "start": e, "end": f},
            {"seq": 1, "start": g, "end": h}, {"seq": 1, "start": c + 2, "end": d}]  # 最后一个嵌在里面
    pieces = highlight_pieces({1: body}, hits)
    assert pieces == ["座椅硬的像坐钢板，16向调节一点用没，必须配上头枕和腰靠才能勉强舒适。不然开高速全给我断腰", "全是小孔"]
    assert all(p in body for p in pieces)


def test_highlight_pieces_keep_sections_apart_and_emoji_verbatim():
    s1, s2 = "后备箱真的小😭，装不下", "储物格也小"
    hits = [{"seq": 2, "start": 0, "end": 5}, {"seq": 1, "start": 0, "end": 7}]
    assert highlight_pieces({1: s1, 2: s2}, hits) == ["后备箱真的小😭", "储物格也小"]
