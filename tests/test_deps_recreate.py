"""queue-53-deps-follow-recreates (T3 16 Dec 2026 13:40): a dependency now follows a merged recreate or continuation of its closed PR.
Run: python3 -I tests/test_deps_recreate.py

dep_blocks waited until the dependency's own PR merged. When that PR was closed because the work landed through a recreate or
continuation item, every dependent waited for ever. Probes, run in a scratch BQ_HOME with a PR fixture or a fake gh (no network):
 (1) title markers: "Recreate #N", "supersedes #N", "Continuation on <repo> #N", one number each, keyword case ignored;
 (2) closed + merged recreate: met, logged once per dependent, the dependent is runnable in plan-check;
 (3) closed + open recreate: waits, and the reason (item_reason, STATUS.md, plan-check note and --json) names the successor first;
 (4) closed + no successor: waits with the old note and key, and needs no extra gh call at all;
 (5) chains of two, the depth limit of five hops, and cycle guards;
 (6) fail closed: gh failure, gh budget used up, an unknown fixture state, an open dependency PR, a successor done without a PR,
     a dependency still running;
 (7) same repo only: another repo's #N never matches, "Continuation on <other repo> #N" neither matches;
 (8) settings.superseded_by names a successor explicitly; a value that is no string is ignored;
 (9) round 2: continuations on the closed PR itself are transparent;
     the breadth-first walk takes each item once;
     queue-53b: dead successors give way to all others in the wait."""
import os, sys, tempfile, importlib.util, json, time, io, argparse, contextlib, subprocess, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqdeps53-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX, BQ_PUBLISHED_AREAS="")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear()
bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}
bq.REPOS["s"] = {"trunk": "main", "slug": "o/s", "path": "/nonexistent"}
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
bq.load_per_cpu = lambda: 0.0
bq.host_hold_reason = lambda pool, now=None: None
bq._swept[0] = time.time()
fails = []
def check(name, cond):
    if not cond: fails.append(name)
U = lambda n, slug="o/r": f"https://github.com/{slug}/pull/{n}"
def fixture(states, prs=None): json.dump({"prs": {"r": prs or [], "s": []}, "states": states}, open(FX, "w"))
COLS = bq.COLS
def row(id, depends="-", title="t", repo="r", areas=None):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas or f"src/{id}.py",
            "depends": depends, "commit_subject": f"queue({id}): x", "title": title, "adopt": "-", "kind": "-"}
def write_queue(rows, held=()):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in COLS) + "\n" for r in rows))
    open(bq.HELD_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in COLS) + "\n" for r in held))
def state(id, **kv):
    for k, v in kv.items(): bq.sset(id, k.replace("_", "-"), v)
def reset():
    import shutil
    shutil.rmtree(os.path.join(home, "state")); os.makedirs(os.path.join(home, "state"))
    bq._successor_logged.clear(); bq._pr_state.clear(); bq._merged.clear()
    bq.SETTINGS.pop("superseded_by", None); bq._gh_budget["left"] = None; logs.clear()
logs = []
_log = bq.log
bq.log = lambda m: logs.append(m)
def waits(id):
    it = next(x for x in bq.parse_tsv(bq.QUEUE_TSV) if x["id"] == id)
    return list(bq.dep_waits(it))
def reason(id):
    items = bq.parse_tsv(bq.QUEUE_TSV)
    return bq.item_reason(next(x for x in items if x["id"] == id), items, {}, {"r": [], "s": []})

# ---- (1) title markers ----
SO = lambda t: bq.supersedes_of({"title": t})
check("1 Recreate #N", SO("Recreate #183: venue fees") == [(None, 183)])
check("1 supersedes #N, keyword case ignored", SO("SUPERSEDES #9 and recreate #10") == [(None, 9), (None, 10)])
check("1 Continuation on <repo> #N keeps the repo as written", SO("Continuation on BLOOM #157 (fix CI)") == [("BLOOM", 157)])
check("1 a longer number is not a prefix match", SO("Recreate #1830") == [(None, 1830)])
check("1 a range names its first number only", SO("Recreate #183-#186") == [(None, 183)])
check("1 a word that merely ends in the keyword is never a marker", SO("unrecreate #5, pre-recreate #6, supersedes#7") == [])
check("1 no marker, no number", SO("depends on #12 landing") == [] and SO("") == [] and bq.supersedes_of({}) == [])
check("1 a repeated marker counts once", SO("Recreate #4; recreate #4") == [(None, 4)])

