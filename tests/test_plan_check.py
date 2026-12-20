"""queue-29-plan-check (T3 t242 + t246, Charlie 12 Dec 2026 03:09 / 03:40): planning rules with enforcement. Run: python3 -I tests/test_plan_check.py

Lanes idled because one PR held many others (a hub) and items overlapped. Probes, in a scratch BQ_HOME with a PR fixture (no
network, no gh):
 (a) a blocker (open PR or queued item) holding more than N queued items is a violation (fan_in, transitive); --n / plan_max_fan_in;
 (b) two runnable items of one repo whose areas overlap while neither depends on the other;
 (c) a whole-directory area with no reason in settings dir_area_reasons;
 (d) t246: a depends edge the prompt or title justifies only by a shared append-only file, reported with the prompt line;
 (e) `bqueue plan-check`: table, --json, exit codes, read-only;
 (f) `bqueue add`: plan_gate_add "refuse" (default since queue-29b, T3 t250) refuses rows that create a violation unless
     --plan-override "<reason>" (logged); "warn" prints and adds; an incomplete check refuses (fail closed); with the key
     missing from settings the built-in default refuses and writes nothing;
 (f2) queue-29b: `bqueue release` runs the same gate on the rows it moves (all or nothing, files untouched on refusal,
     --plan-override accepted and logged); a capitalised code reason ("Owns", "Imports") counts, a lower-case "api" path does not;
 (g) merge-first fast lane: review/fix work on a PR that holds >= 2 queued items starts before new implementation, blocker-first
     still orders within each group;
 (h) the loop writes the plan-check counts to STATUS.md and logs one line, once an hour."""
import os, sys, tempfile, importlib.util, json, time, io, argparse, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqplan-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear(); bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}; bq.REPOS["s"] = {"trunk": "main", "slug": "o/s", "path": "/nonexistent"}
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
bq.load_per_cpu = lambda: 0.0
bq._swept[0] = time.time()
fails = []
def check(name, cond):
    if not cond: fails.append(name)
U = lambda n: f"https://github.com/o/r/pull/{n}"
def fixture(prs, states=None): json.dump({"prs": {"r": prs, "s": []}, "states": states or {}}, open(FX, "w"))
def pr(n, head, files, labels=("needs-attention",), base="main"): return {"number": n, "url": U(n), "base": base, "head": head, "files": files, "labels": list(labels)}
PR12 = pr(12, "queue/hub-2026-12-12", ["packages/a/x.ts"])
PR7 = pr(7, "queue/small-2026-12-12", ["packages/z/y.ts"])
COLS = bq.COLS
def row(id, areas, depends="-", adopt="-", kind="-", repo="r", prompt="p.md", title="t"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": prompt, "areas": areas, "depends": depends,
            "commit_subject": f"queue({id}): x", "title": title, "adopt": adopt, "kind": kind}
def write_queue(rows, path=None):
    open(path or bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in COLS) + "\n" for r in rows))
def state(id, **kv):
    for k, v in kv.items(): bq.sset(id, k.replace("_", "-"), v)
def settings(**kv):
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.update(kv)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.update(kv)
def reset_state():
    import shutil
    shutil.rmtree(os.path.join(home, "state")); os.makedirs(os.path.join(home, "state"))
def prompt(name, text): open(os.path.join(home, "prompts", name), "w").write(text)
def run(rows, **kw):
    write_queue(rows); items = bq.parse_tsv(bq.QUEUE_TSV)
    return bq.plan_check(items, bq.live_running(items), bq.plan_prs(items), **kw)
fixture([PR12, PR7])
settings(host_guard={"enabled": False})   # the shared server's real CPU pressure must not throttle the probe's starts

