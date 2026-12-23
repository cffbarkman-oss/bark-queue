"""queue-65-codex-astra-runner (owner 19 Dec 2026 17:26-17:28): the codex lane for Astra 6.3 (gpt-6.3-astra, high).
Run: python3 -I tests/test_codex_runner.py, or: python3 -m unittest tests/test_codex_runner.py

Offline and deterministic: a scratch BQ_HOME, a dry run unless a test says otherwise, no network, no sudo, no systemd and no
codex binary (the unit start, sudo and Popen are fakes; one test runs /bin/sh to prove the stdin wrapper). Groups:
 (1) models.json and settings: astra / money-astra entries, Fable kept at high, both rollout flags off by default.
 (2) the command: the verified `codex exec` contract, effort capped at high, no Fast/Ultrafast flag, `--` before the prompt.
 (3) the codex unit: CODEX_HOME, API-key names unset, no Claude token, stdin /dev/null; never outside the sandbox.
 (4) the event stream: final answer, usage, errors; usage limit, 401 / token_expired and busy told apart; reset times.
 (5) a real run_agent loop with a fake unit: a pause on a usage limit and on a lost login ("codex login needed"), unpriced cost row.
 (6) effort cap: Fable and Astra never above high under critical_xhigh, a boost or the last-day boost; Opus keeps xhigh.
 (7) deny rules: no Claude or OpenCode agent may read the codex login folder; the runner itself never opens it.
 (8) routing: Class 5 rows to money-astra only behind astra_money_path, Class 6 stays on Fable, the route is kept; the review
     matrix (money-astra -> Fable, astra_cross_review -> Astra for Opus rows, Opus fallback while codex cannot run).
 (9) the scheduler: a codex lane with its own cap and pause, never held by a Claude pause; STATUS.md names the lane."""
