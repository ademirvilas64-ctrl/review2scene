import { ErrorBox, KeyValues, Section, useProbeCall } from "./shared";

type Qr = { is_logged_in: boolean; timeout: string | null; img: string | null };
type Status = { is_logged_in: boolean; username: string | null };

export default function XhsSection() {
  const health = useProbeCall<Record<string, unknown>>();
  const qr = useProbeCall<Qr>();
  const status = useProbeCall<Status>();
  const logout = useProbeCall<Record<string, unknown>>();

  async function clearLogin() {
    if (window.confirm("清除小红书组件里保存的登录态？清除后需要重新扫码。")) {
      await logout.run("/api/probe/xhs/logout", { method: "POST" });
    }
  }

  const img = qr.data?.img;
  return (
    <Section title="⑦ 小红书扫码登录" hint="请用小号扫码；只验证能登录，不搜索、不读笔记">
      <div className="row">
        <button className="secondary" onClick={() => health.run("/api/probe/xhs/health")} disabled={health.loading}>
          组件健康检查
        </button>
        <button onClick={() => qr.run("/api/probe/xhs/qrcode", { method: "POST" })} disabled={qr.loading}>
          {qr.loading ? "正在打开登录页…" : "获取二维码"}
        </button>
        <button className="secondary" onClick={() => status.run("/api/probe/xhs/status")} disabled={status.loading}>
          查询登录状态
        </button>
        <button className="danger" onClick={clearLogin} disabled={logout.loading}>
          清除登录态
        </button>
      </div>
      <ErrorBox error={health.error ?? qr.error ?? status.error ?? logout.error} />
      {health.data && <KeyValues rows={[["健康检查", health.data]]} />}
      {qr.data && (
        <>
          <KeyValues
            rows={[
              ["已登录", qr.data.is_logged_in],
              ["二维码有效期", qr.data.timeout],
            ]}
          />
          {img?.startsWith("data:image/") && <img className="qr" src={img} alt="小红书登录二维码" />}
        </>
      )}
      {status.data && (
        <KeyValues
          rows={[
            ["已登录", status.data.is_logged_in],
            ["账号昵称", status.data.username],
          ]}
        />
      )}
      {logout.data && <KeyValues rows={[["清除结果", logout.data]]} />}
    </Section>
  );
}