# ---- (a) blockers holding more than N ----
hub = [row("hub", "packages/a/"), *[row(f"a{i}", f"packages/a/f{i}.ts", depends="hub") for i in range(1, 5)]]   # held by #12: hub is done, its PR not merged
state("hub", status="done-blocked", note="x", pr=U(12), branch="queue/hub-2026-12-12")
r = run(hub)
check("a PR #12 holding 4 queued items (> 3) is a violation", [(k, ids) for k, ids, _ in r["hubs"]] == [(U(12), ["a1", "a2", "a3", "a4"])])
check("a N defaults to settings plan_max_fan_in = 3", r["n"] == 3)
check("a exactly N held is fine", run(hub[:4])["hubs"] == [])
check("a --n raises the limit", run(hub, n=4)["hubs"] == [])
settings(plan_max_fan_in=2)
check("a plan_max_fan_in is a setting", len(run(hub[:4])["hubs"]) == 1)
settings(plan_max_fan_in=3)
chain = [row("root", "packages/r/"), row("k1", "packages/k1.ts", depends="root"), row("k2", "packages/k2.ts", depends="k1"),
         row("k3", "packages/k3.ts", depends="k2"), row("k4", "packages/k4.ts", depends="root")]
reset_state(); r = run(chain)
check("a a queued item holding 4 (transitive chain) is a violation", ("item:root", ["k1", "k2", "k3", "k4"]) in [(k, ids) for k, ids, _ in r["hubs"]])
check("a an inner link holding <= N is not", not any(k == "item:k1" for k, _i, _n in r["hubs"]))

# ---- (b) runnable overlaps ----
reset_state()
rows_b = [row("b1", "packages/b/"), row("b2", "packages/b/x.ts"), row("b3", "packages/b/y.ts", depends="b1"),
          row("b4", "packages/b/z.ts", repo="s"), row("b5", "packages/b/", kind="research"), row("b6", "packages/c.ts")]
r = run(rows_b)
check("b two runnable items with overlapping areas are a pair, with the shared path", r["overlaps"] == [("b1", "b2", "packages/b/", "packages/b/x.ts")])
check("b runnable count excludes items with unmet depends and research", r["runnable"] == 4)
state("b1", status="done")   # b3's dependency met: b3 runnable, b1 not queued any more
r = run(rows_b)
check("b an item whose depends are met is runnable; file areas that do not overlap are no pair", r["runnable"] == 4 and r["overlaps"] == [])
rows_b2 = [row("e1", "docs/audit/protected-changes.md"), row("e2", "docs/audit/protected-changes.md"), row("e3", "docs/audit/protected-changes.md", depends="e1")]
reset_state(); r = run(rows_b2)
check("b the shared register file pairs two runnable items; the dependent third is not runnable", r["overlaps"] == [("e1", "e2", "docs/audit/protected-changes.md", "docs/audit/protected-changes.md")])
state("e2", status="implementing")
check("b a running item is not runnable (the scheduler serialises it)", run(rows_b2)["overlaps"] == [])

# ---- (c) directory areas ----
reset_state()
rows_c = [row("c-dir", "packages/c/,packages/c/file.ts"), row("c-ok", "packages/d/"), row("c-res", "packages/e/", kind="research"), row("c-empty", "packages/f/")]
settings(dir_area_reasons={"c-o*": {"packages/d/": "new package, every file is generated"}, "c-empty": {"packages/f/": "  "}})
r = run(rows_c)
check("c a directory area without a reason is listed", ("c-dir", "packages/c/") in r["dirs"])
check("c a file area is not", not any(a == "packages/c/file.ts" for _i, a in r["dirs"]))
check("c a reason matched by item glob clears it", not any(i == "c-ok" for i, _a in r["dirs"]))
check("c a blank reason does not count", ("c-empty", "packages/f/") in r["dirs"])
check("c research areas are not checked", not any(i == "c-res" for i, _a in r["dirs"]))
check("c the reason may name the path without the slash", bq.dir_area_reason("c-ok", "packages/d/") and
      (settings(dir_area_reasons={"c-ok": {"packages/d": "why"}}) or bq.dir_area_reason("c-ok", "packages/d/") == "why"))
