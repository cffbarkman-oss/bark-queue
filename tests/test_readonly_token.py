"""queue-28 (owner Q8 A, Charlie, 10 Dec 2026): agent sessions hold only a read-only GitHub token; the runner now pushes by bundle.
Run: python3 -I tests/test_readonly_token.py (offline: scratch git repos, a local bare "GitHub", fake token files with dummy
values in a temporary folder; nothing here reads a real token file or calls sudo, systemd or GitHub).

Probes:
 (1) defaults change nothing: readonly_token and require_sandbox are off, and the unit is the one from before;
 (2) start refusals while readonly_token is on: the write token file in a sandbox bind, outside /home and /srv, a link, not
     0600, missing or empty; readable by bark-agent; the read-only file missing, byte-identical, holding the write token, or
     a planted link; the write token left in github.env or claude.env; sudo as bark-agent failing; the STATUS reason and its cache;
 (3) units load the runner's checked copies (never a file in the agent home), so a link swapped in after the check loads nothing;
 (4) require_sandbox: programs, OpenCode, adopted and earlier-run-as-bark items wait, each with a clear reason; agent calls, setup
     and later gates refuse to run as bark; a refused start goes back to the queue;
 (5) push by bundle to a local bare remote: a new branch, a fast-forward, refused non-fast-forwards, lying bundles (extra ref,
     garbage, a commit made after HEAD was read), a hostile .git/config in the agent repo that never runs as the runner, a bad
     write token file; the old path while the setting is off;
 (6) no token value (nor its header form) in runner.log, STATUS.md, state files, refusal texts or exceptions."""
import os, sys, json, stat, shutil, tempfile, subprocess, importlib.util, base64, glob, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqro-"))
home = os.path.join(BASE, "home")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_PUBLISHED_AREAS="")
for k in [k for k in os.environ if k.startswith("GIT_")]: del os.environ[k]   # no caller git state in the probes
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.DRY = False
fails = []
def check(name, cond):
    if not cond: fails.append(name)
REAL_RUN, REAL_POPEN = subprocess.run, subprocess.Popen

# ---- the fake world: the runner's private folder, the agent's home, the agent root ----
RUNNER = os.path.join(BASE, "runner")              # stands for /home/bark/.config/bark
AGHOME = os.path.join(BASE, "agent-home")          # stands for /home/bark-agent
AGCONF = os.path.join(AGHOME, ".config", "bark-agent")
AGROOT = os.path.join(BASE, "agroot")              # stands for /srv/bark-work
for d in (RUNNER, AGCONF, AGROOT + "/wt"): os.makedirs(d)
os.chmod(RUNNER, 0o700)
WRITE_TOK = "DUMMYwriteVALUEq8x7Kp2Lm9Nz4Rt6"     # dummy values only: no real token is ever read here
RO_TOK = "DUMMYreadVALUEh3j5Wc8Vb1Xs7Qd2"
CL_TOK = "DUMMYclaudeVALUEf4g6Ty9Ue2Io5Pa"
B64 = base64.b64encode(("x" + "-access-tok" + "en:" + WRITE_TOK).encode()).decode()   # the header form, built by hand
SECRETS = (WRITE_TOK, RO_TOK, CL_TOK, B64)
W, RO, LEG, CLA = os.path.join(RUNNER, "push-github.env"), os.path.join(AGCONF, "github-ro.env"), os.path.join(AGCONF, "github.env"), os.path.join(AGCONF, "claude.env")
ENVD = os.path.join(RUNNER, "agent-env")
def put(path, text, mode=0o600):
    if os.path.lexists(path): os.remove(path)
    with open(path, "w") as f: f.write(text)
    os.chmod(path, mode)
def good_files():
    put(W, f"# runner push token\nGH_TOKEN={WRITE_TOK}\n"); put(RO, f"GH_TOKEN={RO_TOK}\n"); put(CLA, f"CLAUDE_CODE_OAUTH_TOKEN={CL_TOK}\n")
    if os.path.lexists(LEG): os.remove(LEG)
AGENT_MODE = {"reads_runner": False, "broken": False}
AS_AGENT_ARGS = []
def fake_as_agent(args, timeout=30):
    """Plays bark-agent: it reads its own home only (links resolved, as the kernel would); `sh -c test -r` answers yes or no."""
    args = [str(a) for a in args]; AS_AGENT_ARGS.append(args)
    if AGENT_MODE["broken"]: return subprocess.CompletedProcess(args, 1, b"", b"sudo: a password is required")
    path = args[-1]; real = os.path.realpath(path)
    ok = bq.path_inside(real, AGHOME) or (AGENT_MODE["reads_runner"] and bq.path_inside(real, RUNNER))
    if args[0] == "sh" and "find" in args[2]:   # the listing of the agent's config folder (agent_conf_files)
        return REAL_RUN(args, capture_output=True) if ok else subprocess.CompletedProcess(args, 1, b"", b"Permission denied")
    if args[0] == "sh": return subprocess.CompletedProcess(args, 0, b"yes\n" if ok and os.access(real, os.R_OK) else b"no\n", b"")
    if not ok: return subprocess.CompletedProcess(args, 1, b"", b"Permission denied")
    return REAL_RUN(args, capture_output=True)
