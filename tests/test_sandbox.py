"""queue-20 (rev-bq-04 bq4-005 (b) and (c)): least privilege per sandbox unit.
Run: python3 -I tests/test_sandbox.py. Offline: scratch folders play /srv/bark-work and the agent home; git runs only on
scratch repos there. Nothing here calls sudo or systemd, and no real token file is read.

Probes:
 (1) defaults: box units are narrowed; the agent unit is the one from before, word for word; B1's rollback still holds;
 (2) the bqs- setup unit: no token file, agent home or reports folder; HOME=/tmp, token names unset; its own worktree and clone;
 (3) bqv- units (later gates, runner check, trunk baseline): no worktree read-write, only their item's clone read-only;
 (4) readonly_token on: box units read and copy no token file, even broken ones; agent units still check;
 (5) adversarial binds: links, `..`, separators, the worktree root, no queue row, odd unit names, a Claude login, secret settings;
 (6) rollback: agent_user.box_least_privilege false gives the units from before, word for word; odd values keep it on;
 (7) agent_user.own_worktree_only: an agent unit binds its own worktree and clone, hooks and config read-only, tokens as before;
 (8) the real call sites: prepare_wt's setup, later_gates_run, vc_run_step, tb_run_step and run_cmd build these units;
 (9) queue-65b: InaccessiblePaths hides /home/bark-agent/.codex from every unit that binds the agent home, except a codex unit."""
import os, sys, json, shutil, tempfile, subprocess, importlib.util, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqsb-"))
home = os.path.join(BASE, "home")
for d in ("state", "prompts", "logs", "reports"): os.makedirs(os.path.join(home, d))
os.makedirs(os.path.join(BASE, "tmp"))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_PUBLISHED_AREAS="",
                  TMPDIR=os.path.join(BASE, "tmp"))
tempfile.tempdir = None
for k in [k for k in os.environ if k.startswith("GIT_")]: del os.environ[k]   # no caller git state in the probes
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.DRY = False
fails = []
def check(name, cond):
    if not cond: fails.append(name)
REAL_RUN, REAL_POPEN = subprocess.run, subprocess.Popen

# ---- the fake world ----
AGROOT = os.path.join(BASE, "srv", "bark-work")    # stands for /srv/bark-work
AGHOME = os.path.join(BASE, "agent-home")          # stands for /home/bark-agent in the agent-home probes
LIVE_HOME = "/home/bark-agent"                     # the literal the agent unit binds
for d in (AGROOT + "/wt", AGROOT + "/repos", AGROOT + "/tmp", AGHOME + "/.config/bark-agent"): os.makedirs(d)
open(os.path.join(AGHOME, ".config", "bark-agent", "github.env"), "w").write("GH_TOKEN=dummy-value")
bq.AGENT_ROOT = AGROOT
bq.AGENT_HOME = AGHOME
ETH = os.path.join(BASE, "etherscan.env"); open(ETH, "w").write("ETHERSCAN_API_KEY=dummy-value")
bq.ETHERSCAN_ENV = ETH
def g(d, *a):
    r = REAL_RUN(["git", "-C", d, "-c", "user.email=t@x", "-c", "user.name=t"] + list(a), capture_output=True, text=True)
    if r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
REMOTE = os.path.join(BASE, "remote.git")
REAL_RUN(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True)
SEED = os.path.join(BASE, "seed"); REAL_RUN(["git", "clone", "-q", REMOTE, SEED], check=True, capture_output=True)
g(SEED, "checkout", "-q", "-b", "main"); open(os.path.join(SEED, "f"), "w").write("0\n"); g(SEED, "add", "f"); g(SEED, "commit", "-q", "-m", "c0")
g(SEED, "push", "-q", "origin", "main")
CL = {}
for r in ("rq", "rz"):   # two repo clones, made as prepare_wt makes them (by git clone, so .git/hooks and .git/config exist)
    CL[r] = os.path.join(AGROOT, "repos", r); REAL_RUN(["git", "clone", "-q", REMOTE, CL[r]], check=True, capture_output=True)
    bq.REPOS[r] = {"trunk": "main", "slug": f"o/{r}", "path": os.path.join(BASE, "no-runner-clone")}