settings(dir_area_reasons={})

# ---- (d) depends edges with no code reason (t246) ----
reset_state()
prompt("d1.md", "# d1\n\nDepends on: `dep-a` (only because both append to `docs/audit/protected-changes.md`).\n")
prompt("d2.md", "# d2\n\nDepends on: `dep-a` (which owns `packages/x/src/` until it merges; protected follow-ups append to protected-changes.md one at a time)\n")
prompt("d3.md", "# d3\n\nDepends on: `dep-a`, `gone-1` (protected follow-ups append to `docs/audit/protected-changes.md` one at a time)\n")
prompt("d4.md", "# d4\n\nDepends on: `dep-b` and `dep-a`.\nThe second dependency exists only because both edit HOWTO.md.\n")
prompt("d5.md", "# d5\n\nDepends on: `dep-a` (needs its new parser).\n\nThe one-at-a-time order of the protected follow-ups is relaxed; the depends on the previous item is removed. Until then the shared file serialises it.\n")
rows_d = [row("dep-a", "packages/da.ts"), row("dep-b", "packages/db.ts"), row("gone-1", "packages/g.ts"),
          row("d1", "packages/d1.ts", depends="dep-a", prompt="d1.md"), row("d2", "packages/d2.ts", depends="dep-a", prompt="d2.md"),
          row("d3", "packages/d3.ts", depends="dep-a", prompt="d3.md"), row("d4", "packages/d4.ts", depends="dep-b,dep-a", prompt="d4.md"),
          row("d5", "packages/d5.ts", depends="dep-a", prompt="d5.md"),
          row("d6", "packages/d6.ts", depends="dep-b", title="after dep-b only because of the shared ledger")]
r = run(rows_d)
ch = {(i, d): (w, ln, line) for i, d, w, ln, line in r["chains"]}
check("d a depends justified only by protected-changes.md is flagged with the prompt line",
      ch.get(("d1", "dep-a")) == ("prompts/d1.md", 3, "Depends on: `dep-a` (only because both append to `docs/audit/protected-changes.md`)."))
check("d a code reason (owns) is not flagged", ("d2", "dep-a") not in ch)
check("d a removed dependency's shared-file reason does not spill onto the one before it", ("d3", "dep-a") not in ch)
check("d 'the second dependency exists only because' on the next line names the last dependency", ch.get(("d4", "dep-a"), (0, 0))[1] == 4 and ("d4", "dep-b") not in ch)
check("d an ordering note that names no dependency is not flagged", ("d5", "dep-a") not in ch)
check("d the title counts too", ch.get(("d6", "dep-b"), ("",))[0] == "title")
check("d exactly those three edges", len(r["chains"]) == 3)
state("dep-a", status="done")
check("d a met dependency no longer counts", not any(d == "dep-a" for _i, d, *_ in run(rows_d)["chains"]))

# ---- (e) bqueue plan-check: table, json, exit codes, read-only ----
reset_state(); state("hub", status="done-blocked", note="x", pr=U(12), branch="queue/hub-2026-12-12")
write_queue(hub + [row("x1", "packages/x/"), row("x2", "packages/x/q.ts")])
before = sorted(os.walk(os.path.join(home, "state")))
def cli(**kw):
    out = io.StringIO(); code = 0
    with contextlib.redirect_stdout(out):
        try: bq.cmd_plan_check(argparse.Namespace(**{"n": None, "json": False, "offline": False, **kw}))
        except SystemExit as e: code = e.code
    return code, out.getvalue()
