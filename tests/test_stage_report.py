"""queue-57-stage-cost-report (T3 audit of 16 Dec 2026): `bqueue stages`, the daily per-stage timing and cost report. Run it with:
python3 -I tests/test_stage_report.py

Probes, in a scratch BQ_HOME with a synthetic logs/runner.log (and rotated copies), state/<id>/pr-closed-at files and a
costs/all.tsv. All offline: no gh, no network and no sleep. TZ is pinned to the CET/CEST rules, so that every machine gets
the same local days:
 (1) a hand-computed day of ten items: n, median, p90 (nearest rank) and max per stage, and the five slowest;
 (2) missing stages: two items never merged and five have no clean review yet; each one counts only in the stages it has;
 (3) a resumed item (two "claimed and started" lines): the first one counts; so does the clean line after the last fix round;
 (4) the window: --since is inclusive and cuts by the end of the stage. A stage across midnight counts on the day it ends,
     with its full length. A merge time in UTC lands on its local day, and a stage across the October clock change keeps its
     true length;
 (5) the lines read: the rotated runner.log.N files, oldest first, and no other file. Lookalike lines are not read.
     A line with an impossible time is skipped and counted. A stage that ends before its start is listed, not counted;
 (6) costs: runs and exact sums per stage and per effort, their share of the total, unpriced and unreadable rows, and the
     window;
 (7) the command: the text tables; --json is valid JSON and equals the report; a bad --day or --since exits with status two;
 (8) read-only: no file in the home changes; no process, gh call or socket, and no file opened to write;
 (9) `bqueue add` and `bqueue release` log the queue-add line that starts the lane wait; `bqueue add --hold` logs none."""
