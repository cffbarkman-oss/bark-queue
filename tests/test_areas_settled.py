"""queue-62 (T3 18 Dec 2026, rule fixed after review round 0): a settled row leaves its implicit registers (queue-49) out of
commit-scope-areas.tsv, so the signed file stays under BLOOM's 1 MiB checker limit. Run: python3 -I tests/test_areas_settled.py
(no network, no gh, scratch BQ_HOME).
Probes: (1) settled = terminal, ended more than implicit_areas_settled_days (3) ago, and no PR, or a PR that GitHub recorded as
closed (state/<id>/pr-closed-at) more than that long ago, that no saved open-PR list names, and that was not seen open after
that close. Every other row keeps them, and so does every unknown (a merge whose close is not recorded yet, a pr-closed-at
older than the pr file, an unparseable one). (2) A missing, old or unreadable saved list only loses the open evidence: rows
whose PR closed long ago still drop them, so the file never grows back over the limit. (3) The setting (0 = off, wider
window). (4) Declared areas never change. (5) bqlib.github.open_prs saves each full read and its seen times through a temp
name of the process; a failed read saves nothing. (6) A live row that can carry a row's commits keeps that row's
registers: the same PR, a superseded-PR marker in its title, its queue branch; along a chain of continuations too. And the
other way: a row that worked on a live row's branch (or the branch of an id with no row) keeps them, PR or not."""
import os, sys, tempfile, importlib.util, json, shutil, atexit, subprocess, time, datetime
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
P_PLAIN = "Change the parser.\n"
open(os.path.join(home, "prompts", "plain.md"), "w").write(P_PLAIN)

spec = importlib.util.spec_from_file_location("bq", BQ_PY)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fails = []
def check(name, cond):
    if not cond: fails.append(name)

SIX = ["README.md", "docs/package-index.md", "docs/architecture.md", "docs/state-of-the-project.md",
       "docs/research/bark-map.md", "docs/review/attack-surface.md"]
# the trunk as the runner sees it: the six registers are files on BLOOM's trunk, hence BLOOM's implicit areas
BLOBS = {"/srv/fake/BLOOM": set(SIX) | {"HOWTO.md"}, "/srv/fake/bark-queue": {"HOWTO.md"}}
DIRS = {"/srv/fake/BLOOM": {"docs", "docs/research"}}
def fake_git_blob(root, ref, path): return ref == "origin/main" and path in BLOBS.get(root, set())
def fake_git_has(root, ref, path):
    return ref == "origin/main" and (path in BLOBS.get(root, set()) or path in DIRS.get(root, set()))
bq._git_blob = fake_git_blob; bq._git_has = fake_git_has
def reset(): bq._FRAG_CACHE.clear(); bq.reload_settings()
DAY = 86400
STATE = os.path.join(home, "state")
LIST = os.path.join(STATE, "open-prs-BLOOM.json")
def iso(t): return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def saved(urls, age=0, seen=None):
    d = {"at": time.time() - age, "urls": urls}
    if seen is not None: d["seen"] = seen
    json.dump(d, open(LIST, "w"))
def unsaved():
    try: os.remove(LIST)
    except OSError: pass
def row(id, areas="packages/a/", kind="code", repo="BLOOM", title="t", adopt="-"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "plain.md", "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): <summary>", "title": title, "adopt": adopt, "kind": kind, "review_model": "-"}
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
    open(bq.HELD_TSV, "w").write(bq.HEADER)
def areas_rows(rows=None):
    if rows is not None: write_queue(rows)
    bq.write_areas_file()
    return dict(l.split("\t", 1) for l in open(os.path.join(STATE, "commit-scope-areas.tsv")).read().splitlines()[1:])
