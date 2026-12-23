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
            self.assertIn("mandatory", text, name)
        self.assertIn("{check}", impl)
        self.assertIn("bqv-verify-*", impl)
        self.assertIn("{check}", fix)

    def test_sandbox_commands_and_timeouts_unchanged(self):
        u = unit("it-a", WTA, "bqs")
        self.assertEqual(u[-2:], ["--", "true"])
        self.assertTrue(any(p.startswith("RuntimeMaxSec=") for p in props(u)))
        self.assertIn("PrivateDevices=yes", props(u))
        self.assertIn("ProtectProc=invisible", props(u))

if __name__ == "__main__":
    unittest.main()
