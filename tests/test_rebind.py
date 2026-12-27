"""queue-40-rebind-check (rev-fable-mig-14 L4, rev-bq-08 L4). Run: python3 -I tests/test_rebind.py

`bqueue rebind <id> [--apply]` moves reviewed-sha, ready-sha and fable-reviewed-sha from the reviewed commit R to the PR head H only
when H is a pure merge of main into R with the PR's own diff unchanged. A scratch BQ_HOME; git runs for real in throwaway repos (a
bare "origin", a seed clone that makes the commits, and the "agent clone" the check reads); the PR lookup on GitHub is a fake
(rebind_pr). Nothing reaches the network. Probes:
 (1) a pure main merge: the dry run passes the four checks and changes nothing at all; --apply moves the three files (and a rev-fable
     row's fable-reviewed-sha at R), archives the old values to state/<id>/history/<stamp>.rebind, logs who, R, H and the
     checks; a second run finds nothing to do;
 (2) two main merges in a row rebind; a fable-reviewed-sha at another commit stays where it was;
 (3) refused, nothing changed: a hand edit in the merge, an ordinary commit after R, a conflict resolved by hand in a PR file, a
     clean merge where main changed a PR file (the PR diff differs), a merge of a branch that is not main, a rewritten branch,
     a merge made from the main side (its first parent is not R);
 (4) refused before any git check, nothing changed: an item still running, no or a dirty reviewed-sha, a ready-sha bound
     elsewhere, GitHub unreadable, a closed PR, another base, an unknown or malformed id;
 (5) rebind_checks fails closed on a non-SHA or a commit the clone lacks;
 (6) the label step's "new commits since the last review" note names `bqueue rebind <id>` for a pure main merge;
 (7) the CLI: `bqueue rebind --help` names --apply, and an unknown id exits 1;
 (8) the owner hold and the note: a done-blocked item that waits on Charlie (cleared set) or a failed item is refused, nothing changed;
     a done-blocked reason note is kept as it was, with the rebind sentence after it; the label step's own note for the head is replaced;
 (9) a shared PR whose label a rev-fable row owns (it worked on the PR last): rebind of the original is refused and names the
     owner; a rebind of the owner moves its own reviewed-sha and the original's fable-reviewed-sha."""
import os, sys, json, shutil, tempfile, subprocess, importlib.util, io, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tempfile.tempdir = None   # another test in the same process may have removed its TMPDIR
for k in [k for k in os.environ if k.startswith("GIT_")]: del os.environ[k]
home = tempfile.mkdtemp(prefix="bq40-")
scratch = tempfile.mkdtemp(prefix="bq40-git-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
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
    r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if ok and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
def write(d, files):
    for n, body in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, n)) or d, exist_ok=True)
        open(os.path.join(d, n), "wb").write(body if isinstance(body, bytes) else body.encode())
def commit(d, files, msg):
    write(d, files); g(d, "add", "-A"); g(d, "commit", "-q", "-m", msg); return g(d, "rev-parse", "HEAD")
A0 = "".join(f"line {i}\n" for i in range(1, 11))
def a_with(**edits):   # a.txt with some of its ten lines replaced, so a_with(l1="x") sets line 1
    ls = A0.splitlines(True)
    for k, v in edits.items(): ls[int(k[1:]) - 1] = v + "\n"
    return "".join(ls)

ROWS, PR, CLONE = [], {}, {}
def row(id): return "\t".join([id, "r", "@trunk", "opus", "p.md", "x/", "-", f"queue({id}): x", "t " + id, "-", "code"])
def set_rows(ids):
    open(os.path.join(home, "queue.tsv"), "w").write("\n".join(row(i) for i in ids) + "\n")
