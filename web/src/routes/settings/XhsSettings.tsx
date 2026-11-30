/** 设置页的两节（PLAN §5.2 v4.13）：小红书账号（状态、扫码绑定、解绑、今日额度）、小红书搜索（搜索词表、上限；v4.15 起是车主自己会写的话）。 */

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import { useXhsAccount } from "../../api/queries";
import type { XhsAccount } from "../../api/types";
import { ErrorBox, ParamsTable, Section, SMALL, message, type Param } from "./shared";

type Qr = { is_logged_in: boolean; timeout: string | null; img: string | null };

const STATE_CLASS: Record<string, string> = { ok: "pass", expired: "fail", blocked: "fail", unbound: "meta" };

function timeText(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "";
}

export function XhsAccountSection({ isAdmin }: { isAdmin: boolean }) {
  const { data, error: loadError } = useXhsAccount();
  const queryClient = useQueryClient();
  const [qr, setQr] = useState<Qr | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function call(what: string, path: string) {
    setBusy(what); setError(null);
    try {
      const account = await api<XhsAccount>(path, { method: "POST", admin: true });
      queryClient.setQueryData(["xhs-account"], account);
      return account;
    } catch (err) {
      setError(message(err));
      queryClient.invalidateQueries({ queryKey: ["xhs-account"] });
      return null;
    } finally { setBusy(null); }
  }

  async function bind() {
    setBusy("qr"); setError(null); setQr(null);
    try {
      const result = await api<Qr>("/api/xhs/account/qrcode", { method: "POST", admin: true });
      if (result.is_logged_in) await call("check", "/api/xhs/account/check");
      else setQr(result);
    } catch (err) {
      setError(message(err));
      queryClient.invalidateQueries({ queryKey: ["xhs-account"] });
    }
    finally { setBusy((b) => (b === "qr" ? null : b)); }
  }

  async function scanned() {
    const account = await call("check", "/api/xhs/account/check");
    if (account?.state === "ok") setQr(null);
  }

  async function unbind() {
    if (!window.confirm("解绑后小红书的抓取会停下，要重新扫码才能继续。确定解绑？")) return;
    setQr(null);
    await call("unbind", "/api/xhs/account/unbind");
  }

  return (
    <Section
      title="小红书账号"
      hint="全员共用一个小红书账号（建议用小号）。扫码由管理员本人用手机完成，平台不代登录；只读笔记，不发布、不评论、不点赞、不收藏。"
    >
      <ErrorBox error={loadError ? message(loadError) : null} />
      {data && (
        <div className="kv">
          <span className="meta">状态</span>
          <span>
            <span className={STATE_CLASS[data.state] ?? ""}>{data.state_label}</span>
            {data.username && <span className="meta">　账号：{data.username}</span>}
            {data.checked_at && <span className="meta">　上次检查：{timeText(data.checked_at)}</span>}
          </span>
          {data.reason && data.state !== "ok" && (
            <>
              <span className="meta">原因</span>
              <span className="fail">{data.reason}</span>
            </>
          )}
          <span className="meta">今日用量</span>
          <span>
            搜索 {data.searches_today} 次，笔记详情 {data.details_today} / {data.daily_cap} 篇（还剩 {data.remaining} 篇）
          </span>
        </div>
      )}
      {data && !data.configured && <p className="hint">小红书组件还没部署（缺 XHS_MCP_URL），暂时不能绑定。</p>}
      {data?.state === "blocked" && (
        <p className="hint">被小红书限制后不会自动恢复：请先用手机登录这个账号，按提示完成验证，再点「重新检查」。</p>
      )}
      {isAdmin ? (
        <div className="row" style={{ marginTop: 12 }}>
          {data?.state !== "ok" && (
            <button onClick={bind} disabled={busy !== null || !data?.configured}>
              {busy === "qr" ? "正在打开登录页…" : "扫码绑定"}
            </button>
          )}
          <button className="secondary" onClick={() => call("check", "/api/xhs/account/check")} disabled={busy !== null || !data?.configured}>
            {busy === "check" ? "检查中…" : "重新检查"}
          </button>
          {data && data.state !== "unbound" && (
            <button className="danger" onClick={unbind} disabled={busy !== null}>
              {busy === "unbind" ? "解绑中…" : "解绑"}
            </button>
          )}
        </div>
      ) : (
        <p className="hint">填管理员口令后可以扫码绑定、重新检查、解绑。</p>
      )}
      <ErrorBox error={error} />
      {qr?.img?.startsWith("data:image/") && (
        <div style={{ marginTop: 12 }}>
          <p>用手机小红书 App 扫下面的二维码，4 分钟内有效；扫好后点「扫好了」。</p>
          <img className="qr" src={qr.img} alt="小红书登录二维码" />
          <div className="row" style={{ marginTop: 8 }}>
            <button onClick={scanned} disabled={busy !== null}>{busy === "check" ? "检查中…" : "扫好了"}</button>
            <button className="secondary" onClick={() => setQr(null)}>收起</button>
          </div>
        </div>
      )}
    </Section>
  );
}

export function XhsSearchSection({ params, isAdmin, onRefresh }: { params: Param[]; isAdmin: boolean; onRefresh: () => void }) {
  const { data } = useXhsAccount();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const words = data?.scene_words ?? [];

  async function save() {
    setBusy(true); setError(null);
    try {
      const list = draft.split(/[\n、,，]/).map((w) => w.trim()).filter(Boolean);
      const account = await api<XhsAccount>("/api/xhs/words", { method: "PUT", body: { words: list }, admin: true });
      queryClient.setQueryData(["xhs-account"], account);
      setEditing(false); onRefresh();
    } catch (err) { setError(message(err)); }
    finally { setBusy(false); }
  }

  return (
    <Section
      title="小红书搜索"
      hint="每款车搜「车型名 + 每个词」，综合排序、只要图文、只取首屏。用车主自己会写的话，少招销售号；搜索词只决定搜到什么，不决定算什么场景。"
    >
      <div className="kv">
        <span className="meta">搜索词</span>
        {editing ? (
          <span>
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={6} style={{ maxWidth: 320 }} />
            <span className="hint">一行一个词，最多 30 个、每个最多 20 字</span>
            <span className="row" style={{ marginTop: 6 }}>
              <button onClick={save} disabled={busy} style={SMALL}>保存</button>
              <button className="secondary" onClick={() => setEditing(false)} style={SMALL}>取消</button>
            </span>
            <ErrorBox error={error} />
          </span>
        ) : (
          <span className="row">
            <span>{words.join("、")}</span>
            {isAdmin && (
              <button className="secondary" style={SMALL} onClick={() => { setDraft(words.join("\n")); setEditing(true); setError(null); }}>
                编辑
              </button>
            )}
          </span>
        )}
        <span className="meta">示例</span>
        <span className="meta">{words.length ? `蔚来ES8 ${words[0]}…共 ${words.length} 个搜索词` : ""}</span>
      </div>
      <div style={{ marginTop: 12 }}>
        <ParamsTable
          params={params.filter((p) => p.key !== "xhs_scene_words")}
          isAdmin={isAdmin}
          onRefresh={() => { onRefresh(); queryClient.invalidateQueries({ queryKey: ["xhs-account"] }); }}
        />
      </div>
    </Section>
  );
}
