"""queue-49-implicit-areas (T3 t319, 14 Dec 2026): generated registers join every BLOOM code item's gate-11 row; an implement run
that stops with AREAS-NEEDED lines gets a clear no-changes note.
Run: python3 -I tests/test_implicit_areas.py (no network, no gh, scratch BQ_HOME, never the live queue or settings.json).

Probes:
 (1) commit-scope-areas.tsv: a BLOOM code row gets the six generated paths after its declared areas, the waiver paths and its
     fragment, each once; a BLOOM research row and a bark-queue row do not; it["areas"], areas_of() and scope_areas() stay as
     declared;
 (2) overlap, fan-in and plan-check: two BLOOM rows with disjoint declared areas still do not meet;
 (3) settings.json implicit_areas replaces the default ({} = none; a map for another repo only); only exact files: a directory,
     a glob or a path that is not a file on origin/<trunk> is dropped; an unreadable checkout gives none;
 (4) prompts: one queue-49 runner note in the implement, review and fix prompts of a BLOOM code item (after the queue-31 notes,
     before the subject note); none for a research row or a bark-queue row;
 (5) no-changes note: AREAS-NEEDED lines for this item's id give `areas needed: <path> (<reason>); ...` (at most 300
     characters); a line for another id is ignored and the note stays `no commits made`; the areas are never widened."""
import os, sys, tempfile, importlib.util, json, shutil, atexit, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BQ_PY = os.path.join(ROOT, "bqueue.py")
home = tempfile.mkdtemp(prefix="bqtest-implicit-")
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

def row(id, repo, areas, prompt="plain.md", kind="code", subject=None):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": prompt, "areas": areas, "depends": "-",
            "commit_subject": subject or f"queue({id}): <summary>", "title": "t", "adopt": "-", "kind": kind, "review_model": "-"}
def write_queue(rows, held=()):
    open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in rows))
    open(bq.HELD_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in held))
def areas_rows():
    bq.write_areas_file()
    return dict(l.split("\t", 1) for l in open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()[1:])

check("0 the default maps BLOOM to exactly the six generated outputs", bq.DEFAULT_SETTINGS["implicit_areas"] == {"BLOOM": SIX})
check("0 the default holds exact files only", all(bq._exact_path(p) == p for p in SIX))

# ---- (1) commit-scope-areas.tsv ----
reset()
a = row("bl-a", "BLOOM", "packages/a/")
b = row("bl-b", "BLOOM", "packages/b/,README.md")
res = row("bl-res", "BLOOM", "docs/research/x.md", kind="research")
qb = row("queue-x", "bark-queue", "bqlib/tsv.py")
held = row("bl-held", "BLOOM", "packages/h/")
write_queue([a, b, res, qb], [held])
rows = areas_rows()
check("1 a BLOOM code row gets the six paths after its declared areas", rows.get("bl-a") == "packages/a/," + ",".join(SIX))
check("1 a held BLOOM code row gets them too", rows.get("bl-held") == "packages/h/," + ",".join(SIX))
check("1 a path the row declares is not listed twice",
      rows.get("bl-b") == "packages/b/,README.md," + ",".join(p for p in SIX if p != "README.md"))
check("1 a BLOOM research row does not", rows.get("bl-res") == "docs/research/x.md")
check("1 a bark-queue row does not", rows.get("queue-x") == "bqlib/tsv.py")
check("1 it['areas'], areas_of and scope_areas stay as declared",
      a["areas"] == "packages/a/" and bq.areas_of(a) == ["packages/a/"] and bq.scope_areas(a) == "packages/a/")
# after the waivers and the fragment, without duplicates
settings({"area_waivers": {"bl-a": {"paths": ["docs/x.md", "README.md"], "decision": "T3 t319 test"}}}); reset(); frag(True)
p = row("bl-p", "BLOOM", f"packages/p/,{PROT}", "prot.md")
write_queue([a, p])
rows = areas_rows()
check("1 after the waiver paths and the fragment, each path once", rows.get("bl-a") == "packages/a/,docs/x.md,README.md,"
      "docs/audit/protected-changes.d/bl-a.md," + ",".join(p for p in SIX if p != "README.md"))
check("1 after the item's fragment", rows.get("bl-p") == f"packages/p/,{PROT},docs/audit/protected-changes.d/bl-p.md," + ",".join(SIX))
settings({}); reset(); frag(False)

