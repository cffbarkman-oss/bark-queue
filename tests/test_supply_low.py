"""queue-54-supply-low-alert (T3, 16 Dec 2026 13:40, under Charlie's delegation): the runner says when the queue is about to run
dry (run it with: python3 -I tests/test_supply_low.py).

Twice on 16 Dec the lanes idled: every remaining row was blocked, and nobody noticed for hours. Probes, in a scratch BQ_HOME
with a PR fixture (offline: no gh, no network, no sleep; the tick takes its clock as an argument):
 (1) the count per pool: runnable rows (lane wait, host throttle) against free-or-soon lanes (cap - in use + last stage);
 (2) the configured hysteresis: nothing before supply_low.minutes of low supply, then SUPPLY-LOW and one P1 line; a dip that
     recovers in between starts the clock again;
 (3) removal: the file goes, with one log line, once each alerted pool has as many runnable rows as free-or-soon lanes;
 (4) reason ranking: the top 5 blocking reasons by row count, grouped without their trailing (...) detail;
 (5) scheduling decisions are identical with the feature on and off, through the real loop (starts, order, reasons, calls);
 (6) fail closed: held pools, a gh error, a lost or broken state file, bad settings, a failed write, a hand-deleted file;
     an unused pool never alerts, one that empties does;
 (7) STATUS.md and `bqueue status` show the line while the file is there, and nothing once it is gone."""
import os, sys, tempfile, importlib.util, json, time, copy, subprocess, shutil, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqsupply-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX)
os.environ.pop("BQ_POLL", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear(); bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}
MODELS = {"opus": {"runner": "claude", "model": "opus"}, "haiku": {"runner": "claude", "model": "claude-haiku-5-5", "pool": "haiku"},
          "go": {"runner": "opencode", "model": "opencode-go/qwen4-max", "tier": "standard"}}
bq.resolve_model = lambda m: dict(MODELS[m], key=m) if m in MODELS else None
bq.opencode_ready = lambda: True               # the probe's OpenCode rows may start
bq.load_per_cpu = lambda: 0.0                  # the shared server's load must not hold the probe's starts
bq.host_hold_reason = lambda pool, now=None: None   # nor the host guard v2
bq._swept[0] = time.time()                     # no tmp sweep from a probe
LOG = []; bq.log = LOG.append
fails = []
def check(name, cond):
    if not cond: fails.append(name)
U = lambda n: f"https://github.com/o/r/pull/{n}"
json.dump({"prs": {"r": [{"number": 12, "url": U(12), "base": "main", "head": "queue/x-2026-12-16", "files": ["packages/a/x.ts"],
                          "labels": ["needs-owner-decision"]}]}, "states": {}}, open(FX, "w"))
def row(id, model="opus", areas=None, depends="-", kind="-"):
    return {"id": id, "repo": "r", "base": "@trunk", "model": model, "prompt_file": "p.md", "areas": areas or f"packages/{id}/",
            "depends": depends, "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": kind}
def put(id, **kv):
    for k, v in kv.items(): bq.sset(id, k.replace("_", "-"), v)
def settings(**kv):
    """Write settings.json (the loop reads it again on every pass) and apply it now (the direct ticks)."""
    cur = json.load(open(os.path.join(home, "settings.json"))); cur.update(kv)
    json.dump(cur, open(os.path.join(home, "settings.json"), "w")); bq.SETTINGS.update(kv)
def reset():
    shutil.rmtree(bq.P("state")); os.makedirs(bq.P("state"))
    for f in (bq.SUPPLY_LOW_FILE, bq.MAIN_RED_FILE, bq.P("STATUS.md")):
        if os.path.exists(f): os.remove(f)
    LOG.clear()
class Alive:
    def is_alive(self): return True
    def join(self): pass
def tick(now, pending, workers=None, running=None, reason=None, host=(), load=None):
    return bq.supply_low_tick(pending, workers or {}, running or {}, reason, host, load, now=now)
def rec():
    """The per-pool records; a pool missing from the file reads as {}, so a check fails instead of crashing."""
    try: pools = json.load(open(bq.P("state", "supply-low.json")))["pools"]
    except (OSError, ValueError, KeyError): pools = {}
    return {p: pools.get(p) or {} for p in ("claude", "opencode", "haiku")}