bq.REPOS["rq"]["setup"] = "setup-rq.sh"
WTA, WTB = os.path.join(AGROOT, "wt", "bq-it-a"), os.path.join(AGROOT, "wt", "bq-it-b")
for w in (WTA, WTB): os.makedirs(w)
ROWS = []
def row(id, repo, areas="docs/x.md", kind="research"):
    ROWS.append("\t".join([id, repo, "@trunk", "opus", f"{id}.md", areas, "-", "s", "t", "-", kind]))
    open(os.path.join(home, "queue.tsv"), "w").write("\n".join(ROWS) + "\n")
for id, repo in (("it-a", "rq"), ("it-b", "rz"), ("baseline-rz", "rq"), ("verify-q", "rz"), ("pw-1", "rq"), ("it-n", "nope"), ("it-l", "rl"), ("it-h", "rh")):
    row(id, repo)
row("pg-1", "rq", areas="programs/vault/src/lib.rs", kind="code")
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
AU = {"enabled": True, "kinds": ["research"], "items": ["*"], "exclude": [], "exclude_areas_re": r"(^|,)programs/|Cargo\.toml|Anchor\.toml"}
def settings(**kw): bq.SETTINGS["agent_user"] = dict(AU, **kw)
RO = ["/home/bark/bark-context", "/home/bark/code/bark-queue", "/home/bark/code/BLOOM", "/home/bark/code/bark-recon", "-/home/bark/code/claude-review",
      "/home/bark/.npm-global", "/home/bark/.local/bin/claude", "-/srv/bark-queue"]
SUDO = []
def fake_run(cmd, *a, **k):
    """Every sudo call is recorded and answered; nothing runs as root or as bark-agent. git on the scratch repos runs for real."""
    if list(cmd[:1]) == ["sudo"]: SUDO.append(list(cmd)); return subprocess.CompletedProcess(cmd, 0, "", "")
    return REAL_RUN(cmd, *a, **k)
bq.subprocess.run = fake_run
def unit(id, wt, prefix="bqa", **kw): return bq.sandbox_cmd(id, wt, ["true"], prefix, **kw)
def props(u): return [u[i + 1] for i in range(u.index("--")) if u[i] == "-p"]
def prop(u, key): return [p.split("=", 1)[1] for p in props(u) if p.split("=", 1)[0] == key]
def binds(u, key="BindPaths"): return [e for v in prop(u, key) for e in v.split()]
def refused(f):
    try: f(); return None
    except bq.SandboxRefused as e: return str(e) or "refused"
def legacy(id, wt, prefix, envf=True):
    """The unit main built before queue-20, for any prefix: every token file, the agent home, all of repos/ and wt/, and reports."""
    T, H = bq.agent_tmpdir(id), bq.HOME
    ps = ["User=bark-agent", "Group=bark-agent", f"WorkingDirectory={wt}", "NoNewPrivileges=yes", "PrivateDevices=yes",
          "ProtectSystem=strict", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes", "ProtectProc=invisible",
          "TemporaryFileSystem=/home /srv", f"BindPaths=/home/bark-agent {AGROOT}/repos {AGROOT}/wt {T}:/tmp {H}/reports",
          "BindReadOnlyPaths=" + " ".join(RO), f"TemporaryFileSystem={H}/state {H}/logs", "InaccessiblePaths=-/home/bark-agent/.codex",
          f"Environment=HOME=/home/bark-agent USER=bark-agent PATH=/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/tmp LANG=C.UTF-8 BQ_ITEM={id} NODE_COMPILE_CACHE=/tmp/v8-compile-cache"]
    ps += ["EnvironmentFile=/home/bark-agent/.config/bark-agent/claude.env", "EnvironmentFile=/home/bark-agent/.config/bark-agent/github.env"] if envf else []
    ps += ["RuntimeMaxSec=" + str(bq.SETTINGS["agent_timeout_min"] * 60 + 120)]
    ps += (["CPUWeight=25", "Nice=10", "IOSchedulingClass=best-effort", "IOSchedulingPriority=6"] if prefix in ("bqs", "bqv") else ["CPUWeight=100"])
    out = ["sudo", "-n", "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec", f"--unit={prefix}-{id}"]
    for p in ps: out += ["-p", p]
    return out + ["--", "true"]