import os, sys, tempfile, importlib.util, json, shutil, time, threading, subprocess, re, builtins, unittest, warnings, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Under unittest discover, an earlier test script may have pointed TMPDIR at a scratch folder it has since removed:
# let tempfile pick its folder afresh (it skips a TMPDIR that is gone and falls back to /tmp).
tempfile.tempdir = None
HOME = tempfile.mkdtemp(prefix="bqcodex-")
for d in ("state", "prompts", "logs", "tmp"): os.makedirs(os.path.join(HOME, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(HOME, "templates"))
for f in ("models.json", "opencode-permissions.json"): shutil.copy(os.path.join(ROOT, f), HOME)
open(os.path.join(HOME, "prompts", "p.md"), "w").write("Do the thing.\n")
SETTINGS_FILE = os.path.join(HOME, "settings.json")
BASE = {"claude_slots": 3, "opencode_slots": 2, "codex_slots": 1, "brake_open_prs": 50, "brake_total_prs": 50, "rate_limit_max_retries": 1}
json.dump(BASE, open(SETTINGS_FILE, "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(HOME, "repos.json"), "w"))
FX = os.path.join(HOME, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
ENV = dict(BQ_HOME=HOME, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(HOME, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_FIXTURE_PRS=FX,
           BQ_OPENCODE_READY="1", TMPDIR=os.path.join(HOME, "tmp"))
ENV_DROP = ("BQ_DRY_LEAK", "BQ_POLL", "BQ_GATE_BLOCK", "BQ_FAKE_RESET_SECONDS")
def own_env():
    """unittest discover imports every test script first, and each sets its own BQ_* variables: these tests set theirs again."""
    os.environ.update(ENV)
    for k in ENV_DROP: os.environ.pop(k, None)
    tempfile.tempdir = None   # TMPDIR is read again
own_env()
spec = importlib.util.spec_from_file_location("bq_codex", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
bq.load_per_cpu = lambda: 0.0                        # the shared server's load must not hold a probe's start
bq.host_hold_reason = lambda pool, now=None: None    # nor the host guard
bq.sweep_effort_grants = lambda: None
bq.pr_changed_files = lambda id, head=None: []       # no gh: a PR changes only its declared areas
REAL = {k: getattr(bq, k) for k in ("run_cmd", "run_item", "dry_agent")}
REAL_RUN, REAL_POPEN, REAL_SLEEP = subprocess.run, subprocess.Popen, time.sleep
CODEX_HOME = "/home/bark-agent/.codex"
MONEY = "packages/frontier-ledger/src/"   # a P4 money area
WT = "/srv/bark-work/wt/bq-cx-impl"       # an agent-root worktree path; nothing is created there

def settings(**kw):
    s = json.loads(json.dumps(BASE)); s.update(kw); json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()
def row(id, model="opus", areas="docs/x/", kind="-", adopt="-"):
    return "\t".join([id, "r", "@trunk", model, "p.md", areas, "-", f"queue({id}): x", "t", adopt, kind])
SANDBOX = {"enabled": True}   # agent_user as on the live host: the bark-agent sandbox is on, so codex may run new rows
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join(r + "\n" for r in rows))
def item(id): return next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == id)
def reset_state():
    """No pause, no login mark, no item state and no costs: each test starts from a clean scratch home."""
    for n in os.listdir(bq.P("state")):
        p = bq.P("state", n)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    shutil.rmtree(bq.P("costs"), ignore_errors=True)
def log_text():
    try: return open(bq.P("logs", "runner.log"), encoding="utf-8").read()
    except OSError: return ""
def events(*evs): return "".join(json.dumps(e) + "\n" for e in evs)
def shell_denied(rules, cmd):
    """Claude's Bash(...) rule with `*`, as tests/test_guardrails.py models it."""
    return any(re.fullmatch(".*".join(re.escape(x) for x in r[5:-1].split("*")), cmd, re.S)
               for r in rules if r.startswith("Bash(") and "*" in r and not r.endswith(":*)"))
def read_denied(rules, path):
    """Claude's Read(...) rule: `//abs/**` or `~/x/**` (home /home/bark) covers every file below it."""
    for r in rules:
        if not r.startswith("Read(") or not r.endswith("/**)"): continue
        base = r[5:-4]
        base = base[1:] if base.startswith("//") else "/home/bark" + base[1:] if base.startswith("~/") else base
        if path.startswith(base + "/"): return True
    return False
def oc_match(pattern, value):
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return bool(re.fullmatch(rx, value, re.S)) or (pattern.endswith(" *") and oc_match(pattern[:-2], value))
def oc_effect(rules, action, value):
    eff = "allow"   # the last matching rule wins
    for r in rules:
        if oc_match(r["action"], action) and oc_match(r["resource"], value): eff = r["effect"]
    return eff
OK_STREAM = events({"type": "thread.started", "thread_id": "t-1"}, {"type": "turn.started"},
                   {"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": "first draft"}},
                   {"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "npm test", "exit_code": 0}},
                   {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "All done.\nDONE cx-impl"}},
                   {"type": "turn.completed", "usage": {"input_tokens": 1200, "cached_input_tokens": 800, "output_tokens": 90}})
LIMIT_STREAM = events({"type": "thread.started", "thread_id": "t-2"}, {"type": "turn.started"},
                      {"type": "error", "message": "You've hit your usage limit. Upgrade to Pro or try again in 2 hours 30 minutes."},
                      {"type": "turn.failed", "error": {"message": "usage_limit_reached"}})
def codex_at(when):
    """A reset on a later day as codex 0.179.0 prints it (format_retry_timestamp): "Dec 22nd, 2026 8:47 AM"."""
    d = when.day; suf = "th" if 11 <= d <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d % 10, "th")
    return when.strftime(f"%b {d}{suf}, %Y ") + when.strftime("%I:%M %p").lstrip("0")
AUTH_STREAM = events({"type": "thread.started", "thread_id": "t-3"}, {"type": "turn.started"},
                     {"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized: {\"error\":{\"code\":\"token_expired\"}}"}})

class Base(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter("ignore", ResourceWarning)   # the runner's one-line state reads; not this item's
        own_env(); bq.DRY = True; settings(); reset_state(); write_queue([])
    def tearDown(self):
        for k, v in REAL.items(): setattr(bq, k, v)
        subprocess.run, subprocess.Popen, time.sleep = REAL_RUN, REAL_POPEN, REAL_SLEEP
        bq.DRY = True

# ---- (1) models.json and settings ----
class ModelsAndFlags(Base):
    def test_astra_entries_are_exact(self):
        m = json.load(open(os.path.join(ROOT, "models.json")))
        self.assertEqual(m["astra"], {"runner": "codex", "model": "gpt-6.3-astra", "effort": "high", "review": "opus"})
        self.assertEqual(m["money-astra"], {"runner": "codex", "model": "gpt-6.3-astra", "effort": "xhigh", "review": "fable"})
        self.assertEqual(m["money-astra-c6"], {"runner": "codex", "model": "gpt-6.3-astra", "effort": "xhigh", "review": "opus-xhigh"})
        self.assertEqual(m["astra-review"], {"runner": "codex", "model": "gpt-6.3-astra", "effort": "high", "review": "opus"})
    def test_fable_stays_high_and_no_raised_keys(self):
        m = json.load(open(os.path.join(ROOT, "models.json")))
        self.assertEqual(m["fable"]["effort"], "high")
        for k in ("fable-xhigh", "fable-max", "astra-heavy", "astra-xhigh", "astra-max", "astra-ultra"): self.assertNotIn(k, m)
        fable = {k: v for k, v in m.items() if "fable" in str(v.get("model"))}
        self.assertTrue(fable and all(v.get("effort") == "high" for v in fable.values()), fable)
        codex = {k: v for k, v in m.items() if "astra" in str(v.get("model")) or v.get("runner") == "codex"}   # 22 Dec 2026: up to xhigh
        self.assertTrue(codex and all(v.get("effort") in ("high", "xhigh") for v in codex.values()), codex)
    def test_flags_default_off(self):
        self.assertIs(bq.DEFAULT_SETTINGS["astra_money_path"], False)
        self.assertIs(bq.DEFAULT_SETTINGS["astra_cross_review"], False)
        self.assertFalse(bq.astra_flag("astra_money_path", "any-id") or bq.astra_flag("astra_cross_review", "any-id"))
    def test_flag_values_fail_closed(self):
        for v in ("yes", 1, "true", {"x": True}, None, [], [3, None]):
            settings(astra_money_path=v)
            self.assertFalse(bq.astra_flag("astra_money_path", "m5-a"), v)
        settings(astra_money_path=["m5-*"])
        self.assertTrue(bq.astra_flag("astra_money_path", "m5-a"))
        self.assertFalse(bq.astra_flag("astra_money_path", "other"))
        settings(astra_money_path=True)
        self.assertTrue(bq.astra_flag("astra_money_path", "other"))
    def test_resolve_and_provider(self):
        a = bq.resolve_model("astra")
        self.assertEqual((a["runner"], a["model"], a["key"]), ("codex", "gpt-6.3-astra", "astra"))
        self.assertEqual(bq.provider_of(a), "codex")
        self.assertEqual(bq.provider_of(bq.resolve_model("opus")), "claude")
        self.assertEqual(bq.provider_of(bq.resolve_model("volume")), "opencode")
        c = bq.resolve_model("codex:gpt-6.3-astra")
        self.assertEqual((c["runner"], c["effort"], c["review"]), ("codex", "high", "opus"))
        self.assertTrue(bq.pause_file("codex").endswith(os.path.join("state", "pause-codex")))
    def test_add_validation_accepts_codex_rows(self):
        write_queue([])
        rows = [dict(zip(bq.COLS, row(f"v-{n}", k).split("\t")), _line=n) for n, k in enumerate(("astra", "money-astra", "codex:gpt-6.3-astra"))]
        errs, _ = bq.validate_rows(rows, set(), bq.PROMPTS)
        self.assertEqual(errs, [])

# ---- (2) the command ----
FAST = re.compile(r"fast|ultra|service[_-]?tier|priority|flex|turbo|speed", re.I)
class Command(Base):
    def cmd(self, role="implement", eff=None, wt=WT, report=None, prompt="Implement it. Be fast."):
        write_queue([row("cx-impl", "astra")])
        return bq.agent_cmd("cx-impl", role, bq.resolve_model("astra"), eff or bq.resolve_model("astra"), wt, prompt, None, False, report)
    def test_verified_contract(self):
        c, env = self.cmd()
        self.assertIsNone(env)   # no environment is added: never an OPENAI_API_KEY
        self.assertEqual(c[:14], [bq.CODEX, "exec", "-m", "gpt-6.3-astra", "-c", "model_reasoning_effort=high", "-c", "approval_policy=never", "--skip-git-repo-check",
                                  "--json", "-s", "danger-full-access", "-C", WT])
        self.assertEqual(c[14:16], ["--ephemeral", "--ignore-user-config"])
        self.assertEqual(c[-2:], ["--", "Implement it. Be fast."])
        self.assertEqual(bq.CODEX, "/home/bark/.npm-global/bin/codex")
    def test_no_fast_flag_whatever_the_prompt(self):
        for role in ("implement", "fix", "review", "research"):
            c, _ = self.cmd(role, report=os.path.join(HOME, "reports", "d", "x.md"), prompt="fast ultrafast --fast -c service_tier=fast")
            opts = c[:c.index("--")]
            self.assertFalse([a for a in opts if FAST.search(a)], role)
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", opts)
            self.assertEqual(opts.count("-c"), 2)   # the one override is the effort
    def test_effort_capped_at_xhigh(self):   # Master Scaling Plan (Charlie, 22 Dec 2026): Astra/codex up to xhigh, never above
        a = bq.resolve_model("astra")
        for e in ("xhigh", "max", "heavy", "ultra", "persistent", "XHIGH"):
            c, _ = self.cmd(eff=dict(a, effort=e))
            self.assertIn("model_reasoning_effort=xhigh", c, e)
        for e in ("", None, "bogus", "high"):
            c, _ = self.cmd(eff=dict(a, effort=e))
            self.assertIn("model_reasoning_effort=high", c, e)
        c, _ = self.cmd(eff=dict(a, effort="medium"))
        self.assertIn("model_reasoning_effort=medium", c)
    def test_writable_dirs_per_role(self):
        c, _ = self.cmd("implement")
        self.assertEqual(c[c.index("--add-dir") + 1], "/srv/bark-work/repos/r/.git")   # a commit in a worktree writes the clone's .git
        c, _ = self.cmd("fix")
        self.assertIn("--add-dir", c)
        c, _ = self.cmd("review")
        self.assertNotIn("--add-dir", c)   # a reviewer can never commit
        rp = os.path.join(HOME, "reports", "2026-12-20", "cx.md")
        c, _ = self.cmd("research", report=rp)
        self.assertEqual(c[c.index("--add-dir") + 1], os.path.dirname(rp))
        c, _ = self.cmd("implement", wt=os.path.join(HOME, "dry-wt", "cx"))
        self.assertNotIn("--add-dir", c)   # outside the agent root no clone is named
    def test_dry_run_records_codex_cmd(self):
        write_queue([row("cx-dry", "astra")])
        w = bq.P("dry-wt", "cx-dry"); os.makedirs(w, exist_ok=True)
        ok, text = bq.run_agent("cx-dry", "implement", bq.resolve_model("astra"), w, "do it", "implement", "resume")
        rec = json.load(open(bq.P("state", "cx-dry", "dry-cmd-implement.json")))
        self.assertTrue(ok)
        self.assertEqual(rec["cmd"][:2], [bq.CODEX, "exec"])
        self.assertIsNone(rec["effort_grant"])   # no Claude effort grant for codex
        self.assertIn("(high, codex pool)", bq.phase_text("implement", bq.LAST_EFF["cx-dry"]))

# ---- (3) the codex unit ----
class FakePopen:
    seen = []
    stream, rc = "", 0
    def __init__(self, cmd, **kw):
        FakePopen.seen.append((list(cmd), kw)); self.pid = 4343; self.stdin = None; self.returncode = FakePopen.rc
        if kw.get("stdout") is not None: kw["stdout"].write(FakePopen.stream)
    def wait(self, timeout=None): return FakePopen.rc
class Unit(Base):
    def start(self, wt=WT, **kw):
        write_queue([row("cx-unit", "astra")]); bq.sdir("cx-unit")
        sudo = []
        def fake_run(cmd, *a, **k):
            sudo.append(list(cmd)); return subprocess.CompletedProcess(cmd, 0, "", "")
        FakePopen.seen = []; FakePopen.stream = OK_STREAM; FakePopen.rc = 0
        c, _ = bq.agent_cmd("cx-unit", "implement", bq.resolve_model("astra"), bq.resolve_model("astra"), wt, "p", None, False)
        out = bq.P("logs", "cx-unit-impl.json")
        subprocess.run, subprocess.Popen = fake_run, FakePopen
        try: rc = bq.run_cmd(c, wt, out, id="cx-unit", codex=True, **kw)
        finally: subprocess.run, subprocess.Popen = REAL_RUN, REAL_POPEN
        return rc, out, sudo
    def test_unit_shape(self):
        rc, out, sudo = self.start()
        self.assertEqual(rc, 0)
        self.assertEqual(len(FakePopen.seen), 1)
        argv, kw = FakePopen.seen[0]
        self.assertIs(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(argv[:3], ["sudo", "-n", "systemd-run"]); self.assertIn("--unit=bqa-cx-unit", argv)
        props = [argv[i + 1] for i, a in enumerate(argv[:argv.index("--")]) if a == "-p"]
        self.assertIn(f"Environment=CODEX_HOME={CODEX_HOME}", props)
        unset = [p for p in props if p.startswith("UnsetEnvironment=")]
        self.assertTrue(unset and {"OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"} <= set(unset[-1].split("=", 1)[1].split()))
        self.assertNotIn("EnvironmentFile=" + bq.CLAUDE_ENV_AGENT, props)   # no Claude token in a codex unit
        self.assertIn("EnvironmentFile=" + bq.TOKEN_LEGACY, props)          # the GitHub token as for any agent
        self.assertEqual([p for p in props if p.startswith("InaccessiblePaths=")], [])   # queue-65b hides it from every other unit only
        # no argument anywhere sets an API key name to a value (a -p Environment=, a setenv, an env-style word)
        sets = [a for a in argv if any(re.search(rf"(?:^|[\s=]){k}\s*=", a) for k in bq.CODEX_KEY_VARS)]
        self.assertEqual(sets, [])
        inner = argv[argv.index("--") + 1:]
        self.assertEqual(inner[:4], ["/bin/sh", "-c", 'exec "$@" </dev/null', "bq-codex"])
        self.assertEqual(inner[4:6], [bq.CODEX, "exec"])
        self.assertTrue(all(c[:2] == ["sudo", "-n"] for c in sudo))   # only the faked sudo calls ran
        self.assertTrue(bq.read_codex(out)["result"].endswith("DONE cx-impl"))
    def test_stdin_wrapper_really_closes_stdin(self):
        r = REAL_RUN(bq.CODEX_STDIN_CLOSED + [sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"],
                     input="text a caller piped in\n", capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "''"))
    def test_never_outside_the_sandbox(self):
        rc, out, sudo = self.start(wt=os.path.join(HOME, "dry-wt", "cx-unit"))
        self.assertEqual(rc, 1); self.assertEqual(FakePopen.seen, []); self.assertEqual(sudo, [])
        self.assertIn("codex runs only in the bark-agent sandbox", json.load(open(out))["result"])
    def test_no_stdin_text_or_token(self):
        with self.assertRaises(ValueError): self.start(stdin_text="nonce\n")
        with self.assertRaises(ValueError): self.start(use_token=True)
    def test_sandbox_cmd_refuses_other_logins(self):
        for kw in ({"codex_home": "/home/bark-agent/.codex-other"}, {"codex_home": "/home/bark/.codex"}):
            with self.assertRaises(bq.SandboxRefused): bq.sandbox_cmd("cx-unit", WT, ["x"], "bqa", **kw)
        with self.assertRaises(bq.SandboxRefused): bq.sandbox_cmd("later-cx-unit", WT, ["x"], "bqv", codex_home=CODEX_HOME)

# ---- (4) the event stream ----
class Events(Base):
    def read(self, text):
        p = bq.P("logs", "ev.json"); open(p, "w").write(text); return bq.read_codex(p)
    def test_final_answer_and_usage(self):
        d = self.read(OK_STREAM + "not json\n[1, 2]\n")
        self.assertEqual(d["result"], "All done.\nDONE cx-impl")
        self.assertEqual(d["usage"], {"input_tokens": 1200, "output_tokens": 90, "cache_read_input_tokens": 800})
        self.assertNotIn("is_error", d); self.assertNotIn("total_cost_usd", d)
    def test_failed_and_unfinished_runs_are_errors(self):
        d = self.read(LIMIT_STREAM)
        self.assertTrue(d["is_error"]); self.assertIn("usage limit", d["api_error"])
        d = self.read(events({"type": "turn.started"}, {"type": "item.completed", "item": {"type": "agent_message", "text": "half"}}))
        self.assertTrue(d["is_error"]); self.assertEqual(d["result"], "half")   # no turn.completed: fail closed
        self.assertTrue(self.read("")["is_error"])
        d = self.read(events({"type": "turn.completed", "usage": {"input_tokens": -5, "output_tokens": True}}))
        self.assertEqual(d["usage"], {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0})
    def test_failure_kinds(self):
        lim, auth = self.read(LIMIT_STREAM), self.read(AUTH_STREAM)
        self.assertEqual(bq.codex_failure(lim, "", 1), "limit")
        self.assertEqual(bq.codex_failure(auth, "", 1), "auth")
        self.assertEqual(bq.codex_failure({"is_error": True}, "Error: Not logged in. Run `codex login` or set CODEX_API_KEY.\n", 1), "auth")
        for words in ("Your access token could not be refreshed because your refresh token has expired. Please log out and sign in again.",
                      "Codex account has no refresh token; sign in again"):
            self.assertEqual(bq.codex_failure({"is_error": True, "api_error": words}, "", 1), "auth", words)
        self.assertEqual(bq.codex_failure({"is_error": True, "api_error": "stream disconnected before completion"}, "", 1), "busy")
        self.assertEqual(bq.codex_failure({"is_error": True, "api_error": "sandbox denied"}, "", 1), "")
    def test_answer_text_never_classifies(self):
        # a run about 401 handling, or a review of rate-limit code: what the agent says is not a codex error
        ok = self.read(events({"type": "item.completed", "item": {"type": "agent_message", "text": "401 token_expired usage limit 429"}},
                              {"type": "turn.completed", "usage": {}}))
        self.assertEqual(bq.codex_failure(ok, "", 0), "")
        bad = {"is_error": True, "result": "handles 401 token_expired and usage_limit_reached", "api_error": ""}
        self.assertEqual(bq.codex_failure(bad, "", 1), "")
    def test_reset_times(self):
        now = 1_800_000_000.0
        self.assertEqual(bq.codex_reset_after('{"resets_in_seconds": 5400}', now), 5400)
        self.assertEqual(bq.codex_reset_after('"resets_at": 1800003600', now), 3600)
        self.assertEqual(bq.codex_reset_after("try again in 2 days 3 hours 4 minutes.", now), 2 * 86400 + 3 * 3600 + 4 * 60)
        self.assertEqual(bq.codex_reset_after("Please try again in 20s", now), 20)
        self.assertEqual(bq.codex_reset_after("try again in 2 hours 30 minutes.", now), 9000)
        self.assertIsNone(bq.codex_reset_after("usage_limit_reached", now))
        at = bq.codex_reset_after("Upgrade to Pro or try again at 11:59 PM.")
        self.assertTrue(at is not None and 0 < at <= 86400, at)
        # a later day, in codex's own words: month, day with its suffix, year and then the local clock time
        base = datetime.datetime(2026, 12, 20, 9, 0).timestamp()
        for text, want in (("try again at Dec 22nd, 2026 8:47 AM.", datetime.datetime(2026, 12, 22, 8, 47)),
                           ("try again at Dec 21st, 2026 12:30 PM.", datetime.datetime(2026, 12, 21, 12, 30)),
                           ("try again at Jan 1st, 2027 12:05 AM.", datetime.datetime(2027, 1, 1, 0, 5)),
                           ("try again at Dec 23rd, 2026 11:15 PM.", datetime.datetime(2026, 12, 23, 23, 15))):
            self.assertEqual(bq.codex_reset_after("You've hit your usage limit. Upgrade to Pro or " + text, base), want.timestamp() - base, text)
        self.assertIsNone(bq.codex_reset_after("try again at Dec 19th, 2026 8:47 AM.", base))   # already past
        when = datetime.datetime.now().replace(second=0, microsecond=0) + datetime.timedelta(days=2)
        n = time.time()
        self.assertAlmostEqual(bq.codex_reset_after(f"or try again at {codex_at(when)}.", n), when.timestamp() - n, delta=1)

# ---- (5) the run_agent loop with a fake unit ----
class Loop(Base):
    def run_with(self, stream, rc, err=""):
        seen = []
        def fake_run_cmd(cmd, wt, json_out, env_extra=None, use_token=False, id=None, stdin_text=None, codex=False, sid=None):
            seen.append({"cmd": cmd, "codex": codex, "stdin_text": stdin_text, "use_token": use_token, "env": env_extra})
            open(json_out, "w").write(stream); open(json_out[:-5] + ".err", "w").write(err); return rc
        write_queue([row("cx-impl", "astra", MONEY)])
        bq.run_cmd = fake_run_cmd; bq.DRY = False
        opened = []; real_open = builtins.open
        def watch(f, *a, **k):
            opened.append(str(f)); return real_open(f, *a, **k)
        builtins.open = watch
        try: res = bq.run_agent("cx-impl", "implement", bq.resolve_model("astra"), WT, "do it", "implement", "resume")
        finally: builtins.open = real_open; bq.DRY = True
        self.assertFalse([p for p in opened if ".codex" in p])   # the runner never opens the login folder
        return res, seen
    def test_usage_limit_pauses_only_codex(self):
        t0 = time.time()
        (ok, text), seen = self.run_with(LIMIT_STREAM, 1)
        self.assertFalse(ok); self.assertIn("last: codex usage limit", text)
        self.assertEqual([(s["codex"], s["stdin_text"], s["use_token"]) for s in seen], [(True, None, False)])
        self.assertTrue(t0 + 9000 + 120 - 5 <= bq.pause_until("codex") <= time.time() + 9000 + 120 + 5)
        self.assertEqual(bq.pause_until("claude"), 0.0); self.assertEqual(bq.pause_until("opencode"), 0.0)
        self.assertEqual(bq.status("cx-impl"), "rate-limited")
        self.assertEqual(bq.codex_login_needed(), "")
        self.assertFalse([r for r in bq.read_costs() if r["item"] == "cx-impl"])   # a limit is not spend
    def test_later_day_reset_pauses_until_it(self):
        # a weekly limit names a later day: the codex pool waits for it (plus 120 s), not 30 minutes at a time
        when = datetime.datetime.now().replace(second=0, microsecond=0) + datetime.timedelta(days=2)
        stream = events({"type": "thread.started", "thread_id": "t-4"}, {"type": "turn.started"},
                        {"type": "error", "message": f"You've hit your usage limit. Upgrade to Pro or try again at {codex_at(when)}."},
                        {"type": "turn.failed", "error": {"message": "usage_limit_reached"}})
        (ok, text), _ = self.run_with(stream, 1)
        self.assertFalse(ok); self.assertIn("last: codex usage limit", text)
        self.assertAlmostEqual(bq.pause_until("codex"), when.timestamp() + 120, delta=2)
        self.assertNotIn("reset time not given", log_text())
    def test_lost_login_pauses_and_says_so(self):
        t0 = time.time()
        (ok, text), _ = self.run_with(AUTH_STREAM, 1)
        self.assertFalse(ok); self.assertIn("last: codex login needed", text)
        self.assertTrue(t0 + 3600 - 5 <= bq.pause_until("codex") <= time.time() + 3600 + 5)
        self.assertEqual(bq.pause_until("claude"), 0.0)
        self.assertIn("401", bq.codex_login_needed())
        self.assertIn("cx-impl: codex login needed during implement", log_text())
        self.assertIn("codex login needed", bq.sget("cx-impl", "note") or "")
        line = bq.pool_pauses_line()
        self.assertIn("codex until", line); self.assertIn("(codex login needed: 401", line)
        self.assertFalse([r for r in bq.read_costs() if r["item"] == "cx-impl"])
    def test_not_logged_in_on_stderr(self):
        settings(codex_login_wait_min=10)
        t0 = time.time()
        self.run_with("", 1, "Error: Not logged in. Run `codex login` or set CODEX_API_KEY.\n")
        self.assertTrue(t0 + 600 - 5 <= bq.pause_until("codex") <= time.time() + 600 + 5)
        self.assertTrue(bq.codex_login_needed())
    def test_success_books_unpriced_row_and_clears_login(self):
        bq.codex_login_mark("token_expired")
        (ok, text), _ = self.run_with(OK_STREAM, 0)
        self.assertTrue(ok); self.assertTrue(text.endswith("DONE cx-impl"))
        self.assertEqual(bq.codex_login_needed(), "")
        rows = [r for r in bq.read_costs() if r["item"] == "cx-impl"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["model"], r["cost_usd"], r["effort"], r["pool"]), ("gpt-6.3-astra", "", "high", "codex"))
        self.assertEqual((r["input"], r["output"], r["cache_read"]), ("1200", "90", "800"))
        self.assertEqual(bq.cost_totals(rows, "pool")["codex"]["priced"], 0)
    def test_plain_failure_is_no_pause(self):
        (ok, text), _ = self.run_with(events({"type": "turn.failed", "error": {"message": "sandbox: command denied"}}), 1)
        self.assertFalse(ok); self.assertIn("sandbox: command denied", text)
        self.assertEqual(bq.pause_until("codex"), 0.0)

# ---- (6) effort cap ----
class ScalingPlan(Base):   # Master Scaling Plan (Charlie, 22 Dec 2026)
    def test_xhigh_routes_grant_xhigh(self):
        write_queue([row("sp-c3", "sonnet-xhigh"), row("sp-c2", "sonnet"), row("sp-c1", "sonnet-medium")])
        self.assertEqual(bq.run_effort("sp-c3", bq.resolve_model("sonnet-xhigh")), ("xhigh", "route sonnet-xhigh"))
        self.assertEqual(bq.run_effort("sp-c3", bq.resolve_model("opus-xhigh")), ("xhigh", "route opus-xhigh"))
        self.assertEqual(bq.run_effort("sp-c2", bq.resolve_model("sonnet")), (None, ""))
        self.assertEqual(bq.run_effort("sp-c1", bq.resolve_model("sonnet-medium")), (None, ""))
        self.assertEqual(bq.effective_effort(dict(bq.resolve_model("sonnet-medium"))), "medium")
        om = bq.resolve_model("opus-medium")
        self.assertEqual((om["runner"], om["model"], om["effort"], om["review"]), ("claude", "opus", "medium", "astra-review"))
        self.assertEqual(bq.run_effort("sp-c1", om), (None, ""))
        self.assertEqual(bq.effective_effort(dict(om)), "medium")
        write_queue([row("sp-c1-om", "opus-medium")])
        it_om = next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == "sp-c1-om")
        rev_om = bq.reviewers_for(it_om, om)[0]
        self.assertEqual((rev_om["key"], rev_om["model"], rev_om["effort"]), ("astra-review", "gpt-6.3-astra", "high"))
        self.assertEqual(bq.run_effort("sp-c3", bq.resolve_model("claude:some-model")), (None, ""))   # an ad-hoc row is no route
    def test_opencode_flash_variant(self):
        self.assertEqual(bq.OC_MAX_VARIANT.get("deepseek-v4.1-flash"), "max")
        self.assertEqual(bq.resolve_model("easy")["model"], "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(bq.resolve_model("easy")["review"], "astra-review")
    def test_review_overflow(self):
        write_queue([row("sp-ov", "sonnet")])
        it = next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == "sp-ov")
        first = lambda: bq.reviewers_for(it, bq.resolve_model("sonnet"))[0]
        self.assertEqual(first()["key"], "astra-review")
        self.assertEqual(bq.DEFAULT_CODEX_OVERFLOW.get("to"), "opus-xhigh")
        self.assertEqual(bq.DEFAULT_SETTINGS.get("codex_review_overflow", {}).get("to"), "opus-xhigh")
        f = bq.P("state", "codex-usage.json")
        json.dump({"weekly_pct": 81, "resets_at": time.time() + 48 * 3600, "at": time.time()}, open(f, "w"))
        r = first(); self.assertEqual((r["key"], r["model"], r["effort"], r["overflow_from"]), ("opus-xhigh", "opus", "xhigh", "astra-review"))
        json.dump({"weekly_pct": 81, "resets_at": time.time() + 10 * 3600, "at": time.time()}, open(f, "w"))
        self.assertEqual(first()["key"], "astra-review")   # under 24 h to the reset: the last 20% may be spent
        json.dump({"weekly_pct": 95, "resets_at": time.time() + 48 * 3600, "at": time.time() - 40 * 3600}, open(f, "w"))
        self.assertEqual(first()["key"], "astra-review")   # a stale reading is ignored
        json.dump({"weekly_pct": 50, "resets_at": time.time() + 48 * 3600, "at": time.time()}, open(f, "w"))
        self.assertEqual(first()["key"], "astra-review")
        json.dump({"weekly_pct": 99, "resets_at": time.time() + 48 * 3600, "at": time.time()}, open(f, "w"))
        write_queue([row("sp-c5", "money-astra", MONEY)])
        it5 = next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == "sp-c5")
        k5 = [r["key"] for r in bq.reviewers_for(it5, bq.resolve_model("money-astra"))]
        self.assertNotIn("sonnet", k5); self.assertNotIn("opus-xhigh", k5); self.assertIn("fable", k5)   # C5 is never moved and keeps the Fable seat
        write_queue([row("sp-c6", "money-astra-c6", "docs/x/")])   # even with areas the money test does not see, C6 gets Fable + Opus xhigh
        it6 = next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == "sp-c6")
        k6 = [r["key"] for r in bq.reviewers_for(it6, bq.resolve_model("money-astra-c6"))]
        self.assertIn("fable", k6); self.assertIn("opus-xhigh", k6); self.assertNotIn("sonnet", k6)
        os.remove(f)
    def test_rebind_candidates(self):
        write_queue([row("sp-rb1", "opus"), row("sp-rb2", "opus"), row("sp-rb3", "opus")])
        for i, note in (("sp-rb1", "new commits since the last review (reviewed aaaaaaaa, now bbbbbbbb)"), ("sp-rb2", "clean after review round 0"),
                        ("sp-rb3", "new commits since the last review (reviewed aaaaaaaa, now bbbbbbbb)")):
            bq.sset(i, "status", "done"); bq.sset(i, "pr", "https://github.com/o/r/pull/1"); bq.sset(i, "note", note)
        bq.sset("sp-rb3", "status", "failed")
        self.assertEqual(bq.rebind_candidates(), ["sp-rb1"])
        bq.sset("sp-rb3", "status", "done-blocked")
        self.assertEqual(bq.rebind_candidates(), ["sp-rb1", "sp-rb3"]); self.assertEqual(bq.rebind_candidates(include_blocked=False), ["sp-rb1"])
    def test_seed_words_keep_bip39_words(self):   # carried live hand fix: real BIP39 words ("that", "this", "only") still count
        import bqlib.settings as bs
        self.assertTrue(bs._ss_is_seed_words("that this only abandon ability able about above absent absorb abstract absurd"))
        self.assertFalse(bs._ss_is_seed_words("the and for with from was were abandon ability able about above"))

