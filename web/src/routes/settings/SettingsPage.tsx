import { Fragment, useEffect, useState, type FormEvent } from "react";
import { api, getAdminToken, setAdminToken } from "../../api/client";
import { cleanToken } from "../../lib/token";

type Service = { id: number; name: string; base_url: string; api_key_tail: string; is_active: boolean };
type ModelConfig = { id: number; service_id: number; model_name: string; thinking_on: object | null; thinking_off: object | null; json_mode: boolean; is_active: boolean };
type Role = { role: string; primary_model: number | null; fallback_model: number | null; thinking: boolean; max_tokens: number; temperature: number };
type Param = { key: string; value: string; description: string };
type Check = { name: string; pass: boolean; note: string };
type TestResult = { model: string; endpoint: string; checks: Check[] };

const ROLE_LABELS: Record<string, string> = {
  extract: "抽取（主力）",
  classify: "分类与去重",
  theme_cell: "主题与场景单元",
  write_card: "写卡",
  verify: "校验",
};

const SMALL = { padding: "3px 8px", fontSize: "var(--fs-meta)" } as const;

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {hint && <p className="hint">{hint}</p>}
      <div style={{ marginTop: 12 }}>{children}</div>
    </section>
  );
}

function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error-box" role="alert">{error}</div> : null;
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function SettingsPage() {
  const [token, setToken] = useState(getAdminToken());
  const [draft, setDraft] = useState(token);
  const [services, setServices] = useState<Service[]>([]);
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [params, setParams] = useState<Param[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [tokenState, setTokenState] = useState<"ok" | "bad" | null>(null);
  const [tokenError, setTokenError] = useState<string | null>(null);

  const isAdmin = Boolean(token);

  async function loadAll() {
    try {
      const [svc, mod, rol, par] = await Promise.all([
        api<Service[]>("/api/settings/services"),
        api<ModelConfig[]>("/api/settings/models"),
        api<Role[]>("/api/settings/roles"),
        api<Param[]>("/api/settings/params"),
      ]);
      setServices(svc); setModels(mod); setRoles(rol); setParams(par);
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }

  useEffect(() => { loadAll(); }, []);

  // 保存前先核对一次口令：不对就当场说，不用等到添加服务时才发现
  async function saveToken(e: FormEvent) {
    e.preventDefault();
    const value = cleanToken(draft);
    setDraft(value);
    setTokenError(null);
    setAdminToken(value);
    if (!value) { setToken(""); setTokenState(null); return; }
    try {
      await api("/api/settings/check", { admin: true });
      setToken(value);
      setTokenState("ok");
    } catch (err) {
      setAdminToken("");
      setToken("");
      setTokenState("bad");
      setTokenError(message(err));
    }
  }

  return (
    <main className="page">
      <h1>设置</h1>
      <p className="lead">管理员口令只保存在本标签页的会话存储里，关闭标签即清除。</p>
      <ErrorBox error={error} />

      <Section title="管理员口令">
        <form className="row" onSubmit={saveToken}>
          <input
            type="password"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="填写 ADMIN_TOKEN 环境变量的值"
            style={{ maxWidth: 360 }}
            autoComplete="off"
          />
          <button type="submit">保存</button>
          {tokenState === "ok" && <span className="pass">口令正确，可以修改设置</span>}
          {tokenState === "bad" && (
            <span className="fail">
              {tokenError?.startsWith("401") ? "口令不正确：要填 .env 里 ADMIN_TOKEN= 后面那一串" : tokenError}
            </span>
          )}
          {!isAdmin && tokenState !== "bad" && <span className="hint">未填口令时只能查看，不能修改</span>}
        </form>
      </Section>

      <ModelServicesSection services={services} isAdmin={isAdmin} onRefresh={loadAll} />
      <ModelsSection models={models} services={services} isAdmin={isAdmin} onRefresh={loadAll} />
      <RolesSection roles={roles} models={models} isAdmin={isAdmin} onRefresh={loadAll} />
      <ParamsSection params={params} isAdmin={isAdmin} onRefresh={loadAll} />
    </main>
  );
}

function ModelServicesSection({ services, isAdmin, onRefresh }: { services: Service[]; isAdmin: boolean; onRefresh: () => void }) {
  const [editing, setEditing] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function reset() { setEditing(null); setName(""); setUrl(""); setKey(""); setError(null); }
  function startEdit(s: Service) { setEditing(s.id); setName(s.name); setUrl(s.base_url); setKey(""); setError(null); }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      if (editing === null) {
        await api("/api/settings/services", { method: "POST", body: { name, base_url: url, api_key: key }, admin: true });
      } else {
        await api(`/api/settings/services/${editing}`, { method: "PATCH", body: { name, base_url: url, api_key: key }, admin: true });
      }
      reset(); onRefresh();
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  async function toggle(s: Service) {
    try {
      await api(`/api/settings/services/${s.id}`, { method: "PATCH", body: { is_active: !s.is_active }, admin: true });
      onRefresh();
    } catch (err) { setError(message(err)); }
  }

  return (
    <Section title="模型服务" hint="OpenAI 兼容接口。地址写到域名、/v1 或完整的 /chat/completions 都可以。">
      <table className="result-table">
        <thead><tr><th>名称</th><th>地址</th><th>Key 末 4 位</th><th>状态</th>{isAdmin && <th />}</tr></thead>
        <tbody>
          {services.map((s) => (
            <tr key={s.id}>
              <td>{s.name}</td>
              <td className="meta">{s.base_url}</td>
              <td>{s.api_key_tail}</td>
              <td>{s.is_active ? <span className="pass">启用</span> : <span className="meta">停用</span>}</td>
              {isAdmin && (
                <td className="row">
                  <button className="secondary" style={SMALL} onClick={() => startEdit(s)}>修改</button>
                  <button className="secondary" style={SMALL} onClick={() => toggle(s)}>{s.is_active ? "停用" : "启用"}</button>
                </td>
              )}
            </tr>
          ))}
          {services.length === 0 && <tr><td colSpan={5} className="hint">暂无</td></tr>}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={submit} className="form-grid" style={{ maxWidth: 600, marginTop: 16 }} autoComplete="off">
          <span />
          <strong>{editing === null ? "添加服务" : `修改「${services.find((s) => s.id === editing)?.name ?? ""}」`}</strong>
          <label htmlFor="svc-name">名称</label>
          <input id="svc-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：llm-center" required />
          <label htmlFor="svc-url">地址</label>
          <input id="svc-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://llm-center.modelbest.co/v1" required />
          <label htmlFor="svc-key">API Key</label>
          <input
            id="svc-key" type="password" value={key} onChange={(e) => setKey(e.target.value)}
            autoComplete="new-password" required={editing === null}
            placeholder={editing === null ? "" : "留空表示不换 Key"}
          />
          <span />
          <div className="row">
            <button type="submit" disabled={busy}>{editing === null ? "添加服务" : "保存修改"}</button>
            {editing !== null && <button type="button" className="secondary" onClick={reset}>取消</button>}
            <ErrorBox error={error} />
          </div>
        </form>
      )}
    </Section>
  );
}