def sees_home(u):
    return [e for k in ("BindPaths", "BindReadOnlyPaths") for e in binds(u, k)
            if any(bq.path_inside(e.lstrip("-").split(":", 1)[0], h) or bq.path_inside(h, e.lstrip("-").split(":", 1)[0]) for h in (LIVE_HOME, AGHOME))]
TOKEN_NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "ETHERSCAN_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR")
def box_ok(u, rw, ro_extra, name, tmp):
    """The shape of every box unit: no secret loaded, no agent home, no reports folder, HOME=/tmp, only these binds."""
    unset = " ".join(prop(u, "UnsetEnvironment")).split()
    return (f"--unit={name}" in u and not prop(u, "EnvironmentFile") and not prop(u, "LoadCredential") and not sees_home(u)
            and binds(u) == rw + [f"{tmp}:/tmp"] and binds(u, "BindReadOnlyPaths") == RO + ro_extra
            and f"{bq.HOME}/reports" not in " ".join(props(u)) and prop(u, "Environment")[0].startswith("HOME=/tmp USER=bark-agent ")
            and all(n in unset for n in TOKEN_NAMES) and "User=bark-agent" in props(u) and "NoNewPrivileges=yes" in props(u)
            and "TemporaryFileSystem=/home /srv" in props(u))

# ---- (1) defaults ----
settings()
check("1 box units are narrowed by default", bq.box_least_privilege() is True)
check("1 agent units keep their binds by default", bq.own_worktree_only() is False)
check("1 the agent unit is unchanged, word for word", unit("it-a", WTA) == legacy("it-a", WTA, "bqa"))
ua = unit("it-a", WTA, etherscan=True)
check("1 an Etherscan item still gets its key in agent units", prop(ua, "EnvironmentFile")[-1:] == [ETH])
it_pw = bq.item_row("pw-1")
check("1 B1 on: a new item runs as bark-agent", bq.agent_mode_for(it_pw) is True)
settings(enabled=False)
check("1 B1 rollback: a new item no longer runs as bark-agent", bq.agent_mode_for(it_pw) is False
      and bq.sandbox_plan(it_pw)[1] == "agent_user.enabled is off")
check("1 B1 rollback: items already under /srv keep narrow box units",
      box_ok(unit("it-a", WTA, "bqs"), [WTA], [CL["rq"]], "bqs-it-a", bq.agent_tmpdir("it-a")))
settings()

# ---- (2) the bqs- setup unit ----
us = unit("it-a", WTA, "bqs", etherscan=True)
check("2 setup unit: no token, no agent home, own worktree only", box_ok(us, [WTA], [CL["rq"]], "bqs-it-a", bq.agent_tmpdir("it-a")))
check("2 setup unit: no other worktree, no other clone, no root", not any(p in " ".join(props(us)) for p in (WTB, CL["rz"], AGROOT + "/wt ", AGROOT + "/repos ")))
check("2 setup unit: the Etherscan key is never loaded", ETH not in " ".join(us))
check("2 setup unit: it starts in its worktree", f"WorkingDirectory={WTA}" in props(us))

# ---- (3) bqv- units ----
for uid, tmp_id, repo in (("later-it-a", "later-it-a", "rq"), ("verify-it-b", "verify-it-b", "rz"), ("baseline-rz", "baseline-rz", "rz"),
                          ("later-baseline-rz", "later-baseline-rz", "rq"), ("later-verify-q", "later-verify-q", "rz")):
    uv = unit(uid, "/tmp/wt", "bqv")
    check(f"3 bqv-{uid}: no worktree read-write, the {repo} clone read-only", box_ok(uv, [], [CL[repo]], f"bqv-{uid}", bq.agent_tmpdir(tmp_id)))