def present(): return os.path.exists(bq.SUPPLY_LOW_FILE)
def text(): return open(bq.SUPPLY_LOW_FILE).read() if present() else ""
def p1(): return sum(1 for m in LOG if m.startswith("P1: SUPPLY-LOW "))
def T(t): return datetime.datetime.fromtimestamp(t).astimezone().strftime("%Y-%m-%d %H:%M %Z")
LANE = "ready: waiting for a free claude lane (6 in use)"
HOST = "host busy (probe): starts throttled to one every few minutes"
t0 = 1_800_000_000.0
BASE = {"claude_slots": 6, "opencode_slots": 4, "haiku_slots": 3, "max_fix_rounds": 2, "supply_low": {"enabled": True, "minutes": 20}}

def claude_fixture(**extra):
    """Five queued claude rows and six running items, cap 6: 2 runnable, lanes 6 - (6 in use - 3 in their last stage) = 3."""
    reset(); settings(**dict(BASE, **extra))
    q = [row("a1"), row("a2"), row("a3"), row("a4"), row("a5"), row("s1")]
    put("a1", waiting=LANE); put("a2", waiting="areas overlap open PR #12 (packages/a/x.ts)")
    put("a3", waiting="areas overlap open PR #12 (packages/a/y.ts)"); put("a4", waiting="depends on c1 (not done)"); put("a5", waiting=HOST)
    run = {i: row(i, kind="research" if i == "w4" else "-") for i in ("w1", "w2", "w3", "w4", "w5", "s1")}
    for i, st in (("w1", "implementing"), ("w2", "re-review-2"), ("w3", "re-review-1"), ("w4", "researching"), ("w5", "done"), ("s1", "claimed")):
        put(i, status=st)   # s1 was started by this very pass: it holds a lane now and is no longer supply
    return q, {i: Alive() for i in run}, run
def tickc(now, q, w, run, **k): return tick(now, q, w, run, host=("a5",), **k)
WANT_SEG = "claude 2 runnable of 5 queued < 3 free-or-soon lanes (cap 6, 6 in use, 3 of them in their last stage)"
WANT_TAIL = "Top blocking reasons: areas overlap open PR #12 (2 rows) | depends on c1 (1 row)"

# ---- (1) the count ----
q, w, run = claude_fixture()
before = (copy.deepcopy(q), sorted(w), copy.deepcopy(run))
CALLS = []
def fake_sh(cmd, *a, **k):
    CALLS.append(" ".join(map(str, cmd))); return subprocess.CompletedProcess(cmd, 1, "", "offline probe: no gh or git")
_sh = bq.sh; bq.sh = fake_sh
got = tickc(t0, q, w, run)
bq.sh = _sh
c = rec()["claude"]
check("1 below 20 minutes: no line, no file", got is None and not present())
check("1 runnable: the lane wait and the host-throttled row, of 5 queued (the row the pass started is not supply)",
      (c.get("runnable"), c.get("queued")) == (2, 5))
check("1 lanes: cap 6 - (6 in use - 3 in their last stage) = 3", (c.get("cap"), c.get("used"), c.get("soon"), c.get("lanes")) == (6, 6, 3, 3))
check("1 blocked rows by grouped reason", c.get("reasons") == {"areas overlap open PR #12": 2, "depends on c1": 1})
check("1 the low clock starts at the first low pass", c.get("since") == t0 and c.get("alerted") is False and c.get("active") is True)
check("1 pools the queue does not feed are left out", rec()["opencode"] == {} and rec()["haiku"] == {})
check("1 the tick changes none of its inputs", (q, sorted(w), run) == before)
check("1 the tick makes no gh or git call", CALLS == [])
check("1 nothing is logged before an alert", LOG == [])
# the last stage: the lane frees when the current stage ends
for st, kind, rounds, want in (("re-review-2", "-", 2, True), ("re-review-2 (fable)", "-", 2, True), ("re-review-1", "-", 2, False),
                               ("re-review-1", "-", 1, True), ("reviewing", "-", 2, False), ("reviewing", "-", 0, True),
                               ("reviewing (opus)", "-", 0, True), ("fix-2", "-", 2, False), ("implementing", "-", 0, False),
                               ("preparing", "-", 2, False), ("claimed", "-", 2, False), ("rate-limited", "-", 2, False),
                               ("odd-new-status", "-", 2, False), ("re-review-x", "-", 0, False), ("done", "-", 2, True),
                               ("done-blocked", "-", 2, True), ("failed", "-", 2, True), ("no-changes", "-", 2, True),
                               ("researching", "research", 2, True), ("preparing", "research", 2, False), ("reviewing", "research", 0, False)):
    shutil.rmtree(bq.P("state", "ls"), ignore_errors=True); put("ls", status=st); bq.SETTINGS["max_fix_rounds"] = rounds
    check(f"1 last stage: {st!r} ({kind}, max_fix_rounds {rounds}) -> {want}", bq.supply_last_stage("ls", row("ls", kind=kind)) is want)
