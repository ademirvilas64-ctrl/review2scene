import { describe, expect, it } from "vitest";
import cases from "../../../tests/fixtures/highlight_cases.json";
import { segment, spanText, type Span } from "./highlight";

// 与后端 tests/test_quotes.py 共用的样例：后端校验 UTF-16 位置，这里校验按位置切出的片段与引文逐字一致
type Case = { name: string; text: string; quotes: { quote: string; role: string; start: number; end: number }[] };

function spans(c: Case): Span[] {
  return c.quotes.map((q, i) => ({ start: q.start, end: q.end, role: q.role, key: `k${i}`, label: q.role }));
}

describe("高亮片段与引文逐字一致（含 emoji）", () => {
  for (const c of cases as Case[]) {
    it(c.name, () => {
      const segs = segment(c.text, spans(c));
      expect(segs.map((s) => s.text).join("")).toBe(c.text);
      spans(c).forEach((span, i) => {
        expect(spanText(segs, span)).toBe(c.quotes[i].quote);
        expect(c.text.slice(span.start, span.end)).toBe(c.quotes[i].quote);
      });
      // 切点不会落在代理对中间（emoji 不会被劈成两半）
      for (const s of segs) {
        const first = s.text.charCodeAt(0);
        expect(first >= 0xdc00 && first <= 0xdfff).toBe(false);
      }
    });
  }
});

describe("着色与角标", () => {
  const text = "车机很卡，导航经常卡死，只能用手机导航";
  const segs = segment(text, [
    { start: 0, end: 4, role: "体验", key: "exp", label: "体验" },
    { start: 0, end: 11, role: "原因", key: "r1", label: "原因①" },
    { start: 12, end: 19, role: "应对", key: "cope", label: "应对" },
  ]);

  it("重叠处按 原因 > 体验 着色，角标全部保留", () => {
    expect(segs[0].text).toBe("车机很卡");
    expect(segs[0].top?.key).toBe("r1");
    expect(segs[0].badges.map((b) => b.label)).toEqual(["原因①", "体验"]);
  });

  it("没有引文的地方不着色", () => {
    const gap = segs.find((s) => s.text === "，");
    expect(gap?.top).toBeNull();
  });

  it("越界或空的位置被忽略", () => {
    const out = segment("短文本", [{ start: 2, end: 9, role: "体验", key: "x", label: "体验" }]);
    expect(out.map((s) => s.text)).toEqual(["短文本"]);
    expect(segment("", [])).toEqual([]);
  });
});