for uid, why in (("it-a", "a bare item id is no runner unit name"), ("baseline-nope", "a repo not in repos.json"),
                 ("baseline-../rq", "a path as a repo"), ("verify-it-n", "an item whose repo is unknown"), ("later-gone", "no queue row")):
    r = refused(lambda: unit(uid, "/tmp/wt", "bqv"))
    check(f"3 bqv-{uid} refused: {why} ({r})", r and "no clone is bound" in r)

# ---- (4) readonly_token on: box units need no token check ----
AS_AGENT = []
_as = bq.as_agent
bq.as_agent = lambda args, timeout=30: (AS_AGENT.append(list(args)), subprocess.CompletedProcess(args, 1, b"", b"denied"))[1]
ENVD = os.path.join(BASE, "agent-env")
settings(readonly_token=True, token_ro_file=os.path.join(BASE, "missing-ro.env"), token_write_file=os.path.join(BASE, "missing-w.env"), agent_env_dir=ENVD)
try:
    u4s, u4v = unit("it-a", WTA, "bqs"), unit("later-it-a", "/tmp/wt", "bqv")
    check("4 box units start with broken token files", box_ok(u4s, [WTA], [CL["rq"]], "bqs-it-a", bq.agent_tmpdir("it-a"))
          and box_ok(u4v, [], [CL["rq"]], "bqv-later-it-a", bq.agent_tmpdir("later-it-a")))
    check("4 box units read and copy no token file", not AS_AGENT and not os.path.exists(ENVD))
    try: unit("it-a", WTA); r4 = None
    except bq.AgentTokenRefused as e: r4 = str(e)
    check(f"4 the agent unit still runs the check and refuses ({r4})", r4 and "write token file" in r4)
finally: bq.as_agent = _as
settings()

# ---- (5) adversarial binds ----
LNK = os.path.join(AGROOT, "wt", "bq-link"); os.symlink(WTB, LNK)
LHOME = os.path.join(AGROOT, "wt", "bq-home"); os.symlink(AGHOME, LHOME)
LROOT = os.path.join(AGROOT, "wt", "bq-root"); os.symlink(os.path.join(AGROOT, "wt"), LROOT)
COLON = os.path.join(AGROOT, "wt", "bq-x:"); os.makedirs(COLON)
SPACE = os.path.join(AGROOT, "wt", "bq-x y"); os.makedirs(SPACE)
CASES = {"a link to another worktree": (LNK, "has a link"), "a link to the agent home": (LHOME, "has a link"),
         "a link to all worktrees": (LROOT, "has a link"), "the worktree root itself": (os.path.join(AGROOT, "wt"), "not a folder of its own"),
         "a .. escape into a clone": (os.path.join(AGROOT, "wt", "..", "repos", "rq"), "not a folder of its own"),
         "a colon, read as source:target": (COLON + "/home", "not a plain absolute path"), "a space, read as two binds": (SPACE, "not a plain absolute path"),
         "a worktree outside the agent root": ("/home/bark/code/wt/bq-it-a", "not a folder of its own"),
         "a relative path": ("wt/bq-it-a", "not a plain absolute path"), "no folder there": (os.path.join(AGROOT, "wt", "bq-gone"), "is not a folder"),
         "an empty path": ("", "not a plain absolute path")}
for label, (wt, want) in CASES.items():
    r = refused(lambda: unit("it-a", wt, "bqs"))
    check(f"5 setup refused: {label} ({r})", r and want in r)
check("5 a trailing slash is the same worktree", box_ok(unit("it-a", WTA + "/", "bqs"), [WTA], [CL["rq"]], "bqs-it-a", bq.agent_tmpdir("it-a")))
os.symlink(os.path.join(BASE, "srv"), os.path.join(BASE, "srv-link"))   # a /srv that links to another disk is the host's own
LR = os.path.join(BASE, "srv-link", "bark-work"); bq.AGENT_ROOT = LR
try:
    ul = unit("it-a", LR + "/wt/bq-it-a", "bqs")
    check("5 a link above the agent root is allowed", box_ok(ul, [LR + "/wt/bq-it-a"], [LR + "/repos/rq"], "bqs-it-a", bq.agent_tmpdir("it-a")))
    r = refused(lambda: unit("it-a", LR + "/wt/bq-link", "bqs"))
    check(f"5 below it a link is still refused ({r})", r and "has a link" in r)