set_rows(["a", "a-rev", "a-other", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k1", "k2", "m", "n", "l", "l-rev"])
bq.rebind_pr = lambda url: PR.get(url)
bq.agent_repo_path = lambda repo: CLONE["now"]

def world(name):
    """origin (bare) and seed (makes commits): main at m0, branch pr at R. R changes a.txt line 1 and adds pr.txt plus a binary file, bin.dat."""
    w = os.path.join(scratch, name); origin, seed = os.path.join(w, "origin.git"), os.path.join(w, "seed")
    os.makedirs(w); g(w, "init", "-q", "--bare", "-b", "main", origin)
    g(w, "init", "-q", "-b", "main", seed); g(seed, "remote", "add", "origin", origin)
    m0 = commit(seed, {"a.txt": A0, "b.txt": "base\n", "other.txt": "o1\n"}, "m0"); g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", "pr")
    r = commit(seed, {"a.txt": a_with(l1="PR line 1"), "pr.txt": "pr\n", "bin.dat": bytes(range(256)) + b"\xff\xfe"}, "pr change")
    g(seed, "push", "-q", "origin", "pr")
    clone = os.path.join(w, "clone"); g(w, "clone", "-q", origin, clone)   # the agent clone, made before the merge: H is fetched
    return {"origin": origin, "seed": seed, "clone": clone, "m0": m0, "r": r}
def main_commit(w, files, msg):
    g(w["seed"], "checkout", "-q", "main"); s = commit(w["seed"], files, msg); g(w["seed"], "push", "-q", "origin", "main")
    g(w["seed"], "checkout", "-q", "pr"); return s
def merge_main(w, msg="merge main"):
    g(w["seed"], "merge", "-q", "--no-ff", "--no-edit", "-m", msg, "main"); return g(w["seed"], "rev-parse", "HEAD")
def publish(w, id, head, state="OPEN", base="main"):
    g(w["seed"], "push", "-q", "-f", "origin", f"{head}:refs/heads/pr")
    url = f"https://github.com/o/r/pull/{abs(hash(id)) % 9000 + 100}"
    PR[url] = {"state": state, "headRefOid": head, "baseRefName": base}
    CLONE["now"] = w["clone"]; bq._sb["main"].clear()   # sb_main keeps a main SHA for a minute per clone
    return url
def bind(id, url, r, status="done", ready=None, fable=None):
    for k, v in (("status", status), ("pr", url), ("note", "clean after review round 1"), ("reviewed-sha", r), ("pushed-sha", r)):
        bq.sset(id, k, v)
    if ready is not False: bq.sset(id, "ready-sha", ready or r)
    if fable is not False: bq.sset(id, "fable-reviewed-sha", fable or r)
def snap(id):
    d = os.path.join(home, "state", id); out = {}
    for dp, _, fn in os.walk(d):
        for f in fn: out[os.path.relpath(os.path.join(dp, f), d)] = open(os.path.join(dp, f), "rb").read()
    return out
def runlog():
    try: return open(os.path.join(home, "logs", "runner.log")).read()
    except OSError: return ""
def history(id):
    hd = os.path.join(home, "state", id, "history")
    return sorted(os.listdir(hd)) if os.path.isdir(hd) else []
def rebind(id, apply=False, who="tester"):
    rc, lines = bq.rebind(id, apply=apply, who=who); return rc, "\n".join(lines)
def refused(id, check_name, words, label):
    """Run the dry run and --apply on an item whose head must be refused; both change nothing."""
    before, log0 = snap(id), runlog()
    rc, out = rebind(id)
    check(f"{label}: dry run refused (rc 1)", rc == 1 and f"{id}: refused:" in out)
    if check_name: check(f"{label}: the failing check is {check_name} ({out[-300:]})", f"FAIL {check_name}:" in out and words in out)
    else: check(f"{label}: the reason is given ({out[-300:]})", words in out)
    rc2, out2 = rebind(id, apply=True)
    check(f"{label}: --apply refused too", rc2 == 1 and "nothing changed" in out2)
    check(f"{label}: nothing changed in state/{id}", snap(id) == before and not history(id))
    check(f"{label}: no rebind log line", "rebind by" not in runlog()[len(log0):])
    return out

# ---- (1) a pure main merge ----
w = world("a")
m1 = main_commit(w, {"other.txt": "o2\n", "main-only.txt": "m\n"}, "m1")
H = merge_main(w); R = w["r"]; url = publish(w, "a", H)
bind("a", url, R)
bq.sset("a-rev", "pr", url); bq.sset("a-rev", "fable-reviewed-sha", R); bq.sset("a-rev", "status", "done")   # the rev-fable row of the PR
bq.sset("a-other", "pr", url); bq.sset("a-other", "fable-reviewed-sha", "c" * 40)
before, log0 = snap("a"), runlog()
rc, out = rebind("a")
check(f"1 dry run of a pure main merge passes ({out})", rc == 0 and "dry run: every check passed" in out)
check("1 the dry run lists the four checks, all ok", all(f"ok   {c}:" in out for c in ("ancestry", "merges-only", "no-hand-edits", "pr-diff-unchanged"))
      and "FAIL" not in out)
check("1 the dry run names what --apply would set", "reviewed-sha, ready-sha, fable-reviewed-sha, a-rev fable-reviewed-sha" in out
      and "a-other" not in out and f"from {R[:8]} to {H[:8]}" in out)
check("1 the dry run changes nothing", snap("a") == before and not history("a") and not history("a-rev")
      and bq.sget("a-rev", "fable-reviewed-sha") == R and runlog() == log0)
check("1 the merged head was fetched into the agent clone", g(w["clone"], "cat-file", "-t", H) == "commit")
rc, out = rebind("a", apply=True, who="T3 executor")
check(f"1 --apply exits 0 ({out})", rc == 0 and f"set reviewed-sha, ready-sha, fable-reviewed-sha, a-rev fable-reviewed-sha to {H[:8]}" in out)
check("1 the three files now hold the head", all(bq.sget("a", k) == H for k in ("reviewed-sha", "ready-sha", "fable-reviewed-sha")))
check("1 pushed-sha is left alone", bq.sget("a", "pushed-sha") == R)
check("1 the rev-fable row's fable-reviewed-sha moved too", bq.sget("a-rev", "fable-reviewed-sha") == H)
check("1 a row with fable-reviewed-sha at another commit is untouched", bq.sget("a-other", "fable-reviewed-sha") == "c" * 40 and not history("a-other"))
hs = [f for f in history("a") if f.endswith(".rebind")]
check("1 one archive in state/a/history", len(hs) == 1 and "rebinds.log" in history("a"))
rec = json.load(open(os.path.join(home, "state", "a", "history", hs[0]))) if hs else {}
check("1 the archive keeps the old values", rec.get("old") == {"reviewed-sha": R, "ready-sha": R, "fable-reviewed-sha": R, "dual-reviewed-sha": ""})
check("1 the archive names who ran it, when, R, H, main and the checks",
      rec.get("by") == "T3 executor" and rec.get("at") and rec.get("from") == R and rec.get("to") == H and rec.get("main") == m1
      and [c[0] for c in rec.get("checks", [])] == ["ancestry", "merges-only", "no-hand-edits", "pr-diff-unchanged"])
rl = open(os.path.join(home, "state", "a", "history", "rebinds.log")).read() if "rebinds.log" in history("a") else ""
check("1 rebinds.log has who, R and H", "\tT3 executor\t" in rl and R in rl and H in rl)
check("1 the rev-fable row has its own archive", any(f.endswith(".rebind") for f in history("a-rev")))
lg = runlog()[len(log0):]
check("1 runner.log records who, R, H and the checks", f"a: rebind by T3 executor:" in lg and f"{R[:8]} -> {H[:8]}" in lg
      and "checks passed: ancestry, merges-only, no-hand-edits, pr-diff-unchanged" in lg)
check("1 the item's note says the binding moved", "`bqueue rebind`" in (bq.sget("a", "note") or "") and H[:8] in bq.sget("a", "note"))
before = snap("a"); rc, out = rebind("a", apply=True)
check("1 a second run finds nothing to do", rc == 0 and "already the PR head" in out and snap("a") == before)

# ---- (2) two main merges in a row; a fable-reviewed-sha elsewhere stays ----
w = world("b")
main_commit(w, {"other.txt": "o2\n"}, "m1"); merge_main(w, "merge main 1")
main_commit(w, {"main2.txt": "two\n"}, "m2"); H = merge_main(w, "merge main 2")
R = w["r"]; url = publish(w, "b", H)
old_fable = "d" * 40
bind("b", url, R, fable=old_fable)
rc, out = rebind("b", apply=True)
check(f"2 two main merges rebind ({out[-300:]})", rc == 0 and "2 merge(s), each of main into the branch" in out
      and bq.sget("b", "reviewed-sha") == H and bq.sget("b", "ready-sha") == H)
check("2 a fable-reviewed-sha at another commit stays; the output says so",
      bq.sget("b", "fable-reviewed-sha") == old_fable and "fable-reviewed-sha dddddddd is not the reviewed head; it stays" in out)

# ---- (3) heads that are refused ----
w = world("c")   # a hand edit in the merge (a file the PR does not touch)
main_commit(w, {"other.txt": "o2\n"}, "m1")
g(w["seed"], "merge", "-q", "--no-ff", "--no-commit", "main"); write(w["seed"], {"b.txt": "sneaky\n"}); g(w["seed"], "add", "-A")
g(w["seed"], "commit", "-q", "-m", "merge main"); H = g(w["seed"], "rev-parse", "HEAD")
bind("c", publish(w, "c", H), w["r"])
refused("c", "no-hand-edits", "differs in b.txt (a hand edit)", "3 hand edit in the merge")

w = world("d")   # an ordinary commit after R, then a merge of main
commit(w["seed"], {"pr.txt": "pr changed after review\n"}, "late fix"); main_commit(w, {"other.txt": "o2\n"}, "m1"); H = merge_main(w)
bind("d", publish(w, "d", H), w["r"])
refused("d", "merges-only", "is an ordinary commit after the review", "3 ordinary commit after R")

w = world("e")   # main changes the PR's line 1: a conflict, resolved by hand with main's text
main_commit(w, {"a.txt": a_with(l1="MAIN line 1")}, "m1")
g(w["seed"], "merge", "-q", "--no-ff", "--no-edit", "main", ok=False)
write(w["seed"], {"a.txt": a_with(l1="MAIN line 1")}); g(w["seed"], "add", "-A"); g(w["seed"], "commit", "-q", "--no-edit")
H = g(w["seed"], "rev-parse", "HEAD"); check("3 setup: the conflict merge is a two-parent merge", len(g(w["seed"], "rev-list", "--parents", "-1", H).split()) == 3)
bind("e", publish(w, "e", H), w["r"])
refused("e", "no-hand-edits", "conflicts in a.txt; the resolution was made by hand", "3 conflict resolution in a PR file")

w = world("f")   # main changes a PR file away from the PR's line: a clean merge, but the PR's own diff is not the reviewed one
main_commit(w, {"a.txt": a_with(l9="main line 9")}, "m1"); H = merge_main(w)
bind("f", publish(w, "f", H), w["r"])
out = refused("f", "pr-diff-unchanged", "the PR's own diff changed in a/a.txt b/a.txt", "3 main changed a PR file")
check("3 main changed a PR file: the first three checks passed", all(f"ok   {c}:" in out for c in ("ancestry", "merges-only", "no-hand-edits")))
check("3 main changed a PR file: only a.txt is named", "pr.txt" not in out.split("FAIL", 1)[-1] and "bin.dat" not in out.split("FAIL", 1)[-1])

w = world("g")   # a merge of a side branch that is not on main
g(w["seed"], "checkout", "-q", "-b", "side", w["m0"]); commit(w["seed"], {"side.txt": "s\n"}, "side"); g(w["seed"], "checkout", "-q", "pr")
g(w["seed"], "merge", "-q", "--no-ff", "--no-edit", "side"); H = g(w["seed"], "rev-parse", "HEAD")
bind("g", publish(w, "g", H), w["r"])
refused("g", "merges-only", "is not on main", "3 merge of a non-main branch")

w = world("h")   # the branch was rewritten (amend + force-push): R is not in H
g(w["seed"], "commit", "-q", "--amend", "-m", "pr change, reworded"); H = g(w["seed"], "rev-parse", "HEAD")
bind("h", publish(w, "h", H), w["r"])
refused("h", "ancestry", "is not in the PR head", "3 rewritten branch")

w = world("i")   # the merge made from the main side: first parent main, second parent R
m1 = main_commit(w, {"other.txt": "o2\n"}, "m1")
g(w["seed"], "checkout", "-q", "--detach", m1); g(w["seed"], "merge", "-q", "--no-ff", "--no-edit", "pr"); H = g(w["seed"], "rev-parse", "HEAD")
g(w["seed"], "checkout", "-q", "pr")
bind("i", publish(w, "i", H), w["r"])
refused("i", "merges-only", "is neither the reviewed head nor a merge after it", "3 merge made from the main side")

# ---- (4) refused before any git check ----
w = world("j")
main_commit(w, {"other.txt": "o2\n"}, "m1"); H = merge_main(w); R = w["r"]; url = publish(w, "j", H)
bind("j", url, R, status="reviewing")
refused("j", None, "status is 'reviewing'; rebind only an item that has ended", "4 item still running")
bind("j", url, R); bq.sdel("j", "reviewed-sha")
refused("j", None, "reviewed-sha is missing", "4 no reviewed-sha")
bind("j", url, "dirty:" + R)
refused("j", None, "not a clean commit SHA (dirty:", "4 dirty reviewed-sha")
bind("j", url, R, ready="e" * 40)
refused("j", None, "ready-sha eeeeeeee is not the reviewed head", "4 ready-sha bound elsewhere")
bind("j", url, R); PR.pop(url)
refused("j", None, f"cannot read {url} from GitHub", "4 GitHub unreadable")
PR[url] = {"state": "CLOSED", "headRefOid": H, "baseRefName": "main"}
refused("j", None, "is CLOSED, not open", "4 closed PR")
PR[url] = {"state": "OPEN", "headRefOid": H, "baseRefName": "release"}
refused("j", None, "targets release, not the item's base main", "4 another base")
PR[url] = {"state": "OPEN", "headRefOid": "zz", "baseRefName": "main"}
refused("j", None, "GitHub gave no head SHA", "4 no head SHA")
PR[url] = {"state": "OPEN", "headRefOid": H, "baseRefName": "main"}
rc, out = rebind("j"); check(f"4 the same item passes once its state is right ({out[-200:]})", rc == 0 and "dry run: every check passed" in out)
rc, out = rebind("nosuch"); check("4 an unknown id is refused", rc == 1 and "not in queue.tsv" in out and not os.path.exists(os.path.join(home, "state", "nosuch")))
rc, out = rebind("../a"); check("4 a malformed id is refused", rc == 1 and "not an item id" in out)

# ---- (5) rebind_checks fails closed ----
ok, ch = bq.rebind_checks(w["clone"], "x" * 40, H, H)
check("5 a non-SHA fails the first check", not ok and ch[-1][:2] == ("ancestry", False))
ok, ch = bq.rebind_checks(w["clone"], "1" * 40, H, H)
check("5 a commit the clone lacks fails the first check", not ok and ch[-1][0] == "ancestry" and "not in the agent clone" in ch[-1][2])
ok, ch = bq.rebind_checks(w["clone"], R, H, g(w["seed"], "rev-parse", "main"))
check("5 the checks pass on the pure merge, read straight", ok and [c[0] for c in ch] == ["ancestry", "merges-only", "no-hand-edits", "pr-diff-unchanged"])
check("5 the diff options pin the byte form", all(o in bq.REBIND_DIFF for o in ("--full-index", "--binary", "--no-renames", "--no-textconv", "--no-ext-diff")))

# ---- (6) the label step's note names the rebind path ----
real_sh = bq.sh
bq.sh = lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 0, "", "") if cmd and cmd[0] == "gh" else real_sh(cmd, *a, **k)
bq.pr_info = lambda u: {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": "b" * 40, "baseRefOid": "f" * 40}
bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
bq.money_item = lambda id, areas=None, head=None: False
bq.m10_seat_on = lambda: False
bq.pr_comment = lambda *a, **k: None
bq.DRY = False   # the label step does nothing in a dry run; every gh call above answers from the fake
for n, id, rv in ((41, "k1", "a" * 40), (42, "k2", "dirty:" + "a" * 40)):
    for k, v in (("pr", f"https://github.com/o/r/pull/{n}"), ("status", "done"), ("note", "clean"), ("reviewed-sha", rv), ("pushed-sha", "a" * 40)):
        bq.sset(id, k, v)
    bq.sync_merge_label(id)
n1, n2 = bq.sget("k1", "note") or "", bq.sget("k2", "note") or ""
check(f"6 new commits after a clean review: the note names `bqueue rebind k1` ({n1})",
      "new commits since the last review (reviewed aaaaaaaa, now bbbbbbbb)" in n1 and "`bqueue rebind k1`" in n1
      and "If only main was merged in" in n1 and "docs/howto.d/queue-40-rebind-check.md" in n1)
check("6 the hand recipe stays for a re-checked hand fix", "Otherwise, after re-checking, T3 deletes state/k1/reviewed-sha" in n1)
check(f"6 a dirty review gets no rebind path ({n2})", "rebind" not in n2 and "After re-checking, T3 deletes state/k2/reviewed-sha" in n2)
bq.sh = real_sh; bq.DRY = True

# ---- (8) the owner hold and the note ----
w = world("m")
main_commit(w, {"other.txt": "o2\n"}, "m1"); H = merge_main(w); R = w["r"]; url = publish(w, "m", H)
bind("m", url, R, status="done-blocked"); bq.sset("m", "cleared", "T3 looked")
bq.sset("m", "note", "review round 2: needs Charlie's decision on the fee split")
refused("m", None, "waits on Charlie's decision", "8 done-blocked owner hold with cleared")
check("8 the owner hold still reads as needs-owner-decision", bq.merge_signal_for("done-blocked", bq.sget("m", "note")) == "needs-owner-decision")
bind("m", url, R, status="failed"); bq.sset("m", "note", "agent crashed: exit 3")
refused("m", None, "status is 'failed'; only a done or done-blocked item", "8 failed item")
bind("m", url, R, status="done-blocked"); bq.sset("m", "note", "gates failed: lint")
rc, out = rebind("m", apply=True); nm = bq.sget("m", "note") or ""
check(f"8 a done-blocked reason note is kept, with the rebind sentence after it ({nm})",
      rc == 0 and nm.startswith("gates failed: lint | review binding moved") and bq.sget("m", "reviewed-sha") == H)
w = world("n")
main_commit(w, {"other.txt": "o2\n"}, "m1"); H = merge_main(w); R = w["r"]; url = publish(w, "n", H)
bind("n", url, R); bq.sset("n", "note", "new commits since the last review (reviewed x, now y). It needs a fresh review before merge.")
bq.sset("n", "attention-reason", f"reviewed-{H}")
rc, out = rebind("n", apply=True); nn = bq.sget("n", "note") or ""
check(f"8 the label step's own note for the head is replaced ({nn})", rc == 0 and nn.startswith("review binding moved") and "new commits" not in nn)

# ---- (9) a shared PR whose label the rev-fable row owns ----
w = world("l")
main_commit(w, {"other.txt": "o2\n"}, "m1"); H = merge_main(w); R = w["r"]; url = publish(w, "l", H)
bind("l", url, R, ready=False)
bind("l-rev", url, R, ready=False, fable=False)   # the rev-fable row adopted the PR, then ran its own review loop there
bq.sset("l-rev", "start", "x"); bq.sset("l-rev", "end", "x")
refused("l", None, "l-rev worked on", "9 rebind of the row that does not own the label")
rc, out = rebind("l"); check(f"9 the refusal names the owner's command ({out[-200:]})", "Run `bqueue rebind l-rev` instead." in out)
rc, out = rebind("l-rev", apply=True)
check(f"9 rebind of the label owner moves its reviewed-sha and the original's fable-reviewed-sha ({out[-300:]})",
      rc == 0 and bq.sget("l-rev", "reviewed-sha") == H and bq.sget("l", "fable-reviewed-sha") == H)

# ---- (7) the CLI ----
env = dict(os.environ)
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "rebind", "--help"], capture_output=True, text=True, env=env, cwd=home,
                   timeout=60, stdin=subprocess.DEVNULL)
check("7 `bqueue rebind --help` names --apply", r.returncode == 0 and "--apply" in r.stdout and "--by" in r.stdout)
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "rebind", "nosuch"], capture_output=True, text=True, env=env, cwd=home,
                   timeout=60, stdin=subprocess.DEVNULL)
check(f"7 `bqueue rebind nosuch` exits 1 with the reason ({r.stdout[-200:]}{r.stderr[-200:]})", r.returncode == 1 and "nosuch: refused: not in queue.tsv" in r.stdout)

shutil.rmtree(home, ignore_errors=True); shutil.rmtree(scratch, ignore_errors=True)
if fails:
    print("FAILED:\n  " + "\n  ".join(fails)); sys.exit(1)
print("all probes pass")
