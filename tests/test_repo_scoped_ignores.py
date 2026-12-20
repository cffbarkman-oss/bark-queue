"""queue-34-repo-scoped-ignores (rev-bq-01 bq1-008 and bq1-016). Run: python3 -I tests/test_repo_scoped_ignores.py

A scratch BQ_HOME with three repos and a PR fixture; gh is a fake, nothing reaches the network. Probes:
 (1) overlap ignores keyed by repo: with the live overlap_ignore_prs [14, 10], a bark-queue item beside an open bark-queue PR #14
     on bqueue.py waits on it (before queue-34 the bark-recon number hid it); the bare #14 still applies to bark-recon;
     "<repo>#<n>" applies to that repo only; "*" still ignores every PR; overlap_ignore_by_item and overlap_ignore_files keys
     follow the same rule; unreadable entries ignore nothing; the deprecation note is logged once per settings key;
 (2) `bqueue add` warns when a matching ignore entry names another repo (a bare number names bark-recon);
 (3) the open_pr fallback adopts only a PR into the item's base, from the repo owner, whose URL no other item records
     (a continuation that adopts the branch may share its original's PR); otherwise it adopts nothing and the item fails
     with a note that says why.
Against the code before queue-34, the probes of (1) and (3) fail: the bark-queue item runs beside #14, and open_pr adopts the
first open PR of the branch whatever its base, owner or holder."""
import os, io, sys, json, time, argparse, tempfile, contextlib, importlib.util, subprocess
tempfile.tempdir = None   # another probe in the same interpreter may have removed its TMPDIR
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqrepoign-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX)
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear()
bq.REPOS.update({"bark-recon": {"trunk": "frontier/round3b-2026-12", "slug": "acme/bark-recon", "path": "/nonexistent"},
                 "bark-queue": {"trunk": "main", "slug": "acme/bark-queue", "path": "/nonexistent"},
                 "BLOOM": {"trunk": "main", "slug": "acme/BLOOM", "path": "/nonexistent"}})
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fails = []
def check(name, fn):
    """A probe that raises (a helper missing on the old code, say) fails like a false one."""
    try: ok = fn()
    except Exception as e: ok = False; name += f" (raised {type(e).__name__}: {str(e)[:120]})"
    if ok is not True: fails.append(name)

SLUG = {r: v["slug"] for r, v in bq.REPOS.items()}
def url(repo, n): return f"https://github.com/{SLUG[repo]}/pull/{n}"
def pr(repo, n, files, base=None):
    return {"number": n, "url": url(repo, n), "base": base or bq.REPOS[repo]["trunk"], "head": f"queue/x{n}", "files": files, "labels": []}
def row(id, repo, areas, adopt="-"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): x", "title": "t", "adopt": adopt, "kind": "-"}
def settings(**kv):
    for k in ("overlap_ignore_prs", "overlap_ignore_by_item", "overlap_ignore_files"): bq.SETTINGS[k] = [] if k == "overlap_ignore_prs" else {}
    bq.SETTINGS.update(kv)
def blocks(it, prs):
    with contextlib.redirect_stderr(io.StringIO()): return [why for _k, why in bq.overlap_blocks(it, {}, prs, claims=[])]

# ---- (1) overlap ignores keyed by repo ----
BQ14 = pr("bark-queue", 14, ["bqueue.py", "bqlib/overlap.py"])
BR14 = pr("bark-recon", 14, ["packages/a/x.ts"])
QI = row("queue-99-probe", "bark-queue", "bqueue.py")
RI = row("rf-probe", "bark-recon", "packages/a/")
settings(overlap_ignore_prs=[14, 10])
check("1 live [14, 10]: a bark-queue item beside open bark-queue #14 on bqueue.py waits on it",
      lambda: blocks(QI, [BQ14]) == ["areas overlap open PR #14 (bqueue.py)"])
