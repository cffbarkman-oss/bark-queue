"""queue-38-fable-pace-reserve (owner 9 Dec night M11, Q5 A, t220, rev-fable-bq-07 rf7-005/006/007/010).
Run: python3 -I tests/test_fable_pace.py

A scratch BQ_HOME (dry run). Probes:
 (1) Fable mode hysteresis at the boundary: from `all`, priority only above line + 5; from `priority`, back to `all` only below
     line + 3; the same through pace_apply with the mode kept in state/usage-pace.json;
 (2) the /usage Fable line missing: the mode stays, state marks it, STATUS.md warns, pace.log gets one WARNING line per hour;
     a readable line clears it; a fully unreadable /usage writes no state but still warns in STATUS.md;
 (3) the Fable weekly reset puts the mode back to `all` (at read time, and in state at the next step);
 (4) priority order: fable_rank (P4 re-review 0, Fable money / fable_paths row 1, rest 2) and the real loop starting the
     fable_only row first in priority mode, file order in `all`; a dry run_agent keeps Fable for a fable_paths row and moves a
     plain Fable row to Opus; the sort makes no gh call (PR files from the cache only, not cached ranks 1), also in one real loop;
 (5) lane step: the burn is judged per Claude-pool item holding a lane (items still running after a cut do not cut again;
     lanes held while fewer agent calls run still raise behind the line; a Claude reviewer on an OpenCode or Haiku item does
     not count), the lanes-held count is a time-weighted average, no second cut inside one median item duration (costs/all.tsv, default 60 min), the
     median itself, and the floor (pace.min_slots / pace_min_slots) and the 3-lane step."""
import os, tempfile, importlib.util, json, shutil, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqfable-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
_tm = json.load(open(os.path.join(home, "models.json"))); _tm["fable"] = {"runner": "claude", "model": "fable", "effort": "high"}; open(os.path.join(home, "models.json"), "w").write(json.dumps(_tm))
SETTINGS_FILE = os.path.join(home, "settings.json")
BASE_SETTINGS = {"claude_slots": 5, "pace": {"enabled": True, "min_slots": 3, "max_slots": 10}, "fable_only": ["rev-fable-*"],
                 "host_guard": {"enabled": False}}
