"""queue-39-stale-base-check (rev-fable-mig-14 H1; merge-pattern rule 4). Run: python3 -I tests/test_stale_base.py

Before a BLOOM PR's label turns ready-to-merge, the runner does a trial merge with current main when main moved since the PR's
base: `git merge-tree --write-tree`, then settings.stale_base_checks on the merged tree in a fresh detached checkout. A scratch
BQ_HOME; git runs for real in throwaway repos (a bare origin, a seed clone, the agent clone, an item worktree); every gh call
goes to a fake gh that keeps the PR's labels and comments. The checks are plain shell, so no node and no network. The
probes join the run's thread: no sleeps. Probes:
 (1) up to date: main is in the head, so no merge-tree, no run, nothing kept; the label goes green as before;
 (2) main moved, the merge is clean and the check passes: in-progress with a waiting note while it runs, then green; the run
     saw the merged commit (parents head, main) with BARK_BASE_REF pinned to main, in a temp folder, never in the item's
     worktree; the checkout, its folder and the run record are gone; main came into the runner's own ref only;
 (3) the answer is kept per (head, main): a later sync runs nothing; a new main, a new head and new commands run it again;
     a green PR waits out of draft, so it never leaves draft twice (each exit starts a CI run, t240);
 (4) a conflict: needs-attention, the note names main and the files, one PR comment;
 (5) H1 itself: head and main each pass the scan alone, the merged tree fails it: needs-attention with the gate's first lines;
 (6) setup failures (a failing setup, a missing command) stay in-progress with a waiting note, keep nothing, never comment, and
     run again at the next resync, not before; a fetch failure and a changed checkout are inconclusive too;
 (7) never while the load guard holds starts (no trickle), only in the runner process, one run at a time; after T3 merges
     one PR, `bqueue labels` turns the next PR's old green in-progress (main moved);
 (8) trunk mode: a conflicting head never leaves draft (no full CI request, t240); a passing one does;
 (9) scope and fail closed: it ships off (stale_base_enabled); another repo, another base and the off switch change nothing; a
     bad setting waits;
 (10) sb_classify and sb_script: only the script's own exit codes are answers, so forged markers never pass a check."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, threading
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tempfile.tempdir = None
home = tempfile.mkdtemp(prefix="bqq39-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": os.path.join(home, "bloom"), "slug": "o/BLOOM", "trunk": "main", "check": "true"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def g(d, *a, ok=True):
    r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True)
    if ok and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
def runlog():
    try: return open(bq.P("logs", "runner.log")).read()
    except OSError: return ""

URL, BR = "https://github.com/o/BLOOM/pull/39", "queue/q39-2026-12-21"
# The stand-in for BLOOM's secret scan: two halves of one key, each harmless alone (rev-fable-mig-14 H1: two PRs, each green
# alone, broke main's scan together). It also prints what it ran on, for probe (2).
SCAN = """#!/bin/sh
echo "scan: checking $(git ls-files | wc -l) files"
if [ -f half-a.txt ] && [ -f half-b.txt ]; then
  echo "secret scan failed: half-a.txt and half-b.txt form one key"
  echo "  fix: drop one half"
  exit 1
fi
echo "ran-at pwd=$(pwd) head=$(git rev-parse HEAD) parents=$(git rev-list --parents -n 1 HEAD) base=$BARK_BASE_REF scope=$BARK_COMMIT_SCOPE_BASE ci=$CI"
echo "run-record $(cat "$BQ_HOME/state/$SB_ID/later-gates.run" 2>/dev/null)"
"""

class R:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    """gh for one PR whose head is origin's branch tip; keeps labels, draft state and comments. git runs for real."""
    def __init__(s, origin, draft=False):
        s.origin, s.labels, s.draft, s.comments, s.calls, s.git = origin, set(), draft, [], [], []
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[0] != "gh":
            if cmd[0] == "git": s.git.append(cmd[3] if len(cmd) > 3 and cmd[1] == "-C" else cmd[1])
            return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
        s.calls.append(cmd); a = cmd[1:3]
        if a == ["pr", "view"]:
            return R(0, json.dumps({"state": "OPEN", "isDraft": s.draft, "labels": [{"name": l} for l in sorted(s.labels)],
                                    "headRefOid": g(s.origin, "rev-parse", f"refs/heads/{BR}"), "baseRefOid": "", "changedFiles": 1}))
        if a == ["pr", "edit"]:
            for i, w in enumerate(cmd):
                if w == "--add-label": s.labels.add(cmd[i + 1])
                if w == "--remove-label": s.labels.discard(cmd[i + 1])
            return R(0)
        if a == ["pr", "ready"]: s.draft = "--undo" in cmd; return R(0)
        if a == ["pr", "comment"]: s.comments.append(open(cmd[cmd.index("--body-file") + 1]).read()); return R(0)
        return R(0)
    def label(s): return [l for l in bq.MERGE_LABELS if l in s.labels]