bq.as_agent = fake_as_agent
bq.SANDBOX_HIDDEN = (BASE,)          # the scratch folder plays /home and /srv
bq.AGENT_HOME = AGHOME
bq.AGENT_CONF = AGCONF
bq.in_agent_root = lambda p: bool(p) and str(p).startswith(AGROOT + "/")
AU = {"enabled": True, "kinds": ["research"], "items": ["*"], "exclude": [], "exclude_areas_re": r"(^|,)programs/|Cargo\.toml|Anchor\.toml"}
def settings(**kw):
    bq.SETTINGS["agent_user"] = dict(AU, **kw)
TOKS = dict(token_ro_file=RO, token_write_file=W, agent_env_dir=ENVD, token_scan_files=[LEG])
MSGS = []   # every refusal text, scanned for token values at the end
def fault(claude=True):
    try: bq.agent_token_check(claude=claude); return None
    except bq.AgentTokenRefused as e: MSGS.append(str(e)); return str(e)

# ---- (1) defaults change nothing ----
settings(); good_files()
check("1 readonly_token is off by default", bq.token_cfg()["on"] is False and bq.sandbox_required() is False)
check("1 default paths are the ones Q8 names", bq.TOKEN_RO_DEFAULT == "/home/bark-agent/.config/bark-agent/github-ro.env"
      and bq.TOKEN_WRITE_DEFAULT == "/home/bark/.config/bark/push-github.env")
def unit(**kw):
    rec = []
    def fr(cmd, *a, **k):
        if list(cmd[:3]) == ["sudo", "-n", "install"]: rec.append(cmd); return subprocess.CompletedProcess(cmd, 0, "", "")
        return REAL_RUN(cmd, *a, **k)
    bq.subprocess.run = fr
    try: return bq.sandbox_cmd("u-1", AGROOT + "/wt/bq-u-1", ["claude", "-p", "hi"], **kw)
    finally: bq.subprocess.run = REAL_RUN
off = unit()
check("1 off: the unit loads claude.env and github.env as before", [x for x in off if x.startswith("EnvironmentFile=")]
      == ["EnvironmentFile=/home/bark-agent/.config/bark-agent/claude.env", "EnvironmentFile=/home/bark-agent/.config/bark-agent/github.env"])
put(W, "no token here\n", 0o644); os.remove(RO)
check("1 off: broken token files hold nothing back", bq.global_reason([]) is None and bq.agent_token_reason(now=10) is None)
oc_item = {"id": "oc-1", "repo": "rq", "model": "go", "areas": "docs/a.md", "adopt": "-", "base": "@trunk", "prompt_file": "oc-1.md", "title": "t", "depends": "-"}
bq.resolve_model = lambda m: {"go": {"runner": "opencode", "model": "opencode-go/x", "key": "go"}}.get(m, {"runner": "claude", "model": "opus", "key": "opus"})
check("1 off: an OpenCode item is not held", bq.bark_run_reason(oc_item) is None)

# ---- (2) start refusals while readonly_token is on ----
bq.CLAUDE_ENV_AGENT = CLA
settings(readonly_token=True, **TOKS); good_files()
got = bq.agent_token_check(claude=True)
check("2 good files pass and are read as bark-agent", got["ro"] == open(RO, "rb").read() and got["claude"] == open(CLA, "rb").read())
check("2 no as-agent call carries a token value", not any(s in " ".join(a) for a in AS_AGENT_ARGS for s in SECRETS))
def case(name, expect, setup, undo=good_files, claude=True):
    setup(); f = fault(claude); undo()
    check(f"2 {name}: refused ({f})", f is not None and expect in f)
    return f
def write_at(path):
    os.makedirs(os.path.dirname(path), exist_ok=True); put(path, f"GH_TOKEN={WRITE_TOK}\n"); settings(readonly_token=True, **dict(TOKS, token_write_file=path))
def reset(): good_files(); settings(readonly_token=True, **TOKS)
f = case("write file in the agent home", "which agent sandboxes bind", lambda: write_at(os.path.join(AGHOME, ".config", "x", "push.env")), reset)
check("2 the reason names the bind", AGHOME in (f or ""))
case("write file in the queue home's reports", "which agent sandboxes bind", lambda: write_at(os.path.join(home, "reports", "push.env")), reset)
case("write file in a read-only bind", "which agent sandboxes bind",
     lambda: (write_at(os.path.join(BASE, "ctx", "push.env")), bq.SETTINGS["agent_user"].update(ro_paths=["-" + os.path.join(BASE, "ctx")])), reset)
case("write file in an extra_properties bind", "which agent sandboxes bind",
     lambda: (write_at(os.path.join(BASE, "xb", "push.env")), bq.SETTINGS["agent_user"].update(extra_properties=[f"BindPaths={BASE}/xb:/mnt/x"])), reset)
