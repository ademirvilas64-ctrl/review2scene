import { describe, expect, it } from "vitest";
import { parseTerms, splitByTerms } from "./terms";

describe("parseTerms", () => {
  it("按半角、全角空格拆分并去重", () => {
    expect(parseTerms(" 换电　排队  换电 ")).toEqual(["换电", "排队"]);
    expect(parseTerms("")).toEqual([]);
  });
});

describe("splitByTerms", () => {
  it("切出命中片段，拼回原文不变", () => {
    const text = "换电站排队半小时，换电太慢";
    const pieces = splitByTerms(text, ["换电", "排队"]);
    expect(pieces.map((p) => p.text).join("")).toBe(text);
    expect(pieces.filter((p) => p.hit).map((p) => p.text)).toEqual(["换电", "排队", "换电"]);
  });

  it("不区分大小写，重叠取并集，含 emoji", () => {
    const pieces = splitByTerms("NOMI👍🏻真好用", ["nomi", "MI👍🏻"]);
    expect(pieces).toEqual([
      { text: "NOMI👍🏻", hit: true },
      { text: "真好用", hit: false },
    ]);
  });

  it("没有关键词时整段不高亮", () => {
    expect(splitByTerms("abc", [])).toEqual([{ text: "abc", hit: false }]);
  });
});