import os, sys, time, json, tempfile, importlib.util, subprocess, hashlib, io, contextlib, argparse, builtins, socket, shutil, datetime
os.environ["TZ"] = "CET-1CEST,M3.5.0,M10.5.0/3"; time.tzset()   # the runner host's rules (Europe/Berlin), with no tzdata needed
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BQ = os.path.join(ROOT, "bqueue.py")
home = tempfile.mkdtemp(prefix="bqstages-")
for d in ("state", "prompts", "logs", "costs"): os.makedirs(os.path.join(home, d))
json.dump({"plan_gate_add": "warn"}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json"); json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX)
spec = importlib.util.spec_from_file_location("bq", BQ)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
GROUP = "0"   # probe group of the docstring list, set before each group; a failed title is printed after it
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")
if not hasattr(bq, "stage_report"):
    print("FAIL: bqueue has no stage_report (the queue-57 `bqueue stages` report)"); sys.exit(1)

# ---- the synthetic logs: three runner.log files (2 is the oldest) and decoys the report must not read ----
OLD2, OLD1, CUR = [], [], []
def L(where, stamp, id, msg): where.append(f"{stamp} {id}: {msg}")
def T(day, minutes, zone="CET"):
    """`day` at 08:00 plus `minutes`, as the local time log() writes."""
    return (datetime.datetime.fromisoformat(day + " 08:00:00") + datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S") + " " + zone
U = lambda n: f"https://github.com/o/r/pull/{n}"
SHA = "abcd1234"   # the head sha prefix the runner logs (eight characters)
FREE = "ready: waiting for a free claude lane (6 in use)"   # status.py's wait reason when every lane of the pool is busy
def closed(id, utc): os.makedirs(os.path.join(home, "state", id), exist_ok=True); open(os.path.join(home, "state", id, "pr-closed-at"), "w").write(utc + "\n")
def utc_of(stamp, minutes=0):
    """GitHub's closedAt for a CET log time plus `minutes` (CET is UTC+1 in December)."""
    t = datetime.datetime.fromisoformat(stamp[:19]) + datetime.timedelta(minutes=minutes) - datetime.timedelta(hours=1)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")

# (1) the hand-computed day, 2026-12-16: each item q<i> waits from 08:00, is claimed at 08:0<i> and opens its draft PR IMPL[i] min later
D = "2026-12-16"
IMPL = [30, 10, 20, 50, 40, 60, 90, 70, 80, 100]   # implement: sorted 10..100 -> median 55, p90 (rank 9 of 10) 90, max 100
REVIEW = [5, 15, 25, 35, 45]                       # review until clean, q01-q05 only: median 25, p90 45 (the rank 5 of 5), max 45
CI = [0, 12, 30, 7]                                # CI wait, q01-q04 only: sorted 0, 7, 12, 30, so median 9.5 and p90 (rank 4) 30
MERGE = [20, 40]                                   # ready -> merged: q01 and q02 only (q03, q04 never merged)
for i in range(1, 11):
    id = f"q{i:02d}"; claim = i; pr = claim + IMPL[i - 1]
    L(OLD2, T(D, 0), id, f"waiting - {FREE}")       # lane wait: i min
    L(OLD1, T(D, claim), id, "claimed and started (claude pool)")
    L(CUR, T(D, pr), id, f"draft PR {U(i)}")
    if i > 5: continue
    clean = pr + REVIEW[i - 1]
    if i == 1:   # marked ready and labelled in the same second, so the CI wait is 0
        L(CUR, T(D, clean), id, f"PR marked ready for review {U(i)}")
        L(CUR, T(D, clean), id, f"merge label -> ready-to-merge on {U(i)}")
        L(CUR, T(D, clean + 1), id, "continuing at review round 1 (1 of 2 fix round(s) used); fix round 1 was in progress")   # no fix line
        L(CUR, T(D, clean + 2), id, "queue-56: full CI run 5 on abcd1234 failed only on the stale aggregate registers; merged origin/main "
                                    "(0123abcd) into queue/q01 once and pushed 89abcdef; the new head needs a clean review and its own full CI run")   # a main merge into the branch, no PR merge
        closed(id, utc_of(T(D, clean), MERGE[0]))
        continue
    if i == 2:   # marks before the last fix round do not count: the clean line is the first one after "fix round 2 of 2"
        L(CUR, T(D, pr + 2), id, f"PR marked ready for review {U(i)}")
        L(CUR, T(D, pr + 4), id, "fix round 1 of 2 (blocking=1 high=0)")
        L(CUR, T(D, pr + 6), id, f"merge label -> ready-to-merge on {U(i)}")
        L(CUR, T(D, pr + 8), id, "fix round 2 of 2 (blocking=0 high=1)")
    L(CUR, T(D, clean), id, f"PR marked ready for review {U(i)} (trunk mode: this starts the one full CI run of abcd1234)")
    L(CUR, T(D, clean), id, f"full CI requested on {U(i)} head {SHA} by the ready-to-merge step (trunk mode; reviews clean on this head; queue-30)")
    if i == 5:   # no ready-to-merge yet: CI wait and ready -> merged stay missing
        L(CUR, T(D, clean + 3), id, f"merge label -> in-progress on {U(i)}")
        continue
    L(CUR, T(D, clean + 1), id, f"merge-label edit failed on {U(i)}: HTTP 502")
    L(CUR, T(D, clean + 2), id, f"gh pr ready failed on {U(i)}: timeout")
    L(CUR, T(D, clean + CI[i - 1]), id, f"merge label -> ready-to-merge on {U(i)}")
    if i == 2: closed(id, utc_of(T(D, clean + CI[i - 1]), MERGE[1]))

# (3)/(4)/(9) 2026-12-15: a resumed item, a wait across midnight, queue-add lines, two lines of one second in two files
E = "2026-12-15"
L(OLD2, f"{E} 09:00:00 CET", "r1", "waiting - areas overlap open PR #12 (packages/a/x.ts)")
L(OLD2, f"{E} 09:10:00 CET", "r1", "claimed and started (claude pool)")                   # the first claim: it counts
L(OLD1, f"{E} 09:50:00 CET", "r1", f"waiting - {FREE}")   # after the restart
L(OLD1, f"{E} 09:55:00 CET", "r1", "claimed and started (claude pool)")                   # the resume: not the start
L(CUR, f"{E} 10:40:00 CET", "r1", f"draft PR {U(31)}")                                    # implement 90 min, lane wait 10 min
L(OLD2, "2026-12-14 23:50:00 CET", "m1", "waiting - depends on r1: PR not merged yet")
L(OLD2, f"{E} 00:20:00 CET", "m1", "claimed and started (opencode pool)")                 # lane wait 30 min, on 15 Dec only
L(OLD2, f"{E} 11:00:00 CET", "a1", "queued by bqueue add")
L(OLD2, f"{E} 11:01:00 CET", "a1", f"waiting - {FREE}")
L(OLD2, f"{E} 11:05:00 CET", "a1", "claimed and started (claude pool)")                   # lane wait 5 min, from the add line
L(OLD2, f"{E} 11:00:00 CET", "a2", "queued by bqueue release")
L(OLD2, f"{E} 11:01:00 CET", "a2", "claimed and started (claude pool)")                   # claimed at once, no waiting line: 1 min
L(OLD2, f"{E} 12:00:00 CET", "o1", f"waiting - {FREE}")   # last line of runner.log.2 ...
L(OLD1, f"{E} 12:00:00 CET", "o1", "claimed and started (claude pool)")                   # ... first of runner.log.1, same second: 0 s
OLD2.append(OLD2.pop(next(n for n, x in enumerate(OLD2) if x.startswith(f"{E} 12:00:00 CET o1:"))))
OLD1.insert(0, OLD1.pop(next(n for n, x in enumerate(OLD1) if x.startswith(f"{E} 12:00:00 CET o1:"))))
# (4) October clock change: 02:50 CEST, then 02:10 CET is 20 minutes later (the wall clock went back an hour)
L(CUR, "2026-10-25 02:50:00 CEST", "d1", "claimed and started (claude pool)")
L(CUR, "2026-10-25 02:10:00 CET", "d1", f"draft PR {U(41)}")
# (4)/(5) UTC merge times, a merge before its label, a closedAt with no zone or no time
L(CUR, "2026-12-20 23:30:00 CET", "z1", f"merge label -> ready-to-merge on {U(51)}"); closed("z1", "2026-12-20T22:59:00Z")   # 23:59 CET
L(CUR, "2026-12-20 23:30:00 CET", "z2", f"merge label -> ready-to-merge on {U(52)}"); closed("z2", "2026-12-20T23:00:30Z")   # 00:00:30 CET, 21 Dec
L(CUR, "2026-12-21 10:00:00 CET", "n1", f"merge label -> ready-to-merge on {U(53)}"); closed("n1", "2026-12-21T08:00:00Z")   # 09:00 CET: before
L(CUR, "2026-12-21 11:00:00 CET", "n2", f"merge label -> ready-to-merge on {U(54)}"); closed("n2", "not a time")
L(CUR, "2026-12-21 11:00:00 CET", "n3", f"merge label -> ready-to-merge on {U(55)}"); closed("n3", "2026-12-21T12:00:00")   # no zone
closed("q05", "2026-12-16T10:00:00Z")   # q05 was never labelled ready-to-merge: a close time alone makes no merge stage
# (4) zones: a numeric offset and UTC. A name not in the table is read in the host's zone (CET here).
L(CUR, "2026-12-22 10:00:00 +01", "u1", "claimed and started (claude pool)")
L(CUR, "2026-12-22 09:30:00 UTC", "u1", f"draft PR {U(61)}")                              # 10:30 +01: 30 min
L(CUR, "2026-12-22 11:00:00 XYZ", "u2", "claimed and started (claude pool)")             # host zone: 10:00 UTC
L(CUR, "2026-12-22 10:30:00 UTC", "u2", f"draft PR {U(62)}")                              # 30 min (read as UTC it would be -30)
# (7) 87 s is 1.45 min: half-up rounding shows 1.5; float formatting prints 1.4
L(CUR, "2026-12-24 10:00:00 CET", "k1", "claimed and started (claude pool)")
L(CUR, "2026-12-24 10:01:27 CET", "k1", f"draft PR {U(71)}")
# (5) times that are not real ones, and a line that only continues the one before (no time): never read
L(CUR, "2026-02-30 10:00:00 CET", "q99", "claimed and started (claude pool)")
L(CUR, f"{D} 24:00:00 CET", "q98", "claimed and started (claude pool)")
CUR.append("zz: claimed and started (claude pool)")
LOGS = os.path.join(home, "logs")
for name, lines in (("runner.log.2", OLD2), ("runner.log.1", OLD1), ("runner.log", CUR)):
    open(os.path.join(LOGS, name), "w").write("\n".join(lines) + "\n")
DECOY = "".join(f"{D} 07:00:00 CET {i}: claimed and started (claude pool)\n" for i in ("q01", "q11"))
for name in ("runner-tmux.log", "runner.log.bak", "runner.log.1.gz"): open(os.path.join(LOGS, name), "w").write(DECOY)
open(os.path.join(LOGS, "runner.log.lock"), "w").close()
os.makedirs(os.path.join(LOGS, "q01")); open(os.path.join(LOGS, "q01", "implement.json"), "w").write(DECOY)

# ---- costs/all.tsv (COST_COLS); 2026-12-16 from 08:00: 16 runs, 7 unpriced, $10.00 ----
HEAD = "time\titem\tphase\tmodel\tinput\toutput\tcache_read\tcost_usd\teffort\tpool"
def C(stamp, id, phase, cost, effort, model="opus", pool="claude"): return "\t".join([stamp, id, phase, model, "10", "20", "30", cost, effort, pool])
COST = [HEAD,
        C(f"{D} 08:10 CET", "q01", "implement", "0.1", "high"), C(f"{D} 08:20 CET", "q02", "implement", "0.2", "high"),
        C(f"{D} 09:00 CET", "q03", "implement", "3.65", "xhigh"),
        C(f"{D} 09:10 CET", "q01", "review0", "1.5", "high"), C(f"{D} 09:12 CET", "q01", "review0b", "0.5", "high"),
        C(f"{D} 09:15 CET", "q01", "review0-r2", "", "high", "opencode-go/gemini-4-argon", "opencode"),   # OpenCode: unpriced
        C(f"{D} 09:20 CET", "q02", "review1-r2b", "1.0", "-"),
        C(f"{D} 09:30 CET", "q02", "fix1", "2.0", "high"), C(f"{D} 09:40 CET", "res1", "research", "1.0", "high"),
        C(f"{D} 09:50 CET", "q04", "review0", "abc", "high"),
        C(f"{D} 10:00 CET", "q08", "fix2", "NaN", "high"), C(f"{D} 10:01 CET", "q08", "fix2", "inf", "high"),
        C(f"{D} 10:02 CET", "q08", "fix2", "-1", "high"), C(f"{D} 10:03 CET", "q08", "fix2", "1e400", "high"),
        C(f"{D} 10:04 CET", "q08", "fix2", "0." + "0" * 30 + "1", "high"),
        HEAD,   # an upgraded header line in the middle of the file is no row
        "\t".join([f"{D} 10:05 CET", "q09", "implement", "opus", "1", "2", "3", "0.05"]),   # a row from before queue-03: no effort, no pool
        C("2026-12-15 23:59 CET", "q05", "implement", "9.99", "high"),                   # another day
        C(f"{D} 07:59 CET", "q06", "implement", "5.00", "high"),                         # before --since 08:00
        C("yesterday", "q07", "implement", "1.00", "high"),                              # no readable time: on no day
        C("2026-12-23 08:00 CET", "h1", "implement", "0.01", "high"), C("2026-12-23 08:01 CET", "h1", "review0", "0.005", "high"),
        C("2026-12-23 08:02 CET", "h1", "fix1", "3.985", "high")]
open(os.path.join(home, "costs", "all.tsv"), "w").write("\n".join(COST) + "\n")

def rep(day, since=None): return bq.stage_report(day, since)
def stage(r, k): return next(s for s in r["stages"] if s["stage"] == k)
def item(r, id): return next((x["stages_s"] for x in r["items"] if x["item"] == id), {})
def cost(c, k): return next(s for s in c["stages"] if s["stage"] == k)   # c: a report's "costs"
def effort(c, k, e): return next((x for x in cost(c, k)["efforts"] if x["effort"] == e), {})
M = 60

# ---- (1) the hand-computed day ----
r = rep(D)
st = {k: {x: stage(r, k)[x] for x in ("n", "median_s", "p90_s", "max_s")} for k in bq.STAGE_KEYS}
GROUP = "1"
check("lane wait of 1..10 min: n 10, median 5.5, p90 9 (nearest rank, the 9th of 10, not the max), max 10",
      st["lane_wait"] == {"n": 10, "median_s": 330, "p90_s": 9 * M, "max_s": 10 * M})
check("implement: n 10, median 55, p90 90, max 100", st["implement"] == {"n": 10, "median_s": 55 * M, "p90_s": 90 * M, "max_s": 100 * M})
check("review until clean: n is 5, the median 25, p90 45, max 45", st["review_until_clean"] == {"n": 5, "median_s": 25 * M, "p90_s": 45 * M, "max_s": 45 * M})
check("CI wait: 0, 7, 12, 30 min -> median 9.5, the mean of the middle two; p90 and max 30",
      st["ci_wait"] == {"n": 4, "median_s": 570, "p90_s": 30 * M, "max_s": 30 * M})
check("ready -> merged: 20 and 40 min -> median 30, p90 is 40", st["ready_merged"] == {"n": 2, "median_s": 30 * M, "p90_s": 40 * M, "max_s": 40 * M})
check("minutes as the table shows them", [stage(r, k)["median_min"] for k in bq.STAGE_KEYS] == [5.5, 55.0, 25.0, 9.5, 30.0]
      and stage(r, "ci_wait")["p90_min"] == 30.0)
check("slowest items first, by the total of their counted stages",
      [(x["item"], x["total_s"]) for x in r["items"][:5]] == [("q10", 110 * M), ("q07", 97 * M), ("q04", 96 * M), ("q05", 90 * M), ("q09", 89 * M)])
check("only this day's ten items", sorted(x["item"] for x in r["items"]) == [f"q{i:02d}" for i in range(1, 11)])
check("p90 nearest rank, in integers: n 20 gives rank 18, and n 1 the one value", bq.stage_stats(list(range(1, 21)))["p90_s"] == 18
      and bq.stage_stats([7]) == {"n": 1, "median_s": 7, "p90_s": 7, "max_s": 7} and bq.stage_stats(list(range(1, 12)))["p90_s"] == 10)
check("no stage: n 0 and no numbers", bq.stage_stats([]) == {"n": 0, "median_s": None, "p90_s": None, "max_s": None})

# ---- (2) missing stages ----
GROUP = "2"
check("never merged: q03, q04 have no ready -> merged stage",
      item(r, "q03") == {"lane_wait": 3 * M, "implement": 20 * M, "review_until_clean": 25 * M, "ci_wait": 30 * M, "ready_merged": None}
      and item(r, "q04")["ready_merged"] is None and item(r, "q04")["ci_wait"] == 7 * M)
check("no ready-to-merge yet: q05 counts only lane wait, implement and review, as its in-progress label is no ready line",
      item(r, "q05") == {"lane_wait": 5 * M, "implement": 40 * M, "review_until_clean": 45 * M, "ci_wait": None, "ready_merged": None})
check("no clean review yet: q06 has a lane wait and implement, nothing more",
      item(r, "q06") == {"lane_wait": 6 * M, "implement": 60 * M, "review_until_clean": None, "ci_wait": None, "ready_merged": None})
check("merged: q01 and q02, and q01 marked ready and labelled in the same second (CI wait 0)",
      item(r, "q01") == {"lane_wait": 1 * M, "implement": 30 * M, "review_until_clean": 5 * M, "ci_wait": 0, "ready_merged": 20 * M}
      and item(r, "q02") == {"lane_wait": 2 * M, "implement": 10 * M, "review_until_clean": 15 * M, "ci_wait": 12 * M, "ready_merged": 40 * M})

# ---- (3) a resumed item; a clean line only counts after the last fix round ----
r15 = rep(E)
GROUP = "3"
check("resumed: the first claim starts the implement stage (90 min, not 45) and ends the lane wait (10 min)",
      item(r15, "r1") == {"lane_wait": 10 * M, "implement": 90 * M, "review_until_clean": None, "ci_wait": None, "ready_merged": None})
check("q02: marks before fix round 2 are not the clean review (15 min), and the label before it is not the CI end (12 min)",
      item(r, "q02")["review_until_clean"] == 15 * M and item(r, "q02")["ci_wait"] == 12 * M)

# ---- (4) the window ----
r8 = rep(D, "08:06")
GROUP = "4"
check("--since cuts by the stage's end and keeps a claim at exactly 08:06:00 (q06..q10)",
      {k: stage(r8, "lane_wait")[k] for k in ("n", "median_s", "p90_s", "max_s")} == {"n": 5, "median_s": 8 * M, "p90_s": 10 * M, "max_s": 10 * M}
      and item(r8, "q05")["lane_wait"] is None and item(r8, "q06")["lane_wait"] == 6 * M)
check("--since keeps a stage that starts before it (every draft PR is after 08:06)", stage(r8, "implement")["n"] == 10)
check("a queue-add line starts the lane wait (a1 5 min, a2 1 min); m1 waits 30 min across midnight",
      item(r15, "a1")["lane_wait"] == 5 * M and item(r15, "a2")["lane_wait"] == 1 * M and item(r15, "m1")["lane_wait"] == 30 * M)
check("the lane waits of 15 Dec: 0, 1, 5, 10 and 30 min",
      {k: stage(r15, "lane_wait")[k] for k in ("n", "median_s", "p90_s", "max_s")} == {"n": 5, "median_s": 5 * M, "p90_s": 30 * M, "max_s": 30 * M})
check("a stage counts once, on its end day, so m1 is not in the 14 Dec report", not item(rep("2026-12-14"), "m1") and rep("2026-12-14")["items"] == [])
check("the October clock change: from 02:50 CEST to 02:10 CET is 20 minutes", item(rep("2026-10-25"), "d1").get("implement") == 20 * M)
r20, r21 = rep("2026-12-20"), rep("2026-12-21")
check("a UTC merge time lands on the local day: z1 23:59 CET on 20 Dec (29 min), z2 00:00:30 CET on 21 Dec (30.5 min)",
      item(r20, "z1")["ready_merged"] == 29 * M and item(r20, "z2")["ready_merged"] is None and item(r21, "z2")["ready_merged"] == 30 * M + 30)
check("a ready line is its own clean line: CI wait 0 for z1, z2", item(r20, "z1")["ci_wait"] == 0 and item(r20, "z2")["ci_wait"] == 0)
check("zones: +01 and UTC are exact (30 min); an unknown name is read in the host's zone (30 min)",
      item(rep("2026-12-22"), "u1").get("implement") == 30 * M and item(rep("2026-12-22"), "u2").get("implement") == 30 * M)
p = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from bqlib.cli import stage_epoch as e; "
                    "print(e('2026-10-25', '03:10:00', 'EET') - e('2026-10-25', '03:30:00', 'EEST'))", ROOT],
                   capture_output=True, text=True, timeout=120, env=dict(os.environ, TZ="EET-2EEST,M3.5.0/3,M10.5.0/4"))