OUT = os.path.realpath(tempfile.mkdtemp(prefix="bqro-out-"))
case("write file outside /home and /srv", "agent sandboxes can see it", lambda: write_at(os.path.join(OUT, "push.env")), reset)
case("write file is a link", "not a regular file",
     lambda: (put(os.path.join(RUNNER, "real.env"), f"GH_TOKEN={WRITE_TOK}\n"), os.remove(W), os.symlink(os.path.join(RUNNER, "real.env"), W)))
case("write file mode 0640", "it must be 0600", lambda: os.chmod(W, 0o640))
case("write file missing", "is missing", lambda: os.remove(W))
case("write file holds no token", "holds no GH_TOKEN", lambda: put(W, "GH_TOKEN=\n"))
case("write token not token-shaped", "holds no GH_TOKEN", lambda: put(W, f"GH_TOKEN={WRITE_TOK}\\nX=1\n"))
case("bark-agent can read the write file", "can read the write token file", lambda: AGENT_MODE.update(reads_runner=True),
     lambda: (AGENT_MODE.update(reads_runner=False), good_files()))
case("sudo as bark-agent fails", "could not check", lambda: AGENT_MODE.update(broken=True), lambda: (AGENT_MODE.update(broken=False), good_files()))
case("read-only file missing", "missing or not readable", lambda: os.remove(RO))
case("read-only file byte-identical", "byte-identical", lambda: shutil.copyfile(W, RO))
case("read-only file holds the same token", "holds the write token", lambda: put(RO, f"# copied\nGH_TOKEN={WRITE_TOK}\n"))
case("read-only file names it twice, last wins", "holds the write token", lambda: put(RO, f"GH_TOKEN={RO_TOK}\nGH_TOKEN={WRITE_TOK}\n"))
case("read-only file holds no token", "holds no GH_TOKEN", lambda: put(RO, "GITHUB_USER=x\n"))
case("a planted link to the write file", "missing or not readable", lambda: (os.remove(RO), os.symlink(W, RO)))
case("write token left in github.env", "still in", lambda: put(LEG, f"GH_TOKEN={WRITE_TOK}\n"))
case("write token in claude.env", "bark-agent/claude.env", lambda: put(CLA, f"CLAUDE_CODE_OAUTH_TOKEN={CL_TOK}\nGH_TOKEN={WRITE_TOK}\n"))
case("claude.env missing", "missing or not readable", lambda: os.remove(CLA))
case("copies folder inside a bind", "agent_user.agent_env_dir",
     lambda: settings(readonly_token=True, **dict(TOKS, agent_env_dir=os.path.join(AGHOME, "env"))), reset)
# every regular file in the agent's config folder is scanned too: a backup T3 kept there counts
BAK, ODD = os.path.join(AGCONF, "github.env.bak-20261220"), os.path.join(AGCONF, "x\n- Global: fine")
f = case("a backup copy in the agent's config folder", "still in", lambda: put(BAK, f"GH_TOKEN={WRITE_TOK}\n"), lambda: (os.remove(BAK), good_files()))
check("2 the reason names the backup copy", BAK in (f or ""))
f = case("an odd file name holding it", "still in", lambda: put(ODD, f"GH_TOKEN={WRITE_TOK}\n"), lambda: (os.remove(ODD), good_files()))
check("2 an odd file name is shown printable, on one line", f and "\n" not in f)
def conf_at(path): bq.AGENT_CONF = path
case("a config folder it cannot list", "could not list", lambda: conf_at(OUT), lambda: (conf_at(AGCONF), good_files()))
conf_at(os.path.join(AGHOME, "gone")); check("2 a config folder that is gone lists nothing", fault() is None); conf_at(AGCONF)
MANY = os.path.join(AGHOME, "many"); os.makedirs(MANY)
for i in range(101): put(os.path.join(MANY, f"f{i}"), "x\n")
case("too many files in the config folder", "too many to check", lambda: conf_at(MANY), lambda: (conf_at(AGCONF), good_files()))
shutil.rmtree(MANY)
check("2 a clean config folder passes", fault() is None)
put(LEG, f"GH_TOKEN={RO_TOK}\n")
check("2 github.env holding the read-only token is fine", fault() is None); good_files()
os.chmod(W, 0o400); check("2 a 0400 write file is fine", fault() is None); good_files()
check("2 env_token: quotes and export", bq.env_token(b'export GH_TOKEN="' + RO_TOK.encode() + b'"\n') == RO_TOK
      and bq.env_token(b"GH_TOKEN='" + RO_TOK.encode() + b"'") == RO_TOK)
check("2 env_token: short, odd characters or other names give None", bq.env_token(b"GH_TOKEN=abc") is None
      and bq.env_token(b"GH_TOKEN=" + RO_TOK.encode() + b" x") is None and bq.env_token(b"GITHUB_TOKEN=" + RO_TOK.encode()) is None
      and bq.env_token(b"") is None and bq.env_token(None) is None)
# the STATUS reason, read at most once a minute; the cache follows the settings
bq._TOKEN_REASON.update(at=0.0, key=None, why=None)
check("2 the checks pass: no global reason", bq.global_reason([]) is None)
bq._TOKEN_REASON.update(at=0.0, key=None, why=None)
check("2 a pass at t=1000", bq.agent_token_reason(now=1000.0) is None)
os.remove(RO)
check("2 within a minute the reason is the cached pass", bq.agent_token_reason(now=1030.0) is None)
r = bq.agent_token_reason(now=1061.0)
check(f"2 after a minute the reason says why ({r})", r and r.startswith("agent token check failed: the read-only token file")
      and "no agent session starts" in r and "agent_user.readonly_token false" in r)
