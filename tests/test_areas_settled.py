"""queue-62 (T3 18 Dec 2026): a settled row leaves its implicit registers (queue-49) out of commit-scope-areas.tsv, so the
signed file stays under BLOOM's 1 MiB checker limit. Run: python3 -I tests/test_areas_settled.py (no network, no gh, scratch BQ_HOME).
Probes: (1) settled = terminal, finished more than implicit_areas_settled_days (3) ago, PR not open; every other row keeps them;
(2) a missing, unreadable or hour-old saved open-PR list (state/open-prs-<repo>.json) keeps them; (3) the setting (0 = off, wider window);
(4) declared areas never change; (5) bqlib.github.open_prs saves each full read, a failed read saves nothing."""
import os, sys, tempfile, importlib.util, json, shutil, atexit, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BQ_PY = os.path.join(ROOT, "bqueue.py")
home = tempfile.mkdtemp(prefix="bqtest-settled-")
atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_PUBLISHED_AREAS", "BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
json.dump({"BLOOM": {"slug": "o/BLOOM", "trunk": "main", "path": "/srv/fake/BLOOM", "check": "npm run check"},
           "bark-queue": {"slug": "o/bark-queue", "trunk": "main", "path": "/srv/fake/bark-queue", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
SETTINGS_FILE = os.path.join(home, "settings.json")
def settings(d): json.dump(d, open(SETTINGS_FILE, "w"))
settings({})
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
PROT = "docs/audit/protected-changes.md"
P_PLAIN = "Change the parser.\n"
P_PROT = "Add a row to docs/audit/protected-changes.md for the new region.\n"
for name, text in (("plain.md", P_PLAIN), ("prot.md", P_PROT)): open(os.path.join(home, "prompts", name), "w").write(text)

spec = importlib.util.spec_from_file_location("bq", BQ_PY)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fails = []
def check(name, cond):
    if not cond: fails.append(name)

SIX = ["README.md", "docs/package-index.md", "docs/architecture.md", "docs/state-of-the-project.md",
       "docs/research/bark-map.md", "docs/review/attack-surface.md"]
# the trunk, as the runner sees it: files (blobs) and directories per checkout; FRAG_ON puts the queue-31 fragment README on
# BLOOM's trunk (that mapping is then active: every BLOOM code row may write its own fragment)
FRAG = "docs/audit/protected-changes.d/README.md"
BLOBS = {"/srv/fake/BLOOM": set(SIX) | {"HOWTO.md"}, "/srv/fake/bark-queue": {"HOWTO.md"}}
def frag(on):
    (BLOBS["/srv/fake/BLOOM"].add if on else BLOBS["/srv/fake/BLOOM"].discard)(FRAG); bq._FRAG_CACHE.clear()
DIRS = {"/srv/fake/BLOOM": {"docs", "docs/research"}}
def fake_git_blob(root, ref, path):
    if root == "/srv/fake/broken": return None
    return ref == "origin/main" and path in BLOBS.get(root, set())
def fake_git_has(root, ref, path):
    if root == "/srv/fake/broken": return None
    return ref == "origin/main" and (path in BLOBS.get(root, set()) or path in DIRS.get(root, set()))
bq._git_blob = fake_git_blob; bq._git_has = fake_git_has
def reset(): bq._FRAG_CACHE.clear(); bq.reload_settings()
import time
def saved(repo, urls, age=0):
    json.dump({"at": time.time() - age, "urls": urls}, open(os.path.join(home, "state", f"open-prs-{repo}.json"), "w"))
def unsaved(repo):
    try: os.remove(os.path.join(home, "state", f"open-prs-{repo}.json"))
    except OSError: pass
def row(id, areas="packages/a/", kind="code", repo="BLOOM"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "plain.md", "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): <summary>", "title": "t", "adopt": "-", "kind": kind, "review_model": "-"}
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
    open(bq.HELD_TSV, "w").write(bq.HEADER)
def areas_rows():
    bq.write_areas_file()
    return dict(l.split("\t", 1) for l in open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()[1:])
def state(id, status=None, days=None, pr=None):
    d = os.path.join(home, "state", id); os.makedirs(d, exist_ok=True)
    if status: open(os.path.join(d, "status"), "w").write(status)
    if days is not None:
        e = os.path.join(d, "end"); open(e, "w").write("x"); t = time.time() - days * 86400; os.utime(e, (t, t))
    if pr: open(os.path.join(d, "pr"), "w").write(pr)
U = "https://github.com/o/BLOOM/pull/"
FULL = "packages/a/," + ",".join(SIX)
reset()
ids = {"live": None, "new-done": ("done", 1, U + "1"), "old-merged": ("done", 5, U + "2"), "old-open": ("done-blocked", 5, U + "3"),
       "old-nopr": ("no-changes", 5, None), "old-failed": ("failed", 9, U + "4"), "old-nostatus-end": (None, 9, None)}
for k, v in ids.items():
    if v: state(k, *v)
write_queue([row(k) for k in ids] + [row("old-research", "docs/x.md", kind="research")])
state("old-research", "done", 9)
saved("BLOOM", [U + "3"])
r = areas_rows()
check("1 a queued row keeps its registers", r["live"] == FULL)
check("1 a row finished 1 day ago keeps them (its merge's push run)", r["new-done"] == FULL)
check("1 an old finished row whose PR is closed or merged drops them", r["old-merged"] == "packages/a/")
check("1 an old finished row whose PR is still open keeps them", r["old-open"] == FULL)
check("1 an old no-changes row with no PR drops them", r["old-nopr"] == "packages/a/")
check("1 an old failed row with a closed PR drops them", r["old-failed"] == "packages/a/")
check("1 a row with no terminal status keeps them", r["old-nostatus-end"] == FULL)
check("1 a research row is unchanged", r["old-research"] == "docs/x.md")
# a repo whose list is never read (bark-recon after t226) does not make BLOOM's list unknown
write_queue([row(k) for k in ids] + [row("recon-old", "packages/r/", repo="bark-recon")]); state("recon-old", "done", 9, "https://github.com/o/bark-recon/pull/9")
check("1 an unread list of another repo does not block BLOOM's rows", areas_rows()["old-merged"] == "packages/a/")
write_queue([row(k) for k in ids] + [row("old-research", "docs/x.md", kind="research")])
# (2) a missing or stale saved list keeps everything
unsaved("BLOOM")
check("2 no saved PR list keeps every row's registers", areas_rows()["old-merged"] == FULL)
saved("BLOOM", [U + "3"], age=7200)
check("2 a saved list over an hour old is ignored", areas_rows()["old-merged"] == FULL)
open(os.path.join(home, "state", "open-prs-BLOOM.json"), "w").write("{not json")
check("2 an unreadable saved list keeps them", areas_rows()["old-merged"] == FULL)
saved("BLOOM", [U + "3"])
r = areas_rows()
check("2 a fresh saved list is used", r["old-merged"] == "packages/a/" and r["old-open"] == FULL)
# (3) settings: 0 turns it off; a larger window keeps more
settings({"implicit_areas_settled_days": 0}); reset()
check("3 settled_days 0 keeps every row's registers", areas_rows()["old-merged"] == FULL)
settings({"implicit_areas_settled_days": 7}); reset()
r = areas_rows()
check("3 a 7-day window keeps a row finished 5 days ago", r["old-merged"] == FULL and r["old-failed"] == "packages/a/")
settings({}); reset()
check("4 declared areas never change", bq.areas_of(row("old-merged")) == ["packages/a/"])
# (5) bqlib.github.open_prs saves the list it read in full; a failed read saves nothing
gh = sys.modules["bqlib.github"]
os.environ.pop("BQ_FIXTURE_PRS", None)
def fake_sched(cmd, *a, **k):
    if cmd[:3] == ["gh", "pr", "list"]:
        return subprocess.CompletedProcess(cmd, 0, json.dumps([{"number": 7, "url": U + "7", "headRefOid": "a" * 40,
                                           "baseRefName": "main", "headRefName": "x", "labels": []}]), "")
    return subprocess.CompletedProcess(cmd, 0, "f.txt\n", "")
gh.gh_sched = fake_sched; gh._prcache.clear(); unsaved("BLOOM")
lst = gh.open_prs("BLOOM")
got = json.load(open(os.path.join(home, "state", "open-prs-BLOOM.json")))
check("5 a full read saves its URLs", lst is not None and got["urls"] == [U + "7"] and time.time() - got["at"] < 60)
gh.gh_sched = lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, "", "boom"); gh._prcache.clear(); unsaved("BLOOM")
check("5 a failed read saves nothing", gh.open_prs("BLOOM") is None and not os.path.exists(os.path.join(home, "state", "open-prs-BLOOM.json")))
if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("ok: settled rows drop implicit areas (queue-62)")