# ---- (2) overlap, fan-in and plan-check ignore them ----
c = row("bl-c", "BLOOM", "packages/c/")
def reasons(it, running, prs=()): return [w for _k, w in bq.overlap_blocks(it, running, list(prs), claims=[])]
check("2 two BLOOM rows with disjoint declared areas: no overlap", reasons(c, {"bl-a": a}) == [] and reasons(a, {"bl-c": c}) == [])
check("2 nor through the declared README.md of a third row", reasons(c, {"bl-b": b}) == [])
readme_pr = {"number": 9, "url": "https://github.com/o/BLOOM/pull/9", "base": "main", "head": "queue/reg-2026-12-14", "files": ["README.md"]}
check("2 an open PR that regenerated README.md holds no item that does not declare it", reasons(c, {}, [readme_pr]) == [])
check("2 fan-in: that PR holds nothing", not bq.fan_in([a, c], {}, {"BLOOM": [readme_pr]}).get(readme_pr["url"]))
pc = bq.plan_check([a, c], {}, {"BLOOM": []}, n=3, fan={})
check("2 plan-check: no overlap pair", pc["overlaps"] == [])
# queue-50 (t253u): rows that declare a register by hand do not meet on it, nor wait for a PR that regenerated it
d = row("bl-d", "BLOOM", "packages/d/,README.md,docs/review/attack-surface.md")
e = row("bl-e", "BLOOM", "packages/e/,docs/review/attack-surface.md,README.md")
reg_pr = {"number": 10, "url": "https://github.com/o/BLOOM/pull/10", "base": "main", "head": "queue/reg2-2026-12-16", "files": ["README.md", "docs/review/attack-surface.md"]}
check("2b two rows declaring the same registers: no overlap", reasons(d, {"bl-e": e}) == [] and reasons(e, {"bl-d": d}) == [])
check("2b a PR that only regenerated registers holds neither", reasons(d, {}, [reg_pr]) == [] and not bq.fan_in([d, e], {}, {"BLOOM": [reg_pr]}).get(reg_pr["url"]))
check("2b plan-check: no overlap pair on registers", bq.plan_check([d, e], {}, {"BLOOM": []}, n=3, fan={})["overlaps"] == [])
f2 = row("bl-f", "BLOOM", "packages/d/x.ts,README.md")
code_pr = {"number": 11, "url": "https://github.com/o/BLOOM/pull/11", "base": "main", "head": "queue/code-2026-12-16", "files": ["README.md", "packages/d/x.ts"]}
check("2b a real shared file still meets", reasons(f2, {"bl-d": d}) != [] and reasons(d, {}, [code_pr]) != [])
g = row("bl-g", "BLOOM", "README.md")
check("2b a row that declares only registers keeps them for overlap", reasons(g, {}, [reg_pr]) != [])
check("2b ./README.md is normalised like README.md", reasons(row("bl-h", "BLOOM", "packages/h/,./README.md"), {}, [reg_pr]) == [])
check("2b a research row is unchanged", bq.overlap_areas(row("bl-r", "BLOOM", "docs/r/,README.md", kind="research")) == ["docs/r/", "README.md"])
check("2b declared areas, prompt scope unchanged", bq.areas_of(d) == ["packages/d/", "README.md", "docs/review/attack-surface.md"])

# ---- (3) settings override, exact files only ----
settings({"implicit_areas": {}}); reset()
write_queue([a, qb])
rows = areas_rows()
check("3 implicit_areas {} replaces the default: no paths", rows.get("bl-a") == "packages/a/" and bq.implicit_areas("BLOOM") == [])
settings({"implicit_areas": {"bark-queue": ["HOWTO.md"]}}); reset()
rows = areas_rows()
check("3 an override for another repo replaces the BLOOM default", rows.get("bl-a") == "packages/a/" and rows.get("queue-x") == "bqlib/tsv.py,HOWTO.md")
settings({"implicit_areas": {"BLOOM": ["README.md", "docs/", "docs", "docs/research", "docs/*.md", "../x.md", "/etc/passwd",
                                       "a,b.md", "./README.md", "docs/missing.md", 7, "docs/architecture.md"]}}); reset()
check("3 only exact files that are files on the trunk, each once", bq.implicit_areas("BLOOM") == ["README.md", "docs/architecture.md"])
settings({"implicit_areas": ["README.md"]}); reset()
check("3 a value that is not a JSON object gives none", bq.implicit_areas("BLOOM") == [])
settings({}); reset()
bq.REPOS["BLOOM"] = dict(bq.REPOS["BLOOM"], path="/srv/fake/broken")
check("3 an unreadable checkout gives none (items stop as before, never a wider scope)", bq.implicit_areas("BLOOM") == [])
bq.REPOS["BLOOM"] = dict(bq.REPOS["BLOOM"], path="/srv/fake/BLOOM"); reset()

# ---- (4) prompts ----
RUNNER = {"runner": "claude", "model": "opus", "key": "opus"}
def prompts(it): return bq.build_prompts(it, "main", "/wt/x", "b", RUNNER)
NOTE_HEAD = "Runner note (queue-49): "
ip, impl, rev, fix, _r = prompts(a)
check("4 the item prompt starts with the queue-49 note, then the task text", ip.startswith(NOTE_HEAD) and ip.endswith("\n\n" + P_PLAIN))
note = ip.split("\n\n", 1)[0]
check("4 the note names the six paths, the generators, their own commit and the blocking rule",
      all(p in note for p in SIX) and "`node scripts/index.mjs`, `node scripts/counts.mjs`" in note and "unedited generator output" in note
      and "in their own commit" in note and "hand edit" in note and "generator would not make" in note and "blocking" in note)
