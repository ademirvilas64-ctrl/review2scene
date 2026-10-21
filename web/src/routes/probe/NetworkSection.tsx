import { JobView, Section, useProbeJob } from "./shared";

export default function NetworkSection() {
  const autohome = useProbeJob();
  const outbound = useProbeJob();

  return (
    <Section title="③ 外网访问" hint="汽车之家每次请求间隔 1.5–2 秒；遇到拦截立即停止">
      <div className="row">
        <button onClick={() => autohome.start("/api/probe/autohome")} disabled={autohome.running}>
          {autohome.running ? "检测中…" : "检测汽车之家（8 次请求）"}
        </button>
        <span className="hint">搜索 6 个历史失败车型名 → 口碑列表第 1 页 → 1 条口碑详情</span>
      </div>
      <JobView job={autohome.job} error={autohome.error} />
      <div className="row" style={{ marginTop: 20 }}>
        <button className="secondary" onClick={() => outbound.start("/api/probe/outbound")} disabled={outbound.running}>
          {outbound.running ? "检测中…" : "检测其他外网"}
        </button>
        <span className="hint">小红书、场景库网页与 stories.json、GitHub、百度</span>
      </div>
      <JobView job={outbound.job} error={outbound.error} />
    </Section>
  );
}
