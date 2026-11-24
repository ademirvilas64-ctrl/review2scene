import { useState } from "react";
import { api } from "../../api/client";

export type Param = { key: string; value: string; description: string };

export const SMALL = { padding: "3px 8px", fontSize: "var(--fs-meta)" } as const;

export function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="section">
      <h2>{title}</h2>
      {hint && <p className="hint">{hint}</p>}
      <div style={{ marginTop: 12 }}>{children}</div>
    </section>
  );
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error-box" role="alert">{error}</div> : null;
}

export function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

/** 运行参数表：一行一个参数，管理员可以逐个改。 */
export function ParamsTable({ params, isAdmin, onRefresh }: { params: Param[]; isAdmin: boolean; onRefresh: () => void }) {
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
  );
}
