"""queue-31-fragment-areas (T3 12 Dec 2026 19:50): the runner maps shared append-only files to per-item fragments.
Run: python3 -I tests/test_fragment_areas.py (no network, no gh, scratch BQ_HOME, never the live queue).

BLOOM #125: new protected-change rows go to docs/audit/protected-changes.d/<item-id>.md; bark-queue HOWTO.md additions go to
docs/howto.d/<item-id>.md. Probes:
 (1) mapping on and off: areas_of() swaps the shared path for the item's fragment only while active_when exists on the trunk;
     a repo with no mapping, a dict with no repo or id, an id that is not a file name: unchanged;
 (2) the active_when answer is cached in memory (one git read per FRAGMENT_TTL), an unreadable checkout counts as inactive;
     settings.fragment_areas wins over the built-in default; a pattern without {id} is ignored;
 (3) overlap: two mapped items no longer meet on never_parallel_files (O1) or overlap; an unmapped item still serialises on the
     shared file (mapping inactive, or a directory area that covers the file); plan-check (b) drops the pair;
 (4) write_areas_file: the item's own fragment joins its gate-11 row, declared areas kept, never another item's fragment;
 (5) prompts: the implement / fix line when the declared areas or the prompt name the shared file, first in the item prompt; the
     review must-fix line for every item of a mapped repo; the prompt areas carry the fragment; nothing for an unmapped repo;
 (6) a real git checkout: active_when read with git cat-file -e on origin/main."""
