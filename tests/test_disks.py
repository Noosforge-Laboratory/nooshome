import importlib.util, json, os, tempfile, time, unittest
from util import *
from nooshome import host
from nooshome.i18n import pick
s = importlib.util.spec_from_file_location("disks", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "disks.py")); disks = importlib.util.module_from_spec(s); s.loader.exec_module(disks)
NVME = {"model_name": "SSD", "serial_number": "S3CRET", "smart_status": {"passed": True}, "temperature": {"current": 40}, "power_on_time": {"hours": 10}, "nvme_smart_health_information_log": {"percentage_used": 3, "media_errors": 0, "critical_warning": 0}}
SATA = {"model_name": "HDD", "smart_status": {"passed": True}, "ata_smart_attributes": {"table": [{"id": 5, "value": 100, "raw": {"value": 0}}, {"id": 197, "value": 100, "raw": {"value": 8}}, {"id": 198, "value": 100, "raw": {"value": 2}}]}}
class Report(unittest.TestCase):
    def test_nvme(self): d = disks.summary("/dev/nvme0", NVME); self.assertEqual((d["temp"], d["wear"], d["bad"], d["passed"], d["warning"]), (40, 3, 0, True, False)); self.assertNotIn("S3CRET", json.dumps(d))
    def test_sata(self): d = disks.summary("/dev/sda", SATA); self.assertEqual((d["bad"], d["wear"], d["temp"]), (8, None, None))
    def test_no_report_is_not_healthy(self): self.assertIsNone(disks.summary("/dev/sdb", {}))
    def test_a_sleeping_disk_keeps_its_last_report(self):
        with tempfile.TemporaryDirectory() as d:
            disks.OUT = d + "/disks.json"; answers = {"/dev/sda": SATA}; disks.ask = lambda *a: {"devices": [{"name": "/dev/sda", "type": "sat"}]} if a == ("--scan",) else answers.get(a[-1], {}); disks.main(); first = json.load(open(disks.OUT)); answers.clear(); disks.main(); again = json.load(open(disks.OUT)); self.assertEqual(again["disks"], first["disks"]); self.assertEqual(os.stat(disks.OUT).st_mode & 0o777, 0o640)
    def test_old_or_missing_file_is_no_data(self):
        with tempfile.TemporaryDirectory() as d:
            old, host.DISKS = host.DISKS, d + "/x.json"
            try:
                self.assertIsNone(host.smart()); json.dump({"t": time.time() - 5 * 3600, "disks": []}, open(host.DISKS, "w")); self.assertIsNone(host.smart()); json.dump({"t": time.time(), "disks": [1]}, open(host.DISKS, "w")); self.assertEqual(host.smart(), [1])
            finally: host.DISKS = old
class Alert(AppCase):
    def one(self, **k): self.src.smart = lambda: [{"name": "/dev/sda", "model": "", "passed": True, "temp": 30, "hours": 1, "wear": None, "bad": 0, "warning": False, "t": 1, **k}]; self.hub.do_smart(); return [pick(i["value"]) for i in self.hub.alerts.open() if i["rule"] == "disk_health"]
    def test_only_real_signs(self):
        self.assertEqual(self.one(), []); self.assertEqual(self.one(wear=50), []); self.assertIn("8", self.one(bad=8)[0]); self.db.run("DELETE FROM incidents"); self.assertTrue(self.one(passed=False)); self.db.run("DELETE FROM incidents"); self.assertIn("95", self.one(wear=95)[0])
    def test_not_installed_raises_nothing(self): self.src.smart = lambda: None; self.hub.do_smart(); self.assertIsNone(self.hub.data("smart")); self.assertFalse([i for i in self.hub.alerts.open() if i["rule"] == "disk_health"])
if __name__ == "__main__": unittest.main()
