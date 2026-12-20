"""queue-26-blocker-fan-in (owner t193u, 10 Dec 2026): stop many items waiting on one PR. Run: python3 -I tests/test_fan_in.py

On 10 Dec 12:40, 12 items waited on fold-12b, 6 on the fold-12 PR, 6 on bark-queue #1, 4 on bark-recon #72 and 10 on a linear prot-*
chain. Probes, one block per rule, in a scratch BQ_HOME with a PR fixture (no network, no gh):
 (1) fan-in score: per blocker the queued items it holds, by overlap and by dependency (transitively along a chain), without the
     items that clear it; STATUS.md shows the top blockers;
 (2) blocker-first: a free lane goes first to the item whose PR or continuation clears the biggest blocker, file order breaks ties;
 (3) fan-in alert: a blocker holding >= fan_in_alert items for over 60 minutes goes to "Waiting for Charlie / T3" with its reason;
 (4) admission check in `bqueue add`: warnings (never a refusal) for an overlap with a PR that holds many items, and for a
     dependency chain longer than max_chain;
 (5) overlap safety is not loosened: item_reason gives the same reasons as before, O1 still holds a blocker-first item."""
import os, sys, tempfile, importlib.util, json, time, io, argparse, contextlib, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqfanin-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear(); bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
bq.load_per_cpu = lambda: 0.0          # the shared server's load must not hold the probe's starts
bq.host_hold_reason = lambda pool, now=None: None   # nor the host guard v2 (load5, PSI, busy%)
bq._swept[0] = time.time()             # no tmp sweep from a probe
fails = []
def check(name, cond):
    if not cond: fails.append(name)
U = lambda n: f"https://github.com/o/r/pull/{n}"
def fixture(prs, states=None): json.dump({"prs": {"r": prs}, "states": states or {}}, open(FX, "w"))
def pr(n, head, files, labels, base="main"): return {"number": n, "url": U(n), "base": base, "head": head, "files": files, "labels": labels}
PR12 = pr(12, "queue/fold-12b-2026-12-10", ["docs/audit/protected-changes.md", "packages/a/x.ts", "packages/c/y.ts"], ["needs-owner-decision"])
PR7 = pr(7, "queue/small-2026-12-10", ["packages/z/y.ts"], ["needs-attention"])
fixture([PR12, PR7])
COLS = bq.COLS
def row(id, areas, depends="-", adopt="-", kind="-"):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas, "depends": depends,
            "commit_subject": f"queue({id}): x", "title": "t", "adopt": adopt, "kind": kind}
def write_queue(rows, path=None):
    open(path or bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in COLS) + "\n" for r in rows))
def state(id, **kv):
    for k, v in kv.items(): bq.sset(id, k.replace("_", "-"), v)
def settings(**kv):
    """Write settings.json (the loop re-reads it every time) and apply it now."""
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.update(kv)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.update(kv)
def reset_state():
    import shutil
    shutil.rmtree(os.path.join(home, "state")); os.makedirs(os.path.join(home, "state"))

ROWS = [row("fold-12b", "packages/a/,docs/audit/protected-changes.md"), row("small", "packages/z/"),
        *[row(f"a{i}", "packages/a/") for i in range(1, 7)],
        row("z1", "packages/z/"), row("d1", "packages/q/", depends="small"),
        row("c1", "packages/c/"), row("c2", "packages/c2/", depends="c1"), row("c3", "packages/c3/", depends="c2"),
        row("plain1", "packages/free/"), row("plain2", "packages/free2/"), row("res-1", "-", kind="research"),
        row("small-fix1", "packages/z/", adopt="/wt/bq-small|queue/small-2026-12-10"),
        row("fold-12b-fix1", "packages/a/", adopt="/wt/bq-fold-12b|queue/fold-12b-2026-12-10")]
def base_state():
    reset_state()
    state("fold-12b", status="done-blocked", note="needs Charlie's decision on 1 item(s)", pr=U(12), branch="queue/fold-12b-2026-12-10")
    state("small", status="done-blocked", note="review still blocking after 2 fix rounds (blocking=1 high=0 owner-decision=0)", pr=U(7), branch="queue/small-2026-12-10")
    # the continuations are on their own PR's branch; the runner's settings let them past that PR (overlap_ignore_by_item, as for rf-*)
    settings(overlap_ignore_by_item={"fold-12b-fix*": ["r#12"], "small-fix*": ["r#7"]})