json.dump(BASE_SETTINGS, open(SETTINGS_FILE, "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_FIXTURE_PRS=FX)
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
# Zero Fable (27 Dec 2026): production refuses this route. These probes keep the dormant per-pool Fable machinery covered.
assert bq.resolve_model("fable") is None
bq.fable_refused = lambda spec: False
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

NOW = time.time()
def usage(week, reset_h, session=10, fable=None, fable_reset_h=None):
    return {"week": week, "session": session, "reset": NOW + reset_h * 3600,
            "fable": fable, "fable_reset": NOW + fable_reset_h * 3600 if fable_reset_h is not None else None}
def fresh(lanes=None, samples=(), **extra):
    """state/usage-pace.json; samples as (hours ago, week %) or (hours ago, week %, Claude lanes held)."""
    st = {"samples": [[NOW - s[0] * 3600, s[1], 10] + ([s[2]] if len(s) > 2 else []) for s in samples]}
    if lanes is not None: st["lanes"] = lanes
    st.update(extra); bq.pace_save(st)
def step(u, at=NOW, **kw): return bq.pace_apply(u, at, **kw)
def settings(**kw):
    s = json.loads(json.dumps(BASE_SETTINGS)); s.update(kw); json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()
def warnings():
    try: return sum(1 for l in open(os.path.join(home, "logs", "pace.log")) if "WARNING: the /usage Fable line" in l)
    except FileNotFoundError: return 0

# ---- (1) hysteresis at the boundary: 84 h to the Fable reset puts the line at exactly 50% ----
U = lambda f: usage(10, 100, fable=f, fable_reset_h=84)
check("1 from all: line + 5 exactly stays all", bq.fable_mode(U(55), NOW, "all")[0] == "all")
check("1 from all: above line + 5 enters priority", bq.fable_mode(U(56), NOW, "all")[0] == "priority")
check("1 no previous mode behaves as all", bq.fable_mode(U(55), NOW)[0] == "all" and bq.fable_mode(U(56), NOW)[0] == "priority")
check("1 from priority: line + 3 exactly stays priority", bq.fable_mode(U(53), NOW, "priority")[0] == "priority")
check("1 from priority: line + 4 stays priority (inside the hysteresis)", bq.fable_mode(U(54), NOW, "priority")[0] == "priority")
check("1 from priority: below line + 3 leaves to all", bq.fable_mode(U(52), NOW, "priority")[0] == "all")
check("1 from all: line + 4 does not enter", bq.fable_mode(U(54), NOW, "all")[0] == "all")
check("1 the reason names the edge", "stays until below line + 3" in bq.fable_mode(U(53), NOW, "priority")[1])
check("1 the M11 reserve still holds (85% with 84 h left)", bq.fable_mode(U(85), NOW, "all")[0] == "priority")
fresh(5, [(4, 17)], fable_mode="priority"); step(U(53))
check("1 pace_apply: priority in state, 53% at line 50 -> stays priority", bq.pace_state()["fable_mode"] == "priority" and bq.fable_pace_mode() == "priority")
step(U(52), NOW + 60)
check("1 pace_apply: 52% -> all", bq.pace_state()["fable_mode"] == "all")
fresh(5, [(4, 17)], fable_mode="all"); step(U(55))
check("1 pace_apply: all in state, 55% -> stays all", bq.pace_state()["fable_mode"] == "all")
step(U(56), NOW + 60)
check("1 pace_apply: 56% -> priority", bq.pace_state()["fable_mode"] == "priority")

# ---- (2) the Fable line missing ----
fresh(5, [(4, 17)], fable_mode="priority", fable_reset=NOW + 84 * 3600)
w0 = warnings()
r = step(usage(20, 100))   # no Fable line in the reading
st = bq.pace_state()
check("2 missing line: the mode stays priority", st["fable_mode"] == "priority" and bq.fable_pace_mode() == "priority")
check("2 missing line: state marks since when", abs(float(st.get("fable_unread_since", 0)) - NOW) < 1)
check("2 missing line: the step says so", "Fable line unreadable since" in r["why"] and "mode stays priority" in r["why"])
check("2 missing line: one WARNING line in pace.log", warnings() == w0 + 1)
check("2 missing line alone is not a change", not r["changed"])
line = bq.fable_warning_line()
check("2 STATUS.md warning line names the mode", line and "Fable pacing blind" in line and "`priority`" in line)
bq.render_status([], None, {}, (0, 4, 0, 8))
check("2 STATUS.md carries the warning", "Fable pacing blind" in open(os.path.join(home, "STATUS.md")).read())
step(usage(20, 100), NOW + 1800)
check("2 a second step 30 min later: no second WARNING (one per hour)", warnings() == w0 + 1)
check("2 the since time is kept", abs(float(bq.pace_state()["fable_unread_since"]) - NOW) < 1)
step(usage(20, 100), NOW + 3700)
check("2 an hour later: the next WARNING", warnings() == w0 + 2)
r = step(U(53), NOW + 3800)
check("2 readable again: marker cleared, warning gone", "fable_unread_since" not in bq.pace_state() and bq.fable_warning_line() is None
      and "Fable line readable again" in r["why"])
before = json.dumps(bq.pace_state(), sort_keys=True)
r = step(None, NOW + 3900)
check("2 /usage fully unreadable: no state written", r["why"] == "unreadable" and json.dumps(bq.pace_state(), sort_keys=True) == before)
check("2 /usage fully unreadable: STATUS.md still warns", bool(bq.fable_warning_line()))
step(U(53), NOW + 4000)
check("2 a readable /usage clears the in-memory warning", bq.fable_warning_line() is None)
fresh(5, [(4, 17)], fable_mode="priority", fable_reset=NOW + 84 * 3600)
step(usage(20, 100), dry=True)
check("2 a dry step leaves the marker unwritten", "fable_unread_since" not in bq.pace_state())

# ---- (3) the Fable weekly reset ----
fresh(5, [(4, 17)], fable_mode="priority", fable_reset=NOW - 60)
check("3 stored Fable reset passed: the mode reads all before any step", bq.fable_pace_mode() == "all")
r = step(usage(20, 100, fable=1, fable_reset_h=167))
check("3 the step writes all and says why", bq.pace_state()["fable_mode"] == "all" and "Fable weekly reset" in r["why"]
      and abs(bq.pace_state()["fable_reset"] - (NOW + 167 * 3600)) < 1)
fresh(5, [(4, 17)], fable_mode="priority", fable_reset=NOW - 60)
step(usage(20, 100))   # the reset passed and the Fable line is missing: still all
check("3 reset passed with the line missing: all", bq.pace_state()["fable_mode"] == "all")
bq.SETTINGS["fable_pace"] = {"mode": "priority"}
check("3 T3's hand override still wins", bq.fable_pace_mode() == "priority")
bq.SETTINGS.pop("fable_pace")

# ---- (4) priority order ----
COLS = bq.COLS
def row(id, model, areas):
    return {"id": id, "repo": "r", "base": "@trunk", "model": model, "prompt_file": "p.md", "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": "-"}
def write_queue(rows): open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in COLS) + "\n" for r in rows))
ROWS = [row("plain-fable", "fable", "docs/spec/x.md"), row("core-fable", "fable", "packages/core/src/"),
        row("money-fable", "fable", "packages/wallet/src/"), row("opus-x", "opus", "packages/ui/"),
        row("rev-fable-money", "fable", "packages/wallet/src/")]
