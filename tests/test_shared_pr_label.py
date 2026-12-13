"""queue-42-shared-pr-label-owner: on a PR named by several queue rows, the merge-signal label comes from the row that last
worked on it (state/<id>/start and end), not from file order.
Run: python3 -I tests/test_shared_pr_label.py

A scratch BQ_HOME; gh is a fake that keeps each PR's labels and draft state. Probes:
 (1) label_owners: the continuation filed above its original owns the PR once it has started; a row that never started (or is
     only claimed) is older than one that has; ties go to the later row in file order; a single-row PR keeps its row;
 (2) the continuation running: its status change labels the PR in-progress; the original's status change, the resync and
     `bqueue labels` leave it in-progress (before queue-42 they put needs-owner-decision back);
 (3) the continuation done with clean reviews: the resync and `bqueue labels` sync the continuation (ready-to-merge);
 (4) a single-row PR: unchanged (its done-blocked owner note gives needs-owner-decision, also when it never started);
 (5) two rows that never started: each one's own status change still syncs, as before queue-42 (the tie rule of sync_merge_label).
Against the trunk before queue-42 the probes of (1)-(3) fail (label_owners and resync_labels do not exist there, and the
original's status change and `bqueue labels` relabel the PR needs-owner-decision)."""
import os, io, json, time, shutil, tempfile, contextlib, importlib.util, types
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqshared-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# ---- fakes: queue rows, gh (labels and draft per PR), the CI and Fable gates out of the way ----
def row(id): return {"id": id, "repo": "r", "areas": "docs/x/", "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk", "title": id}
ITEMS = []
HEAD = "c0ffee11" + "0" * 32
PRS = {}   # url -> {"labels": [...], "draft": bool}
EDITS = []
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:3] == ["gh", "pr", "edit"]:
        p = PRS[cmd[3]]; EDITS.append(cmd[3])
        for a, b in zip(cmd, cmd[1:]):
            if a == "--add-label" and b not in p["labels"]: p["labels"].append(b)
            if a == "--remove-label" and b in p["labels"]: p["labels"].remove(b)
        return RR(0)
    if cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd; return RR(0)
    return RR(0)   # gh label create (ensure_merge_labels), gh pr comment: nothing to keep
bq.sh = fake_sh
bq.pr_info = lambda url: {"state": "OPEN", "isDraft": PRS[url]["draft"], "labels": [{"name": l} for l in PRS[url]["labels"]], "headRefOid": HEAD}
bq.parse_tsv = lambda f: list(ITEMS) if os.path.basename(str(f)) == "queue.tsv" else []
bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
bq.money_item = lambda id, areas=None, head=None: False
bq.m10_seat_on = lambda: False
bq.pr_comment = lambda *a, **k: None
bq.unlabeled_prs = lambda: []
bq.DRY = False

OWNER_NOTE = "needs Charlie's decision on 1 item(s) (scope/gate/waiver; see the round-1 review comment); no fix round run"
T0 = time.time() - 6 * 3600
def at(id, key, t, val="2026-12-12 20:00 CET"):
    bq.sset(id, key, val); os.utime(bq.P("state", id, key), (t, t))
def fresh(id, url, status=None, note=None, start=None, end=None, reviewed=None):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    bq.sset(id, "pr", url)
    if status: bq.sset(id, "status", status)
    if note: bq.sset(id, "note", note)
    if start is not None: at(id, "start", start)
    if end is not None: at(id, "end", end)
    if reviewed: bq.sset(id, "reviewed-sha", reviewed)
def pr(url, labels=(), draft=True): PRS[url] = {"labels": list(labels), "draft": draft}
def labels(url): return list(PRS[url]["labels"])
def run_labels():
    out = io.StringIO()
    with contextlib.redirect_stdout(out): bq.cmd_labels(types.SimpleNamespace())
    return [l.split("\t")[0] for l in out.getvalue().splitlines() if l.count("\t") >= 3 and not l.startswith("UNLABELED")]   # log() prints too
owners = getattr(bq, "label_owners", None)
resync = getattr(bq, "resync_labels", None)
check("0 label_owners exists (queue-42)", owners is not None)
check("0 resync_labels exists (queue-42)", resync is not None)
owners = owners or (lambda items: {})
resync = resync or (lambda items: None)

