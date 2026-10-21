import { ErrorBox, KeyValues, Section, useProbeCall } from "./shared";

type Disk = { path: string; total_mib: number; free_mib: number };
type Resources = Record<string, unknown> & { disks: Disk[]; env_names: string[] };

export default function ResourcesSection() {
  const call = useProbeCall<Resources>();
  const data = call.data;

  return (
    <Section title="⑥ 资源配额" hint="当前 web+api 容器看到的上限">
      <button className="secondary" onClick={() => call.run("/api/probe/resources")} disabled={call.loading}>
        读取
      </button>
      <ErrorBox error={call.error} />
      {data && (
        <>
          <KeyValues
            rows={[
              ["主机名（实例）", data.hostname],
              ["CPU 架构", data.machine],
              ["内核", data.kernel],
              ["Python", data.python],
              ["运行用户 uid", data.uid],
              ["可见 CPU 数", data.cpu_count_visible],
              ["CPU 上限（核）", data.cpu_limit ?? "无限制"],
              ["内存上限 MiB", data.memory_limit_mib ?? "无限制"],
              ["当前内存 MiB", data.memory_current_mib],
              ["节点内存 MiB", data.node_memory_mib],
              ["cgroup", data.cgroup],
              ...data.disks.map((d): [string, unknown] => [`磁盘 ${d.path}`, `共 ${d.total_mib} MiB，剩 ${d.free_mib} MiB`]),
              ["数据库主机解析", data.db_host],
            ]}
          />
          <details style={{ marginTop: 12 }}>
            <summary className="hint">环境变量名（{data.env_names.length} 个，只列名称）</summary>
            <p className="meta">{data.env_names.join("  ")}</p>
          </details>
        </>
      )}
    </Section>
  );
}
