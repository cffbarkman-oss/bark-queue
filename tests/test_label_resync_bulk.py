"""cw-label-resync-bulk: the label resync leaves a held draft PR alone when the bulk open list shows nothing to change.
Run: python3 -I tests/test_label_resync_bulk.py (scratch BQ_HOME, fake gh, no network)

 1  random item states (fixed seed): whenever label_settled answers, a full sync_merge_label on the same PR returns that label,
    makes no gh write and changes no state file; it never answers ready-to-merge, in-progress or on-hold
 2  the resync: a settled PR costs no gh pr view; a PR that needs any change is read afresh before the write
 3  fail closed: a missing or odd field, an old or unknown list, a moved head: the full sync runs
 4  the bulk list asks for isDraft; listed_pr makes no gh call
 5  a PR synced in this poll, or whose approval or binding changed, gets the full check
 6  a secret recorded during a sync holds the PR"""
import os, json, time, random, shutil, tempfile, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqresync-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="", BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings(); LOG = []; bq.log = LOG.append
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# ---- a fake GitHub ----
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
PRS, VIEWS, WRITES, LISTS, ORDER = {}, [], [], [], []   # url -> {"head", "labels", "draft"}
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:3] == ["gh", "pr", "list"]:
        LISTS.append(cmd); return RR(0, json.dumps([listed(u) for u in PRS]))
    if cmd[:3] == ["gh", "pr", "edit"]:
        p = PRS[cmd[3]]; WRITES.append(cmd); ORDER.append(("write", cmd[3]))
        for a, b in zip(cmd, cmd[1:]):
            if a == "--add-label" and b not in p["labels"]: p["labels"].append(b)
            if a == "--remove-label" and b in p["labels"]: p["labels"].remove(b)
    elif cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd; WRITES.append(cmd); ORDER.append(("write", cmd[3]))
    elif cmd[:3] == ["gh", "pr", "comment"]: WRITES.append(cmd); ORDER.append(("write", cmd[3]))
    return RR(0)
def listed(url):
    p = PRS[url]
    return {"number": int(url.rsplit("/", 1)[1]), "url": url, "headRefOid": p["head"], "baseRefName": "main", "headRefName": "b",
            "labels": [{"name": l, "color": "x"} for l in p["labels"]], "isDraft": p["draft"]}
def view(url):
    VIEWS.append(url); ORDER.append(("view", url)); p = PRS[url]
    return {"state": "OPEN", "isDraft": p["draft"], "labels": [{"name": l} for l in p["labels"]], "headRefOid": p["head"], "baseRefOid": "b" * 40}
def row(id): return {"id": id, "repo": "r", "areas": "docs/x/", "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk", "title": id}
ITEMS = []
bq.sh = fake_sh; bq.pr_info = view; bq.gh_sched = lambda cmd, *a, **k: fake_sh(cmd)
bq.parse_tsv = lambda f: list(ITEMS) if os.path.basename(str(f)) == "queue.tsv" else []
CI = [[]]
bq.ci_unexpected_failures = lambda id, url, head, labels=None: CI[0]
bq.money_item = lambda id, areas=None, head=None: False
bq.m10_seat_on = lambda: False
bq.stale_base_gate = lambda id, row, head: ("ready-to-merge", None, None)
bq.ensure_merge_labels = lambda *a, **k: None
bq.DRY = False
H, H2, U = "a1" * 20, "b2" * 20, lambda n: f"https://github.com/o/r/pull/{n}"
OWNER_NOTE = "needs Charlie's decision on 1 item(s); see the review comment"
def put(id, **keys):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    for k, v in keys.items():
        if v is not None: bq.sset(id, k.replace("_", "-"), v)
def snap(id):
    d = bq.P("state", id); return {n: open(os.path.join(d, n)).read() for n in sorted(os.listdir(d))}
def clear(): VIEWS.clear(); WRITES.clear(); LISTS.clear(); ORDER.clear()

