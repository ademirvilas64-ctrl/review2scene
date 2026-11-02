import { describe, expect, it } from "vitest";
import {
  DEFAULT_DETAIL, DEFAULT_LIST, detailSearch, listSearch, parseDetail, parseList,
  type DetailState, type ListState,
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
    { polarity: "值得分享", relation: "补证据", veh: [101, 102], group: "vehicle", theme: null },
    { polarity: "负向", relation: null, veh: [], group: "none", theme: "车机系统" },
  ];
  for (const s of states) {
    it(listSearch(s) || "（默认）", () => {
      expect(parseList(new URLSearchParams(listSearch(s)))).toEqual(s);
    });
  }

  it("中文参数经过编码后也能恢复", () => {
    const search = listSearch({ polarity: "不及预期", relation: "有相关", veh: [5], group: "scene", theme: "换电服务" });
    expect(search).not.toContain("不及预期");
    expect(parseList(new URLSearchParams(search)).polarity).toBe("不及预期");
  });
});