settings(fable_paths=["packages/core/"])
write_queue(ROWS); R = {r["id"]: r for r in ROWS}
fresh(5, [], fable_mode="priority")
check("4 setup: priority from state", bq.fable_pace_mode() == "priority")
ranks = {i: bq.fable_rank(r) for i, r in R.items()}
check("4 rank: P4 re-review 0, money Fable 1, fable_paths Fable 1, plain Fable 2, Opus 2",
      ranks == {"rev-fable-money": 0, "money-fable": 1, "core-fable": 1, "plain-fable": 2, "opus-x": 2})
settings()   # no fable_paths: the core row is a plain Fable row again
fresh(5, [], fable_mode="priority")
check("4 without settings.fable_paths only money_item counts", bq.fable_rank(R["core-fable"]) == 2 and bq.fable_rank(R["money-fable"]) == 1)
fresh(5, [], fable_mode="all")
check("4 mode all: every rank 2", all(bq.fable_rank(r) == 2 for r in ROWS))
# the real loop: pacing off (claude_slots 1), T3's hand override sets the mode
started = []
_run_item = bq.run_item; bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
_load = bq.load_per_cpu; bq.load_per_cpu = lambda: 0.0
def one_loop():
    workers, running = {}, {}
    for i in os.listdir(bq.P("state")):
        if os.path.isdir(bq.P("state", i)): shutil.rmtree(bq.P("state", i))
    bq._loop_once(workers, running)
    for t in workers.values(): t.join()
    return list(started)
settings(pace={"enabled": False}, claude_slots=1, fable_paths=["packages/core/"], fable_pace={"mode": "priority"})
started.clear(); got = one_loop()
check("4 loop, priority: the fable_only row starts first (file order puts it last)", got == ["rev-fable-money"])
write_queue([r for r in ROWS if r["id"] != "rev-fable-money"])
started.clear(); got = one_loop()
check("4 loop, priority: then a Fable money row before plain Fable and Opus rows", got == ["core-fable"])
settings(pace={"enabled": False}, claude_slots=1, fable_pace={"mode": "all"})
write_queue(ROWS); started.clear(); got = one_loop()
check("4 loop, mode all: file order (the plain Fable row first)", got == ["plain-fable"])
bq.run_item = _run_item; bq.time.sleep = _sleep; bq.load_per_cpu = _load
# run_agent: which Fable rows keep Fable in priority mode
settings(pace={"enabled": False}, claude_slots=1, fable_paths=["packages/core/"], fable_pace={"mode": "priority"})
write_queue(ROWS)
FABLE = bq.resolve_model("fable")
def go(id):
    w = bq.P("dry-wt", id); os.makedirs(w, exist_ok=True)
    bq.run_agent(id, "implement", FABLE, w, "do it", "implement", "resume")
    return bq.LAST_EFF.get(id) or {}