# ---- (1) whenever it answers, the full sync changes nothing ----
rng = random.Random(20261225); ITEMS[:] = [row("m")]; answered = {}; wrong = []
for n in range(6000):
    keys = dict(pr=U(1), status=rng.choice(("done", "done", "done-blocked", "done-blocked", "failed")),
                note=rng.choice(("clean", "clean", "2 blocking findings left", OWNER_NOTE, bq.MAIN_RED_NOTE)),
                reviewed_sha=rng.choice((None, H, H2, H2, "dirty:" + H)), ready_sha=rng.choice((None, None, H, H2)), pushed_sha=rng.choice((None, H, H2)),
                attention_reason=rng.choice((None, f"reviewed-{H}", f"reviewed-{H}", f"pushed-{H}", H, f"reviewed-{H2}")),
                attention_commented=rng.choice((None, "2026-12-20", "2026-12-20")), on_hold=rng.choice((None,) * 9 + ("x",)),
                cleared=rng.choice((None, None, "T3")), owner_approved=rng.choice((None, None, "owner 2026-12-08 yes", "undated")),
                secret_hit=rng.choice((None,) * 5 + ("t\tlogs/x\tk",)), needs_fable_review=rng.choice((None, None, None, "1")))
    put("m", **keys)
    labels = rng.choice(([], ["needs-attention"], ["needs-attention"], ["needs-attention", "other"], ["needs-owner-decision"], ["needs-owner-decision"],
                         ["in-progress"], ["ready-to-merge"], ["needs-attention", "ready-to-merge"], ["on-hold"], ["needs-attention", "on-hold"]))
    PRS.clear(); PRS[U(1)] = {"head": H, "labels": list(labels), "draft": rng.random() < 0.7}
    CI[0] = rng.choice(([], ["gate x"], None))
    got = bq.label_settled("m", U(1), listed(U(1)))
    if got is None: continue
    answered[got] = answered.get(got, 0) + 1
    before = snap("m"); clear(); full = bq.sync_merge_label("m")
    if full != got or WRITES or snap("m") != before: wrong.append((keys, labels, got, full, list(WRITES)))
check(f"1 the full sync agrees and changes nothing ({len(wrong)} cases differ, first {wrong[:1]})", not wrong)
check(f"1 only held labels, both of them, often enough to mean something ({answered})",
      set(answered) == {"needs-attention", "needs-owner-decision"} and min(answered.values()) >= 20)
CI[0] = []

# ---- (2) the resync ----
def prime():
    """A full sync of every row in an earlier poll, as the first resync after a start does; the PRs are then put back."""
    bq._label_seen.clear()
    keep = json.loads(json.dumps(PRS)); states = {i["id"]: snap(i["id"]) for i in ITEMS}
    for i in ITEMS: bq.sync_merge_label(i["id"])
    PRS.clear(); PRS.update(keep)
    for id, st in states.items():
        shutil.rmtree(bq.P("state", id)); os.makedirs(bq.P("state", id))
        for k, v in st.items(): open(bq.P("state", id, k), "w").write(v)
    bq._gh_poll_id[0] += 1
held = dict(status="done-blocked", note="2 blocking findings left", attention_commented="x")
def scene():
    ITEMS[:] = [row(i) for i in ("held", "ask", "moved", "clean", "green", "stale-label", "undrafted")]
    PRS.clear()
    put("held", pr=U(1), **held); PRS[U(1)] = {"head": H, "labels": ["needs-attention"], "draft": True}
    put("ask", pr=U(2), **dict(held, note=OWNER_NOTE)); PRS[U(2)] = {"head": H, "labels": ["needs-owner-decision"], "draft": True}
    put("moved", pr=U(3), status="done", note="x", reviewed_sha=H2, attention_reason=f"reviewed-{H}", attention_commented="x"); PRS[U(3)] = {"head": H, "labels": ["needs-attention"], "draft": True}
    put("clean", pr=U(4), status="done", note="clean", reviewed_sha=H); PRS[U(4)] = {"head": H, "labels": ["in-progress"], "draft": True}
    put("green", pr=U(5), status="done", note="clean", reviewed_sha=H, ready_sha=H); PRS[U(5)] = {"head": H, "labels": ["ready-to-merge"], "draft": False}
    put("stale-label", pr=U(6), **held); PRS[U(6)] = {"head": H, "labels": ["in-progress"], "draft": True}
    put("undrafted", pr=U(7), **held); PRS[U(7)] = {"head": H, "labels": ["needs-attention"], "draft": False}
    prime(); bq._prcache.clear(); bq._final_prs.clear(); bq.fetch_open_pr_list("r"); clear()
