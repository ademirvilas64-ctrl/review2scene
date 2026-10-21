import { useState, type FormEvent } from "react";

import { fmt, JobView, PassMark, Section, useProbeJob, type Column } from "./shared";

const COLUMNS: Column[] = [
  { key: "model", label: "模型" },
  { key: "case", label: "检测项" },
  { key: "pass", label: "结果", render: (s) => <PassMark pass={s.pass} /> },
  {
    key: "note",
    label: "说明",
    render: (s) =>
      Array.isArray(s.models) ? (
        <details>
          <summary>{fmt(s.note)}</summary>
          {(s.models as unknown[]).map(String).join("，")}
        </details>
      ) : (
        <>
          {fmt(s.note)}
          {typeof s.error === "string" && <div className="meta">{s.error}</div>}
        </>
      ),
  },
  { key: "http", label: "HTTP" },
  { key: "latency_ms", label: "耗时 ms" },
  { key: "finish_reason", label: "结束原因" },
  { key: "reasoning_tokens", label: "思考 token" },
  { key: "completion_tokens", label: "输出 token" },
  { key: "tokens_per_s", label: "token/秒" },
];

function parseJson<T>(label: string, text: string): T {
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(`「${label}」不是合法的 JSON`);
  }
}

export default function LlmSection() {
  const { job, error, start, running } = useProbeJob();
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [models, setModels] = useState(["", ""]);
  const [thinkingOff, setThinkingOff] = useState('{"thinking": {"type": "disabled"}}');
  const [thinkingOn, setThinkingOn] = useState('{"thinking": {"type": "enabled"}}');
  const [effort, setEffort] = useState('[{"reasoning_effort": "low"}, {"reasoning_effort": "high"}]');
  const [concurrency, setConcurrency] = useState(6);
  const [formError, setFormError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setFormError(null);
    try {
      const body = {
        base_url: baseUrl,
        api_key: apiKey,
        models: models.filter((m) => m.trim()),
        thinking_off: parseJson<object>("关闭思考参数", thinkingOff),
        thinking_on: parseJson<object>("开启思考参数", thinkingOn),
        effort_variants: parseJson<object[]>("推理强度写法", effort),
        concurrency,
      };
      await start("/api/probe/llm", body);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <Section title="① ② 大模型网关" hint="地址和 Key 只用于本次检测：不保存、不写日志">
      <form onSubmit={submit} className="form-grid" autoComplete="off">
        <label htmlFor="llm-base">服务地址</label>
        <input id="llm-base" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://…（写到域名或 /v1 均可）" required />
        <label htmlFor="llm-key">API Key</label>
        <input id="llm-key" type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required />
        {models.map((model, i) => (
          <div key={i} style={{ display: "contents" }}>
            <label htmlFor={`llm-model-${i}`}>{i === 0 ? "模型名（主）" : "模型名（备用）"}</label>
            <input
              id={`llm-model-${i}`}
              value={model}
              onChange={(e) => setModels(models.map((m, j) => (j === i ? e.target.value : m)))}
              placeholder={i === 0 ? "例如 deepseek-v4.1-flash-mb" : "例如 deepseek-v4.1-flash（可空）"}
              required={i === 0}
            />
          </div>
        ))}
        <label htmlFor="llm-off">关闭思考参数</label>
        <textarea id="llm-off" value={thinkingOff} onChange={(e) => setThinkingOff(e.target.value)} />
        <label htmlFor="llm-on">开启思考参数</label>
        <textarea id="llm-on" value={thinkingOn} onChange={(e) => setThinkingOn(e.target.value)} />
        <label htmlFor="llm-effort">推理强度写法</label>
        <textarea id="llm-effort" value={effort} onChange={(e) => setEffort(e.target.value)} />
        <label htmlFor="llm-conc">并发请求数</label>
        <input id="llm-conc" type="number" min={1} max={12} value={concurrency} onChange={(e) => setConcurrency(Number(e.target.value))} />
        <span />
        <div className="row">
          <button type="submit" disabled={running}>
            {running ? "检测中…" : "开始检测"}
          </button>
          <span className="hint">每个模型约 12 次请求，开启思考的几项会慢一些</span>
        </div>
      </form>
      <JobView job={job} error={formError ?? error} columns={COLUMNS} />
    </Section>
  );
}