e = go("plain-fable")
check("4 run_agent, priority: a plain Fable row runs on Opus high (fable-pace)", e.get("model") == "opus" and e.get("fallback") == "fable-pace")
e = go("core-fable")
check("4 run_agent, priority: a fable_paths row keeps Fable", "fable" in str(e.get("model")) and not e.get("fallback"))
e = go("money-fable")
check("4 run_agent, priority: a money row keeps Fable", "fable" in str(e.get("model")) and not e.get("fallback"))

# queue-38 review (blocking): the priority sort makes no gh call. Before, fable_rank -> money_item -> pr_changed_files ran
# `gh pr view` / `gh pr diff` on the scheduler thread outside the queue-02 gh budget, every loop, for every waiting Fable row with a PR.
import subprocess
gh_calls, prf_calls = [], []
_sh, _pr_info, _prf = bq.sh, bq.pr_info, bq.pr_changed_files
def _rec_sh(cmd, *a, **k):
    if cmd and cmd[0] == "gh": gh_calls.append(cmd); return subprocess.CompletedProcess(cmd, 1, "", "stubbed: no gh in probes")
    return _sh(cmd, *a, **k)
bq.sh = _rec_sh
bq.pr_info = lambda *a, **k: (gh_calls.append(["gh", "pr", "view"]), {})[1]
URL, SHA = "https://github.com/o/r/pull/9", "c" * 40
settings(pace={"enabled": False}, claude_slots=1, fable_pace={"mode": "priority"})
write_queue(ROWS)
bq.DRY = False; bq.time.sleep = lambda s: None   # pr_changed_files' head retries
try:
    bq._pr_files_cache.clear(); bq.sset("plain-fable", "pr", URL); bq.sset("plain-fable", "pushed-sha", SHA)
    check("4 no gh: a Fable row whose PR files are not cached ranks 1 (fail closed)", bq.fable_rank(R["plain-fable"]) == 1)
    bq._pr_files_cache[(URL, SHA)] = (time.time(), ["docs/spec/x.md"])
    check("4 no gh: cached non-money PR files rank 2", bq.fable_rank(R["plain-fable"]) == 2)
    bq._pr_files_cache[(URL, SHA)] = (time.time(), ["packages/wallet/src/pay.ts"])
    check("4 no gh: cached money PR files rank 1", bq.fable_rank(R["plain-fable"]) == 1)
    bq.sdel("plain-fable", "pr")
    check("4 no gh: no PR, plain areas rank 2", bq.fable_rank(R["plain-fable"]) == 2)
    check("4 no gh: fable_rank made no gh call", gh_calls == [])
    bq.sset("plain-fable", "pr", URL); bq._pr_files_cache.clear()
    check("4 run_agent's path (fetch) still reads the PR and fails closed on a gh error",
          bq.fable_reserve_item("plain-fable", R["plain-fable"]["areas"]) is True and gh_calls != [])
finally:
    bq.DRY = True; bq._pr_files_cache.clear(); bq.time.sleep = _sleep
# the real loop in priority mode with Fable rows that have PRs: the sort never reaches pr_changed_files or gh
gh_calls.clear()
bq.pr_changed_files = lambda *a, **k: (prf_calls.append(a), None)[1]
bq.run_item = lambda it: started.append(it["id"]); bq.time.sleep = lambda s: None; bq.load_per_cpu = lambda: 0.0
for i in os.listdir(bq.P("state")):
    if os.path.isdir(bq.P("state", i)): shutil.rmtree(bq.P("state", i))
for i in ("plain-fable", "core-fable", "money-fable"): bq.sset(i, "pr", URL); bq.sset(i, "pushed-sha", SHA)
started.clear(); workers = {}
bq._loop_once(workers, {})
for t in workers.values(): t.join()
check("4 loop, priority: the sort made no gh call and no PR-files read", gh_calls == [] and prf_calls == [] and started == ["rev-fable-money"])
bq.sh, bq.pr_info, bq.pr_changed_files = _sh, _pr_info, _prf
bq.run_item = _run_item; bq.time.sleep = _sleep; bq.load_per_cpu = _load
for i in os.listdir(bq.P("state")):
    if os.path.isdir(bq.P("state", i)): shutil.rmtree(bq.P("state", i))

