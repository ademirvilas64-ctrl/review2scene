import { describe, expect, it } from "vitest";
import {
  DEFAULT_CANDIDATES, DEFAULT_DETAIL, DEFAULT_LIST, candidateSearch, detailSearch, idList, listSearch,
  parseCandidates, parseDetail, parseList,
  type CandidateState, type DetailState, type ListState,
} from "./urlState";

describe("卡片详情的链接状态能完整恢复", () => {
  const states: DetailState[] = [
    DEFAULT_DETAIL,
    { tab: "evidence", view: "support", node: "r1", veh: 101, review: 3088 },
    { tab: "evidence", view: "counter", node: null, veh: null, review: 7 },
    { tab: "card", view: "support", node: "ctx", veh: null, review: null },
  ];
  for (const s of states) {
    it(detailSearch(s) || "（默认）", () => {
      expect(parseDetail(new URLSearchParams(detailSearch(s)))).toEqual(s);
    });
  }

  it("默认值不写进链接", () => {
    expect(detailSearch(DEFAULT_DETAIL)).toBe("");
  });

  it("乱填的参数回到默认值", () => {
    const s = parseDetail(new URLSearchParams("tab=xx&view=yy&node=<script>&veh=abc&review=-1"));
    expect(s).toEqual(DEFAULT_DETAIL);
  });
});

describe("卡片列表的链接状态能完整恢复", () => {
  const states: ListState[] = [
    DEFAULT_LIST,
    { ...DEFAULT_LIST, polarity: "值得分享", relation: "补证据", veh: [101, 102], group: "vehicle" },
    { ...DEFAULT_LIST, polarity: "负向", group: "theme", theme: "车机系统" },
    { ...DEFAULT_LIST, group: "value", need: "便利效率" },
    { ...DEFAULT_LIST, marked: "marked" },
    { ...DEFAULT_LIST, studies: [4, 6, 8], study: [6], marked: "unmarked", group: "vehicle" },
    { ...DEFAULT_LIST, plat: "xhs" },
    { ...DEFAULT_LIST, plat: "ah", polarity: "不满" },
  ];
  for (const s of states) {
    it(listSearch(s) || "（默认）", () => {
      expect(parseList(new URLSearchParams(listSearch(s)))).toEqual(s);
    });
  }

  it("中文参数经过编码后也能恢复", () => {
    const search = listSearch({
      ...DEFAULT_LIST, polarity: "不及预期", relation: "有相关", veh: [5], group: "none", theme: "换电服务", need: "其他",
    });
    expect(search).not.toContain("不及预期");
    expect(parseList(new URLSearchParams(search)).polarity).toBe("不及预期");
  });

  it("默认按场景分组，不写进链接；分组下拉第二项是需求类别", async () => {
    const { GROUPS } = await import("./urlState");
    expect(DEFAULT_LIST.group).toBe("scene");
    expect(listSearch(DEFAULT_LIST)).toBe("");
    expect(GROUPS.map((g) => g.label)).toEqual(
      ["按场景", "按需求类别（价值主题）", "按主题", "按产品类别", "按车型", "不分组"]);
    // 以前的链接里写着 group=theme 时照旧按主题；乱填的回到按场景
    expect(parseList(new URLSearchParams("group=theme")).group).toBe("theme");
    expect(parseList(new URLSearchParams("group=xx")).group).toBe("scene");
  });
});

describe("合并查看和标记筛选的链接状态（v4.12）", () => {
  it("合并的研究写成 studies=4,6,8，换筛选时不丢", () => {
    const state = parseList(new URLSearchParams("studies=4,6,8"));
    expect(state.studies).toEqual([4, 6, 8]);
    expect(listSearch({ ...state, polarity: "好评" })).toBe("?studies=4%2C6%2C8&type=%E5%A5%BD%E8%AF%84");
  });

  it("重复的、乱填的研究编号丢掉；只看某个研究必须是合并进来的研究", () => {
    expect(idList("6,4,6,abc,,-1, 8")).toEqual([6, 4, 8]);
    expect(parseList(new URLSearchParams("studies=4,6&st=6&st=9")).study).toEqual([6]);
    expect(parseList(new URLSearchParams("st=6")).study).toEqual([]);
  });

  it("标记筛选乱填的当作全部", () => {
    expect(parseList(new URLSearchParams("mark=marked")).marked).toBe("marked");
    expect(parseList(new URLSearchParams("mark=xx")).marked).toBeNull();
  });
});

describe("入库候选页的链接状态能完整恢复（v4.12）", () => {
  const states: CandidateState[] = [
    DEFAULT_CANDIDATES,
    { ...DEFAULT_CANDIDATES, veh: 101, study: 6, scene: "家庭-中长途出行", rel: "补证据", t: "7" },
    { ...DEFAULT_CANDIDATES, since: "2026-11-01", until: "2026-11-10", by: "张三", state: "attention", fresh: true },
    { ...DEFAULT_CANDIDATES, by: "#a1b2c3d4e5f6", sort: "reviews", dir: "asc" },
  ];
  for (const s of states) {
    it(candidateSearch(s) || "（默认）", () => {
      expect(parseCandidates(new URLSearchParams(candidateSearch(s)))).toEqual(s);
    });
  }

  it("默认按标记时间排，不写进链接", () => {
    expect(candidateSearch(DEFAULT_CANDIDATES)).toBe("");
  });

  it("自己选了起止日期就不再用「近 7 天」；乱填的值丢掉", () => {
    expect(parseCandidates(new URLSearchParams("t=7&since=2026-11-01")).t).toBeNull();
    const s = parseCandidates(new URLSearchParams("veh=abc&t=99&since=11-01&state=xx&sort=xx&dir=up&rel=xx&new=true"));
    expect(s).toEqual(DEFAULT_CANDIDATES);
  });
});
