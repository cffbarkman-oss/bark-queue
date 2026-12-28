"""PR-BQ-A: cgroup CPU/IO priority, per-unit NODE_COMPILE_CACHE, and affected.mjs inner-loop templates.
Run: python3 -I tests/test_cpu_priority.py, or: python3 -m unittest tests/test_cpu_priority.py

Offline: scratch BQ_HOME and scratch /srv/bark-work. sudo is faked. Nothing here starts systemd."""
import os, sys, json, shutil, tempfile, subprocess, importlib.util, unittest, atexit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tempfile.tempdir = None
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqcpu-"))
atexit.register(shutil.rmtree, BASE, True)
home = os.path.join(BASE, "home")
for d in ("state", "prompts", "logs", "reports"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  TMPDIR=os.path.join(BASE, "tmp"))
os.makedirs(os.environ["TMPDIR"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.DRY = False

AGROOT = os.path.join(BASE, "srv", "bark-work")
for d in (AGROOT + "/wt", AGROOT + "/repos", AGROOT + "/tmp"): os.makedirs(d)
bq.AGENT_ROOT = AGROOT
REMOTE = os.path.join(BASE, "remote.git")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True)
SEED = os.path.join(BASE, "seed"); subprocess.run(["git", "clone", "-q", REMOTE, SEED], check=True, capture_output=True)
subprocess.run(["git", "-C", SEED, "-c", "user.email=t@x", "-c", "user.name=t", "checkout", "-q", "-b", "main"], check=True)
open(os.path.join(SEED, "f"), "w").write("0\n")
subprocess.run(["git", "-C", SEED, "-c", "user.email=t@x", "-c", "user.name=t", "add", "f"], check=True)
subprocess.run(["git", "-C", SEED, "-c", "user.email=t@x", "-c", "user.name=t", "commit", "-q", "-m", "c0"], check=True)
subprocess.run(["git", "-C", SEED, "push", "-q", "origin", "main"], check=True)
CL = os.path.join(AGROOT, "repos", "rq")
subprocess.run(["git", "clone", "-q", REMOTE, CL], check=True, capture_output=True)
bq.REPOS["rq"] = {"trunk": "main", "slug": "o/rq", "path": os.path.join(BASE, "no-runner-clone")}
WTA = os.path.join(AGROOT, "wt", "bq-it-a"); os.makedirs(WTA)
open(os.path.join(home, "queue.tsv"), "w").write(
    "it-a\trq\t@trunk\topus\tit-a.md\tdocs/x.md\t-\ts\tt\t-\tcode\n")
bq.SETTINGS["agent_user"] = {"enabled": True, "kinds": ["code"], "items": ["*"], "exclude": []}
REAL_RUN = subprocess.run
def fake_run(cmd, *a, **k):
    if list(cmd[:1]) == ["sudo"]: return subprocess.CompletedProcess(cmd, 0, "", "")
    return REAL_RUN(cmd, *a, **k)
bq.subprocess.run = fake_run

BOX_PROPS = ("CPUWeight=25", "Nice=10", "IOSchedulingClass=best-effort", "IOSchedulingPriority=6")
CACHE = "NODE_COMPILE_CACHE=/tmp/v8-compile-cache"

def unit(id, wt, prefix="bqa", **kw):
    return bq.sandbox_cmd(id, wt, ["true"], prefix, **kw)
def props(u):
    return [u[i + 1] for i in range(u.index("--")) if u[i] == "-p"]
def env_line(u):
    return next(p for p in props(u) if p.startswith("Environment=HOME="))
def private_tmp(u, tmp_id):
    ps = props(u)
    return (f"{bq.agent_tmpdir(tmp_id)}:/tmp" in " ".join(ps) or "TemporaryFileSystem=/tmp:mode=1777" in ps)

class CpuPriority(unittest.TestCase):
    def test_box_units_yield_cpu_and_io(self):
        for uid, wt, prefix, tmp_id in (
            ("it-a", WTA, "bqs", "it-a"),
            ("later-it-a", "/tmp/wt", "bqv", "later-it-a"),
            ("verify-it-a", "/tmp/wt", "bqv", "verify-it-a"),
            ("baseline-rq", "/tmp/wt", "bqv", "baseline-rq"),
        ):
            u = unit(uid, wt, prefix)
            ps = props(u)
            for p in BOX_PROPS:
                self.assertIn(p, ps, f"{prefix}-{uid} missing {p}")
            self.assertNotIn("CPUWeight=100", ps)
            self.assertIn(CACHE, env_line(u))
            self.assertTrue(private_tmp(u, tmp_id), f"{prefix}-{uid} /tmp is not private")
            self.assertIn("NoNewPrivileges=yes", ps)
            self.assertIn("ProtectSystem=strict", ps)

    def test_agent_units_keep_cpuweight_100(self):
        u = unit("it-a", WTA, "bqa")
        ps = props(u)
        self.assertIn("CPUWeight=100", ps)
        self.assertNotIn("CPUWeight=25", ps)
        self.assertNotIn("Nice=10", ps)
        self.assertIn(CACHE, env_line(u))
        self.assertTrue(private_tmp(u, "it-a"))
        self.assertIn("User=bark-agent", ps)
        self.assertIn("NoNewPrivileges=yes", ps)

    def test_box_priority_survives_extra_properties(self):
        """systemd takes the last value of a repeated property, so the effective value is the last one in the command."""
        def last(u, key): return [p.split("=", 1)[1] for p in props(u) if p.split("=", 1)[0] == key][-1]
        cfg = bq.SETTINGS["agent_user"]; keep = dict(cfg)
        extra = ["Nice=5", "CPUWeight=100", "IOSchedulingPriority=2", "MemoryHigh=7G"]
        try:
            for lp in (True, False):
                cfg.update(extra_properties=list(extra), box_least_privilege=lp)
                for uid, prefix in (("it-a", "bqs"), ("verify-it-a", "bqv"), ("later-it-a", "bqv")):
                    u = unit(uid, WTA if prefix == "bqs" else "/tmp/wt", prefix)
                    self.assertEqual((last(u, "CPUWeight"), last(u, "Nice"), last(u, "IOSchedulingPriority")), ("25", "10", "6"), (uid, lp))
                    self.assertEqual(last(u, "MemoryHigh"), "7G")   # every other extra still applies
                a = unit("it-a", WTA, "bqa")
                self.assertEqual((last(a, "CPUWeight"), last(a, "Nice"), last(a, "IOSchedulingPriority")), ("100", "5", "2"))
        finally: cfg.clear(); cfg.update(keep)

    def test_codex_unit_private_tmp_and_cache(self):
        u = unit("it-a", WTA, "bqa", codex_home=bq.CODEX_HOME_AGENT)
        self.assertIn("CPUWeight=100", props(u))
        self.assertIn(CACHE, env_line(u))
        self.assertIn("TemporaryFileSystem=/tmp:mode=1777", props(u))

    def test_cache_path_is_under_private_tmp_not_a_shared_home(self):
        self.assertEqual(bq.NODE_COMPILE_CACHE, "/tmp/v8-compile-cache")
        self.assertFalse(bq.NODE_COMPILE_CACHE.startswith("/home/"))
        self.assertFalse(bq.NODE_COMPILE_CACHE.startswith("/srv/"))
        with open(os.path.join(ROOT, "bqlib", "github.py"), encoding="utf-8") as f: src = f.read()
        self.assertIn('NODE_COMPILE_CACHE = "/tmp/v8-compile-cache"', src)
        self.assertNotIn("/var/tmp/v8-compile-cache", src)
        self.assertNotIn("/home/bark/.cache/v8", src)

    def test_runner_start_sets_cpuweight_200_when_systemd_run_exists(self):
        with open(os.path.join(ROOT, "bqlib", "cli.py"), encoding="utf-8") as f: src = f.read()
        self.assertIn('"-p", "CPUWeight=200"', src)
        self.assertIn("systemd-run", src)
        self.assertIn("plain tmux", src)

    def test_templates_use_affected_mjs_and_keep_full_check(self):
        with open(os.path.join(ROOT, "templates", "implement.md"), encoding="utf-8") as f: impl = f.read()
        with open(os.path.join(ROOT, "templates", "fix.md"), encoding="utf-8") as f: fix = f.read()
        for name, text in (("implement", impl), ("fix", fix)):
            self.assertIn("scripts/affected.mjs", text, name)
            self.assertIn("fails closed to ALL", text, name)
            self.assertTrue("{check}" in text or "npm run check" in text, name)
            self.assertIn("Leave the full", text, name)
            self.assertIn("do not run it yourself", text, name)
        self.assertIn("{check}", impl)
        self.assertIn("The runner runs the full", impl)
        self.assertIn("{check}", fix)

    def test_sandbox_commands_and_timeouts_unchanged(self):
        u = unit("it-a", WTA, "bqs")
        self.assertEqual(u[-2:], ["--", "true"])
        self.assertTrue(any(p.startswith("RuntimeMaxSec=") for p in props(u)))
        self.assertIn("PrivateDevices=yes", props(u))
        self.assertIn("ProtectProc=invisible", props(u))

class Placement(unittest.TestCase):
    """cw-check-cpu-placement: the window with the fewest running units. No systemd: the unit list is faked."""
    def setUp(self):
        self.ag = sys.modules["bqlib.agents"]; self.real = (self.ag.unit_cpu_windows, self.ag.os.cpu_count)
        self.units = {}; self.ag.unit_cpu_windows = lambda: self.units
        self.ag.os.cpu_count = lambda: 16; bq.SETTINGS["agent_cpus"] = 2; self.ag._cpu_picks.clear()
    def tearDown(self):
        self.ag.unit_cpu_windows, self.ag.os.cpu_count = self.real
        bq.SETTINGS.pop("agent_cpus", None); self.ag._cpu_picks.clear()
    def hash_window(self, id):
        s = self.ag.zlib.crc32(id.encode()) % 16; return f"{s},{(s + 1) % 16}"
    def test_eight_units_share_no_cpu(self):
        got = [self.ag.agent_cpus(f"u{i}") for i in range(8)]
        self.assertEqual(sorted(int(c) for w in got for c in w.split(",")), list(range(16)))
    def test_least_used_window(self):
        self.units = {f"r{i}": {i, i + 1} for i in range(0, 16, 2) if i != 6}
        self.assertEqual(self.ag.agent_cpus("new"), "6,7")
        self.units["new2"] = {6, 7}
        self.units["r-wide"] = set(range(0, 12))
        self.assertIn(self.ag.agent_cpus("other"), ("12,13", "14,15"))
    def test_ties_are_deterministic(self):
        a = self.ag.agent_cpus("tie"); self.ag._cpu_picks.clear()
        self.assertEqual(a, self.ag.agent_cpus("tie"))
        self.assertEqual(self.ag.least_used_window(5, 2, 16, []), 6)
        self.assertEqual(self.ag.least_used_window(15, 2, 16, []), 0)
    def test_same_id_keeps_its_window(self):
        a = self.ag.agent_cpus("verify-x")
        self.units = {"verify-x": set(map(int, a.split(","))), "o": set(map(int, a.split(",")))}
        self.assertEqual(self.ag.agent_cpus("verify-x"), a)
        w, t = self.ag._cpu_picks["verify-x"]; self.units = {"o": set(w)}
        self.ag._cpu_picks["verify-x"] = (w, t - self.ag.CPU_KEEP_S - 1)
        self.assertNotEqual(self.ag.agent_cpus("verify-x"), a)   # long gone: placed again
    def test_unknown_occupancy_uses_the_hash(self):
        self.ag.unit_cpu_windows = lambda: None
        for i in ("a", "b", "verify-c"): self.assertEqual(self.ag.agent_cpus(i), self.hash_window(i))
        self.assertEqual(self.ag._cpu_picks, {})
    def test_threads_do_not_pick_the_same_window(self):
        import threading
        got = []; ts = [threading.Thread(target=lambda i=i: got.append(self.ag.agent_cpus(f"t{i}"))) for i in range(8)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(len(set(got)), 8)
    def test_off_and_width(self):
        bq.SETTINGS["agent_cpus"] = 0; self.assertIsNone(self.ag.agent_cpus("a"))
        bq.SETTINGS["agent_cpus"] = 3; self.assertEqual(len(set(self.ag.agent_cpus("a").split(","))), 3)
        self.assertIsNone(self.ag.agent_cpus(None))
    def test_systemd_output(self):
        real_run, real_dry = self.ag.subprocess.run, self.ag.DRY
        def answer(out, rc=0): self.ag.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, rc, out, "")
        read = self.real[0]
        try:
            self.ag.DRY = False
            answer("Id=bqa-x-1.service\nActiveState=active\nCPUAffinity=3-4\n\nId=bqv-verify-y.service\nActiveState=active\nCPUAffinity=0 15\n\n"
                   "Id=bqa-free.service\nActiveState=active\nCPUAffinity=\n\nId=bqa-old.service\nActiveState=failed\nCPUAffinity=1\n")
            self.assertEqual(read(), {"x-1": {3, 4}, "verify-y": {0, 15}})
            answer(""); self.assertEqual(read(), {})
            answer("", 1); self.assertIsNone(read())
            answer("Id=bqa-x.service\nActiveState=active\nCPUAffinity=odd\n"); self.assertIsNone(read())
            self.ag.DRY = True; self.assertIsNone(read())
        finally: self.ag.subprocess.run, self.ag.DRY = real_run, real_dry

if __name__ == "__main__":
    unittest.main()