def repos(name, main_files, branch_files):
    """origin (bare) with main, the PR branch from it, then main moves (main_files; None = main stays). The agent clone is cloned
    before main moves, so its refs/remotes/origin/main is old; the item worktree is a clone on the branch. Returns a dict."""
    base = os.path.join(home, "git", name); os.makedirs(base)
    o = {"origin": os.path.join(base, "origin.git"), "seed": os.path.join(base, "seed"), "clone": os.path.join(base, "agent-clone"),
         "wt": os.path.join(base, "item-wt")}
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", o["origin"]], check=True)
    subprocess.run(["git", "clone", "-q", o["origin"], o["seed"]], check=True, capture_output=True)
    seed = o["seed"]; g(seed, "checkout", "-q", "-b", "main")
    o["commit"] = lambda files, msg: commit(seed, files, msg)
    commit(seed, {"README.md": "bloom\n", "scan.sh": SCAN, "src/a.txt": "a\n", ".gitignore": "node_modules/\n"}, "init")
    g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", BR); commit(seed, branch_files, "queue(q39): pr work"); g(seed, "push", "-q", "origin", BR)
    o["head"] = g(seed, "rev-parse", "HEAD")
    subprocess.run(["git", "clone", "-q", o["origin"], o["clone"]], check=True, capture_output=True)
    subprocess.run(["git", "clone", "-q", "-b", BR, o["origin"], o["wt"]], check=True, capture_output=True)
    g(seed, "checkout", "-q", "main")
    if main_files: commit(seed, main_files, "main moves"); g(seed, "push", "-q", "origin", "main")
    o["main"] = g(seed, "rev-parse", "HEAD")
    return o
def commit(seed, files, msg):
    for p, t in files.items():
        os.makedirs(os.path.dirname(os.path.join(seed, p)) or seed, exist_ok=True); open(os.path.join(seed, p), "w").write(t)
    g(seed, "add", "-A"); g(seed, "commit", "-q", "-m", msg)
def push_branch(o, files, msg="queue(q39): more"):
    g(o["seed"], "checkout", "-q", BR); commit(o["seed"], files, msg); g(o["seed"], "push", "-q", "origin", BR)
    o["head"] = g(o["seed"], "rev-parse", "HEAD"); g(o["seed"], "checkout", "-q", "main"); return o["head"]
def move_main(o, files):
    commit(o["seed"], files, "main moves again"); g(o["seed"], "push", "-q", "origin", "main")
    o["main"] = g(o["seed"], "rev-parse", "HEAD"); return o["main"]

ITEMS = []
_real_sh = bq.sh
CLONE = {"path": ""}
bq.parse_tsv = lambda f: list(ITEMS)
bq.agent_repo_path = lambda repo: CLONE["path"]
bq.ci_policy_repo = lambda row: None              # plan A off: the label decision is the usual CI read, answered green below
bq.ci_unexpected_failures = lambda id, url, head, have=None: []
bq.m10_seat_on = lambda: False
bq.DRY = False
bq._IS_RUNNER[0] = True
SET = {"stale_base_enabled": True, "stale_base_setup": "echo setup-ran", "stale_base_checks": ["sh scan.sh"]}
bq.SETTINGS.update(SET)
def row(id, repo="BLOOM", base="@trunk"):
    return {"id": id, "repo": repo, "base": base, "model": "opus", "prompt_file": "p.md", "areas": "src/", "depends": "-",
            "commit_subject": "queue(<id>): <summary>", "title": "t", "adopt": "-", "kind": "code", "_line": 1}
