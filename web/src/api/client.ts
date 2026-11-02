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