write_queue(ROWS); base_state()
items = bq.parse_tsv(bq.QUEUE_TSV); prs = {"r": bq.open_prs("r")}

# ---- (1) fan-in score ----
fan = bq.fan_in(items, {}, prs)
check("1 #12 holds the six packages/a items and the c-chain (c1 by overlap, c2 and c3 through it)",
      fan.get(U(12)) == sorted([f"a{i}" for i in range(1, 7)] + ["c1", "c2", "c3"]))
check("1 #7 holds z1 by overlap and d1 by dependency (small is done-blocked, its PR not merged)", fan.get(U(7)) == ["d1", "z1"])
check("1 a queued chain root holds what depends on it", fan.get("item:c1") == ["c2", "c3"] and fan.get("item:c2") == ["c3"])
check("1 an item that clears a blocker is not counted as held by it", "fold-12b-fix1" not in fan.get(U(12), []) and "small-fix1" not in fan.get(U(7), []))
check("1 a free item and a research item are held by nothing", not any(i in v for v in fan.values() for i in ("plain1", "plain2", "res-1")))
check("1 every item is listed once per blocker", all(len(v) == len(set(v)) for v in fan.values()))
# a running item holds by overlap (its PR key once it has one, else item:<id>); a manual claim is a blocker too
fan_r = bq.fan_in(items, {"plain1": row("plain1", "packages/free/")}, prs)
check("1 queued items behind a running item count on it", fan_r.get("item:plain1") is None)
fan_r = bq.fan_in(items + [row("p1b", "packages/free/x/")], {"plain1": row("plain1", "packages/free/")}, prs)
check("1 running item without a PR is item:<id>", fan_r.get("item:plain1") == ["p1b"])
open(os.path.join(home, "QUEUE.md"), "w").write("# Q\n\n## Claims\n\n| Item | Status | Who | Areas |\n|---|---|---|---|\n| hand-1 | claimed | T3 | packages/free2/ |\n")
check("1 manual claim is a blocker", bq.fan_in(items, {}, prs).get("claim:hand-1") == ["plain2"])
os.remove(os.path.join(home, "QUEUE.md"))
# research items are held only by dependencies
fan_x = bq.fan_in(items + [row("res-2", "packages/a/", depends="c3", kind="research")], {}, prs)
check("1 research is held by its dependency chain, not by overlap", "res-2" in fan_x.get("item:c3", []) and "res-2" in fan_x.get(U(12), []))
# a PR the item's areas overlap but that targets another base (old stack) holds nothing, as in item_reason
fixture([PR12, PR7, pr(30, "old/stack", ["packages/free/f.ts"], ["on-hold"], base="round3b")])
check("1 a PR on another base holds nothing", U(30) not in bq.fan_in(items, {}, {"r": bq.open_prs("r")}))
fixture([PR12, PR7])
# targets: adopt branch, own queue branch, *-fix* / rev-fable-* names (only when exactly one PR fits)
ctx = bq.fan_ctx(items, prs)
check("1 adopt branch target", U(12) in bq.item_targets(row("x-cont", "packages/a/", adopt="/w|queue/fold-12b-2026-12-10"), ctx))
check("1 *-fix* name target", U(7) in bq.item_targets(row("small-fix2", "packages/z/"), ctx))
check("1 rev-fable name target", U(12) in bq.item_targets(row("rev-fable-fold-12b", "packages/a/"), ctx))
check("1 -fixtures is not a fix row", bq.item_targets(row("small-fixtures", "packages/z/"), ctx) == {"item:small-fixtures"})
check("1 own queue branch PR target", U(7) in bq.item_targets(row("small", "packages/z/"), {**ctx, "pr": {}, "branch_pr": {}}))