check(f"a host zone the table does not know (EET/EEST): its DST name places the repeated hour, 03:30 EEST to 03:10 EET is 40 min; "
      f"stderr: {p.stderr.strip()[-160:]}", p.returncode == 0 and p.stdout.strip() == "2400")

# ---- (5) the lines read ----
GROUP = "5"
check("the rotated files and runner.log are read, oldest first; other files are not", r["logs"] == ["logs/runner.log.2", "logs/runner.log.1", "logs/runner.log"])
check("lines of one second in two files keep their order: o1 waited 0 s", item(r15, "o1").get("lane_wait") == 0)
check("decoy files are not read (no q11, and no claim of q01 at 07:00)", not item(r, "q11") and item(r, "q01")["lane_wait"] == 1 * M)
check("an impossible time is skipped and counted", r["unreadable_log_times"] == 2 and not item(r, "q98"))
ev, bad = bq.stage_events(bq.stage_log_files())
check("a continuation line with no time is no event", "zz" not in ev and bad == 2)
check("lookalikes are not boundary lines: in-progress label, failed edits, continuing at review round, a main merge, full CI requested",
      sorted({k for _, _, k, _ in ev["q01"]}) == ["claim", "marked", "pr", "ready", "waiting"]
      and [k for _, _, k, _ in sorted(ev["q05"])].count("ready") == 0
      and [k for _, _, k, _ in sorted(ev["q04"])] == ["waiting", "claim", "pr", "marked", "ready"])