function TestResultView({ result }: { result: TestResult | string }) {
  if (typeof result === "string") return <div className="error-box">{result}</div>;
  return (
    <div style={{ marginTop: 8 }}>
      <p className="meta">请求地址：{result.endpoint}</p>
      <table className="result-table">
        <tbody>
          {result.checks.map((c) => (
            <tr key={c.name}>
              <td style={{ width: 90 }}>{c.name}</td>
              <td style={{ width: 60 }}>{c.pass ? <span className="pass">通过</span> : <span className="fail">未通过</span>}</td>
              <td>{c.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const DEFAULT_OFF = '{"thinking":{"type":"disabled"}}';
const DEFAULT_ON = '{"thinking":{"type":"enabled"}}';

function ModelsSection({ models, services, isAdmin, onRefresh }: { models: ModelConfig[]; services: Service[]; isAdmin: boolean; onRefresh: () => void }) {
  const [editing, setEditing] = useState<number | null>(null);
  const [svcId, setSvcId] = useState("");
  const [modelName, setModelName] = useState("");
  const [thinkOff, setThinkOff] = useState(DEFAULT_OFF);
  const [thinkOn, setThinkOn] = useState(DEFAULT_ON);
  const [jsonMode, setJsonMode] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState<number | null>(null);
  const [results, setResults] = useState<Record<number, TestResult | string>>({});

  function reset() {
    setEditing(null); setModelName(""); setThinkOff(DEFAULT_OFF); setThinkOn(DEFAULT_ON); setJsonMode(true); setError(null);
  }

  function startEdit(m: ModelConfig) {
    setEditing(m.id); setSvcId(String(m.service_id)); setModelName(m.model_name);
    setThinkOff(m.thinking_off ? JSON.stringify(m.thinking_off) : "");
    setThinkOn(m.thinking_on ? JSON.stringify(m.thinking_on) : "");
    setJsonMode(m.json_mode); setError(null);
  }

  function parse(label: string, text: string): object | null {
    if (!text.trim()) return null;
    try { return JSON.parse(text); } catch { throw new Error(`「${label}」不是合法的 JSON`); }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const body = {
        model_name: modelName.trim(),
        thinking_off: parse("关闭思考参数", thinkOff),
        thinking_on: parse("开启思考参数", thinkOn),
        json_mode: jsonMode,
      };
      if (editing === null) {
        await api("/api/settings/models", { method: "POST", body: { service_id: Number(svcId), ...body }, admin: true });
      } else {
        await api(`/api/settings/models/${editing}`, { method: "PATCH", body, admin: true });
        setResults((r) => { const next = { ...r }; delete next[editing]; return next; });
      }
      reset(); onRefresh();
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  async function toggle(m: ModelConfig) {
    try {
      await api(`/api/settings/models/${m.id}`, { method: "PATCH", body: { is_active: !m.is_active }, admin: true });
      onRefresh();
    } catch (err) { setError(message(err)); }
  }

  async function test(m: ModelConfig) {
    setTesting(m.id);
    try {
      const r = await api<TestResult>(`/api/settings/models/${m.id}/test`, { method: "POST", admin: true });
      setResults((prev) => ({ ...prev, [m.id]: r }));
    } catch (err) {
      setResults((prev) => ({ ...prev, [m.id]: message(err) }));
    } finally { setTesting(null); }
  }

  const svcName = (id: number) => services.find((s) => s.id === id)?.name ?? String(id);

  return (
    <Section title="模型" hint="「测试连接」用这里存的配置发两次最小请求：关思考 + JSON 一次、开思考一次，约 5–20 秒。">
      <table className="result-table">
        <thead><tr><th>模型名</th><th>所属服务</th><th>JSON 模式</th><th>状态</th>{isAdmin && <th />}</tr></thead>
        <tbody>
          {models.map((m) => (
            <Fragment key={m.id}>
              <tr>
                <td>{m.model_name}</td>
                <td className="meta">{svcName(m.service_id)}</td>
                <td>{m.json_mode ? "是" : "否"}</td>
                <td>{m.is_active ? <span className="pass">启用</span> : <span className="meta">停用</span>}</td>
                {isAdmin && (
                  <td className="row">
                    <button style={SMALL} onClick={() => test(m)} disabled={testing !== null}>
                      {testing === m.id ? "测试中…" : "测试连接"}
                    </button>
                    <button className="secondary" style={SMALL} onClick={() => startEdit(m)}>修改</button>
                    <button className="secondary" style={SMALL} onClick={() => toggle(m)}>{m.is_active ? "停用" : "启用"}</button>
                  </td>
                )}
              </tr>
              {results[m.id] && (
                <tr>
                  <td colSpan={5}><TestResultView result={results[m.id]} /></td>
                </tr>
              )}
            </Fragment>
          ))}
          {models.length === 0 && <tr><td colSpan={5} className="hint">暂无</td></tr>}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={submit} className="form-grid" style={{ maxWidth: 600, marginTop: 16 }}>
          <span />
          <strong>{editing === null ? "添加模型" : `修改「${models.find((m) => m.id === editing)?.model_name ?? ""}」`}</strong>
          <label htmlFor="mod-svc">所属服务</label>
          <select id="mod-svc" value={svcId} onChange={(e) => setSvcId(e.target.value)} required disabled={editing !== null}>
            <option value="">选择服务…</option>
            {services.filter((s) => s.is_active || String(s.id) === svcId).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <label htmlFor="mod-name">模型名</label>
          <input id="mod-name" value={modelName} onChange={(e) => setModelName(e.target.value)} placeholder="例如：deepseek-v4.1-flash-mb" required />
          <label htmlFor="mod-off">关闭思考参数</label>
          <textarea id="mod-off" value={thinkOff} onChange={(e) => setThinkOff(e.target.value)} rows={2} />
          <label htmlFor="mod-on">开启思考参数</label>
          <textarea id="mod-on" value={thinkOn} onChange={(e) => setThinkOn(e.target.value)} rows={2} />
          <label htmlFor="mod-json">支持 JSON 模式</label>
          <input id="mod-json" type="checkbox" checked={jsonMode} onChange={(e) => setJsonMode(e.target.checked)} style={{ width: "auto" }} />
          <span />
          <div className="row">
            <button type="submit" disabled={busy || !svcId}>{editing === null ? "添加模型" : "保存修改"}</button>
            {editing !== null && <button type="button" className="secondary" onClick={reset}>取消</button>}
            <ErrorBox error={error} />
          </div>
        </form>
      )}
    </Section>
  );
}

function RolesSection({ roles, models, isAdmin, onRefresh }: { roles: Role[]; models: ModelConfig[]; isAdmin: boolean; onRefresh: () => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [form, setForm] = useState<Partial<Role>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function startEdit(r: Role) { setEditing(r.role); setForm(r); setError(null); }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!editing) return;
    setBusy(true); setError(null);
    try {
      await api(`/api/settings/roles/${editing}`, { method: "PUT", body: form, admin: true });
      setEditing(null); onRefresh();
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  const name = (id: number | null) => models.find((m) => m.id === id)?.model_name ?? String(id);
  const extract = roles.find((r) => r.role === "extract");
  const unset = (r: Role) => !r.primary_model;

  return (
    <Section
      title="角色配置"
      hint="至少要配「抽取」；其他角色没配时沿用抽取的模型、关闭思考。推荐（PLAN §9.4）：抽取、分类与去重关闭思考；主题与场景单元、写卡、校验开启思考。开思考时思考内容也算在最大 token 里，建议调到 16384。"
    >
      <table className="result-table">
        <thead><tr><th>角色</th><th>主模型</th><th>备用模型</th><th>思考</th><th>最大 token</th><th>温度</th>{isAdmin && <th />}</tr></thead>
        <tbody>
          {roles.map((r) => (
            <tr key={r.role}>
              <td>{ROLE_LABELS[r.role] ?? r.role}</td>
              {unset(r) && r.role !== "extract" ? (
                <td colSpan={5} className="meta">
                  {extract?.primary_model ? `沿用「抽取」的 ${name(extract.primary_model)}，关闭思考` : "未设置"}
                </td>
              ) : (
                <>
                  <td>{r.primary_model ? name(r.primary_model) : <span className="fail">未设置</span>}</td>
                  <td>{r.fallback_model ? name(r.fallback_model) : <span className="meta">无</span>}</td>
                  <td>{r.thinking ? "开" : "关"}</td>
                  <td>{r.max_tokens}</td>
                  <td>{r.temperature}</td>
                </>
              )}
              {isAdmin && <td><button className="secondary" onClick={() => startEdit(r)} style={SMALL}>编辑</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
      {editing && (
        <form onSubmit={save} className="form-grid" style={{ maxWidth: 480, marginTop: 16 }}>
          <span />
          <strong>编辑「{ROLE_LABELS[editing] ?? editing}」</strong>
          <label>主模型</label>
          <select value={form.primary_model ?? ""} onChange={(e) => setForm({ ...form, primary_model: e.target.value ? Number(e.target.value) : null })}>
            <option value="">{editing === "extract" ? "不设置" : "不设置（沿用抽取）"}</option>
            {models.filter((m) => m.is_active).map((m) => <option key={m.id} value={m.id}>{m.model_name}</option>)}
          </select>
          <label>备用模型</label>
          <select value={form.fallback_model ?? ""} onChange={(e) => setForm({ ...form, fallback_model: e.target.value ? Number(e.target.value) : null })}>
            <option value="">不设置</option>
            {models.filter((m) => m.is_active).map((m) => <option key={m.id} value={m.id}>{m.model_name}</option>)}
          </select>
          <label>思考</label>
          <input type="checkbox" checked={form.thinking ?? false} onChange={(e) => setForm({ ...form, thinking: e.target.checked })} style={{ width: "auto" }} />
          <label>最大 token</label>
          <input type="number" value={form.max_tokens ?? 4096} min={256} max={32768} onChange={(e) => setForm({ ...form, max_tokens: Number(e.target.value) })} />
          <label>温度</label>
          <input type="number" value={form.temperature ?? 0} min={0} max={2} step={0.1} onChange={(e) => setForm({ ...form, temperature: Number(e.target.value) })} />
          <span />
          <div className="row">
            <button type="submit" disabled={busy}>保存</button>
            <button type="button" className="secondary" onClick={() => setEditing(null)}>取消</button>
            <ErrorBox error={error} />
          </div>
        </form>
      )}
    </Section>
  );
}

function ParamsSection({ params, isAdmin, onRefresh }: { params: Param[]; isAdmin: boolean; onRefresh: () => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(key: string) {
    setBusy(true); setError(null);
    try {
      await api(`/api/settings/params/${key}`, { method: "PUT", body: { value: draft }, admin: true });
      setEditing(null); onRefresh();
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  return (
    <Section title="运行参数">
      <table className="result-table">
        <thead><tr><th>参数</th><th>说明</th><th>当前值</th>{isAdmin && <th />}</tr></thead>
        <tbody>
          {params.map((p) => (
            <tr key={p.key}>
              <td className="meta">{p.key}</td>
              <td>{p.description}</td>
              <td>
                {editing === p.key ? (
                  <span className="row">
                    <input value={draft} onChange={(e) => setDraft(e.target.value)} style={{ width: 120 }} />
                    <button onClick={() => save(p.key)} disabled={busy} style={SMALL}>保存</button>
                    <button className="secondary" onClick={() => setEditing(null)} style={SMALL}>取消</button>
                    {error && <span className="fail">{error}</span>}
                  </span>
                ) : p.value}
              </td>
              {isAdmin && <td>{editing !== p.key && <button className="secondary" onClick={() => { setEditing(p.key); setDraft(p.value); }} style={SMALL}>编辑</button>}</td>}
            </tr>
          ))}
          {params.length === 0 && <tr><td colSpan={4} className="hint">暂无</td></tr>}
        </tbody>
      </table>
    </Section>
  );
}