shutil.rmtree(bq.P("state", "ls"), ignore_errors=True)
check("1 last stage: no status at all counts as busy", bq.supply_last_stage("ls", row("ls")) is False)
bq.SETTINGS["max_fix_rounds"] = 2

# ---- (2) the 20-minute hysteresis ----
q, w, run = claude_fixture()
tickc(t0, q, w, run)
check("2 at 19:59 of low supply: still no line", tickc(t0 + 1199, q, w, run) is None and not present() and p1() == 0)
line = tickc(t0 + 1200, q, w, run)
want = f"SUPPLY-LOW {T(t0 + 1200)}: {WANT_SEG}, low since {T(t0)}. {WANT_TAIL}"
check("2 at 20:00: SUPPLY-LOW holds one line with the time, counts, lanes and reasons", line == want and text() == want + "\n")
check("2 one P1 log line carries it", p1() == 1 and f"P1: {want}" in LOG)
check("2 the record: alerted, the clock unchanged", rec()["claude"].get("alerted") is True and rec()["claude"].get("since") == t0)
tickc(t0 + 1500, q, w, run)
check("2 still low later: still one P1 line, and the line is current", p1() == 1 and text() == f"SUPPLY-LOW {T(t0 + 1500)}: {WANT_SEG}, low since {T(t0)}. {WANT_TAIL}\n")
q, w, run = claude_fixture()
tickc(t0, q, w, run); settings(claude_slots=5); tickc(t0 + 600, q, w, run)
check("2 a pass with enough runnable rows stops the clock", rec()["claude"].get("since") is None)
settings(claude_slots=6); tickc(t0 + 900, q, w, run)
check("2 low again: the clock starts again", rec()["claude"].get("since") == t0 + 900)
check("2 no line at 19:59 into the new spell (34:59 after the first low pass began)", tickc(t0 + 2099, q, w, run) is None and not present())
check("2 the line at 20:00 of the new spell", tickc(t0 + 2100, q, w, run) is not None and present() and p1() == 1)
q, w, run = claude_fixture(supply_low={"enabled": True, "minutes": 5})
tickc(t0, q, w, run)
check("2 settings supply_low.minutes: 5 minutes", tickc(t0 + 299, q, w, run) is None and tickc(t0 + 300, q, w, run) is not None)

# ---- (3) removal ----
q, w, run = claude_fixture()
tickc(t0, q, w, run); tickc(t0 + 1200, q, w, run)
check("3 set-up: the alert is up", present() and p1() == 1)
settings(claude_slots=5)   # lanes 5 - (6 - 3) = 2 = runnable, so enough again
check("3 runnable = lanes: the file goes", tickc(t0 + 1260, q, w, run) is None and not present())
check("3 one log line says why", [m for m in LOG if m.startswith("supply-low:")] ==
      ["supply-low: cleared: claude has 2 runnable for 2 free-or-soon lane(s) again; SUPPLY-LOW removed (queue-54)"])
check("3 the record is reset", rec()["claude"].get("since") is None and rec()["claude"].get("alerted") is False)
tickc(t0 + 1320, q, w, run)
check("3 a pass that stays fine logs nothing more", len([m for m in LOG if m.startswith("supply-low:")]) == 1)
settings(claude_slots=6); tickc(t0 + 1380, q, w, run)
check("3 low again: a new spell, no line before 20 minutes", not present() and rec()["claude"].get("since") == t0 + 1380)
tickc(t0 + 2580, q, w, run)
check("3 the new spell has its own P1 line", present() and p1() == 2)
# two pools: one recovers, the other keeps the file
q, w, run = claude_fixture(haiku_slots=1)
q2 = q + [row("hb", model="haiku")]; put("hb", waiting="depends on c1 (not done)")
tickc(t0, q2, w, run); tickc(t0 + 1200, q2, w, run)
check("3 two pools alerted in the same pass: one P1 line names both", p1() == 1 and "; haiku 0 runnable of 1 queued < 1 free-or-soon lane (cap 1," in text()
      and "depends on c1 (2 rows)" in text())
