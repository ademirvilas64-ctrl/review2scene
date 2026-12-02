import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { api, errorText } from "../../api/client";
import { useStatus } from "../../api/queries";
import type { StatusCheck } from "../../api/types";
import { fullTime, relativeTime } from "../../lib/time";

type Tone = "ok" | "bad" | "idle";

function Item({ tone, name, children }: { tone: Tone; name: string; children: ReactNode }) {
  return (
    <div className={`status-item status-${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      <span className="status-name">{name}</span>
      <div className="status-text">{children}</div>
    </div>
  );
}

function when(iso: string | null | undefined): ReactNode {
  return iso ? <span title={fullTime(iso)}>{relativeTime(iso)}</span> : "—";
}

function uptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d ? `${d} 天 ${h} 小时` : h ? `${h} 小时 ${m} 分钟` : `${m} 分钟`;
}

function gb(mib: number | null): string {
  return mib === null ? "—" : mib >= 1024 ? `${(mib / 1024).toFixed(1)} GB` : `${Math.round(mib)} MB`;
}

/**
 * 运行状态（PLAN §8.1 v4.16，原「平台检测」页）：模型、汽车之家、小红书、数据库、任务、服务器。
 * 所有人可看、不含 Key；管理员可以「重新检测」（测一遍各启用模型、访问一次汽车之家）。
 */
export default function StatusPanel({ isAdmin }: { isAdmin: boolean }) {
  const { data, error, isLoading, dataUpdatedAt } = useStatus();
  const queryClient = useQueryClient();
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [autohomeCheck, setAutohomeCheck] = useState<StatusCheck["autohome_check"] | null>(null);

  async function recheck() {
    setChecking(true);
    setCheckError(null);
    try {
      const r = await api<StatusCheck>("/api/status/check", { method: "POST", admin: true });
      setAutohomeCheck(r.autohome_check ?? null);
      const { autohome_check: _ignored, ...status } = r;
      queryClient.setQueryData(["status"], status);
    } catch (e) {
      setCheckError(errorText(e));
    } finally {
      setChecking(false);
    }
  }

  if (isLoading) return <p className="hint">加载中…</p>;
  if (error || !data) return <div className="error-box">{error ? errorText(error) : "取不到运行状态"}</div>;

  const models = data.models?.items ?? [];
  const xhs = data.xiaohongshu;
  const ah = data.autohome;
  const tasks = data.tasks;
  const server = data.server;

  return (
    <section className="status-panel">
      <div className="status-head">
        <p className="hint">平台各部分现在是否正常。研究卡住时先看这里。{dataUpdatedAt ? `（${relativeTime(new Date(dataUpdatedAt).toISOString())} 更新）` : ""}</p>
        {isAdmin ? (
          <button type="button" onClick={() => void recheck()} disabled={checking}>
            {checking ? "检测中…（约半分钟）" : "重新检测"}
          </button>
        ) : (
          <span className="meta">输入管理员口令后可以重新检测</span>
        )}
      </div>
      {checkError && <div className="error-box">{checkError}</div>}

      <div className="status-list">
        {data.db === "error" ? (
          <Item tone="bad" name="数据库">连不上数据库，其他几项也查不了。请联系管理员看部署日志。</Item>
        ) : (
          <>
            <Item tone={!models.length || data.models?.paused || models.some((m) => m.check && !m.check.ok) ? "bad" : models.some((m) => m.check?.ok || m.last_success) ? "ok" : "idle"} name="模型">
              {!models.length && (
                <p>还没配置可用的模型，研究发不起来。<Link to="/settings/models">去配置 ›</Link></p>
              )}
              {data.models?.paused && <p className="fail">模型服务连续出错，平台暂停 1 分钟后自动继续。</p>}
              {models.map((m) => (
                <p key={m.id}>
                  <b>{m.name}</b> <span className="meta">（{m.service}）</span>{" "}
                  {m.check ? (
                    m.check.ok ? (
                      <span className="pass">测试通过</span>
                    ) : (
                      <span className="fail">测试没通过：{m.check.note}</span>
                    )
                  ) : (
                    <span className="meta">还没测过</span>
                  )}
                  {m.check && <span className="meta"> · {when(m.check.at)} 测的{m.check.ok && m.check.note ? `，${m.check.note}` : ""}</span>}
                  {m.last_success && <span className="meta"> · 最近一次调用成功 {when(m.last_success)}</span>}
                </p>
              ))}
            </Item>
            <Item tone={autohomeCheck?.ok === false || (ah?.failed_today ?? 0) > 0 ? "bad" : ah?.last_fetch || autohomeCheck?.ok ? "ok" : "idle"} name="汽车之家">
              <p>最近一次抓取 {when(ah?.last_fetch)}</p>
              {(ah?.failed_today ?? 0) > 0 && (
                <p className="fail">最近一天有 {ah?.failed_today} 次抓取失败{ah?.last_error ? `：${ah.last_error}` : ""}</p>
              )}
              {autohomeCheck && (
                <p className={autohomeCheck.ok ? "" : "fail"}>刚才试了一次：{autohomeCheck.note}</p>
              )}
            </Item>
            <Item tone={!xhs?.configured ? "idle" : xhs.state === "ok" ? "ok" : xhs.state === "unbound" ? "idle" : "bad"} name="小红书">
              {!xhs?.configured ? (
                <p className="meta">没有部署小红书组件，研究只抓汽车之家。</p>
              ) : xhs.state === "ok" ? (
                <p>已绑定{xhs.username ? `（${xhs.username}）` : ""} · 今天还剩 {xhs.remaining} 篇（每天 {xhs.daily_cap} 篇）</p>
              ) : (
                <p>
                  账号{xhs.state_label}{xhs.reason ? `：${xhs.reason}` : ""}。<Link to="/settings/xhs">去绑定 ›</Link>
                </p>
              )}
            </Item>
            <Item tone="ok" name="数据库"><p>正常</p></Item>
            <Item tone={tasks && (tasks.studies || tasks.queued) ? "ok" : "idle"} name="任务">
              <p>
                进行中的研究 {tasks?.studies ?? 0} 项 · 正在跑 {tasks?.running ?? 0} 个任务 · 排队 {tasks?.queued ?? 0} 个
              </p>
            </Item>
          </>
        )}
        <Item tone="ok" name="服务器">
          <p>
            版本 v{server.version} · 已运行 {uptime(server.uptime_s)}
            {server.memory_limit_mib !== null && ` · 内存 ${gb(server.memory_current_mib)} / ${gb(server.memory_limit_mib)}`}
            {server.cpu_limit !== null && ` · CPU 上限 ${server.cpu_limit} 核`}
          </p>
        </Item>
      </div>
    </section>
  );
}