ALL = list(("held", "ask", "moved", "clean", "green", "stale-label", "undrafted"))
scene(); ids = bq.resync_labels(ITEMS)
check("2 every ended row is handled", ids == ALL)
check(f"2 the three settled PRs are not read, the other four are ({[v[-1] for v in VIEWS]})", sorted(VIEWS) == [U(4), U(5), U(6), U(7)])
check("2 labels and draft states come out right", [(p["labels"], p["draft"]) for p in PRS.values()] ==
      [(["needs-attention"], True), (["needs-owner-decision"], True), (["needs-attention"], True), (["ready-to-merge"], False), (["ready-to-merge"], False),
       (["needs-attention"], True), (["needs-attention"], True)])
check("2 every write follows a fresh read of the same PR", ORDER and all(("view", u) in ORDER[:k] for k, (w, u) in enumerate(ORDER) if w == "write"))
after = json.dumps(PRS)
_settled = bq.label_unchanged; bq.label_unchanged = lambda *a: None
scene(); bq.resync_labels(ITEMS); bq.label_unchanged = _settled
check("2 the same end state as with every PR read", json.dumps(PRS) == after and len(VIEWS) == 7)

# ---- (3) fail closed ----
def one(change=None, age=0, **keys):
    """The settled 'held' PR with one thing changed in its listed row; returns the PRs read by the resync."""
    ITEMS[:] = [row("held")]; PRS.clear(); put("held", **dict(dict(held, pr=U(1)), **keys)); PRS[U(1)] = {"head": H, "labels": ["needs-attention"], "draft": True}
    prime(); p = listed(U(1)); change = change or {}
    for k, v in change.items():
        if v == "DROP": p.pop(k)
        else: p[k] = v
    bq._final_prs.clear(); bq._prcache.clear(); clear()
    real = bq.gh_sched; bq.gh_sched = lambda cmd, *a, **k: RR(0, json.dumps([p]))
    try: bq.resync_labels(ITEMS)
    finally: bq.gh_sched = real
    return list(VIEWS)
check("3 the unchanged row is settled", one() == [])
for k in ("headRefOid", "labels", "isDraft"): check(f"3 {k} missing: read", one({k: "DROP"}) == [U(1)])
for k, v in (("headRefOid", ""), ("headRefOid", None), ("headRefOid", H[:12]), ("labels", None), ("labels", [{}]), ("labels", ["needs-attention", 3]), ("isDraft", None),
             ("isDraft", "true"), ("isDraft", False), ("labels", []), ("labels", [{"name": "ready-to-merge"}]), ("labels", [{"name": "needs-attention"}, {"name": "ready-to-merge"}])):
    check(f"3 {k} = {v!r}: read", one({k: v}) == [U(1)])
check("3 a list older than gh_poll_seconds is not used", (one(), bq._prcache.__setitem__(("raw", "r"), (time.time() - bq.SETTINGS["gh_poll_seconds"] - 1, [listed(U(1))], bq._gh_poll_id[0])), bq.listed_pr(U(1)))[2] is None)
check("3 a list of an earlier poll is not used", (one(), bq._gh_poll_id.__setitem__(0, bq._gh_poll_id[0] + 1), bq.listed_pr(U(1)))[2] is None)
check("3 a malformed label name: read", one({"labels": [{"name": []}]}) == [U(1)])
check("3 the comment is not posted yet: read, then posted", one(attention_commented=None) == [U(1)] and any(c[2] == "comment" for c in WRITES))
check("3 T3 cleared it: read", one(cleared="T3") == [U(1)])
check("3 an owner approval: read", one(owner_approved="owner 2026-12-08 yes") == [U(1)])
bound = dict(status="done", note="x", reviewed_sha=H2, attention_reason=f"reviewed-{H}")
check("3 head not the reviewed one, note written for it: settled", one(**bound) == [])
check("3 the head moved again (no note for it yet): read", one({"headRefOid": "c3" * 20}, **bound) == [U(1)])
check("3 the head is the reviewed one again: read", one({"headRefOid": H2}, **bound) == [U(1)])
check("3 listed_pr: unknown repo, unlisted PR, no list", bq.listed_pr("https://github.com/x/y/pull/1") is None and bq.listed_pr(U(99)) is None and (bq._prcache.clear(), bq.listed_pr(U(1)))[1] is None)

# ---- (4) the list ----
scene(); bq._prcache.clear(); clear(); bq.fetch_open_pr_list("r")
check("4 one list call, with isDraft", len(LISTS) == 1 and "isDraft" in LISTS[0][-1].split(","))
clear(); check("4 listed_pr reads that list, no gh call", bq.listed_pr(U(4))["isDraft"] is True and not LISTS and not VIEWS)