code, o = cli()
check("e exits non-zero with violations", code == 1)
check("e table: blocker, count, held ids", f"r#12\t4\ta1, a2, a3, a4" in o)
check("e table: overlapping pair with the shared path", "x1\tx2\tpackages/x/ / packages/x/q.ts" in o)
check("e table: directory areas without a reason", "x1\tpackages/x/" in o)
check("e table: summary counts", "summary: 1 blocker(s) holding more than 3, 1 runnable overlap pair(s), 1 directory area(s) without a reason, 0 depends edge(s) with no code reason; 3 violation(s)" in o)
code, o = cli(json=True)
j = json.loads(o)
check("e --json", code == 1 and j["violations"] == 3 and j["hubs"][0]["count"] == 4 and j["hubs"][0]["label"] == "r#12" and j["overlaps"][0]["a"] == "x1")
check("e read-only: nothing written under state/, no runner.log", sorted(os.walk(os.path.join(home, "state"))) == before and not os.path.exists(os.path.join(home, "logs", "runner.log")))
write_queue([row("y1", "packages/y.ts")]); code, o = cli()
check("e a clean plan exits 0", code == 0 and "0 violation(s)" in o)
code, o = cli(offline=True)
check("e --offline: PR lists unknown, the check says so and exits 2 when it found nothing", code == 2 and "open-PR list unknown for r" in o)
bq._gh_budget["left"] = None

# ---- (f) bqueue add: refusal and override ----
reset_state(); state("hub", status="done-blocked", note="x", pr=U(12), branch="queue/hub-2026-12-12")
write_queue(hub[:4])   # #12 holds a1..a3: at the limit, no violation yet
src = tempfile.mkdtemp(prefix="bqplan-add-"); open(os.path.join(src, "n.md"), "w").write("x\n")
def add_rows(rows, **kw):
    for x in rows: x["prompt_file"] = "n.md"
    write_queue(rows, os.path.join(src, "rows.tsv"))
    out = io.StringIO(); code = 0
    with contextlib.redirect_stdout(out):
        try: bq.cmd_add(argparse.Namespace(tsv=os.path.join(src, "rows.tsv"), hold=False, **kw))
        except SystemExit as e: code = e.code
    return code, out.getvalue()
ids = lambda: [x["id"] for x in bq.parse_tsv(bq.QUEUE_TSV)]
settings(plan_gate_add="refuse")
code, o = add_rows([row("a9", "packages/a/n.ts", depends="hub")], plan_override=None)
check("f refuse: a row that makes #12 hold 4 is refused, nothing added", code == 2 and "a9" not in ids() and "Nothing added" in o)
check("f refuse: the violation is printed", "plan-check: r#12\t4\ta1, a2, a3, a9" in o)
code, o = add_rows([row("dirrow", "packages/new/")], plan_override=None)
check("f refuse: a directory area without a reason is refused", code == 2 and "dirrow\tpackages/new/" in o and "dirrow" not in ids())
code, o = add_rows([row("ov1", "packages/a/x.ts")], plan_override="   ")
check("f refuse: a blank override does not count", code == 2 and "ov1" not in ids())
code, o = add_rows([row("free1", "packages/free.ts")], plan_override=None)
check("f refuse: a row with no violation is added, nothing printed by the gate", code == 0 and "free1" in ids() and "plan-check" not in o)
code, o = add_rows([row("a9", "packages/a/n.ts", depends="hub")], plan_override="hotfix for #12, T3 t242 exception")
check("f override: the row is added", code == 0 and "a9" in ids() and "override accepted" in o)
lg = open(os.path.join(home, "logs", "runner.log")).read()
check("f override: the reason goes to logs/runner.log with the rows and the violations",
      "plan-check override on add of a9 by " in lg and ": hotfix for #12, T3 t242 exception (violations: 1 blocker(s) holding more than 3" in lg)