# STATUS.md shows the top blockers
head, sec = bq.fan_in_status_lines(fan, [], items, {}, prs)
check("1 status header names the top blocker first", head.startswith("- Blockers: r#12 holds 9 items (a1, a2, a3, a4, ...); "), )
check("1 status header lists the chain root", "item c1 holds 2 items (c2, c3)" in head)
check("1 no alert section without alerts", sec == [])
bq.render_status(items, None, {}, (0, 25, 0, 60), (head, sec))
st = open(os.path.join(home, "STATUS.md")).read()
check("1 STATUS.md has the Blockers line", "- Blockers: r#12 holds 9 items" in st)
check("1 nothing queued waits: Blockers none", bq.fan_in_status_lines({}, [], [], {}, {})[0].startswith("- Blockers: none"))

# ---- (3) fan-in alert ----
t0 = 1_800_000_000.0
log_lines = []
_log = bq.log; bq.log = lambda m: log_lines.append(m)
check("3 first count starts the clock, no alert", bq.fan_in_track(fan, items, {}, prs, now=t0) == [])
snap = json.load(open(os.path.join(home, "state", "fan-in.json")))
check("3 snapshot keeps since for #12 only (9 >= 5; #7 holds 2)", snap["blockers"][U(12)]["since"] == t0 and snap["blockers"][U(7)]["since"] is None)
check("3 snapshot records the PR number, base and head for the admission check", snap["blockers"][U(12)]["number"] == 12 and snap["blockers"][U(12)]["base"] == "main")
check("3 no alert at 60 minutes", bq.fan_in_track(fan, items, {}, prs, now=t0 + 3600) == [])
al = bq.fan_in_track(fan, items, {}, prs, now=t0 + 3661)
check("3 alert after 60 minutes", [a[0] for a in al] == [U(12)] and al[0][2] == 61 and len(al[0][1]) == 9)
check("3 needs-owner-decision reason", al[0][3].startswith("needs-owner-decision"))
check("3 alert logged once", sum("fan-in alert: r#12" in m for m in log_lines) == 1)
bq.fan_in_track(fan, items, {}, prs, now=t0 + 3700)
check("3 alert not logged again", sum("fan-in alert: r#12" in m for m in log_lines) == 1)
head, sec = bq.fan_in_status_lines(fan, al, items, {}, prs)
bq.render_status(items, None, {}, (0, 25, 0, 60), (head, sec))
st = open(os.path.join(home, "STATUS.md")).read()
check("3 STATUS.md section Waiting for Charlie / T3", "## Waiting for Charlie / T3 (fan-in alert" in st)
check("3 STATUS.md alert line names the PR, count, time and reason",
      f"- r#12 {U(12)} holds 9 items for 61 min: needs-owner-decision" in st and "Held: a1, a2" in st)
# an incomplete PR list (gh error) keeps the clock; a real drop below the limit stops it
fan_drop = {k: v for k, v in fan.items() if k != U(12)}
check("3 gh error keeps the alert", [a[0] for a in bq.fan_in_track(fan_drop, items, {}, prs, complete=False, now=t0 + 3800)] == [U(12)])
check("3 a real drop ends the alert", bq.fan_in_track(fan_drop, items, {}, prs, now=t0 + 3900) == [])
check("3 and restarts the clock", bq.fan_in_track(fan, items, {}, prs, now=t0 + 4000) == [] and
      json.load(open(os.path.join(home, "state", "fan-in.json")))["blockers"][U(12)]["since"] == t0 + 4000)
