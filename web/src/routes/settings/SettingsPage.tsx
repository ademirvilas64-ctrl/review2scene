import { useEffect, useState, type FormEvent } from "react";
import { api, getAdminToken, setAdminToken } from "../../api/client";

type Service = { id: number; name: string; base_url: string; api_key_tail: string; is_active: boolean };
type ModelConfig = { id: number; service_id: number; model_name: string; thinking_on: object | null; thinking_off: object | null; json_mode: boolean; is_active: boolean };
type Role = { role: string; primary_model: number | null; fallback_model: number | null; thinking: boolean; max_tokens: number; temperature: number };
type Param = { key: string; value: string; description: string };

const ROLE_LABELS: Record<string, string> = {
  extract: "抽取（主力）",
  classify: "分类与去重",
  theme_cell: "主题与场景单元",
  write_card: "写卡",
  verify: "校验",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      <div style={{ marginTop: 12 }}>{children}</div>
    </section>
  );
}

function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error-box" role="alert">{error}</div> : null;
}

export default function SettingsPage() {
  const [token, setToken] = useState(getAdminToken());
  const [draft, setDraft] = useState(token);
  const [services, setServices] = useState<Service[]>([]);
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [params, setParams] = useState<Param[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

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
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => { loadAll(); }, []);

  function saveToken() {
    setToken(draft.trim());
    setAdminToken(draft.trim());
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  }

  return (
    <main className="page">
      <h1>设置</h1>
      <p className="lead">管理员口令只保存在本标签页的会话存储里，关闭标签即清除。</p>
      <ErrorBox error={error} />

      <Section title="管理员口令">
        <div className="row">
          <input
            type="password"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="填写 ADMIN_TOKEN 环境变量的值"
            style={{ maxWidth: 360 }}
            autoComplete="off"
          />
          <button onClick={saveToken}>保存</button>
          {saved && <span className="pass">已保存</span>}
          {!isAdmin && <span className="hint">未设置口令时只能查看，不能修改</span>}
        </div>
      </Section>

      <ModelServicesSection services={services} isAdmin={isAdmin} onRefresh={loadAll} />
      <ModelsSection models={models} services={services} isAdmin={isAdmin} onRefresh={loadAll} />
      <RolesSection roles={roles} models={models} isAdmin={isAdmin} onRefresh={loadAll} />
      <ParamsSection params={params} isAdmin={isAdmin} onRefresh={loadAll} />
    </main>
  );
}

function ModelServicesSection({ services, isAdmin, onRefresh }: { services: Service[]; isAdmin: boolean; onRefresh: () => void }) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await api("/api/settings/services", { method: "POST", body: { name, base_url: url, api_key: key }, admin: true });
      setName(""); setUrl(""); setKey("");
      onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  return (
    <Section title="模型服务">
      <table className="result-table">
        <thead><tr><th>名称</th><th>地址</th><th>Key 末 4 位</th><th>状态</th></tr></thead>
        <tbody>
          {services.map((s) => (
            <tr key={s.id}>
              <td>{s.name}</td>
              <td className="meta">{s.base_url}</td>
              <td>{s.api_key_tail}</td>
              <td>{s.is_active ? <span className="pass">启用</span> : <span className="meta">停用</span>}</td>
            </tr>
          ))}
          {services.length === 0 && <tr><td colSpan={4} className="hint">暂无</td></tr>}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={add} className="form-grid" style={{ maxWidth: 600, marginTop: 16 }}>
          <label htmlFor="svc-name">名称</label>
          <input id="svc-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：llm-center 内网" required />
          <label htmlFor="svc-url">地址</label>
          <input id="svc-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://llm-center.modelbest.co/v1" required />
          <label htmlFor="svc-key">API Key</label>
          <input id="svc-key" type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="new-password" required />
          <span /><div className="row"><button type="submit" disabled={busy}>添加服务</button><ErrorBox error={error} /></div>
        </form>
      )}
    </Section>
  );
}

