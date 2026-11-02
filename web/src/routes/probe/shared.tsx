/* M0 平台检测页的公共部件。M0 结束后连同 routes/probe 目录一起删除。 */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { api } from "../../api/client";
const TOKEN_KEY = "r2s.probeToken";

type TokenContext = { token: string; setToken: (token: string) => void };
const ProbeTokenContext = createContext<TokenContext>({ token: "", setToken: () => undefined });

export function ProbeTokenProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const setToken = useCallback((next: string) => {
    setTokenState(next);
    if (next) sessionStorage.setItem(TOKEN_KEY, next);
    else sessionStorage.removeItem(TOKEN_KEY);
  }, []);
  return <ProbeTokenContext.Provider value={{ token, setToken }}>{children}</ProbeTokenContext.Provider>;
}

export const useProbeToken = () => useContext(ProbeTokenContext);

export type Step = Record<string, unknown> & { case?: string; pass?: boolean | null; note?: string };

export type Job = {
  id: string;
  kind: string;
  status: "running" | "done" | "error";
  elapsed_s: number;
  steps: Step[];
  summary: Record<string, unknown>;
  error: string | null;
};

const NO_TOKEN = "请先在页面顶部「检测令牌」里填写，点「保存」看到「令牌正确」后再检测";

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** 启动后台探测任务，并每秒轮询一次直到结束。 */
export function useProbeJob() {
  const { token } = useProbeToken();
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current);
    },
    [],
  );

  const poll = useCallback(
    (id: string) => {
      timer.current = window.setTimeout(async () => {
        try {
          const next = await api<Job>(`/api/probe/jobs/${id}`, { probeToken: token });
          setJob(next);
          if (next.status === "running") poll(id);
        } catch (err) {
          setError(message(err));
        }
      }, 1000);
    },
    [token],
  );

  const start = useCallback(
    async (path: string, body?: unknown) => {
      setError(null);
      setJob(null);
      if (!token) {
        setError(NO_TOKEN);
        return;
      }
      try {
        const first = await api<Job>(path, { method: "POST", body, probeToken: token });
        setJob(first);
        if (first.status === "running") poll(first.id);
      } catch (err) {
        setError(message(err));
      }
    },
    [token, poll],
  );

  return { job, error, start, running: job?.status === "running" };
}

/** 一次性调用（读取 / 写入），带加载状态和错误。 */
export function useProbeCall<T>() {
  const { token } = useProbeToken();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const run = useCallback(
    async (path: string, init: { method?: string; body?: unknown } = {}) => {
      if (!token) {
        setError(NO_TOKEN);
        return null;
      }
      setLoading(true);
      setError(null);
      try {
        const result = await api<T>(path, { ...init, probeToken: token });
        setData(result);
        return result;
      } catch (err) {
        setError(message(err));
        return null;
      } finally {
        setLoading(false);
      }
    },
    [token],
  );

  return { data, error, loading, run };
}

export function fmt(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function PassMark({ pass }: { pass: unknown }) {
  if (pass === true) return <span className="pass">通过</span>;
  if (pass === false) return <span className="fail">未通过</span>;
  return <span className="meta">—</span>;
}

export function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="section">
      <div className="section-head">
        <h2>{title}</h2>
        {hint && <span className="hint">{hint}</span>}
      </div>
      {children}
    </section>
  );
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error-box">{error}</div> : null;
}

export type Column = { key: string; label: string; render?: (step: Step) => ReactNode };

const DEFAULT_COLUMNS: Column[] = [
  { key: "case", label: "检测项" },
  { key: "pass", label: "结果", render: (s) => <PassMark pass={s.pass} /> },
  { key: "note", label: "说明" },
  { key: "http", label: "HTTP" },
  { key: "latency_ms", label: "耗时 ms" },
];

export function JobView({ job, error, columns = DEFAULT_COLUMNS }: { job: Job | null; error: string | null; columns?: Column[] }) {
  return (
    <>
      <ErrorBox error={error} />
      {job && (
        <>
          <p className="hint">
            {job.status === "running" && `运行中…已用 ${job.elapsed_s} 秒`}
            {job.status === "done" && `完成，用时 ${job.elapsed_s} 秒`}
            {job.status === "error" && `出错，用时 ${job.elapsed_s} 秒`}
            {typeof job.summary.passed === "number" && `；通过 ${job.summary.passed} / ${fmt(job.summary.total)}`}
          </p>
          <ErrorBox error={job.error} />
          {job.steps.length > 0 && <StepsTable steps={job.steps} columns={columns} />}
        </>
      )}
    </>
  );
}

export function StepsTable({ steps, columns }: { steps: Step[]; columns: Column[] }) {
  return (
    <table className="result-table">
      <thead>
        <tr>
          {columns.map((c) => (
            <th key={c.key}>{c.label}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {steps.map((step, i) => (
          <tr key={i}>
            {columns.map((c) => (
              <td key={c.key}>{c.render ? c.render(step) : fmt(step[c.key])}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function KeyValues({ rows }: { rows: [string, unknown][] }) {
  return (
    <dl className="kv">
      {rows.map(([label, value]) => (
        <div key={label} style={{ display: "contents" }}>
          <dt>{label}</dt>
          <dd>{fmt(value)}</dd>
        </div>
      ))}
    </dl>
  );
}
