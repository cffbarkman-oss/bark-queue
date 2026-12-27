"""cw-poll-state-cache: state files are read once inside a listing or ordering pass, and always fresh around a decision.
Run: python3 -I tests/test_poll_state_cache.py (scratch BQ_HOME, fake gh, no network)

 1  no scope: every sget reads the file, so another process's write is seen at once
 2  a scope: one read per key, own sset/sdel seen, defaults per call, nested and failed scopes
 3  other threads: never served from, nor written into, this thread's cache
 4  areas file, QUEUE.md and STATUS.md: the same bytes as with every read fresh, with far fewer reads; the next call sees new state
 5  the real loop: no scope is open where a row starts, is labelled, rebound or merged; the loop leaves none behind
 6  render_status records no PR as final, and a fresh open list overrides an earlier final record
 7  an unreadable state file is not cached"""
import os, json, time, shutil, tempfile, threading, builtins, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqreads-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
FX = os.path.join(home, "fixture.json"); json.dump({"prs": {"r": []}}, open(FX, "w"))
json.dump({"secret_scan": False, "host_guard": {"enabled": False}, "max_load_per_cpu": 999, "claude_max_load_per_cpu": 999, "claude_slots": 1, "label_resync_seconds": 0}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="", BQ_STUB_SECONDS="0", BQ_FIXTURE_PRS=FX)
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings(); bq.log = lambda m: None
import bqlib.state as bstate
fails = []
def check(name, cond):
    if not cond: fails.append(name)
READS = []
_state_read = bstate._state_read
def counted(id, key): READS.append((id, key)); return _state_read(id, key)
bstate._state_read = counted
def outside(id, key, val):
    """A write by another process (bqueue on the command line, T3 by hand): past sset."""
    p = os.path.join(home, "state", id); os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, key), "w") as f: f.write(val + "\n")
in_scope = lambda: getattr(bstate._reads, "cache", None) is not None

# ---- (1) no scope ----
outside("a", "k", "1"); check("1 the first value", bq.sget("a", "k") == "1")
outside("a", "k", "2"); check("1 a foreign write is seen at once", bq.sget("a", "k") == "2")
check("1 a missing key gives the default", bq.sget("a", "none") is None and bq.sget("a", "none", "d") == "d")
check("1 an empty file is an empty string, not the default", (outside("a", "empty", ""), bq.sget("a", "empty", "d"))[1] == "")

# ---- (2) one scope ----
READS.clear()
with bq.state_reads_cached():
    check("2 value and repeat", [bq.sget("a", "k") for _ in range(3)] == ["2"] * 3)
    check("2 read once", READS == [("a", "k")])
    check("2 a missing key is read once, its default is the caller's", (bq.sget("a", "no"), bq.sget("a", "no", "x"), bq.sget("a", "no", "y")) == (None, "x", "y") and READS.count(("a", "no")) == 1)
    bq.sset("a", "k", "3"); check("2 own sset is seen", bq.sget("a", "k") == "3")
    bq.sset("a", "no", "now"); check("2 own sset of a key that was missing is seen", bq.sget("a", "no") == "now")
    bq.sdel("a", "k"); check("2 own sdel is seen", bq.sget("a", "k") is None)
    bq.sset("a", "note", "n1"); check("2 status() and sget share the scope", bq.status("a") is None and bq.sget("a", "note") == "n1")
    outside("a", "note", "foreign")
    with bq.state_reads_cached():
        check("2 an inner scope starts empty", bq.sget("a", "note") == "foreign")
        outside("a", "note", "foreign2")
    check("2 after an inner scope the outer one starts empty again", bq.sget("a", "note") == "foreign2" and in_scope())
check("2 the scope ends", not in_scope())
outside("a", "note", "later"); check("2 after the scope every read is fresh", bq.sget("a", "note") == "later")
try:
    with bq.state_reads_cached(): bq.sget("a", "note"); raise RuntimeError("x")
except RuntimeError: pass
check("2 an exception ends the scope too", not in_scope())

# ---- (3) threads ----
def in_thread(fn):
    out = []; t = threading.Thread(target=lambda: out.append(fn())); t.start(); t.join(); return out[0]
outside("b", "status", "implementing")
with bq.state_reads_cached():
    check("3 this thread holds the value", bq.status("b") == "implementing")
    in_thread(lambda: bq.sset("b", "status", "done"))
    check("3 another thread reads the file, not this cache", in_thread(lambda: bq.status("b")) == "done" and in_thread(lambda: not in_scope()))
check("3 the next read here is the worker's value", bq.status("b") == "done")

# ---- (4) the three output files ----
def row(id, **kw):
    return dict({"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": f"src/{id}/", "depends": "-",
                 "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": "-"}, **kw)
def write_queue(rows): open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
U = lambda n: f"https://github.com/o/r/pull/{n}"
rows = [row(f"i{n}") for n in range(12)] + [row("q1"), row("q2", depends="i3")]
write_queue(rows); open(bq.HELD_TSV, "w").write(bq.HEADER)
for n in range(12):
    bq.sset(f"i{n}", "pr", U(n)); bq.sset(f"i{n}", "claimed", "queue-runner")
    bq.sset(f"i{n}", "status", ("done", "done-blocked", "failed", "implementing")[n % 4])
    bq.sset(f"i{n}", "note", "needs Charlie's decision on 1 item(s)" if n % 4 == 1 else "n | m")