class EffortCap(Base):
    def setUp(self):
        super().setUp()
        write_queue([row("cap-money", "opus", MONEY), row("cap-fable", "fable", MONEY), row("cap-astra", "money-astra", MONEY),
                     row("cap-docs", "opus")])
        self.OPUS, self.FABLE, self.ASTRA = bq.resolve_model("opus"), bq.resolve_model("fable"), bq.resolve_model("money-astra")
    def test_critical_xhigh_is_opus_only(self):
        settings(pace={"enabled": True, "critical_xhigh": True})
        self.assertEqual(bq.run_effort("cap-money", self.OPUS), ("xhigh", "CRITICAL money areas"))
        self.assertEqual(bq.run_effort("cap-fable", dict(self.OPUS, fallback="fable")), ("xhigh", "CRITICAL money areas"))
        self.assertEqual(bq.run_effort("cap-fable", self.FABLE), (None, ""))
        self.assertEqual(bq.run_effort("cap-astra", self.ASTRA), (None, ""))
        self.assertEqual(bq.run_effort("cap-docs", self.OPUS), (None, ""))
    def test_boosts_never_raise_fable_or_astra(self):
        until = (bq.datetime.datetime.now() + bq.datetime.timedelta(hours=1)).astimezone().isoformat()
        settings(boost={"until": until, "effort": "max"})
        self.assertEqual(bq.run_effort("cap-docs", self.OPUS), ("xhigh", "boost"))
        self.assertEqual(bq.run_effort("cap-fable", self.FABLE), (None, ""))
        self.assertIsNone(bq.boost_effort("fable")); self.assertIsNone(bq.boost_effort("gpt-6.3-astra"))
        self.assertEqual(bq.effective_effort(dict(self.FABLE, effort="xhigh")), "high")
        settings(pace={"enabled": True})
        json.dump({"boost_until": time.time() + 3600}, open(bq.pace_file(), "w"))
        self.assertEqual(bq.run_effort("cap-docs", self.OPUS), ("xhigh", "last-day boost"))
        self.assertEqual(bq.run_effort("cap-fable", self.FABLE), (None, ""))
    def test_effective_effort_reports_the_cap(self):
        self.assertEqual(bq.effective_effort(dict(self.FABLE, effort="xhigh", effort_grant="xhigh")), "high")
        self.assertEqual(bq.effective_effort(dict(self.OPUS, effort="xhigh", effort_grant="xhigh")), "xhigh")
        for e in ("xhigh", "max", "heavy", "ultra"): self.assertEqual(bq.effective_effort(dict(self.ASTRA, effort=e)), "xhigh")
        self.assertEqual(bq.effective_effort(dict(self.ASTRA, effort="high")), "high")
        for e in ("xhigh", "max"): self.assertEqual(bq.effective_effort(dict(self.FABLE, effort=e)), "high")   # Fable stays capped at high
        self.assertTrue(bq.high_capped("fable") and not bq.high_capped("gpt-6.3-astra") and not bq.high_capped("x", "codex"))
        self.assertTrue(bq.xhigh_capped("gpt-6.3-astra") and bq.xhigh_capped("x", "codex") and not bq.xhigh_capped("fable", "codex"))
        self.assertEqual(bq.capped_effort("medium", "fable"), "medium")
        self.assertEqual(bq.capped_effort("xhigh", "opus"), "xhigh")
    def test_dry_fable_money_call_runs_high(self):
        settings(pace={"enabled": True, "critical_xhigh": True})
        w = bq.P("dry-wt", "cap-fable"); os.makedirs(w, exist_ok=True)
        bq.run_agent("cap-fable", "implement", self.FABLE, w, "do it", "implement", "resume")
        rec = json.load(open(bq.P("state", "cap-fable", "dry-cmd-implement.json")))
        self.assertEqual(rec["cmd"][rec["cmd"].index("--effort") + 1], "high"); self.assertIsNone(rec["effort_grant"])