# ---- (5) lane step ----
settings()
COSTS = bq.P("costs", "all.tsv")
def ledger(spans_min, path=COSTS, age_days=1):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    t0 = NOW - age_days * 86400; L = ["\t".join(bq.COST_COLS)]
    fmt = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) + " CET"
    for i, m in enumerate(spans_min):
        L.append("\t".join([fmt(t0), f"item-{i}", "implement", "opus", "1", "1", "0", "0.1", "high", "claude"]))
        if m is not None: L.append("\t".join([fmt(t0 + m * 60), f"item-{i}", "review1", "opus", "1", "1", "0", "0.1", "high", "claude"]))
    open(path, "w").write("\n".join(L) + "\n")
scratch = os.path.join(home, "ledger.tsv")
ledger([30, 120, 150, None], scratch)
check("5 median item duration: first to last cost row, one-row items skipped", abs(bq.median_item_minutes(scratch, NOW) - 120) < 1.01)
ledger([30, 120, 150, 200], scratch)
check("5 median of an even count is the middle pair's mean", abs(bq.median_item_minutes(scratch, NOW) - 135) < 1.01)
ledger([30, 120], scratch)
check("5 fewer than 3 items: default 60", bq.median_item_minutes(scratch, NOW) == 60)
check("5 no ledger: default 60", bq.median_item_minutes(os.path.join(home, "none.tsv"), NOW) == 60)
ledger([3000, 4000, 5000], scratch)
check("5 the median is kept inside the bounds (at most 360)", bq.median_item_minutes(scratch, NOW) == 360)
ledger([30, 120, 150], scratch, age_days=30)
check("5 rows older than 14 days do not count", bq.median_item_minutes(scratch, NOW) == 60)

# per Claude lane held. need = 80 / 100 h = 0.8 %/h; burn 1.25 %/h over 4 h (err 0.25): too fast
fresh(6, [(4, 15, 9), (2, 17.5, 9)]); r = step(usage(20, 100), agents=9)
check("5 per lane held: 9 items still running on 6 lanes after a cut -> no over-cut (6 stays 6)", r["lanes"] == 6 and "over 9.0 Claude lanes held" in r["why"])
fresh(6, [(4, 15), (2, 17.5)]); r = step(usage(20, 100))
check("5 without an agent count: per lane as before (6 -> 4)", r["lanes"] == 4)
fresh(8, [(4, 15, 4), (2, 17.5, 4)]); r = step(usage(20, 100), agents=4)
check("5 per lane held: 4 items on 8 lanes -> target 3, at most 3 lanes per step (8 -> 5)", r["lanes"] == 5)
check("5 a cut records last_cut", abs(float(bq.pace_state().get("last_cut", 0)) - NOW) < 1)
settings(pace_min_slots=6)
fresh(8, [(4, 15, 4), (2, 17.5, 4)]); r = step(usage(20, 100), agents=4)
check("5 floor: pace_min_slots 6 holds the cut at 6", r["lanes"] == 6)
fresh(6, [(4, 15, 4), (2, 17.5, 4)]); r = step(usage(20, 100), agents=4)
check("5 floor: at the floor no further cut", r["lanes"] == 6 and not r["changed"])
settings()
# behind the line (need 1.6 %/h, burn 1.0 over 5 h): with only 2 agents on 4 lanes the lanes are idle, not the limit: no cut
fresh(4, [(5, 15, 2)]); r = step(usage(20, 50), agents=2)
check("5 behind the line with idle lanes: never a cut", r["lanes"] == 4)
# 4 agents on 4 lanes, behind: 4 x 1.6 / 1.0 = 6.4 -> 6; the 5-hour guard still blocks it
fresh(4, [(5, 15, 4)]); r = step(usage(20, 50), agents=4)
check("5 behind the line with every lane busy: raise (4 -> 6)", r["lanes"] == 6)
fresh(4, [(5, 15, 4)]); r = step(usage(20, 50, session=95), agents=4)
check("5 5-hour guard still blocks a raise", r["lanes"] == 4 and "5-hour window at 95%" in r["why"])
fresh(3, [(5, 15, 3)]); r = step(usage(20, 10), agents=3)
check("5 at most 3 lanes up per step (3 -> 6)", r["lanes"] == 6)
# the cut wait. Cut 90 min ago (last_change = last_cut), burn 4 points in 1.5 h: too fast even after the error band
def cut_case(mins_ago):
    fresh(8, [(mins_ago / 60, 16, 8)], last_change=NOW - mins_ago * 60, last_cut=NOW - mins_ago * 60)
    return step(usage(20 if mins_ago < 120 else 21, 100), agents=8)