settings(haiku_slots=0); tickc(t0 + 1260, q2, w, run)
check("3 haiku recovers: the line keeps claude only", present() and "haiku" not in text() and WANT_SEG in text() and "depends on c1 (1 row)" in text())
check("3 and one log line says so", "supply-low: haiku has 0 runnable for 0 free-or-soon lane(s) again; SUPPLY-LOW still lists claude" in LOG)

# ---- (4) reason ranking ----
reset(); settings(**dict(BASE, claude_slots=3, haiku_slots=1, opencode_slots=0, supply_low={"enabled": True, "minutes": 0}))
WHY = {"b1": "brake: 10 queue PRs wait on Charlie (limit 10)", "b2": "brake: 10 queue PRs wait on Charlie (limit 10)",
       "b3": "brake: 10 queue PRs wait on Charlie (limit 10)", "b4": "brake: 10 queue PRs wait on Charlie (limit 10)",
       "p1": "areas overlap open PR #12 (packages/a/1.ts)", "p2": "areas overlap open PR #12 (packages/a/2.ts)",
       "p3": "areas overlap open PR #12 (packages/a/3.ts)", "c1": "depends on c0 (not done)", "c2": "depends on c0 (not done)",
       "d1": "depends on d0: PR not merged yet", "d2": "depends on d0: PR not merged yet", "n1": "no areas declared",
       "f1": "waiting for Fable (owner 9 Dec P4: this review must run on Fable, no Opus fallback)", "r1": "areas overlap running item r9"}
q = [row(i) for i in WHY] + [row("hb", model="haiku"), row("ob", model="go")]
for i, why in WHY.items(): put(i, waiting=why)
put("hb", waiting="brake: 10 queue PRs wait on Charlie (limit 10)"); put("ob", waiting="unknown model zzz")
line = tick(t0, q) or ""
check("4 the top 5 by row count (ties by text), summed over the pools alerted now", line.endswith(
      ". Top blocking reasons: brake: 10 queue PRs wait on Charlie (5 rows) | areas overlap open PR #12 (3 rows) | depends on c0 (2 rows) | "
      "depends on d0: PR not merged yet (2 rows) | areas overlap running item r9 (1 row)"))
check("4 the 6th and 7th reasons are left out", "no areas declared" not in line and "waiting for Fable" not in line)
check("4 a pool that is not low adds no reason (opencode: cap 0)", "unknown model" not in line and "opencode" not in line)
check("4 both alerted pools, in pool order", f": claude 0 runnable of 14 queued < 3 free-or-soon lanes (cap 3, 0 in use, 0 of them in their last stage), low since {T(t0)}; "
      f"haiku 0 runnable of 1 queued < 1 free-or-soon lane (cap 1, 0 in use, 0 of them in their last stage), low since {T(t0)}." in line)
for raw, key in (("areas overlap open PR #12 (packages/a/x.ts)", "areas overlap open PR #12"), ("depends on c1 (not done)", "depends on c1"),
                 ("depends on d0: PR not merged yet", "depends on d0: PR not merged yet"), ("held: a\nb\tc  (x)", "held: a b c"),
                 ("(only a detail)", "(only a detail)"), ("x (a (b))", "x (a (b))"), ("", "no wait reason recorded"), (None, "no wait reason recorded")):
    check(f"4 reason key: {raw!r} -> {key!r}", bq.supply_reason_key(raw) == key)
long_why = "z" * 200
crafted = {"claude": {"alerted": True, "since": t0, "queued": 1, "runnable": 0, "cap": 1, "used": 0, "soon": 0, "lanes": 1, "reasons": {long_why: 1}}}
check("4 a long reason is cut to 160 characters in the SUPPLY-LOW line", bq.supply_line(crafted, t0).endswith(f"Top blocking reasons: {'z' * 157}... (1 row)"))
crafted["claude"]["reasons"] = {}
check("4 no blocked row: the line says that too few rows are queued",
      bq.supply_line(crafted, t0).endswith("Top blocking reasons: none, no queued row of these pools is blocked: too few rows are queued"))