check("a merge before the ready label is not counted but listed; a closedAt with no zone or no time is no merge",
      r21["skipped"] == [{"item": "n1", "stage": "ready_merged", "seconds": -3600}] and stage(r21, "ready_merged")["n"] == 1
      and item(r21, "n2").get("ready_merged") is None and item(r21, "n3").get("ready_merged") is None)
check("q05 has a close time but no ready label, so no merge stage", item(r, "q05")["ready_merged"] is None)
check("stage_merged_at never looks up a name that is not plain", bq.stage_merged_at("a..b") is None and bq.stage_merged_at("../x") is None)

# ---- (6) costs ----
c8 = rep(D, "08:00")["costs"]
GROUP = "6"
check("totals from 08:00: 16 runs, 7 unpriced, exactly $10.00 (two rows lie outside the window; one has no readable time)",
      (c8["runs"], c8["unpriced"], c8["cost_usd"], c8["share_pct"]) == (16, 7, "10.00", "100.0"))
check("per stage: runs, unpriced, the exact sum and its share of the total",
      [(s["stage"], s["runs"], s["unpriced"], s["cost_usd"], s["share_pct"]) for s in c8["stages"]]
      == [("implement", 4, 0, "4.00", "40.0"), ("review", 3, 1, "2.0", "20.0"), ("review-r", 2, 1, "1.0", "10.0"),
          ("fix", 6, 5, "2.0", "20.0"), ("other", 1, 0, "1.0", "10.0")])
