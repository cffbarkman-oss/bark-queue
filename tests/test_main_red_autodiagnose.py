"""queue-64-main-red-autodiagnose: a diagnosis row when BLOOM main stays red.

Owner decision: Charlie, 18 Dec 2026, Q2 A.
Run: python3 -I tests/test_main_red_autodiagnose.py

It runs offline in a scratch BQ_HOME with a PR fixture.
No gh, no network, no sleep: the tick takes its clock.

Probes:
 (1) settings: on by default, after 30 min; a malformed value means it is off; enabled false adds nothing.
 (2) age: from the MAIN RED: line of main-watch.log, never from MAIN-RED itself.
 (3) time stamps: UTC, CET, CEST, offsets, the runner's zone, the repeated DST hour.
 (4) once per red sha, also when the row has left the queue.
 (5) REGISTERS-STALE: a stale-only red adds nothing.
 (6) the add path of `bqueue add`: add_check, then the planning gate, then append_rows.
 (7) fail closed: unknown age, bad state, bad MAIN-RED, an error.
 (8) the prompt: run URLs, the four kinds of red, the drafted fix.
 (9) order: the row starts first in the real loop, and settings start_first works.
 (10) STATUS.md says what the autodiagnosis did or waits for."""
import os, sys, json, time, shutil, tempfile, importlib.util, datetime, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqmainred-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copy(os.path.join(ROOT, "models.json"), home)
SETTINGS_FILE = os.path.join(home, "settings.json")
BASE = {"claude_slots": 1, "pace": {"enabled": False}, "host_guard": {"enabled": False}}
json.dump(BASE, open(SETTINGS_FILE, "w"))
json.dump({"BLOOM": {"path": "/nonexistent", "slug": "o/BLOOM", "trunk": "main"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
FX = os.path.join(home, "fixture.json")
def fixture(bloom=()):
    json.dump({"prs": {"BLOOM": None if bloom is None else list(bloom), "r": []}, "states": {}}, open(FX, "w"))
fixture()
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX, BQ_PUBLISHED_AREAS="",
                  BQ_STUB_SECONDS="0")
for k in ("BQ_POLL", "BQ_DRY_LEAK"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
LOG = []; bq.log = LOG.append
fails = []
GROUP = ""
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")

UTC = datetime.timezone.utc
T0 = int(datetime.datetime(2026, 12, 18, 10, 42, 3, tzinfo=UTC).timestamp())   # 11:42:03 CET, as on 18 Dec
SHA, SHA2 = "1a2b3c4d", "5e6f7a8b"
ID, ID2 = f"diag-main-red-{SHA}", f"diag-main-red-{SHA2}"
RUN = "https://github.com/o/BLOOM/actions/runs/123"
RUN2 = "https://github.com/o/BLOOM/actions/runs/124"
MIN = 60
def stamp(t, tz="CET"):
    """A main-watch.log time stamp (date '+%F %T %Z') of epoch t."""
    off = {"UTC": 0, "GMT": 0, "CET": 3600, "CEST": 7200}[tz]
    return datetime.datetime.fromtimestamp(t + off, UTC).strftime("%Y-%m-%d %H:%M:%S") + " " + tz
def red(sha=SHA, runs=None, head="BLOOM main is RED since 2026-12-18 19:59:00 CET. P0 fix-forward: no merges until green (T3 t248)."):
    """MAIN-RED as hooks/main-watch.sh writes it (rewritten on every tick)."""
    runs = runs if runs is not None else [f"CI {sha} failure {RUN}", f"Bloom static quality {sha} failure {RUN2}"]
    open(bq.MAIN_RED_FILE, "w").write("\n".join([head] + runs + ["pending: "]) + "\n")
def watch(*lines):
    open(os.path.join(home, "logs", "main-watch.log"), "w").write("".join(l + "\n" for l in lines))
def red_line(t, sha=SHA, tz="CET"): return f"{stamp(t, tz)} MAIN RED: CI {sha} failure {RUN}"
def settings(**kv):
    s = dict(BASE); s.update(kv); json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()
def reset(fx=()):
    for d in ("state", "prompts", "reports"): shutil.rmtree(os.path.join(home, d), ignore_errors=True)
    for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
    for f in os.listdir(home):
        if f.startswith(("queue.tsv", "queue-held.tsv", "MAIN-RED", "REGISTERS-STALE", "STATUS.md")): os.remove(os.path.join(home, f))
    p = os.path.join(home, "logs", "main-watch.log")
    if os.path.exists(p): os.remove(p)
    open(bq.QUEUE_TSV, "w").write(bq.HEADER)
    settings(); fixture(fx)
    LOG.clear(); bq._DIAG_SAID.clear()
def tick(now): return bq.main_red_autodiagnose_tick(now)
def ids(): return [x["id"] for x in bq.parse_tsv(bq.QUEUE_TSV)]
def said(text): return sum(1 for m in LOG if text in m)
def state():
    try: return json.load(open(os.path.join(home, "state", "main-red-autodiagnose.json")))
    except FileNotFoundError: return None
def entry(sha=SHA): return ((state() or {}).get("shas") or {}).get(sha)

# ---- (1) settings ----
GROUP = "1"
check("the code default is on, after 30 minutes", bq.DIAG_DEFAULTS == {"enabled": True, "after_minutes": 30})
reset(); red(); watch(red_line(T0))
check("no key in settings.json: the default config", bq.diag_cfg() == ({"enabled": True, "after_minutes": 30}, None))
for bad in ("yes", None, [], {"enabled": "true"}, {"enabled": 1}, {"after_minutes": 0}, {"after_minutes": 1441}, {"after_minutes": -5},
            {"after_minutes": 30.0}, {"after_minutes": True}, {"after_minutes": "30"}, {"enabled": True, "after": 30}):
    reset(); red(); watch(red_line(T0)); settings(main_red_autodiagnose=bad)
    cfg, why = bq.diag_cfg()
    check(f"malformed {bad!r} reads as off", cfg is None and why)
    check(f"malformed {bad!r}: nothing added after 8 h", tick(T0 + 480 * MIN) is None and tick(T0 + 481 * MIN) is None and ids() == [] and state() is None)
    check(f"malformed {bad!r}: logged once, not every pass", said("main-red autodiagnose: off (") == 1)
reset(); red(); watch(red_line(T0)); settings(main_red_autodiagnose={"enabled": True, "_note": "T3 19 Dec"})
check("a key starting with _ is a note", bq.diag_cfg() == ({"enabled": True, "after_minutes": 30, "_note": "T3 19 Dec"}, None))
for n in (1, 1440):
    settings(main_red_autodiagnose={"after_minutes": n}); check(f"after_minutes {n} is valid (the bounds)", bq.diag_cfg()[0]["after_minutes"] == n)
reset(); red(); watch(red_line(T0)); settings(main_red_autodiagnose={"enabled": False})
check("disabled: nothing added after 8 h", tick(T0 + 480 * MIN) is None and ids() == [] and state() is None and not LOG)
reset(); red(); watch(red_line(T0)); settings(main_red_autodiagnose={"after_minutes": 45})
check("after_minutes 45: nothing at 44:59", tick(T0 + 45 * MIN - 1) is None and ids() == [])
check("after_minutes 45: the row at 45:00", tick(T0 + 45 * MIN) == ID and ids() == [ID])

# ---- (2) age: from the MAIN RED: line, at 30 minutes or more ----
GROUP = "2"
reset(); red(); watch(red_line(T0))
check("a fresh red adds nothing", tick(T0) is None and tick(T0 + 10 * MIN) is None and ids() == [] and state() is None)
check("29:59 adds nothing", tick(T0 + 30 * MIN - 1) is None and ids() == [])
check("a fresh red logs nothing", not LOG)
check("30:00 adds one row", tick(T0 + 30 * MIN) == ID and ids() == [ID])
row = bq.parse_tsv(bq.QUEUE_TSV)[0]
check("the row: BLOOM, @trunk, opus, research, no areas, and its own prompt file",
      (row["repo"], row["base"], row["model"], row["kind"], row["areas"], row["depends"], row["prompt_file"], row["commit_subject"])
      == ("BLOOM", "@trunk", "opus", "research", "-", "-", f"{ID}.md", "-"))
check("the row's title names the sha and the item", row["title"] == f"Diagnose red BLOOM main at {SHA}: root cause and drafted fix (queue-64)")
check("the row's line is exactly diag_line", open(bq.QUEUE_TSV).read().splitlines()[-1] == bq.diag_line(ID, SHA))
check("the prompt is in prompts/", os.path.isfile(os.path.join(home, "prompts", f"{ID}.md")))
check("logged as queued by the add path (the queue time of the stage report)", said(f"{ID}: queued by bqueue main-red-autodiagnose") == 1)
check("logged with its age", said(f"main-red autodiagnose: {ID} added: BLOOM main red for 30 min") == 1)
e = entry()
check("the state records the sha, the id and the start of the red", e and e["id"] == ID and e["result"] == "added" and e["since"] == T0 and e["ts"] == T0 + 30 * MIN)
check("QUEUE.md mirrors the row", ID in open(os.path.join(home, "QUEUE.md")).read())
# MAIN-RED's own time is never the age: main-watch rewrites it on every tick
reset(); red(head="BLOOM main is RED since 2026-12-18 08:00:00 CET. P0 fix-forward: no merges until green (T3 t248).")
os.utime(bq.MAIN_RED_FILE, (T0 - 600 * MIN, T0 - 600 * MIN)); watch(red_line(T0))
check("an old MAIN-RED mtime and an old 'since' text add nothing while the log line is fresh", tick(T0 + 29 * MIN) is None and ids() == [])
reset(); red(); os.utime(bq.MAIN_RED_FILE, (T0 + 60 * MIN, T0 + 60 * MIN)); watch(red_line(T0))
check("a MAIN-RED rewritten just now still adds the row once the log line is 30 min old", tick(T0 + 60 * MIN) == ID)
# the current red: lines after its MAIN RED: line do not move its start; an earlier red that ended does not count
reset(); red()
watch(red_line(T0 - 300 * MIN), f"{stamp(T0 - 200 * MIN)} main green again; removed MAIN-RED", red_line(T0),
      f"{stamp(T0 + 5 * MIN)} registers-stale verification started for {SHA}0000 (run 123); RED until it says stale-only",
      f"{stamp(T0 + 6 * MIN)} main state UNKNOWN (unreadable or incomplete run list: KeyError); MAIN-RED unchanged")
check("an earlier red that ended does not count: 29 min after this red's own line, nothing", tick(T0 + 29 * MIN) is None and ids() == [])
check("later log lines do not move the start: 30 min after it, the row", tick(T0 + 30 * MIN) == ID)
reset(); red(); watch(f"{stamp(T0)} MAIN RED:")
check("a MAIN RED: line with its trailing space stripped still counts", tick(T0 + 29 * MIN) is None and tick(T0 + 30 * MIN) == ID)
reset(); red()
watch(red_line(T0 - 300 * MIN), f"{stamp(T0 - 100 * MIN)} removed MAIN-RED: the red is stale registers only (queue-51)",
      f"{stamp(T0 - 1 * MIN)} registers stale for more than 21600 s: RED (queue-51)", red_line(T0))
check("a red that follows a stale spell counts from its own MAIN RED: line", tick(T0 + 29 * MIN) is None and tick(T0 + 30 * MIN) == ID)
# the tail read: lines cut across block edges come back whole, newest first
long = [f"{stamp(T0 - k)} filler line {k} " + "x" * (k % 97) for k in range(400, 0, -1)]
watch(*long)
p = os.path.join(home, "logs", "main-watch.log")
want = list(reversed(open(p).read().split("\n")))
for blk in (1, 7, 64, 4096, 1 << 20):
    check(f"_tail_lines with block {blk} returns every line, newest first", list(bq._tail_lines(p, None, blk)) == want)
got = list(bq._tail_lines(p, 1000, 64)); raw = open(p, "rb").read()[-1000:].split(b"\n")[1:]
check("a limit returns only whole lines from the end", got == [x.decode() for x in reversed(raw)] and len(got) > 3)
reset(); red(); watch(red_line(T0), *long[:300])
check("the MAIN RED: line is found behind 300 later lines", tick(T0 + 30 * MIN) == ID)
reset(); red(); watch(red_line(T0), *long[:300]); _cap = bq.WATCH_TAIL_MAX; bq.WATCH_TAIL_MAX = 2000
check("a MAIN RED: line beyond the read cap is an unknown age: nothing added", tick(T0 + 600 * MIN) is None and ids() == []
      and said("is unknown (logs/main-watch.log has no MAIN RED: line within its last 2000 bytes)") == 1)
bq.WATCH_TAIL_MAX = _cap

# ---- (3) time stamps ----
GROUP = "3"
check("CET and UTC stamps of one instant read the same", bq.watch_time(*stamp(T0, "CET").split()) == bq.watch_time(*stamp(T0, "UTC").split()) == T0)
T_SUMMER = int(datetime.datetime(2026, 7, 1, 9, 0, 0, tzinfo=UTC).timestamp())
check("CEST is UTC+2", bq.watch_time("2026-07-01", "11:00:00", "CEST") == T_SUMMER)
check("GMT and Z are UTC", bq.watch_time("2026-07-01", "09:00:00", "GMT") == bq.watch_time("2026-07-01", "09:00:00", "Z") == T_SUMMER)
check("a +hhmm and a -hhmm offset", bq.watch_time("2026-07-01", "10:30:00", "+0130") == T_SUMMER and bq.watch_time("2026-07-01", "04:00:00", "-0500") == T_SUMMER)
check("a bad date or time is None", bq.watch_time("2026-13-01", "09:00:00", "UTC") is None and bq.watch_time("2026-07-01", "25:00:00", "UTC") is None)
check("an unknown zone name is None (fail closed)", bq.watch_time("2026-07-01", "09:00:00", "XYZT") is None)
_tz = os.environ.get("TZ")
try:
    os.environ["TZ"] = "America/New_York"; time.tzset()
    a = bq.watch_time("2026-11-01", "01:30:00", "EDT"); b = bq.watch_time("2026-11-01", "01:30:00", "EST")
    check("the runner's own zone: the repeated DST hour is told apart by its name", a is not None and b is not None and b - a == 3600
          and a == int(datetime.datetime(2026, 11, 1, 5, 30, tzinfo=UTC).timestamp()))
    check("the runner's own zone: a zone name it does not use at that time is None", bq.watch_time("2026-07-01", "09:00:00", "EST") is None)
finally:
    if _tz is None: os.environ.pop("TZ", None)
    else: os.environ["TZ"] = _tz
    time.tzset()
reset(); red(); watch(f"2026-12-18 11:42:03 XYZT MAIN RED: CI {SHA} failure {RUN}")
check("a MAIN RED: line whose time cannot be read adds nothing, logged once",
      tick(T0 + 600 * MIN) is None and tick(T0 + 601 * MIN) is None and ids() == [] and said("cannot be read") == 1)
reset(); red(); watch(red_line(T0, tz="UTC"))
check("a UTC line counts the same", tick(T0 + 30 * MIN - 1) is None and tick(T0 + 30 * MIN) == ID)

# ---- (4) once per red sha ----
GROUP = "4"
reset(); red(); watch(red_line(T0))
check("first: the row", tick(T0 + 30 * MIN) == ID)
check("the same sha: never again, at any age", all(tick(T0 + m * MIN) is None for m in (31, 60, 480)) and ids() == [ID])
open(bq.QUEUE_TSV, "w").write(bq.HEADER)   # T3 removed the row
check("the same sha after the row has left the queue: still never again", tick(T0 + 600 * MIN) is None and ids() == [])
red(SHA2); watch(red_line(T0 - 100 * MIN, SHA))
check("a new red sha in the same red: its own row", tick(T0 + 600 * MIN) == ID2 and ids() == [ID2])
check("both shas are recorded", entry(SHA)["id"] == ID and entry(SHA2)["id"] == ID2)
reset(); red(); watch(red_line(T0))
open(bq.QUEUE_TSV, "a").write(bq.diag_line(ID, SHA) + "\n")   # T3 added it by hand
check("a row already in queue.tsv: not added twice, recorded as present", tick(T0 + 30 * MIN) is None and ids() == [ID] and entry()["result"] == "present")
check("present: logged once", tick(T0 + 31 * MIN) is None and said("is already known to the queue") == 1)
reset(); red(); watch(red_line(T0)); os.makedirs(os.path.join(home, "state", ID))
check("an id the runner knows (state/<id>): not added", tick(T0 + 30 * MIN) is None and ids() == [] and entry()["result"] == "present")
reset(); red(); watch(red_line(T0)); open(bq.HELD_TSV, "w").write(bq.HEADER + bq.diag_line(ID, SHA) + "\n")
check("an id in queue-held.tsv: not added", tick(T0 + 30 * MIN) is None and ids() == [])
os.remove(bq.HELD_TSV)
reset(); red(); watch(red_line(T0)); tick(T0 + 30 * MIN)
st = state(); st["shas"] = {f"{k:08x}": {"id": "x", "result": "added", "ts": k} for k in range(250)}; st["shas"][SHA] = entry()
json.dump(st, open(os.path.join(home, "state", "main-red-autodiagnose.json"), "w"))
red(SHA2); tick(T0 + 31 * MIN)
st = state()["shas"]
check("the state keeps the newest 200 entries", len(st) == 200 and SHA in st and SHA2 in st and "00000000" not in st)

# ---- (5) REGISTERS-STALE: a stale-only red adds nothing ----
GROUP = "5"
reset(); red(); watch(red_line(T0)); open(os.path.join(home, "REGISTERS-STALE"), "w").write("since=1\n")
check("REGISTERS-STALE: nothing, at any age", all(tick(T0 + m * MIN) is None for m in (30, 60, 480)) and ids() == [] and state() is None)
check("REGISTERS-STALE: logged once", said("REGISTERS-STALE exists") == 1)
os.remove(os.path.join(home, "REGISTERS-STALE"))
check("once REGISTERS-STALE is gone and main is still red: the row", tick(T0 + 481 * MIN) == ID)
reset(); watch(red_line(T0))
check("no MAIN-RED (green, or only REGISTERS-STALE): nothing", tick(T0 + 600 * MIN) is None and ids() == [] and not LOG)
reset(); red(); watch(red_line(T0)); os.symlink("/nonexistent", os.path.join(home, "REGISTERS-STALE"))
check("a REGISTERS-STALE link counts as present", tick(T0 + 60 * MIN) is None and ids() == [])

# ---- (6) the add path of bqueue add ----
GROUP = "6"
reset(); red(); watch(red_line(T0))
calls = []
_ac, _ar, _pg = bq.add_check, bq.append_rows, bq.plan_gate
bq.add_check = lambda rows, sd: (calls.append(("add_check", [r["id"] for r in rows])), _ac(rows, sd))[1]
bq.append_rows = lambda rows, lines, sd, dest, via="add": (calls.append(("append_rows", [r["id"] for r in rows], dest, via)), _ar(rows, lines, sd, dest, via))[1]
bq.plan_gate = lambda rows, sd, override=None, verb="add": (calls.append(("plan_gate", [r["id"] for r in rows], override)), _pg(rows, sd, override, verb))[1]
tick(T0 + 30 * MIN)
check("add_check, the planning gate, append_rows, in that order", [c[0] for c in calls] == ["add_check", "plan_gate", "append_rows"])
check("the planning gate gets no override", calls[1][2] is None)
check("append_rows writes queue.tsv", calls[2][2] == bq.QUEUE_TSV and calls[2][3] == "main-red-autodiagnose")
bq.add_check, bq.append_rows, bq.plan_gate = _ac, _ar, _pg
reset(fx=None); red(); watch(red_line(T0))
check("an unknown BLOOM PR list: the gate cannot finish, nothing added", tick(T0 + 30 * MIN) is None and ids() == [] and state() is None)
check("an unfinished gate is logged once and refuses nothing", tick(T0 + 31 * MIN) is None and said("the planning gate could not finish") == 1)
fixture()
check("the next pass with a known list adds the row", tick(T0 + 32 * MIN) == ID)
reset(); red(); watch(red_line(T0))
def refusing_gate(rows, sd, override=None, verb="add"):
    print("plan-check: shared-hub\t3\ta, b, c"); print("refused by the planning gate (queue-29): 1 blocker(s). Narrow the areas, ..."); sys.exit(2)
bq.plan_gate = refusing_gate
check("a planning gate refusal adds nothing", tick(T0 + 30 * MIN) is None and ids() == [])
check("the refusal is recorded with its reason", entry()["result"] == "refused" and "refused by the planning gate (queue-29)" in entry()["why"] and "shared-hub" in entry()["why"])
check("and not tried again for that sha", tick(T0 + 31 * MIN) is None and said("refused by the planning gate") == 1)
bq.plan_gate = _pg
reset(); red(); watch(red_line(T0)); _rm = bq.resolve_model; bq.resolve_model = lambda m: None
check("an add_check error (unknown model) adds nothing", tick(T0 + 30 * MIN) is None and ids() == [] and "unknown model opus" in entry()["why"])
bq.resolve_model = _rm
reset(); red(); watch(red_line(T0))
def broken_append(*a, **k): raise OSError("disk full")
bq.append_rows = broken_append
check("an append error adds nothing and is recorded", tick(T0 + 30 * MIN) is None and ids() == [] and entry()["result"] == "error" and "disk full" in entry()["why"])
check("an append error is not retried (T3 checks queue.tsv)", tick(T0 + 31 * MIN) is None and said("append error OSError") == 1)
bq.append_rows = _ar
reset(); red(); watch(red_line(T0)); settings(plan_gate_add="warn")
check("plan_gate_add warn: added as bqueue add would", tick(T0 + 30 * MIN) == ID)

# ---- (7) fail closed ----
GROUP = "7"
reset(); red()
check("no main-watch.log: nothing, logged once", tick(T0 + 600 * MIN) is None and tick(T0 + 601 * MIN) is None and ids() == []
      and said("the age of the red is unknown (there is no logs/main-watch.log)") == 1)
watch(f"{stamp(T0)} gh failed (MAIN-RED unchanged)")
check("a log with no MAIN RED: line: nothing", tick(T0 + 600 * MIN) is None and ids() == [] and said("has no MAIN RED: line") == 1)
watch(red_line(T0), f"{stamp(T0 + MIN)} main green again; removed MAIN-RED")
check("the log's last red has ended, yet MAIN-RED exists: unknown, nothing", tick(T0 + 600 * MIN) is None and ids() == [] and said("has an end line after its last MAIN RED: line") == 1)
reset(); red()
os.symlink(os.path.join(home, "elsewhere.log"), os.path.join(home, "logs", "main-watch.log"))
open(os.path.join(home, "elsewhere.log"), "w").write(red_line(T0) + "\n")
check("main-watch.log as a symlink is not followed", tick(T0 + 600 * MIN) is None and ids() == [] and said("logs/main-watch.log is unreadable") == 1)
os.remove(os.path.join(home, "logs", "main-watch.log")); os.remove(os.path.join(home, "elsewhere.log"))
reset(); red(); watch(red_line(T0)); open(os.path.join(home, "state", "main-red-autodiagnose.json"), "w").write("{not json")
check("an unreadable state: nothing, logged once", tick(T0 + 600 * MIN) is None and tick(T0 + 601 * MIN) is None and ids() == [] and said("is unreadable (JSONDecodeError)") == 1)
for bad in ({"shas": []}, {"shas": {SHA2: {"id": "x"}}}, {"shas": {SHA2: {"ts": "1"}}}, [], {"other": 1}):
    reset(); red(); watch(red_line(T0)); json.dump(bad, open(os.path.join(home, "state", "main-red-autodiagnose.json"), "w"))
    check(f"a malformed state {bad!r}: nothing", tick(T0 + 600 * MIN) is None and ids() == [] and said("is malformed") == 1)
for runs in ([], ["pending: "], [f"CI {SHA[:7]} failure {RUN}"], [f"CI {SHA.upper()} failure {RUN}"]):
    reset(); red(runs=runs); watch(red_line(T0))
    check(f"MAIN-RED without a usable sha {runs!r}: nothing", tick(T0 + 600 * MIN) is None and ids() == [] and said("names no failing run with a sha") == 1)
reset(); red(); watch(red_line(T0)); _bl = bq.REPOS.pop("BLOOM")
check("no BLOOM slug in repos.json: nothing", tick(T0 + 600 * MIN) is None and ids() == [] and said("has no slug for BLOOM") == 1)
bq.REPOS["BLOOM"] = _bl
reset(); red(); watch(red_line(T0)); _mrr = bq.main_red_runs
def boom(): raise RuntimeError("x")
bq.main_red_runs = boom
check("an error inside: None, logged once, the pass goes on", tick(T0 + 600 * MIN) is None and tick(T0 + 601 * MIN) is None and said("main-red autodiagnose: error RuntimeError") == 1)
bq.main_red_runs = _mrr
check("after the error: the row", tick(T0 + 602 * MIN) == ID)
reset(); red(); watch(red_line(T0 + 600 * MIN))
check("a MAIN RED: line in the future (clock skew): nothing yet", tick(T0) is None and ids() == [])

# ---- (8) the prompt ----
GROUP = "8"
reset(); red(); watch(red_line(T0)); tick(T0 + 95 * MIN)
text = open(os.path.join(home, "prompts", f"{ID}.md")).read()
check("it names each failing run URL", f"- CI at {SHA}, failure: {RUN}" in text and f"- Bloom static quality at {SHA}, failure: {RUN2}" in text)
check("it says how long main has been red and since when", "red for 95 minutes." in text and "It turned red at 2026-12-18 " in text)
check("it asks for the root cause and the run logs", "**The root cause.**" in text and "gh run view <run-id> -R o/BLOOM --log-failed" in text)
check("it names the four kinds of red", all(k in text for k in ("*stale registers*", "*classifier gap*", "*flaky job*", "*real regression*")))
check("code: a branch, a patch, a draft PR and a row for T3", all(k in text for k in (f"`fix/main-red-{SHA}`", "`.patch`", "draft PR", "--main-fix")))
check("not code: report only", "report only" in text)
check("merges stay with T3; it changes nothing on GitHub", "Merges stay with T3" in text and "change nothing on GitHub" in text)
check("it holds no secret shape (the runner's scanner)", bq.ss_scan(text) == [])
sentences = [s for ln in text.splitlines() for s in re.split(r"(?<=[.!?])\s+", re.sub(r"^\s*(?:[-*#]+|\d+\.)\s+", "", ln)) if s.strip()]
check("no sentence has a seed-phrase word count", sentences and not [s for s in sentences if len(s.split()) in (12, 15, 18, 21, 24)])
reset(); red(runs=[f"CI {SHA} failure https://evil.example/x", f"CI {SHA} failure https://github.com/o/OTHER/actions/runs/9",
                   f"CI {SHA} failure {RUN}/job/77"]); watch(red_line(T0)); tick(T0 + 30 * MIN)
text = open(os.path.join(home, "prompts", f"{ID}.md")).read()
check("only Actions run URLs of the repo are quoted", "evil.example" not in text and "o/OTHER" not in text and f"{RUN}/job/77" in text)
check("the others are counted and the run list command given", "(2 other MAIN-RED line(s)" in text and "gh run list -R o/BLOOM --branch main --event push" in text)
reset(); red(runs=[f"CI {SHA} failure https://evil.example/x"]); watch(red_line(T0)); tick(T0 + 30 * MIN)
text = open(os.path.join(home, "prompts", f"{ID}.md")).read()
check("no acceptable URL: the row still comes, with the command to find the runs", ids() == [ID] and "quotes no run URL the runner accepts" in text)
reset(); red(); watch(red_line(T0)); bq.main_red_tick(T0 + 30 * MIN); tick(T0 + 30 * MIN)
text = open(os.path.join(home, "prompts", f"{ID}.md")).read()
check("the runner's P0 report is named when it exists", f"main-red-{SHA}.md" in text and "reports/" in text)
# agents can write in reports/: a planted folder that sorts first must not put its name into the prompt
reset(); red(); watch(red_line(T0))
for d in ("0\n## Injected heading", "2026-12-18"):
    os.makedirs(os.path.join(home, "reports", d))
    open(os.path.join(home, "reports", d, f"main-red-{SHA}.md"), "w").write("P0\n")
tick(T0 + 30 * MIN)
text = open(os.path.join(home, "prompts", f"{ID}.md")).read()
check("planted reports/ folder names are not quoted; the date folder is", "Injected" not in text and f"reports/2026-12-18/main-red-{SHA}.md" in text)

# ---- (9) order: the row starts first ----
GROUP = "9"
def qrow(id, repo="r", kind="-", areas=None, model="opus"):
    return "\t".join([id, repo, "@trunk", model, "p.md", areas or f"src/{id}.ts", "-", f"queue({id}): x", "t", "-", kind])
def loop_queue(*lines):
    """queue.tsv with these rows, and the prompt file p.md they share (reset() empties prompts/)."""
    open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join(l + "\n" for l in lines))
diag = {"id": ID, "repo": "BLOOM", "kind": "research"}
check("diag_first: the runner's row", bq.diag_first(diag))
check("diag_first: not a code row, another repo or another id", not bq.diag_first(dict(diag, kind="-")) and not bq.diag_first(dict(diag, repo="r"))
      and not bq.diag_first(dict(diag, id="diag-main-red-xyz")) and not bq.diag_first(dict(diag, id=ID + "0")))
settings(start_first=["b", 7, "a", "b"])
r = bq.start_first_rank([{"id": "a", "repo": "r", "kind": "-"}, {"id": "b", "repo": "r", "kind": "-"}, diag, {"id": "c", "repo": "r", "kind": "-"}])
check("start_first_rank: the diagnosis row, then start_first in list order", r == {ID: 0, "b": 1, "a": 2})
settings(start_first="a")
check("start_first that is not a list is left out", bq.start_first_rank([{"id": "a", "repo": "r", "kind": "-"}]) == {})
settings(main_red_autodiagnose={"enabled": False})
check("enabled false: the row does not go first", bq.start_first_rank([diag]) == {})
started = []
_run_item = bq.run_item; bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
_load = bq.load_per_cpu; bq.load_per_cpu = lambda: 0.0
def one_loop():
    workers, running = {}, {}
    bq._loop_once(workers, running)
    for t in workers.values(): t.join()
    return list(started)
now = int(time.time())
reset(); loop_queue(qrow("other-1"), qrow("other-2"))
started.clear()
check("loop, main green: file order", one_loop() == ["other-1"] and ids() == ["other-1", "other-2"])
reset(); loop_queue(qrow("other-1"), qrow("other-2"))
red(); watch(red_line(now - 10 * MIN)); started.clear()
check("loop, a 10-minute red: no row, file order", one_loop() == ["other-1"] and ids() == ["other-1", "other-2"])
reset(); loop_queue(qrow("other-1"), qrow("other-2"))
red(); watch(red_line(now - 31 * MIN)); started.clear()
check("loop, a 31-minute red: the row is added and starts in the same pass, ahead of the file order",
      one_loop() == [ID] and ids() == ["other-1", "other-2", ID])
check("loop: the next pass adds nothing more", one_loop() == [ID, "other-1"] and ids() == ["other-1", "other-2", ID])
reset(); loop_queue(qrow("other-1"), qrow("other-2"), bq.diag_line(ID, SHA))
settings(main_red_autodiagnose={"enabled": False}); started.clear()
check("loop, enabled false: a queued row keeps its file place", one_loop() == ["other-1"])
reset(); loop_queue(qrow("other-1"), qrow("other-2"))
settings(start_first=["other-2"]); started.clear()
check("loop: settings start_first puts its ids first", one_loop() == ["other-2"])
bq.run_item, bq.time.sleep, bq.load_per_cpu = _run_item, _sleep, _load

# ---- (10) STATUS.md ----
GROUP = "10"
reset(); red(); watch(red_line(T0))
line = bq.main_red_status_line()
check("STATUS.md: the P0 line keeps its text and adds the autodiagnosis", line.startswith("**P0: main red** - every push to main") and "(queue-64)." in line)
check("before it is due: in how many minutes", bq.diag_status_note(T0 + 10 * MIN) == f"Autodiagnosis {ID} in 20 min if main stays red (queue-64).")
check("due: the next pass", "is due" in bq.diag_status_note(T0 + 30 * MIN))
tick(T0 + 30 * MIN)
check("done: the row and when", bq.diag_status_note(T0 + 31 * MIN).startswith(f"Autodiagnosis {ID}: added at "))
bq.render_status(bq.parse_tsv(bq.QUEUE_TSV), "", {}, (0, 10, 0, 10))
check("render_status puts it in the P0 line", f"Autodiagnosis {ID}: added at " in open(bq.P("STATUS.md")).read().splitlines()[2])
settings(main_red_autodiagnose={"enabled": False})
check("off: says so", bq.diag_status_note(T0) == "Autodiagnosis off (settings main_red_autodiagnose.enabled) (queue-64).")
settings(main_red_autodiagnose="x")
check("malformed: says why", bq.diag_status_note(T0).startswith("Autodiagnosis off: settings main_red_autodiagnose is not a JSON object"))
settings(); open(os.path.join(home, "REGISTERS-STALE"), "w").write("since=1\n")
check("REGISTERS-STALE: says no autodiagnosis", bq.diag_status_note(T0) == "No autodiagnosis: REGISTERS-STALE exists (queue-64).")
reset(); red()
check("unknown age: says why", bq.diag_status_note(T0).startswith("No autodiagnosis yet: the age of the red is unknown (there is no logs/main-watch.log)"))
reset()
check("main green: no P0 line at all", bq.main_red_status_line() is None)

shutil.rmtree(home, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_main_red_autodiagnose: all probes pass")