check("4 no alerted pool: no line", bq.supply_line({"claude": dict(crafted["claude"], alerted=False)}, t0) is None)
put("n1", waiting="held: line one\nline two\twith a tab")
check("4 the file stays one line whatever a reason holds", (tick(t0 + 60, q) or "\n").count("\n") == 0 and text().count("\n") == 1)

# ---- (5) scheduling decisions are identical with the feature on and off, through the real loop ----
def write_queue(rows): open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
ROWS5 = [row("a1", areas="packages/a/"), row("a2", areas="packages/a/"), row("dep1", depends="a1"), row("free1"), row("free2"),
         row("free3"), row("noarea", areas="-"), row("h1", model="haiku"), row("h2", model="haiku", areas="packages/a/"),
         row("o1", model="go"), row("o2", model="go", areas="packages/a/"), row("fin")]
started = []
_run_item, _sleep = bq.run_item, bq.time.sleep
bq.run_item = lambda it: started.append(it["id"])
bq.time.sleep = lambda s: None
def run5(on):
    """Five loop passes on ROWS5 with a running item in its last stage (fin); returns what each pass decided."""
    reset(); write_queue(ROWS5); put("fin", status="re-review-2")
    settings(**dict(BASE, claude_slots=2, haiku_slots=1, opencode_slots=1, supply_low={"enabled": True, "minutes": 0} if on else {"enabled": False}))
    bq._resync[0] = time.time(); bq._PLAN.update(at=0.0, line=""); started.clear(); CALLS.clear(); bq.sh = fake_sh
    workers, running, seen = {"fin": Alive()}, {"fin": row("fin")}, []
    try:
        for _ in range(5):
            for t in list(workers.values()): t.join()
            bq._loop_once(workers, running)
            seen.append((list(started), {r["id"]: (bq.status(r["id"]), bq.sget(r["id"], "waiting")) for r in ROWS5}, present()))
    finally: bq.sh = _sh
    sched = [m for m in LOG if ": claimed and started" in m or ": waiting - " in m]
    return seen, sched, list(CALLS), [m for m in LOG if m.startswith("P1: SUPPLY-LOW ")]
on, off = run5(True), run5(False)
check("5 the probe starts what the loop should: one start per pool per pass, blocked rows never",
      on[0][-1][0] == ["free1", "h1", "o1", "free2", "free3"])
check("5 feature on: SUPPLY-LOW is written from pass 2; P1 lines for haiku+opencode (pass 2), then claude (pass 3)",
      [s[2] for s in on[0]] == [False, True, True, True, True] and len(on[3]) == 2)
check("5 feature off: no SUPPLY-LOW, no P1 line", not any(s[2] for s in off[0]) and off[3] == [])
check("5 after every pass the same rows have started, in the same order", [s[0] for s in on[0]] == [s[0] for s in off[0]])
check("5 the same status and wait reason for every row after every pass", [s[1] for s in on[0]] == [s[1] for s in off[0]])
check("5 the same scheduling log lines (claimed and started, waiting)", on[1] == off[1] and len(on[1]) > 5)
check("5 the same gh and git calls: the tick adds none", on[2] == off[2])
# a supply check that fails never stops the pass: the loop logs it and goes on
_tick = bq.supply_low_tick
def broken(*a, **k): raise RuntimeError("probe: the supply check broke")
bq.supply_low_tick = broken
brk = run5(True)
bq.supply_low_tick = _tick
check("5 a failing supply check: same starts and reasons as with the feature off", [s[0] for s in brk[0]] == [s[0] for s in off[0]]
      and [s[1] for s in brk[0]] == [s[1] for s in off[0]])
check("5 a failing supply check is logged; STATUS.md is still written", any(m.startswith("supply-low check failed (nothing recorded for this pass; "
      "the next pass counts again): RuntimeError: probe: the supply check broke") for m in LOG) and os.path.exists(bq.P("STATUS.md")))