function ModelsSection({ models, services, isAdmin, onRefresh }: { models: ModelConfig[]; services: Service[]; isAdmin: boolean; onRefresh: () => void }) {
  const [svcId, setSvcId] = useState("");
  const [modelName, setModelName] = useState("");
  const [thinkOff, setThinkOff] = useState('{"thinking":{"type":"disabled"}}');
  const [thinkOn, setThinkOn] = useState('{"thinking":{"type":"enabled"}}');
  const [jsonMode, setJsonMode] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const off = thinkOff ? JSON.parse(thinkOff) : null;
      const on = thinkOn ? JSON.parse(thinkOn) : null;
      await api("/api/settings/models", { method: "POST", body: { service_id: Number(svcId), model_name: modelName, thinking_off: off, thinking_on: on, json_mode: jsonMode }, admin: true });
      setModelName(""); onRefresh();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  const svcName = (id: number) => services.find((s) => s.id === id)?.name ?? String(id);

  return (
    <Section title="模型">
      <table className="result-table">
        <thead><tr><th>模型名</th><th>所属服务</th><th>JSON 模式</th><th>状态</th></tr></thead>
        <tbody>
          {models.map((m) => (
            <tr key={m.id}>
              <td>{m.model_name}</td>
              <td className="meta">{svcName(m.service_id)}</td>
              <td>{m.json_mode ? "是" : "否"}</td>
              <td>{m.is_active ? <span className="pass">启用</span> : <span className="meta">停用</span>}</td>
            </tr>
          ))}
          {models.length === 0 && <tr><td colSpan={4} className="hint">暂无</td></tr>}
        </tbody>
      </table>
      {isAdmin && (
        <form onSubmit={add} className="form-grid" style={{ maxWidth: 600, marginTop: 16 }}>
          <label htmlFor="mod-svc">所属服务</label>
          <select id="mod-svc" value={svcId} onChange={(e) => setSvcId(e.target.value)} required>
            <option value="">选择服务…</option>
            {services.filter((s) => s.is_active).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <label htmlFor="mod-name">模型名</label>
          <input id="mod-name" value={modelName} onChange={(e) => setModelName(e.target.value)} placeholder="例如：deepseek-v4.1-flash-mb" required />
          <label htmlFor="mod-off">关闭思考参数</label>
          <textarea id="mod-off" value={thinkOff} onChange={(e) => setThinkOff(e.target.value)} rows={2} />
          <label htmlFor="mod-on">开启思考参数</label>
          <textarea id="mod-on" value={thinkOn} onChange={(e) => setThinkOn(e.target.value)} rows={2} />
          <label htmlFor="mod-json">支持 JSON 模式</label>
          <input id="mod-json" type="checkbox" checked={jsonMode} onChange={(e) => setJsonMode(e.target.checked)} style={{ width: "auto" }} />
          <span /><div className="row"><button type="submit" disabled={busy || !svcId}>添加模型</button><ErrorBox error={error} /></div>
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
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  const modelLabel = (id: number | null) => id ? (models.find((m) => m.id === id)?.model_name ?? String(id)) : "未设置";

  return (
    <Section title="角色配置">
      <table className="result-table">
        <thead><tr><th>角色</th><th>主模型</th><th>备用模型</th><th>思考</th><th>最大 token</th>{isAdmin && <th />}</tr></thead>
        <tbody>
          {roles.map((r) => (
            <tr key={r.role}>
              <td>{ROLE_LABELS[r.role] ?? r.role}</td>
              <td>{modelLabel(r.primary_model)}</td>
              <td>{modelLabel(r.fallback_model)}</td>
              <td>{r.thinking ? "开" : "关"}</td>
              <td>{r.max_tokens}</td>
              {isAdmin && <td><button className="secondary" onClick={() => startEdit(r)} style={{ padding: "3px 8px", fontSize: "var(--fs-meta)" }}>编辑</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
      {editing && (
        <form onSubmit={save} className="form-grid" style={{ maxWidth: 480, marginTop: 16 }}>
          <label>主模型</label>
          <select value={form.primary_model ?? ""} onChange={(e) => setForm({ ...form, primary_model: e.target.value ? Number(e.target.value) : null })}>
            <option value="">不设置</option>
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
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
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
                    <button onClick={() => save(p.key)} disabled={busy} style={{ padding: "3px 8px", fontSize: "var(--fs-meta)" }}>保存</button>
                    <button className="secondary" onClick={() => setEditing(null)} style={{ padding: "3px 8px", fontSize: "var(--fs-meta)" }}>取消</button>
                    {error && <span className="fail">{error}</span>}
                  </span>
                ) : p.value}
              </td>
              {isAdmin && <td>{editing !== p.key && <button className="secondary" onClick={() => { setEditing(p.key); setDraft(p.value); }} style={{ padding: "3px 8px", fontSize: "var(--fs-meta)" }}>编辑</button>}</td>}
            </tr>
          ))}
          {params.length === 0 && <tr><td colSpan={4} className="hint">暂无</td></tr>}
        </tbody>
      </table>
    </Section>
  );
}