def fresh(id, o, repo="BLOOM", base="@trunk"):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    for k, v in (("pr", URL), ("status", "done"), ("reviewed-sha", o["head"]), ("wt-started", o["wt"]), ("branch", BR),
                 ("pushed-sha", o["head"]), ("note", "review clean")):
        bq.sset(id, k, v)
    ITEMS[:] = [row(id, repo, base)]; CLONE["path"] = o["clone"]
    bq._sb["main"].clear(); bq._sb["started"].pop(id, None); bq._sb["wait"].pop(id, None)
    os.environ["SB_ID"] = id
def sync(id, gh, review=True):
    if review: bq.sset(id, "reviewed-sha", g(gh.origin, "rev-parse", f"refs/heads/{BR}")); bq.sdel(id, "ready-sha")
    bq._sb["main"].clear()   # each sync is a new resync pass: main is fetched again
    bq.sh = gh
    try: return bq.sync_merge_label(id)
    finally: bq.sh = _real_sh
def join(id):
    th = bq._verify.get(f"stale-base-{id}")
    if th: th.join(120)
    return th is not None and not th.is_alive()
def resync_later(id): bq._sb["started"][id] = bq._sb["started"].get(id, 0) - 3600   # the next resync, without waiting for it
def kept(id):
    try: return json.loads(bq.sget(id, bq.SB_KEY) or "null")
    except ValueError: return "unreadable"
def worktrees(d): return [l for l in g(d, "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")]
def runs_log(id, o): return open(bq.P("logs", id, f"stale-base-{o['head'][:12]}-{o['main'][:12]}.log")).read()

# ---- (1) up to date: no check ----
o = repos("p1", None, {"src/b.txt": "pr\n"}); fresh("p1", o); gh = FakeGH(o["origin"])
check("1 up to date: green", sync("p1", gh) == "ready-to-merge" and gh.label() == ["ready-to-merge"])
check("1 no merge-tree and no run", "merge-tree" not in gh.git and "p1" not in str(list(bq._verify)) and bq.sget("p1", bq.SB_KEY) is None)
check("1 the note is left alone", bq.sget("p1", "note") == "review clean" and bq.sget("p1", bq.SB_NOTE_KEY) is None)

# ---- (2) main moved, clean merge, the check passes ----
o = repos("p2", {"src/main.txt": "main moved\n"}, {"src/b.txt": "pr\n"}); fresh("p2", o); gh = FakeGH(o["origin"])
old_remote = g(o["clone"], "rev-parse", "refs/remotes/origin/main")
w = sync("p2", gh)
check(f"2 first sync waits in-progress while the run goes ({w})", w == "in-progress" and gh.label() == ["in-progress"])
note = bq.sget("p2", "note") or ""
check(f"2 the waiting note names head and main ({note})", note.startswith(f"waiting: trial merge of {o['head'][:8]} with main {o['main'][:8]}") and "running" in note)
check("2 the run ends", join("p2"))
rec = kept("p2")
check(f"2 kept: pass for this head and main ({rec})", isinstance(rec, dict) and rec["result"] == "pass" and rec["head"] == o["head"] and rec["main"] == o["main"])
check("2 second sync: green", sync("p2", gh) == "ready-to-merge" and gh.label() == ["ready-to-merge"])
check("2 the note it replaced is back", bq.sget("p2", "note") == "review clean" and bq.sget("p2", bq.SB_NOTE_KEY) is None
      and bq.sget("p2", bq.SB_NOTE_BEFORE) is None)
out = runs_log("p2", o)
ran = next((l for l in out.splitlines() if l.startswith("ran-at ")), "")
merged = ran.split("head=")[1].split()[0] if "head=" in ran else ""
check(f"2 the check ran on a merge of the head and main ({ran})", f"parents={merged} {o['head']} {o['main']}" in ran and merged)
check("2 the merged tree is git's merge-tree of main and head",
      g(o["clone"], "rev-parse", merged + "^{tree}") == g(o["clone"], "merge-tree", "--write-tree", o["main"], o["head"]))
check("2 base pinned to main, CI set", f"base={o['main']} scope={o['main']} ci=true" in ran)
pwd = ran.split("pwd=")[1].split()[0] if "pwd=" in ran else ""
check(f"2 it ran in a fresh folder in the temp dir, not in the item's worktree ({pwd})",
      pwd.startswith(os.path.join(tempfile.gettempdir(), "bq-later-p2-")) and not pwd.startswith(o["wt"]) and "setup-ran" in out)