import os, sys, tempfile, importlib.util, json, shutil, atexit, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BQ_PY = os.path.join(ROOT, "bqueue.py")
home = tempfile.mkdtemp(prefix="bqtest-frag-")
atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
os.environ.pop("BQ_PUBLISHED_AREAS", None); os.environ.pop("BQ_FIXTURE_PRS", None)
json.dump({"BLOOM": {"slug": "o/BLOOM", "trunk": "main", "path": "/srv/fake/BLOOM", "check": "npm run check"},
           "bark-queue": {"slug": "o/bark-queue", "trunk": "main", "path": "/srv/fake/bark-queue", "check": "true"},
           "bark-recon": {"slug": "o/bark-recon", "trunk": "t", "path": "/srv/fake/bark-recon", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
PROT = "docs/audit/protected-changes.md"
P_ROW = "Add a row to docs/audit/protected-changes.md for the new region.\n"
P_HOWTO = "Document the new flag in HOWTO.md.\n"
P_PLAIN = "Change the parser.\n"
for name, text in (("prot.md", P_ROW), ("howto.md", P_HOWTO), ("plain.md", P_PLAIN)):
    open(os.path.join(home, "prompts", name), "w").write(text)

spec = importlib.util.spec_from_file_location("bq", BQ_PY)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fails = []
def check(name, cond):
    if not cond: fails.append(name)

# the trunk, as the runner sees it: {(checkout, ref, path)}; calls counted for the cache probe
TRUNK = set(); CALLS = []
def fake_git_has(root, ref, path):
    CALLS.append((root, ref, path))
    if root == "/srv/fake/broken": return None
    return (root, ref, path) in TRUNK
bq._git_has = fake_git_has
def trunk(*entries):
    TRUNK.clear(); TRUNK.update(entries); bq._FRAG_CACHE.clear(); CALLS.clear()
BLOOM_ON = ("/srv/fake/BLOOM", "origin/main", "docs/audit/protected-changes.d/README.md")
BQ_ON = ("/srv/fake/bark-queue", "origin/main", "docs/howto.d/README.md")
def row(id, repo, areas, prompt="plain.md", kind="code"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": prompt, "areas": areas, "depends": "-",
            "commit_subject": f"queue({id}): <summary>", "title": "t", "adopt": "-", "kind": kind, "review_model": "-"}
def write_queue(rows):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
    open(bq.HELD_TSV, "w").write(bq.HEADER)

# ---- (1) mapping on and off ----
a = row("prot-a", "BLOOM", f"packages/x/,{PROT}", "prot.md")
trunk()
check("1 off: active_when missing on the trunk, areas as declared", bq.areas_of(a) == ["packages/x/", PROT])
check("1 off: no fragments", bq.item_fragments(a) == [] and bq.scope_areas(a) == a["areas"])
trunk(BLOOM_ON)
check("1 on: the shared path becomes the item's fragment", bq.areas_of(a) == ["packages/x/", "docs/audit/protected-changes.d/prot-a.md"])
check("1 on: declared areas are still the row's column", bq.declared_areas(a) == ["packages/x/", PROT])
check("1 on: ./ prefix maps too", bq.areas_of(row("prot-dot", "BLOOM", f"./{PROT}")) == ["docs/audit/protected-changes.d/prot-dot.md"])
check("1 on: shared and own fragment both declared: listed once",
      bq.areas_of(row("prot-b", "BLOOM", f"{PROT},docs/audit/protected-changes.d/prot-b.md")) == ["docs/audit/protected-changes.d/prot-b.md"])
check("1 on: an item without the shared file keeps its areas", bq.areas_of(row("p", "BLOOM", "packages/y/")) == ["packages/y/"])
check("1 a repo with no mapping is unchanged", bq.areas_of(row("r1", "bark-recon", f"packages/x/,{PROT}")) == ["packages/x/", PROT])
check("1 a dict with no repo or id is unchanged (money / fable-path checks)", bq.areas_of({"areas": PROT}) == [PROT])
check("1 an id that is not a plain file name is not mapped", bq.areas_of(row("../x", "BLOOM", PROT)) == [PROT]
      and bq.areas_of(row("a/b", "BLOOM", PROT)) == [PROT])
check("1 a glob area is not rewritten", bq.areas_of(row("g", "BLOOM", "docs/audit/protected-changes*")) == ["docs/audit/protected-changes*"])
check("1 bark-queue: HOWTO.md stays until docs/howto.d/README.md is on origin/main",
      bq.areas_of(row("queue-x", "bark-queue", "HOWTO.md,bqlib/tsv.py")) == ["HOWTO.md", "bqlib/tsv.py"])
trunk(BLOOM_ON, BQ_ON)
check("1 bark-queue: HOWTO.md -> docs/howto.d/<id>.md once active",
      bq.areas_of(row("queue-x", "bark-queue", "HOWTO.md,bqlib/tsv.py")) == ["docs/howto.d/queue-x.md", "bqlib/tsv.py"])
check("1 full-ci paths still match a mapped item (docs/audit/protected-changes* covers the fragment)",
      bool(bq.any_overlap(bq.areas_of(a), bq.CI_FULL_PATHS)))

# ---- (2) cache, unreadable checkout, settings ----
trunk(BLOOM_ON)
for _ in range(50): bq.areas_of(a)
check("2 one git read for many areas_of calls", len(CALLS) == 1)
t0 = 1_000_000.0
bq._FRAG_CACHE.clear(); CALLS.clear()
check("2 trunk_has reads once", bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0) is True and len(CALLS) == 1)
TRUNK.discard(BLOOM_ON)
check("2 within the TTL the cached answer is kept", bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0 + bq.FRAGMENT_TTL - 1) is True and len(CALLS) == 1)
check("2 after the TTL the trunk is read again", bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0 + bq.FRAGMENT_TTL + 1) is False and len(CALLS) == 2)
bq.REPOS["BLOOM"]["path"] = "/srv/fake/broken"; bq._FRAG_CACHE.clear()
check("2 an unreadable checkout: the item is not mapped", bq.areas_of(a) == ["packages/x/", PROT])
bq._FRAG_CACHE.clear(); CALLS.clear()
check("2 an unreadable checkout counts as inactive", bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0) is False and len(CALLS) == 1)
bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0 + bq.FRAGMENT_ERR_TTL - 1); n = len(CALLS)
bq.trunk_has("BLOOM", BLOOM_ON[2], now=t0 + bq.FRAGMENT_ERR_TTL + 1)
check("2 an unknown answer is asked again after FRAGMENT_ERR_TTL", len(CALLS) == n + 1)
bq.REPOS["BLOOM"]["path"] = "/srv/fake/BLOOM"
trunk(BLOOM_ON, BQ_ON)
check("2 no settings key: the built-in default maps both repos", bq.fragment_cfg() is bq.FRAGMENT_AREAS_DEFAULT)
bq.SETTINGS["fragment_areas"] = {"bark-queue": [{"shared": "HOWTO.md", "fragment": "docs/howto.d/{id}.md", "active_when": "docs/howto.d/README.md"}]}
check("2 settings.fragment_areas wins: BLOOM unmapped when the key leaves it out", bq.areas_of(a) == ["packages/x/", PROT])
check("2 settings.fragment_areas wins: bark-queue mapped", bq.areas_of(row("q", "bark-queue", "HOWTO.md")) == ["docs/howto.d/q.md"])
bq.SETTINGS["fragment_areas"] = {"BLOOM": [{"shared": PROT, "fragment": "docs/audit/protected-changes.d/all.md", "active_when": BLOOM_ON[2]},
                                           {"shared": PROT, "fragment": PROT, "active_when": BLOOM_ON[2]}, "junk", {"shared": PROT}], "_note": "x"}