# the limit and the time are settings
bq.SETTINGS["fan_in_alert"] = 2; bq.SETTINGS["fan_in_alert_minutes"] = 10
al = bq.fan_in_track(fan, items, {}, prs, now=t0 + 4100)
check("3 a lower limit starts the clocks of the smaller blockers", [a[0] for a in al] == [])
al = bq.fan_in_track(fan, items, {}, prs, now=t0 + 4100 + 601)
check("3 settings fan_in_alert / fan_in_alert_minutes", {a[0] for a in al} == {U(12), U(7), "item:c1"})
rs = {a[0]: a[3] for a in al}
check("3 a queued continuation on the PR is named in its reason", rs.get(U(7), "").startswith("continuation waiting: small-fix1"))
check("3 queued chain root reason", rs["item:c1"].startswith("queued, waiting: "))
bq.SETTINGS["fan_in_alert"] = 5; bq.SETTINGS["fan_in_alert_minutes"] = 60
# blocking reasons for T3: review blocking, CI red, ready-to-merge, lane wait, running, hand-made
items_nf = [x for x in items if not x["id"].endswith("-fix1")]
R = lambda key, labels=None, running=None: bq.blocker_reason(key, items_nf, running or {}, {"r": [dict(PR7, labels=labels or ["needs-attention"]), PR12]})
check("3 reason review blocking", R(U(7)).startswith("review blocking: review still blocking"))
state("small", note="review clean but CI fails beyond the known trunk line: gates: urls", attention_reason="ci-" + "a" * 40)
check("3 reason CI red", R(U(7)).startswith("CI red: "))
check("3 reason ready-to-merge", R(U(7), ["ready-to-merge"]).startswith("ready-to-merge"))
state("small-fix1", waiting="ready: waiting for a free claude lane (5 in use)")
check("3 reason lane wait (a continuation is ready, no lane)", bq.blocker_reason(U(7), items, {}, {"r": [PR7, PR12]}).startswith("lane wait: small-fix1"))
state("small", status="fixing")
check("3 reason running", R(U(7)).startswith("lane: item small is working on it"))
check("3 reason hand-made PR", bq.blocker_reason(U(99), items, {}, {"r": [pr(99, "hand", [], ["in-progress"])]}).startswith("not a queue PR"))
bq.log = _log

# ---- (2) blocker-first scheduling, through the real loop ----
write_queue(ROWS); base_state(); settings(claude_slots=1)
started = []
bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
workers, running = {}, {}
def loop():
    for t in list(workers.values()): t.join()
    bq._loop_once(workers, running)
loop()
check("2 the fold-12b continuation (clears #12, holds 9) starts before ordinary ready items", started == ["fold-12b-fix1"])
loop()
check("2 then the small continuation (clears #7, holds 2)", started == ["fold-12b-fix1", "small-fix1"])
loop(); loop()
check("2 then ordinary items in file order", started == ["fold-12b-fix1", "small-fix1", "plain1", "plain2"])
lg = open(os.path.join(home, "logs", "runner.log")).read()
check("2 the start is logged as blocker-first", "fold-12b-fix1: claimed and started (claude pool); blocker-first: clears r#12, which holds 9 queued item(s)" in lg)
st = open(os.path.join(home, "STATUS.md")).read()
check("2 the loop writes the Blockers line", "- Blockers: r#12 holds 9 items" in st)
# tie: two items clear blockers of the same size -> file order
fixture([PR12, PR7, pr(8, "queue/other-2026-12-10", ["packages/o/f.ts"], ["needs-attention"])])
tie = [row("t-plain", "packages/free3/"), row("other", "packages/o/"), row("o1", "packages/o/"), row("o2", "packages/o/"),
       row("small", "packages/z/"), row("z1", "packages/z/"), row("z2", "packages/z/"),
       row("other-fix1", "packages/o/", adopt="/w|queue/other-2026-12-10"), row("small-fix1", "packages/z/", adopt="/w|queue/small-2026-12-10")]
write_queue(tie); reset_state()
state("other", status="done-blocked", note="x", pr=U(8), branch="queue/other-2026-12-10")
state("small", status="done-blocked", note="x", pr=U(7), branch="queue/small-2026-12-10")
settings(overlap_ignore_by_item={"other-fix*": ["r#8"], "small-fix*": ["r#7"]})
started.clear(); loop()
check("2 equal fan-in: file order decides", started == ["other-fix1"])
loop()
check("2 then the other clearer, then the plain item", started == ["other-fix1", "small-fix1"])
# a queued chain root goes first too: the item others depend on
write_queue([row("p-a", "packages/free/"), row("root", "packages/r/"), row("k1", "packages/k1/", depends="root"), row("k2", "packages/k2/", depends="k1")])
fixture([]); reset_state(); started.clear(); loop()
check("2 the queued root of a chain goes first", started == ["root"])
fixture([PR12, PR7])