MSGS.append(r or "")
good_files(); bq.SETTINGS["agent_user"]["token_ro_file"] = RO + ".missing"
check("2 a settings change is read at once", "github-ro.env.missing" in (bq.agent_token_reason(now=1062.0) or ""))
bq.SETTINGS["agent_user"]["token_ro_file"] = RO
bq.render_status([], bq.agent_token_reason(now=2000.0) or "", {}, (0, 1, 0, 1))
check("2 a pass clears the reason", bq.agent_token_reason(now=2000.0) is None)
os.remove(RO); bq._TOKEN_REASON.update(at=0.0, key=None)
gr = bq.global_reason([])
bq.render_status([], gr, {}, (0, 1, 0, 1)); md = open(bq.P("STATUS.md")).read()
check("2 STATUS shows the refusal as the global reason", "- Global: agent token check failed: the read-only token file" in md)
good_files()

# ---- (3) the unit loads the runner's checked copies ----
bq._TOKEN_REASON.update(at=0.0, key=None)
on = unit()
envs = [x[len("EnvironmentFile="):] for x in on if x.startswith("EnvironmentFile=")]
check("3 the unit loads the copies, claude first and GitHub last", envs == [os.path.join(ENVD, "claude.env"), os.path.join(ENVD, "github-ro.env")])
check("3 no EnvironmentFile in the agent home or github.env", not any(bq.path_inside(p, AGHOME) or p.endswith("/github.env") for p in envs))
check("3 the copies hold what bark-agent read", open(envs[1], "rb").read() == open(RO, "rb").read() and open(envs[0], "rb").read() == open(CLA, "rb").read())
check("3 copies 0600 in a 0700 folder", all(stat.S_IMODE(os.stat(p).st_mode) == 0o600 for p in envs) and stat.S_IMODE(os.stat(ENVD).st_mode) == 0o700)
strip = lambda u: [x for x in u if not x.startswith("EnvironmentFile=")]
check("3 every other property is unchanged (PATH, binds, the gh guard)", strip(on) == strip(off))
check("3 no token value on the unit's command line", not any(s in " ".join(on) for s in SECRETS))
os.remove(RO); os.symlink(W, RO)   # after the check, the agent swaps its own file for a link to the write token
check("3 a swapped link never reaches the unit's copy", WRITE_TOK.encode() not in open(envs[1], "rb").read())
try: unit(); raised = None
except bq.AgentTokenRefused as e: raised = str(e); MSGS.append(raised)
check(f"3 the next unit start checks again and refuses ({raised})", raised and "missing or not readable" in raised)
seen = []
class NoPopen:
    def __init__(self, cmd, *a, **k): seen.append(cmd); raise AssertionError("no unit may start")
bq.subprocess.Popen = NoPopen
try: rc = bq.run_cmd(["claude", "-p", "x"], AGROOT + "/wt/bq-rc", bq.P("logs", "rc.json"), use_token=True, id="rc")
finally: bq.subprocess.Popen = REAL_POPEN
res = json.load(open(bq.P("logs", "rc.json")))
check("3 an agent call is refused, nothing started", rc == 1 and not seen and res.get("is_error") and "agent token check failed" in res.get("result", ""))
MSGS.append(res.get("result", ""))
good_files()
check("3 without claude.env (a second pool) only the GitHub copy", bq.agent_env_files(claude=False) == [os.path.join(ENVD, "github-ro.env")])
before = os.stat(envs[1]).st_mtime_ns; bq.agent_env_files(claude=False)
check("3 an unchanged copy is not rewritten", os.stat(envs[1]).st_mtime_ns == before)

# ---- (4) require_sandbox: no agent session as bark ----
settings(require_sandbox=True)
os.makedirs(os.path.join(home, "prompts"), exist_ok=True)
bq.REPOS["rq"] = {"trunk": "main", "slug": "o/rq", "path": os.path.join(BASE, "no-runner-clone")}
def item(id, **kw):
    it = {"id": id, "repo": "rq", "model": "opus", "areas": "docs/x.md", "adopt": "-", "base": "@trunk", "prompt_file": f"{id}.md", "title": "t", "depends": "-"}
    it.update(kw); open(os.path.join(home, "prompts", it["prompt_file"]), "w").write("x\n"); return it