check("4 one note only", ip.count(NOTE_HEAD) == 1)
check("4 the prompt areas stay as declared", "Touch only these areas: packages/a/." in impl and "README.md" not in impl.split("Touch only these areas:")[1].split("\n")[0])
frag(True); ip_p = prompts(p)[0]; frag(False)
check("4 the queue-31 note stays first, the queue-49 note next", ip_p.startswith("Runner note (queue-31): ") and ip_p.split("\n\n")[1].startswith(NOTE_HEAD))
settings({"bloom_imported": True}); reset()
ip_s = prompts(row("bl-s", "BLOOM", "packages/s/", subject="ci(<id>): <summary>"))[0]
check("4 the runner's subject note follows the queue-49 note", ip_s.startswith(NOTE_HEAD) and ip_s.split("\n\n")[1].startswith("Runner note: commit subject `ci(bl-s)"))
settings({}); reset()
check("4 a BLOOM research row: no note", NOTE_HEAD not in prompts(res)[0])
check("4 a bark-queue row: no note", NOTE_HEAD not in prompts(qb)[0])

# the prompts the runner really sends: a dry run of a -fix- item (the dry review blocks once, so it gets a fix round)
SENT = {}
_ra = bq.run_agent
def spy(id, role, runner, wt, prompt, tag, resume_note, report=None):
    SENT[tag] = prompt; return _ra(id, role, runner, wt, prompt, tag, resume_note, report)
stubs = {k: getattr(bq, k) for k in ("run_agent", "parse_tsv", "money_item", "pr_changed_files", "ci_unexpected_failures", "m10_seat_on", "ci_main_yml")}
fx = row("bl-fix-a", "BLOOM", "packages/f/"); fx["_line"] = 1
bq.run_agent = spy; bq.parse_tsv = lambda f: [fx]; bq.money_item = lambda id, areas=None, head=None: False
bq.pr_changed_files = lambda id, head=None: []; bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
bq.m10_seat_on = lambda: False; bq.ci_main_yml = lambda repo: ""
try: bq.run_item(fx)
finally:
    for k, v in stubs.items(): setattr(bq, k, v)
check("4 run: implement, review and fix prompts were sent", {"implement", "review0", "fix1"} <= set(SENT))
check("4 run: each carries the queue-49 note once", all(SENT.get(t, "").count(NOTE_HEAD) == 1 for t in ("implement", "review0", "fix1")))

# ---- (5) no-changes note from AREAS-NEEDED lines ----
TEXT = [""]
def impl_agent(id, role, runner, wt, prompt, tag, resume_note, report=None): return True, TEXT[0]
def no_change_run(id, text):
    TEXT[0] = text
    it = row(id, "BLOOM", "packages/n/"); it["_line"] = 1
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    saved = {k: getattr(bq, k) for k in ("run_agent", "commits_ahead", "is_dirty", "parse_tsv")}
    bq.run_agent = impl_agent; bq.commits_ahead = lambda wt, base: 0; bq.is_dirty = lambda wt: False; bq.parse_tsv = lambda f: [it]
    try: bq.run_item(it)
    finally:
        for k, v in saved.items(): setattr(bq, k, v)
    return bq.status(id), bq.sget(id, "note")
st, note = no_change_run("bl-n1", "I stopped early.\nAREAS-NEEDED bl-n1 docs/audit/OPEN.md the index gate regenerates it\n"
                                  "- AREAS-NEEDED bl-n1 scripts/x.mjs needs a new export\nAREAS-NEEDED other-id docs/z.md not mine\nDONE bl-n1\n")
check("5 AREAS-NEEDED lines give the areas-needed note",
      st == "no-changes" and note == "areas needed: docs/audit/OPEN.md (the index gate regenerates it); scripts/x.mjs (needs a new export)")
st, note = no_change_run("bl-n2", "AREAS-NEEDED bl-n1 docs/audit/OPEN.md wrong id\nAREAS-NEEDED bl-n22 docs/y.md prefix id\nDONE bl-n2\n")
check("5 lines for another id are ignored: the note stays", st == "no-changes" and note == "no commits made")
st, note = no_change_run("bl-n3", "nothing to do\nDONE bl-n3\n")
check("5 no lines: the note stays", st == "no-changes" and note == "no commits made")
st, note = no_change_run("bl-n4", "\n".join(f"AREAS-NEEDED bl-n4 docs/p{i}.md " + "a long reason " * 6 for i in range(10)))
check("5 the note is at most 300 characters", st == "no-changes" and note.startswith("areas needed: docs/p0.md (") and len(note) <= 300)
check("5 the item's areas are never widened", bq.areas_of(row("bl-n1", "BLOOM", "packages/n/")) == ["packages/n/"]
      and "docs/audit/OPEN.md" not in areas_rows().get("bl-n1", ""))
check("5 helper: a path without a reason", bq.areas_needed_note("x", "AREAS-NEEDED x README.md") == "areas needed: README.md")

if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("ok: implicit areas (queue-49)")