def state(id, status=None, days=None, pr=None, closed=None, closed_raw=None):
    """days: when the row ended; closed: GitHub's closedAt, written to state/<id>/pr-closed-at; both in days before now. The pr
    file is dated a minute earlier, so the recorded close is newer than it, as prune_worktrees leaves it."""
    d = os.path.join(STATE, id); os.makedirs(d, exist_ok=True)
    if status: open(os.path.join(d, "status"), "w").write(status)
    if days is not None:
        e = os.path.join(d, "end"); open(e, "w").write("x"); t = time.time() - days * DAY; os.utime(e, (t, t))
    if pr:
        f = os.path.join(d, "pr"); open(f, "w").write(pr); t = time.time() - 60; os.utime(f, (t, t))
    if closed is not None or closed_raw is not None:
        open(os.path.join(d, "pr-closed-at"), "w").write(closed_raw if closed_raw is not None else iso(time.time() - closed * DAY))
U = "https://github.com/o/BLOOM/pull/"
FULL = "packages/a/," + ",".join(SIX)
BARE = "packages/a/"
reset()

# (1) the rule, on a fresh saved list
cases = {"live": None, "new-done": ("done", 1, U + "1", 1), "old-merged": ("done", 5, U + "2", 5),
         "old-open": ("done-blocked", 5, U + "3"), "old-nopr": ("no-changes", 5), "old-failed": ("failed", 9, U + "4", 9),
         "old-nostatus-end": (None, 9), "late-merge": ("done", 5, U + "5"), "late-closed": ("done", 5, U + "6", 1),
         "reopened": ("done", 5, U + "7", 4), "reclosed": ("done", 5, U + "8", 4), "repointed": ("done", 5, U + "9", 4),
         "new-nopr": ("failed", 1), "noend": ("done", None, U + "11", 9)}
for k, v in cases.items():
    if v: state(k, *v)
state("bad-closed", "done", 5, U + "10", closed_raw="soon")
t = time.time() - 600; os.utime(os.path.join(STATE, "repointed", "pr-closed-at"), (t, t))   # recorded before the pr file was rewritten
ROWS = [row(k) for k in list(cases) + ["bad-closed"]] + [row("old-research", "docs/x.md", kind="research")]
state("old-research", "done", 9)
saved([U + "3", U + "7"], seen={U + "3": time.time(), U + "7": time.time(), U + "8": time.time() - 1 * DAY})
r = areas_rows(ROWS)
check("1 a queued row keeps its registers", r["live"] == FULL)
check("1 a row that ended 1 day ago keeps them", r["new-done"] == FULL)
check("1 an old row, PR closed 5 days ago: drops them", r["old-merged"] == BARE)
check("1 an old row whose PR is in the saved list keeps them", r["old-open"] == FULL)
check("1 an old no-changes row with no PR drops them", r["old-nopr"] == BARE)
check("1 an old failed row whose PR closed 9 days ago drops them", r["old-failed"] == BARE)
check("1 a row with no terminal status keeps them", r["old-nostatus-end"] == FULL)
check("1 a research row is unchanged", r["old-research"] == "docs/x.md")
check("1 PR just left the list, close not recorded: keeps them (merge push run)", r["late-merge"] == FULL)
check("1 ended 5 days ago, PR merged yesterday: keeps them", r["late-closed"] == FULL)
check("1 closed 4 days ago, listed again (reopened): keeps them", r["reopened"] == FULL)
check("1 seen open yesterday, after its recorded close: keeps them", r["reclosed"] == FULL)
check("1 pr-closed-at older than the pr file: keeps them", r["repointed"] == FULL)
check("1 an unparseable pr-closed-at keeps them", r["bad-closed"] == FULL)
check("1 a failed row with no PR that ended 1 day ago keeps them (end-age guard)", r["new-nopr"] == FULL)
check("1 a done row with no end file keeps them, though its PR closed 9 days ago", r["noend"] == FULL)
saved([U + "3", U + "7"], seen={U + "8": time.time() - 4 * DAY})
check("1 last seen open 4 days ago: reclosed row drops them", areas_rows()["reclosed"] == BARE)
# a repo whose list is never read (bark-recon after t226) changes nothing for BLOOM
state("recon-old", "done", 9, "https://github.com/o/bark-recon/pull/2")
r = areas_rows(ROWS + [row("recon-old", "packages/r/", repo="bark-recon")])
check("1 an unread list of another repo never blocks BLOOM rows", r["old-merged"] == BARE)