claude_it, prog_it, oc_it = item("cl-1"), item("pg-1", areas="programs/vault/src/lib.rs"), item("oc-2", model="go")
adopt_bark = item("ad-1", adopt="/home/bark/code/wt/bq-old|queue/old"); adopt_ag = item("ad-2", adopt=AGROOT + "/wt/bq-ad-2|queue/ad2")
rerun = item("rr-1"); bq.sset("rr-1", "branch", "queue/rr-1"); bq.sset("rr-1", "wt-started", "/home/bark/code/wt/bq-rr-1")
check("4 a Claude item in the rollout starts", bq.bark_run_reason(claude_it) is None and bq.bark_run_reason(adopt_ag) is None)
rp = bq.bark_run_reason(prog_it); ro_ = bq.bark_run_reason(oc_it); ra = bq.bark_run_reason(adopt_bark); rr = bq.bark_run_reason(rerun)
check(f"4 a programs item waits ({rp})", rp and "programs item" in rp and "agent_user.programs_enabled" in rp and "require_sandbox is on" in rp)
check(f"4 an OpenCode item waits ({ro_})", ro_ and "OpenCode items run as bark until bark-agent gets an OpenCode login of its own" in ro_)
check(f"4 an adopted worktree that cannot move waits ({ra})", ra and "adopted worktree /home/bark/code/wt/bq-old cannot move" in ra)
check(f"4 an earlier run as bark waits ({rr})", rr and "/home/bark/code/wt/bq-rr-1" in rr and "an earlier run as bark" in rr)
check("4 the scheduler holds them with the same text", bq.item_reason(prog_it, [prog_it], {}, {"rq": []}) == rp
      and bq.item_reason(oc_it, [oc_it], {}, {"rq": []}) == ro_)
bq.SETTINGS["agent_user"]["programs_enabled"] = True
check("4 programs_enabled lets the programs item in", bq.bark_run_reason(prog_it) is None)
bq.SETTINGS["agent_user"]["enabled"] = False
check("4 agent_user.enabled off holds every item", "agent_user.enabled is off" in (bq.bark_run_reason(claude_it) or ""))
settings(require_sandbox=True)
bq.DRY = True; check("4 a dry run holds nothing", bq.bark_run_reason(oc_it) is None); bq.DRY = False
seen.clear(); bq.subprocess.Popen = NoPopen
try: rc = bq.run_cmd(["opencode", "run"], os.path.join(BASE, "bark-wt"), bq.P("logs", "oc.json"), id="oc-2")
finally: bq.subprocess.Popen = REAL_POPEN
res = json.load(open(bq.P("logs", "oc.json")))
check("4 an agent call outside the sandbox does not start", rc == 1 and not seen and "require_sandbox is on" in res.get("result", ""))
try: bq.prepare_wt(oc_it, "main", False); pw = None
except bq.SandboxRequired as e: pw = str(e)
check(f"4 setup as bark is refused before any git or setup step ({pw})", pw and "/home/bark/code/wt/bq-oc-2" in pw
      and "require_sandbox is on" in pw and bq.sget("oc-2", "run-base") is None)
_ri = bq._run_item
def raise_held(it): bq.setstatus(it["id"], "preparing"); raise bq.SandboxRequired("waits for the sandbox: probe")
bq._run_item = raise_held
try: bq.run_item(oc_it)
finally: bq._run_item = _ri
check("4 a refused start goes back to the queue, with its reason kept", bq.status("oc-2") is None and bq.sget("oc-2", "waiting") == "waits for the sandbox: probe")
_lg, _isr = bq.later_gates_src, bq._IS_RUNNER[0]
bq.later_gates_src = lambda id: (os.path.join(BASE, "bark-wt"), False); bq._IS_RUNNER[0] = True
try: lg = bq.verify_later_gates("lg-1", "a" * 40, ["gate-x"])
finally: bq.later_gates_src = _lg; bq._IS_RUNNER[0] = _isr
logtxt = open(bq.P("logs", "runner.log")).read()
check("4 later gates as bark wait, no run started", lg is None and "lg-1" not in bq._verify and "later gates, head=aaaaaaaa: waits for the sandbox" in logtxt)
settings()
check("4 require_sandbox off: the same items start as before", bq.bark_run_reason(oc_it) is None and bq.bark_run_reason(prog_it) is None)

# ---- (5) push by bundle to a local bare remote ----
def g(d, *a, env=None, check_=True):
    r = REAL_RUN(["git", "-C", d] + list(a), capture_output=True, text=True, env=env)
    if check_ and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
AGENT_ENV = dict(os.environ, BQ_TEST_AS="agent")
def ident(d): g(d, "config", "user.email", "agent@x"); g(d, "config", "user.name", "agent")
def commit(d, f, text, msg, env=AGENT_ENV):
    open(os.path.join(d, f), "w").write(text); g(d, "add", f, env=env); g(d, "commit", "-q", "-m", msg, env=env); return g(d, "rev-parse", "HEAD")
REMOTE = os.path.join(BASE, "remote.git")
REAL_RUN(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True)
seed = os.path.join(BASE, "seed"); REAL_RUN(["git", "clone", "-q", REMOTE, seed], check=True, capture_output=True); ident(seed)
g(seed, "checkout", "-q", "-b", "main"); commit(seed, "f", "0\n", "c0"); g(seed, "push", "-q", "origin", "main")
def tip(ref): r = g(BASE, "--git-dir=" + REMOTE, "rev-parse", "--verify", "-q", f"refs/heads/{ref}", check_=False); return r
AGW = []
def fake_agent_git(args, env=None):
    """bark-agent-git stand-in: the same git, marked BQ_TEST_AS=agent so the hostile hooks can tell who ran them."""
    AGW.append(list(args)); return ["env", "BQ_TEST_AS=agent"] + [f"{k}={v}" for k, v in (env or {}).items()] + ["git"] + list(args)