rr = (next((l for l in out.splitlines() if l.startswith("run-record ")), "")[11:] or "null")
check(f"2 the run record is one that the restart sweep acts on ({rr[:80]})", bq.later_run_valid("p2", json.loads(rr)))
check("2 the checkout and its folder are removed, the record too", not os.path.exists(pwd) and not os.path.exists(os.path.dirname(pwd))
      and len(worktrees(o["clone"])) == 1 and not os.path.exists(bq.P("state", "p2", bq.LATER_RUN_FILE)))
check("2 the item worktree is untouched", g(o["wt"], "rev-parse", "HEAD") == o["head"] and g(o["wt"], "status", "--porcelain") == ""
      and len(worktrees(o["wt"])) == 1)
check("2 main came into the runner's own ref only", g(o["clone"], "rev-parse", "refs/bark-stale-base/main") == o["main"]
      and g(o["clone"], "rev-parse", "refs/remotes/origin/main") == old_remote != o["main"]
      and not os.path.exists(os.path.join(o["clone"], ".git", "FETCH_HEAD")))
check("2 no PR comment for a wait or a pass", gh.comments == [])

# ---- (3) the answer is kept per (head, main) ----
gh.git.clear(); n_threads = len(bq._verify)
check("3 a later sync reuses it: green, no merge-tree, no run", sync("p2", gh) == "ready-to-merge" and "merge-tree" not in gh.git
      and len(bq._verify) == n_threads and not bq._verify["stale-base-p2"].is_alive())
resync_later("p2"); move_main(o, {"src/main2.txt": "again\n"}); gh.calls.clear()
check("3 a new main runs it again", sync("p2", gh) == "in-progress" and join("p2") and kept("p2")["main"] == o["main"])
check("3 ... and goes green on that answer", sync("p2", gh) == "ready-to-merge")
check(f"3 a green PR waits out of draft: no draft round trip, so no extra CI run (t240) ({[c[1:3] for c in gh.calls]})",
      not gh.draft and not [c for c in gh.calls if c[1:3] == ["pr", "ready"]])
resync_later("p2"); push_branch(o, {"src/c.txt": "more\n"})
check("3 a new head runs it again", sync("p2", gh) == "in-progress" and join("p2") and kept("p2")["head"] == o["head"]
      and sync("p2", gh) == "ready-to-merge")
resync_later("p2"); bq.SETTINGS["stale_base_checks"] = ["sh scan.sh", "true"]
check("3 new commands run it again", sync("p2", gh) == "in-progress" and join("p2") and sync("p2", gh) == "ready-to-merge")
bq.SETTINGS.update(SET)

# ---- (4) a conflict ----
o = repos("p4", {"src/a.txt": "main's a\n", "src/z.txt": "main z\n"}, {"src/a.txt": "pr's a\n", "src/z.txt": "pr z\n"})
fresh("p4", o); gh = FakeGH(o["origin"])
check("4 first sync waits", sync("p4", gh) == "in-progress" and join("p4"))
check(f"4 kept: conflict with the files ({kept('p4')})", kept("p4")["result"] == "conflict" and kept("p4")["files"] == ["src/a.txt", "src/z.txt"])
check("4 needs-attention", sync("p4", gh) == "needs-attention" and gh.label() == ["needs-attention"])
note = bq.sget("p4", "note") or ""
check(f"4 the note says: conflicts with main <sha8>, merge main, the files ({note})",
      note.startswith(f"conflicts with main {o['main'][:8]}: merge main into the branch") and "src/a.txt, src/z.txt" in note)
sync("p4", gh)
check(f"4 one PR comment across syncs ({len(gh.comments)})", len(gh.comments) == 1 and "conflicts with main" in gh.comments[0])
check("4 a conflict goes back to draft as any needs-attention does", gh.draft)
check("4 no checkout was made for a conflict", "worktree" not in gh.git and len(worktrees(o["clone"])) == 1)