# (2) a missing, old or unreadable saved list only loses the open evidence
write_queue(ROWS)
unsaved()
r = areas_rows()
check("2 no saved list: a PR closed 5 days ago still drops them", r["old-merged"] == BARE and r["old-failed"] == BARE)
check("2 no saved list: an unrecorded close keeps them", r["old-open"] == FULL and r["late-merge"] == FULL)
saved([U + "3", U + "7"], age=10 * DAY)
r = areas_rows()
check("2 a list 10 days old: a PR closed 5 days ago drops them", r["old-merged"] == BARE)
check("2 a 10-day-old list naming the PR keeps them", r["reopened"] == FULL)
open(LIST, "w").write("{not json")
r = areas_rows()
check("2 an unreadable list: closed long ago drops, unrecorded keeps", r["old-merged"] == BARE and r["late-merge"] == FULL)
saved([U + "3", U + "7"])

# (3) settings: 0 turns it off; a larger window keeps more
settings({"implicit_areas_settled_days": 0}); reset()
check("3 settled_days 0 keeps every row's registers", areas_rows()["old-merged"] == FULL)
settings({"implicit_areas_settled_days": 7}); reset()
r = areas_rows()
check("3 a 7-day window keeps a row whose PR closed 5 days ago", r["old-merged"] == FULL and r["old-failed"] == BARE)
settings({}); reset()
check("4 declared areas never change", bq.areas_of(row("old-merged")) == ["packages/a/"])

# (5) bqlib.github.open_prs saves each list it read in full, with its seen times; a failed read saves nothing
gh = sys.modules["bqlib.github"]
os.environ.pop("BQ_FIXTURE_PRS", None)
listed = [7]
def fake_sched(cmd, *a, **k):
    if cmd[:3] == ["gh", "pr", "list"]:
        return subprocess.CompletedProcess(cmd, 0, json.dumps([{"number": n, "url": U + str(n), "headRefOid": f"{n:040x}",
                                           "baseRefName": "main", "headRefName": "x", "labels": []} for n in listed]), "")
    return subprocess.CompletedProcess(cmd, 0, "f.txt\n", "")
temps, real_replace = [], os.replace
def spy_replace(src, dst):
    temps.append(os.path.basename(str(src))); return real_replace(src, dst)
gh.gh_sched = fake_sched; gh._prcache.clear(); unsaved()
os.replace = spy_replace
try: lst = gh.open_prs("BLOOM")
finally: os.replace = real_replace
got = json.load(open(LIST))
check("5 a full read saves its URLs and their seen times",
      lst is not None and got["urls"] == [U + "7"] and got["seen"] == {U + "7": got["at"]} and time.time() - got["at"] < 60)
check("5 it writes through a temp name of its own process and thread",
      any(n.startswith(f"open-prs-BLOOM.json.tmp.{os.getpid()}.") for n in temps))
check("5 no temp file is left behind", not [n for n in os.listdir(STATE) if n.startswith("open-prs-") and ".tmp" in n])
seen7 = got["seen"][U + "7"]
got["seen"][U + "99"] = time.time() - 40 * DAY; json.dump(got, open(LIST, "w"))
listed[:] = [8]; gh._prcache.clear()
gh.open_prs("BLOOM")
got = json.load(open(LIST))
check("5 a PR that left the list keeps its last-seen time", got["urls"] == [U + "8"] and got["seen"].get(U + "7") == seen7)
check("5 a seen entry older than 30 days is dropped", U + "99" not in got["seen"] and U + "8" in got["seen"])
gh.gh_sched = lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, "", "boom"); gh._prcache.clear(); unsaved()
check("5 a failed read saves nothing", gh.open_prs("BLOOM") is None and not os.path.exists(LIST))

