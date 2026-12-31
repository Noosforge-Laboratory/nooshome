export const S = {me: null, sec: {}, incidents: [], events: [], skew: 0, lang: localStorage.lang || (navigator.language?.startsWith("vi") || !navigator.language ? "vi" : "en"), online: false};
export const t = (vi, en) => S.lang === "vi" ? vi : en;
export const pick = s => typeof s === "string" && s.includes("\x1f") ? s.split("\x1f")[S.lang === "vi" ? 0 : 1] : s ?? "";
export const esc = s => String(pick(s) ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = s => new Raw(s);
const out = v => v == null || v === false || v === true ? "" : v instanceof Raw ? v.s : Array.isArray(v) ? v.map(out).join("") : esc(v);
export const html = (s, ...v) => new Raw(s.reduce((a, x, i) => a + x + (i < v.length ? out(v[i]) : ""), ""));
export const num = (v, d = 1) => v == null || isNaN(v) ? "–" : Number(v).toLocaleString(S.lang === "vi" ? "vi-VN" : "en-GB", {maximumFractionDigits: d});
export function fmt(v, u) { if (v == null) return "–"; if (u === "%") return num(v, v < 10 ? 1 : 0) + " %"; if (u === "tok") { let i = 0; while (Math.abs(v) >= 1000 && i < 3) { v /= 1000; i++; } return num(v, v < 10 && i ? 1 : 0) + ["", " " + t("nghìn", "K"), " " + t("triệu", "M"), " " + t("tỷ", "bn")][i]; } if (u === "ms") return num(v, v < 10 ? 1 : 0) + " ms"; if (u === "°C") return num(v, 0) + " °C"; if (u === "B" || u === "B/s") { let i = 0; while (Math.abs(v) >= 1000 && i < 4) { v /= 1000; i++; } return num(v, v < 10 && i ? 1 : 0) + " " + ["B", "KB", "MB", "GB", "TB"][i] + (u === "B/s" ? "/s" : ""); } return num(v); }
const TZ = "Asia/Ho_Chi_Minh", d = o => new Intl.DateTimeFormat(S.lang === "vi" ? "vi-VN" : "en-GB", {timeZone: TZ, hourCycle: "h23", ...o});
export const clock = (s, span = 86400) => span > 2 * 86400 ? d({day: "2-digit", month: "2-digit"}).format(s * 1e3) : d({hour: "2-digit", minute: "2-digit", ...(span < 1800 ? {second: "2-digit"} : {})}).format(s * 1e3);
export const day = s => s ? d({day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"}).format(s * 1e3) : "–";
export const now = () => Date.now() / 1e3 + S.skew;
export const dur = s => { s = Math.max(0, Math.round(s)); const [a, b, c, e] = S.lang === "vi" ? ["giây", "phút", "giờ", "ngày"] : ["s", "min", "h", "d"]; return s < 60 ? `${s} ${a}` : s < 3600 ? `${Math.floor(s / 60)} ${b}` : s < 86400 ? `${Math.floor(s / 3600)} ${c} ${Math.floor(s % 3600 / 60) || ""}${Math.floor(s % 3600 / 60) ? " " + b : ""}`.trim() : `${Math.floor(s / 86400)} ${e} ${Math.floor(s % 86400 / 3600)} ${c}`; };
export const ago = s => s ? t(`${dur(now() - s)} trước`, `${dur(now() - s)} ago`) : "–";
export async function api(method, path, body) {
  let r; try { r = await fetch("/api/" + path, {method, headers: {"Content-Type": "application/json", "X-CSRF": S.me?.csrf || ""}, body: body === undefined ? undefined : JSON.stringify(body)}); } catch { throw Error(t("Mất kết nối tới NoosHome", "Lost connection to NoosHome")); }
  const j = await r.json().catch(() => ({})); if (r.status === 401 && S.me?.user) location.reload(); if (!r.ok) throw Error(pick(j.error) || "HTTP " + r.status); return j;
}
export const get = p => api("GET", p), post = (p, b = {}) => api("POST", p, b);
export const role = r => ({viewer: 1, operator: 2, owner: 3})[S.me?.user?.role] >= ({viewer: 1, operator: 2, owner: 3})[r];
export const data = n => S.sec[n]?.data;
export const stale = n => { const s = S.sec[n]; return s?.t && now() - s.t > Math.max(s.step * 3, 20); };