check("1 live [14, 10]: bare #14 still lets a bark-recon item past bark-recon #14", lambda: blocks(RI, [BR14]) == [])
check("1 the bare number also counts on the item's own list when its PR URL is of no known repo",
      lambda: blocks(RI, [dict(BR14, url="https://github.com/elsewhere/x/pull/14")]) == [])
settings(overlap_ignore_prs=["bark-recon#14"])
check("1 bark-recon#14 applies to bark-recon", lambda: blocks(RI, [BR14]) == [])
check("1 bark-recon#14 never applies to bark-queue #14", lambda: blocks(QI, [BQ14]) == ["areas overlap open PR #14 (bqueue.py)"])
settings(overlap_ignore_prs=["bark-queue#14"])
check("1 bark-queue#14 lets the bark-queue item past its #14", lambda: blocks(QI, [BQ14]) == [])
check("1 bark-queue#14 does not let a bark-recon item past bark-recon #14", lambda: blocks(RI, [BR14]) == ["areas overlap open PR #14 (packages/a/x.ts)"])
settings(overlap_ignore_prs=["*"])
check("1 a global star still ignores every PR of every repo", lambda: blocks(QI, [BQ14]) == [] and blocks(RI, [BR14]) == [])
settings(overlap_ignore_by_item={"queue-99-*": [14]})
check("1 overlap_ignore_by_item: bare numbers never apply to bark-queue rows", lambda: blocks(QI, [BQ14]) != [])
settings(overlap_ignore_by_item={"queue-99-*": ["bark-queue#14"], "rf-*": ["bark-queue#14"]})
check("1 overlap_ignore_by_item: bark-queue#14 applies to the matching bark-queue row",
      lambda: blocks(QI, [BQ14]) == [] and blocks(RI, [BR14]) != [])
settings(overlap_ignore_by_item={"queue-99-*": ["*"]})
check("1 overlap_ignore_by_item: a star still ignores every PR for that row", lambda: blocks(QI, [BQ14]) == [])
settings(overlap_ignore_prs=[True, 14.0, "#14", "bark-queue#x", "bark-queue#0", "bark-queue#014", -14, None, {"bark-queue": 14}],
         overlap_ignore_by_item={"queue-99-*": "bark-queue#14", "_queue99_note": "T3: a note, not a list", "rf-*": [14]})
check("1 unreadable entries ignore nothing (fail closed) and never crash the scheduler loop",
      lambda: blocks(QI, [BQ14]) == ["areas overlap open PR #14 (bqueue.py)"])
check("1 a string of digits is a bare number too (bark-recon)",
      lambda: (settings(overlap_ignore_prs=["14"]) or True) and blocks(RI, [BR14]) == [] and blocks(QI, [BQ14]) != [])
# overlap_ignore_files: the key names the PR the same way
BR12 = pr("bark-recon", 12, ["docs/audit/protected-changes.md"]); BQ12 = pr("bark-queue", 12, ["docs/audit/protected-changes.md"])
AUD_R = row("prot-probe", "bark-recon", "docs/audit/"); AUD_Q = row("queue-98-probe", "bark-queue", "docs/audit/")
settings(overlap_ignore_files={"12": ["docs/audit/protected-changes.md"]})
check("1 overlap_ignore_files bare key 12 skips the file of bark-recon #12 only, as before",
      lambda: blocks(AUD_R, [BR12]) == [] and blocks(AUD_Q, [BQ12]) == ["areas overlap open PR #12 (docs/audit/protected-changes.md)"])
settings(overlap_ignore_files={"bark-queue#12": ["docs/audit/protected-changes.md"]})
check("1 overlap_ignore_files bark-queue#12 key: skips the file of bark-queue #12 only",
      lambda: blocks(AUD_Q, [BQ12]) == [] and blocks(AUD_R, [BR12]) != [])
