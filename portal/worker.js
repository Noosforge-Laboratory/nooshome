// The Noosforge member portal. One Durable Object keeps sessions, requests and the line to the machine that runs the apps.
// The machine calls out to /link; nothing connects to it. It decides by itself which repositories it runs.
import { DurableObject } from "cloudflare:workers";

const DAY = 864e5, MAX_IN = 4 << 20, MAX_OUT = 20 << 20, WAIT = 30_000;
const NAME = /^[a-z][a-z0-9-]{1,30}$/, REPO = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,79}$/;
const VERBS = ["deploy", "start", "stop"];

const b64u = (b) => btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const token = () => b64u(crypto.getRandomValues(new Uint8Array(32)));
const sha = async (s) => b64u(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s))));
const enc = (b) => { let s = ""; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return btoa(s); };
const dec = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const cookies = (req) => Object.fromEntries((req.headers.get("Cookie") ?? "").split(/;\s*/).filter(Boolean).map((c) => { const i = c.indexOf("="); return [c.slice(0, i), c.slice(i + 1)]; }));
const json = (d, status = 200, h = {}) => new Response(JSON.stringify(d), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", ...h } });
const go = (to, cookie) => { const h = new Headers({ Location: to, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" }); for (const c of [cookie].flat()) if (c) h.append("Set-Cookie", c); return new Response(null, { status: 302, headers: h }); };
const page = (status, vi, en) => new Response(`<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Noosforge Apps</title><style>body{font:16px/1.5 system-ui;max-width:34rem;margin:18vh auto;padding:0 1.2rem;background:#F1EEE7;color:#232323}small{color:#5b5a56}</style><h1>${vi}</h1><small>${en}</small>`, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
/** Where to continue after signing in: always a path of an app, never another site. */
const appPath = (s) => (/^\/[a-z][a-z0-9-]{1,30}(\/[^\s\\]*)?$/.test(s ?? "") ? s : null);

export default {
  fetch(req, env) {
    const u = new URL(req.url);
    if (!u.pathname.startsWith("/api/") && u.pathname !== "/go" && u.pathname !== "/link") return new Response("Not found", { status: 404 });
    return env.HUB.get(env.HUB.idFromName("main")).fetch(new Request(`https://portal.hub${u.pathname}${u.search}`, req));
  },
};

export class Hub extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql; this.wait = new Map(); this.local = env.PORTAL_URL.startsWith("http://localhost");
    this.sql.exec(`CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY, kind TEXT NOT NULL, uid INTEGER NOT NULL, login TEXT NOT NULL, avatar TEXT NOT NULL, admin INTEGER NOT NULL, csrf TEXT NOT NULL, ends INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS asks (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, verb TEXT NOT NULL, name TEXT NOT NULL, repo TEXT NOT NULL, uid INTEGER NOT NULL, login TEXT NOT NULL, admin INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'sent', note TEXT NOT NULL DEFAULT '');
      CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);`);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }
  one(q, ...a) { return this.sql.exec(q, ...a).toArray()[0]; }
  get line() { return this.ctx.getWebSockets("machine").at(-1); }
  get state() { return JSON.parse(this.one("SELECT v FROM kv WHERE k='state'")?.v ?? "null"); }
  cookie(name, value, age) { return `${this.local ? "" : "__Host-"}${name}=${value}; Path=/; Max-Age=${age}; HttpOnly; SameSite=Lax${this.local ? "" : "; Secure"}`; }
  async session(req, kind) {
    const t = cookies(req)[(this.local ? "" : "__Host-") + (kind === "portal" ? "noos_portal" : "noos_apps")];
    return t && this.one("SELECT * FROM sessions WHERE hash=? AND kind=? AND ends>?", await sha(t), kind, Date.now());
  }
  async start(kind, u, days) {
    const t = token(); this.sql.exec("DELETE FROM sessions WHERE ends<?", Date.now());
    this.sql.exec("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?)", await sha(t), kind, u.uid, u.login, u.avatar, +u.admin, token(), Date.now() + days * DAY);
    return kind === "ticket" ? t : this.cookie(kind === "portal" ? "noos_portal" : "noos_apps", t, days * 86400);
  }

  async fetch(req) {
    const u = new URL(req.url);
    try { return u.hostname === "apps.hub" ? await this.app(req, u) : await this.portal(req, u); }
    catch (e) { if (e instanceof SyntaxError) return json({ error: "invalid" }, 400); console.error(e); return json({ error: "server" }, 500); }
  }

  // ---------- portal
  async portal(req, u) {
    const p = u.pathname;
    if (p === "/link") return this.link(req);
    if (p === "/api/login") return this.login(u);
    if (p === "/api/callback") return this.callback(req, u);
    if (p === "/api/dev" && this.local && this.env.DEV_LOGIN === "true") return go("/", await this.start("portal", { uid: +(u.searchParams.get("uid") ?? 1), login: u.searchParams.get("login") ?? "dev", avatar: "", admin: u.searchParams.has("admin") }, 7));
    const me = await this.session(req, "portal");
    if (p === "/go") {
      const to = appPath(u.searchParams.get("to")); if (!to) return go("/");
      if (!me) return go(`/api/login?to=${encodeURIComponent(to)}`);
      return go(`${this.env.APPS_URL}/_in?k=${await this.start("ticket", me, 1 / 1440)}&to=${encodeURIComponent(to)}`);
    }
    if (!me) return json({ error: "signed_out" }, 401);
    if (!["GET", "HEAD"].includes(req.method) && (req.headers.get("Origin") !== this.env.PORTAL_URL || req.headers.get("X-CSRF") !== me.csrf)) return json({ error: "csrf" }, 403);
    if (p === "/api/state" && req.method === "GET") return json(this.view(me));
    if (p === "/api/logout" && req.method === "POST") { this.sql.exec("DELETE FROM sessions WHERE uid=?", me.uid); return json({ ok: true }, 200, { "Set-Cookie": this.cookie("noos_portal", "", 0) }); }
    if (p === "/api/ask" && req.method === "POST") return this.ask(me, await req.json());
    const g = /^\/api\/logs\/([a-z][a-z0-9-]{1,30})$/.exec(p);
    if (g && req.method === "GET") {
      if (!this.mayRun(me, g[1])) return json({ error: "not_yours" }, 403);
      const r = await this.call({ t: "logs", name: g[1] }); return r ? new Response(r.body, { headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } }) : json({ error: "offline" }, 503);
    }
    return json({ error: "not_found" }, 404);
  }
  mayRun(me, name) { const a = this.state?.apps?.find((x) => x.name === name); return !!a && (!!me.admin || a.uid === me.uid); }
  view(me) {
    const s = this.state;
    return { me: { login: me.login, avatar: me.avatar, admin: !!me.admin, uid: me.uid }, csrf: me.csrf, apps_url: this.env.APPS_URL, org: this.env.GITHUB_ORG, online: !!this.line, machine: s?.machine ?? null, ci: s?.ci ?? [], apps: (s?.apps ?? []).map((a) => ({ ...a, mine: !!me.admin || a.uid === me.uid })), limits: s?.limits ?? null,
      asks: this.sql.exec("SELECT id, at, verb, name, repo, login, state, note FROM asks ORDER BY id DESC LIMIT 12").toArray() };
  }
  ask(me, b) {
    const verb = String(b.verb), name = String(b.name ?? ""), repo = String(b.repo ?? ""), a = this.state?.apps?.find((x) => x.name === name);
    if (!VERBS.includes(verb) || !NAME.test(name) || (verb === "deploy" && !REPO.test(repo))) return json({ error: "invalid" }, 400);
    if (a ? !this.mayRun(me, name) : verb !== "deploy") return json({ error: a ? "not_yours" : "unknown" }, a ? 403 : 404);
    if (a && verb === "deploy" && a.repo !== repo) return json({ error: "taken" }, 409);
    if (this.one("SELECT count(*) n FROM asks WHERE uid=? AND at>?", me.uid, Date.now() - 600_000).n >= 15) return json({ error: "slow_down" }, 429);
    const line = this.line; if (!line) return json({ error: "offline" }, 503);
    const { id } = this.one("INSERT INTO asks (at, verb, name, repo, uid, login, admin) VALUES (?,?,?,?,?,?,?) RETURNING id", Date.now(), verb, name, repo, me.uid, me.login, me.admin);
    this.sql.exec("DELETE FROM asks WHERE id<=?", id - 500);
    line.send(JSON.stringify({ t: "ask", id, verb, name, repo, uid: me.uid, login: me.login, admin: !!me.admin }));
    return json({ id }, 201);
  }

  // ---------- GitHub sign-in: members of the organisation only. The GitHub token is used once and never stored.
  async login(u) {
    if (!this.env.GITHUB_CLIENT_ID || !this.env.GITHUB_CLIENT_SECRET) return go("/?error=not_configured");
    const state = token(), verifier = token(), to = appPath(u.searchParams.get("to")) ?? "";
    const q = new URLSearchParams({ client_id: this.env.GITHUB_CLIENT_ID, redirect_uri: `${this.env.PORTAL_URL}/api/callback`, scope: "read:org", state, code_challenge: await sha(verifier), code_challenge_method: "S256", allow_signup: "false" });
    return go(`https://github.com/login/oauth/authorize?${q}`, this.cookie("noos_oauth", `${state}.${verifier}.${encodeURIComponent(to)}`, 600));
  }
  async callback(req, u) {
    const [state, verifier, to] = (cookies(req)[(this.local ? "" : "__Host-") + "noos_oauth"] ?? "").split("."), code = u.searchParams.get("code"), clear = this.cookie("noos_oauth", "", 0);
    if (!state || !verifier || !code || u.searchParams.get("state") !== state) return go("/?error=expired", clear);
    const r = await fetch("https://github.com/login/oauth/access_token", { method: "POST", headers: { Accept: "application/json", "Content-Type": "application/json" }, body: JSON.stringify({ client_id: this.env.GITHUB_CLIENT_ID, client_secret: this.env.GITHUB_CLIENT_SECRET, code, code_verifier: verifier }) });
    const key = r.ok ? (await r.json()).access_token : null; if (!key) return go("/?error=github", clear);
    const gh = (path) => fetch(`https://api.github.com${path}`, { headers: { Authorization: `Bearer ${key}`, Accept: "application/vnd.github+json", "User-Agent": "noosforge-portal" } });
    const [ur, mr] = await Promise.all([gh("/user"), gh(`/user/memberships/orgs/${encodeURIComponent(this.env.GITHUB_ORG)}`)]);
    if (!ur.ok) return go("/?error=github", clear);
    const g = await ur.json(), m = mr.ok ? await mr.json() : null;
    if (m?.state !== "active") { this.sql.exec("DELETE FROM sessions WHERE uid=?", g.id); return go("/?error=not_member", clear); }
    const next = appPath(decodeURIComponent(to ?? "")), c = await this.start("portal", { uid: g.id, login: g.login, avatar: g.avatar_url, admin: m.role === "admin" }, 7);
    return go(next ? `/go?to=${encodeURIComponent(next)}` : "/", [clear, c]);
  }

  // ---------- the machine's own line
  async link(req) {
    const key = (req.headers.get("Authorization") ?? "").replace(/^Bearer /, "");
    if (!this.env.LINK_KEY || this.env.LINK_KEY.length < 32 || (await sha(key)) !== (await sha(this.env.LINK_KEY))) return json({ error: "key" }, 403);
    if (req.headers.get("Upgrade") !== "websocket") return json({ error: "websocket" }, 426);
    for (const w of this.ctx.getWebSockets("machine")) w.close(4000, "replaced");
    const [client, server] = Object.values(new WebSocketPair()); this.ctx.acceptWebSocket(server, ["machine"]);
    for (const a of this.sql.exec("SELECT * FROM asks WHERE state='sent' AND at>? ORDER BY id", Date.now() - DAY)) server.send(JSON.stringify({ t: "ask", id: a.id, verb: a.verb, name: a.name, repo: a.repo, uid: a.uid, login: a.login, admin: !!a.admin }));
    return new Response(null, { status: 101, webSocket: client });
  }
  webSocketMessage(ws, text) {
    const m = JSON.parse(text);
    if (m.t === "state") {
      this.sql.exec("INSERT INTO kv VALUES ('state',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", JSON.stringify(m.state));
      // People who left the organisation are signed out. An empty list means it could not be read.
      if (m.members?.length) this.sql.exec("DELETE FROM sessions WHERE uid NOT IN (SELECT value FROM json_each(?))", JSON.stringify(m.members));
    } else if (m.t === "ask") this.sql.exec("UPDATE asks SET state=?, note=? WHERE id=?", String(m.state).slice(0, 20), String(m.note ?? "").slice(0, 300), m.id);
    else if (m.t === "res") this.wait.get(m.id)?.(m);
  }
  webSocketClose(ws) { try { ws.close(); } catch {} for (const f of [...this.wait.values()]) f({ error: true }); }
  webSocketError() {}

  /** Asks the machine and collects its answer, which comes in parts. null: offline, too slow or too big. */
  call(msg) {
    const line = this.line; if (!line || this.wait.size >= 64) return null;
    const id = token().slice(0, 16), parts = []; let size = 0, first = null;
    return new Promise((done) => {
      const end = (v) => { clearTimeout(timer); this.wait.delete(id); done(v); }, timer = setTimeout(() => end(null), WAIT);
      this.wait.set(id, (m) => {
        if (m.error) return end(null);
        first ??= m; if (m.body) { const b = dec(m.body); size += b.length; if (size > MAX_OUT) return end(null); parts.push(b); }
        if (!m.more) end({ status: first.status, headers: first.headers ?? [], body: new Blob(parts) });
      });
      try { line.send(JSON.stringify({ ...msg, id })); } catch { end(null); }
    });
  }

  // ---------- apps
  async app(req, u) {
    if (u.pathname === "/_in") {
      const to = appPath(u.searchParams.get("to")), k = u.searchParams.get("k") ?? "", t = this.one("DELETE FROM sessions WHERE hash=? AND kind='ticket' AND ends>? RETURNING *", await sha(k), Date.now());
      return t && to ? go(this.env.APPS_URL + to, await this.start("apps", t, 1)) : page(403, "Link vào app đã hết hạn.", "This sign-in link has expired. Open the app from the portal again.");
    }
    const g = /^\/([a-z][a-z0-9-]{1,30})(\/.*)?$/.exec(u.pathname);
    if (!g) return u.pathname === "/" ? go(this.env.PORTAL_URL) : page(404, "Không có app này.", "There is no such app.");
    const a = this.state?.apps?.find((x) => x.name === g[1]), me = await this.session(req, "apps");
    if (!me && !a?.public) return req.method === "GET" ? go(`${this.env.PORTAL_URL}/go?to=${encodeURIComponent(u.pathname + u.search)}`) : page(401, "Hãy đăng nhập qua portal.", "Sign in through the portal.");
    if (!a) return page(404, "Không có app này.", "There is no such app.");
    if (!g[2]) return go(`${this.env.APPS_URL}/${g[1]}/${u.search}`);
    if (req.headers.get("Upgrade")) return page(501, "App chưa hỗ trợ WebSocket.", "Apps cannot use WebSocket yet.");
    if (+(req.headers.get("Content-Length") ?? 0) > MAX_IN) return page(413, "Dữ liệu gửi lên quá lớn.", "The upload is too large.");
    const body = req.body ? new Uint8Array(await req.arrayBuffer()) : null; if (body?.length > MAX_IN) return page(413, "Dữ liệu gửi lên quá lớn.", "The upload is too large.");
    const headers = [];
    for (const [k, v] of req.headers) {
      if (/^(cf-|x-forwarded-|x-real-ip|x-noos-|host$|connection$|accept-encoding$|content-length$|transfer-encoding$)/.test(k)) continue;
      if (k === "cookie") { const c = v.split(/;\s*/).filter((x) => !/^(__Host-)?noos_/.test(x)).join("; "); if (c) headers.push([k, c]); } else headers.push([k, v]);
    }
    if (me) headers.push(["x-noos-user", me.login]);
    if (body && !this.line) return page(503, "Máy chạy app đang tắt.", "The machine that runs the apps is off.");
    const r = await this.call({ t: "req", app: g[1], method: req.method, path: g[2] + u.search, headers, body: body ? enc(body) : "" });
    if (!r) return page(503, "App chưa trả lời.", "The app does not answer. The machine may be off.");
    const out = new Headers();
    for (const [k, v] of r.headers) {
      const n = k.toLowerCase();
      if (/^(connection|keep-alive|transfer-encoding|content-length|service-worker-allowed|strict-transport-security|clear-site-data|alt-svc)$/.test(n)) continue;
      if (n === "set-cookie" && (/^\s*(__Host-)?noos_/i.test(v) || /;\s*domain\s*=/i.test(v))) continue;
      try { out.append(k, n === "location" && /^\/(?!\/)/.test(v) && !v.startsWith(`/${g[1]}/`) ? `/${g[1]}${v}` : v); } catch {}
    }
    if (!a.public) out.set("Cache-Control", "private, no-store");
    out.set("X-Content-Type-Options", "nosniff");
    const empty = [101, 204, 205, 304].includes(r.status) || req.method === "HEAD";
    return new Response(empty ? null : r.body, { status: r.status >= 200 && r.status < 600 ? r.status : 502, headers: out });
  }
}
