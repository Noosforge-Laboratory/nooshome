// End-to-end check of both Workers in wrangler's local runtime, with a stand-in for the machine. Run: ./test.sh
import assert from "node:assert/strict";
const P = "http://localhost:8911", A = "http://localhost:8912", KEY = process.env.LINK_KEY, sleep = (n) => new Promise((r) => setTimeout(r, n));
const get = (u, o = {}) => fetch(u, { redirect: "manual", ...o }), cookie = (r) => r.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");
const login = async (uid, name, admin = "") => { const c = cookie(await get(`${P}/api/dev?uid=${uid}&login=${name}${admin && "&admin"}`)); const s = await (await get(`${P}/api/state`, { headers: { Cookie: c } })).json(); return { c, csrf: s.csrf, s }; };
const ask = (u, b, h = {}) => get(`${P}/api/ask`, { method: "POST", headers: { Cookie: u.c, Origin: P, "X-CSRF": u.csrf, "Content-Type": "application/json", ...h }, body: JSON.stringify(b) });
const T = []; const test = (n, f) => T.push([n, f]);
const seen = [], reqs = []; let ws, members = [1, 2, 9];
const apps = [{ name: "demo", repo: "demo-repo", by: "ann", uid: 1, status: "running", sha: "a".repeat(40), error: "", public: false, live: true, at: Date.now() }, { name: "open", repo: "open-repo", by: "ann", uid: 1, status: "running", sha: "b".repeat(40), error: "", public: true, live: true, at: Date.now() }];
const push = () => ws.send(JSON.stringify({ t: "state", members, state: { machine: { load: 10, memory: 50, disk: 80, at: Date.now() }, limits: { running: 2, memory_mb: 512 }, apps, ci: [] } }));
const connect = async () => {
  ws = new WebSocket("ws://localhost:8911/link", { headers: { Authorization: `Bearer ${KEY}` } }); await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
  ws.onmessage = ({ data }) => {
    if (data === "pong") return seen.push("pong"); const m = JSON.parse(data), send = (o) => ws.send(JSON.stringify({ t: "res", id: m.id, ...o })), b = (s) => Buffer.from(s).toString("base64");
    if (m.t === "ask") { seen.push(m); ws.send(JSON.stringify({ t: "ask", id: m.id, state: "accepted", note: "vi\x1fen" })); }
    if (m.t === "logs") send({ status: 200, headers: [], body: b("log of " + m.name), more: false });
    if (m.t === "req") {
      reqs.push(m);
      if (m.path === "/dead") return send({ error: true });
      if (m.path === "/big") { for (let i = 0; i < 12; i++) send({ status: 200, headers: i ? undefined : [["Content-Type", "application/octet-stream"]], body: Buffer.alloc(256 * 1024, i).toString("base64"), more: i < 11 }); return; }
      if (m.path === "/go") return send({ status: 302, headers: [["Location", "/next"], ["Set-Cookie", "a=1; Path=/"], ["Set-Cookie", "b=2; Domain=workers.dev"], ["Set-Cookie", "__Host-noos_apps=x"], ["Service-Worker-Allowed", "/"]], body: "", more: false });
      send({ status: 200, headers: [["Content-Type", "text/plain"]], body: b(`${m.method} ${m.path} ${Buffer.from(m.body ?? "", "base64")}`), more: false });
    }
  }; push(); await sleep(150);
};
const enter = async (u, path) => { const r = await get(`${P}/go?to=${encodeURIComponent(path)}`, { headers: { Cookie: u.c } }), loc = r.headers.get("location"), q = await get(loc); return { loc, c: cookie(q), to: q.headers.get("location") }; };

