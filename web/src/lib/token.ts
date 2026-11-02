/**
 * 口令、令牌输入的整理：去掉首尾空白和引号；粘贴了 .env 里的整行（如 PROBE_TOKEN=xxx）时只取等号后面。
 * 没有人会把口令本身设成以 "ADMIN_TOKEN=" 开头，所以去掉这个前缀不会误伤。
 */
const ENV_PREFIX = /^(?:export\s+)?(?:ADMIN_TOKEN|PROBE_TOKEN)\s*=\s*/i;

export function cleanToken(raw: string): string {
  let value = raw.trim().replace(ENV_PREFIX, "").trim();
  const quote = value[0];
  if (value.length >= 2 && (quote === '"' || quote === "'") && value.endsWith(quote)) {
    value = value.slice(1, -1).trim();
  }
  return value;
}
