"""queue-60-second-claude-pool (owner 17 Dec 2026, B1 A).
A second Claude account is a second Claude pool.
Run: python3 -I tests/test_claude_pools.py

The probes run in a scratch BQ_HOME, as a dry run.
They use stub agents and a PR fixture: no network, gh or sandbox.
The agent home is a scratch folder too (POOL_DIR_ROOT).
So the second pool's config_dir is a real, watched folder.

Groups:
 (1) settings claude_pools: two valid pools are kept.
     Every malformed or unsafe list falls back to the first pool.
 (2) One pool, the default, behaves as before.
     The agent unit, pause file, texts, STATUS.md and CLI stay.
 (3) A usage limit on pool 2 pauses only pool 2.
     Pool 1 keeps starting items.
     Rows on the paused pool give back their lanes.
     They wait in the queue and keep their areas.
 (4) A resumed item keeps the pool its session started on.
 (5) Both pools' lanes are summed and capped at pace.max_slots (8).
     Each pool keeps to its own lanes.
 (6) Pool 2's /usage runs in the sandbox with its config_dir.
     It is paced in its own state entry.
 (7) STATUS.md and the CLI show each pool's lanes, pause, week.
 (8) Fable per pool: its pause, Opus stand-in and paced mode.
 (9) Agent calls on pool 2 get only the folder path.
     Off the sandbox they never start.
     Every agent is denied its login file; the rest stays open.
 (10) No credential content is ever read.
     Nothing under the config_dir is opened, listed or read.
     A canary never leaks."""
import os, sys, tempfile, importlib.util, json, shutil, time, threading, io, contextlib, types, builtins, secrets, subprocess, re, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqpools-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
_tm = json.load(open(os.path.join(home, "models.json"))); _tm["fable"] = {"runner": "claude", "model": "fable", "effort": "high"}; open(os.path.join(home, "models.json"), "w").write(json.dumps(_tm))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
SETTINGS_FILE = os.path.join(home, "settings.json")
AGENT_HOME = os.path.join(home, "agent-home")           # stands in for /home/bark-agent
POOL2_DIR = os.path.join(AGENT_HOME, ".claude-pool2")   # the second account's CLAUDE_CONFIG_DIR
os.makedirs(POOL2_DIR)
BASE = {"claude_slots": 3, "pace": {"enabled": True, "min_slots": 3, "max_slots": 8}, "brake_open_prs": 50, "brake_total_prs": 50,
        "rate_limit_max_retries": 1}