ledger([30, 120, 150])   # median 120 min
r = cut_case(90)
check("5 no second cut inside one median item duration (90 of 120 min)", r["lanes"] == 8 and "cut wait: 90 of 120 min" in r["why"])
r = cut_case(130)
check("5 after the median duration the cut happens", r["lanes"] < 8)
os.remove(COSTS)
r = cut_case(90)
check("5 default wait 60 min: 90 min after a cut the next cut can happen", r["lanes"] < 8)
fresh(4, [(5, 15, 4)], last_cut=NOW - 600); r = step(usage(20, 50), agents=4)
check("5 the wait holds cuts only: a raise right after a cut still happens", r["lanes"] > 4)
# the count is a time-weighted average of what the loop saw since the last step
bq._pace["acc"] = None
check("5 lanes held: nothing noted yet -> no count (the step judges per lane)", bq.pace_take_agents(NOW) is None)
bq.pace_note_agents(2, NOW); bq.pace_note_agents(4, NOW + 600)
check("5 lanes held: time-weighted average (2 for 10 min, 4 for 10 min -> 3)", abs(bq.pace_take_agents(NOW + 1200) - 3.0) < 1e-6)
check("5 lanes held: the average restarts after each step (last count kept)", abs(bq.pace_take_agents(NOW + 1800) - 4.0) < 1e-6)
bq._pace["acc"] = None
# review round 2: the count is the items holding a Claude lane (the lane cap's count), not the agent calls in progress.
# 6 Claude items hold lanes (Opus and Fable; whether an agent call runs right now does not matter), one OpenCode money item
# with an extra Opus reviewer and one Haiku item hold no Claude lane; a finished thread is not in workers
held_rows = {f"c{i}": row(f"c{i}", "fable" if i % 2 else "opus", "x") for i in range(6)}
held_rows.update(oc=row("oc", "hard", "packages/core/src/"), hk=row("hk", "haiku", "x"))
check("5 lanes held: 6 Claude items counted, OpenCode (with its Opus reviewer) and Haiku items not",
      bq.claude_lanes_held(dict.fromkeys(held_rows), held_rows) == 6)
check("5 lanes held: an item no longer in running is not counted", bq.claude_lanes_held(dict.fromkeys(list(held_rows) + ["gone"]), held_rows) == 6)
# behind the line (need 1.6 %/h, burn 1.0 over 5 h), 6 lanes held: raise to 9, however few agent calls run at the step
bq.pace_note_agents(bq.claude_lanes_held(dict.fromkeys(held_rows), held_rows), NOW - 5 * 3600)
fresh(6, [(5, 15, 6)]); r = step(usage(20, 50), agents=bq.pace_take_agents(NOW))
check("5 lanes held but few agent calls, behind the line: still raises (6 -> 9)", r["lanes"] == 9 and "over 6.0 Claude lanes held" in r["why"])
bq._pace["acc"] = None
# ahead of the line (need 0.8, burn 1.25 over 4 h), 6 lanes held and 6 lanes: 6 x 0.8 / 1.25 = 3.84 -> 4 (as per lane)
fresh(6, [(4, 15, 6), (2, 17.5, 6)]); r = step(usage(20, 100), agents=6)
check("5 lanes held = lanes, ahead of the line: the same cut as per lane (6 -> 4)", r["lanes"] == 4)

if fails:
    print("FAIL:"); [print("  " + f) for f in fails]; raise SystemExit(1)
print("all probes pass")