code, o = add_rows([row("pp1", "packages/pp.ts"), row("pp2", "packages/pp.ts")], plan_override=None)
check("f refuse: two incoming runnable rows that overlap each other", code == 2 and "pp1\tpp2\tpackages/pp.ts" in o)
code, o = add_rows([row("old-pair", "packages/free.ts", repo="s")], plan_override=None)
check("f refuse: an overlap in another repo is no pair", code == 0)
_op = bq.open_prs; bq.open_prs = lambda repo: None
code, o = add_rows([row("unk1", "packages/unk.ts")], plan_override=None)
check("f refuse: an unknown PR list refuses (fail closed)", code == 2 and "incomplete: open-PR list unknown for r" in o and "unk1" not in ids())
bq.open_prs = _op
settings(plan_gate_add="warn")
code, o = add_rows([row("dirrow2", "packages/new2/")], plan_override=None)
check("f warn (default): the violation is printed as a warning and the row is added", code == 0 and "warn (plan-check): dirrow2\tpackages/new2/" in o and "dirrow2" in ids())
check("f the default is refuse (queue-29b, T3 t250)", bq.DEFAULT_SETTINGS["plan_gate_add"] == "refuse")

# ---- (f2) queue-29b: the built-in default refuses; release is gated; case-insensitive code reasons ----
def drop_gate_setting():   # test the code default, not a value the probe set
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.pop("plan_gate_add", None)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.pop("plan_gate_add", None)
def snap():
    return tuple(open(f).read() if os.path.exists(f) else None for f in (bq.QUEUE_TSV, bq.HELD_TSV))
reset_state(); state("hub", status="done-blocked", note="x", pr=U(12), branch="queue/hub-2026-12-12")
write_queue(hub[:4])
drop_gate_setting()
before = snap()
code, o = add_rows([row("dflt1", "packages/dflt/")], plan_override=None)
check("f2 default: a violating add is refused (exit 2) with no plan_gate_add in settings", code == 2 and "refused by the planning gate" in o and "Nothing added" in o)
check("f2 default: queue.tsv and the held file are unchanged", snap() == before)
def held_add(rows, **kw):
    for x in rows: x["prompt_file"] = "n.md"
    write_queue(rows, os.path.join(src, "rows.tsv"))
    out = io.StringIO(); code = 0
    with contextlib.redirect_stdout(out):
        try: bq.cmd_add(argparse.Namespace(tsv=os.path.join(src, "rows.tsv"), hold=True, **kw))
        except SystemExit as e: code = e.code
    return code, out.getvalue()
before = snap()
code, o = held_add([row("dflt2", "packages/dflt2/")], plan_override=None)
check("f2 default: a violating add --hold is refused too, nothing written", code == 2 and snap() == before)
# release: put rows into the held file directly (as a T3 hand edit would), then release them
open(os.path.join(home, "prompts", "n.md"), "w").write("x\n")
write_queue([row("h-bad", "packages/a/h.ts", depends="hub", prompt="n.md"), row("h-ok", "packages/hok.ts", prompt="n.md"),
             row("h-dir", "packages/hdir/", prompt="n.md")], bq.HELD_TSV)
def release(**kw):
    ns = dict(ids=[], all=False, group=None, plan_override=None); ns.update(kw)
    out = io.StringIO(); code = 0
    with contextlib.redirect_stdout(out):
        try: bq.cmd_release(argparse.Namespace(**ns))
        except SystemExit as e: code = e.code
    return code, out.getvalue()
