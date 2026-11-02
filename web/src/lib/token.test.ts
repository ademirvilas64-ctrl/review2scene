import { describe, expect, it } from "vitest";
import { cleanToken } from "./token";

describe("口令、令牌输入整理", () => {
  it("粘贴 .env 整行时只取等号后面", () => {
    expect(cleanToken("PROBE_TOKEN=probe-abc123")).toBe("probe-abc123");
    expect(cleanToken("ADMIN_TOKEN = 演练口令-1 ")).toBe("演练口令-1");
    expect(cleanToken("export PROBE_TOKEN='a=b'")).toBe("a=b");
  });

  it("去掉首尾空白和成对引号", () => {
    expect(cleanToken("  abc\n")).toBe("abc");
    expect(cleanToken('"abc"')).toBe("abc");
    expect(cleanToken("'abc")).toBe("'abc");
  });

  it("口令本身含等号时不动", () => {
    expect(cleanToken("abc=def")).toBe("abc=def");
    expect(cleanToken("TOKEN=abc")).toBe("TOKEN=abc");
  });
});
