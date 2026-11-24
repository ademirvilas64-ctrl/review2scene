import { describe, expect, it } from "vitest";
import { matchesPlatform, sourcesText } from "./platforms";

const ah = { platform: "autohome", name: "汽车之家", owners: 12 };
const xhs = { platform: "xiaohongshu", name: "小红书", owners: 3 };

describe("来源构成与平台筛选", () => {
  it("两个来源都有时写各几位，只有汽车之家时不写", () => {
    expect(sourcesText([ah, xhs])).toBe("汽车之家 12 位 · 小红书 3 位");
    expect(sourcesText([ah])).toBe("");
    expect(sourcesText(undefined)).toBe("");
  });

  it("有小红书证据 / 只有汽车之家证据", () => {
    expect(matchesPlatform([ah, xhs], "xhs")).toBe(true);
    expect(matchesPlatform([ah], "xhs")).toBe(false);
    expect(matchesPlatform([ah], "ah")).toBe(true);
    expect(matchesPlatform([xhs], "ah")).toBe(false);
    expect(matchesPlatform([ah], null)).toBe(true);
  });
});