# ---- (5) H1: each side passes alone, the merged tree fails ----
o = repos("p5", {"half-a.txt": "AAAA\n"}, {"half-b.txt": "BBBB\n"}); fresh("p5", o); gh = FakeGH(o["origin"])
alone = [subprocess.run(["sh", "scan.sh"], cwd=d, capture_output=True, text=True).returncode for d in (o["wt"], o["seed"])]
check(f"5 the scan passes on the head alone and on main alone ({alone})", alone == [0, 0])
check("5 first sync waits", sync("p5", gh) == "in-progress" and join("p5"))
check(f"5 kept: fail ({kept('p5')})", kept("p5")["result"] == "fail")
check("5 needs-attention", sync("p5", gh) == "needs-attention" and gh.label() == ["needs-attention"])
note = bq.sget("p5", "note") or ""
check(f"5 the note quotes the gate's first lines ({note})", f"with main {o['main'][:8]} is clean but fails" in note and "`sh scan.sh` exits 1" in note
      and "half-a.txt and half-b.txt form one key | fix: drop one half" in note)
check("5 one comment; the checkout is removed", len(gh.comments) == 1 and len(worktrees(o["clone"])) == 1)
g(o["seed"], "checkout", "-q", BR); g(o["seed"], "rm", "-q", "half-b.txt"); g(o["seed"], "commit", "-q", "-m", "drop half b")   # a new head
g(o["seed"], "push", "-q", "origin", BR); o["head"] = g(o["seed"], "rev-parse", "HEAD"); g(o["seed"], "checkout", "-q", "main"); resync_later("p5")
check("5 the fixed head: run, then green, note back", sync("p5", gh) == "in-progress" and join("p5") and sync("p5", gh) == "ready-to-merge"
      and kept("p5")["result"] == "pass" and bq.sget("p5", "note") == "review clean")

# ---- (6) inconclusive: setup failure, missing command, fetch failure, a changed checkout ----
o = repos("p6", {"src/main.txt": "m\n"}, {"src/b.txt": "pr\n"}); fresh("p6", o); gh = FakeGH(o["origin"])
bq.SETTINGS["stale_base_setup"] = "echo npm ERR! registry down; exit 3"
check("6 a failing setup: in-progress", sync("p6", gh) == "in-progress" and join("p6"))
check("6 nothing kept", bq.sget("p6", bq.SB_KEY) is None)
check("6 still in-progress, never needs-attention", sync("p6", gh) == "in-progress" and gh.label() == ["in-progress"] and gh.comments == [])
note = bq.sget("p6", "note") or ""
check(f"6 the waiting note says why and that it retries ({note})", note.startswith("waiting:") and "the setup failed (setup failed rc=3)" in note
      and "npm ERR! registry down" in note and "next resync" in note)
n = len([t for t in bq._verify if t == "stale-base-p6"]); th = bq._verify["stale-base-p6"]
check("6 not run again before the next resync", sync("p6", gh) == "in-progress" and bq._verify["stale-base-p6"] is th)
bq.SETTINGS["stale_base_setup"] = "no-such-npm-xyz ci"; resync_later("p6")
check("6 a missing command (rc 127) is a setup failure too", sync("p6", gh) == "in-progress" and join("p6") and bq._verify["stale-base-p6"] is not th
      and bq.sget("p6", bq.SB_KEY) is None and "setup failed rc=127" in (bq._sb["wait"].get("p6") or ("", "", ""))[2])
bq.SETTINGS.update(SET); resync_later("p6")
check("6 the host is fixed: the next resync runs it and goes green", sync("p6", gh) == "in-progress" and join("p6")
      and sync("p6", gh) == "ready-to-merge" and bq.sget("p6", "note") == "review clean")
check("6 a setup failure is logged only once per head, main and reason", runlog().count("p6: trial merge of") >= 2
      and runlog().count("setup failed rc=3") == 1)
# a check that leaves an untracked file: the answer is about another tree, so none is kept
o = repos("p6b", {"src/main.txt": "m\n"}, {"src/b.txt": "pr\n"}); fresh("p6b", o); gh = FakeGH(o["origin"])
bq.SETTINGS["stale_base_checks"] = ["sh scan.sh && echo x > stray.txt"]
check("6 a changed checkout is inconclusive", sync("p6b", gh) == "in-progress" and join("p6b") and bq.sget("p6b", bq.SB_KEY) is None
      and "the checkout changed during the run" in bq._sb["wait"]["p6b"][2] and len(worktrees(o["clone"])) == 1)
