import { describe, expect, it } from "vitest";
import { restoreTarget, type SavedScroll } from "./scrollMemory";

// 一列卡，每张高 180，第 n 张（从 1 数）的上沿在 300 + (n - 1) * 180
const cards: Record<string, { top: number; bottom: number }> = {};
for (let n = 1; n <= 300; n++) cards[`R2S-6-${String(n).padStart(2, "0")}`] = { top: 300 + (n - 1) * 180, bottom: 300 + n * 180 };
const docTop = (no: string) => cards[no] ?? null;
const VIEW = 900;

describe("列表返回位置（PLAN §7.3 v4.14）", () => {
  const saved: SavedScroll = { y: 9000, anchor: "R2S-6-50", offset: 200, entered: "R2S-6-50" };

  it("按记下的那张卡对齐，不按像素", () => {
    // 卡片位置不变：回到它离窗口顶部 200 的地方
    expect(restoreTarget(saved, null, docTop, VIEW)).toEqual({ y: cards["R2S-6-50"].top - 200, flash: null, how: "anchor" });
    // 中间多了一张卡、整列往下挪了 180：仍然对齐到那张卡
    const shifted = (no: string) => (cards[no] ? { top: cards[no].top + 180, bottom: cards[no].bottom + 180 } : null);
    expect(restoreTarget(saved, null, shifted, VIEW).y).toBe(cards["R2S-6-50"].top + 180 - 200);
  });

  it("那张卡找不到（被筛掉、分组收起）时按记下的 y", () => {
    expect(restoreTarget({ ...saved, anchor: "R2S-6-999" }, null, docTop, VIEW)).toEqual({ y: 9000, flash: null, how: "y" });
  });

  it("点进去的就是最后看的那张：不闪、不挪", () => {
    expect(restoreTarget(saved, "R2S-6-50", docTop, VIEW)).toMatchObject({ flash: null, how: "anchor" });
  });

  it("翻过上一张 / 下一张：先回原位，最后看的那张在屏幕里就只闪一下", () => {
    const r = restoreTarget(saved, "R2S-6-52", docTop, VIEW);
    expect(r).toEqual({ y: cards["R2S-6-50"].top - 200, flash: "R2S-6-52", how: "last" });
  });

  it("最后看的那张不在屏幕里：挪到它露出来", () => {
    const r = restoreTarget(saved, "R2S-6-60", docTop, VIEW);
    expect(r).toEqual({ y: cards["R2S-6-60"].top - 200, flash: "R2S-6-60", how: "last" });
  });

  it("最后看的那张找不到：停在原来的位置", () => {
    expect(restoreTarget(saved, "R2S-6-999", docTop, VIEW)).toMatchObject({ y: cards["R2S-6-50"].top - 200, flash: null });
  });

  it("没有记录：不动", () => {
    expect(restoreTarget(null, null, docTop, VIEW)).toEqual({ y: null, flash: null, how: "none" });
  });
});
