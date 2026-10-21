import { ErrorBox, fmt, KeyValues, Section, useProbeCall } from "./shared";

type HeaderRow = { name: string; value: string; identity_hint: boolean };
type RequestInfo = { client_ip: string; scheme: string; host: string; path: string; headers: HeaderRow[]; cookie_names: string[] };

export default function IdentitySection() {
  const call = useProbeCall<RequestInfo>();
  const data = call.data;
  const hinted = data?.headers.filter((h) => h.identity_hint) ?? [];

  return (
    <Section title="⑤ 访问范围与用户身份" hint="看网关转给应用的请求里有没有当前登录用户的信息">
      <div className="row">
        <button className="secondary" onClick={() => call.run("/api/probe/request")} disabled={call.loading}>
          查看本次请求
        </button>
        <span className="hint">Cookie、Authorization 和令牌类请求头只显示长度，不显示内容</span>
      </div>
      <ErrorBox error={call.error} />
      {data && (
        <>
          <KeyValues
            rows={[
              ["客户端 IP", data.client_ip],
              ["访问地址", `${data.scheme}://${data.host}${data.path}`],
              ["疑似身份请求头", hinted.length ? hinted.map((h) => h.name).join("，") : "无"],
              ["Cookie 名", data.cookie_names.length ? data.cookie_names.join("，") : "无"],
            ]}
          />
          <table className="result-table">
            <thead>
              <tr>
                <th>请求头</th>
                <th>值</th>
              </tr>
            </thead>
            <tbody>
              {data.headers.map((h, i) => (
                <tr key={`${h.name}-${i}`} className={h.identity_hint ? "highlight-row" : ""}>
                  <td>{h.name}</td>
                  <td>{fmt(h.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Section>
  );
}
