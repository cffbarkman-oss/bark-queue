"""P0.5 cold restart: bulk open-PR lists before per-PR gh pr view; historical terminal PRs do not starve poll 1.
Run: python3 -I tests/test_gh_cold_restart.py"""
import os, sys, json, time, tempfile, shutil, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqghcold-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "host_guard": {"enabled": False}, "gh_calls_per_poll": 40, "gh_poll_seconds": 120,
           "label_resync_seconds": 1, "wait_for_processes": [], "claude_slots": 1, "brake_open_prs": 25, "brake_total_prs": 60,
           "pace": {"enabled": False}},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": "/nonexistent", "slug": "cffbarkman-oss/BLOOM", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="", BQ_STUB_SECONDS="0")
os.environ.pop("BQ_DRY", None); os.environ.pop("BQ_FIXTURE_PRS", None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings(); bq.DRY = False
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# 45 historical done/done-blocked BLOOM PRs (more than the 40-call budget) plus one pending row
HIST = [436, 539, 633, 678] + list(range(1000, 1041))
HEADER = bq.HEADER
rows = []
def add_row(id, status=None, pr=None):
    rec = {"id": id, "repo": "BLOOM", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "docs/a/",
           "depends": "-", "commit_subject": f"ci({id}): x", "title": "t", "adopt": "-", "kind": "-"}
    rows.append(rec)
    if status:
        bq.sset(id, "status", status)
        if pr: bq.sset(id, "pr", pr)
        bq.sset(id, "note", "historical")
for n in HIST:
    add_row(f"hist-{n}", "done" if n % 2 == 0 else "done-blocked", f"https://github.com/cffbarkman-oss/BLOOM/pull/{n}")
add_row("pending-bloom")
open(bq.QUEUE_TSV, "w").write(HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))

CALLS = []
class RR:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
OPEN_LIST = [{"number": 9001, "url": "https://github.com/cffbarkman-oss/BLOOM/pull/9001", "headRefOid": "abc",
              "baseRefName": "main", "headRefName": "queue/pending-bloom", "labels": []}]
def fake_sh(cmd, timeout=None, **k):
    CALLS.append(list(cmd))
    if cmd[:3] == ["gh", "pr", "list"]:
        return RR(0, json.dumps(OPEN_LIST))
    if cmd[:2] == ["gh", "api"] and "/files" in " ".join(cmd):
        return RR(0, "docs/a/x.md\n")
    if cmd[:3] == ["gh", "pr", "view"]:
        url = cmd[3]
        # historical PRs are merged/closed
        st = "MERGED"
        if "--jq" in cmd: return RR(0, st + "\n")
        return RR(0, json.dumps({"state": st, "isDraft": False, "labels": [], "headRefOid": "abc", "baseRefOid": "def", "changedFiles": 1}))
    return RR(1, "", "offline probe: " + " ".join(cmd[:4]))
bq.sh = fake_sh
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
bq._swept[0] = time.time()
bq._last_prune = time.time()  # prune_worktrees hourly gate: skip unless forced; loop calls prune without force after lists
# force prune to run so a regression that prunes before lists would show up
bq._last_prune = 0

# cold caches
bq._prcache.clear(); bq._prlist_raw.clear(); bq._merged.clear(); bq._final_prs.clear()
bq._resync[0] = 0.0
CALLS.clear()
try:
    bq._loop_once({}, {})
except Exception as e:
    check(f"_loop_once cold restart runs ({type(e).__name__}: {str(e)[:120]})", False)

gh = [c for c in CALLS if c and c[0] == "gh"]
kinds = []
for c in gh:
    if c[:3] == ["gh", "pr", "list"]: kinds.append("list")
    elif c[:3] == ["gh", "pr", "view"]: kinds.append("view")
    elif c[:2] == ["gh", "api"]: kinds.append("files")
    else: kinds.append("other")
check("poll 1 issued a bulk gh pr list", "list" in kinds)
if "list" in kinds and "view" in kinds:
    check("bulk open-PR list is read before any per-PR gh pr view", kinds.index("list") < kinds.index("view"))
else:
    check("bulk open-PR list is read before any per-PR gh pr view (no views needed)", "list" in kinds)
# historical terminal PRs not on the open list must not each consume a view before the list
views_before_list = 0
seen_list = False
for k in kinds:
    if k == "list": seen_list = True
    elif k == "view" and not seen_list: views_before_list += 1
check("no historical gh pr view before the bulk list", views_before_list == 0)
# BLOOM list known: pending item is not failed closed as unknown
waiting = bq.sget("pending-bloom", "waiting") or ""
check("poll 1 does not fail closed with open-PR list for BLOOM unknown", "open-PR list for BLOOM unknown" not in waiting)
check("gh budget was not exhausted before the BLOOM list (list succeeded)",
      bq._prcache.get("BLOOM") is not None or bq._prcache.get(("raw", "BLOOM")) is not None)
# many historical views must not be required: at most a handful after the list (merge checks), never 40+
views = sum(1 for k in kinds if k == "view")
check(f"historical terminal PRs do not cause a per-PR gh pr view storm on poll 1 (got {views})", views == 0)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("calls:", kinds[:30], "scratch:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
