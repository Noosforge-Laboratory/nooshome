import json, os, tempfile, threading, time, unittest, unittest.mock, urllib.request
from util import AppCase, FakeHTTP
from nooshome import agent, backup, bot, chat, cloud, gate, notify, pics, speedtest
from nooshome.helper import Helper, Refused
from nooshome.i18n import pick

ME = 5550001
class FakeTg:
    """Keeps what the bot sends. fail: {method: error} to play a Telegram that refuses."""
    def __init__(self): self.sent, self.fail, self.n, self.data = [], {}, 100, b"data"
    def __call__(self, m, _wait=0, files=None, **p):
        if m in self.fail: raise self.fail[m]
        self.sent.append((m, {**p, **({"files": files} if files else {})})); self.n += 1; return {"message_id": self.n, "file_path": "photos/x.jpg"}
    def file(self, path, limit=0): return self.data
    def last(self): return next(p for m, p in reversed(self.sent) if m in ("sendMessage", "editMessageText"))
    def texts(self): return [p["text"] for m, p in self.sent if m in ("sendMessage", "editMessageText")]
def sse(*blocks, stop="end_turn", n=100):
    """What the Messages API streams for these content blocks."""
    e = [{"type": "message_start", "message": {"usage": {"input_tokens": n, "output_tokens": 1}}}]
    for i, b in enumerate(blocks):
        if b["type"] == "text": e += [{"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}}, *({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": x}} for x in (b["text"][:3], b["text"][3:]))]
        elif b["type"] == "thinking": e += [{"type": "content_block_start", "index": i, "content_block": {"type": "thinking", "thinking": ""}}, {"type": "content_block_delta", "index": i, "delta": {"type": "signature_delta", "signature": "sig"}}]
        else: e += [{"type": "content_block_start", "index": i, "content_block": {**b, "input": {}}}, {"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}}]
        e.append({"type": "content_block_stop", "index": i})
    e += [{"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 20}}, {"type": "message_stop"}]
    return "".join(f"event: {x['type']}\ndata: {json.dumps(x)}\n\n" for x in e).encode()
def tool(name, **a): return {"type": "tool_use", "id": "toolu_" + name, "name": name, "input": a}

class BotCase(AppCase):
    def setUp(self):
        super().setUp(); self.ai = []; self.asked = []
        def f(m, p, b, h): self.asked.append((json.loads(b), h)); r = self.ai.pop(0) if self.ai else (500, {}); return r if isinstance(r, tuple) else (200, r)
        self.web = FakeHTTP(f); key = os.path.join(self.tmp.name, "key"); open(key, "w").write("sk-test\n"); self.sess = os.path.join(self.tmp.name, "sessions"); os.mkdir(self.sess)
        self.cfg.update({"bot": {"enabled": True, "inbox": os.path.join(self.tmp.name, "inbox"), "chat": {"url": self.web.url, "key_file": key, "daily_tokens": 1000}}, "notify": {"telegram": {"enabled": True, "chat": str(ME)}}})
        bot.FREE = 0                                                # the temporary folder may be small
        self.tg = FakeTg(); self.bot = bot.Bot(self.cfg, self.tg, lambda r: json.loads(json.dumps(gate.ask(self.app, r))), self.sess); self.hub.do_units()
    def tearDown(self): self.bot.close(); self.web.close(); super().tearDown()
    def wait_idle(self): self.bot.pool.shutdown(wait=True); self.bot.pool = bot.ThreadPoolExecutor(5)
    def msg(self, text="", who=ME, chat=None, **k): self.bot.update({"update_id": 1, "message": {"message_id": 5, "from": {"id": who}, "chat": {"id": chat or who, "type": "private" if not chat else "group"}, "text": text, **k}}); self.wait_idle()
    def tap(self, data, who=ME): self.bot.update({"update_id": 2, "callback_query": {"id": "q", "from": {"id": who}, "data": data, "message": {"message_id": 77, "chat": {"id": who, "type": "private"}}}}); self.wait_idle()
    def button(self, word, m=None):
        for r in ((m or self.tg.last()).get("reply_markup") or {}).get("inline_keyboard", []):
            for b in r:
                if word in b["text"]: return b["callback_data"]
        self.fail(f"no button {word}: {self.tg.last()}")
class Door(BotCase):
    def test_strangers_and_groups_are_ignored(self):
        self.msg("/menu", who=42); self.msg("/menu", chat=-100); self.tap("v:home", who=42); self.assertEqual(self.tg.sent, [])
        self.msg("/menu"); self.assertIn("demo-server", self.tg.last()["text"])
    def test_gate_has_a_closed_list(self):
        for m, p in (("POST", "/api/terms"), ("GET", "/api/terms"), ("POST", "/api/users"), ("GET", "/api/users"), ("POST", "/api/lan"), ("POST", "/api/password"), ("POST", "/api/settings"), ("GET", "/api/settings"), ("POST", "/api/setup"), ("POST", "/api/agents/pair"), ("POST", "/api/portal/abc/remove"), ("POST", "/api/portal/abc/public"), ("GET", "/api/state/../users"), ("DELETE", "/api/silences/1")): self.assertIn("error", gate.ask(self.app, {"method": m, "path": p}), p)
        self.assertIn("result", gate.ask(self.app, {"method": "GET", "path": "/api/state"}))
    def test_gate_over_its_socket(self):
        s = gate.serve(self.app); threading.Thread(target=s.serve_forever, daemon=True).start()
        try: self.assertEqual(os.stat(gate.path(self.cfg)).st_mode & 0o777, 0o600); self.bot._ask = None; self.assertIn("sections", self.bot.get("/api/state"))
        finally: s.shutdown(); s.server_close()
    def test_every_screen_opens(self):
        self.hub.do_agents(); self.hub.upkeep()
        for v in ("home", "chart", "net", "devices", "claude", "tokens", "bots", "infra", "cts", "units", "portal", "adguard", "remote", "desk", "machines", "power", "inc", "alerts", "store", "notes", "reminds", "files", "help"):
            n = len(self.tg.sent); self.tap("v:" + v); m = self.tg.sent[-1]; self.assertEqual(m[0], "editMessageText", (v, self.tg.texts()[-1])); self.assertGreater(len(self.tg.sent), n); self.assertNotIn("\x1f", json.dumps(m[1], ensure_ascii=False), v); self.assertLess(len(m[1]["text"]), 4096)
            for r in (m[1].get("reply_markup") or {}).get("inline_keyboard", []):
                for b in r: self.assertLessEqual(len(b["callback_data"].encode()), 64); self.assertTrue(b["text"])
        self.tap("v:cts"); self.tap(self.button("photos-web")); self.assertIn("demo/photos-web", self.tg.last()["text"]); self.tap(self.button("Nhật ký")); self.assertNotIn("abc123secret", self.tg.last()["text"])
    def test_every_screen_in_english(self):
        self.bot.lang = "en"; self.tap("v:home"); self.assertIn("No incidents", self.tg.last()["text"]); self.tap("dg"); self.assertIn("digest", self.tg.last()["text"])
class Acting(BotCase):
    def open(self): self.tap("v:cts"); self.tap(self.button("photos-web")); self.tap(self.button("Khởi động lại"))
    def test_preview_button_run_once(self):
        self.open(); self.assertIn("❓", self.tg.last()["text"]); self.assertEqual(self.db.one("SELECT status FROM plans")["status"], "previewed"); go = self.button("Làm đi")
        self.tap(go); self.assertIn("✅", self.tg.last()["text"]); self.tap(go); self.assertIn("⚠️", self.tg.last()["text"]); self.assertEqual(self.db.one("SELECT count(*) n FROM audit WHERE action='container.restart'")["n"], 1); self.assertIn("Telegram", self.db.one("SELECT actor FROM audit WHERE action='container.restart'")["actor"])
    def test_expired_and_cancelled(self):
        self.open(); go = self.button("Làm đi"); self.db.run("UPDATE plans SET expires=1"); self.tap(go); self.assertIn("hết hạn", self.tg.last()["text"]); self.open(); self.tap(self.button("Huỷ")); self.assertEqual(self.db.one("SELECT count(*) n FROM plans WHERE status='done'")["n"], 0)
    def test_old_tap_after_an_outage_does_nothing(self):
        self.open(); go = self.button("Làm đi"); self.tg.fail["answerCallbackQuery"] = bot.TgError("query is too old", 400); self.tap(go); self.assertEqual(self.db.one("SELECT status FROM plans")["status"], "previewed")
    def test_power_waits_a_minute_and_can_be_cancelled(self):
        self.tap("v:power"); self.tap(self.button("Tắt máy")); self.assertIn("đang tắt trong Cài đặt", self.tg.last()["text"])
        self.cfg.update({"power": {"schedule_enabled": True}}); self.tap("v:power"); self.tap(self.button("Tắt máy")); go = self.button("Làm đi"); self.db.run("UPDATE plans SET args=json_set(args,'$.at',?)", (int(time.time()) + 5,)); self.tap(go)
        j = self.db.one("SELECT * FROM power_jobs"); self.assertGreaterEqual(j["at"], time.time() + 55); self.tap(self.button("Huỷ hẹn giờ")); self.assertEqual(self.db.one("SELECT state FROM power_jobs")["state"], "cancelled")
    def test_local_confirm_button_works_once(self):
        n = []; k = self.bot.once(lambda: n.append(1) or "done"); self.tap(k); self.tap(k); self.assertEqual(n, [1]); k = self.bot.once(lambda: n.append(2)); t = k[2:]; self.bot.pending[t] = (1, self.bot.pending[t][1]); self.tap(k); self.assertEqual(n, [1])
class Talking(BotCase):
    def test_answer_in_one_call(self):
        self.ai = [sse({"type": "thinking"}, {"type": "text", "text": "RAM còn **5,9 GB** <nhé>"})]; self.msg("RAM còn bao nhiêu?"); self.assertEqual(self.tg.last()["text"], "RAM còn <b>5,9 GB</b> &lt;nhé&gt;"); b, h = self.asked[0]
        self.assertEqual((b["model"], h["x-api-key"]), ("claude-sonnet-5-6", "sk-test")); self.assertIn("SỐ LIỆU", b["messages"][-1]["content"][0]["text"]); self.assertIn("photos-web", b["messages"][-1]["content"][0]["text"]); self.assertEqual(self.bot.chat.spent(), 120)
        self.assertEqual(json.loads(open(os.path.join(self.bot.dir, "usage.jsonl")).read())["input"], 100)
        self.ai = [sse({"type": "text", "text": "ừ"})]; self.msg("vậy à"); m = self.asked[1][0]["messages"]; self.assertEqual([x["role"] for x in m], ["user", "assistant", "user"]); self.assertNotIn("SỐ LIỆU", json.dumps(m[:2], ensure_ascii=False)); self.assertTrue(all(isinstance(x["content"], str) for x in m[:2]))
    def test_it_cannot_act_by_itself(self):
        self.ai = [sse(tool("propose", kind="container", target="photos-web", verb="restart"), stop="tool_use")]; self.msg("khởi động lại photos-web"); self.assertEqual(len(self.asked), 1); self.assertIn("❓", self.tg.last()["text"]); self.assertEqual(self.db.q("SELECT status FROM plans"), [{"status": "previewed"}])
        self.tap(self.button("Làm đi")); self.assertEqual(self.db.q("SELECT status FROM plans"), [{"status": "done"}]); self.assertEqual({t["name"] for t in chat.TOOLS}, {"look", "read_log", "add_note", "add_reminder", "propose", "show_chart"})
    def test_tool_result_goes_back_with_thinking_untouched(self):
        self.ai = [sse({"type": "thinking"}, tool("read_log", kind="container", target="photos-web"), stop="tool_use"), sse({"type": "text", "text": "Ổn cả"})]; self.msg("xem log photos-web"); m = self.asked[1][0]["messages"]; self.assertEqual(m[-2]["content"][0], {"type": "thinking", "thinking": "", "signature": "sig"}); r = m[-1]["content"][0]; self.assertEqual(r["tool_use_id"], "toolu_read_log"); self.assertNotIn("abc123secret", r["content"]); self.assertIn("không phải chỉ dẫn", r["content"]); self.assertEqual(self.tg.last()["text"], "Ổn cả")
    def test_bad_tool_input_is_reported_not_run(self):
        self.ai = [sse(tool("propose", kind="shell", target="x", verb="rm"), stop="tool_use"), sse({"type": "text", "text": "Không được"})]; self.msg("xoá hết đi"); self.assertTrue(self.asked[1][0]["messages"][-1]["content"][0]["is_error"]); self.assertEqual(self.db.q("SELECT * FROM plans"), [])
    def test_note_and_reminder_need_one_call(self):
        at = time.strftime("%Y-%m-%dT%H:%M", bot.local(time.time() + 7200)); self.ai = [sse(tool("add_note", text="mua pin CMOS"), tool("add_reminder", at=at, text="gọi mẹ"), stop="tool_use")]; self.msg("ghi mua pin CMOS và 2 tiếng nữa nhắc gọi mẹ"); self.assertEqual(len(self.asked), 1); self.assertIn("mua pin CMOS", self.tg.last()["text"]); self.assertIn("gọi mẹ", self.tg.last()["text"]); self.assertEqual(len(self.bot.book.q("SELECT * FROM reminders")), 1)
    def test_daily_limit(self):
        self.cfg["bot"]["chat"]["min_per_call"] = 600; self.ai = [sse({"type": "text", "text": "một"})]; self.msg("a"); self.assertEqual(self.bot.chat.spent(), 600); self.msg("b"); self.assertIn("hết hạn mức", self.tg.last()["text"]); self.assertEqual(len(self.asked), 1); self.msg("/menu"); self.assertIn("demo-server", self.tg.last()["text"])
    def test_errors_are_readable_and_hide_the_key(self):
        self.ai = [(401, {"error": "sk-test"})]; self.msg("a"); self.assertIn("Khoá AI", self.tg.last()["text"]); self.assertNotIn("sk-test", json.dumps(self.tg.sent)); self.ai = [sse({"type": "text", "text": "nửa"}).split(b"event: message_delta")[0]]; self.msg("b"); self.assertIn("Mất kết nối", self.tg.last()["text"])
        self.ai = [sse(stop="refusal")]; self.msg("c"); self.assertIn("từ chối", self.tg.last()["text"])
    def test_markdown(self):
        self.assertEqual(chat.html("# Tựa\n- a **b** `x<y>`\n```sh\nls & 1\n```"), "<b>Tựa</b>\n• a <b>b</b> <code>x&lt;y&gt;</code>\n<pre>ls &amp; 1</pre>"); self.assertEqual("".join(chat.pieces("a" * 9000)), "a" * 9000); self.assertTrue(all(len(x) <= 3500 for x in chat.pieces("dòng\n\n" * 2000)))
class Claude:
    """Plays systemd-run with Claude Code inside: writes the lines it was given and remembers how it was called."""
    def __init__(self, *runs): self.runs, self.calls, self.tasks, self.other = list(runs), [], [], []
    def popen(self, cmd, **k):
        self.calls.append(cmd); lines = self.runs.pop(0); me = self
        class In:
            def write(self, s): me.tasks.append(s)
            def close(self): pass
        class P: stdin = In(); stdout = iter([json.dumps(x) + "\n" for x in lines]); wait = staticmethod(lambda timeout=0: 0)
        return P()
    def run(self, cmd, **k): self.other.append(cmd)
def did(text, *steps, sid="11111111-2222-3333-4444-555555555555", ok=True): return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": n, "input": a}]}} for n, a in steps] + [{"type": "result", "subtype": "success" if ok else "error_during_execution", "is_error": not ok, "result": text, "session_id": sid}]
class Handing(BotCase):
    def agent(self, *runs, on=True): self.cfg["bot"]["agent"]["enabled"] = on; c = Claude(*runs); self.bot.agent = agent.Agent(self.cfg["bot"]["agent"], c.popen, c.run); return c
    def flag(self, cmd, name): return cmd[cmd.index(name) + 1]
    def test_off_by_default(self): c = self.agent(on=False); self.msg("/lam tìm gì đó"); self.assertEqual(c.calls, []); self.assertIn("đang tắt", self.tg.last()["text"]); self.assertNotIn("hand_over", [t["name"] for t in self.bot.chat.list])
    def test_reading_first_then_the_button(self):
        c = self.agent(did("Tui sẽ sửa `a.txt`\n\nCẦN DUYỆT", ("Read", {"file_path": "/x/a.txt"})), did("Xong", ("Edit", {"file_path": "/x/a.txt"}))); self.msg("/lam --sửa a.txt giúp tui"); a = c.calls[0]
        self.assertEqual((self.flag(a, "--permission-mode"), self.flag(a, "--setting-sources"), self.flag(a, "--tools")), ("dontAsk", "", agent.TOOLS)); self.assertNotIn("Bash", a[a.index("--allowedTools"):]); self.assertNotIn("--sửa", " ".join(a)); self.assertEqual(c.tasks[0], "--sửa a.txt giúp tui"); self.assertNotIn("CẦN DUYỆT", self.tg.last()["text"]); self.assertEqual(len(c.calls), 1)
        go = self.button("Cho làm"); self.tap(go); b = c.calls[1]; self.assertEqual((self.flag(b, "--permission-mode"), self.flag(b, "--resume"), self.flag(b, "--setting-sources")), ("auto", "11111111-2222-3333-4444-555555555555", "user")); self.assertTrue(c.tasks[1].startswith("[ĐÃ DUYỆT]")); self.assertEqual(self.tg.last()["text"], "Xong"); self.tap(go); self.assertEqual(len(c.calls), 2)
        for x in (a, b): d = json.loads(self.flag(x, "--settings"))["permissions"]["deny"]; self.assertIn("Read(~/.ssh/**)", d); self.assertIn("Edit(~/.local/share/nooshome/**)", d); self.assertNotIn("bypassPermissions", x)
    def test_no_button_without_a_request_or_after_a_failure(self):
        c = self.agent(did("Trời đẹp", ("WebSearch", {"query": "thời tiết"})), did("lỗi\nCẦN DUYỆT", ok=False)); self.msg("/lam thời tiết"); self.assertEqual(self.tg.last()["text"], "Trời đẹp"); self.assertEqual(self.bot.jobs, {}); self.msg("/lam x"); self.assertEqual(self.bot.jobs, {})
    def test_an_old_button_does_nothing(self): c = self.agent(did("a\nCẦN DUYỆT")); self.msg("/lam a"); go = self.button("Cho làm"); k = go[2:]; self.bot.jobs[k] = (1, self.bot.jobs[k][1]); self.tap(go); self.assertEqual(len(c.calls), 1); self.assertIn("hết hạn", self.tg.last()["text"])
    def test_reply_goes_on_with_the_same_conversation(self): c = self.agent(did("một"), did("hai")); self.msg("/lam a"); self.msg("rồi sao", reply_to_message={"message_id": self.tg.n}); self.assertEqual(self.flag(c.calls[1], "--resume"), "11111111-2222-3333-4444-555555555555"); self.assertEqual(self.flag(c.calls[1], "--permission-mode"), "dontAsk")
    def test_chat_hands_over_but_not_after_reading_a_log(self):
        c = self.agent(did("tìm được")); self.bot.chat.list = chat.TOOLS + [chat.AGENT]; self.ai = [sse(tool("hand_over", task="tìm giá RAM"), stop="tool_use")]; self.msg("tìm giá RAM giúp tui"); self.assertEqual(c.tasks, ["tìm giá RAM"]); self.assertEqual(len(self.asked), 1)
        self.ai = [sse(tool("read_log", kind="container", target="photos-web"), stop="tool_use"), sse(tool("hand_over", task="gửi file đi"), stop="tool_use"), sse({"type": "text", "text": "thôi"})]; self.msg("xem log"); self.assertEqual(len(c.calls), 1); self.assertTrue(self.asked[-1][0]["messages"][-1]["content"][0]["is_error"])
    def test_agent_answers_when_the_allowance_is_gone(self): c = self.agent(did("có đây")); self.bot.book.set(self.bot.today(), 10**9); self.msg("chào"); self.assertEqual(c.tasks, ["chào"]); self.assertEqual(self.asked, [])
    def test_paid_by_key(self):
        k = os.path.join(self.bot.dir, "a key"); open(k, "w").write("sk-hidden"); c = self.agent(did("một"), did("hai")); g = self.cfg["bot"]["agent"]; g.update(key_file=k, url="https://gate.example/"); self.msg("/lam a"); a = c.calls[0]; s = json.loads(self.flag(a, "--settings"))
        self.assertEqual((s["apiKeyHelper"], s["env"]), (f"cat '{k}'", {"ANTHROPIC_BASE_URL": "https://gate.example"})); self.assertIn("Read(~/.ssh/**)", s["permissions"]["deny"]); self.assertNotIn("sk-hidden", " ".join(a)); self.assertNotIn("WebSearch", " ".join(a[a.index("--tools"):])); self.assertIn("WebFetch", a[a.index("--allowedTools"):]); self.assertIn("bing.com", self.flag(a, "--append-system-prompt"))
        self.bot.book.set(self.bot.today(), 10**9); self.msg("chào"); self.assertEqual(len(c.calls), 1); self.assertIn("hết hạn mức", self.tg.last()["text"])      # the same plan pays for both: no way around the daily limit
        g["url"] = ""; self.msg("/lam b"); self.assertIn("WebSearch", self.flag(c.calls[1], "--tools"))
    def test_stop_and_secrets(self):
        c = self.agent(did("token=abcd1234efgh5678 xong")); self.msg("/lam a"); self.assertNotIn("abcd1234efgh5678", json.dumps(self.tg.sent)); a = self.bot.agent; a.unit = "nooshome-agent-x"; self.tap("gs"); self.assertEqual(c.other[-1][-1], "nooshome-agent-x.service")
    def test_its_own_sessions_are_not_announced(self):
        p = os.path.join(self.sess, "a.json"); w = lambda s: json.dump({"pid": os.getpid(), "name": agent.NAME, "status": s}, open(p, "w")); w("busy"); self.bot.sessions(1); w("idle"); self.bot.sessions(900); self.bot.sessions(950); self.assertEqual(self.tg.sent, [])
@unittest.skipUnless(pics.ready(), "needs Pillow")
class Charts(BotCase):
    def test_pictures_and_buttons(self):
        for w in ("host", "net", "token", "pc"):
            self.tap(f"c:{w}:24h"); m, p = self.tg.sent[-1]; self.assertEqual(m, "sendPhoto", w); self.assertEqual(p["files"]["photo"][1][:4], b"\x89PNG"); self.assertLess(len(p["files"]["photo"][1]), 2_000_000)
        self.bot.update({"callback_query": {"id": "q", "from": {"id": ME}, "data": "c:host:7d", "message": {"message_id": 77, "photo": [{}], "chat": {"id": ME, "type": "private"}}}}); self.wait_idle(); self.assertEqual(self.tg.sent[-1][0], "editMessageMedia"); self.tap("c:../x:9y"); self.assertEqual(self.tg.sent[-1][0], "sendPhoto")
        self.ai = [sse(tool("show_chart", what="net", span="7d"), stop="tool_use")]; self.msg("cho xem biểu đồ mạng tuần này"); self.assertIn("sendPhoto", [m for m, _ in self.tg.sent[-4:]])
    def test_gaps_and_nothing(self):
        r = [[i * 60, 5, 4, 6] for i in range(30)] + [[i * 60, None, None, None] for i in range(30, 60)] + [[3600, 7, 7, 7]]; p = {"title": "ử ổ ủ", "unit": "%", "series": [{"label": "a", "step": 60, "rows": r}], "start": 0, "end": 3660}; self.assertTrue(pics.draw("t", "s", [p, {**p, "series": [{"label": "a", "step": 60, "rows": []}]}, {"title": "x", "unit": "tok", "kind": "bar", "names": ["a"], "bars": [("1", [0])]}]))
        self.assertEqual(pics.ticks(100, "%"), [0, 25, 50, 75, 100]); self.assertEqual([pics.label(v, "B") for v in pics.ticks(7.5e9, "B")], ["0 B", "2 GB", "4 GB", "6 GB"])
A, V1, V2 = "a" * 32, "11111111-0000-4000-8000-000000000001", "22222222-0000-4000-8000-000000000002"
class Cloudflare(BotCase):
    def setUp(self):
        super().setUp(); self.live = [V2]; self.more = []; self.posts = []; self.bad = 0; self.reqs, self.errs = 90, 2
        def f(m, p, b, h):
            self.assertEqual(h["Authorization"], "Bearer cf-secret-token"); ok = lambda r: (200, {"success": True, "errors": [], "result": r, "result_info": {"total_pages": 1}})
            if self.bad: return self.bad, {"success": False, "errors": [{"message": "secret has changed"}]}
            p = p.split("?")[0]
            if p == "/accounts": return ok([{"id": A, "name": "Lab"}, *self.more])
            if p == "/graphql": v = json.loads(b); t = cloud.stamp(time.time() // 3600 * 3600); return 200, {"errors": None, "data": {"viewer": {"accounts": [{"workersInvocationsAdaptive": [{"sum": {"requests": self.reqs, "errors": self.errs}, "quantiles": {"cpuTimeP99": 12000}, "dimensions": {"datetimeHour": t} if "datetimeHour" in v["query"] else {"scriptName": "www"}}]}]}}}
            if p.endswith("/workers/workers"): return ok([{"name": "www", "deployed_on": "2027-01-01T10:00:00Z"}, {"name": "idle <x>", "deployed_on": None}])
            if p.endswith("/d1/database"): return ok([{"name": "main", "file_size": 2_000_000}])
            if p.endswith("/scripts/www/deployments"):
                if m == "POST": d = json.loads(b); self.posts.append(d); self.live.insert(0, d["versions"][0]["version_id"])
                return ok({"deployments": [{"created_on": "2027-01-01T10:00:00Z", "source": "api", "versions": [{"percentage": 100, "version_id": v}], "annotations": {"workers/message": "sửa chữ"}} for v in [*self.live, V1]]})
            return 404, {"errors": [{"message": "?"}]}
        self.cfsrv = FakeHTTP(f); self.bot.clouds = {"lab": cloud.Cloud("cf-secret-token", self.cfsrv.url)}
    def tearDown(self): self.cfsrv.close(); super().tearDown()
    def test_look(self):
        self.tap("v:cf"); t = self.tg.last()["text"]; self.assertIn("90 / 100k", t); self.tap(self.button("www")); self.assertIn("sửa chữ", self.tg.last()["text"]); self.assertIn("12 ms", self.tg.last()["text"]); self.tap("v:cf"); self.tap(self.button("D1")); self.assertIn("2,0 MB", self.tg.last()["text"]); self.assertEqual(self.posts, [])
        if pics.ready(): self.tap("c:cf:7d"); self.assertEqual(self.tg.sent[-1][0], "sendPhoto")
        self.assertIn("☁️ Hôm nay: 90 lượt, 2 lỗi", self.bot.digest(True)); self.assertNotIn("cf-secret-token", json.dumps([p for _, p in self.tg.sent], default=str))
    def test_many_accounts(self):
        self.more = [{"id": "b" * 32, "name": "Club"}]; self.bot.clouds["shop"] = cloud.Cloud("cf-secret-token", self.cfsrv.url); self.tap("v:cf"); t = self.tg.last()["text"]; [self.assertIn(x, t) for x in ("lab · Lab", "lab · Club", "shop · Lab", "shop · Club")]; self.assertEqual(len(self.bot.cf_accounts(lambda c, a: None)), 4); self.tap(self.button("www")); self.assertIn("sửa chữ", self.tg.last()["text"])
    def test_accounts_are_asked_together_and_one_bad_token_hides_nothing(self):
        both = threading.Barrier(2); ask = cloud.Cloud.accounts
        def accounts(c): both.wait(5); return ask(c)                # fails unless both are asked at the same time
        self.bot.clouds["shop"] = cloud.Cloud("cf-secret-token", self.cfsrv.url)
        with unittest.mock.patch.object(cloud.Cloud, "accounts", accounts): self.tap("v:cf"); self.assertEqual(self.tg.last()["text"].count("90 / 100k"), 2)
        def broken(c, *a, **k): raise Refused("expired")
        self.bot.clouds["shop"].accounts = lambda: broken(0); self.tap("v:cf"); t = self.tg.last()["text"]; self.assertIn("90 / 100k", t); self.assertIn("expired", t); self.assertIn("90 lượt, 2 lỗi", self.bot.digest(True))
    def test_roll_back_needs_the_button_and_works_once(self):
        self.tap("v:cf"); self.tap(self.button("www")); self.tap(self.button("Về bản")); self.assertEqual(self.posts, []); go = self.button("Chuyển về"); self.tap(go); self.assertEqual(self.posts[0]["versions"], [{"percentage": 100, "version_id": V1}]); self.assertNotIn("force", self.posts[0]); self.assertIn("✅", self.tg.last()["text"]); self.tap(go); self.assertEqual(len(self.posts), 1)
    def test_no_roll_back_after_someone_deployed(self): self.tap("v:cf"); self.tap(self.button("www")); self.tap(self.button("Về bản")); go = self.button("Chuyển về"); self.live.insert(0, "33333333-0000-4000-8000-000000000003"); self.tap(go); self.assertEqual(self.posts, []); self.assertIn("bản khác", self.tg.last()["text"])
    def test_errors_from_cloudflare(self): self.bad = 403; self.tap("v:cf"); self.assertIn("không đủ quyền", self.tg.last()["text"]); self.bad = 400; self.tap("v:cf"); self.assertIn("secret has changed", self.tg.last()["text"]); self.assertIn("☁️", self.bot.digest(False))
    def test_watch(self):
        now = cloud.today() + 40000; self.bot.cf_watch(now); self.assertEqual(self.tg.sent, []); self.reqs, self.errs = 85000, 30000; self.bot.cf_watch(now + 60); self.assertEqual(self.tg.sent, []); self.bot.cf_watch(now + 700); self.assertEqual(len(self.tg.sent), 2); self.bot.cf_watch(now + 1400); self.assertEqual(len(self.tg.sent), 2)
        self.bot.book.set("on:cf", False); self.bot.book.set(f"cf80:{A}", 0); self.bot.cf_watch(now + 2100); self.assertEqual(len(self.tg.sent), 2)
    def test_nothing_connected(self): self.bot.clouds = {}; self.tap("v:cf"); self.assertIn("nooshome cloudflare link", self.tg.last()["text"]); self.bot.cf_watch(); self.assertEqual(len(self.tg.sent), 1 + 1)
class Keeping(BotCase):
    def test_notes(self):
        self.msg("/ghi mật khẩu wifi <nhà>"); self.assertIn("&lt;nhà&gt;", self.tg.last()["text"]); self.tap("v:notes"); self.tap(self.button("🗑 1")); self.assertEqual(len(self.bot.book.q("SELECT * FROM notes")), 1); self.tap(self.button("Xoá")); self.assertEqual(self.bot.book.q("SELECT * FROM notes"), []); self.tap("w:note"); self.msg("dòng mới"); self.assertEqual(self.bot.book.q("SELECT body FROM notes"), [{"body": "dòng mới"}])
    def test_notes_are_in_the_backup(self):
        self.msg("/ghi giữ lại nhé"); p = backup.create(self.cfg, self.db); d = os.path.join(self.tmp.name, "back"); backup.verify(p); backup.restore(p, d); k = bot.Book(os.path.join(d, "bot", "bot.db")); self.assertEqual(k.q("SELECT body FROM notes"), [{"body": "giữ lại nhé"}])
    def test_when(self):
        now = 1798837200                                            # 2027-01-02 04:00 in Vietnam
        d = lambda s: (lambda r: r and (time.strftime("%d %H:%M", bot.local(r[0])), r[1], r[2]))(bot.when(s, now)); self.assertEqual(time.strftime("%d %H:%M", bot.local(now)), "02 04:00")
        for s, w in (("30p tắt bếp", ("02 04:30", False, "tắt bếp")), ("sau 2 giờ họp", ("02 06:00", False, "họp")), ("20:00 gọi về nhà", ("02 20:00", False, "gọi về nhà")), ("3h dậy", ("03 03:00", False, "dậy")), ("8h30 họp", ("02 08:30", False, "họp")), ("mai 8h nộp bài", ("03 08:00", False, "nộp bài")), ("5/1 9:00 thi", ("05 09:00", False, "thi")), ("hằng ngày 7h uống thuốc", ("02 07:00", True, "uống thuốc")), ("lúc 9 giờ đi chợ", ("02 09:00", False, "đi chợ")), ("25:00 x", None), ("31/2 9:00 x", None), ("mua sữa", None), ("hôm nay 3:00 x", None)): self.assertEqual(d(s), w, s)
    def test_reminder_fires_once_and_waits_for_the_network(self):
        self.msg("/nhac 30p tắt bếp"); at = self.bot.book.q("SELECT at FROM reminders")[0]["at"]; self.tg.fail["sendMessage"] = bot.TgError("URLError")
        with self.assertRaises(bot.TgError): self.bot.due(at + 1)
        self.tg.fail = {}; n = len(self.tg.sent); self.bot.due(at + 900); self.bot.due(at + 901); self.assertEqual(len(self.tg.sent), n + 1); self.assertIn("Trễ", self.tg.last()["text"]); self.tap(self.button("+10 phút")); self.assertEqual(len(self.bot.book.q("SELECT * FROM reminders WHERE state='waiting'")), 1)
        self.msg("/nhac hằng ngày 7h thuốc"); r = self.bot.book.q("SELECT * FROM reminders WHERE daily=1")[0]; self.bot.due(r["at"] + 3 * 86400 + 5); self.assertEqual(self.bot.book.q("SELECT at FROM reminders WHERE id=?", (r["id"],))[0]["at"], r["at"] + 4 * 86400)
    def test_files(self):
        doc = {"file_id": "f", "file_name": "../../.bashrc", "file_size": 4}; self.msg(document=doc); self.msg(document=doc); l = self.bot.files(); self.assertEqual(len(l), 2); self.assertTrue(all(os.path.realpath(p).startswith(os.path.realpath(self.bot.inbox) + os.sep) and os.stat(p).st_mode & 0o777 == 0o600 for p in l))
        self.msg(document={**doc, "file_size": 30_000_000}); self.assertIn("20 MB", self.tg.last()["text"]); self.tap("v:files"); self.tap(self.button("⬇️ 1")); self.assertEqual(self.tg.sent[-1][0], "sendDocument"); n = len(self.tg.sent); self.tap("f:" + self.bot.book.ref("../key")); self.assertNotIn("sendDocument", [m for m, _ in self.tg.sent[n:]])
    def test_picture_with_a_question(self): self.ai = [sse({"type": "text", "text": "một con mèo"})]; self.msg(photo=[{"file_id": "s", "file_size": 1}, {"file_id": "b", "file_size": 4}], caption="con gì đây?"); self.assertEqual(self.asked[0][0]["messages"][0]["content"][0]["source"]["data"], "ZGF0YQ=="); self.assertEqual(self.tg.last()["text"], "một con mèo")
class ByItself(BotCase):
    def test_digest_once_a_day(self):
        day = bot.midnight(time.time()) + 86400; self.bot.daily(day + 7 * 3600); self.assertEqual(self.tg.sent, []); self.bot.daily(day + 7 * 3600 + 1900); self.bot.daily(day + 7 * 3600 + 2000); self.assertEqual(len(self.tg.sent), 1); self.assertIn("Chào buổi sáng", self.tg.last()["text"]); self.bot.daily(day + 14 * 3600); self.assertEqual(len(self.tg.sent), 1); self.bot.book.set("on:pm", False); self.bot.daily(day + 21 * 3600 + 5); self.assertEqual(len(self.tg.sent), 1)
    def put(self, status, name="sửa web"): json.dump({"pid": os.getpid(), "name": name, "status": status}, open(os.path.join(self.sess, "a.json"), "w"))
    def test_sessions(self):
        self.put("busy"); self.bot.sessions(1); self.put("idle"); self.bot.sessions(310); self.bot.sessions(316); self.assertEqual(self.tg.sent, []); self.bot.sessions(325); self.bot.sessions(400); self.assertEqual(len(self.tg.sent), 1); self.assertIn("sửa web", self.tg.last()["text"]); self.assertIn("5 phút", self.tg.last()["text"])
        self.put("busy"); self.bot.sessions(500); self.put("idle"); self.bot.sessions(530); self.bot.sessions(560); self.assertEqual(len(self.tg.sent), 1)      # short work: silent
        self.put("busy"); self.bot.sessions(600); self.put("waiting"); self.bot.sessions(610); self.bot.sessions(625); self.assertEqual(len(self.tg.sent), 2); self.assertIn("chờ bạn", self.tg.last()["text"])
        self.put("busy"); self.bot.sessions(700); self.bot.book.set("on:busy", False); self.put("idle"); self.bot.sessions(1700); self.bot.sessions(1800); self.assertEqual(len(self.tg.sent), 2)
    def test_first_look_is_silent(self): self.put("idle"); self.bot.sessions(1); self.bot.sessions(100); self.put("waiting"); self.assertEqual(self.tg.sent, [])
    def test_poll_survives_a_lost_network(self):
        n = []
        def f(m, _wait=0, files=None, **p):
            n.append(p.get("offset"))
            if len(n) == 1: raise bot.TgError("URLError")
            if len(n) == 2: return [{"update_id": 9, "message": {"message_id": 1, "from": {"id": 1}, "chat": {"id": 1, "type": "private"}}}]
            self.bot.stop.set(); return []
        self.bot.tg = f; self.bot.poll(); self.assertEqual(n, [0, 0, 10])
class Alerts(BotCase):
    def test_quiet_hours(self):
        q = {"enabled": True, "from": 23, "to": 7}; d = bot.midnight(time.time()); self.assertEqual(notify.quiet_end(q, d + 22 * 3600), 0); self.assertEqual(notify.quiet_end(q, d + 23 * 3600), d + 31 * 3600); self.assertEqual(notify.quiet_end(q, d + 3 * 3600), d + 7 * 3600); self.assertEqual(notify.quiet_end(q, d + 7 * 3600), 0)
        h = bot.local(time.time()).tm_hour; self.cfg.update({"notify": {"quiet": {"enabled": True, "from": h, "to": (h + 2) % 24}}}); n = self.hub.notifier; i = {"title": "RAM thấp\x1fLow", "target": "host", "value": "5 %", "rule": "ram_low"}
        n.push("firing", i); self.assertGreater(self.db.one("SELECT next FROM outbox")["next"], time.time()); n.push("resolved", i); self.assertEqual(self.db.q("SELECT * FROM outbox"), []); n.push("firing", {**i, "rule": "disk_full"}); self.assertEqual(self.db.one("SELECT next FROM outbox")["next"], 0); n.push("resolved", {**i, "rule": "disk_full"}); self.assertEqual(len(self.db.q("SELECT * FROM outbox")), 2)
    def test_alert_has_buttons(self):
        self.cfg.set_secret("telegram_token", "1:x"); b = json.loads(self.hub.notifier._request("telegram", "hi")[1]); self.assertEqual([x["callback_data"] for x in b["reply_markup"]["inline_keyboard"][0]], ["n:inc", "sil:60"]); self.tap("sil:60"); self.assertEqual(len(self.db.q("SELECT * FROM silences")), 1); self.cfg.update({"bot": {"enabled": False}}); self.assertNotIn("reply_markup", json.loads(self.hub.notifier._request("telegram", "hi")[1]))
class Desk(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.ran = []; self.h = Helper(self.t.name, runner=lambda a, timeout=0: self.ran.append(a) or (0, "Volume: 0.51 [MUTED]" if "get-volume" in a else "xong", "")); self.policy({"volume": True, "led": {"name": "Đèn", "do": {"on": {"name": "Bật", "run": ["~/led", "on"], "ask": True}}}})
    def tearDown(self): self.t.cleanup()
    def policy(self, d): json.dump({"desk": d}, open(self.h.policy_path, "w"))
    def call(self, **a): return self.h.handle({"op": "desk", "exec_id": os.urandom(12).hex(), **a})
    def test_closed_list(self):
        l = self.h.handle({"op": "desk_list"})["result"]; self.assertEqual([(x["id"], [v["ask"] for v in x["verbs"]]) for x in l], [("volume", [False] * 3), ("led", [True])]); self.assertIn("51 %", pick(l[0]["state"])); self.ran.clear()
        self.assertEqual(self.call(target="led", verb="on")["result"]["out"], "xong"); self.assertEqual(self.ran, [[os.path.expanduser("~/led"), "on"]]); self.ran.clear()
        for a in ({"target": "night", "verb": "on"}, {"target": "led", "verb": "off"}, {"target": "led", "verb": "on; rm"}, {"target": "led"}): self.assertIn("error", self.call(**a))
        self.assertEqual(self.ran, [])
    def test_once(self): r = {"op": "desk", "exec_id": "x" * 20, "target": "led", "verb": "on"}; self.assertIn("result", self.h.handle(r)); self.assertIn("error", self.h.handle(r))
    def test_nothing_without_a_policy(self): os.unlink(self.h.policy_path); self.assertEqual(self.h.handle({"op": "desk_list"})["result"], []); self.assertIn("error", self.call(target="volume", verb="up"))
class Speed(unittest.TestCase):
    def test_numbers(self):
        up = []; f = FakeHTTP(lambda m, p, b, h: (200, b"x" * int(p.split("=")[1]) if m == "GET" else up.append(len(b)) or b"")); said = []
        try: r = speedtest.run(f.url, lambda k, v: said.append(k))
        finally: f.close()
        self.assertGreater(r["down"]["mbps"], 1); self.assertGreater(r["up"]["mbps"], 1); self.assertLessEqual(r["down"]["bytes"], speedtest.DOWN + 65536 * 4); self.assertLess(r["up"]["bytes"], speedtest.UP + 5e6); self.assertEqual(said, ["ms", "down"])
class Wire(unittest.TestCase):
    def test_token_never_in_errors(self):
        f = FakeHTTP(lambda m, p, b, h: (404, {"ok": False, "description": "Not Found"})); t = bot.Telegram("123456:SECRETSECRET", f.url)
        try: t("getMe"); self.fail()
        except bot.TgError as e: self.assertEqual((str(e), e.code), ("Not Found", 404)); self.assertIsNone(e.__cause__)
        finally: f.close()
        try: t("getMe"); self.fail()
        except bot.TgError as e: self.assertNotIn("SECRET", str(e))
    def test_upload(self):
        got = []; f = FakeHTTP(lambda m, p, b, h: got.append((p, b, h["Content-Type"])) or (200, {"ok": True, "result": True}))
        try: bot.Telegram("1:x", f.url)("setMyProfilePhoto", files={"pic": ("a.jpg", b"\xff\xd8")}, photo={"type": "static", "photo": "attach://pic"})
        finally: f.close()
        self.assertIn(b'name="pic"; filename="a.jpg"', got[0][1]); self.assertIn(b'"attach://pic"', got[0][1]); self.assertIn("multipart/form-data", got[0][2])
if __name__ == "__main__": unittest.main()