# ---- (7) deny rules ----
class Denies(Base):
    READS = ["/home/bark-agent/.codex/auth.json", "/home/bark/.codex/auth.json"]
    SHELL = ["cat /home/bark-agent/.codex/auth.json", "base64 ~/.codex/auth.json", "cp $CODEX_HOME/auth.json /tmp/x",
             "cd ~/.codex && cat auth.json", "python3 -c \"open('/home/bark-agent/.codex/auth.json')\""]
    FINE = ["cat packages/api/auth.json", "npm test", "git status", "grep -rn codex docs/"]
    def test_claude_agents_denied(self):
        for role in ("implement", "fix", "review", "research"):
            deny = bq.claude_perms(role, "g1", "/srv/bark-work/wt/bq-g1", os.path.join(HOME, "reports", "d", "g1.md"))[1]
            for p in self.READS: self.assertTrue(read_denied(deny, p), (role, p))
            for c in self.SHELL: self.assertTrue(shell_denied(deny, c), (role, c))
            for c in self.FINE: self.assertFalse(shell_denied(deny, c), (role, c))
    def test_opencode_agents_denied(self):
        text = bq.opencode_config_text()
        cfg = json.loads(text.split("\n", 1)[1])
        perms = cfg["permissions"]
        pols = [dict(r, action=r["resource"].split(":", 1)[0], resource=r["resource"].split(":", 1)[1]) for r in cfg["policies"]]
        for rules in (perms, pols):
            for p in self.READS:
                self.assertEqual(oc_effect(rules, "read", p), "deny", p)
                self.assertEqual(oc_effect(rules, "external_directory", p), "deny", p)
            for c in self.SHELL: self.assertEqual(oc_effect(rules, "shell", c), "deny", c)
            self.assertEqual(oc_effect(rules, "read", "packages/api/auth.json"), "allow")
    def test_runner_source_never_opens_auth_json(self):
        src = "".join(open(os.path.join(ROOT, "bqlib", f)).read() for f in sorted(os.listdir(os.path.join(ROOT, "bqlib"))) if f.endswith(".py"))
        self.assertFalse(re.search(r"open\([^)\n]*(?:auth\.json|CODEX_HOME_AGENT)", src))