# ---- (6) fail closed ----
q, w, run = claude_fixture(); tickc(t0, q, w, run); tickc(t0 + 1200, q, w, run)
kept = rec()["claude"]; n = len(LOG)
settings(claude_slots=5)   # enough supply if it were counted, but a held pass cannot count it
got = tickc(t0 + 1300, q, w, run, reason="STOP file present")
c = rec()["claude"]
check("6 global hold: the alert stays", present() and got is not None and c.get("alerted") is True)
check("6 global hold: the last count and the clock are kept", {k: c.get(k) for k in kept} == kept and c.get("held") == "global hold: STOP file present")
check("6 global hold: the line keeps the last count and says the pool is not counted now",
      f"{WANT_SEG}, low since {T(t0)} [not counted now: global hold: STOP file present]." in text())
check("6 global hold: no log line", len(LOG) == n)
check("6 after the hold a pass with enough supply clears it", tickc(t0 + 1360, q, w, run) is None and not present())
q, w, run = claude_fixture(); tickc(t0, q, w, run)
for k in (1, 2, 3): tickc(t0 + 600 * k, q, w, run, reason="waiting for review-fixes/run.sh to finish")
check("6 held passes neither start nor end a low spell; its clock stays", rec()["claude"].get("since") == t0 and not present())
check("6 after the hold, still low and over 20 minutes since the spell began: the alert", tickc(t0 + 2000, q, w, run) is not None and p1() == 1)
# a usage-limit pause holds both claude and haiku (they share one account), not opencode; the legacy load guard holds its own pool
q, w, run = claude_fixture(); tickc(t0, q, w, run); tickc(t0 + 1200, q, w, run)
q3 = q + [row("ob", model="go"), row("hb", model="haiku")]; put("ob", waiting="unknown model zzz"); put("hb", waiting="unknown model zzz")
bq.set_pause(t0 + 7200, "claude"); settings(claude_slots=5)
tickc(t0 + 1300, q3, w, run)
check("6 pause: claude is held and stays alerted", rec()["claude"].get("alerted") is True and rec()["claude"].get("held") == "claude usage-limit pause" and present())
check("6 pause: haiku shares the Claude account pause", rec()["haiku"] == {"held": "haiku usage-limit pause"})
check("6 pause: opencode is counted", rec()["opencode"].get("queued") == 1 and rec()["opencode"].get("since") == t0 + 1300)
os.remove(bq.pause_file("claude"))
tickc(t0 + 1360, q3, w, run, load={"opencode": True})
check("6 legacy load guard: opencode is held, its clock kept", rec()["opencode"].get("held") == "legacy load guard" and rec()["opencode"].get("since") == t0 + 1300)
check("6 once the pause is over, claude is counted again (enough supply: cleared)", "held" not in rec()["claude"] and rec()["claude"].get("alerted") is False)
# a gh error (unknown open-PR list) holds its rows: they count as blocked, so the alert stays up and names the cause
reset(); write_queue([row("g1", areas="packages/a/"), row("g2", areas="packages/a/")])
settings(**dict(BASE, claude_slots=2, supply_low={"enabled": True, "minutes": 0}))
bq._resync[0] = time.time(); workers, running = {}, {}; bq.sh = fake_sh
bq._loop_once(workers, running)
check("6 gh error set-up: the alert is up (both rows overlap PR #12)", present() and "areas overlap open PR #12 (2 rows)" in text())
_open = bq.open_prs; bq.open_prs = lambda repo: None
bq._loop_once(workers, running)
bq.open_prs, bq.sh = _open, _sh
check("6 gh error: the alert stays up and names the unknown PR list",
      present() and "open-PR list for r unknown (gh failed, timed out or this poll's gh budget ran out); starting nothing in r until it is read (2 rows)" in text())
