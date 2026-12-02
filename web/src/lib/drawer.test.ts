import { describe, expect, it } from "vitest";
import { ideaLink, keepDrawer, parseDrawer, withDrawer, withoutDrawer } from "./drawer";
import { DEFAULT_DETAIL } from "./urlState";

describe("Idea 抽屉的网址", () => {
  it("和列表筛选写在一起，抽屉里的车型叫 dveh，不和列表的 veh 打架", () => {
    const list = new URLSearchParams("dir=身心关怀&veh=101");
    const open = withDrawer(list, "R2S-12-05", { ...DEFAULT_DETAIL, tab: "evidence", veh: 202, review: 3088 });
    expect(open.toString()).toBe(
      "dir=%E8%BA%AB%E5%BF%83%E5%85%B3%E6%80%80&veh=101&idea=R2S-12-05&tab=evidence&dveh=202&review=3088",
    );
    const state = parseDrawer(open);
    expect(state.idea).toBe("R2S-12-05");
    expect(state.detail).toEqual({ ...DEFAULT_DETAIL, tab: "evidence", veh: 202, review: 3088 });
    expect(withoutDrawer(open).toString()).toBe(list.toString());
    expect(withDrawer(open, null).toString()).toBe(list.toString());
  });

  it("换筛选时带上抽屉；乱填的编号不认", () => {
    const from = new URLSearchParams("q=腰&idea=R2S-12-05&view=evaluation");
    const next = keepDrawer(from, new URLSearchParams("dir=安全守护"));
    expect(parseDrawer(next)).toEqual({ idea: "R2S-12-05", detail: { ...DEFAULT_DETAIL, view: "evaluation" } });
    expect(next.get("q")).toBeNull();
    expect(parseDrawer(new URLSearchParams(`idea=${"x".repeat(41)}`)).idea).toBeNull();
    expect(ideaLink(12, "R2S-12-05")).toBe("/studies/12/ideas?idea=R2S-12-05");
  });
});
