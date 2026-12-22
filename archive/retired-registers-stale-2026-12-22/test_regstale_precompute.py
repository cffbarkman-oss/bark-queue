"""queue-52: hooks/registers-stale.sh --prove <sha> (the local proof, started when main moves) and hooks/main-watch.sh starting it.
No network: registers-stale.sh runs against tests/test_regstale.py's stub BLOOM checkout with a fake gh and npm; main-watch.sh
runs with a fake gh, a fake registers-stale.sh and a local git origin. Run: python3 -I tests/test_regstale_precompute.py"""
import fcntl, hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("test_regstale", os.path.join(ROOT, "tests", "test_regstale.py"))
tr = importlib.util.module_from_spec(spec); spec.loader.exec_module(tr)
put, get = tr.put, tr.get
SCRIPT = os.path.join(ROOT, "hooks", "registers-stale.sh")
SELF = hashlib.sha256(open(SCRIPT, "rb").read()).hexdigest()
RID = "49713948386"


class Prove(tr.StubBloom):
    def proof_file(self, sha=None):
        return os.path.join(self.d, (sha or self.sha) + ".proof")

    def plant(self, text, sha=None, took="took=1"):
        """A before= callback that writes registers-stale/<sha>.proof (line 2: took, None for no line 2)."""
        def f():
            os.makedirs(self.d, exist_ok=True); put(self.proof_file(sha), text + "\n" + (took + "\n" if took is not None else ""))
        return f

    def classify_as(self, log):
        """Swaps the failed run's log that the fake gh prints; returns the undo."""
        with open(os.path.join(self.tmp, "log.txt"), "w") as f: f.write(log)
        def undo():
            with open(os.path.join(self.tmp, "log.txt"), "w") as f: f.write(tr.REAL)
        return undo

    # --prove
    def test_prove_all_pass_is_proof_ok(self):
        out = self.run_check(args=["--prove", self.sha])
        self.assertRegex(out, r"^proof-ok %s script=%s changed=README.md\ntook=\d+$" % (self.sha, SELF))
        self.assertEqual(get(self.proof_file()).strip(), out)
        self.assertFalse(os.path.exists(os.path.join(self.d, self.sha + ".verdict")), "--prove writes no verdict")
        self.assertEqual(self.log.split("\n")[:4], ["npm-ci ", "registers-refresh --check", "registers-refresh ", "index --check --mode=main"])
        self.assertIn("counts --check --mode=main\nmap-check \nbuild \nselftest \nnpm-test \n", self.log)

    def test_prove_does_not_read_the_run(self):
        undo = self.classify_as(tr.LOG_28238A8E)   # a "not" run: --prove has no run and never asks regstale.py
        try: out = self.run_check(args=["--prove", self.sha])
        finally: undo()
        self.assertTrue(out.startswith("proof-ok " + self.sha + " "), out)

    def test_prove_current(self):
        self.assertEqual(self.run_check({"registers-refresh": 0}, args=["--prove", self.sha]), "proof-current " + self.sha)
        self.assertEqual(get(self.proof_file()).strip(), "proof-current " + self.sha)

    def test_prove_failing_step_is_proof_not(self):
        for stub, why in (("index", "proof-not index still fails"), ("build", "proof-not npm run build failed"),
                          ("npm-test", "proof-not npm test (unit tests) fails")):
            with self.subTest(stub=stub):
                out = self.run_check({stub: 1}, args=["--prove", self.sha])
                self.assertTrue(out.startswith(why), out)
                self.assertEqual(get(self.proof_file()).strip(), out)
                self.assertFalse(os.path.exists(os.path.join(self.d, self.sha + ".verdict")))

    def test_prove_refresh_changes_another_file(self):
        self.assertTrue(self.run_check(refresh_writes="other.md", args=["--prove", self.sha]).startswith("proof-not the refresh changed other.md"))

    def test_prove_out_of_budget(self):
        self.assertEqual(self.run_check(budget=0, args=["--prove", self.sha]), "proof-not out of time before git fetch (budget 0s)")

    def test_prove_transient_failure_writes_nothing(self):
        out = self.run_check(args=["--prove", "0" * 40])   # not in the checkout: "unknown", nothing cached
        self.assertTrue(out.startswith("unknown commit"), out)
        self.assertEqual([f for f in os.listdir(self.d) if not f.startswith(".")], [])

    def test_prove_skips_a_sha_with_a_verdict(self):
        def verdict():
            os.makedirs(self.d, exist_ok=True); put(os.path.join(self.d, self.sha + ".verdict"), "not x\n")
        out = self.run_check(args=["--prove", self.sha], before=verdict)
        self.assertTrue(out.startswith("proof skipped"), out)
        self.assertFalse(os.path.exists(self.proof_file())); self.assertEqual(self.log, "")

    def test_prove_waits_for_the_lock(self):
        def hold():
            os.makedirs(self.d, exist_ok=True)
            self.fd = open(os.path.join(self.d, ".lock"), "w"); fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try: out = self.run_check(args=["--prove", self.sha], before=hold)
        finally: self.fd.close()
        self.assertEqual(out, "pending verification running")
        self.assertFalse(os.path.exists(self.proof_file())); self.assertEqual(self.log, "")

    # the verification (<run-id> <sha>) with a proof
    def assertFullPath(self, out):
        self.assertTrue(out.startswith("stale-only " + self.sha + " run " + RID), out)
        self.assertNotIn("precomputed", out)
        self.assertIn("npm-ci \n", self.log); self.assertIn("selftest \nnpm-test \n", self.log)

    def test_proof_ok_and_stale_only_run_is_stale_only_without_the_steps(self):
        out = self.run_check(before=self.plant("proof-ok %s script=%s changed=README.md,docs/package-index.md" % (self.sha, SELF)))
        self.assertTrue(out.startswith("stale-only " + self.sha + " run " + RID + ": failed gates: counts, index, map, selftest, unit tests"), out)
        self.assertRegex(out, r"; proof precomputed at 20\d\d-\d\d-\d\d \d\d:\d\d:\d\d UTC: ")
        self.assertIn("refresh renders 2 aggregate(s)", out)
        self.assertEqual(self.log, "", "no BLOOM step ran")
        self.assertEqual(get(os.path.join(self.d, self.sha + ".verdict")).strip(), out)

    def test_prove_then_verify_end_to_end(self):
        self.run_check(args=["--prove", self.sha])
        env = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], MAIN_WATCH_Q=self.q, REGSTALE_CHECKOUT=self.src)
        put(os.path.join(self.ctl, "log"), "")
        out = subprocess.run(["bash", SCRIPT, RID, self.sha], env=env, capture_output=True, text=True, timeout=120).stdout.strip()
        self.assertIn("proof precomputed at ", out); self.assertTrue(out.startswith("stale-only " + self.sha), out)
        self.assertEqual(get(os.path.join(self.ctl, "log")), "")

    def test_proof_ok_but_run_is_not(self):
        undo = self.classify_as(tr.LOG_28238A8E)
        try: out = self.run_check(before=self.plant("proof-ok %s script=%s changed=README.md" % (self.sha, SELF)))
        finally: undo()
        self.assertTrue(out.startswith("not gates (2"), out)
        self.assertEqual(self.log, "")

    def test_proof_ok_but_run_unreadable(self):
        undo = self.classify_as("")   # an empty log: regstale.py does not say stale-only, so the proof is never read
        try: out = self.run_check(before=self.plant("proof-ok %s script=%s changed=README.md" % (self.sha, SELF)))
        finally: undo()
        self.assertFalse(out.startswith("stale-only"), out)
        self.assertEqual(self.log, "")

    def test_proof_ok_but_commit_not_on_origin_main(self):
        other = "1" * 40
        out = self.run_check(sha=other, before=self.plant("proof-ok %s script=%s changed=README.md" % (other, SELF), sha=other))
        self.assertTrue(out.startswith("unknown commit"), out)

    def test_proof_of_another_sha_runs_the_full_path(self):
        self.assertFullPath(self.run_check(before=self.plant("proof-ok %s script=%s changed=README.md" % ("cd" * 20, SELF))))

    def test_proof_of_another_script_runs_the_full_path(self):
        self.assertFullPath(self.run_check(before=self.plant("proof-ok %s script=%s changed=README.md" % (self.sha, "0" * 64))))

    def test_proof_not_runs_the_full_path(self):
        self.assertFullPath(self.run_check(before=self.plant("proof-not index still fails after the refresh")))
        out = self.run_check({"index": 1}, before=self.plant("proof-not index still fails after the refresh"))
        self.assertTrue(out.startswith("not index still fails"), out)

    def test_proof_current_runs_the_full_path(self):
        self.assertFullPath(self.run_check(before=self.plant("proof-current " + self.sha)))
        out = self.run_check({"registers-refresh": 0}, before=self.plant("proof-current " + self.sha))
        self.assertTrue(out.startswith("not aggregates are current"), out)

    def test_malformed_proofs_run_the_full_path(self):
        for text in ("proof-ok %s script=%s changed=other.md" % (self.sha, SELF),
                     "proof-ok %s script=%s changed=README.md,other.md" % (self.sha, SELF),
                     "proof-ok %s script=%s changed=" % (self.sha, SELF),
                     "proof-ok %s script=%s changed=README.md extra" % (self.sha, SELF),
                     "proof-ok %s script=%s" % (self.sha, SELF),
                     " proof-ok %s script=%s changed=README.md" % (self.sha, SELF),
                     "proof-ok %s script=%s changed=README.md" % (self.sha[:12], SELF),
                     ""):
            with self.subTest(text=text):
                self.assertFullPath(self.run_check(before=self.plant(text)))

    def test_proof_without_a_fitting_took_runs_the_full_path(self):
        ok = "proof-ok %s script=%s changed=README.md" % (self.sha, SELF)
        for took in (None, "", "took=", "took=x", "took=-1", "took=1 ", "took=1739", "took=99999999999"):
            with self.subTest(took=took):
                self.assertFullPath(self.run_check(before=self.plant(ok, took=took)))
        # a budget that the proof's own run would not have fitted into after this run's regstale.py and fetch
        self.assertFullPath(self.run_check(budget=200, before=self.plant(ok, took="took=199")))
        self.assertIn("precomputed", self.run_check(budget=200, before=self.plant(ok, took="took=150")))

    def test_unreadable_proof_runs_the_full_path(self):
        def directory():
            os.makedirs(self.proof_file())
        self.assertFullPath(self.run_check(before=directory))


