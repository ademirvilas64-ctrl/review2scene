import { useState } from "react";

import { ErrorBox, fmt, KeyValues, Section, useProbeCall } from "./shared";

type Marker = { id: number; note: string; created_at: string; pg_started_at: string; system_identifier: string };
type Heartbeat = { worker: string; started_at: string; beat_at: string; beats: number; age_s: number };
type Persist = Record<string, unknown> & { markers: Marker[]; heartbeats: Heartbeat[] };

export default function PersistSection() {
  const status = useProbeCall<Persist>();
  const writer = useProbeCall<{ id: number }>();
  const [note, setNote] = useState("");

  async function writeMarker() {
    const text = note.trim() || `M0 标记 ${new Date().toLocaleString("zh-CN")}`;
    if (await writer.run("/api/probe/persist/marker", { method: "POST", body: { note: text } })) {
      setNote("");
      await status.run("/api/probe/persist");
    }
  }

  const data = status.data;
  return (
    <Section title="④ 数据库持久化" hint="写入标记 → 重启或重新部署 db → 标记还在、库标识不变即通过">
      <div className="row">
        <button className="secondary" onClick={() => status.run("/api/probe/persist")} disabled={status.loading}>
          读取
        </button>
        <input style={{ maxWidth: 320 }} value={note} onChange={(e) => setNote(e.target.value)} placeholder="标记说明（可空）" maxLength={200} />
        <button onClick={writeMarker} disabled={writer.loading}>
          写入标记
        </button>
      </div>
      <ErrorBox error={status.error ?? writer.error} />
      {data && (
        <>
          <KeyValues
            rows={[
              ["数据库版本", data.server_version],
              ["数据库启动时间", data.pg_started_at],
              ["库标识 system_identifier", data.system_identifier],
              ["数据目录", data.data_directory],
              ["数据库地址", data.server_addr],
            ]}
          />
          <h3 className="hint">标记（最近 20 条）</h3>
          <table className="result-table">
            <thead>
              <tr>
                <th>#</th>
                <th>说明</th>
                <th>写入时间</th>
                <th>写入时数据库启动于</th>
                <th>写入时库标识</th>
              </tr>
            </thead>
            <tbody>
              {data.markers.map((m) => (
                <tr key={m.id}>
                  <td>{m.id}</td>
                  <td>{m.note}</td>
                  <td>{fmt(m.created_at)}</td>
                  <td>{fmt(m.pg_started_at)}</td>
                  <td className={m.system_identifier === data.system_identifier ? "" : "fail"}>{fmt(m.system_identifier)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3 className="hint">worker 心跳（每 10 秒一次）</h3>
          <table className="result-table">
            <thead>
              <tr>
                <th>worker</th>
                <th>进程启动</th>
                <th>最近心跳</th>
                <th>距今 秒</th>
                <th>累计</th>
              </tr>
            </thead>
            <tbody>
              {data.heartbeats.map((h) => (
                <tr key={h.worker}>
                  <td>{h.worker}</td>
                  <td>{fmt(h.started_at)}</td>
                  <td>{fmt(h.beat_at)}</td>
                  <td className={h.age_s > 30 ? "fail" : "pass"}>{h.age_s}</td>
                  <td>{h.beats}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Section>
  );
}