finally: bq.AGENT_ROOT = AGROOT
os.symlink(AGHOME, os.path.join(AGROOT, "repos", "rl")); bq.REPOS["rl"] = dict(bq.REPOS["rz"], slug="o/rl")
for f, label in ((lambda: unit("it-l", WTA, "bqs"), "setup"), (lambda: unit("baseline-rl", "/tmp/wt", "bqv"), "baseline")):
    r = refused(f)
    check(f"5 a clone linking to the agent home: {label} refused ({r})", r and "has a link" in r and "the clone" in r)
for id, label in (("it-n", "a repo not in repos.json"), ("no-row", "no queue row")):
    r = refused(lambda: unit(id, WTA, "bqs"))
    check(f"5 setup refused: {label} ({r})", r and "no clone is bound" in r)
for p in ("bqx", "", "bqa-x"):
    check(f"5 unknown unit kind {p!r} refused", refused(lambda: unit("it-a", WTA, p)))
POOL2 = "/home/bark-agent/.claude-pool2"
check("5 a box unit never gets a Claude login", "never gets a Claude login" in (refused(lambda: unit("later-it-a", "/tmp/wt", "bqv", claude_dir=POOL2)) or ""))
EXTRA = ["EnvironmentFile=/x/secret.env", " EnvironmentFile =/x/b.env", "LoadCredential=tok:/x/t", "SetCredential=tok:v", "ImportCredential=tok*",
         "PassEnvironment=GH_TOKEN", f"BindPaths={AGHOME}/.npm /data/ok", f"BindReadOnlyPaths=-{BASE} /data/ro", f"BindReadOnlyPaths={AGHOME}/.config",
         f"BindPaths=-{LHOME}:/mnt/h", "CPUQuota=50%", "MemoryMax=8G"]
settings(extra_properties=EXTRA, ro_paths=RO + [AGHOME + "/.claude", BASE, "-" + LHOME])   # BASE holds the agent home, as /home does
u5 = unit("it-a", WTA, "bqs")
check("5 settings add no secret or agent home to box units", not prop(u5, "EnvironmentFile") and not prop(u5, "LoadCredential")
      and not prop(u5, "SetCredential") and not prop(u5, "ImportCredential") and not prop(u5, "PassEnvironment") and not sees_home(u5))
check("5 the safe extra properties stay", props(u5)[-5:-1] == ["BindPaths=/data/ok", "BindReadOnlyPaths=/data/ro", "CPUQuota=50%", "MemoryMax=8G"])
check("5 ro_paths in or above the agent home are dropped", prop(u5, "BindReadOnlyPaths")[0].split() == RO + [CL["rq"]])
u5a = unit("it-a", WTA)
check("5 the agent unit takes extra_properties and ro_paths as before", props(u5a)[-len(EXTRA):] == EXTRA
      and prop(u5a, "BindReadOnlyPaths")[0].split() == RO + [AGHOME + "/.claude", BASE, "-" + LHOME])
settings(programs_enabled=True, programs_toolchain={"ro": [AGHOME + "/.cargo", "/home/bark/.rustup"]})
u5p = unit("pg-1", WTA, "bqs")
check("5 programs setup unit: toolchain yes, agent home no", "BindReadOnlyPaths=/home/bark/.rustup" in props(u5p) and not sees_home(u5p))
settings()

# ---- (6) rollback ----
for off in (False, 0, "false", "off", "no"):
    settings(box_least_privilege=off)
    check(f"6 box_least_privilege={off!r}: the units from before, word for word", bq.box_least_privilege() is False
          and unit("it-a", WTA, "bqs") == legacy("it-a", WTA, "bqs") and unit("later-it-a", "/tmp/wt", "bqv") == legacy("later-it-a", "/tmp/wt", "bqv"))
