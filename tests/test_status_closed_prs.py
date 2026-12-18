"""queue-59-status-closed-prs (T3 audit, 17 Dec 2026 17:50).
STATUS.md's "Waiting for Charlie's decision" list leaves out a PR that GitHub says is closed or merged.
Run: python3 -I tests/test_status_closed_prs.py (prints "all probes pass").

A scratch BQ_HOME. gh is a fake: it answers per PR URL and logs each call. No network, no sleep.

 1  open stays; closed and merged go; unknown stays
 2  the label resync's record, as in the 17 Dec case
 3  display only: no gh call, no state file written
 4  the count line; with nothing hidden the section is unchanged
 5  a fresh OPEN answer keeps a reopened PR listed
 6  the real loop passes its open-PR lists to render_status
 7  fail open: odd records or lists hide nothing

Against origin/main fea41a7 every group has failing probes."""
import os, json, time, shutil, tempfile, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqclosed59-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="", BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
LOG = []
bq.log = LOG.append
fails, GROUP = [], ""
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")
def new_name(name):
    """A name that queue-59 adds. Missing on origin/main: a failed probe, not a crash."""
    f = getattr(bq, name, None)
    check(f"{name} exists", f is not None)
    return f if f is not None else (lambda *a, **k: None)
check("the scratch repo is loaded", "r" in bq.REPOS and bq.DRY is True)

# ---- fake gh: one answer per PR URL; every call is recorded ----
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
GH = []          # every gh call made, in order
STATE_OF = {}    # url -> its state; gh fails for any other url
def fake_sh(cmd, *a, **k):
    if not cmd or cmd[0] != "gh": return RR(1, "", "offline probe: no git")
    GH.append(list(cmd))
    if cmd[:3] == ["gh", "pr", "view"] and len(cmd) > 3:
        st = STATE_OF.get(cmd[3])
        if st is None: return RR(1, "", "HTTP 502")
        if "--jq" in cmd: return RR(0, st + "\n")   # pr_state and pr_merged ask for the state alone
        return RR(0, json.dumps({"state": st, "isDraft": True, "labels": [], "headRefOid": "c0ffee11"}))   # pr_info
    if cmd[:3] in (["gh", "pr", "edit"], ["gh", "pr", "comment"], ["gh", "pr", "ready"]): return RR(0)
    return RR(1, "", "offline probe: no such gh call")
bq.sh = fake_sh

# ---- queue rows, records and STATUS.md ----
U = lambda n: f"https://github.com/o/r/pull/{n}"
OWNER_NOTE = "needs Charlie's decision on 1 item(s); see the review comment"
ASK_HEAD = "## Waiting for Charlie's decision" + " (labeled `needs-owner-decision`; the question is in the PR's review comment)"
HIDDEN = lambda n: f"{n} closed or merged PR(s) with an unanswered question are hidden."
TABLE = "| ID | Status | Model | PR | Note |"
def row(id):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": f"src/{id}/", "depends": "-",
            "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": "-"}
def write_queue(rows): open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
def asker(id, n, **extra):
    """A done-blocked row with PR #n whose note asks Charlie (merge signal needs-owner-decision)."""
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    bq.sset(id, "pr", U(n)); bq.sset(id, "status", "done-blocked"); bq.sset(id, "note", OWNER_NOTE)
    for k, v in extra.items(): bq.sset(id, k.replace("_", "-"), v)
    return row(id)
def reset():
    bq._final_prs.clear(); bq._pr_state.clear(); bq._merged.clear(); GH.clear(); STATE_OF.clear()
def render(items, **kw):
    """STATUS.md after one render_status call, and the gh calls it made. A raise fails the probe."""
    n = len(GH)
    try: bq.render_status(items, None, {}, (0, 25, 0, 60), **kw)
    except Exception as e:
        check(f"render_status runs ({type(e).__name__}: {str(e)[:80]})", False); return "", None
    return open(bq.P("STATUS.md")).read(), GH[n:]