# ---- (5) overlap safety is not loosened ----
write_queue(ROWS); base_state(); items = bq.parse_tsv(bq.QUEUE_TSV); prs = {"r": bq.open_prs("r")}
IR = lambda id, running=None: bq.item_reason(next(x for x in items if x["id"] == id), items, running or {}, prs)
check("5 open-PR reason text unchanged", IR("a1") == "areas overlap open PR #12 (packages/a/x.ts)")
check("5 dependency reason text unchanged (done, PR not merged)", IR("d1") == "depends on small: PR not merged yet")
check("5 dependency reason text unchanged (not done)", IR("c2") == "depends on c1 (not done)")
check("5 running-item reason unchanged", IR("plain2", {"r1": row("r1", "packages/free2/sub/")}) == "areas overlap running item r1")
check("5 O1 reason unchanged", IR("fold-12b-fix1", {"r2": row("r2", "docs/audit/")}) is None)   # fix1's areas do not hold the register
prot_fix = row("fold-12b-fixp", "docs/audit/protected-changes.md,packages/a/", adopt="/w|queue/fold-12b-2026-12-10")
check("5 O1 holds a blocker-first item", bq.item_reason(prot_fix, items, {"r2": row("r2", "docs/audit/")}, prs) == "both edit docs/audit/protected-changes.md: waits for running item r2 (O1)")
bq.SETTINGS["overlap_ignore_running"] = ["fold-*"]
check("5 O1 holds a fold too", bq.item_reason(prot_fix, items, {"r2": row("r2", "docs/audit/protected-changes.md")}, prs) is not None)
check("5 a fold still skips other running items (one way)", bq.item_reason(row("fold-x", "packages/q/"), items, {"r3": row("r3", "packages/q/")}, prs) is None)
check("5 others still wait for a running fold", bq.item_reason(row("q-x", "packages/q/"), items, {"fold-x": row("fold-x", "packages/q/")}, prs) == "areas overlap running item fold-x")
bq.SETTINGS["overlap_ignore_running"] = []
check("5 without the ignore setting the continuation still waits on its own PR (no new exception)",
      bq.item_reason(row("cont-x", "packages/a/", adopt="/w|queue/fold-12b-2026-12-10"), items, {}, prs) == "areas overlap open PR #12 (packages/a/x.ts)")
# through the loop: the top clearer, held by O1, does not start; the next ready item does
ROWS_O1 = ROWS[:-1] + [prot_fix]
write_queue(ROWS_O1); base_state(); settings(overlap_ignore_by_item={"fold-12b-fix*": ["r#12"], "small-fix*": ["r#7"]})
started.clear(); workers.clear(); running.clear()
class Alive:
    def is_alive(self): return True
    def join(self): pass
workers["r2"] = Alive(); running["r2"] = row("r2", "docs/audit/")
settings(claude_slots=2)
bq._loop_once(workers, running)
check("5 O1-held clearer is not started", "fold-12b-fixp" not in started)
check("5 O1-held clearer shows the O1 reason", "(O1)" in (bq.sget("fold-12b-fixp", "waiting") or ""))
check("5 the lane goes to the next item that clears something", started == ["small-fix1"])
workers.clear(); running.clear(); settings(claude_slots=1)

# ---- (4) admission check in bqueue add ----
write_queue(ROWS); base_state(); items = bq.parse_tsv(bq.QUEUE_TSV); prs = {"r": bq.open_prs("r")}
bq.log = lambda m: None
bq.fan_in_track(bq.fan_in(items, {}, prs), items, {}, prs)
bq.log = _log
w = bq.admission_warnings([row("new-a", "packages/a/")])
check("4 overlap with a PR holding >= fan_in_alert items warns", len(w) == 1 and w[0].startswith("new-a: areas overlap open PR #12 (packages/a/x.ts), and that PR already holds 9 queued items"))
check("4 no warning for a PR under the limit", bq.admission_warnings([row("new-z", "packages/z/")]) == [])
check("4 no warning for free areas", bq.admission_warnings([row("new-f", "packages/zz/")]) == [])
check("4 the overlap rules are the scheduler's (fold-* ignores open PRs)", (bq.SETTINGS["overlap_ignore_by_item"].update({"fold-*": ["*"]}) or True)
      and bq.admission_warnings([row("fold-new", "packages/a/")]) == [])