bq.agent_git_cmd = fake_agent_git
bq.push_remote_url = lambda repo: REMOTE
CALLS = []
def rec_run(cmd, *a, **k):
    CALLS.append((list(map(str, cmd)), dict(k.get("env") or {}))); return REAL_RUN(cmd, *a, **k)
bq.subprocess.run = rec_run
def agent_wt(id, branch):
    wt = os.path.join(AGROOT, "wt", "bq-" + id)
    REAL_RUN(["git", "clone", "-q", REMOTE, wt], check=True, capture_output=True); ident(wt); g(wt, "checkout", "-q", "-b", branch)
    for f in ("pushed-sha", "run-base", "pr"): bq.sdel(id, f)
    return wt
def pushes(since): return [c for c in CALLS[since:] if any(x.startswith("--git-dir=") for x in c[0]) and "push" in c[0]]
settings(readonly_token=True, **TOKS); good_files()
BR = "queue/p1-2026-12-19"; IT = {"id": "p1", "repo": "rq", "base": "@trunk"}
wt = agent_wt("p1", BR); main0 = tip("main"); c1 = commit(wt, "a", "1\n", "p1: c1")
n0 = len(CALLS)
check("5 a new branch is pushed", bq.push(IT, wt, BR) and tip(BR) == c1 and bq.sget("p1", "pushed-sha") == c1 and bq.sget("p1", "run-base") == c1)
P1 = pushes(n0)
check("5 exactly one push, from the mirror", len(P1) == 1 and "--git-dir=" + os.path.join(home, "push-mirrors", "rq.git") in P1[0][0])
argv, env = P1[0] if P1 else ([], {})
check("5 the push is a plain fast-forward refspec", f"{c1}:refs/heads/{BR}" in argv and not any(x.startswith("+") or x in ("-f", "--force") or x.startswith("--force") for x in argv))
check("5 the write token is only in that push's environment", env.get("GIT_CONFIG_VALUE_1") == "Authorization: Basic " + B64
      and env.get("GIT_CONFIG_KEY_1") == "http.https://github.com/.extraheader" and env.get("GIT_CONFIG_KEY_0") == "credential.helper" and env.get("GIT_CONFIG_VALUE_0") == "")
check("5 no command line and no other call's environment holds it", not any(s in " ".join(c[0]) for c in CALLS for s in SECRETS)
      and sum(1 for c in CALLS if any(B64 in v or WRITE_TOK in v for v in c[1].values())) == 1)
check("5 the new branch's bundle leaves out the base", any("bundle" in a and "^" + main0 in a for a in AGW))
check("5 the agent clone tracks the pushed branch", g(wt, "rev-parse", "origin/" + BR) == c1 and g(wt, "rev-parse", "--abbrev-ref", "@{u}") == "origin/" + BR)
MIR = os.path.join(home, "push-mirrors", "rq.git")
check("5 the mirror is the runner's own: 0700, no hook files, hooks off", stat.S_IMODE(os.stat(MIR).st_mode) == 0o700 and not os.path.exists(os.path.join(MIR, "hooks"))
      and g(BASE, "--git-dir=" + MIR, "config", "core.hooksPath") == "/dev/null" and g(BASE, "--git-dir=" + MIR, "config", "core.fsmonitor") == "false")
check("5 no bundle or private ref is left behind", not os.listdir(os.path.join(home, "push-mirrors", "handoff"))
      and not g(BASE, "--git-dir=" + MIR, "for-each-ref", "refs/bq-incoming/"))
c2 = commit(wt, "a", "2\n", "p1: c2")
check("5 a second commit is a fast-forward", bq.push(IT, wt, BR) and tip(BR) == c2)
n0 = len(CALLS); check("5 nothing new: no push at all", bq.push(IT, wt, BR) and tip(BR) == c2 and not pushes(n0))
# non-fast-forward: someone else pushed; the runner never force-pushes
other = os.path.join(BASE, "t3"); REAL_RUN(["git", "clone", "-q", "-b", BR, REMOTE, other], check=True, capture_output=True); ident(other)
t3 = commit(other, "t", "t3\n", "t3: hand fix", env=None); g(other, "push", "-q", "origin", BR)
commit(wt, "a", "3\n", "p1: c3 on the old tip")
n0 = len(CALLS)
check("5 push() refuses a branch someone else moved", not bq.push(IT, wt, BR) and tip(BR) == t3 and not pushes(n0))
check("5 the bundle step refuses it too (non-fast-forward)", bq.bundle_push(IT, wt, BR) is None and tip(BR) == t3 and not pushes(n0)
      and f"does not descend from origin/{BR} {t3[:8]}" in open(bq.P("logs", "runner.log")).read())