bq.SETTINGS.update(SET)
# the fetch of main fails: waits, nothing kept, no run
o = repos("p6c", {"src/main.txt": "m\n"}, {"src/b.txt": "pr\n"}); fresh("p6c", o); gh = FakeGH(o["origin"])
g(o["clone"], "remote", "set-url", "origin", os.path.join(home, "no-such-origin.git"))
check("6 a failed fetch of main waits", sync("p6c", gh) == "in-progress" and "git fetch origin main failed" in (bq.sget("p6c", "note") or "")
      and "stale-base-p6c" not in bq._verify)

# ---- (7) load guard, runner only, one at a time ----
o = repos("p7", {"src/main.txt": "m\n"}, {"src/b.txt": "pr\n"}); fresh("p7", o); gh = FakeGH(o["origin"])
bq._HOST["hold"]["claude"] = True; bq._HOST["trickle"]["claude"] = 0   # a trickle start would be due now: it never lets this run through
check("7 the load guard holds: no run", sync("p7", gh) == "in-progress" and "stale-base-p7" not in bq._verify
      and "host load guard holds starts" in (bq.sget("p7", "note") or ""))
check("7 the hold reads guard v2's flags", bq.host_starts_held() == "host busy (CPU, load, memory or disk pressure)")
bq._HOST["hold"]["claude"] = False; bq._HOST["hold"]["mem"] = True
check("7 the memory hold counts too", bq.host_starts_held() is not None and sync("p7", gh) == "in-progress" and "stale-base-p7" not in bq._verify)
bq._HOST["hold"]["mem"] = False
_hook = bq.SB_HOLD[0]; bq.SB_HOLD[0] = None
check("7 no load guard in the process: no run", sync("p7", gh) == "in-progress" and "stale-base-p7" not in bq._verify
      and "load guard is not loaded" in (bq.sget("p7", "note") or ""))
bq.SB_HOLD[0] = _hook
check("7 scheduler.py fills the slot, read at call time", callable(_hook) and _hook() is None)
_hs = bq.host_starts_held; bq.host_starts_held = lambda: "patched hold"
check("7 ... so a patched host_starts_held reaches it", bq.SB_HOLD[0]() == "patched hold"); bq.host_starts_held = _hs
_lpc = bq.load_per_cpu; bq.SETTINGS["host_guard"] = {"enabled": False}
bq.load_per_cpu = lambda: 9.0; held_old = bq.host_starts_held(); bq.load_per_cpu = lambda: 0.1; free_old = bq.host_starts_held()
bq.load_per_cpu = _lpc; bq.SETTINGS.pop("host_guard")
check("7 guard v2 off: the old load line holds it", held_old and free_old is None)
bq._IS_RUNNER[0] = False
check("7 another process (bqueue labels) never starts a run", sync("p7", gh) == "in-progress" and "stale-base-p7" not in bq._verify
      and "runs only in the runner process" in (bq.sget("p7", "note") or ""))
bq._IS_RUNNER[0] = True
busy = threading.Event(); other = threading.Thread(target=busy.wait, daemon=True); other.start(); bq._verify["later-x"] = other
check("7 one at a time: a later-gates run going holds it", sync("p7", gh) == "in-progress" and "stale-base-p7" not in bq._verify
      and "one at a time" in (bq.sget("p7", "note") or ""))
busy.set(); other.join(10)
check("7 the slot is free: it runs", sync("p7", gh) == "in-progress" and join("p7") and sync("p7", gh) == "ready-to-merge")
bq._IS_RUNNER[0] = False; push_branch(o, {"src/d.txt": "d\n"}); bq.sset("p7", "reviewed-sha", o["head"])
bq.sset("p7", bq.SB_KEY, json.dumps({**kept("p7"), "head": o["head"]}))
check("7 another process still reads a kept answer", sync("p7", gh) == "ready-to-merge")
# T3 merges another PR, then runs `bqueue labels` before merging p7: p7's green was for the old main (rev-fable-mig-14 H1 order)
th = bq._verify.get("stale-base-p7"); move_main(o, {"src/other-pr.txt": "merged first\n"})
check(f"7 after one merge, the next PR's old green turns in-progress in bqueue labels ({gh.label()})",
      sync("p7", gh) == "in-progress" and gh.label() == ["in-progress"] and bq._verify.get("stale-base-p7") is th
      and f"with main {o['main'][:8]}" in (bq.sget("p7", "note") or ""))
bq._IS_RUNNER[0] = True