check("2 a fragment without {id}, one equal to the shared file, or a broken row is ignored", bq.areas_of(a) == ["packages/x/", PROT])
bq.SETTINGS["fragment_areas"] = "not an object"
check("2 a settings value that is not an object falls back to the default", bq.fragment_cfg() is bq.FRAGMENT_AREAS_DEFAULT)
bq.SETTINGS.pop("fragment_areas")
tracked = json.load(open(os.path.join(ROOT, "settings.json"))).get("fragment_areas") or {}
check("2 the tracked settings.json seeds the same two mappings as the built-in default",
      {k: v for k, v in tracked.items() if not k.startswith("_")} == bq.FRAGMENT_AREAS_DEFAULT)

# ---- (3) overlap, never_parallel_files, plan-check ----
b = row("prot-b", "BLOOM", f"packages/z/,{PROT}", "prot.md")
c = row("prot-c", "BLOOM", PROT, "prot.md")
def reasons(it, running, prs=()): return [w for _k, w in bq.overlap_blocks(it, running, list(prs), claims=[])]
trunk()
check("3 off: two protected items serialise on the shared file (O1)", any("(O1)" in w for w in reasons(b, {"prot-a": a})))
trunk(BLOOM_ON)
check("3 on: two mapped protected items run in parallel", reasons(b, {"prot-a": a}) == [] and reasons(c, {"prot-a": a, "prot-b": b}) == [])
d = row("audit-dir", "BLOOM", "docs/audit/")
check("3 on: an item whose directory area covers the shared file still waits for a running item (unmapped area)",
      reasons(d, {"prot-a": a}) != [] and reasons(a, {"audit-dir": d}) != [])
check("3 on: the directory item still serialises on the shared file against an unmapped repo's own items too",
      any("(O1)" in w for w in reasons(row("r2", "bark-recon", "docs/audit/"), {"r1": row("r1", "bark-recon", PROT)})))
check("3 a repo with no mapping still serialises on the shared file (O1)",
      any("(O1)" in w for w in reasons(row("r2", "bark-recon", PROT), {"r1": row("r1", "bark-recon", f"packages/x/,{PROT}")})))
old_pr = {"number": 125, "url": "https://github.com/o/BLOOM/pull/125", "base": "main", "head": "queue/old-2026-12-11", "files": [PROT, "packages/q/a.ts"]}
check("3 on: an open PR that edited the shared file no longer holds a mapped item", reasons(c, {}, [old_pr]) == [])
check("3 on: but it still holds an item that touches the PR's other files", reasons(row("q", "BLOOM", f"packages/q/,{PROT}"), {}, [old_pr]) != [])
trunk()
check("3 off: the open PR holds every item that names the shared file", reasons(c, {}, [old_pr]) != [])
trunk(BLOOM_ON)
check("3 on: fan-in: the old PR holds no mapped protected item", not bq.fan_in([a, b, c], {}, {"BLOOM": [old_pr]}).get(old_pr["url"]))
pc = bq.plan_check([a, b, c], {}, {"BLOOM": []}, n=3, fan={})
check("3 on: plan-check reports no overlap pair on the shared file", pc["overlaps"] == [])
trunk()
pc = bq.plan_check([a, b, c], {}, {"BLOOM": []}, n=3, fan={})
check("3 off: plan-check reports the pairs on the shared file", len(pc["overlaps"]) == 3 and all(o[2] == PROT for o in pc["overlaps"]))
trunk(BLOOM_ON)

# ---- (4) write_areas_file ----
write_queue([a, b, row("plain-b", "BLOOM", "packages/y/"), row("r1", "bark-recon", PROT), row("qb", "bark-queue", "HOWTO.md")])
bq.write_areas_file()
rows = dict(l.split("\t", 1) for l in open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()[1:])
check("4 on: the item's fragment joins its declared areas", rows.get("prot-a") == f"packages/x/,{PROT},docs/audit/protected-changes.d/prot-a.md")
check("4 on: an item of the mapped repo that does not name the shared file may still write its own fragment",
      rows.get("plain-b") == "packages/y/,docs/audit/protected-changes.d/plain-b.md")
check("4 on: never another item's fragment", "prot-b.md" not in rows.get("prot-a", "") and "prot-a.md" not in rows.get("prot-b", ""))
check("4 a repo with no mapping: row unchanged", rows.get("r1") == PROT)
check("4 a mapping not active (bark-queue): row unchanged", rows.get("qb") == "HOWTO.md")
trunk()
bq.write_areas_file()
rows = dict(l.split("\t", 1) for l in open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()[1:])
check("4 off: rows as declared", rows.get("prot-a") == f"packages/x/,{PROT}" and rows.get("plain-b") == "packages/y/")
trunk(BLOOM_ON)