settings(overlap_ignore_files={"*": ["docs/audit/protected-changes.md"]})
check("1 overlap_ignore_files: a star key skips nothing (it never did)", lambda: blocks(AUD_Q, [BQ12]) != [] and blocks(AUD_R, [BR12]) != [])
check("1 pr_repo reads the repo from the URL slug (any case), else uses the item's repo",
      lambda: bq.pr_repo({"url": "https://github.com/ACME/bloom/pull/3"}, "x") == "BLOOM" and bq.pr_repo({"url": "https://github.com/z/q/pull/3"}, "x") == "x")
# the deprecation note: once per settings key; on stderr outside the runner (plan-check --json keeps a clean stdout), in runner.log in it
def noted(runner):
    logged = []; old_log = bq.log; bq._IGNORE_NOTED.clear(); bq._IS_RUNNER[0] = runner; bq.log = lambda m: logged.append(m)
    try:
        settings(overlap_ignore_prs=[14, 10], overlap_ignore_by_item={"rf-*": [11, 12], "queue-*": ["bark-queue#5"]})
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            for _ in range(3): list(bq.overlap_blocks(RI, {}, [BR14], claims=[]))
        return logged, err.getvalue().splitlines(), out.getvalue()
    finally: bq.log = old_log; bq._IS_RUNNER[0] = False
def note_ok(lines):
    bare = [l for l in lines if "deprecated since queue-34" in l]
    return (len(bare) == 2 and any("settings overlap_ignore_prs:" in l and "bark-recon#" in l for l in bare)
            and any("settings overlap_ignore_by_item[rf-*]:" in l for l in bare))
check("1 outside the runner: one note per bare key on stderr, stdout stays empty",
      lambda: (lambda lg, err, out: lg == [] and out == "" and note_ok(err))(*noted(False)))
check("1 in the runner: each bare key is noted once, in the runner log", lambda: (lambda lg, err, out: err == [] and note_ok(lg))(*noted(True)))
def unreadable_once():
    bq._IGNORE_NOTED.clear(); err = io.StringIO()
    with contextlib.redirect_stderr(err): refs = [bq.ignore_ref("bq#x", "k"), bq.ignore_ref("bq#x", "k"), bq.ignore_ref(" BLOOM#7 ", "k")]
    return refs == [None, None, ("BLOOM", 7)] and err.getvalue().count("ignores nothing") == 1
check("1 an unreadable entry is noted once as ignoring nothing", unreadable_once)
def tracked_new_form():
    s = json.load(open(os.path.join(ROOT, "settings.json")))
    vals = list(s["overlap_ignore_prs"]) + [v for k, x in s["overlap_ignore_by_item"].items() if not k.startswith("_") for v in x]
    return (all(isinstance(v, str) and (v == "*" or bq.IGNORE_REF_RE.fullmatch(v)) for v in vals)
            and all(bq.IGNORE_REF_RE.fullmatch(k) for k in s["overlap_ignore_files"]) and "bark-recon#14" in s["overlap_ignore_prs"])
check("1 the tracked settings.json uses the new form only (no bare number left)", tracked_new_form)

# ---- (2) bqueue add warns about an ignore entry of another repo ----
settings(overlap_ignore_by_item={"queue-77-*": [14, "bark-queue#15", "BLOOM#3", "nope#4", "*"], "other-*": ["BLOOM#9"]})
W = lambda: bq.ignore_key_warnings([row("queue-77-new", "bark-queue", "bqueue.py")])
check("2 add warns for a bare number (bark-recon), another repo and an unknown repo, not for its own repo or a star",
      lambda: len(W()) == 3 and "entry bark-recon#14 names repo bark-recon, but the row is in bark-queue" in W()[0]
      and "BLOOM#3 names repo BLOOM" in W()[1] and "nope#4 names a repo not in repos.json" in W()[2] and 'write "bark-queue#14"' in W()[0])