heldids = lambda: [x["id"] for x in bq.parse_tsv(bq.HELD_TSV)]
before = snap()
code, o = release(ids=["h-bad"])
check("f2 release: a row that makes #12 hold 4 is refused (exit 2)", code == 2 and "plan-check: r#12\t4\ta1, a2, a3, h-bad" in o and "Nothing released" in o)
check("f2 release: refused leaves queue.tsv and the held file byte-identical", snap() == before)
check("f2 release: no .bak copy is made on refusal", not [f for f in os.listdir(home) if f.startswith(os.path.basename(bq.HELD_TSV) + ".bak-")])
code, o = release(all=True)
check("f2 release --all: one violating row refuses the whole batch (all or nothing)", code == 2 and snap() == before and "h-ok" not in ids())
code, o = release(ids=["h-ok"])
check("f2 release: a clean row is released, counted once (no self-overlap with its held copy)", code == 0 and "h-ok" in ids() and "h-ok" not in heldids() and "plan-check" not in o)
code, o = release(ids=["h-bad"], plan_override="   ")
check("f2 release: a blank override does not count", code == 2 and "h-bad" in heldids())
code, o = release(ids=["h-bad"], plan_override="T3 t250 release exception")
check("f2 release override: the row is released", code == 0 and "h-bad" in ids() and "h-bad" not in heldids() and "override accepted" in o)
lg = open(os.path.join(home, "logs", "runner.log")).read()
check("f2 release override: logged with the verb, rows and violations", "plan-check override on release of h-bad by " in lg and ": T3 t250 release exception (violations: 1 blocker(s)" in lg)
settings(plan_gate_add="warn")
code, o = release(ids=["h-dir"])
check("f2 release warn: the violation is printed and the row released", code == 0 and "warn (plan-check): h-dir\tpackages/hdir/" in o and "h-dir" in ids())
drop_gate_setting()
# case-insensitive code reasons (round-0 low): capitals count; a lower-case "api" path word does not
prompt("ci1.md", "# ci1\n\nDepends on: `dep-a` (Owns `packages/x/`; only because both append to protected-changes.md otherwise).\n")
prompt("ci2.md", "# ci2\n\nDepends on: `dep-a` (Imports its parser; protected follow-ups append to protected-changes.md one at a time).\n")
prompt("ci3.md", "# ci3\n\nDepends on: `dep-a` (only because both append to the shared file docs/api-changelog.md).\n")
prompt("ci4.md", "# ci4\n\nDepends on: `dep-a` (uses its API; only because both append to protected-changes.md otherwise).\n")
reset_state()
rows_ci = [row("dep-a", "packages/da.ts"), row("ci1", "packages/ci1.ts", depends="dep-a", prompt="ci1.md"),
           row("ci2", "packages/ci2.ts", depends="dep-a", prompt="ci2.md"), row("ci3", "packages/ci3.ts", depends="dep-a", prompt="ci3.md"),
           row("ci4", "packages/ci4.ts", depends="dep-a", prompt="ci4.md")]
flagged = {i for i, d, *_ in run(rows_ci)["chains"]}
check("f2 a capitalised 'Owns' is a code reason", "ci1" not in flagged)
check("f2 a capitalised 'Imports' is a code reason", "ci2" not in flagged)
check("f2 a lower-case 'api' in a path is not a code reason (shared-file-only edge still flagged)", "ci3" in flagged)
check("f2 upper-case API is still a code reason", "ci4" not in flagged)
settings(plan_gate_add="warn")

# ---- (g) merge-first fast lane through the real loop ----
started = []
bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
workers, running = {}, {}
def loop():
    for t in list(workers.values()): t.join()
    bq._loop_once(workers, running)
fixture([dict(PR7, files=["packages/z/a.ts", "packages/z/b.ts"]), pr(8, "queue/one-2026-12-12", ["packages/o/g.ts"])])
G = [row("plain1", "packages/p1.ts"), row("root", "packages/root.ts"), row("k1", "packages/k1.ts", depends="root"),
     row("k2", "packages/k2.ts", depends="root"), row("k3", "packages/k3.ts", depends="root"),
     row("z1", "packages/z/a.ts"), row("z2", "packages/z/b.ts"), row("o1", "packages/o/g.ts"),
     row("one-fix1", "packages/o/", adopt="/w|queue/one-2026-12-12"), row("small-fix1", "packages/z/", adopt="/w|queue/small-2026-12-12")]