# ---- (5) prompts ----
RUNNER = {"runner": "claude", "model": "opus", "key": "opus"}
def prompts(it): return bq.build_prompts(it, "main", "/wt/x", "b", RUNNER)
LINE = (f"Runner note (queue-31): Rows for {PROT} go into docs/audit/protected-changes.d/prot-a.md only (BLOOM: node scripts/register-self-row.mjs "
        f"--id prot-a <region> <sha256> \"<reason>\"); never edit {PROT}, except to undo this PR's own earlier change to it "
        f"(`git checkout origin/main -- {PROT}`, in a new commit, with those rows moved into docs/audit/protected-changes.d/prot-a.md).")
ip, impl, rev, fix, _res = prompts(a)
check("5 on: the item prompt starts with the fragment line", ip.startswith(LINE + "\n\n") and ip.endswith(P_ROW))
check("5 on: implement names the fragment as an area, not the shared file",
      "Touch only these areas: packages/x/,docs/audit/protected-changes.d/prot-a.md." in impl)
check("5 on: fix keeps the declared shared file in scope, only to undo an earlier change to it (review round 2)",
      f"touch only these areas: packages/x/,docs/audit/protected-changes.d/prot-a.md,{PROT};" in fix
      and f"except to undo this PR's own earlier change to it (`git checkout origin/main -- {PROT}`" in ip)
ip2, _i2, rev2, fix2, _r2 = bq.build_prompts(a, "develop", "/wt/x", "b", RUNNER)
check("5 on: the undo hint and the review must-fix line name the run's base",
      f"`git checkout origin/develop -- {PROT}`" in ip2 and f"git diff origin/develop...HEAD` changes {PROT}" in rev2)
check("5 on: a fix prompt for an item that does not declare the shared file does not add it",
      PROT not in bq.build_prompts(row("prompt-only", "BLOOM", "packages/m/", "prot.md"), "main", "/wt/x", "b", RUNNER)[3].split("touch only these areas:")[1].split(";")[0])
check("5 on: the review prompt's declared areas carry the fragment", "declared areas (packages/x/,docs/audit/protected-changes.d/prot-a.md)" in rev)
check("5 on: the review prompt has the must-fix line",
      f"If `git diff origin/main...HEAD` changes {PROT}, that is a must-fix finding (count it in blocking)" in rev
      and "docs/audit/protected-changes.d/prot-a.md in a new commit" in rev)
pm = row("prompt-only", "BLOOM", "packages/m/", "prot.md")
ip = prompts(pm)[0]
check("5 on: the prompt names the shared file but the areas do not: the line is added", ip.startswith("Runner note (queue-31): Rows for " + PROT)
      and "protected-changes.d/prompt-only.md" in ip.splitlines()[0])
pl = row("plain-b", "BLOOM", "packages/y/", "plain.md")
ip, impl, rev, fix, _res = prompts(pl)
check("5 on: neither areas nor prompt name it: no implement line", ip == P_PLAIN)
check("5 on: but the review must-fix line holds for every item of the mapped repo", "must-fix finding" in rev and "protected-changes.d/plain-b.md" in rev)
r1 = row("r1", "bark-recon", PROT, "prot.md")
ip, impl, rev, fix, _res = prompts(r1)
check("5 a repo with no mapping: prompts unchanged", ip == P_ROW and "queue-31" not in rev and f"areas: {PROT}" in impl)
trunk()
ip, impl, rev, fix, _res = prompts(a)
check("5 off: no line, areas as declared", ip == P_ROW and "queue-31" not in rev and f"declared areas (packages/x/,{PROT})" in rev)
trunk(BLOOM_ON, BQ_ON)
qh = row("queue-h", "bark-queue", "bqlib/tsv.py", "howto.md")
ip, _i, rev, _f, _r = prompts(qh)
check("5 bark-queue: HOWTO.md named in the prompt: additions go to docs/howto.d/<id>.md, no BLOOM hint",
      ip.splitlines()[0] == "Runner note (queue-31): Additions for HOWTO.md go into docs/howto.d/queue-h.md only; never edit HOWTO.md, except to undo this "
      "PR's own earlier change to it (`git checkout origin/main -- HOWTO.md`, in a new commit, with those rows moved into docs/howto.d/queue-h.md).")
