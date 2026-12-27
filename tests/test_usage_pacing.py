"""queue-21-usage-pacing (owner 9 Dec late Q5 A, 9 Dec evening "Allowance", 8 Dec 10:30, 8 Dec 11:51 / 9 Dec 12:30, M11).
Run: python3 -I tests/test_usage_pacing.py

A scratch BQ_HOME (dry run). Probes:
 (1) the lane rule (hooks/pace.py's, now in bqueue.pace_apply): cut when burning fast, raise when behind, no change inside the
     band or with too few samples, the 5-hour guard (no increase at 90% or more; a cut still happens), at most 3 lanes per step
     both ways, the bounds (pace.min_slots / max_slots and the older pace_min_slots floor);
 (2) a new week clears the samples (week drop and a new reset time) and ends the old week's last-day boost;
 (3) lanes live in state/usage-pace.json: settings.json is never written, reload_settings applies the paced count, a T3
     boost's claude_slots seeds the paced count (once per boost, inside the bounds, saved only by the runner), pacing off
     hands the lanes back to claude_slots;
 (4) the last-day boost: on when lanes are at the top and the burn is still below the needed rate in the last 24 h, never when
     lanes are below the top, off again when burning too fast; it grants xhigh to every Claude run (never Haiku);
 (5) CRITICAL effort routing: P4 money areas -> xhigh on Opus (also as the Fable stand-in), Fable rows stay high (owner
     19 Dec 17:27 cap, queue-65), the Opus stand-in and gates/docs/runner items -> high, Haiku and OpenCode untouched,
     critical_xhigh=false; a dry run_agent passes the effort,
     writes the grant for its session only during the call and books the effort that ran;
 (6) an agent cannot request xhigh: the claude wrapper (hooks/claude-wrapper.sh, run for real against a scratch grant folder)
     clamps xhigh/max to high without a runner grant, ignores environment variables, needs the stdin nonce (a session id alone is
     not enough), refuses grants that are expired, symlinked, in a writable folder or owned by someone else, and never passes the
     nonce on to Claude; the runner side ignores the environment too;
 (7) Fable mode (M11) from state, T3's hand override, the stale `_by: pace` value ignored; /usage parsing; pace_tick rhythm;
     `bqueue pace` in the CLI;
 (8) queue-21b: the installed CLI's summary-only /usage text (on a token) gives no reading and a reason that says what was
     read, the weekly text still parses; read_usage makes hooks/pace.py's call (no claude.env, no token variables, the private
     folder); a bad reading keeps the lanes and logs one line with the reason; a good reading paces as before."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, time, getpass, stat, glob, types
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqpace-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
SETTINGS_FILE = os.path.join(home, "settings.json")
BASE_SETTINGS = {"claude_slots": 5, "pace": {"enabled": True, "min_slots": 3, "max_slots": 10}}
json.dump(BASE_SETTINGS, open(SETTINGS_FILE, "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

NOW = time.time()
def usage(week, reset_h, session=10, fable=None, fable_reset_h=None):
    return {"week": week, "session": session, "reset": NOW + reset_h * 3600,
            "fable": fable, "fable_reset": NOW + fable_reset_h * 3600 if fable_reset_h is not None else None}
def fresh(lanes=None, samples=(), **extra):
    """state/usage-pace.json with `lanes` and samples given as (hours ago, week %)."""
    st = {"samples": [[NOW - h * 3600, w, 10] for h, w in samples]}
    if lanes is not None: st["lanes"] = lanes
    st.update(extra); bq.pace_save(st)
def step(u, **kw):
    return bq.pace_apply(u, NOW, **kw)
def settings(**kw):
    s = json.loads(json.dumps(BASE_SETTINGS)); s.update(kw); json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()

# ---- (1) lane rule ----
settings()
# need = 80% left / 100 h = 0.8 %/h; burn 1.25 %/h over 4 h (err 0.25): 1.0 > 1.15 x 0.8 -> too fast; 6 x 0.8 / 1.25 = 3.84 -> 4
fresh(6, [(4, 15)]); r = step(usage(20, 100))
check("1 cut when burning fast (6 -> 4, proportional)", r["lanes"] == 4 and r["changed"] and "Claude lanes 6 -> 4" in r["why"])
check("1 a cut records the change time (the next burn is measured from it)", abs(bq.pace_state().get("last_change", 0) - NOW) < 1)
# need = 80 / 50 = 1.6 %/h; burn 1.0 over 5 h (err 0.2): 1.2 < 0.85 x 1.6 -> behind; 4 x 1.6 / 1.0 = 6.4 -> 6
fresh(4, [(5, 15)]); r = step(usage(20, 50))
check("1 raise when behind (4 -> 6, proportional)", r["lanes"] == 6 and "Claude lanes 4 -> 6" in r["why"])
# need 0.8, burn 0.75 over 4 h: inside the band even before the rounding error
fresh(5, [(4, 17)]); r = step(usage(20, 100))
check("1 no change inside the band", r["lanes"] == 5 and not r["changed"] and "(no change)" in r["why"] and "last_change" not in bq.pace_state())
# burn 1.5 over 1 h would be too fast, but the 1-point rounding error (1 %/h over 1 h) keeps it in band
fresh(5, [(1, 18.5)]); r = step(usage(20, 100))
check("1 rounding error band: 1 h of samples is not enough to cut", r["lanes"] == 5 and not r["changed"])
fresh(5, [(0.5, 10)]); r = step(usage(20, 100))
check("1 too few samples (under 60 min): no change", r["lanes"] == 5 and "too few samples" in r["why"])
# the 5-hour guard
fresh(4, [(5, 15)]); r = step(usage(20, 50, session=92))
check("1 5-hour window at 92%: no increase", r["lanes"] == 4 and "5-hour window at 92%" in r["why"])
fresh(4, [(5, 15)]); r = step(usage(20, 50, session=90))
check("1 5-hour window at exactly 90%: no increase", r["lanes"] == 4)
fresh(4, [(5, 15)]); r = step(usage(20, 50, session=89))
check("1 5-hour window at 89%: the raise happens", r["lanes"] == 6)
fresh(6, [(4, 15)]); r = step(usage(20, 100, session=95))
check("1 5-hour guard never blocks a cut", r["lanes"] == 4)
# at most 3 lanes per step
fresh(4, [(4, 19)]); r = step(usage(20, 50))     # 4 x 1.6 / 0.25 = 25.6 -> capped at 4 + 3
check("1 raise limited to 3 lanes per step (4 -> 7)", r["lanes"] == 7)
fresh(10, [(4, 10)]); r = step(usage(30, 100))    # need 0.7, burn 5: 10 x 0.7 / 5 = 1.4 -> capped at 10 - 3
check("1 cut limited to 3 lanes per step (10 -> 7)", r["lanes"] == 7)
# bounds
fresh(9, [(4, 19)]); r = step(usage(20, 50))
check("1 never above max_slots (9 -> 10)", r["lanes"] == 10)
fresh(4, [(4, 10)]); r = step(usage(30, 100))
check("1 never below min_slots (4 -> 3)", r["lanes"] == 3)
settings(pace_min_slots=5)
fresh(7, [(4, 10)]); r = step(usage(30, 100))
check("1 the older pace_min_slots floor still holds (owner t220/t222)", r["lanes"] == 5 and bq.pace_cfg()["min_slots"] == 5)
settings(pace={"enabled": True, "min_slots": 6, "max_slots": 6})
fresh(6, [(4, 19)]); r = step(usage(20, 50))
check("1 min_slots = max_slots pins the lanes (T3 override)", r["lanes"] == 6)
settings()

# ---- (2) a new week ----
fresh(6, [(2, 88), (1, 90)], last_change=NOW - 7200, boost_until=NOW + 600, reset=NOW - 600)
r = step(usage(2, 168))
st = bq.pace_state()
check("2 new reset time: samples cleared to the new reading", len(st["samples"]) == 1 and st["samples"][0][1] == 2 and "new week" in r["why"])
check("2 new week: the old week's boost and change time are gone", "boost_until" not in st and "last_change" not in st)
check("2 new week: no lane change from the old week's burn", r["lanes"] == 6)
fresh(6, [(2, 48), (1, 50)], reset=NOW + 100 * 3600)
r = step(usage(3, 100))
check("2 week drops more than 5 points with the same reset: samples cleared", len(bq.pace_state()["samples"]) == 1 and "new week" in r["why"])
fresh(6, [(2, 48), (1, 50)], reset=NOW + 100 * 3600)
r = step(usage(50, 100))
check("2 same week: samples kept", len(bq.pace_state()["samples"]) == 3)

# ---- (3) lanes in state/, not settings.json ----
before = open(SETTINGS_FILE, "rb").read()
fresh(8, [(4, 15)]); step(usage(20, 100))
check("3 settings.json is never written by the pacer", open(SETTINGS_FILE, "rb").read() == before)
bq.reload_settings()
check("3 reload_settings applies the paced lane count", bq.SETTINGS["claude_slots"] == bq.pace_state()["lanes"] == 5)
check("3 STATUS.md slots line names the pacing", bq.pace_status_note() == " (paced 3-10)")
settings(pace={"enabled": False})
check("3 pacing off: the lanes are settings claude_slots again", bq.SETTINGS["claude_slots"] == 5 and bq.pace_status_note() == "")
settings(claude_slots=7, pace={})
check("3 pacing is off unless enabled is a JSON true", bq.SETTINGS["claude_slots"] == 7 and not bq.pace_cfg()["enabled"])
settings()
os.remove(bq.pace_file()); bq.reload_settings()
check("3 no state yet: the lanes start from claude_slots", bq.SETTINGS["claude_slots"] == 5)
# review fix round 1: a T3 boost's claude_slots seeds the paced lanes (hooks/pace.py paced from boost.claude_slots)
B_UNTIL = (bq.datetime.datetime.now() + bq.datetime.timedelta(hours=3)).astimezone().isoformat(timespec="minutes")
fresh(4, [(4, 15)], last_change=NOW - 5 * 3600)
settings(boost={"until": B_UNTIL, "claude_slots": 10})
check("3 boost claude_slots 10 with paced state 4: the runner runs 10 lanes", bq.SETTINGS["claude_slots"] == 10)
check("3 a non-runner reload (bqueue status) does not write the seed", bq.pace_state().get("lanes") == 4)
r = step(usage(20, 100))   # burn 1.25 %/h vs need 0.8 since the old change would cut 4 -> 3; the seed resets the burn window
st = bq.pace_state()
check("3 the pacing step starts from the boost lanes and saves the seed",
      r["lanes"] == st["lanes"] == 10 and st.get("boost_seed") == f"{B_UNTIL}|10" and r["changed"] and "T3 boost claude_slots" in r["why"])
check("3 the seed restarts the burn window (no change from the pre-boost burn)", abs(st.get("last_change", 0) - NOW) < 1 and "too few samples" in r["why"])
bq.reload_settings()
check("3 reload after the seed: still 10 lanes", bq.SETTINGS["claude_slots"] == 10)
st["lanes"] = 7; bq.pace_save(st); bq.reload_settings()   # the pacer cut during the boost: the same boost does not re-seed
check("3 the same boost does not re-seed over a later pacing step", bq.SETTINGS["claude_slots"] == 7)
settings(boost={"until": B_UNTIL, "claude_slots": 9})
check("3 T3 changes the boost's claude_slots: seeded again", bq.SETTINGS["claude_slots"] == 9)
settings(boost={"until": B_UNTIL, "claude_slots": 14})
check("3 boost lanes stay inside max_slots", bq.SETTINGS["claude_slots"] == 10)
bq._IS_RUNNER[0] = True; bq.DRY = False
try:
    settings(boost={"until": B_UNTIL, "claude_slots": 8})
    check("3 the runner process saves the seed on reload", bq.pace_state().get("lanes") == 8 and bq.pace_state().get("boost_seed") == f"{B_UNTIL}|8")
finally:
    bq._IS_RUNNER[0] = False; bq.DRY = True
settings(boost={"until": "2000-01-01T00:00+00:00", "claude_slots": 3})
check("3 an expired boost seeds nothing", bq.SETTINGS["claude_slots"] == 8)
settings(); os.remove(bq.pace_file()); bq.reload_settings()

# ---- (4) last-day boost ----
def row(id, model="opus", areas="docs/x/"):
    return "\t".join([id, "r", "@trunk", model, "p.md", areas, "-", f"queue({id}): x", "t", "-", "-"])
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join(r + "\n" for r in rows))
write_queue([row("plain-docs"), row("haiku-x", "haiku", "packages/frontier-ledger/src/"),
             row("money-x", "opus", "packages/frontier-ledger/src/,docs/ledger.md"), row("fable-docs", "fable", "docs/spec/x.md"),
             row("gate-x", "opus", "scripts/check-gates.mjs,docs/review/wallet.md"), row("runner-x", "opus", "bqueue.py,settings.json,hooks/"),
             row("oc-money", "volume", "packages/frontier-ledger/src/")])
OPUS, FABLE, HAIKU = bq.resolve_model("opus"), bq.resolve_model("fable"), bq.resolve_model("haiku")
# 20 h left, week 50: need 2.5 %/h; burn 1.0 over 4 h: behind; lanes already at 10
fresh(10, [(4, 46)]); r = step(usage(50, 20))
st = bq.pace_state()
check("4 last day, lanes at the top, burn below need: boost on until the reset - 5 min",
      abs(st.get("boost_until", 0) - (NOW + 20 * 3600 - 300)) < 1 and "last-day xhigh boost on" in r["why"])
check("4 last-day boost grants xhigh to a plain item", bq.run_effort("plain-docs", OPUS) == ("xhigh", "last-day boost"))
check("4 last-day boost: never Haiku", bq.run_effort("haiku-x", HAIKU) == (None, ""))
check("4 STATUS.md names the last-day boost", "last-day xhigh boost" in bq.pace_status_note())
r = step(usage(50, 20))
check("4 boost stays on while still behind", bq.pace_boost_until() > NOW and "boost off" not in r["why"])
fresh(10, [(4, 30)], boost_until=NOW + 3600); r = step(usage(50, 20))   # burn 5 %/h, need 2.5
check("4 boost off again when burning too fast", "boost_until" not in bq.pace_state() and "last-day boost off" in r["why"])
fresh(6, [(4, 46)]); r = step(usage(50, 20))
check("4 no boost while lanes are below the top (they rise first)", "boost_until" not in bq.pace_state() and r["lanes"] == 9)
fresh(10, [(4, 46)]); r = step(usage(50, 30))
check("4 no boost more than 24 h before the reset", "boost_until" not in bq.pace_state())
fresh(10, [(4, 92)]); r = step(usage(96, 20))
check("4 no boost with 95% or more used", "boost_until" not in bq.pace_state())
settings(pace={"enabled": False}); fresh(10, boost_until=NOW + 3600)
check("4 pacing off: a boost left in state grants nothing", bq.pace_boost_until() == 0 and bq.run_effort("plain-docs", OPUS) == (None, ""))
settings(); os.remove(bq.pace_file())

# ---- (5) CRITICAL effort routing ----
check("5 CRITICAL money areas -> xhigh on opus", bq.run_effort("money-x", OPUS) == ("xhigh", "CRITICAL money areas"))
check("5 CRITICAL money areas -> xhigh on the Opus stand-in for Fable", bq.run_effort("money-x", dict(OPUS, fallback="fable")) == ("xhigh", "CRITICAL money areas"))
check("5 raw Fable model stays high-capped", bq.run_effort("fable-docs", {"runner": "claude", "model": "fable", "effort": "high"}) == (None, ""))
check("5 remapped fable route runs Opus xhigh (zero Fable, 27 Dec)", bq.run_effort("fable-docs", FABLE) == ("xhigh", "route opus-xhigh"))
check("5 Fable row on the Opus stand-in (Fable limit, 8 Dec 11:51) -> high", bq.run_effort("fable-docs", dict(OPUS, fallback="fable")) == (None, ""))
check("5 Fable row paced to Opus (M11) -> high", bq.run_effort("fable-docs", dict(OPUS, fallback="fable-pace")) == (None, ""))
check("5 docs item stays high", bq.run_effort("plain-docs", OPUS) == (None, ""))
check("5 gates item (and a docs path that names wallet) stays high", bq.run_effort("gate-x", OPUS) == (None, ""))
check("5 runner item stays high", bq.run_effort("runner-x", OPUS) == (None, ""))
check("5 Haiku never xhigh, even on money areas", bq.run_effort("haiku-x", HAIKU) == (None, ""))
check("5 OpenCode is untouched", bq.run_effort("oc-money", bq.resolve_model("volume")) == (None, ""))
check("5 unknown item stays high", bq.run_effort("not-in-queue", OPUS) == (None, ""))
settings(pace={"enabled": True, "critical_xhigh": False})
check("5 critical_xhigh=false: money item high", bq.run_effort("money-x", OPUS) == (None, ""))
settings()
bq.SETTINGS["boost"] = {"until": (bq.datetime.datetime.now() + bq.datetime.timedelta(hours=1)).astimezone().isoformat(), "effort": "max"}
check("5 a T3 boost grants xhigh (max is never used)", bq.run_effort("plain-docs", OPUS) == ("xhigh", "boost"))
bq.SETTINGS.pop("boost")
# a dry agent call: effort on the command line, the grant exists only during the call, the cost row names the effort that ran
gdir = bq.effort_grant_dir()
seen = {}
_dry = bq.dry_agent
def spy(id, role, json_out, attempt):
    seen[id] = sorted(os.listdir(gdir)) if os.path.isdir(gdir) else []
    return _dry(id, role, json_out, attempt)
bq.dry_agent = spy
def go(id, runner):
    w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
    ok = bq.run_agent(id, "implement", runner, w, "do it", "implement", "resume")
    return ok, json.load(open(bq.P("state", id, "dry-cmd-implement.json")))
ok, rec = go("money-x", OPUS)
cmd = rec["cmd"]; sid = cmd[cmd.index("--session-id") + 1]
check("5 dry run: CRITICAL call passes --effort xhigh", ok[0] and cmd[cmd.index("--effort") + 1] == "xhigh")
check("5 dry run: the grant names this session and exists during the call", seen.get("money-x") == [sid] and (rec["effort_grant"] or "").startswith("xhigh "))
check("5 dry run: the grant is removed when the call ends", os.path.isdir(gdir) and not os.listdir(gdir))
check("5 grant folder is 0711 (nobody else can list it)", os.path.isdir(gdir) and stat.S_IMODE(os.stat(gdir).st_mode) == 0o711)
rows = [x for x in bq.read_costs() if x["item"] == "money-x"]
check("5 the cost row books xhigh", rows and rows[-1]["effort"] == "xhigh")
ok, rec = go("plain-docs", OPUS)
cmd = rec["cmd"]
check("5 dry run: a plain call passes --effort high and gets no grant", cmd[cmd.index("--effort") + 1] == "high" and seen.get("plain-docs") == [] and rec["effort_grant"] is None)
rows = [x for x in bq.read_costs() if x["item"] == "plain-docs"]
check("5 the cost row books high", rows and rows[-1]["effort"] == "high")
bq.dry_agent = _dry
# grant files: content, expiry sweep, bad session ids
p, nonce = bq.write_effort_grant("0" * 8 + "-0000-4000-8000-" + "0" * 12, "money-x")
words = open(p).read().split()
check("5 grant file holds the hash of the nonce, never the nonce", len(words) == 4 and words[0] == "xhigh" and nonce not in open(p).read()
      and words[3] == __import__("hashlib").sha256(nonce.encode()).hexdigest() and stat.S_IMODE(os.stat(p).st_mode) == 0o644)
check("5 grant expires after the agent timeout", NOW + bq.SETTINGS["agent_timeout_min"] * 60 < int(words[1]) < NOW + bq.SETTINGS["agent_timeout_min"] * 60 + 3600)
check("5 sweep keeps a live grant", bq.sweep_effort_grants() == 0 and os.path.exists(p))
check("5 sweep removes an expired grant", bq.sweep_effort_grants(now=int(words[1]) + 1) == 1 and not os.path.exists(p))
check("5 no grant for a session id that is not a uuid", bq.write_effort_grant("../../x", "money-x") == (None, None) and bq.write_effort_grant(None, "x") == (None, None))

# ---- (6) an agent cannot request xhigh ----
wdir = tempfile.mkdtemp(prefix="bqpace-wrap-")
grants = os.path.join(wdir, "grants"); os.makedirs(grants); os.chmod(grants, 0o711)
fake = os.path.join(wdir, "real-claude")
open(fake, "w").write('#!/usr/bin/env bash\nprintf "ARGS %s\\n" "$*"\nprintf "STDIN %s\\n" "$(cat)"\n'); os.chmod(fake, 0o755)
src = open(os.path.join(ROOT, "hooks", "claude-wrapper.sh")).read()
check("6 wrapper: grant folder, owner and real claude are fixed lines", src.count("GRANT_DIR=/srv/bark-queue/effort-grants\n") == 1
      and src.count("GRANT_OWNER=bark\n") == 1 and src.count("REAL_CLAUDE=/home/bark/.npm-global/bin/claude\n") == 1)
check("6 wrapper: the old global boost file is not read", "effort-boost-until\"" not in src and "f=/srv/bark-queue/effort-boost-until" not in src)
def wrapper(owner=None):
    w = os.path.join(wdir, f"claude-{owner or 'me'}")
    s = src.replace("GRANT_DIR=/srv/bark-queue/effort-grants", f"GRANT_DIR={grants}").replace("GRANT_OWNER=bark", f"GRANT_OWNER={owner or getpass.getuser()}")
    open(w, "w").write(s.replace("REAL_CLAUDE=/home/bark/.npm-global/bin/claude", f"REAL_CLAUDE={fake}")); os.chmod(w, 0o755)
    return w
W = wrapper()
def run(args, stdin=None, env=None, w=None):
    e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": wdir}; e.update(env or {})
    p = subprocess.run([w or W] + args, input=stdin if stdin is not None else "", capture_output=True, text=True, env=e, timeout=30)
    out = dict(l.split(" ", 1) if " " in l else (l, "") for l in p.stdout.splitlines())
    return out.get("ARGS", ""), out.get("STDIN", "")
SID = "1234abcd-0000-4000-8000-00000000beef"
def grant(sid=SID, until=None, nonce="ab" * 16, mode=0o644):
    path = os.path.join(grants, sid)
    h = __import__("hashlib").sha256(nonce.encode()).hexdigest()
    open(path, "w").write(f"xhigh {until or int(time.time()) + 3600} money-x {h}\n"); os.chmod(path, mode)
    return nonce
a, _ = run(["-p", "x", "--effort", "xhigh"])
check("6 xhigh without a session is clamped to high", "--effort high" in a and "xhigh" not in a)
a, _ = run(["-p", "x", "--effort=max"])
check("6 --effort=max without a grant -> --effort=high", "--effort=high" in a)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID],
           env={"BARK_EFFORT": "xhigh", "BQ_EFFORT_GRANT": "xhigh", "EFFORT": "xhigh", "CLAUDE_EFFORT": "xhigh", "BOOST": "1"})
check("6 environment variables an agent can set grant nothing", "--effort high" in a)
n = grant()
a, si = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\n")
check("6 runner grant + nonce on stdin -> xhigh", "--effort xhigh" in a)
check("6 the nonce is not passed on to Claude", n not in si and si == "")
a, _ = run(["-p", "x", "--effort", "max", "--resume", SID], stdin=n + "\nrest")
check("6 max with a grant -> xhigh (never max), --resume names the session", "--effort xhigh" in a and "max" not in a)
a, si = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\nprompt text\n")
check("6 stdin after the nonce line reaches Claude unchanged", "--effort xhigh" in a and si == "prompt text")
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID])
check("6 a session id seen in ps is not enough (no nonce)", "--effort high" in a)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin="cd" * 16 + "\n")
check("6 a wrong nonce grants nothing", "--effort high" in a)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", "1234abcd-0000-4000-8000-00000000dead"], stdin=n + "\n")
check("6 a grant is for its own session only", "--effort high" in a)
grant(until=int(time.time()) - 5)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\n")
check("6 an expired grant grants nothing", "--effort high" in a)
grant(mode=0o666)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\n")
check("6 a world-writable grant file grants nothing", "--effort high" in a)
grant(); os.chmod(grants, 0o777)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\n")
check("6 a grant in a writable folder grants nothing (anyone could have put it there)", "--effort high" in a)
os.chmod(grants, 0o711)
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", SID], stdin=n + "\n", w=wrapper("root"))
check("6 a grant not owned by the runner's user grants nothing", "--effort high" in a)
other = os.path.join(wdir, "forged"); open(other, "w").write(open(os.path.join(grants, SID)).read())
LINK = "1234abcd-0000-4000-8000-00000000f00d"; os.symlink(other, os.path.join(grants, LINK))
a, _ = run(["-p", "x", "--effort", "xhigh", "--session-id", LINK], stdin=n + "\n")
check("6 a symlinked grant grants nothing", "--effort high" in a)
a, _ = run(["-p", "x", "--effort", "high", "--session-id", SID], stdin=n + "\n")
check("6 a high call stays high", "--effort high" in a)
a, _ = run(["-p", "/usage"])
check("6 calls without --effort pass unchanged", a == "-p /usage")
# runner side: nothing an agent can set in the environment changes the decision
os.environ.update(BQ_EFFORT="xhigh", BARK_EFFORT_GRANT="xhigh", CLAUDE_CODE_EFFORT="xhigh")
check("6 runner: environment does not raise a plain item", bq.run_effort("plain-docs", OPUS) == (None, ""))
check("6 runner: effective effort of an ungranted xhigh run is high", bq.effective_effort(dict(OPUS, effort="xhigh", effort_grant=None)) == "high")
for k in ("BQ_EFFORT", "BARK_EFFORT_GRANT", "CLAUDE_CODE_EFFORT"): os.environ.pop(k)
# queue-33b: the runner's code is in bqlib/*.py (bqueue.py is the entry point only), so the check reads every module
_bqsrc = "\n".join(open(p, encoding="utf-8").read() for p in sorted(glob.glob(os.path.join(ROOT, "bqlib", "*.py"))))
check("6 runner: claude agents get the nonce on stdin, not in argv", "stdin_text=nonce" in _bqsrc)

# ---- (7) Fable mode, /usage parsing, tick, CLI ----
bq.pace_save({"fable_mode": "priority"})
check("7 Fable mode comes from state while pacing", bq.fable_pace_mode() == "priority")
bq.SETTINGS["fable_pace"] = {"mode": "all", "_by": "pace"}
check("7 the stale settings value hooks/pace.py left is ignored", bq.fable_pace_mode() == "priority")
bq.SETTINGS["fable_pace"] = {"mode": "all"}
check("7 T3's hand-written fable_pace wins", bq.fable_pace_mode() == "all")
bq.SETTINGS.pop("fable_pace")
check("7 M11 reserve: 90% with 100 h left -> priority", bq.fable_mode(usage(10, 100, fable=90, fable_reset_h=100), NOW)[0] == "priority")
check("7 M11 behind the line -> all", bq.fable_mode(usage(10, 100, fable=30, fable_reset_h=100), NOW)[0] == "all")
check("7 M11 ahead of the line by more than 5 -> priority", bq.fable_mode(usage(10, 100, fable=50, fable_reset_h=100), NOW)[0] == "priority")
check("7 M11 reserve released in the last day", bq.fable_mode(usage(10, 100, fable=90, fable_reset_h=20), NOW)[0] == "all")
fresh(5, [(4, 17)]); r = step(usage(20, 100, fable=90, fable_reset_h=100))
check("7 pace step stores the Fable mode", bq.pace_state().get("fable_mode") == "priority" and bq.fable_pace_mode() == "priority")
out = ("Current session: 41% used · resets 6pm (Europe/Stockholm)\nCurrent week (all models): 37% used · resets Dec 17, 7am (Europe/Stockholm)\n"
       "Current week (Fable): 52% used · resets Dec 17, 7am (Europe/Stockholm)\n")
u = bq.parse_usage(out, NOW)
exp = bq.datetime.datetime(bq.datetime.datetime.fromtimestamp(NOW).year + (1 if bq.datetime.datetime.fromtimestamp(NOW).month < 6 else 0), 12, 17, 7, 0,
                           tzinfo=bq.ZoneInfo("Europe/Stockholm")).timestamp()
check("7 /usage parsed: week, 5-hour window, Fable, reset", u and u["week"] == 37 and u["session"] == 41 and u["fable"] == 52 and u["reset"] == exp == u["fable_reset"])
check("7 /usage without the weekly line -> None", bq.parse_usage("Not logged in", NOW) is None)
before = json.dumps(bq.pace_state(), sort_keys=True)
r = step(None)
check("7 unreadable /usage: no change", r["why"] == "unreadable" and json.dumps(bq.pace_state(), sort_keys=True) == before)
r = step(usage(20, 100), dry=True)
check("7 dry step writes nothing", json.dumps(bq.pace_state(), sort_keys=True) == before and r["why"].startswith("pace: "))
check("7 no pacing step in a dry run or outside the runner", bq.pace_tick() is False)
_real = (bq.DRY, bq._IS_RUNNER[0], bq.read_usage, bq.sweep_effort_grants)
calls = []
bq.DRY, bq._IS_RUNNER[0] = False, True
bq.read_usage = lambda now=None: (calls.append(1), usage(20, 100))[1]
bq.sweep_effort_grants = lambda now=None: 0
bq._pace.update(thread=None, last=0.0); fresh(5, [(4, 17)], last_tick=NOW - 31 * 60)
check("7 pace_tick starts a step 30 min after the last one", bq.pace_tick(NOW))
bq._pace["thread"].join(10)
check("7 the step ran in the background", calls == [1] and bq.pace_state().get("last_tick", 0) > NOW - 5)
check("7 the next tick inside 30 min does nothing", bq.pace_tick(NOW + 60) is False and calls == [1])
bq._pace.update(thread=None, last=0.0); fresh(5, last_tick=NOW - 10 * 60)
check("7 after a restart the rhythm continues from state", bq.pace_tick(NOW) is False and calls == [1])
settings(pace={"enabled": False}); bq._pace.update(thread=None, last=0.0)
check("7 pacing off: no step", bq.pace_tick(NOW + 7200) is False and calls == [1])
bq.DRY, bq._IS_RUNNER[0], bq.read_usage, bq.sweep_effort_grants = _real
settings()
p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "pace", "--help"], capture_output=True, text=True, env=dict(os.environ, BQ_HOME=home))
check("7 bqueue pace --dry / --step in the CLI", p.returncode == 0 and "--dry" in p.stdout and "--step" in p.stdout)
p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "pace"], capture_output=True, text=True, env=dict(os.environ, BQ_HOME=home))
check("7 bqueue pace prints the bounds and lanes", p.returncode == 0 and "pace settings:" in p.stdout and "lanes now:" in p.stdout)
repo_settings = json.load(open(os.path.join(ROOT, "settings.json")))
check("7 the tracked settings.json keeps only the bounds and the switch", isinstance(repo_settings.get("pace"), dict)
      and repo_settings["pace"].get("enabled") is True and repo_settings["pace"].get("min_slots") == 3 and repo_settings["pace"].get("max_slots") == 10
      and "lanes" not in repo_settings["pace"])

# ---- (8) queue-21b: the /usage source, and a bad reading ----
sched = sys.modules["bqlib.scheduler"]
# the installed CLI's /usage when it runs on a token from the environment (seen 12 Dec 2026): the cost summary only
SUMMARY = ("Estimated cost:        $0.0000\nTotal duration (API):  0s\nTotal duration (wall): 0s\n"
           "Total code changes:    0 lines added, 0 lines removed\nUsage:                 0 input, 0 output, 0 cache read, 0 cache write\n")
# the same CLI on the account login (what hooks/pace.py reads): the weekly percent with its reset
WEEKLY = ("Current session: 22% used · resets 9pm (Europe/Stockholm)\n"
          "Current week (all models): 20% used · resets Dec 17, 7am (Europe/Stockholm)\n"
          "Current week (Fable): 31% used · resets Dec 17, 7am (Europe/Stockholm)\n")
check("8 summary-only text: no reading", bq.parse_usage(SUMMARY, NOW) is None)
why = bq.usage_unreadable(SUMMARY, 0)
check("8 summary-only text: the reason names the summary, the missing line and what was read",
      "session cost summary" in why and "Current week (all models)" in why and "Estimated cost" in why and "token or API key" in why)
u = bq.parse_usage(WEEKLY, NOW)
check("8 the weekly text still parses (week, 5-hour window, Fable, reset)", u and u["week"] == 20 and u["session"] == 22 and u["fable"] == 31 and u["reset"])
check("8 empty output: says so with the exit code", bq.usage_unreadable("", 1) == "empty output (exit 1)")
check("8 weekly line without a reset time: says so", "no reset time" in bq.usage_unreadable("Current week (all models): 20% used\n"))
check("8 an unknown text: names the missing line and quotes what was read",
      "no 'Current week (all models): N% used' line (exit 1)" in bq.usage_unreadable("Not logged in · Please run /login", 1)
      and "Please run /login" in bq.usage_unreadable("Not logged in · Please run /login", 1))
check("8 the quoted excerpt hides a long token-like word", "sk-" not in bq.usage_excerpt("Invalid key sk-ant-abc123 " + "Q" * 40)
      and "Q" * 32 not in bq.usage_excerpt("x " + "Q" * 40) and len(bq.usage_excerpt("y" * 10 + " " + "word " * 100)) <= 163)

# read_usage runs the call hooks/pace.py runs: user settings only, the private folder, no claude.env, no token variables
class _R:
    def __init__(self, out, rc=0, err=""): self.stdout, self.returncode, self.stderr = out, rc, err
calls = []
def fake_run(out, rc=0, exc=None):
    def run(cmd, **kw):
        calls.append((cmd, kw))
        if exc: raise exc
        return _R(out, rc)
    return types.SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired)
_sub = sched.subprocess
FAKE_VARS = {k: "unused-test-value" for k in bq.USAGE_TOKEN_VARS}
os.environ.update(FAKE_VARS)
try:
    sched.subprocess = fake_run(WEEKLY)
    u = bq.read_usage(NOW)
    cmd, kw = calls[-1]
    check("8 read_usage: the claude call itself, no shell that loads claude.env", cmd == [bq.CLAUDE, "--setting-sources", "user", "-p", "/usage"]
          and not any("claude.env" in str(a) or a == "bash" for a in cmd))
    check("8 read_usage: no token variable in the call's environment (the account login is used)",
          not any(k in kw["env"] for k in bq.USAGE_TOKEN_VARS) and kw["env"].get("PATH") == os.environ.get("PATH"))
    check("8 read_usage: private folder and its own TMPDIR (bq6-001)", kw["cwd"] == bq.P("state", "pace-cwd") and kw["env"]["TMPDIR"] == bq.P("state", "pace-cwd", "tmp"))
    check("8 read_usage: a good reading is returned as parsed", u and u["week"] == 20 and u["reset"] and "error" not in u)
    check("8 the source check: no claude.env in the /usage call", "claude.env" not in open(sched.__file__, encoding="utf-8").read().split("def read_usage")[1].split("def median_item_minutes")[0])
    sched.subprocess = fake_run(SUMMARY)
    u = bq.read_usage(NOW)
    check("8 read_usage on the summary-only text: an error with the reason, no reading", u and "reset" not in u and "session cost summary" in u["error"])
    sched.subprocess = fake_run("", exc=subprocess.TimeoutExpired("claude", 120))
    check("8 read_usage: a timeout is an error with the reason", "timed out" in bq.read_usage(NOW)["error"])
    sched.subprocess = fake_run("Current week (all models): 20% used\n")
    check("8 read_usage: the weekly line without a reset is an error, not a reading", "no reset time" in bq.read_usage(NOW)["error"])
finally:
    sched.subprocess = _sub
    for k in FAKE_VARS: os.environ.pop(k, None)

# a bad reading keeps the lanes and logs one line with the reason; a good reading paces as before
PACE_LOG = os.path.join(home, "logs", "pace.log")
def pace_lines(): return open(PACE_LOG, encoding="utf-8").read().splitlines() if os.path.exists(PACE_LOG) else []
settings(); fresh(6, [(4, 15)])
before = json.dumps(bq.pace_state(), sort_keys=True); n0 = len(pace_lines())
bq.DRY = False
try:
    sched.subprocess = fake_run(SUMMARY)
    r = step(bq.read_usage(NOW))
    new_lines = pace_lines()[n0:]
    check("8 bad reading: lanes kept, no state written", r["lanes"] == 6 and not r["changed"] and r["why"] == "unreadable"
          and json.dumps(bq.pace_state(), sort_keys=True) == before)
    check("8 bad reading: exactly one log line, with what was read and why", len(new_lines) == 1 and "pace: /usage unreadable: only the session cost summary" in new_lines[0]
          and "read: claude --setting-sources user -p /usage" in new_lines[0] and "Claude lanes 6 kept (no change)" in new_lines[0])
    check("8 bad reading: the reason is in the step result and the runner's memory", "session cost summary" in r["reason"] and "session cost summary" in (bq._pace["unreadable_why"] or ""))
    r = step({"week": 20, "session": 10, "reset": None, "fable": None, "fable_reset": None})
    check("8 a reading without its reset never moves the lanes", r["lanes"] == 6 and "no reset time" in r["reason"] and pace_lines()[-1].endswith("Claude lanes 6 kept (no change)"))
    r = step(None)
    check("8 no reading at all: logged as such, lanes kept", r["why"] == "unreadable" and "unreadable: no reading;" in pace_lines()[-1])
    sched.subprocess = fake_run(WEEKLY)
    r = step(bq.read_usage(NOW))   # the weekly text read through read_usage: a normal step on its parsed week and reset
    st = bq.pace_state()
    check("8 good reading after bad ones: a normal step, the reason cleared", r["why"].startswith("pace: week 20%") and bq._pace["unreadable_why"] is None
          and bq._pace["unreadable_since"] is None and len(st["samples"]) == 2)
    fresh(6, [(4, 15)]); r = step(usage(20, 100))
    check("8 a good reading paces as before (6 -> 4)", r["lanes"] == 4 and r["changed"] and "Claude lanes 6 -> 4" in pace_lines()[-1])
finally:
    sched.subprocess = _sub; bq.DRY = True


# ---- (9) T3 27 Dec 2026: usage_reset explicit year & pace_step lead_hours ----
import datetime
from zoneinfo import ZoneInfo
_line_2027 = "Current week (all models): 0% used · resets Jan 3, 2027, 6pm (Europe/Stockholm)"
_now_dec27 = datetime.datetime(2026, 12, 27, 18, 10, tzinfo=ZoneInfo("Europe/Stockholm")).timestamp()
_ep_2027 = bq.usage_reset(_line_2027, now=_now_dec27)
_dt_2027 = datetime.datetime.fromtimestamp(_ep_2027, ZoneInfo("Europe/Stockholm")) if _ep_2027 else None
check("9 usage_reset parses explicit year (Jan 3, 2027, 6pm)", _dt_2027 is not None and (_dt_2027.year, _dt_2027.month, _dt_2027.day, _dt_2027.hour, _dt_2027.minute) == (2027, 1, 3, 18, 0))
_u_2027 = bq.parse_usage(_line_2027, now=_now_dec27)
check("9 parse_usage returns reset for explicit-year weekly line", _u_2027 is not None and _u_2027.get("week") == 0 and _u_2027.get("reset") == _ep_2027)
_orig_pace = dict(bq.SETTINGS.get("pace") or {})
try:
    bq.SETTINGS["pace"] = dict(_orig_pace, lead_hours=2.0)
    _st_lead = bq.pace_step({"week": 20, "session": 10, "reset": _now_dec27 + 10 * 3600, "fable": None, "fable_reset": None}, now=_now_dec27, dry=True)
    check("9 pace_step subtracts lead_hours from hours_left", "8.0 h to reset, need 10.00%/h" in _st_lead.get("why", ""))
    for _bad in ("2h", None, [], float("nan"), -3, 10 ** 400):
        bq.SETTINGS["pace"] = dict(_orig_pace, lead_hours=_bad)
        check(f"9 unreadable lead_hours {_bad!r} counts as 0", bq.pace_cfg()["lead_hours"] == 0.0)
    _promo = json.load(open(os.path.join(ROOT, "settings.json")))["pace"]["promo_end"]
    bq.SETTINGS["pace"] = dict(_orig_pace, lead_hours=2.0, promo_end=_promo)
    _z = ZoneInfo("Europe/Stockholm")
    def _at(*a): return datetime.datetime(*a, tzinfo=_z).timestamp()
    def _u(reset): return {"week": 0, "session": 0, "reset": reset, "fable": None, "fable_reset": None}
    _now = _at(2026, 12, 30, 7, 0)
    _w = bq.pace_step(_u(_at(2026, 12, 31, 7, 0)), now=_now, dry=True)["why"]
    check("9 before pool1's next week the discount is not counted twice", "22.0 h to reset, need 4.55%/h" in _w and "promo" not in _w)
    _now = _at(2026, 12, 31, 7, 0); _reset = _at(2027, 1, 7, 7, 0)
    _w = bq.pace_step(_u(_reset), now=_now, dry=True)["why"]
    # 90 h discounted + 76 h at 2x = 242 weighted hours
    check("9 pool1's next week plans the hours after 4 Jan 01:00 at 2x", "need 0.41%/h" in _w and "promo end planned at 2x (242.0 weighted h)" in _w)
    _w = bq.pace_apply(_u(_reset), now=_now, dry=True, pool={"name": "pool2", "config_dir": "/x/pool2"})["why"]
    check("9 the promo plan is pool1's only", "promo" not in _w)
    _now = _at(2027, 1, 4, 1, 0)
    _w = bq.pace_step(_u(_reset), now=_now, dry=True)["why"]
    check("9 after the promo ends pacing is plain again", "76.0 h to reset, need 1.32%/h" in _w and "promo" not in _w)
    _p2 = {"name": "pool2", "config_dir": "/x/pool2"}
    _end = _at(2027, 1, 4, 1, 0)
    with bq.pool_scope(_p2):
        bq.pace_save({"samples": [[_end - 2 * 3600, 0, 0, 3]], "reset": _reset, "lanes": 6})
    _w = bq.pace_apply({"week": 6, "session": 0, "reset": _reset, "fable": None, "fable_reset": None}, now=_end + 60, dry=True, pool=_p2)["why"]
    bq.SETTINGS["pace"] = dict(_orig_pace, lead_hours=2.0, promo_end=None)
    _w0 = bq.pace_apply({"week": 6, "session": 0, "reset": _reset, "fable": None, "fable_reset": None}, now=_end + 60, dry=True, pool=_p2)["why"]
    check("9 pool1's promo end keeps pool2's burn samples", _w == _w0)
    check("9 promo_end null switches the plan off", bq.pace_cfg()["promo_end"] is None)
finally:
    bq.SETTINGS["pace"] = _orig_pace

shutil.rmtree(home, ignore_errors=True); shutil.rmtree(wdir, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_usage_pacing: all probes pass")