# hooks/main-watch.sh with a fake gh, a fake registers-stale.sh that appends its arguments to a file, and a local BLOOM origin.
class MainWatchStartsTheProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = t = tempfile.mkdtemp(prefix="bqprecompute-")
        cls.q = os.path.join(t, "q"); os.makedirs(os.path.join(cls.q, "hooks")); cls.bin = os.path.join(t, "bin"); os.makedirs(cls.bin)
        cls.args = os.path.join(t, "args")
        hook = os.path.join(cls.q, "hooks", "registers-stale.sh")
        put(hook, '#!/bin/bash\necho "$*" >> %s\n' % cls.args); os.chmod(hook, 0o755)
        cls.origin = os.path.join(t, "origin"); os.makedirs(cls.origin)
        cls.g("init", "-q", "-b", "main")
        put(os.path.join(cls.origin, "README.md"), "x\n"); cls.commit("base")
        cls.src = os.path.join(t, "src")
        subprocess.run(["git", "clone", "-q", cls.origin, cls.src], check=True, capture_output=True)
        # a merge (first parent: base) that brings a registers fragment, made after the clone, so main-watch has to fetch it
        cls.g("checkout", "-q", "-b", "feature"); os.makedirs(os.path.join(cls.origin, "docs", "registers.d"))
        put(os.path.join(cls.origin, "docs", "registers.d", "venues.json"), "{}\n"); cls.commit("fragment")
        cls.g("checkout", "-q", "main"); cls.g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff", "-m", "merge", "feature")
        cls.reg = cls.g("rev-parse", "HEAD")
        put(os.path.join(cls.origin, "other.md"), "y\n"); cls.commit("other")   # a later plain commit that does not touch docs/registers.d/
        cls.plain = cls.g("rev-parse", "HEAD")
        cls.g("update-ref", "refs/heads/main", cls.reg)   # origin's tip: the registers merge (the plain commit comes later)

    @classmethod
    def g(cls, *a):
        return subprocess.run(["git", "-C", cls.origin, *a], check=True, capture_output=True, text=True).stdout.strip()

    @classmethod
    def commit(cls, m):
        cls.g("add", "-A"); cls.g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", m)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for f in (self.args, os.path.join(self.q, "logs", "main-watch.log")):
            if os.path.exists(f): os.remove(f)
        shutil.rmtree(os.path.join(self.q, "registers-stale"), ignore_errors=True)
        self.g("update-ref", "refs/heads/main", self.reg)

    def runs(self, ci_status, ci_conclusion="", sha=None):
        sha = sha or self.reg
        specs = [("CI", ci_status, ci_conclusion, sha), ("CI", "completed", "success", "ee" * 20),
                 ("Bark workflow verification", "completed", "success", sha), ("Bloom static quality", "completed", "success", sha)]
        return json.dumps([{"databaseId": 700 + i, "name": n, "status": st, "conclusion": c, "headSha": h, "createdAt": "2026-12-16T12:00:00Z",
                            "url": "https://github.com/o/r/actions/runs/%d" % (700 + i)} for i, (n, st, c, h) in enumerate(specs)])

    def watch(self, output, head=None):
        put(os.path.join(self.tmp, "gh.out"), output)
        put(os.path.join(self.bin, "gh"), '#!/bin/bash\nif [ "$1 $2" = "run view" ]; then echo %s; exit 0; fi\ncat %s\n'
            % (head or self.reg, os.path.join(self.tmp, "gh.out")))
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        subprocess.run(["bash", os.path.join(ROOT, "hooks", "main-watch.sh")], timeout=60, capture_output=True,
                       env=dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], MAIN_WATCH_Q=self.q, REGSTALE_CHECKOUT=self.src))

    def started(self, wait=3.0):
        """The argument lines the fake registers-stale.sh got (it runs in the background: wait for it, or wait=0 for none)."""
        end = time.time() + wait
        while time.time() < end and not os.path.exists(self.args): time.sleep(0.05)
        time.sleep(0.2)
        return get(self.args).splitlines() if os.path.exists(self.args) else []

    def log(self):
        p = os.path.join(self.q, "logs", "main-watch.log")
        return get(p) if os.path.exists(p) else ""

    def hold_lock(self):
        d = os.path.join(self.q, "registers-stale"); os.makedirs(d, exist_ok=True)
        fd = open(os.path.join(d, ".lock"), "w"); fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def test_ci_running_on_a_registers_merge_starts_the_proof_once(self):
        for status in ("in_progress", "queued"):
            with self.subTest(status=status):
                self.setUp()
                self.watch(self.runs(status))
                self.assertEqual(self.started(), ["--prove " + self.reg])
                self.assertEqual(self.log().count("registers-stale proof started for " + self.reg), 1, self.log())
                self.assertFalse(os.path.exists(os.path.join(self.q, "MAIN-RED")))

    def test_no_second_start_while_the_lock_is_held(self):
        fd = self.hold_lock()
        try:
            self.watch(self.runs("in_progress")); self.watch(self.runs("in_progress"))
        finally: fd.close()
        self.assertEqual(self.started(wait=0.5), []); self.assertNotIn("started", self.log())

    def test_no_start_when_the_merge_did_not_touch_registers(self):
        self.g("update-ref", "refs/heads/main", self.plain)
        self.watch(self.runs("in_progress", sha=self.plain))
        self.assertEqual(self.started(wait=0.5), []); self.assertNotIn("started", self.log())

    def test_no_start_when_ci_on_the_tip_is_finished(self):
        self.watch(self.runs("completed", "success"))
        self.assertEqual(self.started(wait=0.5), [])

    def test_no_start_when_the_run_is_not_on_origin_mains_tip(self):
        self.g("update-ref", "refs/heads/main", self.plain)   # main moved on; the running CI is for the older registers merge
        self.watch(self.runs("in_progress", sha=self.reg))
        self.assertEqual(self.started(wait=0.5), [])

    def test_no_start_with_a_proof_or_a_verdict(self):
        for ext in (".proof", ".verdict"):
            with self.subTest(ext=ext):
                self.setUp()
                d = os.path.join(self.q, "registers-stale"); os.makedirs(d, exist_ok=True); put(os.path.join(d, self.reg + ext), "x\n")
                self.watch(self.runs("in_progress"))
                self.assertEqual(self.started(wait=0.5), [])

    def test_failed_ci_verification_is_not_restarted_while_the_lock_is_held(self):
        red = self.runs("completed", "failure")
        fd = self.hold_lock()
        try: self.watch(red); self.watch(red)
        finally: fd.close()
        self.assertEqual(self.started(wait=0.5), [])
        self.assertNotIn("verification started", self.log())
        self.assertTrue(os.path.exists(os.path.join(self.q, "MAIN-RED")), "no verdict yet is still RED")
        self.watch(red)   # the lock is free: one start, one log line
        self.assertEqual(self.started(), ["700 " + self.reg])
        self.assertEqual(self.log().count("verification started"), 1)


if __name__ == "__main__":
    unittest.main()