# (6) a live row that can carry the commits of a row into a CI run keeps its registers
saved([])
state("orig", "done", 9, U + "190", 9)
CONT = "Continuation on BLOOM #190 (orig): merge current main"
r = areas_rows([row("orig"), row("cont", title=CONT)])
check("6 a queued continuation naming the PR keeps the original's registers", r["orig"] == FULL)
state("cont", "done", 9, U + "268", 9)
CHAIN = [row("orig"), row("cont", title=CONT), row("cont2", title="Continuation on BLOOM #268 (cont): fix round")]
r = areas_rows(CHAIN)
check("6 a chain: a live row two hops on keeps both earlier rows", r["orig"] == FULL and r["cont"] == FULL)
state("cont2", "done", 9, U + "300", 9)
r = areas_rows(CHAIN)
check("6 once the whole chain is settled every row drops them", r["orig"] == r["cont"] == r["cont2"] == BARE)
check("6 a live recreate row keeps them", areas_rows([row("orig"), row("rec", title="Recreate #190 from main")])["orig"] == FULL)
r = areas_rows([row("orig"), row("bq-rec", repo="bark-queue", title="Recreate #190")])
check("6 the same PR number in another repo does not count", r["orig"] == BARE)
state("orig2", "done", 9, U + "400", 9); state("fix2", "done", 1, U + "400", 1)
r = areas_rows([row("orig2"), row("fix2")])
check("6 a live row on the same PR keeps the original", r["orig2"] == FULL and r["fix2"] == FULL)
state("orig5", "done", 5, U + "401"); state("cont5", "done", 1, U + "401")
saved([U + "401"])
r = areas_rows([row("orig5"), row("cont5")])
check("6 an original and its continuation on one open PR both keep them", r["orig5"] == FULL and r["cont5"] == FULL)
saved([])
state("orig3", "done", 9, U + "500", 9)
r = areas_rows([row("orig3"), row("fix3", adopt="/srv/wt/bq-orig3|queue/orig3-2026-12-08")])
check("6 a live row that adopts its queue branch keeps them", r["orig3"] == FULL)
state("orig4", "done", 9, U + "501", 9)
os.makedirs(os.path.join(STATE, "fix4"), exist_ok=True); open(os.path.join(STATE, "fix4", "branch"), "w").write("queue/orig4-2026-12-08\n")
check("6 a live row whose state branch is its queue branch keeps them", areas_rows([row("orig4"), row("fix4")])["orig4"] == FULL)
state("fix4", "done", 9, U + "502", 9)
check("6 once that row is settled too, the original drops them", areas_rows([row("orig4"), row("fix4")])["orig4"] == BARE)
# the other way (review round 1): a row with no PR of its own whose commits sit on a live row's branch, as gates-04e's on #234
state("orig-r", "done-blocked", 9, U + "234"); saved([U + "234"])
state("cont-c", "failed", 5); open(os.path.join(STATE, "cont-c", "branch"), "w").write("queue/orig-r-2026-12-14\n")
state("cont-d", "failed", 5)
B2 = [row("orig-r"), row("cont-c"), row("cont-d", adopt="/srv/wt/bq-orig-r|queue/orig-r-2026-12-14")]
r = areas_rows(B2)
check("6 a no-PR row whose state branch is a live row's branch keeps them", r["cont-c"] == FULL and r["orig-r"] == FULL)
check("6 a no-PR row that adopts a live row's branch keeps them", r["cont-d"] == FULL)
state("cont-g", "failed", 5); open(os.path.join(STATE, "cont-g", "branch"), "w").write("queue/gone-2026-12-01\n")
check("6 a no-PR row on the branch of an id with no row keeps them", areas_rows(B2 + [row("cont-g")])["cont-g"] == FULL)
state("orig-r", "done", 9, U + "234", 9); saved([])
r = areas_rows(B2)
check("6 both no-PR rows drop them once the live row is settled", r["cont-c"] == r["cont-d"] == r["orig-r"] == BARE)
if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("ok: settled rows drop implicit areas (queue-62)")