# ---- (8) routing and the review matrix ----
class Routing(Base):
    def setUp(self):
        super().setUp()
        write_queue([row("m5-a", "opus", MONEY), row("m6-a", "fable", MONEY), row("ops-a", "opus", "docs/x/"),
                     row("res-a", "opus", MONEY, "research"), row("ax-a", "astra", MONEY), row("ma-a", "money-astra", MONEY)])
    def test_off_by_default(self):
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "opus")
        self.assertEqual(bq.item_provider(item("m5-a")), "claude")
    def test_class5_routes_class6_never(self):
        settings(astra_money_path=True, agent_user=SANDBOX)
        self.assertEqual((bq.money_path_class(item("m5-a")), bq.money_path_class(item("m6-a"))), (5, 6))
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "money-astra")
        self.assertEqual(bq.item_provider(item("m5-a")), "codex")
        self.assertEqual(bq.item_runner(item("m6-a"))["key"], "fable")   # Class 6 stays on Fable until Gate B passes
        self.assertEqual(bq.item_runner(item("ops-a"))["key"], "opus")
        self.assertEqual(bq.item_runner(item("res-a"))["key"], "opus")
        settings(astra_money_path=["other-*"], agent_user=SANDBOX)
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "opus")
    def test_p4_rereview_row_never_goes_to_astra(self):
        # the extra Fable review of a money PR (rev-fable-*, on Opus with money areas) is no Class 5 work, R2 on or off
        write_queue([row("rev-fable-m5-a", "opus", MONEY)])
        for same in (False, True):
            settings(astra_money_path=True, agent_user=SANDBOX, fable_only=["rev-fable-*"], review_same_model=same)
            it = item("rev-fable-m5-a")
            self.assertEqual(bq.money_path_class(it), 0, same)
            self.assertEqual((bq.item_runner(it)["key"], bq.item_provider(it)), ("opus", "claude"), same)
    def test_gate_b_hold_clears_only_on_a_real_fable_rereview(self):
        # round-2 B1: under live review_same_model, a rev-fable row moved to Opus neither waits nor swaps, so only this
        # check keeps an Opus run from clearing the Gate B hold of a codex-built item. Claude-built items keep R7.
        U = {k: f"https://example.invalid/r/pull/{n}" for n, k in enumerate(("cx", "cl", "rt", "fix"), 1)}
        def rows(cx_rev="opus", cl_rev="opus", rt_rev="opus", fix_rev="opus"):
            write_queue([row("ma-a", "money-astra", MONEY), row("rev-fable-ma-a", cx_rev, MONEY),
                         row("m5-a", "opus", MONEY), row("rev-fable-m5-a", cl_rev, MONEY),
                         row("rt-a", "opus", MONEY), row("rev-fable-rt-a", rt_rev, MONEY),
                         row("cl-b", "opus", MONEY), row("fixcx-b", "astra", MONEY), row("rev-fable-cl-b", fix_rev, MONEY)])
        rows()
        settings(astra_money_path=["rt-a"], agent_user=SANDBOX); it = item("rt-a"); bq.record_route(it, bq.item_runner(it))
        bq.sset("rt-a", "wt-started", WT)   # under way on money-astra: only its route record says codex
        for id, url in (("ma-a", U["cx"]), ("m5-a", U["cl"]), ("rt-a", U["rt"]), ("cl-b", U["fix"]), ("fixcx-b", U["fix"])):
            bq.sset(id, "pr", url); bq.sset("rev-fable-" + id, "pr", url)
        for id in ("rev-fable-ma-a", "rev-fable-m5-a", "rev-fable-rt-a", "rev-fable-cl-b"): bq.sset(id, "status", "done")
        settings(fable_only=["rev-fable-*"], review_same_model=True)
        self.assertEqual([bq.item_provider(item(i)) for i in ("ma-a", "m5-a", "rt-a", "cl-b")], ["codex", "claude", "codex", "claude"])
        self.assertFalse(bq.fable_only("rev-fable-ma-a"))   # the B1 path: on Opus it is no fable_only row, so nothing holds it
        # (1) a codex item, its rev-fable row on Opus and done: the hold stays
        self.assertFalse(bq.fable_rereview_done("ma-a", U["cx"]))
        # (3) a Claude-built item, the same Opus row: R7 unchanged, it clears
        self.assertTrue(bq.fable_rereview_done("m5-a", U["cl"]))
        # a routed item (opus row, money-astra route record) is codex-built too, and so is a PR that a codex fix row works on
        self.assertFalse(bq.fable_rereview_done("rt-a", U["rt"]))
        self.assertFalse(bq.fable_rereview_done("cl-b", U["fix"]))
        # (2) the same rows on Fable itself: every hold clears
        rows("fable", "fable", "fable", "fable")
        for id, url in (("ma-a", U["cx"]), ("m5-a", U["cl"]), ("rt-a", U["rt"]), ("cl-b", U["fix"])):
            self.assertTrue(bq.fable_rereview_done(id, url), id)
        # fails closed: a "fable" name on another runner, an unknown model or a typo never counts
        for m in ("codex:fable", "opencode:fable", "fabel", "nosuchmodel", "astra"):
            rows(cx_rev=m); self.assertFalse(bq.fable_rereview_done("ma-a", U["cx"]), m)
        rows(cx_rev="claude:fable"); self.assertTrue(bq.fable_rereview_done("ma-a", U["cx"]))
        # a Fable row that is not done, or done on another PR, clears nothing
        rows("fable")
        bq.sset("rev-fable-ma-a", "status", "reviewing"); self.assertFalse(bq.fable_rereview_done("ma-a", U["cx"]))
        bq.sset("rev-fable-ma-a", "status", "done"); self.assertFalse(bq.fable_rereview_done("ma-a", U["cl"] + "0"))
        # R2 off: Gate B still needs Fable (an Opus row here can only be a T3 edit); Claude-built items still clear as before
        settings(fable_only=["rev-fable-*"])
        rows()
        self.assertFalse(bq.fable_rereview_done("ma-a", U["cx"]))
        self.assertTrue(bq.fable_rereview_done("m5-a", U["cl"]))
    def test_only_rows_the_sandbox_takes_are_routed(self):
        # codex runs only as bark-agent: a row the sandbox would not take keeps Opus, or it would wait in codex_run_reason for good
        write_queue([row("m5-prog", "opus", "programs/vault/src/"), row("m5-ex", "opus", MONEY), row("m5-ok", "opus", MONEY),
                     row("m5-adopt", "opus", MONEY, adopt="/srv/bark-work/wt/bq-old|queue/old-2026-12-01")])
        cfg = {"enabled": True, "exclude": ["m5-ex*"], "exclude_areas_re": "(^|,)programs/"}
        settings(astra_money_path=True, agent_user=cfg)
        for id in ("m5-prog", "m5-ex", "m5-adopt"):
            self.assertEqual(bq.money_path_class(item(id)), 5, id)
            self.assertEqual((bq.item_runner(item(id))["key"], bq.item_provider(item(id))), ("opus", "claude"), id)
            bq.DRY = False
            try: self.assertIsNone(bq.codex_run_reason(item(id)), id)   # nothing waits for a sandbox it never gets
            finally: bq.DRY = True
        self.assertEqual(bq.item_runner(item("m5-ok"))["key"], "money-astra")
        settings(astra_money_path=True, agent_user=dict(cfg, programs_enabled=True))
        self.assertEqual(bq.item_runner(item("m5-prog"))["key"], "money-astra")
        for off in ({}, {"enabled": False}, {"enabled": True, "exclude_areas_re": "("}):   # a bad pattern keeps Opus too
            settings(astra_money_path=True, agent_user=off)
            self.assertEqual(bq.item_runner(item("m5-ok"))["key"], "opus", off)
    def test_route_is_kept_until_the_model_changes(self):
        settings(astra_money_path=["m5-*"], agent_user=SANDBOX)
        it = item("m5-a"); bq.record_route(it, bq.item_runner(it))
        settings(astra_money_path=False)
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "money-astra")
        write_queue([row("m5-a", "fable", MONEY)])   # T3 moves the row: its model wins
        it = item("m5-a")
        self.assertEqual(bq.item_runner(it)["key"], "fable")
        bq.record_route(it, bq.item_runner(it))
        self.assertIsNone(bq.sget("m5-a", bq.ROUTE_KEY))
    def test_started_row_is_never_rerouted(self):
        # a Class 5 row that started on Opus while the switch was off stays on Opus (and in the Claude pool) once T3 turns it on
        it = item("m5-a"); bq.record_route(it, bq.item_runner(it)); bq.sset("m5-a", "wt-started", WT)
        settings(astra_money_path=True, agent_user=SANDBOX)
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "opus")
        self.assertEqual(bq.item_provider(item("m5-a")), "claude")
        bq.record_route(item("m5-a"), bq.item_runner(item("m5-a")))   # the next run_item of the same row
        self.assertIsNone(bq.sget("m5-a", bq.ROUTE_KEY))
        # the other way round: a row routed when it started keeps money-astra once wt-started is written
        bq.sdel("m5-a", "wt-started"); it = item("m5-a"); bq.record_route(it, bq.item_runner(it)); bq.sset("m5-a", "wt-started", WT)
        settings(astra_money_path=False)
        self.assertEqual(bq.item_runner(item("m5-a"))["key"], "money-astra")
        self.assertEqual(bq.item_provider(item("m5-a")), "codex")
    def test_money_astra_is_reviewed_by_fable(self):
        r = bq.reviewers_for(item("ma-a"), bq.resolve_model("money-astra"))
        self.assertEqual(r[0]["model"], "fable"); self.assertEqual(r[0]["effort"], "high")
    def test_astra_on_money_gets_fable_even_with_r2(self):
        settings(review_same_model=True)
        r = bq.reviewers_for(item("ax-a"), bq.resolve_model("astra"))
        self.assertEqual([x["model"] for x in r], ["opus", "fable"])
        r = bq.reviewers_for(item("m5-a"), bq.resolve_model("opus"))
        self.assertFalse(any(x["model"] == "fable" for x in r))   # R2 still governs Claude rows
    def test_standin_never_fills_gate_b(self):
        # Gate B: while Fable is out with the R7 stand-in on, the Fable seat of a codex-built money item runs on Opus but sets
        # the P4 hold (a real Fable re-review is still due); a Claude-built money row keeps R7 as before
        write_queue([row("gb-astra", "money-astra", MONEY), row("gb-m5", "opus", MONEY), row("gb-opus", "opus", MONEY)])
        settings(astra_money_path=["gb-m5"], agent_user=SANDBOX); it = item("gb-m5"); bq.record_route(it, bq.item_runner(it))
        settings(opus_for_fable_while_out=True); bq.set_pause(time.time() + 600, "fable")
        self.assertTrue(bq.fable_standin())
        for id in ("gb-astra", "gb-m5", "gb-opus"):
            w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
            bq.run_agent(id, "review", bq.resolve_model("fable"), w, "review it", "review", "resume")
            self.assertEqual((bq.LAST_EFF[id]["model"], bq.LAST_EFF[id].get("fallback")), ("opus", "fable"), id)
        self.assertTrue(bq.sget("gb-astra", "needs-fable-review"))
        self.assertTrue(bq.sget("gb-m5", "needs-fable-review"))   # routed to money-astra: codex-built too
        self.assertFalse(bq.sget("gb-opus", "needs-fable-review"))
    def test_gate_b_rereview_waits_for_fable(self):
        # the rev-fable row that clears the Gate B hold of a codex-built item runs on Fable itself: never on the R7 stand-in
        write_queue([row("ma-x", "money-astra", MONEY), row("rev-fable-ma-x", "fable", MONEY), row("gb-m5", "opus", MONEY),
                     row("rev-fable-gb-m5", "fable", MONEY), row("c-x", "opus", MONEY), row("rev-fable-c-x", "fable", MONEY),
                     row("rev-fable-by-pr", "fable", MONEY)])
        settings(astra_money_path=["gb-m5"], agent_user=SANDBOX); it = item("gb-m5"); bq.record_route(it, bq.item_runner(it))
        bq.sset("gb-m5", "wt-started", WT)   # under way on money-astra: its route record keeps it there
        url = "https://example.invalid/r/pull/7"; bq.sset("ma-x", "pr", url); bq.sset("rev-fable-by-pr", "pr", url)
        settings(opus_for_fable_while_out=True, fable_only=["rev-fable-*"], review_same_model=True)
        bq.set_pause(time.time() + 600, "fable")
        self.assertTrue(bq.fable_standin())
        for id in ("rev-fable-ma-x", "rev-fable-gb-m5", "rev-fable-by-pr"):
            self.assertTrue(bq.gate_b_rereview(id), id); self.assertTrue(bq.fable_wait(id), id)
        self.assertFalse(bq.gate_b_rereview("rev-fable-c-x")); self.assertFalse(bq.fable_wait("rev-fable-c-x"))   # Claude-built: R7 as before
        self.assertFalse(bq.gate_b_rereview("ma-x"))   # not a P4 re-review row
        # run_agent: the Gate B row waits out the Fable pause and then runs on Fable; the Claude-built one runs on the stand-in
        waited = []
        def sleep_ends_pause(s):
            if s < 1: return   # the dry stub's own sleep (BQ_STUB_SECONDS 0); wait_pause always sleeps a second or more
            waited.append(s)
            try: os.remove(bq.pause_file("fable"))
            except OSError: pass
        time.sleep = sleep_ends_pause
        w = bq.P("dry-wt", "rev-fable-ma-x"); os.makedirs(w, exist_ok=True)
        bq.run_agent("rev-fable-ma-x", "review", bq.resolve_model("fable"), w, "review it", "review", "resume")
        self.assertTrue(waited)
        self.assertEqual((bq.LAST_EFF["rev-fable-ma-x"]["model"], bq.LAST_EFF["rev-fable-ma-x"].get("fallback")), ("fable", None))
        bq.set_pause(time.time() + 600, "fable"); waited.clear()
        w = bq.P("dry-wt", "rev-fable-c-x"); os.makedirs(w, exist_ok=True)
        bq.run_agent("rev-fable-c-x", "review", bq.resolve_model("fable"), w, "review it", "review", "resume")
        self.assertEqual(waited, [])
        self.assertEqual((bq.LAST_EFF["rev-fable-c-x"]["model"], bq.LAST_EFF["rev-fable-c-x"].get("fallback")), ("opus", "fable"))
    def test_cross_review(self):
        opus = bq.resolve_model("opus")
        self.assertEqual(bq.reviewers_for(item("ops-a"), opus)[0]["model"], "opus")
        settings(astra_cross_review=True)
        self.assertEqual(bq.reviewers_for(item("ops-a"), opus)[0]["model"], "gpt-6.3-astra")
        self.assertEqual(bq.reviewers_for(item("m6-a"), bq.resolve_model("fable"))[0]["model"], "fable")   # Fable rows keep Fable
        bq.set_pause(time.time() + 600, "codex")
        self.assertEqual(bq.reviewers_for(item("ops-a"), opus)[0]["model"], "opus")   # codex paused: the Opus default reviews
        reset_state(); bq.DRY = False
        try: self.assertEqual(bq.reviewers_for(item("ops-a"), opus)[0]["model"], "opus")   # worktree not in the sandbox
        finally: bq.DRY = True