check("6 gh error: nothing is cleared", not any(m.startswith("supply-low: cleared") for m in LOG))
# the record is lost (deleted by hand) or broken while the alert is up
q, w, run = claude_fixture(); tickc(t0, q, w, run); tickc(t0 + 1200, q, w, run)
os.remove(bq.P("state", "supply-low.json"))
tickc(t0 + 1300, q, w, run)
check("6 lost record, still low: the alert stays, with no second P1 line", present() and p1() == 1 and rec()["claude"].get("alerted") is True)
check("6 lost record: one log line says so", sum(m.startswith("supply-low: state/supply-low.json missing or unreadable") for m in LOG) == 1)
open(bq.P("state", "supply-low.json"), "w").write("{not json")
tickc(t0 + 1360, q, w, run)
check("6 unreadable record, still low: the alert stays, with no second P1 line", present() and p1() == 1)
cur = text(); os.remove(bq.P("state", "supply-low.json"))
tickc(t0 + 1420, q, w, run, reason="STOP file present")
check("6 lost record and nothing countable: the line is left exactly as it was", text() == cur and p1() == 1)
settings(claude_slots=5); tickc(t0 + 1480, q, w, run)
check("6 lost record, then enough supply: cleared", not present() and any(m.startswith("supply-low: cleared: claude has 2 runnable") for m in LOG))
q, w, run = claude_fixture()
json.dump({"pools": {"claude": {"since": "abc", "alerted": "yes", "active": 1, "queued": "5", "lanes": -1}, "haiku": [1]}}, open(bq.P("state", "supply-low.json"), "w"))
tickc(t0, q, w, run)
check("6 fields of the wrong type read as absent: a fresh spell starts, not an alert", rec()["claude"].get("since") == t0 and rec()["claude"].get("alerted") is False and not present())
json.dump({"pools": {"claude": {"since": t0 + 36000, "alerted": False}}}, open(bq.P("state", "supply-low.json"), "w"))
tickc(t0 + 60, q, w, run)
check("6 a clock in the future is pulled back to now", rec()["claude"].get("since") == t0 + 60)
# settings
q, w, run = claude_fixture(); tickc(t0, q, w, run); tickc(t0 + 1200, q, w, run)
settings(supply_low={"enabled": False})
check("6 supply_low.enabled false: no line, both files gone", tickc(t0 + 1260, q, w, run) is None and not present() and not os.path.exists(bq.P("state", "supply-low.json")))
check("6 and one log line", sum("supply_low.enabled is false" in m for m in LOG) == 1)
tickc(t0 + 1320, q, w, run)
check("6 off: a second pass logs nothing more", sum("supply_low.enabled is false" in m for m in LOG) == 1)
for val in ("false", 0, None, "off"):
    settings(supply_low={"enabled": val, "minutes": 20})
    check(f"6 enabled {val!r} is not a JSON false: on", bq.supply_cfg()["enabled"] is True)
for val in ("abc", -1, True, float("nan"), float("inf"), None, [5]):
    settings(supply_low={"enabled": True, "minutes": val})
    check(f"6 minutes {val!r}: the default 5", bq.supply_cfg()["minutes"] == 5.0)
settings(supply_low="yes")
check("6 supply_low not an object: the defaults", bq.supply_cfg() == {"enabled": True, "minutes": 5.0})
settings(supply_low={"enabled": True, "minutes": 0})
check("6 minutes 0: the first low pass alerts", tickc(t0 + 1380, q, w, run) is not None and present())
# a write that fails records nothing, so the next pass logs the P1 line just once
q, w, run = claude_fixture(); tickc(t0, q, w, run)
os.makedirs(bq.SUPPLY_LOW_FILE)
try: tickc(t0 + 1200, q, w, run); raised = False
except OSError: raised = True
check("6 SUPPLY-LOW cannot be written: the tick raises, the record still says not alerted", raised and rec()["claude"].get("alerted") is False and p1() == 0)
os.rmdir(bq.SUPPLY_LOW_FILE)
tickc(t0 + 1260, q, w, run)
check("6 the next pass writes it and logs the single P1 line, once", present() and p1() == 1)
if present(): os.remove(bq.SUPPLY_LOW_FILE)
tickc(t0 + 1320, q, w, run)
check("6 SUPPLY-LOW deleted by hand while low: written again, no second P1 line", present() and p1() == 1)
# an unused pool never alerts; a pool that empties does; slots 0 and a lane cut are never low
q, w, run = claude_fixture()
for k in range(0, 4): tickc(t0 + 3600 * k, q, w, run)
check("6 an unused pool (haiku: no row, nothing running) never alerts", rec()["haiku"] == {} and present() and "haiku" not in text())
reset(); settings(**dict(BASE, opencode_slots=1))
tick(t0, [], {"o1": Alive()}, {"o1": row("o1", model="go")}); put("o1", status="implementing")
tick(t0, [], {"o1": Alive()}, {"o1": row("o1", model="go")})
check("6 opencode full (1 of 1 lanes): not low", rec()["opencode"].get("lanes") == 0 and rec()["opencode"].get("since") is None and rec()["opencode"].get("active") is True)
tick(t0 + 60, [])
check("6 its last item ends and nothing is queued: it is counted and low", rec()["opencode"].get("since") == t0 + 60 and rec()["opencode"].get("active") is False)
line = tick(t0 + 1260, []) or ""
check("6 20 minutes later the dry pool alerts", "opencode 0 runnable of 0 queued < 1 free-or-soon lane (cap 1, 0 in use, 0 of them in their last stage)" in line
      and line.endswith("Top blocking reasons: none, no queued row of these pools is blocked: too few rows are queued"))