def section(st):
    """The decision section, from its header to the status table."""
    return st.split(ASK_HEAD, 1)[1].split(TABLE, 1)[0] if ASK_HEAD in st else ""
def listed(st): return [l[2:].split(":", 1)[0] for l in section(st).splitlines() if l.startswith("- ")]
def resync(items):
    """The label resync, run as the live runner runs it."""
    bq.DRY = False
    try: return bq.resync_labels(items)
    finally: bq.DRY = True

# ---- 1: the four cases (records from pr_state and pr_merged) ----
GROUP = "1"
reset()
items = [asker("g1-open", 11), asker("g1-closed", 12), asker("g1-merged", 13), asker("g1-unknown", 14), asker("g1-failed", 15)]
write_queue(items)
check("every row asks Charlie", all(bq.merge_signal_for(bq.status(i["id"]), bq.sget(i["id"], "note")) == "needs-owner-decision" for i in items))
STATE_OF.update({U(11): "OPEN", U(12): "CLOSED", U(13): "MERGED"})   # #14 is never asked; gh fails for #15
check("the successor walk's lookup reads the fake answers", [bq.pr_state(U(n)) for n in (11, 12, 13, 15)] == ["OPEN", "CLOSED", "MERGED", None])
st, gh = render(items)
check("the open PR stays listed", "g1-open" in listed(st))
check("the closed PR is hidden", "g1-closed" not in listed(st))
check("the merged PR is hidden", "g1-merged" not in listed(st))
check("a PR GitHub was never asked about stays listed", "g1-unknown" in listed(st))
check("a PR whose state read failed stays listed", "g1-failed" in listed(st))
check("the list keeps file order", listed(st) == ["g1-open", "g1-unknown", "g1-failed"])
check("one line counts both hidden PRs", HIDDEN(2) in section(st).splitlines())
check("render_status asked gh nothing", gh == [])
reset(); STATE_OF.update({U(12): "CLOSED", U(13): "MERGED"})
check("pr_merged reads MERGED and not merged", bq.pr_merged(U(13)) is True and bq.pr_merged(U(12)) is False)
st, gh = render(items)
check("a MERGED answer of pr_merged hides the PR", "g1-merged" not in listed(st))
check("its not-merged answer for a closed PR hides nothing", listed(st) == ["g1-open", "g1-closed", "g1-unknown", "g1-failed"])
check("so one PR is counted", HIDDEN(1) in section(st).splitlines())

# ---- 2: the label resync's record (the 17 Dec case) ----
GROUP = "2"
reset()
items = [asker("g2-open", 21), asker("g2-closed", 22), asker("g2-merged", 23), asker("g2-fail", 24), asker("g2-merged-done", 25)]
open(bq.P("state", "g2-merged", "secret-hit"), "w").write("probe\n")   # a recorded hit keeps a merged row done-blocked
write_queue(items)
STATE_OF.update({U(21): "OPEN", U(22): "CLOSED", U(23): "MERGED", U(25): "MERGED"})   # gh fails for #24
synced = resync(items)
check("the resync reads every ended row", sorted(synced or []) == sorted(i["id"] for i in items))
check("it records the closed PR and both merged ones", bq._final_prs == {U(22), U(23), U(25)})
check("a merged row without a hit is now done", bq.status("g2-merged-done") == "done")
st, gh = render(items)
check("the open PR stays listed", "g2-open" in listed(st))
check("the closed PR is hidden", "g2-closed" not in listed(st))
check("the merged PR of a done-blocked row is hidden", "g2-merged" not in listed(st))
check("a PR the resync could not read stays listed", "g2-fail" in listed(st))
check("only rows that ask count: the done row does not", listed(st) == ["g2-open", "g2-fail"] and HIDDEN(2) in section(st).splitlines())
check("render_status asked gh nothing", gh == [])
n = len(GH)
again = resync(items)
asked = sorted({c[3] for c in GH[n:] if c[:3] == ["gh", "pr", "view"]})
check("a later resync asks only about PRs not yet recorded", sorted(again or []) == ["g2-fail", "g2-open"] and asked == [U(21), U(24)])