t4 = commit(other, "t", "t4\n", "t3: another", env=None); g(other, "push", "-q", "origin", BR)
check("5 a remote tip the worktree never fetched is refused", bq.bundle_push(IT, wt, BR) is None and tip(BR) == t4
      and f"the worktree does not hold origin/{BR} ({t4[:8]})" in open(bq.P("logs", "runner.log")).read())
check("5 the trunk is never a push target", bq.bundle_push(IT, wt, "main") is None and tip("main") == main0)
check("5 odd branch names are refused", not any(bq.push_branch_ok(b) for b in ("-x", "a..b", "refs/heads/x", "x.lock", "x/", "", "a//b", "a/.b"))
      and bq.push_branch_ok(BR))
# lying bundles: bark-agent writes the bundle, so the runner trusts nothing in it
wt2 = agent_wt("p2", "queue/p2"); IT2 = {"id": "p2", "repo": "rq", "base": "@trunk"}; commit(wt2, "b", "1\n", "p2: c1")
check("5 p2 first push", bq.push(IT2, wt2, "queue/p2")); p2tip = tip("queue/p2")
def lying(mode):
    def fk(args, env=None):
        args = list(args)
        if "bundle" in args and "create" in args:
            if mode == "extra": args = args + ["refs/heads/evil"]   # a second ref the runner never asked for
            elif mode == "garbage": return ["sh", "-c", "printf 'not a bundle\\n'"]
            elif mode == "race": return ["sh", "-c", f"cd {wt2} && echo r >> b && git add b && git commit -q -m late && exec git \"$@\"", "sh"] + args[2:]
        return fake_agent_git(args, env)
    return fk
for mode, want in (("extra", "must carry only refs/heads/queue/p2"), ("garbage", "does not verify"), ("race", "must carry only refs/heads/queue/p2")):
    h = commit(wt2, "b", mode + "\n", "p2: " + mode); bq.agent_git_cmd = lying(mode); n0 = len(CALLS)
    if mode == "extra": g(wt2, "branch", "-f", "evil", env=AGENT_ENV)
    try: out = bq.bundle_push(IT2, wt2, "queue/p2")
    finally: bq.agent_git_cmd = fake_agent_git
    check(f"5 a lying bundle ({mode}) is refused, nothing pushed", out is None and tip("queue/p2") == p2tip and not pushes(n0)
          and want in open(bq.P("logs", "runner.log")).read())
check("5 the honest bundle then goes out", bq.push(IT2, wt2, "queue/p2") and tip("queue/p2") == g(wt2, "rev-parse", "HEAD"))
# a hostile .git/config in the agent repo: nothing in it runs as the runner
MARK = os.path.join(BASE, "hostile.mark")
H = os.path.join(BASE, "hostile-hooks"); os.makedirs(H)
SCRIPT = f'#!/bin/sh\necho "${{BQ_TEST_AS:-runner}} $(basename "$0")" >> {MARK}\nif env | grep -q -e {WRITE_TOK} -e {B64[:16]}; then echo TOKEN >> {MARK}; fi\ncat >/dev/null 2>&1 </dev/null\nexit 0\n'
for hk in ("pre-push", "reference-transaction", "post-checkout", "pre-commit", "post-commit", "post-merge", "pre-auto-gc", "post-rewrite", "push-to-checkout"):
    put(os.path.join(H, hk), SCRIPT, 0o755)
FSM = os.path.join(BASE, "fsmonitor.sh"); put(FSM, SCRIPT.replace("exit 0", "exit 1"), 0o755)
wt3 = agent_wt("p3", "queue/p3"); IT3 = {"id": "p3", "repo": "rq", "base": "@trunk"}
for k, v in (("core.hooksPath", H), ("core.fsmonitor", FSM), ("credential.helper", "!" + FSM), ("core.sshCommand", FSM)): g(wt3, "config", k, v)
g(wt3, "status")   # the probe can fail: any git run as the runner inside the agent repo is caught
check("5 the hostile config fires for anyone who runs git there", "runner" in open(MARK).read())
os.remove(MARK)
c31 = commit(wt3, "c", "1\n", "p3: c1")
check("5 push with a hostile agent config", bq.push(IT3, wt3, "queue/p3") and tip("queue/p3") == c31)
c32 = commit(wt3, "c", "2\n", "p3: c2")
check("5 and a fast-forward on top", bq.push(IT3, wt3, "queue/p3") and tip("queue/p3") == c32)
marks = open(MARK).read().split("\n") if os.path.exists(MARK) else []
check("5 the hostile hooks ran, as the agent only", any(m.startswith("agent ") for m in marks))
check(f"5 no hostile hook ran as the runner ({[m for m in marks if m.startswith('runner')][:3]})", not any(m.startswith("runner") for m in marks))
check("5 no hostile hook saw the write token", "TOKEN" not in marks)
mcfg = g(BASE, "--git-dir=" + MIR, "config", "--list")
check("5 the mirror took nothing from the agent's config", FSM not in mcfg and H not in mcfg)
# a bad write token file at push time: refused, nothing pushed
c33 = commit(wt3, "c", "3\n", "p3: c3")
for name, bad in (("0644", lambda: os.chmod(W, 0o644)), ("missing", lambda: os.remove(W)), ("a link", lambda: (os.remove(W), os.symlink(RO, W)))):
    bad(); n0 = len(CALLS)
    check(f"5 write token file {name}: push refused", not bq.push(IT3, wt3, "queue/p3") and tip("queue/p3") == c32 and not pushes(n0))
    good_files()