write_queue(G); reset_state(); _ = bq._PLAN.update(at=0.0, line="")
state("small", status="done-blocked", note="x", pr=U(7), branch="queue/small-2026-12-12")
state("one", status="done-blocked", note="x", pr=U(8), branch="queue/one-2026-12-12")
settings(claude_slots=1, overlap_ignore_by_item={"small-fix*": ["r#7"], "one-fix*": ["r#8"]})
items = bq.parse_tsv(bq.QUEUE_TSV); prs = {"r": bq.open_prs("r")}
fan = bq.fan_in(items, {}, prs); ctx = bq.fan_ctx(items, prs)
check("g setup: root holds 3 (blocker-first 3), #7 holds 2, #8 holds 1", len(fan["item:root"]) == 3 and fan[U(7)] == ["z1", "z2"] and fan[U(8)] == ["o1"])
check("g merge_first: a PR continuation on a PR holding 2", bq.merge_first(items[-1], fan, ctx) == (2, U(7)))
check("g merge_first: a PR holding 1 is not the fast lane", bq.merge_first(items[-2], fan, ctx) == (0, None))
check("g merge_first: an item root is not PR work", bq.merge_first(items[1], fan, ctx) == (0, None))
loop()
check("g the fix work on #7 (holds 2) starts before the chain root (blocker-first 3) and new implementation", started == ["small-fix1"])
lg = open(os.path.join(home, "logs", "runner.log")).read()
check("g the start is logged as merge-first", "small-fix1: claimed and started (claude pool); blocker-first: clears r#7, which holds 2 queued item(s); merge-first: works on r#7, which holds 2 queued item(s)" in lg)
loop()
check("g then blocker-first as before: the chain root", started == ["small-fix1", "root"])
loop()
check("g then the continuation of a PR holding 1 (blocker-first 1), then file order", started == ["small-fix1", "root", "one-fix1"])
settings(merge_first_min=3)
check("g merge_first_min is a setting", bq.merge_first(items[-1], fan, ctx) == (0, None))
settings(merge_first_min=2)
# a merge-first item held by an overlap does not start; the lane goes to the next ready item (no rule is loosened)
workers.clear(); running.clear(); started.clear(); reset_state(); _ = bq._PLAN.update(at=0.0, line="")
state("small", status="done-blocked", note="x", pr=U(7), branch="queue/small-2026-12-12")
state("one", status="done-blocked", note="x", pr=U(8), branch="queue/one-2026-12-12")
class Alive:
    def is_alive(self): return True
    def join(self): pass
workers["busy"] = Alive(); running["busy"] = row("busy", "packages/z/b.ts"); settings(claude_slots=2)
loop()
check("g a held fast-lane item does not start (overlap with a running item still holds)", "small-fix1" not in started and
      "areas overlap running item busy" in (bq.sget("small-fix1", "waiting") or ""))
check("g the lane goes to the next item in order", started == ["root"])
workers.clear(); running.clear(); settings(claude_slots=1)

# ---- (h) hourly plan-check line in STATUS.md and the log ----
st = open(os.path.join(home, "STATUS.md")).read()
check("h STATUS.md has the plan-check counts line", any(l.startswith("- Plan check (") and "hourly, N=3" in l and "Details: `bqueue plan-check`" in l for l in st.splitlines()))
n_log = lambda: open(os.path.join(home, "logs", "runner.log")).read().count("plan-check: ")
n0 = n_log(); loop()
check("h not logged again within the hour", n_log() == n0)
check("h STATUS.md keeps the line between runs", "- Plan check (" in open(os.path.join(home, "STATUS.md")).read())
bq._PLAN["at"] -= 3601; loop()
check("h logged again after an hour", n_log() == n0 + 1)
check("h the line has counts only (no item ids)", not any(x["id"] in bq._PLAN["line"] for x in G))

bq.time.sleep = _sleep
print("FAIL: " + ", ".join(fails) if fails else "all plan-check probes passed"); sys.exit(1 if fails else 0)