check("4 research rows are not overlap-checked", bq.admission_warnings([row("res-new", "packages/a/", kind="research")]) == [])
check("4 unreadable PR files are reported, not fatal", (fixture([PR7]) or True) and any("could not read the files of r#12" in x for x in bq.admission_warnings([row("new-a2", "packages/a/")])))
fixture([PR12, PR7])
# chains: c1 -> c2 -> c3 exists (3 items); adding c4 makes 4 (= max_chain, fine); c4 + c5 makes 5 (warn once)
check("4 chain of max_chain items is fine", bq.admission_warnings([row("c4", "packages/c4/", depends="c3")]) == [])
w = bq.admission_warnings([row("c4", "packages/c4/", depends="c3"), row("c5", "packages/c5/", depends="c4")])
check("4 chain longer than max_chain warns once", len(w) == 1 and w[0].startswith("dependency chain of 5 items (max_chain 4): c1 -> c2 -> c3 -> c4 -> c5"))
check("4 chain warning suggests splitting or independent steps", "split the work or make the steps independent" in w[0])
check("4 a new root in front of a chain counts too", len(bq.admission_warnings([row("c0", "packages/c0/")])) == 0 and
      len([x for x in bq.chain_warnings([row("c0", "packages/c0/"), row("c1b", "packages/c1b/", depends="c0"), row("c2b", "packages/c2b/", depends="c1b"),
                                         row("c3b", "packages/c3b/", depends="c2b"), row("c4b", "packages/c4b/", depends="c3b")])]) == 1)
state("c1", status="done", pr=U(40), pr_closed_at="2026-12-10T10:00:00Z")
check("4 a done item whose PR merged no longer counts", bq.admission_warnings([row("c4", "packages/c4/", depends="c3"), row("c5", "packages/c5/", depends="c4")]) == [])
state("c1", status="done", pr=U(40)); os.remove(os.path.join(home, "state", "c1", "pr-closed-at"))
check("4 a done item whose PR is still open counts", len(bq.admission_warnings([row("c4", "packages/c4/", depends="c3"), row("c5", "packages/c5/", depends="c4")])) == 1)
bq.SETTINGS["max_chain"] = 5
check("4 max_chain is a setting", bq.admission_warnings([row("c4", "packages/c4/", depends="c3"), row("c5", "packages/c5/", depends="c4")]) == [])
bq.SETTINGS["max_chain"] = 4
# end to end: bqueue add prints the warnings and still adds the rows
src = tempfile.mkdtemp(prefix="bqfanin-add-"); open(os.path.join(src, "n.md"), "w").write("x\n")
new = [row("new-b", "packages/a/x.ts"), row("c4", "packages/c4/", depends="c3"), row("c5", "packages/c5/", depends="c4")]
for r in new: r["prompt_file"] = "n.md"
write_queue(new, os.path.join(src, "rows.tsv"))
out = io.StringIO()
_gate = bq.SETTINGS.get("plan_gate_add"); bq.SETTINGS["plan_gate_add"] = "warn"   # queue-29b: this probe tests the fan-in warnings, not the plan gate
try:
    with contextlib.redirect_stdout(out): bq.cmd_add(argparse.Namespace(tsv=os.path.join(src, "rows.tsv"), hold=False))
finally:
    if _gate is None: bq.SETTINGS.pop("plan_gate_add", None)
    else: bq.SETTINGS["plan_gate_add"] = _gate
o = out.getvalue()
check("4 add prints the fan-in overlap warning", "warn (fan-in): new-b: areas overlap open PR #12" in o)
check("4 add prints the chain warning", "warn (fan-in): dependency chain of 5 items" in o)
check("4 add still adds the rows (warn, never refuse)", "added 3 item(s) to queue" in o and {"new-b", "c4", "c5"} <= {x["id"] for x in bq.parse_tsv(bq.QUEUE_TSV)})
# a broken snapshot never stops an add
open(os.path.join(home, "state", "fan-in.json"), "w").write("{not json")
check("4 unreadable snapshot: no fan-in warning, no error", bq.admission_warnings([row("new-c", "packages/a/")]) == [])

bq.time.sleep = _sleep
print("FAIL: " + ", ".join(fails) if fails else "all fan-in probes passed"); sys.exit(1 if fails else 0)