# ---- 3: display only ----
GROUP = "3"
def snapshot():
    out = {}
    for d, _dirs, files in os.walk(bq.P("state")):
        for f in files:
            p = os.path.join(d, f); out[os.path.relpath(p, home)] = (open(p, "rb").read(), os.stat(p).st_mtime_ns)
    return out
before = snapshot()
st, gh = render(items, prs_by_repo={"r": [{"number": 21, "url": U(21)}]})
check("render_status asks gh nothing", gh == [])
check("render_status writes no state file", snapshot() == before)
check("the hidden rows stay in the status table", "| g2-closed | done-blocked |" in st and "| g2-merged | done-blocked |" in st)

# ---- 4: the count line ----
GROUP = "4"
reset()
items = [asker("g4-a", 41), asker("g4-b", 42), asker("g4-cleared", 43, cleared="T3 17 Dec: answered in chat"),
         asker("g4-approved", 44, owner_approved="owner 2026-12-17 t3: merge as is"), asker("g4-old", 46), asker("g4-new", 46)]
write_queue(items)
def block(*lines): return "\n".join((ASK_HEAD, "") + lines + ("", TABLE))
AS_BEFORE = block(f"- g4-a: {U(41)}", f"- g4-b: {U(42)}", f"- g4-new: {U(46)}")
st, _ = render(items)
check("nothing hidden: the section reads as before", AS_BEFORE in st)
bq._final_prs.update({U(43), U(44)})
st, _ = render(items)
check("a cleared or approved row asks nothing: not counted", AS_BEFORE in st and "are hidden" not in st)
bq._final_prs.add(U(46))
st, _ = render(items)
check("two rows on one closed PR count once", listed(st) == ["g4-a", "g4-b"] and HIDDEN(1) in section(st).splitlines())
bq._final_prs.add(U(42))
st, _ = render(items)
check("the line goes under the list", block(f"- g4-a: {U(41)}", "", HIDDEN(2)) in st)
bq._final_prs.add(U(41))
st, _ = render(items)
check("all hidden: the header and the line remain", block(HIDDEN(3)) in st)
items = [row("g4-none")]; write_queue(items)
st, _ = render(items)
check("no question at all: no section", ASK_HEAD not in st and "are hidden" not in st)

# ---- 5: a fresh OPEN answer beats older records (reopened) ----
GROUP = "5"
reset()
items = [asker("g5-listed", 51), asker("g5-closed", 52), asker("g5-case", 53), asker("g5-fresh", 54), asker("g5-stale", 55)]
write_queue(items)
bq._final_prs.update({U(51), U(52), U(54), U(55)}); bq._pr_state[U(53)] = (time.time() - 3600, "CLOSED")
bq._pr_state[U(54)] = (time.time(), "OPEN"); bq._pr_state[U(55)] = (time.time() - 3600, "OPEN")
lists = {"r": [{"number": 51, "url": U(51)}, {"number": 53, "url": U(53).replace("/o/r/", "/O/R/") + "/"}]}
st, _ = render(items, prs_by_repo=lists)
check("a recorded-closed PR that this pass's list names stays listed", "g5-listed" in listed(st))
check("other case and a trailing slash still name it", "g5-case" in listed(st))
check("a fresh OPEN answer from the walk keeps it listed", "g5-fresh" in listed(st))
check("an OPEN answer older than its TTL does not", "g5-stale" not in listed(st))
check("a recorded-closed PR the list does not name is hidden", "g5-closed" not in listed(st) and HIDDEN(2) in section(st).splitlines())
bq.SETTINGS["pr_merged_ttl_seconds"] = 7200
st, _ = render(items, prs_by_repo=lists)
check("the TTL is pr_state's own setting", "g5-stale" in listed(st))
bq.SETTINGS.pop("pr_merged_ttl_seconds")
st, _ = render(items, prs_by_repo={"r": None})
check("an unknown list names nothing", listed(st) == ["g5-fresh"] and HIDDEN(4) in section(st).splitlines())
st, _ = render(items)
check("no lists: the records decide", listed(st) == ["g5-fresh"])