# ---- (1) label_owners ----
U104 = "https://github.com/o/r/pull/104"
CONT, ORIG = "test-curve-01b-protected-row", "test-curve-01-protected-row"
ITEMS[:] = [row(CONT), row(ORIG)]   # the continuation sits before its original in queue.tsv
fresh(ORIG, U104, "done-blocked", OWNER_NOTE, start=T0, end=T0 + 600)
fresh(CONT, U104)
check("1 continuation queued (never started): the original that ran owns the PR", owners(ITEMS).get(U104) == ORIG)
bq.sset(CONT, "status", "claimed")
check("1 continuation only claimed (no start yet): still the original", owners(ITEMS).get(U104) == ORIG)
at(CONT, "start", T0 + 1200)
check("1 continuation started after the original ended: it owns the PR though it is earlier in file order", owners(ITEMS).get(U104) == CONT)
at(ORIG, "start", T0 + 1800)
check("1 the original runs again later: the original owns it again", owners(ITEMS).get(U104) == ORIG)
fresh(ORIG, U104, start=T0, end=T0 + 600); fresh(CONT, U104, start=T0 + 300, end=T0 + 600)
check("1 same last-work time: the later row in file order", owners(ITEMS).get(U104) == ORIG)
ITEMS[:] = [row(ORIG), row(CONT)]
check("1 same last-work time, rows swapped: the later row in file order", owners(ITEMS).get(U104) == CONT)
fresh(ORIG, U104); fresh(CONT, U104)
check("1 neither started: the later row in file order (the rule before queue-42)", owners(ITEMS).get(U104) == CONT)

# ---- (2) the continuation running ----
ITEMS[:] = [row(CONT), row(ORIG)]
fresh(ORIG, U104, "done-blocked", OWNER_NOTE, start=T0, end=T0 + 600)
fresh(CONT, U104, start=T0 + 1200)
pr(U104, ["needs-owner-decision"])
bq.setstatus(CONT, "implementing")
check("2 continuation running: its status change labels the PR in-progress", labels(U104) == ["in-progress"])
EDITS.clear()
bq.setstatus(ORIG, "done-blocked", OWNER_NOTE)   # e.g. secret-clear or T3 re-setting the original
check("2 a status change of the older original does not relabel", labels(U104) == ["in-progress"] and U104 not in EDITS)
check("2 sync_merge_label of the original returns without a change", bq.sync_merge_label(ORIG) is None and labels(U104) == ["in-progress"])
check("2 the resync syncs nothing (the owner is still running)", resync(ITEMS) == [] and labels(U104) == ["in-progress"])
check("2 `bqueue labels` skips the original", ORIG not in run_labels() and labels(U104) == ["in-progress"])
check("2 the label is in-progress, not needs-owner-decision", "needs-owner-decision" not in labels(U104))

# ---- (3) the continuation done with clean reviews ----
bq.sset(CONT, "reviewed-sha", HEAD)
bq.setstatus(CONT, "done", "clean after review round 0"); at(CONT, "end", T0 + 2400)
check("3 continuation done with clean reviews: ready-to-merge", labels(U104) == ["ready-to-merge"] and not PRS[U104]["draft"])
pr(U104, ["needs-owner-decision"])   # as the old resync left it
check("3 the resync syncs the continuation, not the original", resync(ITEMS) == [CONT] and labels(U104) == ["ready-to-merge"])
pr(U104, ["needs-owner-decision"])
ids = run_labels()
check("3 `bqueue labels` syncs the continuation, not the original", ids == [CONT] and labels(U104) == ["ready-to-merge"])

# ---- (4) a single-row PR: unchanged ----
U5 = "https://github.com/o/r/pull/5"
ITEMS[:] = [row(CONT), row(ORIG), row("solo-x")]
fresh("solo-x", U5, "done-blocked", OWNER_NOTE, start=T0, end=T0 + 60); pr(U5)
check("4 single-row PR: its row owns it", owners(ITEMS).get(U5) == "solo-x")
check("4 single-row PR: the resync labels it from its own status", "solo-x" in (resync(ITEMS) or []) and labels(U5) == ["needs-owner-decision"])
fresh("solo-x", U5, "done-blocked", OWNER_NOTE); pr(U5)
check("4 single-row PR, never started: still its row's label", owners(ITEMS).get(U5) == "solo-x"
      and bq.sync_merge_label("solo-x") == "needs-owner-decision" and labels(U5) == ["needs-owner-decision"])

# ---- (5) a tie in sync_merge_label: both rows sync their own status change, as before ----
U7 = "https://github.com/o/r/pull/7"
ITEMS[:] = [row("tie-a"), row("tie-b")]
fresh("tie-a", U7, "done"); fresh("tie-b", U7, "done-blocked", OWNER_NOTE); pr(U7)
check("5 neither started: the earlier row's own status change still syncs", bq.sync_merge_label("tie-a") == "ready-to-merge")
check("5 neither started: the later row's too", bq.sync_merge_label("tie-b") == "needs-owner-decision" and labels(U7) == ["needs-owner-decision"])

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL: " + ", ".join(fails)); raise SystemExit(1)
print("ok: shared PR label owner (queue-42)")