check("split by effort, where 0.1 + 0.2 sums to exactly 0.3 (Decimal, not float)",
      effort(c8, "implement", "high") == {"effort": "high", "runs": 2, "unpriced": 0, "cost_usd": "0.3", "share_pct": "3.0"}
      and effort(c8, "implement", "xhigh")["cost_usd"] == "3.65" and effort(c8, "implement", "(none)")["cost_usd"] == "0.05"
      and [e["effort"] for e in cost(c8, "implement")["efforts"]] == ["xhigh", "high", "(none)"])
check("review-r is reviewer 2 (OpenCode is unpriced; the b verdict retry is counted), and review0b is review",
      effort(c8, "review-r", "high") == {"effort": "high", "runs": 1, "unpriced": 1, "cost_usd": "0", "share_pct": "0.0"}
      and effort(c8, "review-r", "-")["cost_usd"] == "1.0" and effort(c8, "review", "high")["runs"] == 3)
check("an unreadable cost_usd (abc, NaN, inf, -1, 1e400, 31 decimals) is unpriced and counted, never summed",
      c8["unreadable_cost"] == 6 and cost(c8, "fix")["cost_usd"] == "2.0" and c8["unreadable_time"] == 1)
c0 = rep(D)["costs"]
check("without --since the 07:59 row counts too", (c0["runs"], c0["cost_usd"], cost(c0, "implement")["runs"]) == (17, "15.00", 5))
check("cost stages of a run_agent tag", [bq.stage_cost_key(p) for p in ("implement", "review0", "review12b", "review0-r2", "review3-r4b", "fix10", "research", "implementx", "")]
      == ["implement", "review", "review", "review-r", "review-r", "fix", "other", "other", "other"])