# ---- 6: the real loop passes this pass's open-PR lists ----
GROUP = "6"
reset()
items = [asker("g6-ask", 61), row("g6-queued")]
write_queue(items)
open(bq.STOPFILE, "w").write("probe: the pass starts nothing\n")
bq._swept[0] = time.time()   # no tmp sweep from a probe
bq._final_prs.add(U(61))     # as the label resync records a closed PR
os.environ["BQ_FIXTURE_PRS"] = FX
def loop_pass(open_list):
    json.dump({"prs": {"r": open_list}, "states": {}}, open(FX, "w"))
    try: bq._loop_once({}, {})
    except Exception as e: check(f"_loop_once runs ({type(e).__name__}: {str(e)[:80]})", False)
    return open(bq.P("STATUS.md")).read()
named = [{"number": 61, "url": U(61), "base": "main", "head": "queue/g6-ask-2026-12-18", "files": ["src/g6-ask/a.py"], "labels": ["needs-owner-decision"]}]
st = loop_pass(named)
check("a pass whose open-PR list names the PR lists it", listed(st) == ["g6-ask"] and "are hidden" not in st)
st = loop_pass([])
check("a pass whose complete list lacks it hides it", listed(st) == [] and HIDDEN(1) in section(st).splitlines())
check("its row stays in the table", "| g6-ask | done-blocked |" in st)
os.environ.pop("BQ_FIXTURE_PRS"); os.remove(bq.STOPFILE)

# ---- 7: fail open ----
GROUP = "7"
reset()
items = [asker("g7-odd", 71), asker("g7-none", 72), asker("g7-closed", 73)]
write_queue(items)
bq._pr_state[U(71)] = 12345                     # not an (asked at, state) pair
bq._pr_state[U(72)] = (time.time(), None)       # a failed read: unknown
bq._final_prs.add(U(73)); bq._pr_state[U(73)] = (time.time() - 3600, "OPEN")   # an old OPEN answer, then the resync saw it closed
odd = {"r": [None, "x", {"number": 9}, {"url": None}, {"url": 7}], "s": "not a list", "t": None}
st, gh = render(items, prs_by_repo=odd)
check("an odd record hides nothing", "g7-odd" in listed(st))
check("an unknown answer hides nothing", "g7-none" in listed(st))
check("odd lists stop nothing", "g7-closed" not in listed(st) and HIDDEN(1) in section(st).splitlines() and gh == [])
st, gh = render(items, prs_by_repo=["not", "a", "dict"])
check("lists not in a dict stop nothing", listed(st) == ["g7-odd", "g7-none"] and HIDDEN(1) in section(st).splitlines())
def safe(f, *a):
    """f(*a), or a failed probe (not a crash) when it raises."""
    try: return f(*a)
    except Exception as e: check(f"{getattr(f, '__name__', 'call')} raises {type(e).__name__}", False); return "raised"
known_closed = new_name("pr_known_closed")
check("no URL, or text that is no URL, is unknown", safe(known_closed, None) is False and safe(known_closed, "not a url") is False)
keys = new_name("open_pr_keys")
check("odd lists give no keys", safe(keys, odd) == set() and safe(keys, None) == set() and safe(keys, ["x"]) == set())
bq.SETTINGS["pr_merged_ttl_seconds"] = "soon"
st, _ = render(items)
check("a TTL setting that is no number fails open", listed(st) == ["g7-odd", "g7-none", "g7-closed"])
bq.SETTINGS.pop("pr_merged_ttl_seconds")

if fails:
    print(f"FAIL ({len(fails)}): " + "; ".join(fails)); print(f"scratch home kept: {home}"); raise SystemExit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