for on in (True, None, 1, "yes", "maybe", [], {}):
    settings(box_least_privilege=on)
    check(f"6 box_least_privilege={on!r} keeps box units narrowed", bq.box_least_privilege() is True and not prop(unit("it-a", WTA, "bqs"), "EnvironmentFile"))
settings()

# ---- (7) agent_user.own_worktree_only ----
settings(own_worktree_only=True)
u7 = unit("it-a", WTA)
check("7 the agent unit binds its own worktree and clone only", binds(u7) == [LIVE_HOME, CL["rq"], WTA, f"{bq.agent_tmpdir('it-a')}:/tmp", f"{bq.HOME}/reports"])
check("7 that clone's hooks and git config are read-only", binds(u7, "BindReadOnlyPaths") == RO + [CL["rq"] + "/.git/hooks", CL["rq"] + "/.git/config"])
check("7 the agent unit keeps its token files", prop(u7, "EnvironmentFile") == ["/home/bark-agent/.config/bark-agent/claude.env", "/home/bark-agent/.config/bark-agent/github.env"])
check("7 everything else is as before", [p for p in props(u7) if not p.startswith(("BindPaths=", "BindReadOnlyPaths="))]
      == [p for p in props(legacy("it-a", WTA, "bqa")) if not p.startswith(("BindPaths=", "BindReadOnlyPaths="))])
check("7 no other worktree or clone", not any(p in " ".join(props(u7)) for p in (WTB, CL["rz"], AGROOT + "/wt ", AGROOT + "/repos ")))
uu = bq.sandbox_cmd("usage-pool2", "/tmp", ["claude"], "bqa", claude_dir=POOL2)
check("7 the pool usage read binds no worktree and no clone", binds(uu) == [LIVE_HOME, f"{bq.agent_tmpdir('usage-pool2')}:/tmp", f"{bq.HOME}/reports"]
      and binds(uu, "BindReadOnlyPaths") == RO)
RH = os.path.join(AGROOT, "repos", "rh"); os.makedirs(RH + "/.git"); open(RH + "/.git/config", "w").write("[core]\n"); bq.REPOS["rh"] = dict(bq.REPOS["rz"])
r = refused(lambda: unit("it-h", WTA))
check(f"7 a clone with no hooks folder is refused ({r})", r and "the hooks folder" in r and "is not a folder" in r)
os.makedirs(RH + "/.git/hooks"); os.remove(RH + "/.git/config"); os.symlink(os.path.join(AGHOME, ".config", "bark-agent", "github.env"), RH + "/.git/config")
r = refused(lambda: unit("it-h", WTA))
check(f"7 a git config that is a link is refused ({r})", r and "the git config" in r and "has a link" in r)
r = refused(lambda: unit("it-a", LNK))
check(f"7 a linked worktree is refused for the agent too ({r})", r and "has a link" in r)
settings()

# ---- (8) the real call sites ----
class FakePopen:
    seen = []
    def __init__(self, cmd, *a, **k): FakePopen.seen.append(list(cmd)); self.returncode = 0; self.pid = 0; self.stdin = None
    def communicate(self, timeout=None, input=None): return "out\n", ""
    def wait(self, timeout=None): return 0
bq.agent_git_cmd = lambda args, env=None: ["git"] + list(args)   # bark-agent-git stand-in: the same git, as this user
SUDO.clear()
wt, br = bq.prepare_wt(it_pw, "main", False)   # real git on the scratch clone; the sudo calls are only recorded
sr = [c for c in SUDO if c[2:3] == ["systemd-run"]]
check(f"8 prepare_wt makes the worktree in the agent root ({wt})", wt == os.path.join(AGROOT, "wt", "bq-pw-1") and br == f"queue/pw-1-{datetime.date.today().isoformat()}")
check("8 prepare_wt's npm ci runs in a box unit", len(sr) == 1 and box_ok(sr[0], [wt], [CL["rq"]], "bqs-pw-1", bq.agent_tmpdir("pw-1"))
      and sr[0][-3:] == ["bash", "-c", "npm ci --no-audit --no-fund && mkdir -p dist"])