bq.sset("i5", "owner-approved", "owner 2026-12-08 yes"); bq.sset("i9", "cleared", "T3")
bq.sset("q1", "waiting", "ready: waiting for a free lane")
_now = bq.now_s; bq.now_s = lambda: "NOW"
for m in ("tsv", "status", "github", "scheduler", "models", "agents"): setattr(__import__(f"bqlib.{m}", fromlist=["x"]), "now_s", bq.now_s)
FILES = {"areas": bq.P("state", "commit-scope-areas.tsv"), "queue": os.environ["BQ_QUEUE_MD"], "status": bq.P("STATUS.md")}
def outputs(uncached):
    import bqlib.tsv as T, bqlib.status as S, contextlib
    items = bq.parse_tsv(bq.QUEUE_TSV); READS.clear()
    keep = T.write_areas_file, T.sync_md, S.render_status
    a, s, r = [f.__wrapped__ for f in keep] if uncached else keep
    T.write_areas_file = a
    try: s(); r(items, None, {}, (0, 25, 0, 25), None, None, prs_by_repo={"r": []})
    finally: T.write_areas_file = keep[0]
    drop = ("- Updated", "- Host", "- Last start")
    return {k: "\n".join(l for l in open(p).read().splitlines() if not l.startswith(drop)) for k, p in FILES.items()}, len(READS)
fresh, n_fresh = outputs(True); cached, n_cached = outputs(False)
for k in FILES: check(f"4 {k}: the same text", fresh[k] == cached[k] and len(cached[k]) > 100)
check(f"4 at least a third fewer reads ({n_fresh} -> {n_cached})", n_cached * 3 <= n_fresh * 2)
check("4 nothing left open", not in_scope())
outside("i0", "status", "failed")   # T3 by hand, between two passes
bq.sync_md(); bq.render_status(bq.parse_tsv(bq.QUEUE_TSV), None, {}, (0, 25, 0, 25), None, None, prs_by_repo={"r": []})
check("4 the next pass shows a foreign write", "| i0 | failed |" in open(FILES["queue"]).read() and "| i0 | failed |" in open(FILES["status"]).read())

# ---- (5) the real loop ----
import bqlib.status as S
seen = {}
def spy(name, ret=None, call=None):
    def f(*a, **k): seen.setdefault(name, []).append(in_scope()); return call(*a, **k) if call else ret
    return f
KEEP = {n: getattr(S, n) for n in ("item_reason", "setstatus", "run_item", "resync_labels", "am_rebind_tick", "am_tick", "sync_merge_label", "brake_counts", "global_reason", "fan_in", "adopt_own_pr")}
for n, f in KEEP.items(): setattr(S, n, spy(n, call=f) if n in ("item_reason", "setstatus", "brake_counts", "global_reason", "fan_in", "resync_labels") else spy(n))
_sleep = S.time.sleep; S.time.sleep = lambda s: None
write_queue(rows); workers = {}
try: S._loop_once(workers, {})
except Exception as e: check(f"5 the loop runs ({type(e).__name__}: {str(e)[:100]})", False)
finally:
    S.time.sleep = _sleep
    for t in workers.values(): t.join()
    for n, f in KEEP.items(): setattr(S, n, f)
for n in ("item_reason", "setstatus", "run_item", "resync_labels", "am_rebind_tick", "am_tick", "brake_counts", "global_reason"):
    check(f"5 {n} runs outside any scope", seen.get(n) and not any(seen[n]))
check("5 the ordering pass runs inside one", seen.get("fan_in") == [True])
check("5 no scope is left after the pass", not in_scope())

# ---- (6) a listing pass cannot suppress the label resync ----
write_queue([row("z1")]); items = bq.parse_tsv(bq.QUEUE_TSV)
bq.sset("z1", "pr", U(99)); bq.sset("z1", "claimed", "queue-runner"); bq.sset("z1", "status", "done"); bq.sset("z1", "note", "ok")
S._final_prs.clear()
_bs = S.blocker_summary
def racing(its):
    r = _bs(its)
    outside("z1", "status", "done-blocked"); outside("z1", "note", "needs Charlie's decision on 1 item(s)")
    return r
S.blocker_summary = racing
try: S.render_status(items, None, {}, (0, 25, 0, 25), None, None, prs_by_repo={"r": []})
finally: S.blocker_summary = _bs
check("6 render_status records no final PR", U(99) not in S._final_prs)
json.dump({"prs": {"r": [{"url": U(99), "number": 99, "state": "OPEN"}]}}, open(FX, "w"))
synced = []
_sml = S.sync_merge_label; S.sync_merge_label = lambda i: synced.append(i)
try:
    check("6 the next resync syncs it", S.resync_labels(items, {"r": []}) == ["z1"] and synced == ["z1"])
    S._final_prs.add(U(99))
    check("6 a fresh open list overrides an earlier final record", S.resync_labels(items, {"r": []}) == ["z1"])
    json.dump({"prs": {"r": []}}, open(FX, "w")); S._final_prs.add(U(99))
    check("6 a closed PR stays final", S.resync_labels(items, {"r": []}) == [] and U(99) in S._final_prs)
finally: S.sync_merge_label = _sml

# ---- (7) an unreadable file is not cached ----
os.makedirs(os.path.join(home, "state", "z1", "bad"))
with bq.state_reads_cached():
    check("7 an unreadable file reads as missing", bq.sget("z1", "bad") is None)
    os.rmdir(os.path.join(home, "state", "z1", "bad")); outside("z1", "bad", "v")
    check("7 the next read tries again", bq.sget("z1", "bad") == "v")

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL"); [print(" -", f) for f in fails]; raise SystemExit(1)
print("all probes pass")