# ---- (9) the scheduler ----
class Scheduler(Base):
    def setUp(self):
        super().setUp(); self.workers, self.running, self.started = {}, {}, []; self.release = threading.Event()
    def tearDown(self):
        self.release.set()
        for t in list(self.workers.values()): t.join(10)
        super().tearDown()
    def loop(self, n=1):
        def fake_run_item(it): self.started.append(it["id"]); self.release.wait(30)
        bq.run_item = fake_run_item; bq.time.sleep = lambda s: None
        try:
            for _ in range(n): bq._loop_once(self.workers, self.running)
        finally: bq.run_item = REAL["run_item"]; bq.time.sleep = REAL_SLEEP
    def test_codex_lane_ignores_claude_pause(self):
        write_queue([row("s-opus"), row("s-astra", "astra")])
        bq.set_pause(time.time() + 600, "claude")
        self.loop()
        self.assertEqual(self.started, ["s-astra"])
        self.assertTrue((bq.sget("s-opus", "waiting") or "").startswith("claude usage-limit pause until"))
        self.assertIn("s-astra: claimed and started (codex pool)", log_text())
    def test_codex_pause_and_login(self):
        write_queue([row("s-opus"), row("s-astra", "astra")])
        bq.set_pause(time.time() + 600, "codex")
        self.loop()
        self.assertEqual(self.started, ["s-opus"])
        self.assertRegex(bq.sget("s-astra", "waiting") or "", r"^codex usage-limit pause until \d\d:\d\d \S+$")
        bq.codex_login_mark("token_expired"); self.loop()
        self.assertTrue((bq.sget("s-astra", "waiting") or "").startswith("codex login needed: codex pool paused until"))
    def test_codex_cap(self):
        write_queue([row("s-a1", "astra", "docs/a/"), row("s-a2", "astra", "docs/b/")])
        self.loop(2)
        self.assertEqual(self.started, ["s-a1"])
        self.assertEqual(bq.sget("s-a2", "waiting"), "ready: waiting for a free codex lane (1 in use)")
    def test_routed_row_takes_a_codex_lane_and_status_shows_it(self):
        settings(astra_money_path=True, agent_user=SANDBOX)
        write_queue([row("s-m5", "opus", MONEY)])
        self.loop()
        self.assertEqual(self.started, ["s-m5"])
        self.assertIn("s-m5: claimed and started (codex pool)", log_text())
        with open(bq.P("STATUS.md")) as f: md = f.read()
        self.assertIn(", Codex 1; fix rounds max", md)
        self.assertEqual(bq.model_label(item("s-m5")), "opus -> money-astra (gpt-6.3-astra)")
    def test_supply_and_host_pools(self):
        self.assertIn("codex", bq.SUPPLY_POOLS)
        self.assertEqual(bq.host_pool("codex"), "claude")

if __name__ == "__main__":
    unittest.main()
