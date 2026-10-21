import { useEffect, useState } from "react";

import { api } from "../../api/client";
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
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    api<Health>("/api/health").then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <Section title="检测令牌" hint="令牌只保存在本浏览器标签页，关闭即清除">
      <div className="row">
        <input
          type="password"
          style={{ maxWidth: 360 }}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="输入 PROBE_TOKEN"
          autoComplete="off"
        />
        <button onClick={() => setToken(draft.trim())}>保存</button>
        {token && <span className="tag">已设置</span>}
      </div>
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