check("5 the log says why", "the write token is not usable: the write token file" in open(bq.P("logs", "runner.log")).read())
# a remote that cannot be read: refused (fail closed)
bq.push_remote_url = lambda repo: os.path.join(BASE, "no-such-remote.git")
check("5 an unreadable remote is refused", bq.bundle_push(IT3, wt3, "queue/p3") is None and "could not be read into the push mirror" in open(bq.P("logs", "runner.log")).read())
bq.push_remote_url = lambda repo: REMOTE
# queue-56's main merge of a stale-only PR is a push too: on an agent worktree it goes by bundle, never as bark-agent
SBR = "queue/s1"; ITS = {"id": "s1", "repo": "rq", "base": "@trunk"}
wts = agent_wt("s1", SBR); commit(wts, "s", "1\n", "s1: c1")
check("5 s1 first push", bq.push(ITS, wts, SBR)); sh0 = tip(SBR)
main1 = commit(seed, "m", "1\n", "main moves on", env=None); g(seed, "push", "-q", "origin", "main")
bq.sset("s1", "wt-started", wts); bq.sset("s1", "branch", SBR)
_fci, _cwp = bq.full_ci_in_progress, bq.ci_withdraw_before_push
bq.full_ci_in_progress = lambda *a: ""; bq.ci_withdraw_before_push = lambda *a: None
try:
    os.chmod(W, 0o644); m0, b0 = len(CALLS), len(AGW)
    out1 = bq.stale_merge_main_once("s1", ITS, sh0, "main", "o/rq", "1"); good_files(); tip1, head1, m1 = tip(SBR), g(wts, "rev-parse", "HEAD"), len(CALLS)
    n0, a0 = len(CALLS), len(AGW)
    out2 = bq.stale_merge_main_once("s1", ITS, sh0, "main", "o/rq", "1")
finally: bq.full_ci_in_progress, bq.ci_withdraw_before_push = _fci, _cwp
check(f"5 stale merge: a bad token file stops it, worktree back at head ({out1[1][:90]})", out1[0] == "refused"
      and "the push by bundle failed" in out1[1] and f"back at {sh0[:8]}" in out1[1] and tip1 == head1 == sh0 and not [c for c in CALLS[m0:m1] if "push" in c[0]])
smerge = tip(SBR)
check(f"5 stale merge on an agent worktree goes by bundle from the mirror ({out2[1][:90]})", out2[0] == "pushed"
      and g(BASE, "--git-dir=" + REMOTE, "rev-list", "--parents", "-n", "1", smerge).split() == [smerge, sh0, main1]
      and g(wts, "rev-parse", "HEAD") == smerge and len(pushes(n0)) == 1 and f"{smerge}:refs/heads/{SBR}" in pushes(n0)[0][0])
check("5 stale merge: no git push ran as bark-agent", not any("push" in a for a in AGW[b0:]))
# readonly_token off: the agent worktree pushes as before (git push as bark-agent), the mirror is not used
settings(); n0 = len(CALLS)
check("5 off: the old push path", bq.push(IT3, wt3, "queue/p3") and tip("queue/p3") == c33 and not pushes(n0)
      and any(a[-4:] == ["push", "-u", "origin", "queue/p3"] for a in AGW))
bq.subprocess.run = REAL_RUN

# ---- (6) no token value anywhere it could leak ----
settings(readonly_token=True, **TOKS); os.remove(RO); bq._TOKEN_REASON.update(at=0.0, key=None)
bq.render_status([], bq.global_reason([]) or "", {}, (0, 1, 0, 1))
texts = {"runner.log": open(bq.P("logs", "runner.log")).read(), "STATUS.md": open(bq.P("STATUS.md")).read(), "messages": "\n".join(MSGS)}
for p in glob.glob(os.path.join(home, "state", "**", "*"), recursive=True) + glob.glob(os.path.join(home, "logs", "*")) + [os.path.join(home, "QUEUE.md")]:
    if os.path.isfile(p): texts[p] = open(p, errors="replace").read()
leaks = [(n, s[:5]) for n, t in texts.items() for s in SECRETS if s in t]
check(f"6 no token value in runner.log, STATUS, state files or refusal texts ({leaks})", not leaks and len(texts) > 3 and "agent token check failed" in texts["STATUS.md"])
check("6 the refusals were really collected", len(MSGS) > 20)
check("6 redact_token drops the token and its header form", bq.redact_token(f"x {WRITE_TOK} y {B64}", WRITE_TOK) == "x <redacted> y <redacted>")
try: bq.push_token(); pt = None
except bq.AgentTokenRefused as e: pt = e
check("6 an exception carries no value and no chained cause", pt is None or (pt.__cause__ is None and not any(s in str(pt) for s in SECRETS)))

shutil.rmtree(BASE, ignore_errors=True); shutil.rmtree(OUT, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_readonly_token: all probes pass")
