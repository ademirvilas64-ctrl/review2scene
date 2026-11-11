/**
 * Fetch wrapper for API calls that need the admin token.
 * Token is kept only in sessionStorage — never in a cookie or localStorage.
 */

const ADMIN_TOKEN_KEY = "r2s.adminToken";

export function getAdminToken(): string {
  return sessionStorage.getItem(ADMIN_TOKEN_KEY) ?? "";
}

export function setAdminToken(token: string): void {
  if (token) sessionStorage.setItem(ADMIN_TOKEN_KEY, token);
  else sessionStorage.removeItem(ADMIN_TOKEN_KEY);
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type ApiInit = Omit<RequestInit, "body"> & { body?: unknown; admin?: boolean; probeToken?: string };

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  return JSON.stringify(detail);
}

export async function api<T>(path: string, init: ApiInit = {}): Promise<T> {
  const { body, admin, probeToken, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (body !== undefined) headers.set("Content-Type", "application/json");
  // 请求头只能放 ISO-8859-1 字符：口令先按 URI 编码（中文口令也能用），后端解码后再比对
  if (admin) headers.set("X-Admin-Token", encodeURIComponent(getAdminToken()));
  if (probeToken) headers.set("X-Probe-Token", encodeURIComponent(probeToken));

  const resp = await fetch(path, {
    ...rest,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await resp.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!resp.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : data;
    throw new ApiError(resp.status, `${resp.status} ${describe(detail) || resp.statusText}`);
  }
  return data as T;
}

function attachmentName(disposition: string | null): string | null {
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition ?? "");
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      // 解不出来就用下面的英文名
    }
  }
  return /filename="([^"]+)"/i.exec(disposition ?? "")?.[1] ?? null;
}

/** 下载后端生成的文件。带 body 时用 POST（导出条件放不进网址的场合），返回文件名。 */
export async function download(path: string, body?: unknown): Promise<string> {
  const resp = await fetch(
    path,
    body === undefined
      ? {}
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
  );
  if (!resp.ok) {
    const text = await resp.text();
    let detail: unknown = text;
    try {
      const data: unknown = JSON.parse(text);
      detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : data;
    } catch {
      // 不是 JSON 就原样显示
    }
    throw new ApiError(resp.status, `${resp.status} ${describe(detail) || resp.statusText}`);
  }
  const name = attachmentName(resp.headers.get("Content-Disposition")) ?? "export";
  const url = URL.createObjectURL(await resp.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

/** 给人看的出错信息：去掉前面的状态码。 */
export function errorText(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  return message.replace(/^\d{3} /, "");
}
