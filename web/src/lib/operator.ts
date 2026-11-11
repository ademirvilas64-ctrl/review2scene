/** 标记人（PLAN §7.9 v4.12）：平台不设登录，称呼自愿填写，另给这台浏览器一个随机代号。
 *  两样都只存在这台浏览器的 localStorage 里；清了浏览器数据会再问一次称呼、换一个新代号。 */

const NAME = "r2s:operator:name";
const CODE = "r2s:operator:code";
const ASKED = "r2s:operator:asked";
export const NAME_MAX = 20;

// localStorage 不可用（隐私模式、被禁用）时退回内存：这次打开期间仍然一致
const memory = new Map<string, string>();

function read(key: string): string | null {
  try {
    return localStorage.getItem(key) ?? memory.get(key) ?? null;
  } catch {
    return memory.get(key) ?? null;
  }
}

function write(key: string, value: string) {
  memory.set(key, value);
  try {
    localStorage.setItem(key, value);
  } catch {
    // 存不进去就只留在内存里
  }
}

const ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789";

function randomCode(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => ALPHABET[b % ALPHABET.length]).join("");
}

/** 这台浏览器的代号：12 位随机小写字母数字，不含任何个人信息。 */
export function operatorCode(): string {
  const saved = read(CODE);
  if (saved && /^[0-9a-z]{4,32}$/.test(saved)) return saved;
  const code = randomCode();
  write(CODE, code);
  return code;
}

export function operatorName(): string {
  return (read(NAME) ?? "").trim().slice(0, NAME_MAX);
}

export function setOperatorName(name: string) {
  write(NAME, name.trim().slice(0, NAME_MAX));
  write(ASKED, "1");
}

/** 问没问过称呼（填了或点了跳过都算问过）。 */
export function operatorAsked(): boolean {
  return read(ASKED) === "1";
}

/** 标记人的显示，和后端 marker_label 一致。 */
export function markerLabel(name: string, code: string): string {
  if (name) return name;
  return code ? `未署名（浏览器 ${code.slice(0, 4).toUpperCase()}）` : "未署名";
}

/** 标记时间：11-10 14:32（不是今年的带年份）。 */
export function markTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const two = (n: number) => String(n).padStart(2, "0");
  const text = `${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
  return d.getFullYear() === new Date().getFullYear() ? text : `${d.getFullYear()}-${text}`;
}