c23 = rep("2026-12-23")["costs"]
check("shares round half up to 0.1 (0.25 -> 0.3)", cost(c23, "implement")["share_pct"] == "0.3" and cost(c23, "fix")["share_pct"] == "99.6")
check("no priced run: no share, never a division by zero", bq.stage_money({"runs": 2, "unpriced": 2, "cost": bq.decimal.Decimal(0)}, bq.decimal.Decimal(0))
      == {"runs": 2, "unpriced": 2, "cost_usd": "0", "share_pct": None})
check("a day with no cost row: all zero", rep("2026-01-01")["costs"]["runs"] == 0 and rep("2026-01-01")["costs"]["share_pct"] is None)

# ---- (8) read-only, in process: no write, process, gh call or socket ----
def snap():
    out = {}
    for dp, dn, fn in os.walk(home):
        for d in dn: out[os.path.relpath(os.path.join(dp, d), home) + "/"] = None
        for f in fn:
            p = os.path.join(dp, f); s = os.stat(p)
            out[os.path.relpath(p, home)] = (s.st_size, s.st_mtime_ns, hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out
before = snap(); trips = []
def trap(what):
    def f(*a, **k): trips.append(what); raise PermissionError(f"queue-57 probe: {what} during bqueue stages")
    return f
_open, _osopen = builtins.open, os.open
def ro_open(file, mode="r", *a, **k):
    if any(x in mode for x in "wax+"): trips.append(f"open {file} {mode}"); raise PermissionError("write")
    return _open(file, mode, *a, **k)
def ro_osopen(path, flags, *a, **k):
    if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC): trips.append(f"os.open {path}"); raise PermissionError("write")
    return _osopen(path, flags, *a, **k)
