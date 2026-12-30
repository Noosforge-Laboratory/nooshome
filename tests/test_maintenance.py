import calendar, time, unittest
from util import *
from nooshome.alerts import in_window
def at(s): return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M")) - 7 * 3600      # Vietnam time
class Window(unittest.TestCase):
    def test_days_and_times(self):
        m = {"days": "0", "start": 180, "minutes": 60}                                  # Mondays 03:00 to 04:00
        for s, want in (("2026-12-28 03:00", True), ("2026-12-28 03:59", True), ("2026-12-28 04:00", False), ("2026-12-28 02:59", False), ("2026-12-29 03:30", False)): self.assertEqual(in_window(m, at(s)), want, s)
    def test_past_midnight_belongs_to_the_day_it_starts(self):
        m = {"days": "6", "start": 1410, "minutes": 120}                                # Sundays 23:30 to 01:30
        for s, want in (("2026-12-27 23:45", True), ("2026-12-28 01:29", True), ("2026-12-28 01:30", False), ("2026-12-28 23:45", False), ("2026-12-27 01:00", False)): self.assertEqual(in_window(m, at(s)), want, s)
class Quiet(AppCase):
    def setUp(self):
        super().setUp(); self.a = self.hub.alerts; self.sent = []; self.a.notify = lambda k, i: self.sent.append((k, i["target"])); self.db.run("INSERT INTO maintenance(name,rule,days,start,minutes) VALUES('','*','0123456',180,60)"); self.t = at("2026-12-28 03:10")
    def down(self, bad, t): self.a.observe("service_down", "Git", bad, now=t)
    def test_still_broken_afterwards_is_told_once(self):
        self.down(True, self.t); self.assertEqual(self.sent, []); self.a.late(self.t + 600); self.assertEqual(self.sent, []); [self.a.late(self.t + 3600 + i) for i in range(3)]; self.assertEqual(self.sent, [("firing", "Git")])
        self.down(False, self.t + 3700); self.down(False, self.t + 3800); self.assertEqual(self.sent[1:], [("resolved", "Git")])
    def test_fixed_in_time_says_nothing_but_is_recorded(self):
        self.down(True, self.t); self.down(False, self.t + 60); self.down(False, self.t + 120); self.a.late(self.t + 7200); self.assertEqual(self.sent, []); self.assertEqual(self.db.one("SELECT count(*) n FROM incidents WHERE target='Git' AND state='resolved'")["n"], 1)
    def test_a_one_time_silence_works_the_same(self):
        self.db.run("DELETE FROM maintenance"); self.db.run("INSERT INTO silences(rule,target,start,end) VALUES('*','*',?,?)", (self.t, self.t + 100)); self.down(True, self.t + 1); self.assertEqual(self.sent, []); self.down(True, self.t + 200); self.a.late(self.t + 200); self.assertEqual(self.sent, [("firing", "Git")])
    def test_only_the_chosen_rule(self): self.db.run("UPDATE maintenance SET rule='disk_full'"); self.down(True, self.t); self.assertEqual(self.sent, [("firing", "Git")])
class Api(AppCase):
    def test_add_list_remove_and_rights(self):
        b, o = self.user("boss"), self.user("oper"); ok = {"name": "Backup", "rule": "*", "days": [0, 6, 6], "start": "03:30", "minutes": 90}; self.assertEqual(o("POST", "/api/maintenance", ok)[0], 403)
        for bad in ({"days": []}, {"days": [7]}, {"start": "24:00"}, {"start": "3:30x"}, {"minutes": 1}, {"rule": "nope"}): self.assertEqual(b("POST", "/api/maintenance", {**ok, **bad})[0], 400, bad)
        i = b("POST", "/api/maintenance", ok)[1]["id"]; m = o("GET", "/api/incidents")[1]["maintenance"]; self.assertEqual([(x["days"], x["start"], x["minutes"]) for x in m], [("06", 210, 90)]); self.assertEqual(b("DELETE", f"/api/maintenance/{i}")[1], {"ok": True}); self.assertEqual(o("GET", "/api/incidents")[1]["maintenance"], [])
if __name__ == "__main__": unittest.main()