# ---- (2) closed + merged recreate: met ----
reset()
write_queue([row("dep"), row("rec", title="Recreate #11: the dep work again"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21))
fixture({U(11): "CLOSED", U(21): "MERGED"})
logs.clear()
check("2 met: no wait", waits("kid") == [] and reason("kid") is None)
check("2 logged with the successor and its PR number", logs == ["kid: dependency dep met through merged successor rec (#21)"])
waits("kid"); reason("kid")
check("2 logged once per dependent", len(logs) == 1)
items = bq.parse_tsv(bq.QUEUE_TSV)
r = bq.plan_check(items, {}, {"r": [], "s": []})
check("2 plan-check counts the dependent as runnable", r["runnable"] == 1 and r["successors"] == [])
# Review round 1: the met line now comes from the loop's item_reason alone. bqueue plan-check and the add and release
# gate never print or log it. The real log runs here, since the stub above would hide a line printed before the JSON.
RLOG = os.path.join(home, "logs", "runner.log")
had = os.path.exists(RLOG)
bq.log = _log; bq._successor_logged.clear()
o = io.StringIO()
with contextlib.redirect_stdout(o):
    try: bq.cmd_plan_check(argparse.Namespace(n=None, json=True, offline=False)); code = None
    except SystemExit as e: code = e.code
try: j = json.loads(o.getvalue())
except ValueError: j = None
check("2 plan-check --json prints valid JSON with a met dependency", code == 0 and j is not None and j["runnable"] == 1 and j["successor_waits"] == [])
check("2 plan-check writes nothing to runner.log", not had and not os.path.exists(RLOG))
o = io.StringIO()
with contextlib.redirect_stdout(o):
    try: bq.plan_gate([row("kid2", depends="dep")], os.path.join(home, "prompts")); code = None
    except SystemExit as e: code = e.code
check("2 the add and release gate prints and logs nothing either", code is None and o.getvalue() == "" and not os.path.exists(RLOG))
o = io.StringIO()
with contextlib.redirect_stdout(o): reason("kid"); reason("kid")
bq.log = lambda m: logs.append(m)
check("2 the loop's item_reason still logs it once to runner.log", os.path.exists(RLOG)
      and open(RLOG).read().count("kid: dependency dep met through merged successor rec (#21)") == 1)
# a failed dependency with a closed PR is met through the merged successor too
state("dep", status="failed"); bq._successor_logged.clear()
check("2 a failed dependency with a merged successor is met", waits("kid") == [])
# the successor row may sit in the held file
write_queue([row("dep"), row("kid", depends="dep")], held=[row("rec", title="Recreate #11")])
check("2 a held successor row counts", waits("kid") == [])

# ---- (3) closed + open recreate: waits and names the successor ----
reset()
write_queue([row("dep"), row("rec", title="recreate #11"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("rec", status="done-blocked", pr=U(21))
fixture({U(11): "CLOSED", U(21): "OPEN"})
w = waits("kid")
check("3 waits, held by the successor's PR", [(d, k, v) for d, k, _w, v in w] == [("dep", U(21), "rec")])
check("3 the reason names the successor first", reason("kid") == "depends on dep: successor rec #21 not merged yet (#11 closed unmerged)")
check("3 nothing logged as met", not any("met through" in m for m in logs))
import shutil; shutil.rmtree(os.path.join(home, "state", "rec"))   # not started yet: a queued successor is held as item:rec
w = waits("kid")
check("3 a queued successor holds it as item:<id>", [(k, v) for _d, k, _w, v in w] == [("item:rec", "rec")]
      and w[0][2] == "depends on dep: successor rec not done (#11 closed unmerged)")
state("rec", status="done-blocked", pr=U(21))
items = bq.parse_tsv(bq.QUEUE_TSV)
r = bq.plan_check(items, {}, {"r": [], "s": []})
check("3 plan-check lists the successor wait", r["successors"] == [("kid", "dep", "depends on dep: successor rec #21 not merged yet (#11 closed unmerged)")]
      and r["runnable"] == 0 and bq.plan_total(r) == 0)
t = bq.plan_table(r)
check("3 plan-check table shows it as a note", "note: kid waits for a successor: depends on dep: successor rec #21 not merged yet (#11 closed unmerged)" in t)
check("3 plan-check --json shows it", bq.plan_json(r)["successor_waits"] == [{"id": "kid", "depends": "dep", "reason": r["successors"][0][2]}])
fan = bq.fan_in(items, {}, {"r": [], "s": []})
check("3 fan-in counts the dependent on the successor's PR, not the closed one", fan.get(U(21)) == ["kid"] and U(11) not in fan)
# bqueue plan-check (the CLI): exit 0 since a successor wait is no violation, and the note is printed
o = io.StringIO()
with contextlib.redirect_stdout(o):
    try: bq.cmd_plan_check(argparse.Namespace(n=None, json=False, offline=False)); code = None
    except SystemExit as e: code = e.code
check("3 bqueue plan-check prints the note and exits 0", code == 0 and "note: kid waits for a successor: depends on dep: successor rec #21" in o.getvalue())
# bqueue status: the loop writes the waiting reason, STATUS.md shows it in the 120-character note
started = []
bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
workers, running = {}, {}
bq._loop_once(workers, running)
for th in list(workers.values()): th.join()
bq.time.sleep = _sleep
check("3 the loop stores the successor reason as the waiting reason", bq.sget("kid", "waiting") == "depends on dep: successor rec #21 not merged yet (#11 closed unmerged)" and "kid" not in started)
st = open(os.path.join(home, "STATUS.md")).read()
check("3 STATUS.md shows the successor for the waiting item", "| kid | queued |" in st and "successor rec #21 not merged yet" in st)
o = io.StringIO()
with contextlib.redirect_stdout(o): bq.cmd_status(argparse.Namespace())
check("3 bqueue status prints it", "successor rec #21 not merged yet" in o.getvalue())

# ---- (4) closed + no successor: the old note, no extra gh call ----
reset()
write_queue([row("dep"), row("other", title="Recreate #12"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11))
fixture({U(11): "CLOSED"})
check("4 waits with the old note and the old key", [(d, k, w, v) for d, k, w, v in waits("kid")] == [("dep", U(11), "depends on dep: PR not merged yet", None)])
check("4 the item_reason text is the old one", reason("kid") == "depends on dep: PR not merged yet")
state("dep", status="implement-running")
check("4 a dependency still running keeps the (not done) note", reason("kid") == "depends on dep (not done)")

# ---- (5) chains, depth limit, cycles ----
reset()
write_queue([row("dep"), row("s1", title="Recreate #11"), row("s2", title="Continuation on r #21"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="done-blocked", pr=U(21)); state("s2", status="done", pr=U(31))
fixture({U(11): "CLOSED", U(21): "CLOSED", U(31): "MERGED"})
check("5 chain of two: met through the second successor", waits("kid") == [] and logs[-1] == "kid: dependency dep met through merged successor s2 (#31)")
fixture({U(11): "CLOSED", U(21): "CLOSED", U(31): "OPEN"}); bq._successor_logged.clear()
check("5 chain of two, second not merged: waits on it, naming the closed hop",
      reason("kid") == "depends on dep: successor s2 #31 not merged yet (via s1; #11 closed unmerged)" and waits("kid")[0][1] == U(31))
fixture({U(11): "CLOSED", U(21): "OPEN", U(31): "MERGED"})
check("5 an open middle link is not followed", reason("kid") == "depends on dep: successor s1 #21 not merged yet (#11 closed unmerged)")
# depth: dep -> c1 -> ... -> cN, each closed but the last, which is merged
def chain(n):
    reset()
    rows = [row("dep"), row("kid", depends="dep")] + [row(f"c{i}", title=f"Recreate #{10 + i - 1}") for i in range(1, n + 1)]
    write_queue(rows)
    state("dep", status="done-blocked", pr=U(10))
    states = {U(10): "CLOSED"}
    for i in range(1, n + 1):
        state(f"c{i}", status="done-blocked" if i < n else "done", pr=U(10 + i))
        states[U(10 + i)] = "CLOSED" if i < n else "MERGED"
    fixture(states)
    return waits("kid")
check("5 five hops: met", chain(5) == [])
w6 = chain(6)
check("5 six hops: waits (max depth 5), held by the fifth", len(w6) == 1 and w6[0][3] == "c5" and "via c1, c2, c3, c4" in w6[0][2])
# cycle: s1 and s2 name each other's closed PR, neither merged; dep names s1's (dep is on the path, so it is never revisited)
reset()
write_queue([row("dep", title="supersedes #21"), row("s1", title="Recreate #11, supersedes #31"), row("s2", title="supersedes #21"),
             row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="done-blocked", pr=U(21)); state("s2", status="done-blocked", pr=U(31))
fixture({U(11): "CLOSED", U(21): "CLOSED", U(31): "CLOSED"})
w = waits("kid")
check("5 cycle: ends and waits", len(w) == 1 and w[0][3] == "s2" and "(via s1;" in w[0][2])
bq.SETTINGS["superseded_by"] = {"dep": "dep", "s1": "s1"}
check("5 a self-reference in superseded_by is ignored", len(waits("kid")) == 1)
# the dependent never succeeds its own dependency
reset()
write_queue([row("dep"), row("kid", depends="dep", title="Recreate #11")])
state("dep", status="done-blocked", pr=U(11)); fixture({U(11): "CLOSED"})
check("5 the dependent is not its own dependency's successor", reason("kid") == "depends on dep: PR not merged yet")

# ---- (6) fail closed ----
reset()
write_queue([row("dep"), row("rec", title="Recreate #11"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21))
fixture({U(11): "WEIRD", U(21): "MERGED"})
check("6 an unknown fixture state for the dependency's PR keeps it waiting (old note)", reason("kid") == "depends on dep: PR not merged yet")
fixture({U(11): "OPEN", U(21): "MERGED"})
check("6 an open dependency PR waits for that PR (old note), even with a merged successor", reason("kid") == "depends on dep: PR not merged yet")
fixture({U(11): "CLOSED", U(21): "MERGED"}); state("rec", status="failed")
check("6 a merged successor that did not end ok waits", reason("kid") == "depends on dep: successor rec ended failed (#11 closed unmerged)")
os.remove(os.path.join(home, "state", "rec", "pr")); state("rec", status="done")
check("6 a successor done without a PR waits", reason("kid") == "depends on dep: successor rec done without a PR (#11 closed unmerged)")
state("rec", pr="not a url"); fixture({U(11): "CLOSED", "not a url": "MERGED"})
check("6 a dependency PR that is no github URL never has a marker successor", bq.successor_ids("dep", "not a url", bq.parse_tsv(bq.QUEUE_TSV), set()) == [])
# the real gh path (no fixture): a fake gh answers
state("rec", pr=U(21))
os.environ.pop("BQ_FIXTURE_PRS")
gh = []
def fake_sh(answers):
    def sh(cmd, **k):
        gh.append(cmd)
        url = cmd[3] if len(cmd) > 3 else ""
        a = answers.get(url)
        if isinstance(a, Exception): raise a
        return subprocess.CompletedProcess(cmd, *(a if a else (1, "", "gh: error")))
    return sh
_sh = bq.sh
bq.sh = fake_sh({U(11): (0, "CLOSED\n", ""), U(21): (0, "MERGED\n", "")})
check("6 real gh: closed + merged is met", waits("kid") == [] and len(gh) == 3)   # dep merged?, dep state, rec merged?
reset(); state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21)); gh.clear()
bq.sh = fake_sh({U(11): (1, "", "HTTP 502"), U(21): (0, "MERGED\n", "")})
check("6 real gh: a gh failure on the dependency's PR waits (old note)", reason("kid") == "depends on dep: PR not merged yet")
check("6 real gh: the failure is kept for the TTL and not asked again", (reason("kid"), len(gh)) == ("depends on dep: PR not merged yet", 2))
reset(); state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21)); gh.clear()
bq.sh = fake_sh({U(11): subprocess.TimeoutExpired("gh", 60), U(21): (0, "MERGED\n", "")})
check("6 real gh: a timeout waits and does not raise", reason("kid") == "depends on dep: PR not merged yet")
reset(); state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21)); gh.clear()
bq.sh = fake_sh({U(11): (0, "CLOSED\n", ""), U(21): (1, "", "HTTP 502")})
check("6 real gh: a gh failure on the successor's PR waits", reason("kid") == "depends on dep: successor rec #21 not merged yet (#11 closed unmerged)")
reset(); state("dep", status="done-blocked", pr=U(11)); state("rec", status="done", pr=U(21)); gh.clear()
bq.sh = fake_sh({U(11): (0, "CLOSED\n", ""), U(21): (0, "MERGED\n", "")})
bq._gh_budget["left"] = 1   # one call left: the dependency's merge check takes it, its state read is refused
check("6 real gh: a refused state read (budget used up) waits", reason("kid") == "depends on dep: PR not merged yet" and len(gh) == 1 and U(11) not in bq._pr_state)
bq._gh_budget["left"] = 5
check("6 real gh: ... and is asked in a later poll", reason("kid") is None)
# no successor at all: GitHub is never asked for the dependency's state
reset(); write_queue([row("dep"), row("kid", depends="dep")]); state("dep", status="done-blocked", pr=U(11)); gh.clear()
bq.sh = fake_sh({U(11): (0, "CLOSED\n", "")})
check("4 no successor: one gh call (the merge check), as before", reason("kid") == "depends on dep: PR not merged yet" and len(gh) == 1)
bq.sh = _sh
os.environ["BQ_FIXTURE_PRS"] = FX

# ---- (7) same repo only ----
reset()
write_queue([row("dep"), row("other-repo", repo="s", title="Recreate #11"), row("wrong-cont", title="Continuation on s #11"),
             row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("other-repo", status="done", pr=U(21, "o/s")); state("wrong-cont", status="done", pr=U(22))
fixture({U(11): "CLOSED", U(21, "o/s"): "MERGED", U(22): "MERGED"})
check("7 another repo's Recreate #N does not match", reason("kid") == "depends on dep: PR not merged yet")
check("7 Continuation on another repo does not match", bq.successor_ids("dep", U(11), bq.parse_tsv(bq.QUEUE_TSV), set()) == [])
write_queue([row("dep"), row("cont", title="Continuation on R #11"), row("cont2", title="continuation on o/r #11"), row("kid", depends="dep")])
check("7 Continuation on the same repo matches by name or slug, in any case", bq.successor_ids("dep", U(11), bq.parse_tsv(bq.QUEUE_TSV), set()) == ["cont", "cont2"])
# a dependency PR in a repo unknown to repos.json has no marker successor
check("7 an unknown repo slug has no marker successor", bq.successor_ids("dep", U(11, "x/y"), bq.parse_tsv(bq.QUEUE_TSV), set()) == [])

# ---- (8) settings.superseded_by ----
reset()
write_queue([row("dep"), row("moved", title="t"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("moved", status="done", pr=U(5, "o/s"))
fixture({U(11): "CLOSED", U(5, "o/s"): "MERGED"})
check("8 without the setting: waits", reason("kid") == "depends on dep: PR not merged yet")
bq.SETTINGS["superseded_by"] = {"dep": ["moved"]}
check("8 a value that is not a string is ignored", reason("kid") == "depends on dep: PR not merged yet")
bq.SETTINGS["superseded_by"] = "dep=moved"
check("8 a setting that is not an object is ignored", reason("kid") == "depends on dep: PR not merged yet")
bq.SETTINGS["superseded_by"] = {"dep": "moved"}
check("8 superseded_by[d] == s: met", reason("kid") is None and logs[-1] == "kid: dependency dep met through merged successor moved (#5)")

# ---- (9) review round 2: a continuation on the closed PR itself is transparent; the walk takes each item once ----
# Reviewer 2's probe: ended "Continuation on r #11" rows whose own PR is #11 (they pushed to it), plus one queued recreate.
# The old depth-first walk expanded them in every order (412 successor_ids calls for five) and then named a dead continuation.
calls = []
_si = bq.successor_ids
bq.successor_ids = lambda *a: (calls.append(a[0]), _si(*a))[1]
def shared(k, rec=None):
    reset()
    write_queue([row("dep")] + [row(f"c{i}", title="Continuation on r #11") for i in range(k)]
                + [row("rec", title="Recreate #11"), row("kid", depends="dep")])
    state("dep", status="done-blocked", pr=U(11))
    for i in range(k): state(f"c{i}", status="failed" if i % 2 else "done-blocked", pr=U(11))
    if rec: state("rec", status=rec, pr=U(21))
    fixture({U(11): "CLOSED", U(21): "MERGED"})
    calls.clear()
    return waits("kid")
for k in (5, 7):
    w = shared(k)
    check(f"9 {k} continuations on #11 itself: each item costs a single successor_ids call", len(calls) == 2 + k)
    check(f"9 {k} continuations on #11 itself: the wait names the queued recreate (item:rec) and no via",
          [(d, key, v) for d, key, _w, v in w] == [("dep", "item:rec", "rec")] and w[0][2] == "depends on dep: successor rec not done (#11 closed unmerged)")
fan = bq.fan_in(bq.parse_tsv(bq.QUEUE_TSV), {}, {"r": [], "s": []})
check("9 fan-in counts the dependent on the recreate and never on the closed PR", fan.get("item:rec") == ["kid"] and U(11) not in fan)
w = shared(5, rec="done")
check("9 met once the recreate merges, and logged with it", w == [] and logs == ["kid: dependency dep met through merged successor rec (#21)"])
# with no other successor, a continuation on the closed PR itself leaves the old note and the old key
reset()
write_queue([row("dep"), row("c0", title="Continuation on r #11"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("c0", status="done-blocked", pr=U(11))
fixture({U(11): "CLOSED"})
check("9 only a continuation on #11 itself: the old note and blocker key", [(d, k, w, v) for d, k, w, v in waits("kid")] == [("dep", U(11), "depends on dep: PR not merged yet", None)])
write_queue([row("dep"), row("c0", title="Continuation on r #11"), row("rec", title="Recreate #11"), row("kid", depends="dep")])
state("c0", status="implement-running")
check("9 a running continuation on #11 itself gives way to the queued recreate in the wait", reason("kid") == "depends on dep: successor rec not done (#11 closed unmerged)")
# its superseded_by successor still joins the walk, at its depth and without a via
write_queue([row("dep"), row("c0", title="Continuation on r #11"), row("moved"), row("kid", depends="dep")])
state("c0", status="done-blocked")
bq.SETTINGS["superseded_by"] = {"c0": "moved"}
fixture({U(11): "CLOSED", U(5, "o/s"): "MERGED"})
check("9 superseded_by of a continuation on #11 itself: the wait names that successor, with no via", reason("kid") == "depends on dep: successor moved not done (#11 closed unmerged)")
state("moved", status="done", pr=U(5, "o/s"))
check("9 superseded_by of a continuation on #11 itself: met through it once merged", waits("kid") == [] and logs == ["kid: dependency dep met through merged successor moved (#5)"])
# a closed successor whose successor the walk already holds is still followed: it is never named itself
reset()
write_queue([row("dep"), row("s1", title="Recreate #11"), row("s2", title="Recreate #11, recreate #21"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="done-blocked", pr=U(21))
fixture({U(11): "CLOSED", U(21): "CLOSED"})
check("9 a closed successor whose own successor the walk already holds is never named", reason("kid") == "depends on dep: successor s2 not done (#11 closed unmerged)")
# a closed successor whose only successor is a continuation on its own PR is named itself, as the walk falls back to it
reset()
write_queue([row("dep"), row("s1", title="Recreate #11"), row("c", title="Continuation on r #21"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="done-blocked", pr=U(21)); state("c", status="done-blocked", pr=U(21))
fixture({U(11): "CLOSED", U(21): "CLOSED"})
w = waits("kid")
check("9 a closed successor followed only by a continuation on its own PR is the one named",
      [(d, k, why, v) for d, k, why, v in w] == [("dep", U(21), "depends on dep: successor s1 #21 not merged yet (#11 closed unmerged)", "s1")])
# the wait names the nearest successor: s2 on the first level, not s3 behind the closed s1
reset()
write_queue([row("dep"), row("s1", title="Recreate #11"), row("s3", title="Recreate #21"), row("s2", title="Recreate #11"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="done-blocked", pr=U(21))
fixture({U(11): "CLOSED", U(21): "CLOSED"})
check("9 the wait names the nearest successor, never one further behind a closed successor", reason("kid") == "depends on dep: successor s2 not done (#11 closed unmerged)")
# a diamond: t succeeds both a and b, and is still walked once
reset()
write_queue([row("dep"), row("a", title="Recreate #10"), row("b", title="Recreate #10"), row("t", title="Recreate #11, recreate #12"),
             row("u", title="Recreate #13"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(10)); state("a", status="done-blocked", pr=U(11)); state("b", status="done-blocked", pr=U(12))
state("t", status="done-blocked", pr=U(13))
fixture({U(n): "CLOSED" for n in (10, 11, 12, 13)})
calls.clear()
check("9 a diamond: the item that both closed successors name is walked just once",
      reason("kid") == "depends on dep: successor u not done (via a, t; #10 closed unmerged)" and len(calls) == 5)
# breadth-first: x is five hops down the a-chain but two through b1, so its merged successor m is met at depth three
reset()
write_queue([row("dep"), row("a1", title="Recreate #10"), row("a2", title="Recreate #11"), row("a3", title="Recreate #12"),
             row("a4", title="Recreate #13"), row("b1", title="Recreate #10"), row("x", title="Recreate #14, recreate #21"),
             row("m", title="Recreate #31"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(10))
for i in range(1, 5): state(f"a{i}", status="done-blocked", pr=U(10 + i))
state("b1", status="done-blocked", pr=U(21)); state("x", status="done-blocked", pr=U(31)); state("m", status="done", pr=U(41))
fixture({**{U(n): "CLOSED" for n in (10, 11, 12, 13, 14, 21, 31)}, U(41): "MERGED"})
check("9 breadth-first: an item is walked at its smallest depth", waits("kid") == [] and logs == ["kid: dependency dep met through merged successor m (#41)"])
bq.successor_ids = _si
# queue-53b (round-2 reviewer 2, high): a dead successor is named only when no other successor is left. Dead: ended failed
# or no-changes, or done without a PR. As it stands it can never meet dep. A continuation that failed before it pushed has
# no PR on record, so it is not transparent. The wait and the fan-in key go to the successor that can clear it.
def dead(st, pr=None, rec=True, states=None):
    """Successor c ("Continuation on r #11", status st, PR pr), then a queued "Recreate #11" when rec: kid's waits."""
    reset()
    write_queue([row("dep"), row("c", title="Continuation on r #11")] + ([row("rec", title="Recreate #11")] if rec else [])
                + [row("kid", depends="dep")])
    state("dep", status="done-blocked", pr=U(11)); state("c", status=st)
    if pr: state("c", pr=pr)
    fixture(states or {U(11): "CLOSED", U(22): "CLOSED"})
    return waits("kid")
fan_now = lambda: bq.fan_in(bq.parse_tsv(bq.QUEUE_TSV), {}, {"r": [], "s": []})
REC = [("dep", "item:rec", "depends on dep: successor rec not done (#11 closed unmerged)", "rec")]
ALONE = lambda key, why: [("dep", key, f"depends on dep: successor c {why} (#11 closed unmerged)", "c")]
check("9 a failed continuation with no PR gives way to rec, the queued recreate", dead("failed") == REC)
check("9 fan-in counts kid on item:rec, never on the failed item", fan_now() == {"item:rec": ["kid"]})
check("9 a failed successor on a closed PR of its own gives way too", dead("failed", pr=U(22)) == REC)
check("9 fan-in never counts that closed PR", fan_now() == {"item:rec": ["kid"]})
check("9 no-changes, and done without a PR, give way as well", dead("no-changes") == REC and dead("done") == REC and dead("done-blocked") == REC)
check("9 a dead successor alone is still named: failed, no PR", dead("failed", rec=False) == ALONE("item:c", "ended failed"))
check("9 alone and failed on its own closed PR: the key is that PR", dead("failed", pr=U(22), rec=False) == ALONE(U(22), "ended failed"))
check("9 alone and no-changes", dead("no-changes", rec=False) == ALONE("item:c", "ended no-changes"))
check("9 alone and done without a PR", dead("done", rec=False) == ALONE("item:c", "done without a PR"))
check("9 a running successor is live, so it stays the wait", dead("implement-running") == ALONE("item:c", "not done"))
check("9 a done successor with an open PR is live and stays the wait",
      dead("done", pr=U(22), states={U(11): "CLOSED", U(22): "OPEN"}) == ALONE(U(22), "#22 not merged yet"))
reset()
write_queue([row("dep"), row("c", title="Continuation on r #11"), row("c2", title="Recreate #11"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("c", status="no-changes"); state("c2", status="failed")
fixture({U(11): "CLOSED"})
check("9 two dead successors: the first in walk order is named", reason("kid") == "depends on dep: successor c ended no-changes (#11 closed unmerged)")
# a live successor further on, and a followed one, are named before a nearer dead one
reset()
write_queue([row("dep"), row("c", title="Continuation on r #11"), row("s1", title="Recreate #11"), row("s2", title="Recreate #21"),
             row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("c", status="failed"); state("s1", status="done-blocked", pr=U(21))
fixture({U(11): "CLOSED", U(21): "CLOSED"})
check("9 a live successor behind a closed one comes before a nearer dead one",
      waits("kid") == [("dep", "item:s2", "depends on dep: successor s2 not done (via s1; #11 closed unmerged)", "s2")])
write_queue([row("dep"), row("c", title="Continuation on r #11"), row("s1", title="Recreate #11"), row("t", title="Continuation on r #21"),
             row("kid", depends="dep")])
state("t", status="done-blocked", pr=U(21))
check("9 a followed successor is named before a dead one",
      waits("kid") == [("dep", U(21), "depends on dep: successor s1 #21 not merged yet (#11 closed unmerged)", "s1")])
# gating is unchanged. A failed successor on a closed PR is still followed. Only a done one with a merged PR meets dep.
reset()
write_queue([row("dep"), row("c", title="Continuation on r #11"), row("m", title="Recreate #22"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("c", status="failed", pr=U(22)); state("m", status="done", pr=U(32))
fixture({U(11): "CLOSED", U(22): "CLOSED", U(32): "MERGED"})
check("9 a failed successor with a closed PR is followed: met through its recreate",
      waits("kid") == [] and logs == ["kid: dependency dep met through merged successor m (#32)"])
fixture({U(11): "CLOSED", U(22): "CLOSED", U(32): "OPEN"})
check("9 while that recreate is open, the wait names it via the failed one",
      reason("kid") == "depends on dep: successor m #32 not merged yet (via c; #11 closed unmerged)")
# round-2 reviewer 2 nit: two gating guards that no probe pinned. A dependency that has not ended waits as before, and a
# successor that has not ended is never followed, even when its PR is closed and a recreate of it merged.
reset()
write_queue([row("dep"), row("rec", title="Recreate #11"), row("kid", depends="dep")])
state("dep", status="implement-running", pr=U(11)); state("rec", status="done", pr=U(21))
fixture({U(11): "CLOSED", U(21): "MERGED"})
check("9 a running dependency with a merged recreate still waits", reason("kid") == "depends on dep (not done)")
os.remove(os.path.join(home, "state", "dep", "status"))
check("9 a queued dependency with a merged recreate still waits", reason("kid") == "depends on dep (not done)")
reset()
write_queue([row("dep"), row("s1", title="Recreate #11"), row("m", title="Recreate #21"), row("kid", depends="dep")])
state("dep", status="done-blocked", pr=U(11)); state("s1", status="implement-running", pr=U(21)); state("m", status="done", pr=U(31))
fixture({U(11): "CLOSED", U(21): "CLOSED", U(31): "MERGED"})
check("9 a successor that has not ended is never followed", reason("kid") == "depends on dep: successor s1 not done (#11 closed unmerged)")

bq.log = _log
if fails:
    print("FAIL: " + "; ".join(fails)); print(f"scratch home kept: {home}"); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)   # round-2 reviewer 2 nit: no bqdeps53- folder is left behind by a passing run
print("all queue-53 dependency-successor probes passed")