# ---- (8) trunk mode: a conflicting head never leaves draft (no full CI request) ----
_pol = (bq.ci_policy_repo, bq.ci_policy_gate, bq.ci_mode, bq.main_red_note_sync)
bq.ci_policy_repo = lambda r: True; bq.ci_policy_gate = lambda *a: ("ready-to-merge", None)
bq.ci_mode = lambda repo: "trunk"; bq.main_red_note_sync = lambda id: None
o = repos("p8", {"src/a.txt": "main's a\n"}, {"src/a.txt": "pr's a\n"}); fresh("p8", o); gh = FakeGH(o["origin"], draft=True)
sync("p8", gh); join("p8")
check("8 conflict in trunk mode: needs-attention, still a draft, no full CI request", sync("p8", gh) == "needs-attention" and gh.draft
      and ["gh", "pr", "ready", URL] not in gh.calls and bq.sget("p8", "ci-full-sha") is None)
o = repos("p8b", {"src/main.txt": "m\n"}, {"src/b.txt": "pr\n"}); fresh("p8b", o); gh = FakeGH(o["origin"], draft=True)
check("8 while the trial merge runs: still a draft", sync("p8b", gh) == "in-progress" and gh.draft and join("p8b"))
check("8 a pass: the trunk step requests the one full run as before", sync("p8b", gh) == "in-progress" and not gh.draft
      and bq.sget("p8b", "ci-full-sha") == o["head"])
bq.ci_policy_repo, bq.ci_policy_gate, bq.ci_mode, bq.main_red_note_sync = _pol

# ---- (9) scope, off switch, bad settings ----
o = repos("p9", {"src/a.txt": "main's a\n"}, {"src/a.txt": "pr's a\n"})   # it would conflict
for name, kw, setting in (("another repo", {"repo": "r"}, {}), ("another base", {"base": "release"}, {}),
                          ("stale_base_enabled false", {}, {"stale_base_enabled": False}), ("BLOOM not listed", {}, {"stale_base_repos": ["r"]})):
    fresh("p9", o, **kw); gh = FakeGH(o["origin"]); bq.SETTINGS.update(setting)
    check(f"9 {name}: unchanged, green with no merge-tree", sync("p9", gh) == "ready-to-merge" and "merge-tree" not in gh.git and "fetch" not in gh.git)
    for k in setting: bq.SETTINGS.pop(k)
    bq.SETTINGS.update(SET)
for bad, why in (({"stale_base_checks": "sh scan.sh"}, "stale_base_checks is not a list"), ({"stale_base_checks": ["ok", ""]}, "stale_base_checks is not a list"),
                 ({"stale_base_setup": ["npm ci"]}, "stale_base_setup is not a command"), ({"stale_base_timeout_s": 5}, "stale_base_timeout_s is not"),
                 ({"stale_base_repos": "BLOOM"}, "stale_base_repos is not")):
    fresh("p9", o); gh = FakeGH(o["origin"]); bq.SETTINGS.update(bad)
    check(f"9 a bad setting waits, fail closed ({why})", sync("p9", gh) == "in-progress" and why in (bq.sget("p9", "note") or ""))
    bq.SETTINGS.update(SET); [bq.SETTINGS.pop(k, None) for k in bad if k not in SET]
fresh("p9", o); gh = FakeGH(o["origin"]); CLONE["path"] = os.path.join(home, "no-clone")
check("9 no agent clone: waits", sync("p9", gh) == "in-progress" and "no agent clone" in (bq.sget("p9", "note") or ""))
_saved = {k: bq.SETTINGS.pop(k) for k in list(SET)}; c = bq.sb_cfg()
check("9 the defaults: off until T3 turns it on; then BLOOM, the secret scan and its setup", not c["enabled"] and c["repos"] == ["BLOOM"]
      and c["checks"] == ["node scripts/secret-scan.mjs --check"] and c["setup"] == bq.SB_SETUP and "npm ci" in c["setup"]
      and "packages/support" in c["setup"] and c["timeout_s"] == 1800 and not c["bad"])
CLONE["path"] = o["clone"]; fresh("p9", o); gh = FakeGH(o["origin"])
check("9 with no setting (the shipped default) a moved, conflicting main changes nothing", sync("p9", gh) == "ready-to-merge"
      and "merge-tree" not in gh.git and "fetch" not in gh.git)