bq.subprocess.Popen = FakePopen   # subprocess.run uses Popen too: from here on no real process starts
try:
    d = bq.agent_tmpdir("later-it-a")
    rc, o = bq.later_gates_run("it-a", d + "/wt", d, "true", True, "0" * 16)
    lu = FakePopen.seen[-1] if FakePopen.seen else []
    check("8 later_gates_run builds a box unit", rc == 0 and box_ok(lu, [], [CL["rq"]], "bqv-later-it-a", d) and "WorkingDirectory=/tmp/wt" in props(lu)
          and lu[-3:] == ["bash", "-c", "export CI=true; true"])
    vd = bq.agent_tmpdir("verify-it-b")
    rv = bq.vc_run_step("it-b", vd + "/wt", "true", 10)
    vu = FakePopen.seen[-1] if FakePopen.seen else []
    check("8 vc_run_step builds a box unit", rv[0] == 0 and box_ok(vu, [], [CL["rz"]], "bqv-verify-it-b", vd))
    rt = bq.tb_run_step("rz", bq.tb_worktree("rz"), "true", 10)
    tu = FakePopen.seen[-1] if FakePopen.seen else []
    check("8 tb_run_step builds a box unit", rt[0] == 0 and box_ok(tu, [], [CL["rz"]], "bqv-baseline-rz", bq.agent_tmpdir("baseline-rz")))
    FakePopen.seen.clear(); bq.sdir("it-a"); bq.sdir("no-row")   # run_cmd writes state/<id>/agent.pid
    rc = bq.run_cmd(["claude", "-p", "x"], WTA, bq.P("logs", "a.json"), use_token=True, id="it-a")
    au = FakePopen.seen[-1] if FakePopen.seen else []
    check("8 run_cmd: the agent unit as before, tokens included", rc == 0 and au[:au.index("--")] == legacy("it-a", WTA, "bqa")[:-2])
    settings(own_worktree_only=True); FakePopen.seen.clear()
    rc = bq.run_cmd(["claude", "-p", "x"], WTA, bq.P("logs", "b.json"), use_token=True, id="no-row")
    res = json.load(open(bq.P("logs", "b.json")))
    check(f"8 run_cmd: refused binds start nothing ({res.get('result', '')[:90]})", rc == 1 and not FakePopen.seen and res.get("is_error")
          and "sandbox binds refused" in res.get("result", "") and "no agent session started" in res.get("result", ""))
    rc = bq.run_cmd(["claude", "-p", "x"], WTA, bq.P("logs", "c.json"), use_token=True, id="it-a")
    check("8 run_cmd: own_worktree_only narrows the agent unit", rc == 0 and FakePopen.seen and binds(FakePopen.seen[-1])[1:3] == [CL["rq"], WTA])
    settings()
finally:
    bq.subprocess.Popen = REAL_POPEN
check("8 no real sudo, systemd or unit stop ran", all(c[0] == "sudo" for c in SUDO) and bq.subprocess.run is fake_run)

# ---- (9) queue-65b: the codex login folder is hidden from every unit that binds the agent home, except a codex unit ----
CX = "-/home/bark-agent/.codex"   # "-": a unit still starts before the one-time login has made the folder
settings()
for name, u9 in (("a Claude agent unit", unit("it-a", WTA)), ("an Etherscan agent unit", unit("it-a", WTA, etherscan=True)),
                 ("a second-pool Claude unit", unit("it-a", WTA, claude_dir=POOL2))):
    check(f"9 {name} binds the agent home and hides the codex folder once", LIVE_HOME in binds(u9) and prop(u9, "InaccessiblePaths") == [CX])
settings(own_worktree_only=True)
check("9 own_worktree_only keeps the codex folder hidden", prop(unit("it-a", WTA), "InaccessiblePaths") == [CX])
cu = unit("it-a", WTA, codex_home=bq.CODEX_HOME_AGENT)
settings()
check("9 own_worktree_only: a codex unit still reaches its own login", not prop(cu, "InaccessiblePaths") and LIVE_HOME in binds(cu))
cu = unit("it-a", WTA, codex_home=bq.CODEX_HOME_AGENT)
check("9 a codex unit reaches its own login: no InaccessiblePaths, CODEX_HOME set, the agent home bound",
      not prop(cu, "InaccessiblePaths") and not any(".codex" in p and not p.startswith("Environment=CODEX_HOME=") for p in props(cu))
      and "CODEX_HOME=" + bq.CODEX_HOME_AGENT in prop(cu, "Environment") and LIVE_HOME in binds(cu))