bq.SETTINGS["bloom_imported"] = True
ab = dict(a, commit_subject="ci(<id>): <summary>")
ip = prompts(ab)[0]
check("5 the fragment line comes first, before the gate-11 subject note", ip.startswith("Runner note (queue-31)") and "Runner note: commit subject" in ip)
bq.SETTINGS["bloom_imported"] = False
res = row("res", "BLOOM", "-", "prot.md", kind="research")
check("5 a research item gets no fragment line", prompts(res)[0] == P_ROW)

# ---- (5b) a row that adopts another item's queue branch writes that branch's fragment (review round 1) ----
ad = dict(row("rev-fable-prot-01", "BLOOM", f"packages/x/,{PROT}", "prot.md"),
          adopt="/srv/bark-work/wt/bq-prot-01|queue/prot-01-protected-index-2026-12-09")
FR01 = "docs/audit/protected-changes.d/prot-01-protected-index.md"
check("5b the fragment id comes from the adopted queue branch", bq.fragment_id(ad) == "prot-01-protected-index")
check("5b areas carry the branch PR's fragment, not one named after the row", bq.areas_of(ad) == ["packages/x/", FR01])
ip, impl, rev, fix, _res = prompts(ad)
check("5b the prompt line names the branch fragment and --id of the branch item",
      ip.splitlines()[0] == f"Runner note (queue-31): Rows for {PROT} go into {FR01} (the fragment of the branch this row continues, "
      f"not one named rev-fable-prot-01) only (BLOOM: node scripts/register-self-row.mjs --id prot-01-protected-index <region> "
      f"<sha256> \"<reason>\"); never edit {PROT}, except to undo this PR's own earlier change to it (`git checkout origin/main -- {PROT}`, "
      f"in a new commit, with those rows moved into {FR01}).")
check("5b implement, fix and review scope name the branch fragment", all(FR01 in t and "rev-fable-prot-01.md" not in t for t in (impl, fix, rev)))
check("5b an adopted branch that is not a queue branch keeps the row's own id",
      bq.fragment_id(dict(ad, adopt="/wt/x|feature/foo")) == "rev-fable-prot-01")
check("5b an adopted queue branch whose id is not a plain file name keeps the row's own id",
      bq.fragment_id(dict(ad, adopt="/wt/x|queue/a/../b-2026-12-09")) == "rev-fable-prot-01")
write_queue([a, ad])
bq.write_areas_file()
rows = dict(l.split("\t", 1) for l in open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()[1:])
check("5b gate-11 row of the adopting row has the branch fragment, never a second one", rows.get("rev-fable-prot-01") == f"packages/x/,{PROT},{FR01}")

# ---- (6) a real git checkout: git cat-file -e on origin/main ----
spec2 = importlib.util.spec_from_file_location("bq2", BQ_PY)
bq2 = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(bq2)   # fresh modules: the real _git_has
g = tempfile.mkdtemp(prefix="bqfrag-git-", dir=home)
genv = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
def G(*args, cwd=None): return subprocess.run(["git", *args], cwd=cwd, env=genv, capture_output=True, text=True, timeout=60)
up, co = os.path.join(g, "up"), os.path.join(g, "co")
G("init", "-q", "-b", "main", up); open(os.path.join(up, "a.txt"), "w").write("a\n")
G("add", "a.txt", cwd=up); G("commit", "-qm", "a", cwd=up)
G("clone", "-q", up, co)
bq2.REPOS["BLOOM"] = {"slug": "o/BLOOM", "trunk": "main", "path": co}
check("6 a real checkout without README on origin/main: inactive", bq2.areas_of(a) == ["packages/x/", PROT])
check("6 _git_has: a missing path is a known False", bq2._git_has(co, "origin/main", "docs/audit/protected-changes.d/README.md") is False)
os.makedirs(os.path.join(up, "docs/audit/protected-changes.d"))
open(os.path.join(up, "docs/audit/protected-changes.d/README.md"), "w").write("fragments\n")
G("add", "docs", cwd=up); G("commit", "-qm", "readme", cwd=up); G("fetch", "-q", "origin", cwd=co)
check("6 still cached as inactive within the TTL", bq2.areas_of(a) == ["packages/x/", PROT])
bq2._FRAG_CACHE.clear()
check("6 after the fetch and the cache: active", bq2.areas_of(a) == ["packages/x/", "docs/audit/protected-changes.d/prot-a.md"])
check("6 _git_has: an unknown ref is False, a missing checkout unknown (None)",
      bq2._git_has(co, "origin/nobranch", "x") is False and bq2._git_has(os.path.join(g, "none"), "origin/main", "x") is None)

if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("ok: fragment areas (queue-31)")
