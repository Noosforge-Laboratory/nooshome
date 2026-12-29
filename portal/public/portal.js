const $ = (q) => document.querySelector(q), dlg = $("#dlg");
let lang = localStorage.lang ?? (navigator.language?.startsWith("vi") ? "vi" : "en"), D = null, last = "";
const t = (vi, en) => (lang === "vi" ? vi : en);
const pick = (s) => { const p = String(s ?? "").split("\x1f"); return p.length > 1 ? p[lang === "vi" ? 0 : 1] : p[0]; };
const esc = (s) => pick(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const ago = (ms) => { const s = Math.max(0, (Date.now() - ms) / 1000), [n, vi, en] = s < 60 ? [s, "giây", "s"] : s < 3600 ? [s / 60, "phút", "min"] : s < 86400 ? [s / 3600, "giờ", "h"] : [s / 86400, "ngày", "d"]; return t(`${Math.floor(n)} ${vi} trước`, `${Math.floor(n)} ${en} ago`); };
const toast = (m) => { const e = $("#toast"); e.textContent = m; e.className = "on"; clearTimeout(toast.t); toast.t = setTimeout(() => (e.className = ""), 5000); };
const ERR = () => ({ signed_out: t("Hãy đăng nhập lại", "Please sign in again"), offline: t("Máy chạy app đang tắt hoặc mất mạng", "The machine that runs the apps is off or has no network"), not_yours: t("App này của người khác", "This app belongs to someone else"), taken: t("Tên này đã được dùng cho repo khác", "This name is used by another repository"), invalid: t("Tên app hoặc repo không hợp lệ", "The app or repository name is not valid"), slow_down: t("Bạn gửi quá nhiều yêu cầu, thử lại sau 10 phút", "Too many requests, try again in 10 minutes"), unknown: t("Không có app này", "There is no such app") });
const LOGIN = () => ({ not_member: t("Tài khoản GitHub này chưa ở trong tổ chức Noosforge.", "This GitHub account is not in the Noosforge organisation."), expired: t("Lần đăng nhập đã hết hạn, hãy thử lại.", "That sign-in expired, please try again."), github: t("GitHub chưa trả lời, hãy thử lại.", "GitHub did not answer, please try again."), not_configured: t("Portal chưa được nối với GitHub.", "The portal is not connected to GitHub yet.") });
async function api(path, body) {
  const r = await fetch("/api/" + path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF": D?.csrf ?? "" }, body: JSON.stringify(body) }), j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(Error(ERR()[j.error] ?? t("Có lỗi, hãy thử lại", "Something went wrong, please try again")), { code: j.error }); return j;
}
const SITES = () => [
  ["https://www.noosforge.workers.dev", "Website Noosforge", t("Giới thiệu, dự án và bài viết", "About, projects and posts")],
  ["https://admin.noosforge.workers.dev", t("Quản trị website", "Website admin"), t("Viết bài và sửa nội dung", "Write posts and edit content")],
  ["https://dash.noospire.workers.dev", "NoosPire", t("Theo dõi bảo mật và tài sản", "Security and asset monitoring")],
  [`https://github.com/${D.org}`, "GitHub", t("Mã nguồn của tất cả dự án", "Source code of every project")],
];
const STATUS = { waiting: ["wait", () => t("chờ duyệt lần đầu", "waiting for first approval")], queued: ["wait", () => t("đang xếp hàng", "queued")], building: ["wait", () => t("đang build", "building")], running: ["ok", () => t("đang chạy", "running")], stopped: ["", () => t("đã dừng", "stopped")], failed: ["bad", () => t("lỗi", "failed")], refused: ["bad", () => t("không được duyệt", "not approved")] };
const mark = (s) => { const [k, f] = STATUS[s] ?? ["", () => s]; return `<span class="mark ${k}">${esc(f())}</span>`; };
const btn = (act, label, name, cls = "") => `<button type="button" class="btn ${cls}" data-act="${act}" data-name="${esc(name ?? "")}">${label}</button>`;
const app = (a) => `<article class="tile"><header><h3>${esc(a.name)}</h3>${mark(a.status)}</header><small>${esc(a.repo)}${a.sha ? ` @ <code>${esc(a.sha.slice(0, 7))}</code>` : ""} · ${esc(a.by)}${a.public ? ` · ${t("công khai", "public")}` : ""}</small>${a.error ? `<p>${esc(a.error)}</p>` : ""}<div class="acts">${a.live ? `<a class="btn dark" href="/go?to=/${esc(a.name)}/" target="_blank" rel="noopener">${t("Mở", "Open")}</a>` : ""}${a.mine && !["waiting", "refused"].includes(a.status) ? btn("deploy", t("Deploy lại", "Deploy again"), a.name) + (a.live ? btn("stop", t("Dừng", "Stop"), a.name) : a.status === "stopped" ? btn("start", t("Chạy", "Start"), a.name) : "") + btn("logs", "Log", a.name) : ""}</div></article>`;
function view() {
  const m = D.machine, L = D.limits, n = (v) => (v == null ? "–" : `${Math.round(v)}<small> %</small>`);
  return `<header class="top"><a class="brand" href="/"><img src="/icon.svg" alt="" width="28" height="28">Noosforge Portal</a><div class="ctl">${D.me.avatar ? `<img src="${esc(D.me.avatar)}" alt="">` : ""}<span>${esc(D.me.login)}</span><button type="button" class="btn" data-act="lang">${lang === "vi" ? "English" : "Tiếng Việt"}</button><button type="button" class="btn" data-act="logout">${t("Đăng xuất", "Sign out")}</button></div></header><main>
  <section><div><h1>${t("Mọi thứ của Noosforge ở một nơi.", "Everything Noosforge, in one place.")}</h1><p class="lede">${t("Mở các hệ thống của nhóm, và đưa dự án của bạn lên chạy thử.", "Open the team's systems, and put your own project online.")}</p></div>
    <div class="tiles">${SITES().map(([u, h, p]) => `<a class="tile" href="${esc(u)}" target="_blank" rel="noopener"><h3>${esc(h)}</h3><small>${esc(p)}</small></a>`).join("")}</div></section>
  <section><div class="row"><div><h2>${t("App đang host", "Hosted apps")}</h2><small>${L ? t(`Tối đa ${L.running} app chạy cùng lúc, mỗi app ${L.memory_mb} MB RAM. App không có Internet và không giữ lại file.`, `Up to ${L.running} apps at once, ${L.memory_mb} MB of memory each. Apps have no Internet access and keep no files.`) : ""}</small></div>${btn("new", t("Deploy dự án", "Deploy a project"), "", "dark")}</div>
    ${D.online ? "" : `<p class="notice">${t("Portal chưa kết nối được với máy chạy app. Các app tạm thời không mở được, trang này tự cập nhật khi có kết nối.", "The portal is not connected to the machine that runs the apps. Apps cannot be opened for now. This page updates by itself.")}</p>`}
    ${D.apps.length ? `<div class="tiles">${D.apps.map((a) => app(D.online ? a : { ...a, live: false })).join("")}</div>` : `<p class="empty">${t("Chưa có app nào.", "No apps yet.")}</p>`}</section>
  ${D.asks.length ? `<section><h2>${t("Yêu cầu gần đây", "Recent requests")}</h2><div class="scroll"><table><thead><tr><th>${t("Khi nào", "When")}</th><th>${t("Ai", "Who")}</th><th>${t("Yêu cầu", "Request")}</th><th>${t("Kết quả", "Result")}</th></tr></thead><tbody>${D.asks.map((a) => `<tr><td>${ago(a.at)}</td><td>${esc(a.login)}</td><td>${esc(a.verb)} ${esc(a.name)}</td><td>${a.state === "sent" ? t("đã gửi", "sent") : a.state === "refused" ? t("từ chối", "refused") : t("đã nhận", "accepted")}${a.note ? `: ${esc(a.note)}` : ""}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
  <section><h2>${t("Máy chủ", "Server")}</h2>${m ? `<div class="nums"><div><b>${n(m.load)}</b><small>${t("tải CPU", "CPU load")}</small></div><div><b>${n(m.memory)}</b><small>${t("RAM đang dùng", "memory used")}</small></div><div><b>${n(m.disk)}</b><small>${t("ổ đĩa đang dùng", "disk used")}</small></div><div><b>${D.online ? t("Bật", "On") : t("Tắt", "Off")}</b><small>${t("đo", "measured")} ${ago(m.at)}</small></div></div>` : `<p class="empty">${t("Chưa có số đo.", "No measurements yet.")}</p>`}</section>
  ${D.ci.length ? `<section><h2>${t("Kiểm tra code", "Code checks")}</h2><div class="scroll"><table><thead><tr><th>Repo</th><th>${t("Nhánh chính", "Main branch")}</th><th>Commit</th><th>${t("Lúc", "When")}</th></tr></thead><tbody>${D.ci.map((c) => `<tr><td><a href="https://github.com/${esc(D.org)}/${esc(c.repo)}">${esc(c.repo)}</a></td><td><span class="mark ${c.ok ? "ok" : "bad"}">${c.ok ? t("đạt", "passed") : t("lỗi", "failed")}</span></td><td><code>${esc(c.sha.slice(0, 7))}</code></td><td>${ago(c.at)}</td></tr>`).join("")}</tbody></table></div></section>` : ""}</main>`;
}
function gate(code) {
  $("#app").innerHTML = `<div class="gate"><img src="/icon.svg" alt="" width="52" height="52"><h1>Noosforge Portal</h1><p class="lede">${t("Nơi thành viên mở các hệ thống của nhóm và đưa dự án lên chạy thử.", "Where members open the team's systems and put their projects online.")}</p>${LOGIN()[code] ? `<p class="notice">${esc(LOGIN()[code])}</p>` : ""}<a class="btn dark" href="/api/login">${t("Đăng nhập bằng GitHub", "Sign in with GitHub")}</a><button type="button" class="btn" data-act="lang">${lang === "vi" ? "English" : "Tiếng Việt"}</button></div>`;
}
const paint = () => { document.documentElement.lang = lang; if (!D) return gate(new URLSearchParams(location.search).get("error")); const s = view(); if (s !== last) { last = s; $("#app").innerHTML = s; } };
async function load() { try { D = await api("state"); } catch (e) { if (e.code === "signed_out") { D = null; last = ""; } else return D ? toast(e.message) : gate(); } paint(); }
const EXAMPLE = `[app]
kind = "node"            # node, python, static
install = ["npm ci"]     # ${"có mạng / with network"}
build = ["npm run build"] # ${"không mạng / no network"}
start = "node server.js"  # PORT = 8080, BASE_PATH = /ten-app`;
const ACT = {
  lang() { lang = lang === "vi" ? "en" : "vi"; localStorage.lang = lang; last = ""; paint(); },
  async logout() { await api("logout", {}); location.href = "/"; },
  new() {
    dlg.className = ""; dlg.innerHTML = `<form id="new"><h2>${t("Deploy dự án", "Deploy a project")}</h2><label>${t("Repo trong Noosforge", "Repository in Noosforge")}<input name="repo" required maxlength="80" placeholder="my-project" autocomplete="off"></label><label>${t("Tên app (chữ thường, số, dấu gạch)", "App name (lower case, digits, dashes)")}<input name="name" required pattern="[a-z][a-z0-9\\-]{1,30}" placeholder="my-app" autocomplete="off"></label><p>${t("Repo cần file <code>nooshome.toml</code> ở nhánh chính:", "The repository needs a <code>nooshome.toml</code> on its main branch:")}</p><pre>${esc(EXAMPLE)}</pre><small>${t("Lần đầu, chủ máy phải duyệt. Sau đó mỗi lần nhánh chính đổi, app tự cập nhật.", "The owner of the machine approves the first time. After that, the app updates whenever the main branch changes.")}</small><div class="acts"><button class="btn dark">${t("Gửi yêu cầu", "Send request")}</button>${btn("close", t("Đóng", "Close"))}</div></form>`; dlg.showModal();
    $("#new").onsubmit = run(async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); await api("ask", { verb: "deploy", name: f.name.trim(), repo: f.repo.trim() }); dlg.close(); toast(t("Đã gửi yêu cầu", "Request sent")); await load(); });
  },
  close() { dlg.close(); },
  async deploy(n) { await api("ask", { verb: "deploy", name: n, repo: D.apps.find((a) => a.name === n).repo }); toast(t("Đã gửi yêu cầu", "Request sent")); await load(); },
  async start(n) { await api("ask", { verb: "start", name: n }); await load(); },
  async stop(n) { await api("ask", { verb: "stop", name: n }); await load(); },
  async logs(n) { const r = await fetch("/api/logs/" + n), s = r.ok ? await r.text() : ERR()[(await r.json()).error]; dlg.className = "big"; dlg.innerHTML = `<div class="row"><h2>Log: ${esc(n)}</h2>${btn("close", t("Đóng", "Close"))}</div><br><pre>${esc(s || "–")}</pre>`; dlg.showModal(); },
};
const run = (f) => async (...a) => { try { await f(...a); } catch (e) { toast(e.message); } };
document.addEventListener("click", run(async (e) => { const b = e.target.closest("[data-act]"); if (!b) return; b.disabled = true; try { await ACT[b.dataset.act](b.dataset.name); } finally { b.disabled = false; } }));
setInterval(() => { if (D && !document.hidden && !dlg.open) load(); }, 10_000);
load();
