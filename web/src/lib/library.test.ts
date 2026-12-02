import { describe, expect, it } from "vitest";
import type { StudySummary } from "../api/types";
import { stackStudies, studyCounts, studyHome, studyTitle } from "./library";
import { fullTime, relativeTime } from "./time";

function study(over: Partial<StudySummary>): StudySummary {
  return {
    id: 1, short_id: "R2S-1", initiator: null, purpose: null, series_ids: [7], series: ["蔚来ES8"], sources: ["autohome"],
    status: "done", card_count: 10, error_summary: null, created_at: "2026-11-01T08:00:00Z", updated_at: "2026-11-01T09:00:00Z",
    review_range: "全部口碑", review_years: null, pipeline: "ideas", reviews: { autohome: 100, xiaohongshu: 0 },
    domains: [], top: null, marked: 0, stage: null, ...over,
  };
}

describe("研究库", () => {
  it("同一组车型叠成一张，露出最近做完的那次；进行中的单独一张；按每叠里最新的一次排", () => {
    const list = [
      study({ id: 9, series_ids: [7], status: "running", created_at: "2026-11-09T00:00:00Z" }),
      study({ id: 8, series_ids: [3, 1], status: "failed", created_at: "2026-11-08T00:00:00Z" }),
      study({ id: 6, series_ids: [7], created_at: "2026-11-06T00:00:00Z" }),
      study({ id: 5, series_ids: [1, 3], created_at: "2026-11-05T00:00:00Z" }),
      study({ id: 4, series_ids: [7], created_at: "2026-11-04T00:00:00Z" }),
      study({ id: 2, series_ids: [5], created_at: "2026-11-02T00:00:00Z" }),
    ];
    const stacks = stackStudies(list);
    expect(stacks.map((s) => [s.front.id, s.others.map((o) => o.id)])).toEqual([
      [9, []], [5, [8]], [6, [4]], [2, []],
    ]);
  });

  it("一叠里都没做完时露最新的一次", () => {
    const stacks = stackStudies([study({ id: 3, status: "failed" }), study({ id: 2, status: "failed" })]);
    expect(stacks.map((s) => [s.front.id, s.others.map((o) => o.id)])).toEqual([[3, [2]]]);
  });

  it("车型标题、研究过几次、点进去去哪", () => {
    expect(studyTitle(["迈巴赫S级", "Panamera", "古思特"])).toBe("迈巴赫S级 · Panamera · 古思特");
    expect(studyTitle(["A", "B", "C", "D"])).toBe("A · B · C 等 4 款");
    const counts = studyCounts([study({ series_ids: [7, 8] }), study({ series_ids: [7] })]);
    expect(counts.get(7)).toBe(2);
    expect(counts.get(8)).toBe(1);
    expect(studyHome({ id: 12, status: "done", pipeline: "ideas" })).toBe("/studies/12/ideas");
    expect(studyHome({ id: 6, status: "done", pipeline: "cards" })).toBe("/studies/6/cards");
    expect(studyHome({ id: 13, status: "running", pipeline: "ideas" })).toBe("/studies/13/themes");
  });
});

describe("时间", () => {
  const now = new Date(2026, 10, 30, 15, 0);
  it("今天、昨天、几天前、今年、往年", () => {
    expect(relativeTime(new Date(2026, 10, 30, 9, 5).toISOString(), now)).toBe("今天 09:05");
    expect(relativeTime(new Date(2026, 10, 29, 23, 59).toISOString(), now)).toBe("昨天 23:59");
    expect(relativeTime(new Date(2026, 10, 27, 10, 0).toISOString(), now)).toBe("3 天前");
    expect(relativeTime(new Date(2026, 10, 7, 10, 0).toISOString(), now)).toBe("11-07");
    expect(relativeTime(new Date(2025, 0, 2, 10, 0).toISOString(), now)).toBe("2025-01-02");
    expect(relativeTime("bad", now)).toBe("");
    expect(fullTime("bad")).toBe("");
  });
});