check("2 a pattern that misses the row gives no warning", lambda: bq.ignore_key_warnings([row("x-1", "bark-queue", "a")]) == [])
src = tempfile.mkdtemp(prefix="bqrepoign-add-"); open(os.path.join(src, "p.md"), "w").write("Do the thing.\n")
open(os.path.join(src, "rows.tsv"), "w").write(bq.HEADER + "\t".join(row("queue-77-new", "bark-queue", "bqueue.py")[c] for c in bq.COLS) + "\n")
def add_out():
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try: bq.cmd_add(argparse.Namespace(tsv=os.path.join(src, "rows.tsv"), hold=True, plan_override="probe: no plan gate here"))
        except SystemExit: pass
    return out.getvalue()
check("2 `bqueue add` prints the warning", lambda: "warn: queue-77-new: settings overlap_ignore_by_item[queue-77-*] entry bark-recon#14" in add_out())

# ---- (3) open_pr adopts only this item's PR ----
class R:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
BR = "queue/queue-99-probe-2026-12-20"
class FakeGH:
    def __init__(s, listed, create_rc=1, list_rc=0): s.listed, s.create_rc, s.list_rc, s.calls = listed, create_rc, list_rc, []
    def __call__(s, cmd, *a, **kw):
        s.calls.append(list(cmd))
        if cmd[:3] == ["gh", "pr", "create"]:
            return R(0, url("bark-queue", 500) + "\n") if s.create_rc == 0 else R(1, "", f'a pull request for branch "{BR}" into branch "main" already exists')
        if cmd[:3] == ["gh", "pr", "list"]: return R(s.list_rc, s.listed if isinstance(s.listed, str) else json.dumps(s.listed))
        return R(1, "", "unexpected call")
def lp(n, base="main", owner="acme"):
    return {"url": url("bark-queue", n), "baseRefName": base, "headRepositoryOwner": None if owner is None else {"id": "x", "login": owner}}
models = sys.modules["bqlib.models"]
def opr(listed, it=QI, **kw):
    """(returned url or None, refusal text or None, the fake). Only bqlib.models leaves dry mode, for this one call."""
    gh = FakeGH(listed, **kw); old = (bq.sh, bq.wants_full_ci); bq.sh = gh; bq.wants_full_ci = lambda it: False
    os.makedirs(os.path.join(home, "state", it["id"]), exist_ok=True); models.DRY = False
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try: return bq.open_pr(it, "/w", BR, "main", "opus"), None, gh
            except Exception as e: return None, f"{type(e).__name__}: {e}", gh
    finally: models.DRY = True; bq.sh, bq.wants_full_ci = old
def clean_state():
    import shutil
    shutil.rmtree(os.path.join(home, "state")); os.makedirs(os.path.join(home, "state"))
def refused(res, *words):
    u, err, _gh = res
    return u is None and err is not None and err.startswith("PrAdoptRefused: draft PR not created and none adopted: ") and all(w in err for w in words)
clean_state()
check("3 the list asks GitHub for url, baseRefName and headRepositoryOwner",
      lambda: any(c[:3] == ["gh", "pr", "list"] and "url,baseRefName,headRepositoryOwner" in c and "--head" in c and BR in c for c in opr([lp(14)])[2].calls))
check("3 adopts the one open PR into the base from the repo owner that no item records", lambda: opr([lp(14)])[:2] == (url("bark-queue", 14), None))
check("3 the owner compare ignores case (GitHub logins do)", lambda: opr([lp(14, owner="ACME")])[0] == url("bark-queue", 14))
check("3 a PR into another base is not adopted", lambda: refused(opr([lp(14, base="release")]), "targets release, not main"))
check("3 a fork's PR with the same head branch name is not adopted", lambda: refused(opr([lp(14, owner="mallory")]), "comes from mallory, not owner acme"))
check("3 a PR with no head owner is not adopted", lambda: refused(opr([lp(14, owner=None)]), "comes from ?, not owner acme"))
def no_owner_slug():
    old = bq.REPOS["bark-queue"]["slug"]; bq.REPOS["bark-queue"]["slug"] = ""
    try: return refused(opr([lp(14, owner="")]), "comes from ?, not owner")
    finally: bq.REPOS["bark-queue"]["slug"] = old