saved = [(subprocess, "Popen"), (os, "system"), (os, "makedirs"), (os, "mkdir"), (os, "replace"), (os, "rename"), (os, "remove"),
         (os, "unlink"), (socket.socket, "connect"), (socket, "getaddrinfo"), (shutil, "copy")]
orig = [getattr(o, n) for o, n in saved]; _sh = bq.sh
outs = {}
try:
    for o, n in saved: setattr(o, n, trap(n))
    builtins.open, os.open = ro_open, ro_osopen
    bq.sh = trap("sh (gh)")
    for js in (False, True):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): bq.cmd_stages(argparse.Namespace(day=D, since=None, json=js))
        outs[js] = buf.getvalue()
finally:
    builtins.open, os.open = _open, _osopen
    for (o, n), v in zip(saved, orig): setattr(o, n, v)
    bq.sh = _sh
GROUP = "8"
check(f"bqueue stages wrote nothing and ran no process, gh call or socket; trips: {trips}", trips == [] and outs.get(False) and outs.get(True))
check("nothing in the home changed", snap() == before)

# ---- (7) the command ----
GROUP = "7"
txt = outs.get(False) or ""
for want in ("# bqueue stages: 2026-12-16 from 00:00 (read-only)", "stage\tn\tmedian\tp90\tmax", "lane wait\t10\t5.5\t9.0\t10.0",
             "implement\t10\t55.0\t90.0\t100.0", "review until clean\t5\t25.0\t45.0\t45.0", "CI wait\t4\t9.5\t30.0\t30.0",
             "ready -> merged\t2\t30.0\t40.0\t40.0", "stage\teffort\truns\tunpriced\tcost_usd\tshare", "implement\tall\t5\t0\t9.00\t60.0%",
             "implement\thigh\t3\t0\t5.30\t35.3%", "total\tall\t17\t7\t15.00\t100.0%",
             "item\tlane wait\timplement\treview until clean\tCI wait\tready -> merged\ttotal minutes", "q10\t10.0\t100.0\t-\t-\t-\t110.0",
             "q04\t4.0\t50.0\t35.0\t7.0\t-\t96.0", "q09\t9.0\t80.0\t-\t-\t-\t89.0",
             "not read: 2 runner.log boundary line(s) with an impossible time", "unpriced: 7 run(s) with no cost_usd, never counted as $0",
             "of those, 6 have a cost_usd that is not an amount", "not read: 1 cost row(s) with no readable time, counted over the whole file"):
    check(f"text has: {want}", want in txt.splitlines())
check("text lists exactly the 5 slowest items", sum(1 for x in txt.splitlines() if x.startswith("q")) == 5 and "q03\t" not in txt)
try: J = json.loads(outs.get(True) or "")
except ValueError: J = None
check("--json is valid JSON and equals the report", J is not None and J == json.loads(json.dumps(rep(D))))
t23 = bq.stage_text(rep("2026-12-23"))
check("cents round half up: 0.005 -> 0.01, 3.985 -> 3.99", "review\tall\t1\t0\t0.01\t0.1%" in t23 and "fix\tall\t1\t0\t3.99\t99.6%" in t23)
check("a day with nothing says so", "- none: no stage ended in this window" in bq.stage_text(rep("2026-01-01")))
r24 = rep("2026-12-24")
check("minutes round half up exactly: an 87 s stage is 1.5 min in the table and in the JSON",
      "implement\t1\t1.5\t1.5\t1.5" in bq.stage_text(r24).splitlines() and stage(r24, "implement")["median_min"] == 1.5)
check("exact tenths: 9 s is 0.2 min, 3 s is 0.1, 32.5 s 0.5, 0 s 0.0, and no value stays none",
      [bq.stage_min(s) for s in (9, 3, 32.5, 0, 330, None)] == ["0.2", "0.1", "0.5", "0.0", "5.5", None])
D_ = bq.decimal.Decimal
check("shares from the exact quotient: 1 of 3 is 33.3 and 2 of 3 is 66.7",
      [bq.stage_money({"runs": 1, "unpriced": 0, "cost": D_(x)}, D_(3))["share_pct"] for x in (1, 2)] == ["33.3", "66.7"])