reset(); settings(**dict(BASE, opencode_slots=0)); put("ob", waiting="unknown model zzz")
tick(t0, [row("ob", model="go")]); tick(t0 + 7200, [row("ob", model="go")])
check("6 a pool with 0 slots is never low", rec()["opencode"].get("lanes") == 0 and rec()["opencode"].get("since") is None and not present())
reset(); settings(**dict(BASE, claude_slots=2)); put("x1", waiting="no areas declared")
busy = {f"k{i}": row(f"k{i}") for i in range(4)}
for i in busy: put(i, status="implementing")
tick(t0, [row("x1")], {i: Alive() for i in busy}, busy); tick(t0 + 7200, [row("x1")], {i: Alive() for i in busy}, busy)
check("6 more items running than lanes (after a lane cut): no free-or-soon lane, so not low", rec()["claude"].get("lanes") == 0 and not present())

# ---- (7) STATUS.md and `bqueue status` ----
reset(); write_queue([])
open(bq.MAIN_RED_FILE, "w").write("CI 0123456789abcdef0123456789abcdef01234567 failure https://github.com/o/r/actions/runs/1\n")
open(bq.SUPPLY_LOW_FILE, "w").write(want + "\n")
bq.render_status([], None, {}, (0, 10, 0, 10))
st = open(bq.P("STATUS.md")).read().splitlines()
p0 = next((i for i, l in enumerate(st) if "P0: main red" in l), None); s1 = next((i for i, l in enumerate(st) if l.startswith("**P1:** SUPPLY-LOW ")), None)
check("7 STATUS.md: the SUPPLY-LOW line, after the P0 line", p0 is not None and s1 is not None and p0 < s1 and want in st[s1])
os.remove(bq.MAIN_RED_FILE)
BQ = os.path.join(ROOT, "bqueue.py")
r = subprocess.run([sys.executable, "-I", BQ, "status"], capture_output=True, text=True, env=dict(os.environ), cwd=home, timeout=120)
check("7 bqueue status prints the line from the file", r.returncode == 0 and f"!! {want}\n" in r.stdout)
os.remove(bq.P("STATUS.md"))
open(bq.SUPPLY_LOW_FILE, "w").write("SUPPLY-LOW first part\nsecond part\n")
r = subprocess.run([sys.executable, "-I", BQ, "status"], capture_output=True, text=True, env=dict(os.environ), cwd=home, timeout=120)
check("7 bqueue status without a runner (no STATUS.md yet): still printed, as one line",
      "!! SUPPLY-LOW first part second part\n" in r.stdout and "(runner has not written STATUS.md yet)" in r.stdout)
open(bq.SUPPLY_LOW_FILE, "w").write("")
check("7 an empty file is still shown", bq.supply_low_line() == "SUPPLY-LOW (the file is there but empty)")
os.remove(bq.SUPPLY_LOW_FILE)
r = subprocess.run([sys.executable, "-I", BQ, "status"], capture_output=True, text=True, env=dict(os.environ), cwd=home, timeout=120)
bq.render_status([], None, {}, (0, 10, 0, 10))
check("7 no file: nothing in bqueue status or STATUS.md", r.returncode == 0 and "SUPPLY-LOW" not in r.stdout and "SUPPLY-LOW" not in open(bq.P("STATUS.md")).read())

bq.run_item, bq.time.sleep = _run_item, _sleep
shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all supply-low probes passed"); sys.exit(1 if fails else 0)
