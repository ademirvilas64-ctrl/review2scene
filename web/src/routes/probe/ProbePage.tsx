import { useEffect, useState, type FormEvent } from "react";

import { api, ApiError } from "../../api/client";
import { cleanToken } from "../../lib/token";
import IdentitySection from "./IdentitySection";
import LlmSection from "./LlmSection";
import NetworkSection from "./NetworkSection";
import PersistSection from "./PersistSection";
import ResourcesSection from "./ResourcesSection";
import { KeyValues, ProbeTokenProvider, Section, useProbeToken } from "./shared";
import XhsSection from "./XhsSection";

type Health = { status: string; version: string; uptime_s: number; db: string };

function TokenSection() {
  const { token, setToken } = useProbeToken();
  const [draft, setDraft] = useState(token);
  const [state, setState] = useState<"ok" | "bad" | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);

  // 保存时先核对一次：令牌不对当场说，不用等到点「开始检测」才发现
  async function save(e: FormEvent) {
    e.preventDefault();
    const value = cleanToken(draft);
    setDraft(value);
    setCheckError(null);
    if (!value) { setToken(""); setState(null); return; }
    try {
      await api("/api/probe/jobs", { probeToken: value });
      setToken(value);
      setState("ok");
    } catch (err) {
      setToken("");
      setState("bad");
      if (err instanceof ApiError && err.status === 401) {
        setCheckError("令牌不正确：要填 .env 里 PROBE_TOKEN= 后面那一串（不是管理员口令）");
      } else if (err instanceof ApiError && err.status === 404) {
        setCheckError("服务器没有设置 PROBE_TOKEN，检测页不可用");
      } else {
        setCheckError(err instanceof Error ? err.message : String(err));
      }
    }
  }

  useEffect(() => {
    api<Health>("/api/health").then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <Section title="检测令牌" hint="令牌只保存在本浏览器标签页，关闭即清除">
      <form className="row" onSubmit={save}>
        <input
          type="password"
          style={{ maxWidth: 360 }}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="输入 PROBE_TOKEN"
          autoComplete="off"
        />
        <button type="submit">保存</button>
        {state === "ok" && <span className="pass">令牌正确</span>}
        {state === "bad" && <span className="fail">{checkError}</span>}
        {state === null && token && <span className="tag">已设置</span>}
      </form>
      {health && (
        <KeyValues
          rows={[
            ["服务状态", health.status],
            ["版本", health.version],
            ["已运行 秒", health.uptime_s],
            ["数据库", health.db],
          ]}
        />
      )}
    </Section>
  );
}

export default function ProbePage() {
  return (
    <ProbeTokenProvider>
      <main className="page">
        <h1>平台检测</h1>
        <p className="lead">M0：在 M豆 容器里逐项验证 7 个前提（PLAN §14）。检测完成后此页面会删除。</p>
        <TokenSection />
        <LlmSection />
        <NetworkSection />
        <PersistSection />
        <IdentitySection />
        <ResourcesSection />
        <XhsSection />
      </main>
    </ProbeTokenProvider>
  );
}
