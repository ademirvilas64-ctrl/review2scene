import { describe, expect, it } from "vitest";
import {
  NAME_MAX, markTime, markerLabel, operatorAsked, operatorCode, operatorName, setOperatorName,
} from "./operator";

describe("标记人（PLAN §7.9 v4.12）", () => {
  it("显示和后端 marker_label 一致", () => {
    expect(markerLabel("小王", "ab12cd34")).toBe("小王");
    expect(markerLabel("", "ab12cd34")).toBe("未署名（浏览器 AB12）");
    expect(markerLabel("", "")).toBe("未署名");
  });

  it("浏览器代号：随机、不变、能过后端的校验", () => {
    const code = operatorCode();
    expect(code).toMatch(/^[0-9a-z]{12}$/);
    expect(operatorCode()).toBe(code);
  });

  it("称呼自愿填写：没填也算问过，最多留 20 个字", () => {
    expect(operatorAsked()).toBe(false);
    expect(operatorName()).toBe("");
    setOperatorName("");
    expect(operatorAsked()).toBe(true);
    setOperatorName(`  ${"名".repeat(30)} `);
    expect(operatorName()).toBe("名".repeat(NAME_MAX));
  });
});

describe("标记时间", () => {
  const two = (n: number) => String(n).padStart(2, "0");

  it("今年的不带年份，往年的带", () => {
    const now = new Date();
    const d = new Date(now.getFullYear(), 0, 5, 9, 7);
    expect(markTime(d.toISOString())).toBe("01-05 09:07");
    const old = new Date(now.getFullYear() - 1, 10, 10, 14, 32);
    expect(markTime(old.toISOString())).toBe(`${old.getFullYear()}-${two(11)}-${two(10)} 14:32`);
  });

  it("不是时间的不显示", () => {
    expect(markTime("")).toBe("");
    expect(markTime("乱写")).toBe("");
  });
});