# ---- (5) a stale snapshot or changed state gets the full check ----
check("5 settled before", one(**bound) == [])
bq.sset("held", "owner-approved", "owner 2026-12-08 yes")
check("5 an approval readies it", bq.sync_merge_label("held") == "ready-to-merge" and PRS[U(1)]["draft"] is False)
bq.sdel("held", "owner-approved"); bq.sdel("held", "ready-sha"); clear()
bq.resync_labels(ITEMS)
check("5 a withdrawn approval is corrected in the same poll", VIEWS == [U(1)] and PRS[U(1)]["labels"] == ["needs-attention"] and PRS[U(1)]["draft"] is True)
clear(); bq.resync_labels(ITEMS)
check("5 a full sync in this poll is not trusted by this poll's list", VIEWS == [U(1)])
bq._gh_poll_id[0] += 1; clear(); bq.resync_labels(ITEMS)
check("5 the next poll lists once and skips it", VIEWS == [] and len(LISTS) == 1)
bq.sset("held", "reviewed-sha", "c3" * 20); clear(); bq.resync_labels(ITEMS)
check("5 another mismatching reviewed-sha is read", VIEWS == [U(1)])
bq._label_seen.clear(); clear(); bq.resync_labels(ITEMS)
check("5 without an earlier full sync it is read", VIEWS == [U(1)])

# Another process (bqueue labels) readies the PR after this poll's prefetch, and the approval is withdrawn again.
for during in (False, True):
    check("5 settled before the other process", one(**bound) == [])
    mine = dict(bq._label_seen)
    def other_process():
        bq.sset("held", "owner-approved", "owner 2026-12-08 yes")
        bq._label_seen.clear()
        assert bq.sync_merge_label("held") == "ready-to-merge"
        bq.sdel("held", "owner-approved"); bq.sdel("held", "ready-sha")
        bq._label_seen.clear(); bq._label_seen.update(mine); clear()
    if not during: other_process(); bq.resync_labels(ITEMS)
    else:
        real = bq.gh_sched
        def racing(cmd, *a, **k):
            r = real(cmd); bq.gh_sched = real; other_process(); return r
        bq.gh_sched = racing
        try: bq.resync_labels(ITEMS)
        finally: bq.gh_sched = real
    check(f"5 another process's readiness is corrected (during the list: {during})", VIEWS == [U(1)] and PRS[U(1)]["labels"] == ["needs-attention"] and PRS[U(1)]["draft"] is True)

# ---- (6) a secret recorded during the sync ----
import bqlib.models as M
ITEMS[:] = [row("s")]; _sset = M.sset
def secret_case(at):
    put("s", pr=U(8), status="done", note="clean", reviewed_sha=H); PRS.clear(); PRS[U(8)] = {"head": H, "labels": ["in-progress"], "draft": True}
    mark = lambda: bq.sset("s", "secret-hit", "t	logs/x	k")
    if at == "view": M.pr_info = lambda u: (mark(), view(u))[1]
    elif at == "ci": M.ci_unexpected_failures = lambda *a, **k: (mark(), [])[1]
    elif at == "edit": M.sh = lambda cmd, *a, **k: (mark() if cmd[:3] == ["gh", "pr", "edit"] else None, fake_sh(cmd))[1]
    elif at == "sha": M.sset = lambda i, k, v: (mark() if k == "ready-sha" else None, _sset(i, k, v))[1]
    else: M.sh = lambda cmd, *a, **k: (mark() if cmd[:3] == ["gh", "pr", "ready"] and "--undo" not in cmd else None, fake_sh(cmd))[1]
    try: got = bq.sync_merge_label("s")
    finally: M.pr_info = view; M.ci_unexpected_failures = lambda *a, **k: CI[0]; M.sh = fake_sh; M.sset = _sset
    return got == "needs-attention" and PRS[U(8)]["labels"] == ["needs-attention"] and PRS[U(8)]["draft"] is True and not bq.sget("s", "ready-sha")
for at in ("view", "ci", "ready", "edit", "sha"): check(f"6 a secret recorded at {at} holds the PR", secret_case(at))

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL"); [print(" -", f) for f in fails]; raise SystemExit(1)
print("all probes pass")