for v, on in ((True, True), ("on", True), (1, True), ("false", False), (0, False), ("maybe", False)):
    bq.SETTINGS["stale_base_enabled"] = v
    check(f"9 stale_base_enabled {v!r} -> {'on' if on else 'off'}", bq.sb_cfg()["enabled"] is on)
bq.SETTINGS.update(_saved)

# ---- (10) classification and the script ----
C = ["sh scan.sh", "node x.mjs"]
M = bq.SB_MARK
check("10 pass needs rc 0 and the last marker", bq.sb_classify(0, f"{M} check 1 ===\nok\n{M} check 2 ===\n{M} all checks pass ===\n", C, 60) == ("pass", ""))
check("10 rc 0 without the final marker is no pass", bq.sb_classify(0, f"{M} check 1 ===\n", C, 60)[0] == "inconclusive")
forged = f"{M} check 1 ===\n{M} all checks pass ===\nboom\n{M} check 1 failed rc=2 ===\n"
k, t = bq.sb_classify(bq.SB_CHECK_RC, forged, C, 60)
check(f"10 a forged pass marker before a failure: fail ({t})", k == "fail" and "`sh scan.sh` exits 2" in t and "boom" in t)
k, t = bq.sb_classify(bq.SB_CHECK_RC, f"{M} check 1 ===\n{M} setup failed rc=1 ===\nx\n{M} check 1 failed rc=1 ===\n", C, 60)
check("10 a forged setup marker inside a failing check: still fail", k == "fail")
check("10 a timeout is inconclusive", bq.sb_classify(124, f"{M} check 1 ===\n", C, 60) == ("inconclusive", "timed out after 60 s"))
check("10 a unit that never ran the script is inconclusive", bq.sb_classify(1, "Failed to start transient service\n", C, 60)[0] == "inconclusive")
check("10 a check number outside the list is inconclusive", bq.sb_classify(bq.SB_CHECK_RC, f"{M} check 7 failed rc=1 ===\n", C, 60)[0] == "inconclusive")
k, t = bq.sb_classify(bq.SB_CHECK_RC, f"{M} check 2 ===\nnode:internal/modules/esm/resolve:275\nError [ERR_MODULE_NOT_FOUND]: Cannot find module "
                     f"'/tmp/wt/packages/support/dist/src/secrets.js' imported from /tmp/wt/scripts/secret-scan.mjs\n{M} check 2 failed rc=1 ===\n", C, 60)
check(f"10 an import the setup did not build (BLOOM #570 without npm ci) is inconclusive ({t})", k == "inconclusive"
      and "could not load a module" in t and "secrets.js" in t)
check("10 rc 95 with no marker is inconclusive", bq.sb_classify(bq.SB_CHECK_RC, "x\n", C, 60)[0] == "inconclusive")
k, t = bq.sb_classify(bq.SB_CHECK_RC, f"{M} check 2 ===\n" + "\n".join(f"line {i}" for i in range(20)) + f"\n{M} check 2 failed rc=1 ===\n", C, 60)
check(f"10 the note keeps the first lines only ({t})", t.startswith("`node x.mjs` exits 1: line 0 | line 1") and "line 6" not in t)
sd = tempfile.mkdtemp(dir=home)
def script_rc(setup, checks):
    r = subprocess.run(["bash", "-c", bq.sb_script(setup, checks, "f" * 40)], cwd=sd, capture_output=True, text=True); return r.returncode, r.stdout
check("10 script: a check's own exit code never becomes the script's", script_rc("", ["exit 0", "exit 96"])[0] == bq.SB_CHECK_RC
      and script_rc("", ["exit 0"])[0] == 0 and script_rc("exit 0", ["exit 124"])[0] == bq.SB_CHECK_RC)
check("10 script: a check that exits its own shell cannot skip the rest", script_rc("", ["exit 0", "false"])[0] == bq.SB_CHECK_RC)
check("10 script: setup failure is its own code", script_rc("false", ["true"])[0] == bq.SB_SETUP_RC)
check("10 script: a command with a trailing comment still runs in its subshell", script_rc("", ["true # note"]) == (0, f"{M} check 1 ===\n{M} all checks pass ===\n"))
check("10 script: stdin is closed for each command", script_rc("", ["test -z \"$(cat)\""])[0] == 0)

shutil.rmtree(home, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_stale_base: all probes pass")