test("signed out: nothing is shown", async () => { assert.equal((await get(`${P}/api/state`)).status, 401); assert.equal((await get(`${P}/`)).status, 200); });
test("machine line needs the key", async () => { assert.equal((await get(`${P}/link`)).status, 403); assert.equal((await get(`${P}/link`, { headers: { Authorization: "Bearer " + "x".repeat(64) } })).status, 403); });
test("offline: requests are refused", async () => { const u = await login(1, "ann"); assert.equal(u.s.online, false); assert.equal((await ask(u, { verb: "deploy", name: "demo", repo: "demo-repo" })).status, 503); });
test("line up, state shown, ping", async () => { await connect(); const u = await login(1, "ann"); assert.equal(u.s.online, true); assert.equal(u.s.apps.length, 2); ws.send("ping"); await sleep(100); assert.ok(seen.includes("pong")); });
test("asks: csrf, origin, names, owner", async () => {
  const ann = await login(1, "ann"), bob = await login(2, "bob"), root = await login(9, "root", "1"), d = { verb: "deploy", name: "new-app", repo: "some.repo" };
  assert.equal((await ask(ann, d, { "X-CSRF": "no" })).status, 403); assert.equal((await ask(ann, d, { Origin: A })).status, 403);
  for (const x of [{ name: "../x" }, { name: "A" }, { repo: "a/b" }, { repo: "-x" }, { verb: "remove" }, { verb: "approve" }]) assert.equal((await ask(ann, { ...d, ...x })).status, 400, JSON.stringify(x));
  assert.equal((await ask(bob, { verb: "stop", name: "demo" })).status, 403); assert.equal((await ask(ann, { verb: "deploy", name: "demo", repo: "other" })).status, 409); assert.equal((await ask(ann, { verb: "stop", name: "nothere" })).status, 404);
  assert.equal((await ask(root, { verb: "stop", name: "demo" })).status, 201); assert.equal((await ask(ann, d)).status, 201); await sleep(150);
  const m = seen.filter((x) => x.t === "ask").at(-1); assert.deepEqual([m.verb, m.name, m.repo, m.uid, m.login, m.admin], ["deploy", "new-app", "some.repo", 1, "ann", false]);
  assert.equal((await login(1, "ann")).s.asks[0].state, "accepted");
});
test("logs: only the app's people", async () => { const ann = await login(1, "ann"), bob = await login(2, "bob"); assert.equal(await (await get(`${P}/api/logs/demo`, { headers: { Cookie: ann.c } })).text(), "log of demo"); assert.equal((await get(`${P}/api/logs/demo`, { headers: { Cookie: bob.c } })).status, 403); });
test("apps: members only, through a one-time ticket", async () => {
  const r = await get(`${A}/demo/x?y=1`); assert.equal(r.status, 302); assert.equal(r.headers.get("location"), `${P}/go?to=${encodeURIComponent("/demo/x?y=1")}`);
  assert.match((await get(r.headers.get("location"))).headers.get("location"), /^\/api\/login\?to=/);
  const bob = await login(2, "bob"), e = await enter(bob, "/demo/x?y=1"); assert.equal(e.to, `${A}/demo/x?y=1`); assert.equal((await get(e.loc)).status, 403, "a ticket works once");
  const q = await get(e.to, { headers: { Cookie: e.c + "; own=1", "X-Noos-User": "root", "CF-Connecting-IP": "1.2.3.4" } }); assert.equal(await q.text(), "GET /x?y=1 "); assert.match(q.headers.get("cache-control"), /no-store/);
  const h = reqs.at(-1).headers; assert.deepEqual(h.filter(([k]) => k === "x-noos-user"), [["x-noos-user", "bob"]]); assert.deepEqual(h.filter(([k]) => k === "cookie"), [["cookie", "own=1"]]); assert.ok(!h.some(([k]) => k.startsWith("cf-")));
  assert.equal((await get(`${P}/api/state`, { headers: { Cookie: e.c.replace("noos_apps", "noos_portal") } })).status, 401, "an app session is not a portal session");
});
test("apps: public, uploads, redirects, cookies, big, dead", async () => {
  assert.equal(await (await get(`${A}/open/`)).text(), "GET / "); assert.equal((await get(`${A}/open`)).headers.get("location"), `${A}/open/`);
  const up = "z".repeat(900_000), r = await get(`${A}/open/up`, { method: "POST", body: up }); assert.equal((await r.text()).length, up.length + 9); assert.equal((await get(`${A}/open/up`, { method: "POST", body: "z".repeat(5_000_000) })).status, 413);
  const g = await get(`${A}/open/go`); assert.equal(g.headers.get("location"), "/open/next"); assert.deepEqual(g.headers.getSetCookie(), ["a=1; Path=/"]); assert.equal(g.headers.get("service-worker-allowed"), null);
  assert.equal((await (await get(`${A}/open/big`)).arrayBuffer()).byteLength, 3 << 20); assert.equal((await get(`${A}/open/dead`)).status, 503); assert.equal((await get(`${A}/nothere/`)).status, 302);
});
test("no open redirects", async () => { const u = await login(1, "ann"); for (const x of ["//evil.example", "https://evil.example", "/\\evil.example", "/demo/a b", ""]) assert.equal((await get(`${P}/go?to=${encodeURIComponent(x)}`, { headers: { Cookie: u.c } })).headers.get("location"), "/", x); });
test("the hub cannot be reached by a made-up host", async () => assert.notEqual((await get(`${P}/_in?k=x&to=/demo/`)).status, 302));
test("leaving the organisation signs out", async () => { const bob = await login(2, "bob"), e = await enter(bob, "/demo/"); members = [1, 9]; push(); await sleep(150); assert.equal((await get(`${P}/api/state`, { headers: { Cookie: bob.c } })).status, 401); assert.equal((await get(`${A}/demo/`, { headers: { Cookie: e.c } })).status, 302); assert.equal((await get(`${P}/api/state`, { headers: { Cookie: (await login(1, "ann")).c } })).status, 200); });
test("a second line replaces the first; closing it shows offline", async () => { const old = ws; let closed; old.onclose = (e) => (closed = e.code); await connect(); await sleep(200); assert.equal(closed, 4000); assert.equal(await (await get(`${A}/open/`)).text(), "GET / "); ws.close(); await sleep(300); assert.equal((await login(1, "ann")).s.online, false); assert.equal((await get(`${A}/open/`)).status, 503); });

let bad = 0; for (const [n, f] of T) try { await f(); console.log("ok  ", n); } catch (e) { bad++; console.log("FAIL", n, "\n    ", e.message.split("\n").slice(0, 6).join("\n     ")); }
console.log(`${T.length - bad}/${T.length} passed`); process.exit(bad ? 1 : 0);