check("3 an empty head owner never matches an empty repo owner", no_owner_slug)
check("3 an entry without a URL is not adopted", lambda: refused(opr([{"baseRefName": "main", "headRepositoryOwner": {"login": "acme"}}]), "without a URL"))
bq.sset("queue-55-other", "pr", url("bark-queue", 14)); bq.sset("queue-55-other", "branch", BR)
check("3 a PR whose URL another item records is not adopted", lambda: refused(opr([lp(14)]), "is recorded by queue-55-other"))
check("3 nothing is recorded for the refused item", lambda: bq.sget(QI["id"], "pr") is None)
CONT = row("queue-55-other-fix1", "bark-queue", "bqueue.py", adopt="/w|" + BR)
check("3 a continuation that adopts the branch shares its original's PR", lambda: opr([lp(14)], it=CONT)[:2] == (url("bark-queue", 14), None))
bq.sset("queue-56-third", "pr", url("bark-queue", 14)); bq.sset("queue-56-third", "branch", "queue/elsewhere")
check("3 not when another holder recorded a different branch", lambda: refused(opr([lp(14)], it=CONT), "queue-56-third"))
clean_state(); bq.sset("queue-55-other", "pr", url("bark-queue", 14))
check("3 not when the holder recorded no branch (fail closed)", lambda: refused(opr([lp(14)], it=CONT), "queue-55-other"))
clean_state()
check("3 one bad PR and one good PR: the good one is adopted", lambda: opr([lp(13, base="release"), lp(14)])[0] == url("bark-queue", 14))
check("3 two PRs that both qualify: neither is adopted", lambda: refused(opr([lp(14), lp(15)]), "2 PRs on " + BR + " qualify"))
check("3 an unreadable list adopts nothing and refuses nothing", lambda: opr("not json")[:2] == (None, None))
check("3 a failed list adopts nothing", lambda: opr([lp(14)], list_rc=1)[:2] == (None, None))
check("3 an empty list: the create failure stands", lambda: opr([])[:2] == (None, None))
check("3 a created PR needs no list", lambda: (lambda r: r[0] == url("bark-queue", 500) and not any(c[:3] == ["gh", "pr", "list"] for c in r[2].calls))(opr([lp(14)], create_rc=0)))
# the note the item ends with: run_item's handler turns the refusal into a failed status whose note names the reason
def run_refused():
    agents = sys.modules["bqlib.agents"]; old = agents._run_item; gh = FakeGH([lp(14, owner="mallory")]); olds = (bq.sh, bq.wants_full_ci)
    os.makedirs(os.path.join(home, "state", QI["id"]), exist_ok=True)   # a real run has it from its "preparing" status
    agents._run_item = lambda it: bq.open_pr(it, "/w", BR, "main", "opus"); bq.sh = gh; bq.wants_full_ci = lambda it: False; models.DRY = False
    try:
        with contextlib.redirect_stdout(io.StringIO()): bq.run_item(QI)
    finally: agents._run_item = old; models.DRY = True; bq.sh, bq.wants_full_ci = olds
    return bq.status(QI["id"]), bq.sget(QI["id"], "note") or "", bq.sget(QI["id"], "pr")
clean_state()
check("3 the item fails with a note that says why, and records no PR", lambda: (lambda st, note, p: st == "failed" and p is None
      and "draft PR not created and none adopted: " + url("bark-queue", 14) + " comes from mallory, not owner acme" in note)(*run_refused()))

if fails:
    print("FAILED probes:"); [print(" -", f) for f in fails]; sys.exit(1)
print("test_repo_scoped_ignores: all probes pass")