TWO = [{"name": "pool1"}, {"name": "pool2", "config_dir": POOL2_DIR}]
json.dump(BASE, open(SETTINGS_FILE, "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_FIXTURE_PRS=FX,
                  BQ_FAKE_RESET_SECONDS="3600", BQ_OPENCODE_READY="1")
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
# Zero Fable (27 Dec 2026): production refuses this route. These probes keep the dormant per-pool Fable machinery covered.
assert bq.resolve_model("fable") is None
bq.fable_refused = lambda spec: False
bq.POOL_DIR_ROOT = AGENT_HOME
bq.reload_settings()
bq.load_per_cpu = lambda: 0.0                        # the shared server's load must not hold the probe's starts
bq.host_hold_reason = lambda pool, now=None: None    # nor the host guard
bq._swept[0] = time.time(); bq._resync[0] = time.time()
bq.sweep_effort_grants = lambda: None
REAL_RUN_ITEM, REAL_RUN, REAL_POPEN, REAL_SLEEP = bq.run_item, bq.subprocess.run, bq.subprocess.Popen, bq.time.sleep
fails = []
GROUP = ["0"]
# a broken pause rule must fail this file, not hang the gate: past four minutes it stops with an error
GUARD = threading.Timer(240, lambda: (print(f"test_claude_pools: stopped after 240 s in group ({GROUP[0]})", flush=True), os._exit(2)))
GUARD.daemon = True; GUARD.start()
def check(name, cond):
    if not cond: fails.append(f"({GROUP[0]}) {name}")
NOW = time.time()
CANARY = "canary-" + secrets.token_hex(6)   # built at run time; it stands for the account's login data
open(os.path.join(POOL2_DIR, ".credentials.json"), "w").write(json.dumps({"login": CANARY}) + "\n")

def settings(**kw):
    s = json.loads(json.dumps(BASE)); s.update(kw); json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()
def pool(name): return bq.pool_named(name)
def reading(name, lanes, week, session=10):
    """A pool's state entry after one good /usage step.
    The first pool's top level keeps the other entries."""
    st = {"lanes": lanes, "samples": [[NOW - 60, week, session, None]], "reset": NOW + 50 * 3600, "last_tick": NOW - 60, "last_why": f"probe {name}"}
    p = pool(name)
    if p.get("config_dir"): bq.pace_save(st, p)
    else: d = bq.pace_doc(); d.update(st); bq.pace_save(d, p)
def row(id, areas=None, model="opus", kind="-"):
    return {"id": id, "repo": "r", "base": "@trunk", "model": model, "prompt_file": "p.md", "areas": areas or f"packages/{id}/",
            "depends": "-", "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": kind}
def write_queue(rows): open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
def reset_state():
    shutil.rmtree(os.path.join(home, "state")); os.makedirs(os.path.join(home, "state"))
    bq._pace["unreadable_since"] = None; bq._pace["pool"].clear()
def logtext():
    try: return open(os.path.join(home, "logs", "runner.log")).read()
    except OSError: return ""
def pace_log():
    try: return open(os.path.join(home, "logs", "pace.log")).read()
    except OSError: return ""
def pause_files(): return sorted(n for n in os.listdir(bq.P("state")) if n.startswith("pause-"))
def drop(path):
    if os.path.exists(path): os.remove(path)
def jload(path):
    try: return json.load(open(path))
    except (OSError, ValueError): return {}
def entry(doc, name): return (doc.get("pools") or {}).get(name) or {}
def fake_run(rec, out="", rc=0, exc=None):
    def run(cmd, *a, **k):
        rec.append(list(cmd))
        if exc and "systemd-run" in cmd: raise exc
        return types.SimpleNamespace(returncode=rc if "systemd-run" in cmd else 0, stdout=out if "systemd-run" in cmd else "", stderr="")
    return run
class FakePopen:
    seen = []
    def __init__(self, cmd, **kw): FakePopen.seen.append(list(cmd)); self.pid = 4242; self.stdin = None; self.returncode = 0
    def wait(self, timeout=None): return 0
def cli(fn, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out): rc = fn(types.SimpleNamespace(**kw))
    return rc, out.getvalue()
started = []; RELEASE = threading.Event()
def fake_run_item(it):
    started.append(it["id"]); RELEASE.wait(60)   # the item holds its lane until the probe lets it go
workers, running = {}, {}
def loop(n=1, run=None):
    bq.run_item = run or fake_run_item; bq.time.sleep = lambda s: None
    try:
        for _ in range(n): bq._loop_once(workers, running)
    finally: bq.run_item = REAL_RUN_ITEM; bq.time.sleep = REAL_SLEEP
def free_lanes():
    RELEASE.set()
    for t in list(workers.values()):
        if hasattr(t, "join"): t.join(10)
    workers.clear(); running.clear(); started.clear(); RELEASE.clear()
USAGE_OUT = ("Current session: 12% used\n" "Current week (all models): 33% used · " "resets Dec 24, 7am (Europe/Stockholm)\n"
             "Current week (Fable): 20% used · resets Dec 24, 7am (Europe/Stockholm)\n")

# ---- (1) settings claude_pools ----
GROUP[0] = "1"
ok, why = bq.pools_check(TWO)
check("two valid pools are kept in order", why == "" and ok == [{"name": "pool1", "config_dir": None}, {"name": "pool2", "config_dir": POOL2_DIR}])
check("no setting means one pool", bq.pools_check(None) == ([{"name": "pool1", "config_dir": None}], ""))
ok, why = bq.pools_check([{"name": "main", "_note": "T3"}, {"name": "ultra-2", "config_dir": AGENT_HOME + "/.claude-ultra-2", "_by": "T3"}])
check("note keys are ignored and names are free", why == "" and [p["name"] for p in ok] == ["main", "ultra-2"])
P2 = lambda d: [{"name": "pool1"}, {"name": "pool2", "config_dir": d}]
BAD = {"not a list": {"name": "pool1"}, "an empty list": [], "an entry that is text": [{"name": "pool1"}, "pool2"],
       "an unknown key": [{"name": "pool1"}, {"name": "pool2", "config_dir": POOL2_DIR, "token": CANARY}],
       "a name with a space": [{"name": "pool1"}, {"name": "pool 2", "config_dir": POOL2_DIR}],
       "a long name": [{"name": "pool1"}, {"name": "p" * 25, "config_dir": POOL2_DIR}],
       "a name used twice": [{"name": "pool1"}, {"name": "pool1", "config_dir": POOL2_DIR}],
       "a first pool with a folder": [{"name": "pool1", "config_dir": POOL2_DIR}],
       "a second pool without one": [{"name": "pool1"}, {"name": "pool2"}],
       "a folder used twice": [{"name": "pool1"}, {"name": "pool2", "config_dir": POOL2_DIR}, {"name": "pool3", "config_dir": POOL2_DIR}],
       "a relative folder": P2(".claude-pool2"), "the agent's own .claude": P2(AGENT_HOME + "/.claude"),
       "the agent home itself": P2(AGENT_HOME), "a .. escape": P2(AGENT_HOME + "/.claude-x/../../etc"),
       "a nested folder": P2(POOL2_DIR + "/sub"), "a slash at the end": P2(POOL2_DIR + "/"),
       "a double slash": P2(AGENT_HOME + "//.claude-pool2"), "the ssh folder": P2(AGENT_HOME + "/.ssh"),
       "the token folder": P2(AGENT_HOME + "/.config/bark-agent"), "another home": P2("/home/bark/.claude-pool2"),
       "a look-alike home": P2(AGENT_HOME + "-x/.claude-pool2"), "a number": P2(5), "a newline": P2(POOL2_DIR + "\n"),
       "capital letters": P2(AGENT_HOME + "/.claude-Pool2")}
for label, raw in BAD.items():
    ok, why = bq.pools_check(raw)
    check(f"refused: {label}", bool(why) and ok == [{"name": "pool1", "config_dir": None}] and CANARY not in why)
check("a bad first name falls back to pool1", bq.pools_check([{"name": "Pool 1"}])[0] == [{"name": "pool1", "config_dir": None}])
settings(claude_pools=BAD["an unknown key"])
check("a refused list runs one pool", not bq.multi_pool() and bq.claude_pools() == [{"name": "pool1", "config_dir": None}])
check("the fault names the key, never its value", "token" in bq.pools_fault() and CANARY not in bq.pools_fault())
check("the fault is logged once", logtext().count("settings claude_pools ignored") == 1 and CANARY not in logtext())
bq.claude_pools(); bq.reload_settings()
check("the same fault is not logged again", logtext().count("settings claude_pools ignored") == 1)
bq.render_status([], None, {}, (0, 50, 0, 50)); md = open(bq.P("STATUS.md")).read()
check("STATUS.md warns about the refused list", "**WARNING: settings claude_pools ignored**" in md and "- Claude pools:" not in md)
try: bq.sandbox_cmd("x-1", "/srv/bark-work/wt/bq-x-1", ["claude"], claude_dir=AGENT_HOME + "/.ssh"); raised = False
except ValueError: raised = True
check("the agent unit refuses a folder the check refuses", raised)

# ---- (2) one pool, the default: as before ----
GROUP[0] = "2"
settings(); reset_state()
check("the default is one pool named pool1", bq.claude_pools() == [{"name": "pool1", "config_dir": None}] and not bq.multi_pool() and bq.pools_fault() == "")
rec = []; bq.subprocess.run = fake_run(rec)
try: sc = bq.sandbox_cmd("x-1", "/srv/bark-work/wt/bq-x-1", ["claude", "-p", "hi"])
finally: bq.subprocess.run = REAL_RUN
T = bq.agent_tmpdir("x-1"); H = bq.HOME
RO = ["/home/bark/bark-context", "/home/bark/code/bark-queue", "/home/bark/code/BLOOM", "/home/bark/code/bark-recon", "-/home/bark/code/claude-review",
      "/home/bark/.npm-global", "/home/bark/.local/bin/claude", "-/srv/bark-queue"]
PROPS = ["User=bark-agent", "Group=bark-agent", "WorkingDirectory=/srv/bark-work/wt/bq-x-1", "NoNewPrivileges=yes", "PrivateDevices=yes",
         "ProtectSystem=strict", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes", "ProtectProc=invisible",
         "TemporaryFileSystem=/home /srv", f"BindPaths=/home/bark-agent /srv/bark-work/repos /srv/bark-work/wt {T}:/tmp {H}/reports",
         "BindReadOnlyPaths=" + " ".join(RO), f"TemporaryFileSystem={H}/state {H}/logs", "InaccessiblePaths=-/home/bark-agent/.codex",
         "Environment=HOME=/home/bark-agent USER=bark-agent PATH=/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/tmp LANG=C.UTF-8 BQ_ITEM=x-1 NODE_COMPILE_CACHE=/tmp/v8-compile-cache",
         "EnvironmentFile=/home/bark-agent/.config/bark-agent/claude.env", "EnvironmentFile=/home/bark-agent/.config/bark-agent/github.env",
         "RuntimeMaxSec=" + str(bq.SETTINGS["agent_timeout_min"] * 60 + 120),
         "CPUWeight=100"]
GOLD = ["sudo", "-n", "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec", "--unit=bqa-x-1"]
for p_ in PROPS: GOLD += ["-p", p_]
check("the agent unit is the one from before, word for word", sc == GOLD + ["--", "claude", "-p", "hi"])
# queue-65b: that word-for-word unit hides the codex login folder (PROPS above); a codex unit, which needs that folder, does not
bq.subprocess.run = fake_run(rec)
try: cx = bq.sandbox_cmd("x-1", "/srv/bark-work/wt/bq-x-1", ["codex", "exec"], codex_home=bq.CODEX_HOME_AGENT)
finally: bq.subprocess.run = REAL_RUN
check("a codex unit can still reach its own login folder", "InaccessiblePaths=-/home/bark-agent/.codex" not in cx
      and not any(p.startswith("InaccessiblePaths=") for p in cx) and "Environment=CODEX_HOME=/home/bark-agent/.codex" in cx
      and f"BindPaths=/home/bark-agent /srv/bark-work/repos /srv/bark-work/wt {H}/reports" in cx and "TemporaryFileSystem=/tmp:mode=1777" in cx)
bq.sdir("one-a"); FakePopen.seen.clear(); bq.subprocess.run, bq.subprocess.Popen = fake_run(rec), FakePopen
try: rc = bq.run_cmd(["claude", "-p", "x"], "/srv/bark-work/wt/bq-one-a", bq.P("logs", "one-a.json"), use_token=True, id="one-a")
finally: bq.subprocess.run, bq.subprocess.Popen = REAL_RUN, REAL_POPEN
u = FakePopen.seen[0] if FakePopen.seen else []
check("a Claude call loads the token file as before", rc == 0 and "EnvironmentFile=/home/bark-agent/.config/bark-agent/claude.env" in u
      and not any("CLAUDE_CONFIG_DIR" in x or "UnsetEnvironment" in x for x in u))
bq.set_pause(NOW + 600, "claude")
check("a Claude limit writes state/pause-until", pause_files() == ["pause-until"] and bq.pause_file("claude") == bq.P("state", "pause-until"))
bq.set_pause(NOW + 600, "fable")
check("a Fable limit writes state/pause-fable", pause_files() == ["pause-fable", "pause-until"])
check("the phase text names no pool", bq.phase_text("implement", bq.resolve_model("opus")).endswith("(high, claude pool)"))
write_queue([row("one-a"), row("one-b", model="haiku")]); loop()
w = bq.sget("one-a", "waiting") or ""
check("the pause wait text is the old one", re.fullmatch(r"claude usage-limit pause until \d\d:\d\d \S+", w) is not None)
check("Haiku waits on the same pause", (bq.sget("one-b", "waiting") or "").startswith("haiku usage-limit pause until"))
waits = []; real_wp = bq.wait_pause; bq.wait_pause = lambda id=None, provider="claude", what=None: waits.append(provider)
os.makedirs(bq.P("dry-wt", "one-a"), exist_ok=True)
try: ok1 = bq.run_agent("one-a", "implement", bq.resolve_model("opus"), bq.P("dry-wt", "one-a"), "do it", "implement", "resume")
except bq.PoolPaused: ok1 = (None, "given back")
finally: bq.wait_pause = real_wp
check("a call on the paused pool waits in its worker", waits == ["claude"] and ok1[0] is True)
drop(bq.P("state", "pause-until")); drop(bq.P("state", "pause-fable"))
settings(claude_slots=1, pace={"enabled": False}); write_queue([row("one-a")]); loop()
check("one item starts, logged as before", started == ["one-a"] and any(l.endswith(" one-a: claimed and started (claude pool)") for l in logtext().splitlines()))
check("no pool is recorded for the item", bq.sget("one-a", "pool") is None)
write_queue([row("one-a"), row("one-c")]); loop()
check("a full lane gives the old text", bq.sget("one-c", "waiting") == "ready: waiting for a free claude lane (1 in use)")
free_lanes(); settings()
bq.render_status(bq.parse_tsv(bq.QUEUE_TSV), None, {}, (0, 50, 0, 50)); md = open(bq.P("STATUS.md")).read()
check("STATUS.md has no pool line and the old notes", "- Claude pools:" not in md and "- Pool pauses: none" in md and "(paced 3-8)," in md and "WARNING" not in md)
bq.set_pause(NOW + 600, "claude"); bq.render_status([], None, {}, (0, 50, 0, 50)); md = open(bq.P("STATUS.md")).read()
check("the pause line reads as before", re.search(r"^- Pool pauses: claude until \w{3} \d\d \w{3} \d\d:\d\d \S+$", md, re.M) is not None)
rc, out = cli(bq.cmd_status)
check("bqueue status keeps its first line", out.startswith("counts: {") and "| pause-until: " in out.splitlines()[0] and "Claude pools" not in out)
drop(bq.P("state", "pause-until"))
rc, out = cli(bq.cmd_pause, hhmm="23:59")
check("bqueue pause prints the old line and writes the old file", out.startswith("Claude pool paused (no new Claude starts") and pause_files() == ["pause-until"])
drop(bq.P("state", "pause-until"))
r = bq.pace_apply({"week": 30, "session": 10, "reset": NOW + 50 * 3600, "fable": None, "fable_reset": None}, NOW)
check("a pacing step keeps the file's old form", "pools" not in jload(bq.pace_file()) and r["why"].startswith("pace: "))
check("the old pace note is shown", bq.pace_status_note() == " (paced 3-8)")

# ---- (3) a limit on pool 2 pauses it alone ----
GROUP[0] = "3"
reset_state(); settings(claude_pools=TWO)
check("pool 2 waits for its first good reading", bq.pool_usable(pool("pool2"))[0] is False and bq.pool_lanes(pool("pool2")) == 0)
reading("pool1", 4, 40); reading("pool2", 4, 10); settings(claude_pools=TWO)
check("pool 2 is usable after one good reading", bq.pool_usable(pool("pool2")) == (True, "") and bq.SETTINGS["claude_slots"] == 8)
write_queue([row("lim-rl-a")])
wt = bq.P("dry-wt", "lim-rl-a"); os.makedirs(wt, exist_ok=True)
with bq.pool_scope(pool("pool2")): res = bq.run_agent("lim-rl-a", "implement", bq.resolve_model("opus"), wt, "do it", "implement", "resume")
check("the stub's 5-hour limit ends the call", res[0] is False)
check("only pool 2's pause file is written", pause_files() == ["pause-until-pool2"])
check("pool 2 is paused, pool 1 is not", bq.pause_until("claude", pool("pool2")) > time.time() + 3000 and bq.pause_until("claude", pool("pool1")) == 0 and bq.pause_until() == 0)
check("the log names the pool", "lim-rl-a: Claude pool pool2 is paused until" in logtext())
check("the old limit line is kept", "lim-rl-a: claude usage limit hit during implement; " "pausing the claude pool until" in logtext())
check("so is the item's note", (bq.sget("lim-rl-a", "note") or "").startswith("claude usage limit until"))
with bq.pool_scope(pool("pool1")):
    free1 = bq.pause_until("claude") == 0
    if free1: bq.wait_pause("lim-other", "claude")   # called only when pool 1 is free: it returns at once
check("a call on pool 1 does not wait", free1 and not bq.sget("lim-other", "waiting"))
write_queue([row("lim-new")]); loop()
check("a new item starts on the open pool 1", started == ["lim-new"] and bq.sget("lim-new", "pool") == "pool1")
check("its start line names the pool", "lim-new: claimed and started (claude pool; Claude pool pool1)" in logtext())
free_lanes()
bq.set_pause(NOW + 3600, "claude", pool("pool1")); write_queue([row("lim-both"), row("lim-oc", model="go-review")]); loop()
check("both pools paused: a Claude item waits", (bq.sget("lim-both", "waiting") or "").startswith("claude usage-limit pause until")
      and "(paused: pool1,pool2)" in (bq.sget("lim-both", "waiting") or "") and "lim-both" not in started)
check("an OpenCode item never waits for a Claude pool", "lim-oc" in started)
free_lanes(); drop(bq.pause_file("claude", pool("pool1")))
r = bq.supply_low_tick([row("q1")], {}, {}, None, (), {}, now=time.time())
sl = entry(jload(bq.P("state", bq.SUPPLY_STATE)), "claude")
check("supply-low counts only the open pool's lanes", sl.get("cap") == 4 and "held" not in sl)
bq.set_pause(NOW + 3600, "claude", pool("pool1"))
bq.supply_low_tick([row("q1")], {}, {}, None, (), {}, now=time.time())
sl = entry(jload(bq.P("state", bq.SUPPLY_STATE)), "claude")
check("supply-low holds while every pool is paused", sl.get("held") == "claude usage-limit pause")
drop(bq.pause_file("claude", pool("pool1")))
bq.set_pause(NOW + 3600, "opencode"); write_queue([row("lim-oc2", model="go-review"), row("lim-cl2")]); loop(2)
check("an OpenCode pause still holds OpenCode starts", "lim-oc2" not in started
      and (bq.sget("lim-oc2", "waiting") or "").startswith("opencode usage-limit pause until"))
check("it holds no Claude start", started == ["lim-cl2"])
free_lanes(); drop(bq.P("state", "pause-opencode"))
# Rows on a paused pool give back their lanes (review r1).
# Lanes are 8 and 8, so the total cap of 8 is the bound.
# Each row runs the real worker; the stub's limit stops it.
reset_state(); reading("pool1", 8, 40); reading("pool2", 8, 10); settings(claude_pools=TWO, rate_limit_max_retries=3)
GB = [f"gb-rl-{i}" for i in range(1, 9)]; GATE = {i: threading.Event() for i in GB}
def gated(it): started.append(it["id"]); GATE[it["id"]].wait(60); REAL_RUN_ITEM(it)   # the real worker, once all 8 hold a lane
bq.set_pause(NOW + 3600, "claude", pool("pool1"))
write_queue([row(i) for i in GB]); loop(8, gated)
drop(bq.pause_file("claude", pool("pool1")))
check("with pool 1 paused, pool 2 takes all 8 lanes", started == GB and all(bq.sget(i, "pool") == "pool2" for i in GB))
th = {i: workers[i] for i in GB if i in workers}
for i in GB:   # one at a time: each row hits the limit itself
    drop(bq.pause_file("claude", pool("pool2"))); GATE[i].set(); t = th.get(i)
    if t: t.join(15)
    if t is None or t.is_alive(): break   # before the fix it sleeps in wait_pause
for e in GATE.values(): e.set()
check("each hits the limit, and its worker ends", len(th) == 8 and not any(t.is_alive() for t in th.values()))
check("each row is back in the queue", all(bq.status(i) is None and bq.sget(i, "parked") for i in GB))
check("each keeps its session and its pool", all(bq.sget(i, "session-implement") and bq.sget(i, "pool") == "pool2" for i in GB))
check("the log says it holds no lane", "gb-rl-1: back in the queue with no lane held: " "Claude pool pool2 is paused until " in logtext())
NEW = [f"gb-new-{i}" for i in range(1, 5)]; started.clear()
write_queue([row(i) for i in GB + NEW] + [row("gb-ov", areas="packages/gb-rl-1/")]); loop(5)
check("pool 1 starts new rows on the freed lanes", started == NEW and all(bq.sget(i, "pool") == "pool1" for i in NEW))
WAIT_GB = r"claude usage-limit pause until \d\d:\d\d \S+ \(session: pool2\)"
check("the rows given back wait for pool 2", all(re.fullmatch(WAIT_GB, bq.sget(i, "waiting") or "") for i in GB))
check("a new row that overlaps one of them waits", "gb-ov" not in started and bq.sget("gb-ov", "waiting") == "areas overlap running item gb-rl-1")
bq.sset("gb-x", "pool", "pool2"); write_queue([row("gb-x")])   # it finds pool 2 paused at its first call
t = threading.Thread(target=REAL_RUN_ITEM, args=(row("gb-x"),), daemon=True); t.start(); t.join(15)
check("a row that finds its pool paused goes back too", not t.is_alive() and bq.status("gb-x") is None and not bq.sget("gb-x", "session-implement"))
loop()
check("with no session there, it moves to the open pool", "gb-x" in started and bq.sget("gb-x", "pool") == "pool1")
for i in GB: workers.pop(i, None); running.pop(i, None)   # before the fix they still sleep in wait_pause
free_lanes(); drop(bq.pause_file("claude", pool("pool2")))
write_queue([row(i) for i in GB]); loop(8)
check("once pool 2 reopens, they start there again", started == GB and all(bq.sget(i, "pool") == "pool2" for i in GB))
free_lanes()
for i in ("gb-pa", "gb-pb"):   # two given-back rows whose areas overlap: neither waits for the other
    bq.sset(i, "pool", "pool1"); bq.sset(i, "session-implement", "77777777-8888-9999-0000-111111111111"); bq.sset(i, "parked", "probe")
write_queue([row(i, areas="packages/gb-shared/") for i in ("gb-pa", "gb-pb")]); loop(2)
check("of two that overlap, the first starts again", started == ["gb-pa"] and bq.sget("gb-pb", "waiting") == "areas overlap running item gb-pa")
free_lanes()
bq.sset("gb-cl", "parked", "probe"); bq.sset("gb-cl", "pool", "pool1"); write_queue([row("gb-cl")]); REAL_RUN_ITEM(row("gb-cl"))
check("a row that runs again is no longer marked", bq.sget("gb-cl", "parked") is None and bq.status("gb-cl") in bq.TERMINAL)
# A Fable-only row on pool 2 that loses Fable gives back its lane too.
settings(claude_pools=TWO, rate_limit_max_retries=3, fable_only=["rev-fable-*"])
FD = "rev-fable-rl-d"; write_queue([row(FD, model="fable")]); bq.sset(FD, "pool", "pool2")
t = threading.Thread(target=REAL_RUN_ITEM, args=(row(FD, model="fable"),), daemon=True); t.start(); t.join(15)
check("a Fable-only row that loses Fable goes back", not t.is_alive() and bq.status(FD) is None)
check("only pool 2's Fable is out", bq.pause_until("fable", pool("pool2")) > time.time() and bq.pause_until("fable", pool("pool1")) == 0
      and (bq.sget(FD, "parked") or "").startswith("Fable is out on the Claude pool pool2 until "))
loop()
check("it waits for Fable in the queue", FD not in started and (bq.sget(FD, "waiting") or "").startswith("waiting for Fable"))
free_lanes(); drop(bq.pause_file("fable", pool("pool2")))
# The old wait in the worker stays in two cases (wait_pause records it here).
waits = []; real_dry, real_wp = bq.dry_agent, bq.wait_pause
def no_reset(id, role, json_out, attempt):   # a limit message with no reset time in it
    json.dump({"is_error": True, "api_error": "usage_limit_reached", "result": "Usage limit reached."}, open(json_out, "w")); return 0
def on_pool2(id, role="implement", tag="implement"):
    w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
    try:
        with bq.pool_scope(pool("pool2")): return bq.run_agent(id, role, bq.resolve_model("opus"), w, "do it", tag, "resume")
    except bq.PoolPaused as e: return ("given back", str(e))
settings(claude_pools=TWO, rate_limit_max_retries=5, max_unknown_limit_retries=1); write_queue([row("gb-nr"), row("gb-oc", model="volume")])
bq.dry_agent = no_reset; bq.wait_pause = lambda id=None, provider="claude", what=None: waits.append(provider)
try: res = on_pool2("gb-nr")
finally: bq.dry_agent = real_dry
check("a limit with no reset time waits in the worker", waits == ["claude", "claude"] and res[0] is False and "without a reset time" in res[1])
waits.clear()
try: res = on_pool2("gb-oc", "review", "review0")   # pool 2 is still paused by that limit
finally: bq.wait_pause = real_wp
check("an OpenCode row's Claude call waits in its worker", waits == ["claude"] and res[0] is True)
# A pause that another thread rewrites is never read as none.
bq.set_pause(time.time() + 3600, "claude", pool("pool2")); stop = threading.Event(); misses = []
def rewrite():
    while not stop.is_set(): bq.set_pause(time.time() + 3600, "claude", pool("pool2"))
def reread():
    while not stop.is_set():
        if bq.pause_until("claude", pool("pool2")) == 0: misses.append(1)
ts = [threading.Thread(target=f, daemon=True) for f in (rewrite, rewrite, reread, reread)]
for x in ts: x.start()
time.sleep(0.5); stop.set()
for x in ts: x.join(5)
check("a pause being rewritten is always read whole", not misses)
bq.set_pause(NOW + 3600, "claude", pool("pool2")); settings(claude_pools=TWO)   # group (4) starts with pool 2 paused

# ---- (4) a resumed item keeps its pool ----
GROUP[0] = "4"
reading("pool1", 4, 40); reading("pool2", 4, 70)   # pool 1 now has the most left (60% against 30%)
write_queue([row("res-a"), row("res-b")])
bq.sset("res-a", "pool", "pool2"); bq.sset("res-a", "session-implement", "11111111-2222-3333-4444-555555555555")
loop()
check("paused: the resumed item waits for its own pool", "res-a" not in started and "(session: pool2)" in (bq.sget("res-a", "waiting") or ""))
check("a new item goes to the open pool", started == ["res-b"] and bq.sget("res-b", "pool") == "pool1")
free_lanes(); drop(bq.pause_file("claude", pool("pool2")))
write_queue([row("res-a"), row("res-c")]); loop(2)
check("unpaused, it resumes on pool 2, though pool 1 has more", "res-a" in started and bq.sget("res-a", "pool") == "pool2")
check("a new item still takes the pool with the most left", bq.sget("res-c", "pool") == "pool1")
free_lanes()
seen = []; real_inner = bq._run_item
bq._run_item = lambda it: seen.append(bq.current_pool()["name"])
try:
    REAL_RUN_ITEM(row("res-a"))
    bq.sset("res-d", "pool", "gone"); REAL_RUN_ITEM(row("res-d"))
finally: bq._run_item = real_inner
check("run_item runs the item on its recorded pool", seen[:1] == ["pool2"])
check("a pool no longer configured falls back to pool 1", seen[1:] == ["pool1"] and bq.current_pool()["name"] == "pool1")
bq.sdel("res-a", "session-implement")
check("without a live session the pool may change", bq.pool_pick(row("res-a"), bq.pool_view({}))[0]["name"] == "pool1")
# an unrecorded session started in one-pool mode, on pool 1
reading("pool2", 4, 10)   # pool 2 has the most left again (90% against 60%)
write_queue([row("res-e"), row("res-f")]); bq.sset("res-e", "session-implement", "66666666-7777-8888-9999-000000000000")
check("an unrecorded live session stays on pool 1", bq.pool_pick(row("res-e"), bq.pool_view({}))[0]["name"] == "pool1")
loop(2)
check("the loop records pool 1 for it", "res-e" in started and bq.sget("res-e", "pool") == "pool1")
check("a new item takes pool 2, which has more left", "res-f" in started and bq.sget("res-f", "pool") == "pool2")
free_lanes()

# ---- (5) both pools' lanes summed, capped at pace.max_slots (8) ----
GROUP[0] = "5"
reset_state(); reading("pool1", 6, 40); reading("pool2", 6, 10); settings(claude_pools=TWO)
check("6 + 6 lanes are capped at 8", bq.paced_total() == 8 and bq.SETTINGS["claude_slots"] == 8)
write_queue([row(f"cap-{i}") for i in range(1, 11)]); loop(10)
on = {i: bq.sget(i, "pool") for i in started}
check("8 items start, no more", len(started) == 8 and len(workers) == 8)
check("lanes balance evenly across pool 1 and pool 2 (4 each)", sum(1 for v in on.values() if v == "pool2") == 4 and sum(1 for v in on.values() if v == "pool1") == 4)
check("the ninth waits for a lane", bq.sget("cap-9", "waiting") == "ready: waiting for a free claude lane (8 in use)")
v = bq.pool_view(running)
check("the view counts lanes per pool", (v["pool1"]["used"], v["pool1"]["lanes"], v["pool2"]["used"], v["pool2"]["lanes"]) == (4, 6, 4, 6))
check("lanes held per pool feed pacing", bq.pool_lanes_held(workers, running) == {"pool1": 4, "pool2": 4})
free_lanes()
reset_state(); reading("pool1", 7, 19); reading("pool2", 4, 30); settings(claude_pools=TWO, pace={"enabled": True, "min_slots": 3, "max_slots": 7})
write_queue([row(f"bal-{i}") for i in range(1, 9)]); loop(8)
on_bal = {i: bq.sget(i, "pool") for i in started}
check("proportional balance: pool1 (7 cap, 81% left) and pool2 (4 cap, 70% left) split 7 lanes 4/3 instead of 7/0",
      sum(1 for v in on_bal.values() if v == "pool1") == 4 and sum(1 for v in on_bal.values() if v == "pool2") == 3)
free_lanes()
reset_state(); reading("pool1", 3, 40); reading("pool2", 3, 10); settings(claude_pools=TWO)
bq.set_pause(NOW + 3600, "claude", pool("pool2"))
write_queue([row(f"own-{i}") for i in range(1, 6)]); loop(5)
check("pool 1 keeps to its own 3 lanes", len(started) == 3 and all(bq.sget(i, "pool") == "pool1" for i in started))
check("the next waits for a pool 1 lane", bq.sget("own-4", "waiting") == "ready: waiting for a free claude lane (pool1: 3 of 3)")
free_lanes(); drop(bq.pause_file("claude", pool("pool2")))
settings(claude_pools=TWO, pace={"enabled": True, "min_slots": 3, "max_slots": 10})
check("under the cap the total is the sum", bq.paced_total() == 6 and bq.SETTINGS["claude_slots"] == 6)

# ---- (6) per-pool pacing ----
GROUP[0] = "6"
reset_state(); settings(claude_pools=TWO); reading("pool1", 4, 40)
top = jload(bq.pace_file())
rec = []; bq.subprocess.run = fake_run(rec, USAGE_OUT)
try: u = bq.read_pool_usage(pool("pool2"), NOW)
finally: bq.subprocess.run = REAL_RUN
call = next((c for c in rec if "systemd-run" in c), [])
check("pool 2's /usage runs in the sandbox", "--unit=bqa-usage-pool2" in call and call[-5:] == [bq.CLAUDE, "--setting-sources", "user", "-p", "/usage"])
check("with its folder and no token", "Environment=CLAUDE_CONFIG_DIR=" + POOL2_DIR in call and not any("claude.env" in x for x in call)
      and "UnsetEnvironment=CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN" in call)
check("its output is parsed", u.get("week") == 33 and u.get("session") == 12 and u.get("fable") == 20 and u.get("reset"))
stopped = []; rs = bq.stop_unit; bq.stop_unit = lambda unit: stopped.append(unit)
bq.subprocess.run = fake_run(rec, exc=subprocess.TimeoutExpired("systemd-run", 120))
try: ut = bq.read_pool_usage(pool("pool2"), NOW)
finally: bq.subprocess.run = REAL_RUN; bq.stop_unit = rs
check("a hung call stops its unit", "timed out" in ut.get("error", "") and stopped == ["bqa-usage-pool2"])
bq.subprocess.run = fake_run(rec, "Total cost: $0.00\nTotal duration (API): 1s\n")
try: uu = bq.read_pool_usage(pool("pool2"), NOW)
finally: bq.subprocess.run = REAL_RUN
check("a summary-only output is unreadable", "only the session cost summary" in uu.get("error", ""))
r = bq.pace_apply(u, NOW, agents=2.0, pool=pool("pool2"))
doc = jload(bq.pace_file())
check("pool 2's step fills its own entry", entry(doc, "pool2").get("lanes") == r["lanes"] and (entry(doc, "pool2").get("samples") or [[0]])[-1][1:] == [33, 12, 2.0])
check("the first pool's state is untouched", {k: v for k, v in doc.items() if k != "pools"} == top)
check("its pace.log line names the pool", re.search(r"pace pool2: week 33%, 5h 12%.*Claude lanes 3 -> \d", pace_log()) is not None)
r1 = bq.pace_apply({"week": 41, "session": 9, "reset": NOW + 50 * 3600, "fable": None, "fable_reset": None}, NOW)
doc = jload(bq.pace_file())
check("the first pool's step keeps pool 2's entry", entry(doc, "pool2").get("lanes") == r["lanes"] and (doc.get("samples") or [[0, 0]])[-1][1] == 41)
bq.pace_apply({"error": "probe failure"}, NOW, pool=pool("pool2"))
check("an unreadable pool 2 takes no new items", bq.pool_usable(pool("pool2"))[0] is False and "probe failure" in bq.pool_usable(pool("pool2"))[1])
check("and pool 1's reading is still good", bq._pace["unreadable_since"] is None and bq.pool_usable(pool("pool1")) == (True, ""))
bq._pace["pool"].clear()   # a runner restart forgets its memory; pool 2's entry keeps the failed read
check("after a restart pool 2 still waits for a good read", bq.pool_usable(pool("pool2"))[0] is False and "probe failure" in bq.pool_usable(pool("pool2"))[1])
check("the first pool's state gets no marker", "unreadable_since" not in {k: v for k, v in jload(bq.pace_file()).items() if k != "pools"})
check("its unreadable line names the pool", "pace pool2: /usage unreadable: probe failure; read: claude --setting-sources user -p /usage as bark-agent" in pace_log())
# the runner's tick reads and paces both pools, each with its own lanes-held average
calls = []
real_ru = bq.read_usage
bq.read_usage = lambda now=None: (calls.append("pool1"), {"week": 42, "session": 9, "reset": NOW + 50 * 3600, "fable": None, "fable_reset": None})[1]
real_rpu = bq.read_pool_usage
bq.read_pool_usage = lambda p, now=None: (calls.append(p["name"]), {"week": 34, "session": 11, "reset": NOW + 50 * 3600, "fable": None, "fable_reset": None})[1]
bq.DRY = False; bq._IS_RUNNER[0] = True; bq._pace["acc"] = None; bq._pace["pool"].clear()
try:
    bq._pace["last"] = NOW - 700   # too soon for a step: this call just notes lanes held
    bq.pace_tick(NOW - 600, pools_held={"pool1": 2, "pool2": 3})
    bq._pace["last"] = NOW - 3600
    started_step = bq.pace_tick(NOW, pools_held={"pool1": 2, "pool2": 3})
    if bq._pace["thread"]: bq._pace["thread"].join(30)
finally: bq.DRY = True; bq._IS_RUNNER[0] = False; bq.read_pool_usage = real_rpu; bq.read_usage = real_ru
doc = jload(bq.pace_file())
check("one tick paces both pools in turn", started_step is not False and calls == ["pool1", "pool2"])
check("each pool's sample has its own lanes held", (doc.get("samples") or [[0]])[-1][1:] == [42, 9, 2.0]
      and (entry(doc, "pool2").get("samples") or [[0]])[-1][1:] == [34, 11, 3.0])
check("pool 2 is usable again after a good step", bq.pool_usable(pool("pool2")) == (True, "") and entry(doc, "pool2") and "unreadable_since" not in entry(doc, "pool2"))

# ---- (7) STATUS.md and the CLI show each pool ----
GROUP[0] = "7"
reset_state(); reading("pool1", 4, 40, 15); reading("pool2", 4, 10, 5); settings(claude_pools=TWO)
bq.set_pause(NOW + 3600, "claude", pool("pool2"))
items = [row("st-a"), row("st-b")]; write_queue(items); bq.sset("st-a", "pool", "pool1")
class Alive:
    def is_alive(self): return True
bq.render_status(items, None, {"st-a": Alive()}, (0, 50, 0, 50)); md = open(bq.P("STATUS.md")).read()
line = next((l for l in md.splitlines() if l.startswith("- Claude pools:")), "")
check("one line names both pools", line.startswith("- Claude pools: pool1: 1 of 4 lanes in use, week 40% (5-hour 15%), no pause; pool2: 0 of 4 lanes in use, week 10% (5-hour 5%), paused until "))
check("the pause line names pool 2", "- Pool pauses: claude pool2 (see below)" in md.splitlines())
check("the slots note is per pool", "slots: Claude 8 (paced 3-8 per Claude pool, at most 8 in total)," in md)
reset_state(); reading("pool1", 4, 40); bq.render_status([], None, {}, (0, 50, 0, 50)); md = open(bq.P("STATUS.md")).read()
check("a pool not read yet says why it gets nothing", "pool2: 0 of 0 lanes in use, week ?% (no /usage reading yet), no pause, no new items (no good /usage reading yet" in md)
reading("pool2", 4, 10)
HI, LO = [(datetime.datetime.now() + datetime.timedelta(hours=h)).strftime("%H:%M") for h in (2, 1)]
rc, out = cli(bq.cmd_pause, hhmm=HI, pool="pool2")
check("pause --pool pauses that pool only", pause_files() == ["pause-until-pool2"] and out.startswith("Claude pool pool2 paused"))
rc, out = cli(bq.cmd_pause, hhmm=HI, pool="nope")
check("an unknown pool is refused", rc == 1 and out.startswith("no Claude pool named nope") and pause_files() == ["pause-until-pool2"])
rc, out = cli(bq.cmd_pause, hhmm=LO)
check("a plain pause covers every pool", pause_files() == ["pause-until", "pause-until-pool2"] and "Claude pool pool1 paused" in out
      and "Claude pool pool2 already paused until" in out)
rc, out = cli(bq.cmd_status)
check("bqueue status adds the pools", re.search(r"^counts: .*\| pause-until: \S+ \S+ \S+ " r"\| Claude pools: pool1 paused until \S+ \S+ \S+, " r"pool2 paused until ", out) is not None)
rc, out = cli(bq.cmd_pace, dry=False, step=False)
check("bqueue pace adds a pool 2 line", "lanes now: 4 in pool pool1; 8 in all Claude pools (at most 8)" in out
      and "pool pool2: lanes 4 | last-day boost: off | fable mode: all | last step: probe pool2" in out)

# ---- (8) Fable per pool ----
GROUP[0] = "8"
reset_state(); reading("pool1", 4, 40); reading("pool2", 4, 10); settings(claude_pools=TWO, fable_only=["rev-fable-*"])
write_queue([row("fab-rl-a", model="fable")]); wt = bq.P("dry-wt", "fab-rl-a"); os.makedirs(wt, exist_ok=True)
with bq.pool_scope(pool("pool2")): bq.run_agent("fab-rl-a", "implement", bq.resolve_model("fable"), wt, "do it", "implement", "resume")
check("a Fable limit on pool 2 is logged with the pool", "fab-rl-a: Fable out on Claude pool pool2 until" in logtext())
bq.set_pause(NOW + 3600, "fable", pool("pool2"))
check("a Fable limit on pool 2 writes its own file", pause_files() == ["pause-fable-pool2"])
write_queue([row("rev-fable-x", model="fable"), row("fab-row", model="fable")])
with bq.pool_scope(pool("pool2")): w2 = bq.fable_wait("rev-fable-x"); s2 = bq.fable_standin()
with bq.pool_scope(pool("pool1")): w1 = bq.fable_wait("rev-fable-x"); s1 = bq.fable_standin()
check("without the stand-in a Fable-only row waits on pool 2 only", (w2, w1, s2, s1) == (True, False, False, False))
settings(claude_pools=TWO, fable_only=["rev-fable-*"], opus_for_fable_while_out=True)
with bq.pool_scope(pool("pool2")): w2 = bq.fable_wait("rev-fable-x"); s2 = bq.fable_standin()
with bq.pool_scope(pool("pool1")): s1 = bq.fable_standin()
check("the Opus stand-in counts where Fable is out", (w2, s2, s1) == (False, True, False))
check("a Fable row goes where Fable is in", bq.pool_pick(row("fab-row", model="fable"), bq.pool_view({}))[0]["name"] == "pool1")
check("a plain row takes the most allowance", bq.pool_pick(row("plain-row"), bq.pool_view({}))[0]["name"] == "pool2")
# priority strategy: strict pool1-first drain, overflowing immediately to pool2 when pool1 is full or paused
settings(claude_pools=TWO, claude_pool_strategy="priority")
reading("pool1", 4, 60); reading("pool2", 4, 10)
v_p1_busy = bq.pool_view({"r1": row("r1"), "r2": row("r2")})
bq.sset("r1", "pool", "pool1"); bq.sset("r2", "pool", "pool1")
v_p1_busy = bq.pool_view({"r1": row("r1"), "r2": row("r2")})
check("priority strategy drains pool1 first even when pool1 has higher usage and less allowance",
      bq.pool_pick(row("prio-a"), v_p1_busy)[0]["name"] == "pool1")
for k in ("r3", "r4"): bq.sset(k, "pool", "pool1")
v_p1_full = bq.pool_view({k: row(k) for k in ("r1", "r2", "r3", "r4")})
check("priority strategy overflows immediately to pool2 when pool1 is at its lane cap",
      bq.pool_pick(row("prio-b"), v_p1_full)[0]["name"] == "pool2")
bq.set_pause(NOW + 3600, "claude", pool("pool1"))
check("priority strategy overflows immediately to pool2 when pool1 is paused",
      bq.pool_pick(row("prio-c"), bq.pool_view({}))[0]["name"] == "pool2")
for n in pause_files(): os.remove(bq.P("state", n))
bq.set_pause(NOW + 3600, "fable", pool("pool1"))
check("priority strategy still avoids a Fable-paused pool1 for Fable rows",
      bq.pool_pick(row("prio-fab", model="fable"), bq.pool_view({}))[0]["name"] == "pool2")
for n in pause_files(): os.remove(bq.P("state", n))
settings(claude_pools=TWO, fable_only=["rev-fable-*"], opus_for_fable_while_out=True)
d = bq.pace_doc(); d.setdefault("pools", {}).setdefault("pool2", {})["fable_mode"] = "priority"; bq.pace_save(d, pool("pool1"))
check("the paced Fable mode is per pool", bq.fable_pace_mode(pool("pool2")) == "priority" and bq.fable_pace_mode(pool("pool1")) == "all"
      and bq.fable_pace_mode() == "all" and bq.fable_priority_any())
with bq.pool_scope(pool("pool2")): m2 = bq.fable_pace_mode()
check("a call on pool 2 reads pool 2's mode", m2 == "priority")

# ---- (9) agent calls on pool 2 get only the folder path ----
GROUP[0] = "9"
reset_state(); reading("pool2", 4, 10); settings(claude_pools=TWO)
bq.sdir("ag-a"); FakePopen.seen.clear(); rec = []
bq.subprocess.run, bq.subprocess.Popen = fake_run(rec), FakePopen
try:
    with bq.pool_scope(pool("pool2")):
        rc = bq.run_cmd(["claude", "-p", "x"], "/srv/bark-work/wt/bq-ag-a", bq.P("logs", "ag-a.json"), use_token=True, id="ag-a")
        rc_oc = bq.run_cmd(["opencode", "run"], "/srv/bark-work/wt/bq-ag-a", bq.P("logs", "ag-oc.json"), id="ag-a")
        n0 = len(FakePopen.seen)
        rc_off = bq.run_cmd(["claude", "-p", "x"], bq.P("dry-wt", "ag-a"), bq.P("logs", "ag-off.json"), use_token=True, id="ag-a")
finally: bq.subprocess.run, bq.subprocess.Popen = REAL_RUN, REAL_POPEN
u, oc = (FakePopen.seen + [[], []])[:2]
check("a Claude call gets the folder and no token file", rc == 0 and "Environment=CLAUDE_CONFIG_DIR=" + POOL2_DIR in u
      and "UnsetEnvironment=CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN" in u and not any("claude.env" in x for x in u))
check("the GitHub token file stays", "EnvironmentFile=/home/bark-agent/.config/bark-agent/github.env" in u)
check("a pool 2 Claude unit and an OpenCode unit both hide the codex login folder (queue-65b)",
      u.count("InaccessiblePaths=-/home/bark-agent/.codex") == 1 and oc.count("InaccessiblePaths=-/home/bark-agent/.codex") == 1)
check("an OpenCode call keeps the old unit", rc_oc == 0 and not any("CLAUDE_CONFIG_DIR" in x for x in oc))
res = jload(bq.P("logs", "ag-off.json"))
check("off the sandbox a pool 2 call does not start", rc_off == 1 and len(FakePopen.seen) == n0 and res.get("is_error") is True
      and "runs only in the bark-agent sandbox" in res.get("result", ""))
bq.DRY = False
try:
    with bq.pool_scope(pool("pool2")):
        bq.pool_fit_wt("ag-b", "/srv/bark-work/wt/bq-ag-b"); kept = bq.current_pool()["name"]
        bq.pool_fit_wt("ag-b", "/home/bark/code/wt/bq-ag-b"); moved = bq.current_pool()["name"]
finally: bq.DRY = True
check("a worktree outside the agent root moves it to pool 1", (kept, moved, bq.sget("ag-b", "pool")) == ("pool2", "pool1", "pool1"))
check("the move is logged", "ag-b: Claude pool pool2 -> pool1 (worktree outside the sandbox)" in logtext())
bq.DRY = False; real_amf = bq.agent_mode_for
try:
    bq.agent_mode_for = lambda it: False
    p_out = bq.pool_pick(row("sb-a"), bq.pool_view({}))[0]["name"]
    bq.agent_mode_for = lambda it: True
    p_in = bq.pool_pick(row("sb-a"), bq.pool_view({}))[0]["name"]
finally: bq.DRY = True; bq.agent_mode_for = real_amf
check("pool 2 only takes items that run in the sandbox", (p_out, p_in) == ("pool1", "pool2"))
# T3 20 Dec 2026: an adopt row not started yet is in the sandbox when its adopted worktree is in the agent root
bq.DRY = False; real_amf = bq.agent_mode_for
try:
    bq.agent_mode_for = lambda it: False   # agent_mode_for is False for every adopt row
    ad_in = dict(row("sb-ad-in"), adopt="/srv/bark-work/wt/bq-sb-x|queue/sb-x-2026-12-20")
    ad_out = dict(row("sb-ad-out"), adopt="/home/bark/code/wt/bq-sb-y|queue/sb-y-2026-12-20")
    p_ad_in = bq.pool_pick(ad_in, bq.pool_view({}))[0]["name"]
    p_ad_out = bq.pool_pick(ad_out, bq.pool_view({}))[0]["name"]
    ok_in, ok_out = bq.pool_sandbox_ok(ad_in), bq.pool_sandbox_ok(ad_out)
    bq.sset("sb-ad-in", "wt-started", "/home/bark/code/wt/bq-sb-x")   # a started worktree still decides first
    ok_started = bq.pool_sandbox_ok(ad_in)
finally: bq.DRY = True; bq.agent_mode_for = real_amf; bq.sdel("sb-ad-in", "wt-started")
check("an adopt row whose worktree is in the agent root may take pool 2", (ok_in, p_ad_in) == (True, "pool2"))
check("an adopt row whose worktree is outside the agent root stays on pool 1", (ok_out, p_ad_out) == (False, "pool1"))
check("a started worktree outside the agent root wins over the adopt column", ok_started is False)
# pool 2's login file is denied to every agent
LOGIN = POOL2_DIR + "/.credentials.json"
def shell_denied(rules, cmd):
    """The Bash rule form with `*`, modelled as in tests/test_guardrails.py."""
    return any(re.fullmatch(".*".join(re.escape(x) for x in r[5:-1].split("*")), cmd, re.S)
               for r in rules if r.startswith("Bash(") and "*" in r and not r.endswith(":*)"))
WT9 = "/srv/bark-work/wt/bq-ag-a"
settings(); d_one = bq.claude_perms("implement", "ag-a", WT9)[1]
settings(claude_pools=TWO); d_two = bq.claude_perms("implement", "ag-a", WT9)[1]
with bq.pool_scope(pool("pool2")): d_rev = bq.claude_perms("review", "ag-a", WT9)[1]
NEW = [f"Read(/{LOGIN})", "Bash(*.credentials.json*)"]
check("one pool adds no login-file rule", not any("credentials" in r for r in d_one))
check("two pools add the two login-file rules only", sorted(d_two) == sorted(d_one + NEW) and all(r in d_rev for r in NEW))
check("a shell read of it is denied", shell_denied(d_two, f"cat {LOGIN}") and shell_denied(d_rev, "base64 ~/.claude-pool2/.credentials.json"))
check("its other files stay readable", [r for r in d_two if POOL2_DIR in r] == [f"Read(/{LOGIN})"]
      and not shell_denied(d_two, f"cat {POOL2_DIR}/projects/p/memory/MEMORY.md"))

# ---- (10) no credential content is ever read ----
GROUP[0] = "10"
reset_state(); reading("pool1", 4, 40); reading("pool2", 4, 10)
touched = []
def hit(p):
    try: s = os.fsdecode(p) if not isinstance(p, int) else ""
    except Exception: s = ""
    if s and os.path.abspath(s).startswith(POOL2_DIR): touched.append(s)
def watch(fn):
    def w(p, *a, **k): hit(p); return fn(p, *a, **k)
    return w
NAMES = ("open", "listdir", "scandir", "stat", "lstat", "walk", "access", "readlink")
saved = {n: getattr(os, n) for n in NAMES}; real_open = builtins.open
os.chmod(POOL2_DIR, 0)
rec = []; FakePopen.seen.clear(); out_all = []
try:
    builtins.open = watch(real_open)
    for n in NAMES: setattr(os, n, watch(saved[n]))
    bq.subprocess.run, bq.subprocess.Popen = fake_run(rec, USAGE_OUT), FakePopen
    settings(claude_pools=TWO); bq._POOLS["v"] = (None, None, ""); bq.claude_pools(); bq.sdir("cn-a")
    with bq.pool_scope(pool("pool2")):
        bq.run_cmd(["claude", "-p", "x"], "/srv/bark-work/wt/bq-cn-a", bq.P("logs", "cn-a.json"), use_token=True, id="cn-a")
        bq.set_pause(NOW + 60, "claude"); bq.pause_until("claude"); bq.fable_standin(); bq.run_effort("cn-a", bq.resolve_model("opus"))
    u = bq.read_pool_usage(pool("pool2"), NOW); bq.pace_apply(u, NOW, pool=pool("pool2"))
    write_queue([row("cn-a"), row("cn-b")]); bq.sset("cn-a", "pool", "pool2"); loop(2); free_lanes()
    bq.render_status(bq.parse_tsv(bq.QUEUE_TSV), None, {}, (0, 50, 0, 50))
    for fn, kw in ((bq.cmd_status, {}), (bq.cmd_pace, {"dry": False, "step": False}), (bq.cmd_pause, {"hhmm": LO, "pool": "pool2"})):
        out_all.append(cli(fn, **kw)[1])
    for n in pause_files(): os.remove(bq.P("state", n))   # the call below must not wait for the pauses set above
    wt = bq.P("dry-wt", "cn-c"); os.makedirs(wt, exist_ok=True); write_queue([row("cn-c")])
    with bq.pool_scope(pool("pool2")): bq.run_agent("cn-c", "implement", bq.resolve_model("opus"), wt, "do it", "implement", "resume")
finally:
    builtins.open = real_open
    for n in NAMES: setattr(os, n, saved[n])
    bq.subprocess.run, bq.subprocess.Popen = REAL_RUN, REAL_POPEN
    os.chmod(POOL2_DIR, 0o700)
check("nothing under the config_dir was opened, listed or read", touched == [])
check("the folder path reached the agent unit and the /usage unit", any("Environment=CLAUDE_CONFIG_DIR=" + POOL2_DIR in c for c in FakePopen.seen)
      and any("Environment=CLAUDE_CONFIG_DIR=" + POOL2_DIR in c for c in rec))
leaks = []
for d, _, fs in os.walk(home):
    if d.startswith(AGENT_HOME): continue
    for f in fs:
        try:
            if CANARY in open(os.path.join(d, f), encoding="utf-8", errors="replace").read(): leaks.append(os.path.join(d, f))
        except OSError: pass
check("the canary is in no runner file", leaks == [])
check("nor in any argument or output", not any(CANARY in " ".join(c) for c in rec + FakePopen.seen) and not any(CANARY in o for o in out_all))

GUARD.cancel(); shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAILED:\n  " + "\n  ".join(fails)); sys.exit(1)
print("test_claude_pools: all probes pass")