check("the skipped stage is printed", "skipped: n1 ready -> merged ends 3600 s before its start" in bq.stage_text(r21))
fake = tempfile.mkdtemp(prefix="bqstages-bin-"); mark = os.path.join(fake, "gh-called")
open(os.path.join(fake, "gh"), "w").write(f"#!/bin/sh\necho \"$@\" >> {mark}\nexit 1\n"); os.chmod(os.path.join(fake, "gh"), 0o755)
env = {k: v for k, v in os.environ.items() if not k.startswith("BQ_")}
env.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), PATH=fake + os.pathsep + os.environ.get("PATH", ""))
def cli(*args):
    return subprocess.run([sys.executable, "-I", BQ, "stages", *args], capture_output=True, text=True, env=env, cwd=home, timeout=120)
p = cli("--day", D, "--json")
try: PJ = json.loads(p.stdout)
except ValueError: PJ = None
check(f"bqueue.py stages --json: exit 0 and the same report; stderr: {p.stderr.strip()[-200:]}", p.returncode == 0 and PJ == json.loads(json.dumps(rep(D))))
p = cli("--day", D, "--since", "08:06")
check("bqueue.py stages --since exits 0; the title shows the window and the table the cut lane waits",
      p.returncode == 0 and "# bqueue stages: 2026-12-16 from 08:06 (read-only)" in p.stdout and "lane wait\t5\t8.0\t10.0\t10.0" in p.stdout)
for bad_args, why in ((["--day", "2026-02-30"], "not a date"), (["--day", "16-12-2026"], "not a date"), (["--day", "２０２６-12-16"], "not a date"),
                      (["--since", "24:00"], "not a time"), (["--since", "9:00"], "not a time"), (["--since", "08:60"], "not a time"),
                      (["--since", "０８:00"], "not a time")):
    p = cli(*bad_args)
    check(f"{' '.join(bad_args)} exits 2: {why}", p.returncode == 2 and why in p.stderr and not p.stdout)
p = subprocess.run([sys.executable, "-I", BQ, "stages", "--help"], capture_output=True, text=True, env=env, cwd=home, timeout=120)
check("stages --help", p.returncode == 0 and "--since" in p.stdout and "--json" in p.stdout)
GROUP = "8"
check("the command line run called no gh and changed nothing", not os.path.exists(mark) and snap() == before)
check("the report holds no NaN or Infinity (strict JSON)", "NaN" not in (outs.get(True) or "x") and "Infinity" not in (outs.get(True) or "x"))

# ---- (9) `bqueue add` and `bqueue release` write the queue-add line that the report reads ----
bq.REPOS.clear(); bq.REPOS["r"] = {"trunk": "main", "slug": "o/r", "path": "/nonexistent"}
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
src = tempfile.mkdtemp(prefix="bqstages-add-"); open(os.path.join(src, "p.md"), "w").write("x\n")
def rows_tsv(*ids):
    open(os.path.join(src, "rows.tsv"), "w").write("\n".join("\t".join([i, "r", "@trunk", "opus", "p.md", f"packages/{i}/", "-", f"queue({i}): x", "t", "-", "-"])
                                                         for i in ids) + "\n")
    return os.path.join(src, "rows.tsv")
def quiet(f, ns):
    with contextlib.redirect_stdout(io.StringIO()): f(argparse.Namespace(**ns))
quiet(bq.cmd_add, dict(tsv=rows_tsv("new-1", "new-2"), hold=False, plan_override=None))
quiet(bq.cmd_add, dict(tsv=rows_tsv("held-1"), hold=True, plan_override=None))
logtext = open(os.path.join(LOGS, "runner.log")).read()
ev, _ = bq.stage_events(bq.stage_log_files())
GROUP = "9"
check("bqueue add logs one queue-add line per row; it starts the lane wait",
      logtext.count(" new-1: queued by bqueue add\n") == 1 and [k for _, _, k, _ in ev.get("new-1", [])] == ["queued"]
      and [k for _, _, k, _ in ev.get("new-2", [])] == ["queued"])
check("bqueue add --hold logs no queue-add line: a held row is not queued", "held-1" not in ev)
quiet(bq.cmd_release, dict(ids=["held-1"], all=False, group=None, plan_override=None))
ev, _ = bq.stage_events(bq.stage_log_files())
check("bqueue release logs the queue-add line of the released row", [k for _, _, k, _ in ev.get("held-1", [])] == ["queued"]
      and " held-1: queued by bqueue release\n" in open(os.path.join(LOGS, "runner.log")).read())
q = ev["new-1"][0]
b = bq.stage_bounds([q, (q[0] + 60, q[1] + 1, "claim", "x")])
check("a claim one minute after the add and no waiting line: a lane wait of 60 s", b.get("lane_wait") and b["lane_wait"][1][0] - b["lane_wait"][0][0] == 60)

shutil.rmtree(fake, ignore_errors=True); shutil.rmtree(src, ignore_errors=True)
if fails:
    print("FAIL:", *fails, sep="\n  "); print(f"scratch home kept: {home}"); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("test_stage_report: all probes pass")