for name, u9 in (("bqs setup", unit("it-a", WTA, "bqs")), ("bqv later gates", unit("later-it-a", "/tmp/wt", "bqv"))):
    check(f"9 a box unit ({name}) never binds the agent home and needs no InaccessiblePaths", not sees_home(u9) and not prop(u9, "InaccessiblePaths"))
settings(box_least_privilege=False)
for name, u9 in (("bqs setup", unit("it-a", WTA, "bqs")), ("bqv later gates", unit("later-it-a", "/tmp/wt", "bqv"))):
    check(f"9 rollback: a wide {name} unit binds the agent home and hides that folder", LIVE_HOME in binds(u9) and prop(u9, "InaccessiblePaths") == [CX])
settings()
for kw in ({"codex_home": CX.lstrip("-") + "/"}, {"codex_home": "/home/bark/.codex"}, {"codex_home": bq.CODEX_HOME_AGENT, "claude_dir": POOL2}):
    check(f"9 no other codex_home or mix opens the folder ({kw})", refused(lambda: unit("it-a", WTA, **kw)) is not None)

# ---- (10) PR-BQ-B: build-cache binds ----
NM, SEEDTAR = "/srv/bark-build-cache/node_modules/k-node22/node_modules", "/srv/bark-build-cache/seeds/rq/s/node22/seed.tar"
for name, uid, wt_, pre in (("bqv check", "verify-it-b", "/tmp/wt", "bqv"), ("bqv baseline", "baseline-rz", "/tmp/wt", "bqv"), ("bqs setup", "it-a", WTA, "bqs")):
    plain = unit(uid, wt_, pre); check(f"10 {name}: no cache binds, the unit of before word for word", unit(uid, wt_, pre, ro_binds=()) == plain)
    b = [NM + (":/tmp/wt/node_modules" if pre == "bqv" else ""), SEEDTAR]; withb = unit(uid, wt_, pre, ro_binds=b); extra = "BindReadOnlyPaths=" + " ".join(b)
    i = withb.index(extra); check(f"10 {name}: the only difference is one read-only bind property", withb[:i - 1] + withb[i + 1:] == plain and withb[i - 1] == "-p" and i < withb.index("--"))
check("10 bqv-seed-<repo> sees that repo's clone read-only and nothing else", box_ok(unit("seed-rz", "/tmp/wt", "bqv"), [], [CL["rz"]], "bqv-seed-rz", bq.agent_tmpdir("seed-rz")))
check("10 bqv-seed of an unknown repo is refused", "no clone is bound" in (refused(lambda: unit("seed-nope", "/tmp/wt", "bqv")) or ""))
check("10 an agent unit never gets a cache bind", "only a setup or gate unit" in (refused(lambda: unit("it-a", WTA, ro_binds=[NM])) or ""))
for bad in (NM + ":/tmp/wt", NM + ":/etc", NM + ":", NM + ":/tmp/wt/node_modules:rw", "-" + NM, "relative/x", "/srv/x y", "/srv/a/../b", AGROOT + "/wt/bq-it-b", AGROOT, bq.AGENT_HOME + "/.config", os.path.dirname(bq.AGENT_HOME), "/"):
    check(f"10 refused as a cache bind: {bad}", "is not a build-cache bind" in (refused(lambda: unit("verify-it-b", "/tmp/wt", "bqv", ro_binds=[bad])) or ""))
check("9 no real sudo or systemd ran", all(c[0] == "sudo" for c in SUDO) and bq.subprocess.run is fake_run)
bq.subprocess.run = REAL_RUN

shutil.rmtree(BASE, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_sandbox: all probes pass")
