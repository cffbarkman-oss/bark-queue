"""queue-02-persist-review-rounds (research-12 F1, F5, F6; owner Q2 8 Dec). Run: python3 -I tests/test_review_rounds.py

Dry runs in a scratch BQ_HOME (BQ_DRY=1: stub agents, no network, no gh, nothing pushed). A "restart" is modelled the way a
killed runner leaves an item: the worker stops in the middle (an exception no handler in run_item catches, so the item keeps
its non-terminal status and its state/<id>/ files), then the start-up step of `bqueue run` (requeue_interrupted) drops the
status and the item runs again from its worktree.
 (1) restart between review and fix: the round, the verdict and the review file are kept; the fix runs, round 0 is not reviewed
     again, reviews/<id>.round0.md is not rewritten or posted again;
 (2) the same when the restart came before the fix record was written (only the recorded verdict is left);
 (3) two reviewers, restart after the first: only the second runs again;
 (4) an existing reviews/<id>.roundN*.md is never overwritten;
 (5) the fix-round count caps the item across restarts, also when review-round is gone;
 (6) an unknown open-PR list starts nothing in its repo (logged once a minute); a repo never read holds code starts through
     the brake; the last full list is used for the brake count only;
 (7) pr_merged is cached (120 s for not-merged, merged for good), the scheduler's gh calls are bounded per poll, a failed or
     timed-out call is unknown, and a failed files read is not cached for good."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqrounds-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)

class Restart(BaseException):
    """The runner died here (run_item only catches Exception, so the item keeps its status and state, as after a kill)."""
_real_run_agent = bq.run_agent
calls = []
def agent_spy(crash_tag=None):
    """run_agent that records every phase it starts; raises Restart at the first start of crash_tag."""
    hit = [False]
    def f(id, role, runner, wt, prompt, tag, resume_note, report=None):
        calls.append(tag)
        if tag == crash_tag and not hit[0]:
            hit[0] = True; raise Restart(tag)
        return _real_run_agent(id, role, runner, wt, prompt, tag, resume_note, report)
    return f
def item(id):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "docs/x/", "depends": "-",
            "commit_subject": "docs(<id>): <summary>", "title": "tidy the docs", "adopt": "-", "kind": "code", "_line": 1}
def git_wt(id):
    """The dry worktree as a real git repo, so the reviewed head is a real commit id."""
    wt = bq.P("dry-wt", id); os.makedirs(wt, exist_ok=True)
    for a in (["init", "-q"], ["config", "user.email", "q@x"], ["config", "user.name", "q"], ["commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(["git", "-C", wt] + a, check=True, capture_output=True)
    return wt
def run(it, crash_tag=None):
    """One runner life for the item: True if it ran to its end, False if it 'died' at crash_tag."""
    bq.parse_tsv = lambda f, it=it: [it]
    bq.run_agent = agent_spy(crash_tag)
    try: bq.run_item(it); return True
    except Restart: return False
    finally: bq.run_agent = _real_run_agent
def restart(it):
    bq.requeue_interrupted([it])
S = lambda id, k: bq.sget(id, k)
R = lambda name: bq.P("reviews", name)
def read(p):
    try: return open(p).read()
    except OSError: return None
def posted(id): return (S(id, "dry-posted") or "").splitlines()

# ---- (1) restart between review and fix: the fix record is there ----
a = item("rr-fix-a"); git_wt(a["id"])
check("1 first life dies in fix round 1", run(a, crash_tag="fix1") is False and S("rr-fix-a", "status") == "fix-1")
r0 = read(R("rr-fix-a.round0.md"))
check("1 round 0 review written and blocking", r0 is not None and "blocking=1" in r0)
check("1 round, fix count and verdict are in state/<id>/",
      S("rr-fix-a", "review-round") == "0" and S("rr-fix-a", "fix-rounds") == "1" and os.path.exists(bq.P("state", "rr-fix-a", "fix-pending.json"))
      and bq.load_verdicts("rr-fix-a").get("0", {}).get("reviewers", {}).get("0", {}).get("verdict") == [1, 0, 0])
restart(a)
check("1 the start-up step drops only the status", S("rr-fix-a", "status") is None and S("rr-fix-a", "review-round") == "0" and S("rr-fix-a", "fix-rounds") == "1")
calls.clear()
check("1 second life ends", run(a) is True)
check("1 resumes with the fix: round 0 is not reviewed again", calls == ["fix1", "review1"])
check("1 ends clean after review round 1 (not 0)", S("rr-fix-a", "status") == "done" and S("rr-fix-a", "note") == "clean after review round 1")
check("1 round0.md is not rewritten", read(R("rr-fix-a.round0.md")) == r0 and not os.path.exists(R("rr-fix-a.round0.run2.md")))
check("1 round 0 posted once, round 1 posted once", posted("rr-fix-a").count("reviews/rr-fix-a.round0.md") == 1 and posted("rr-fix-a").count("reviews/rr-fix-a.round1.md") == 1)
check("1 the fix-round count stays after the end; the round state goes", S("rr-fix-a", "fix-rounds") == "1" and S("rr-fix-a", "review-round") is None
      and not os.path.exists(bq.P("state", "rr-fix-a", "review-verdicts.json")) and not os.path.exists(bq.P("state", "rr-fix-a", "fix-pending.json")))
lg = read(bq.P("logs", "runner.log"))
check("1 logged: will resume with the round, and continuing", "rr-fix-a: was 'fix-1' when the runner stopped; will resume (review round 0, 1 fix round(s) used)" in lg
      and "rr-fix-a: continuing at review round 0 (1 of 2 fix round(s) used); fix round 1 was in progress" in lg)

# ---- (2) restart after the review was recorded, before the fix record was written ----
b = item("rr-fix-b"); git_wt(b["id"])
run(b, crash_tag="fix1")
os.remove(bq.P("state", "rr-fix-b", "fix-pending.json")); os.remove(bq.P("state", "rr-fix-b", "fix-rounds"))   # died one line earlier
r0b = read(R("rr-fix-b.round0.md")); restart(b); calls.clear(); run(b)
check("2 the recorded verdict is reused: no second round-0 review, the fix runs", calls == ["fix1", "review1"])
check("2 ends clean after round 1; round0.md untouched and posted once", S("rr-fix-b", "note") == "clean after review round 1"
      and read(R("rr-fix-b.round0.md")) == r0b and posted("rr-fix-b").count("reviews/rr-fix-b.round0.md") == 1)
check("2 logged as kept", "rr-fix-b: review round 0 reviewer 1 (opus-xhigh) kept from before the restart: reviews/rr-fix-b.round0.md" in read(bq.P("logs", "runner.log")))
check("2 fix count 1 after the end", S("rr-fix-b", "fix-rounds") == "1")

# ---- (3) two reviewers; the restart comes during the second ----
_rf = bq.reviewers_for
bq.reviewers_for = lambda it, runner: [bq.resolve_model("opus"), dict(bq.resolve_model("opus"), key="opus-second")]
c = item("rr-two-c"); git_wt(c["id"])
check("3 dies in the second review", run(c, crash_tag="review0-r2") is False)
r0c = read(R("rr-two-c.round0.md")); restart(c); calls.clear(); run(c)
check("3 only the second reviewer runs again", calls == ["review0-r2"])
check("3 done; the first review file untouched; the second written", S("rr-two-c", "status") == "done" and read(R("rr-two-c.round0.md")) == r0c
      and os.path.exists(R("rr-two-c.round0.r2.md")) and not os.path.exists(R("rr-two-c.round0.run2.md")))
# a changed head is a new review (the old verdict was for other code), still without overwriting
c2 = item("rr-two-c2"); wt = git_wt(c2["id"])
run(c2, crash_tag="review0-r2"); r0c2 = read(R("rr-two-c2.round0.md"))
subprocess.run(["git", "-C", wt, "commit", "-q", "--allow-empty", "-m", "moved"], check=True, capture_output=True)
restart(c2); calls.clear(); run(c2)
check("3 a recorded verdict for another head is not reused", calls == ["review0", "review0-r2"])
check("3 ... and the old round-0 file is kept next to the new one", read(R("rr-two-c2.round0.md")) == r0c2 and os.path.exists(R("rr-two-c2.round0.run2.md")))
bq.reviewers_for = _rf

# ---- (4) never overwrite an existing review file ----
d = item("rr-ow-d"); git_wt(d["id"]); os.makedirs(bq.REVIEWS, exist_ok=True)
open(R("rr-ow-d.round0.md"), "w").write("OLD REVIEW\n"); open(R("rr-ow-d.round0.run2.md"), "w").write("OLD RERUN\n")
run(d)
check("4 existing round0.md and round0.run2.md are kept", read(R("rr-ow-d.round0.md")) == "OLD REVIEW\n" and read(R("rr-ow-d.round0.run2.md")) == "OLD RERUN\n")
check("4 the new review goes to round0.run3.md and that one is posted", "REVIEW rr-ow-d" in (read(R("rr-ow-d.round0.run3.md")) or "")
      and posted("rr-ow-d") == ["state/rr-ow-d/implement-summary-comment.md", "reviews/rr-ow-d.round0.run3.md"] and S("rr-ow-d", "status") == "done")
check("4 new_review_file walks reviewer files too", bq.new_review_file("rr-ow-d", 0, 1) == R("rr-ow-d.round0.r2.md"))

# ---- (5) the fix-round cap holds across restarts ----
e = item("rr-fix-e"); git_wt(e["id"]); bq.sset("rr-fix-e", "fix-rounds", 2)   # both fix rounds used; review-round lost
calls.clear(); run(e)
check("5 two fix rounds used: reviewed at round 2, no third fix", calls == ["implement", "review2"] and not any(t.startswith("fix") for t in calls))
check("5 ends blocked with the round-2 review", S("rr-fix-e", "status") == "done-blocked" and "after 2 fix rounds" in (S("rr-fix-e", "note") or "")
      and os.path.exists(R("rr-fix-e.round2.md")) and not os.path.exists(R("rr-fix-e.round0.md")))
f_ = item("rr-fix-f"); git_wt(f_["id"]); bq.sset("rr-fix-f", "fix-rounds", 1); bq.sset("rr-fix-f", "wt-started", bq.P("dry-wt", "rr-fix-f"))
bq.sset("rr-fix-f", "review-round", 0)   # an older record that says round 0: the count wins
calls.clear(); run(f_)
check("5 one fix round used: starts at round 1, so at most one more fix", calls[:2] == ["implement", "review1"] and calls.count("fix2") == 1 and "fix1" not in calls)
check("5 total fix rounds stay at the cap", S("rr-fix-f", "fix-rounds") == "2")
# a fix round that was started and never pushed is finished, not skipped and not counted twice
g = item("rr-fix-g"); git_wt(g["id"]); run(g, crash_tag="fix1"); restart(g); run(g, crash_tag="fix1")   # dies twice in the same fix round
restart(g); calls.clear(); run(g)
check("5 a fix round interrupted twice is still fix round 1", calls == ["fix1", "review1"] and S("rr-fix-g", "fix-rounds") == "1" and S("rr-fix-g", "status") == "done")
# restart after the fix was pushed but before its record was removed: re-review, not re-fix
h = item("rr-fix-h"); git_wt(h["id"]); run(h, crash_tag="review1")
check("5 died in review 1 after the fix push", S("rr-fix-h", "review-round") == "1" and not os.path.exists(bq.P("state", "rr-fix-h", "fix-pending.json")))
bq.sset("rr-fix-h", "fix-pending.json", json.dumps({"round": 1, "verdict": [1, 0, 0], "before": 1, "text": "x"}))   # stale record
restart(h); calls.clear(); run(h)
check("5 a stale fix record does not run the fix again", calls == ["review1"] and S("rr-fix-h", "status") == "done")

# ---- (6) an unknown open-PR list starts nothing in its repo ----
FX = os.path.join(home, "prs.json"); os.environ["BQ_FIXTURE_PRS"] = FX
json.dump({"prs": {"r": None, "s": []}, "states": {}}, open(FX, "w"))   # r: gh failed; s: read
bq.REPOS["s"] = {"path": "/nonexistent", "slug": "o/s", "trunk": "main", "check": "true"}
json.dump(dict(bq.REPOS), open(os.path.join(home, "repos.json"), "w"))   # P1: reload_settings re-reads repos.json
def row(id, repo, areas="docs/y/", kind="-"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": kind}
ROWS = [row("u-code", "r"), row("u-res", "r", "-", "research"), row("k-code", "s", "docs/z/"), row("k-res", "s", "-", "research")]
open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(x[c] for c in bq.COLS) + "\n" for x in ROWS))
spec2 = importlib.util.spec_from_file_location("bq2", os.path.join(ROOT, "bqueue.py")); _m = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(_m)
bq.parse_tsv = _m.parse_tsv   # the real reader (the probes above replaced it)
bq.load_per_cpu = lambda: 0.0; bq.host_hold_reason = lambda pool, now=None: None; bq._swept[0] = time.time()
json.dump({"claude_slots": 9}, open(os.path.join(home, "settings.json"), "w"))
started = []; bq.run_item = lambda it: started.append(it["id"])
_sleep = bq.time.sleep; bq.time.sleep = lambda s: None
workers, running = {}, {}
def loop():
    for t in list(workers.values()): t.join()
    bq._loop_once(workers, running)
lines0 = len(read(bq.P("logs", "runner.log")).splitlines())
for _ in range(4): loop()   # one start per pool per loop
new = read(bq.P("logs", "runner.log")).splitlines()[lines0:]
check("6 nothing starts in r (code or research)", "u-code" not in started and "u-res" not in started)
check("6 the reason is the unknown list", "unknown" in (S("u-code", "waiting") or "") and "starting nothing in r" in (S("u-res", "waiting") or ""))
check("6 research in the readable repo starts", "k-res" in started)
check("6 code elsewhere is held by the brake while r was never read (count unknown)", "k-code" not in started and "never read" in (S("k-code", "waiting") or ""))
check("6 the repo reason is logged once a minute, not every poll", sum(1 for l in new if " r: open-PR list for r unknown" in l) == 1)
bq._prcache["r"] = (0.0, [])   # r was read in full once (stale now): good enough for the brake count, never for scheduling
loop()
check("6 with a last full list of r the brake counts again: k-code starts", "k-code" in started)
check("6 r still starts nothing", "u-code" not in started and "u-res" not in started)
ow, bc, never = bq.brake_counts([], {"r": None, "s": []})
check("6 brake_counts uses the last list for an unknown repo", never == [] and (ow, bc) == (0, 0))
bq._prcache.pop("r"); check("6 brake_counts reports a repo never read", bq.brake_counts([], {"r": None})[2] == ["r"])
json.dump({"prs": {"r": [], "s": []}, "states": {}}, open(FX, "w")); loop()
check("6 once the list is read, r starts again", "u-code" in started or "u-res" in started)
bq.time.sleep = _sleep

# ---- (7) pr_merged cache and the gh budget (no fixture: a fake gh) ----
os.environ.pop("BQ_FIXTURE_PRS")
gh = []; answers = {}
class RR:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    gh.append((cmd, timeout)); a = answers.get(tuple(cmd[:3]))
    if callable(a): return a(cmd)
    return a or RR(1, "", "no answer")
bq.sh = fake_sh
U = "https://github.com/o/r/pull/5"
answers[("gh", "pr", "view")] = RR(0, "OPEN\n")
bq.SETTINGS["pr_merged_ttl_seconds"] = 120
check("7 open: not merged", bq.pr_merged(U) is False and len(gh) == 1)
check("7 asked again within 120 s: cached", bq.pr_merged(U) is False and len(gh) == 1)
check("7 the scheduler's gh calls use the short timeout", gh[0][1] == 60)
bq._merged[U] = time.time() - 121
answers[("gh", "pr", "view")] = RR(0, "MERGED\n")
check("7 after 120 s it asks again", bq.pr_merged(U) is True and len(gh) == 2)
check("7 merged is kept for good", bq.pr_merged(U) is True and len(gh) == 2)
U2 = U[:-1] + "6"; answers[("gh", "pr", "view")] = RR(1, "", "HTTP 502")
check("7 a gh failure is not merged (the dependency waits)", bq.pr_merged(U2) is False)
def hang(cmd): raise subprocess.TimeoutExpired(cmd, 60)
U3 = U[:-1] + "7"; answers[("gh", "pr", "view")] = hang
check("7 a timed-out gh call is not merged and does not raise", bq.pr_merged(U3) is False)
# the budget
bq.SETTINGS["gh_calls_per_poll"] = 3; bq.gh_budget_reset(); gh.clear()
U4 = U[:-1] + "8"; answers[("gh", "pr", "view")] = RR(0, "MERGED\n")
prs = [{"number": n, "url": f"https://github.com/o/r/pull/{n}", "headRefOid": "h%d" % n, "baseRefName": "main", "headRefName": "b%d" % n, "labels": []} for n in (1, 2, 3, 4)]
answers[("gh", "pr", "list")] = RR(0, json.dumps(prs))
def files(cmd):
    n = cmd[2].split("/")[4]
    return RR(1, "", "502") if n == "3" and not files.ok3 else RR(0, f"docs/{n}.md\n")
files.ok3 = False
bq.sh = lambda cmd, cwd=None, env=None, timeout=300, input=None: (gh.append((cmd, timeout)) or files(cmd)) if cmd[:2] == ["gh", "api"] else fake_sh(cmd, cwd, env, timeout, input)
bq._prcache.clear()
check("7 poll 1: the list and two files fit the budget of 3; the list is unknown", bq.open_prs("r") is None and len(gh) == 3)
check("7 poll 1: the rest of the poll's calls are refused", bq.pr_merged(U4) is False and len(gh) == 3 and U4 not in bq._merged)
bq.gh_budget_reset(); gh.clear()
check("7 poll 2: the files read before are kept; PR 3's files fail: unknown", bq.open_prs("r") is None and [c[0][2] for c in gh] == ["list", "repos/o/r/pulls/3/files"])
files.ok3 = True; bq.gh_budget_reset(); gh.clear()
got = bq.open_prs("r")
check("7 poll 3: a failed files read was not cached for good; the list is complete", got is not None and [p["files"] for p in got] == [["docs/1.md"], ["docs/2.md"], ["docs/3.md"], ["docs/4.md"]] and len(gh) == 3)
check("7 the refused merge check is asked in a later poll", bq.pr_merged(U4) is False and len(gh) == 3)
bq.gh_budget_reset(); check("7 ... and answered", bq.pr_merged(U4) is True)
answers[("gh", "pr", "list")] = RR(1, "", "HTTP 502"); bq._prcache["r"] = (0.0, got)   # stale cache, gh down
bq.gh_budget_reset()
check("7 a failed list is unknown, not the stale list", bq.open_prs("r") is None and bq.last_open_prs("r") == got)

shutil.rmtree(home, ignore_errors=True)
print("FAIL: " + ", ".join(fails) if fails else "all review-round probes passed"); sys.exit(1 if fails else 0)
