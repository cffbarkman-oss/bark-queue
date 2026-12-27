"""queue-55-auto-test-areas: a review whose only owner items are `DECISION widen-areas` lines naming test files of the item's
own package runs one fix round by itself (T3 16 Dec 2026). Run: python3 -I tests/test_auto_test_areas.py

A scratch BQ_HOME with a real queue.tsv, and dry runs (BQ_DRY=1: stub agents, no network, no gh, nothing pushed). A scripted
reviewer gives each probe its review text and verdict; the stub implementer and fixer each make one empty commit, so every
review round sees a new head. The open-PR list (open_prs) is a stub too: empty unless a probe sets it. Probes:
 (1) path shapes: tests/test_*.py and <a>/<b>/test/*.test.ts or *.test.mjs (so *.synthetic.test.ts) in a package of the item's
     areas pass; another package, a non-test file, docs/, scripts/, .github/, a P4 money path, a glob, a dot folder, .. fail;
 (2) DECISION lines as reviews write them (numbered, bulleted, bold, code span, quoted); table rows and prose do not count;
     a path (a / or a file extension) or DECISION after the paths, or in the next lines of the entry, makes the line name
     more than its paths, while the paths themselves, a blank line, a heading and the REVIEW line do not;
 (3) the round rule: each reviewer's owner-decision count equals its DECISION lines, each line is widen-areas and each path
     passes (1); a mixed review, a prose owner item, an unreadable line, a line that names more or a P4 money item keeps
     the stop;
 (4) end to end, one reviewer and two: only the areas column of the item's queue.tsv row changes (the backup equals the old
     file), one line goes to logs/runner.log and to state/<id>/auto-decision, the commit-scope areas carry the path, the fix
     round starts once with the runner note and the new areas, and a clean fresh review of the new head ends the item;
 (5) mixed decisions and every refused shape, a line that names more included, end exactly as before queue-55: needs
     Charlie's decision, no fix round, and queue.tsv, its backups and state/<id>/auto-decision untouched;
 (6) settings.auto_test_areas false, or any value but true, keeps today's stop; the tracked settings.json has it on;
 (7) the fix-round cap: a later review may decide again while a fix round is left, never past max_fix_rounds;
 (8) blocking findings plus a test-file owner item: the one fix round of that review also adds the tests;
 (9) restarts: in the fix round (fix-pending.json keeps the paths), between the queue.tsv write and the fix record (no second
     write), after T3 took the path out of the row, and with a fix record that cannot be read (both stop for Charlie);
 (10) unknown state fails closed: a held row, a row edited since the start, an id listed twice, a change during or right
     after the write, a reviewed head git cannot name; a failed republish is reported and left to the runner loop;
 (11) CI's published copy of the commit-scope areas gets the path, as after any queue.tsv area change;
 (12) labels: the decided fix round is in-progress, the owner stop needs-owner-decision, and ready-to-merge still needs a
     clean review of the PR head and green CI;
 (13) the howto names the switch and the undo;
 (14) the scheduler's overlap rule (review round 0): a running row, an open PR or a manual claim that has the path keeps
     today's stop, and so does an open-PR list that is unknown. A finished item, a near row or a PR on other files does not.
     Of two items that add one path, the second stops. A path the areas hold already needs no PR list.
Against the trunk before queue-55 every group fails. Groups 1-3, 6, 10 and 11 hit the missing helpers, and group 9 the
missing fix record. In groups 4, 7, 8 and 12 the decided fix round never runs. Group 5 logs no reason, and group 13 finds
no howto. Group 14 logs no reason, never decides, and then hits a missing helper. Against the code of review round 0
(54b6af2), the five stop probes of group 14 fail, because the runner widened the path anyway. Against review round 1
(d964cdd), the probes of groups 2, 3 and 5 for a line that names more fail: the runner read its first path only and decided."""
import os, io, sys, json, glob, shutil, tempfile, subprocess, contextlib, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqautotest-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
PUB = os.path.join(home, "published", "commit-scope-areas.tsv"); os.makedirs(os.path.dirname(PUB))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))   # no auto_test_areas key: the default (on)
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Add the chart scale with its tests.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_PUBLISHED_AREAS=PUB,
                  GIT_CEILING_DIRECTORIES=home)   # a dry worktree with no .git of its own is no repository (group 10)
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
DRY0 = bq.DRY
fails = []; n_checks = [0]
def check(name, cond):
    n_checks[0] += 1
    if not cond: fails.append(name)
OUT = io.StringIO()   # the runner's log lines (it prints each one); shown only when a check fails
def section(fn):
    """Runs one probe group. An exception fails that group by name, and the next group still runs."""
    with contextlib.redirect_stdout(OUT):
        try: fn()
        except Exception as e: fails.append(f"{fn.__name__} raised {type(e).__name__}: {str(e)[:200]}")
    return fn

# ---- the queue, the worktrees and the scripted agents ----
TSV, HELD = bq.QUEUE_TSV, bq.HELD_TSV
open(TSV, "w").write(bq.HEADER + "# queue-55 probes: this comment line and the blank line after it never change\n\n")
T1, T2, T3 = "apps/web/test/chart.test.ts", "apps/web/test/axis.test.ts", "apps/web/test/legend.test.ts"
def row_line(id, areas):
    f = {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": areas, "depends": "-",
         "commit_subject": f"queue({id}): <summary>", "title": f"probe {id}", "adopt": "-", "kind": "code"}
    return "\t".join(f[c] for c in bq.COLS) + "\n"
def add_row(id, areas, held=False):
    with open(HELD if held else TSV, "a", encoding="utf-8") as fh: fh.write(row_line(id, areas))
    return bq.queue_row(id)
def set_row_areas(id, areas):
    """T3's hand edit of a row: its areas column only."""
    lines = read(TSV).split("\n"); ci = bq.COLS.index("areas")
    for k, l in enumerate(lines):
        f = l.split("\t")
        if f[0] == id: f[ci] = areas; lines[k] = "\t".join(f)
    open(TSV, "w", encoding="utf-8").write("\n".join(lines))
def read(p):
    try: return open(p, encoding="utf-8", newline="").read()
    except OSError: return None
def baks(): return set(glob.glob(TSV + ".bak-*"))
def log_lines(): return (read(bq.P("logs", "runner.log")) or "").splitlines()
def logged(id, text): return [l for l in log_lines() if f" {id}: " in l and text in l]
def stayed(id, rnd):
    """The runner.log lines that keep the owner stop in review round rnd, each with its reason."""
    return [l for l in logged(id, f"queue-55: review round {rnd}: ") if "stay with Charlie, as before (" in l]
def row_areas(id): return bq.queue_row(id)["areas"]
def head(id, rev="HEAD"): return subprocess.run(["git", "-C", bq.P("dry-wt", id), "rev-parse", rev], capture_output=True, text=True).stdout.strip()
def git_wt(id):
    """The dry worktree as a real git repo, so each reviewed head is a real commit id."""
    wt = bq.P("dry-wt", id); os.makedirs(wt, exist_ok=True)
    for a in (["init", "-q"], ["config", "user.email", "q@x"], ["config", "user.name", "q"], ["commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(["git", "-C", wt] + a, check=True, capture_output=True)
S = lambda id, k: bq.sget(id, k)
def review(id, b=0, h=0, o=0, body="No findings."):
    return f"## Findings\n\n{body}\n\nREVIEW {id} blocking={b} residual-high={h} owner-decision={o}\n"
def DEC(*paths, start=1):
    """The owner section of a v2 review with one widen-areas line per path."""
    return "## Needs Charlie's decision\n\n" + "\n".join(f"{n}. `DECISION widen-areas {p}`: outside the areas." for n, p in enumerate(paths, start))
def NOTE(o, rnd, extra=""):
    """The owner stop as the runner writes it since before queue-55, word for word."""
    return "needs Charlie's decision on " + f"{o} item(s) (scope/gate/waiver; see the round-{rnd} review comment); no fix round run{extra}"
NOTE55 = "Runner note (queue-55"
NOTEST = "not a test file (tests/test_*.py, <a>/<b>/test/*.test.ts or *.test.mjs)"

class Restart(BaseException):
    """The runner died here (run_item only catches Exception, so the item keeps its status and state, as after a kill)."""
REV = {}     # item id -> {agent tag: review text}; a review tag with no entry gets a clean review
CRASH = {}   # item id -> the agent tag (or "build_prompts") at which the runner dies, once
HOOK = {}    # (item id, agent tag) -> a function run once when that agent starts (an edit by hand during the run)
CALLS = []   # (item id, agent tag, prompt) of every agent start
BP = {}      # item id -> build_prompts calls in this runner life
_real_run_agent, _real_build_prompts = bq.run_agent, bq.build_prompts
def fake_run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    CALLS.append((id, tag, prompt))
    hook = HOOK.pop((id, tag), None)
    if hook: hook()
    if CRASH.get(id) == tag: del CRASH[id]; raise Restart(tag)
    if role == "review":
        bq.LAST_EFF[id] = dict(runner, effort="xhigh", effort_grant="xhigh")   # as the real runner records a granted xhigh review
        return True, REV.get(id, {}).get(tag) or review(id)
    r = _real_run_agent(id, role, runner, wt, prompt, tag, resume_note, report)
    if os.path.isdir(os.path.join(wt, ".git")): subprocess.run(["git", "-C", wt, "commit", "-q", "--allow-empty", "-m", tag], check=True, capture_output=True)
    return r
def fake_build_prompts(it, *a):
    BP[it["id"]] = BP.get(it["id"], 0) + 1
    if CRASH.get(it["id"]) == "build_prompts" and BP[it["id"]] == 2:   # a life's second call comes right after the queue.tsv write
        del CRASH[it["id"]]; raise Restart("build_prompts")
    return _real_build_prompts(it, *a)
bq.run_agent, bq.build_prompts = fake_run_agent, fake_build_prompts
OPEN_PRS = {}   # repo -> the open-PR list the runner reads: no key is no open PR, and None is an unknown list (a gh error)
bq.open_prs = lambda repo: OPEN_PRS.get(repo, [])
def run(id, crash=None):
    """One runner life of the item, with its row as the scheduler reads it from queue.tsv: (ended, the dict it ran with)."""
    if crash: CRASH[id] = crash
    BP[id] = 0; CALLS[:] = [c for c in CALLS if c[0] != id]
    it = bq.queue_row(id)
    try: bq.run_item(it); return True, it
    except Restart: return False, it
    finally: CRASH.pop(id, None)
def restart(id): bq.requeue_interrupted([bq.queue_row(id)])
def tags(id): return [t for i, t, _p in CALLS if i == id]
def prompt_of(id, tag): return next((p for i, t, p in reversed(CALLS) if i == id and t == tag), "")
def no_fix(id): return not any(t.startswith("fix") for t in tags(id))
def write_settings(d):
    json.dump(d, open(os.path.join(home, "settings.json"), "w")); bq.reload_settings()

# ---- (1) path shapes ----
@section
def g1_path_shapes():
    pk = lambda *areas: {bq.auto_test_package(a) for a in areas} - {""}
    check("1 the package of a JS test file is its first two folders", bq.auto_test_package(T1) == "apps/web")
    check("1 the package of a folder or file area", bq.auto_test_package("apps/web/src/") == "apps/web" and bq.auto_test_package("./packages/chart/src/scale.ts") == "packages/chart")
    check("1 a glob area counts by its literal folder", bq.auto_test_package("packages/chart/**") == "packages/chart" and bq.auto_test_package("**/*.ts") == "")
    check("1 tests/test_x.py is in package tests; root files have none", bq.auto_test_package("tests/test_x.py") == "tests"
          and bq.auto_test_package("settings.json") == "" and bq.auto_test_package("-") == "")
    check("1 a malformed area has no package", bq.auto_test_package("../apps/web/x.ts") == "" and bq.auto_test_package("apps//web/x.ts") == "")
    web = pk("apps/web/src/", "bqlib/agents.py", "tests/test_auto_x.py"); chart = pk("packages/chart/src/scale.ts")
    R = lambda p, pks=web: bq.auto_test_refusal(p, pks)
    for p, pks in ((T1, web), ("apps/web/test/legacy.test.mjs", web), ("packages/chart/test/scale.synthetic.test.ts", chart),
                   ("tests/test_bqueue.py", web), ("tests/test_new_case.py", web)):
        check(f"1 allowed: {p}", R(p, pks) == "")
    check("1 refused: a test of another package", R("packages/chart/test/scale.test.ts") == "its package packages/chart/ holds none of the item's areas")
    check("1 refused: tests/test_x.py for an item with no area in tests/", R("tests/test_x.py", chart) == "its package tests/ holds none of the item's areas")
    notest = NOTEST
    check("1 refused: a source file of the same package", R("apps/web/src/chart.ts") == notest)
    check("1 refused: helpers next to the tests", R("apps/web/test/helpers.ts") == notest and R("tests/conftest.py") == notest)
    check("1 refused: a deeper test folder, a sub-folder of tests/", R("apps/web/src/test/chart.test.ts") == notest and R("tests/unit/test_x.py") == notest)
    check("1 refused: other suffixes (.spec.ts, .test.tsx, .test.js)", all(R(f"apps/web/test/chart{s}") == notest for s in (".spec.ts", ".test.tsx", ".test.js")))
    never = ", which the runner never widens to by itself"
    check("1 refused: a test-shaped file under docs/", R("docs/oracles/staged/test/x.test.ts", pk("docs/oracles/staged/x.md")) == "under docs/" + never
          and R("docs/oracles/test/x.test.ts", pk("docs/oracles/x.md")) == "under docs/" + never)
    check("1 refused: under scripts/", R("scripts/ci/test/scope.test.mjs", pk("scripts/ci/scope.mjs")) == "under scripts/" + never)
    check("1 refused: under .github/", R(".github/workflows/test/ci.test.mjs", pk(".github/workflows/ci.yml")) == "under .github/" + never)
    check("1 refused: those folder names deeper in a path", R("apps/docs/test/x.test.ts", pk("apps/docs/src/")) == "under docs/" + never
          and R("packages/scripts/test/x.test.ts", pk("packages/scripts/src/")) == "under scripts/" + never)
    check("1 refused: a P4 money test path", R("packages/quote/test/price.test.ts", pk("packages/quote/src/price.ts")).startswith("a P4 money path")
          and R("apps/web/test/wallet.test.ts").startswith("a P4 money path"))
    plain = "not a plain repo-relative file path"
    check("1 refused: a glob, a dot folder, .., an absolute path or a space", all(R(p) == plain for p in (
        "apps/web/test/*.test.ts", "apps/web/.test/x.test.ts", "apps/web/test/../../../x.test.ts", "/apps/web/test/x.test.ts", "apps/web/test/x y.test.ts")))
    check("1 refused: a path longer than 200 characters", R("apps/web/test/" + "a" * 190 + ".test.ts") == plain)

# ---- (2) DECISION lines ----
@section
def g2_decision_lines():
    D = bq.review_decisions
    check("2 a numbered code-span line (templates v2)", D("1. `DECISION widen-areas tests/test_bqueue.py`: its pins move.") == [("widen-areas", ["tests/test_bqueue.py"])])
    check("2 a bold bullet with two paths", D("- **DECISION widen-areas apps/web/test/a.test.ts, apps/web/test/b.test.ts** - both are new.")
          == [("widen-areas", ["apps/web/test/a.test.ts", "apps/web/test/b.test.ts"])])
    check("2 an unmarked line ends where the reason starts", D("DECISION widen-areas apps/web/test/a.test.ts: the case needs it.") == [("widen-areas", ["apps/web/test/a.test.ts"])]
          and D("DECISION widen-areas `apps/web/test/a.test.ts` `apps/web/test/b.test.ts` — two files.") == [("widen-areas", ["apps/web/test/a.test.ts", "apps/web/test/b.test.ts"])]
          and D("* DECISION widen-areas ./tests/test_x.py (the pinned file)") == [("widen-areas", ["tests/test_x.py"])])
    check("2 a quoted line counts", D("> 2) DECISION widen-areas tests/test_x.py") == [("widen-areas", ["tests/test_x.py"])])
    check("2 other kinds keep their kind and no paths", D("1. `DECISION waiver gate-11`: a waiver.\n- DECISION gate check-all") == [("waiver", []), ("gate", [])])
    check("2 a line with no readable kind", D("DECISION: widen the areas") == [("?", [])] and D("**DECISION**") == [("?", [])])
    check("2 a code span that never closes reads no path", D("`DECISION widen-areas tests/test_x.py: no closing mark") == [("widen-areas", [])])
    check("2 a path glued to the kind reads no path", D("DECISION widen-areas:tests/test_x.py") == [("widen-areas", [])])
    check("2 table rows, prose, DECISIONS and lower case do not count", D("| 1 | DECISION widen-areas tests/test_x.py | x |\n"
          "The owner makes the DECISION widen-areas call.\nDECISIONS follow.\ndecision widen-areas tests/test_x.py") == [])
    text = "## Blocking\n\nNone.\n\n" + DEC("tests/test_x.py", "tests/test_y.py")
    check("2 one entry per line, in order", D(text) == [("widen-areas", ["tests/test_x.py"]), ("widen-areas", ["tests/test_y.py"])])
    # review round 1: a path (a / or a file extension) or DECISION after the paths, or in the next lines of the entry, makes
    # the line name more than its paths (None); before, the runner read the first path only and decided the line
    more = [("widen-areas", None)]
    for k, l in enumerate((f"1. DECISION widen-areas {T1}; apps/web/lib/x.ts", f"1. DECISION widen-areas {T1} (new file), apps/web/lib/x.ts (the fix)",
                           f"DECISION widen-areas {T1}: and apps/web/lib/x.ts too", f"DECISION widen-areas {T1} - apps/web/lib/",
                           "1. DECISION widen-areas tests/test_bqueue.py; HOWTO.md", f"1. `DECISION widen-areas {T1}` `apps/web/lib/x.ts`",
                           f"- **DECISION widen-areas {T1}** and apps/web/lib/x.ts", "1. `DECISION widen-areas tests/test_bqueue.py`, `bqueue.py`: both move.",
                           "1. `DECISION widen-areas tests/test_x.py` (and `DECISION waiver gate-11 x`)",
                           "1. `DECISION widen-areas tests/test_bqueue.py`: and ‘HOWTO.md’…", "1. `DECISION widen-areas tests/test_bqueue.py`: and _HOWTO.md_."), 1):
        check(f"2 a path or DECISION after the paths ({k})", D(l) == more)
    for k, l in enumerate((f"1. DECISION widen-areas {T1},\n   apps/web/lib/x.ts", f"1. `DECISION widen-areas {T1}`: the tests.\n   The fix also needs apps/web/lib/x.ts.",
                           f"1. `DECISION widen-areas {T1}`: the tests.\nand HOWTO.md", f"- `DECISION widen-areas {T1}`: the tests.\n\n  apps/web/lib/x.ts as well.",
                           f"> 1. `DECISION widen-areas {T1}`: the tests,\n> and DECISION waiver gate-11."), 1):
        check(f"2 a path or DECISION in the next lines of the entry ({k})", D(l) == more)
    one = [("widen-areas", [T1])]
    check("2 the reason may repeat the paths and their file names", D(f"1. `DECISION widen-areas {T1}`: chart.test.ts is new, e.g. for the scale; ./{T1}:12 pins it.") == one)
    check("2 a blank line, a heading or the REVIEW line ends the entry", D(f"1. `DECISION widen-areas {T1}`: needed.\n\nNearly best-in-class; next, templates/review.md.") == one
          and D(f"1. `DECISION widen-areas {T1}`: needed.\n## Nits\n- bqlib/x.py:3") == one
          and D(f"1. `DECISION widen-areas {T1}`: needed.\nREVIEW x blocking=0 residual-high=0 owner-decision=1 note=see bqlib/tsv.py") == one)

# ---- (3) the round rule ----
@section
def g3_round_rule():
    it = {"id": "ata-rule", "areas": "apps/web/src/,tests/test_auto_x.py"}
    A = bq.auto_test_decision
    check("3 one reviewer, one test path", A(it, [((0, 0, 1), DEC(T1))]) == ([T1], ""))
    check("3 two reviewers name one path: listed once", A(it, [((0, 0, 1), DEC("tests/test_bqueue.py")), ((1, 0, 2), DEC("tests/test_bqueue.py", T2))])
          == (["tests/test_bqueue.py", T2], ""))
    check("3 a clean reviewer next to a deciding one", A(it, [((0, 0, 0), "No findings."), ((0, 0, 1), DEC("tests/test_bqueue.py"))]) == (["tests/test_bqueue.py"], ""))
    check("3 mixed: a widen line and a gate line", A(it, [((0, 0, 2), DEC(T1) + "\n2. `DECISION gate check-all`: off-limits.")]) == ([], "reviewer 1 lists a DECISION gate line"))
    check("3 mixed: one path of the line is no test", A(it, [((0, 0, 1), "1. `DECISION widen-areas tests/test_bqueue.py, bqlib/tsv.py`: needed.")])
          == ([], "reviewer 1 names bqlib/tsv.py: " + NOTEST))
    check("3 mixed across reviewers: the second asks for docs/", A(it, [((0, 0, 1), DEC(T1)), ((0, 0, 1), DEC("docs/howto.d/test/x.test.ts"))])
          == ([], "reviewer 2 names docs/howto.d/test/x.test.ts: under docs/, which the runner never widens to by itself"))
    check("3 an owner item written as prose", A(it, [((0, 0, 1), "Charlie should widen the areas to tests/test_bqueue.py.")])
          == ([], "reviewer 1 counts 1 owner item(s) but lists 0 DECISION line(s)"))
    check("3 more DECISION lines than owner items", A(it, [((0, 0, 1), DEC("tests/test_a.py", "tests/test_b.py"))])
          == ([], "reviewer 1 counts 1 owner item(s) but lists 2 DECISION line(s)"))
    check("3 a DECISION line from a reviewer that counts none", A(it, [((0, 0, 0), DEC("tests/test_a.py")), ((0, 0, 1), DEC("tests/test_b.py"))])
          == ([], "reviewer 1 counts 0 owner item(s) but lists 1 DECISION line(s)"))
    check("3 an unreadable widen line", A(it, [((0, 0, 1), "1. `DECISION widen-areas tests/test_bqueue.py: no closing mark")])
          == ([], "reviewer 1 lists a DECISION widen-areas line with no readable path"))
    names = "reviewer 1 lists a DECISION widen-areas line that names another path or DECISION after its paths"
    for k, l in enumerate((f"1. DECISION widen-areas {T1}; apps/web/lib/x.ts", f"1. DECISION widen-areas {T1} (new file), apps/web/lib/x.ts (the fix)",
                           f"1. `DECISION widen-areas {T1}` `apps/web/lib/x.ts`", f"- **DECISION widen-areas {T1}** and HOWTO.md",
                           f"1. DECISION widen-areas {T1},\n   apps/web/lib/x.ts"), 1):
        check(f"3 a test path, then another path ({k})", A(it, [((0, 0, 1), l)]) == ([], names))
    check("3 an unknown kind", A(it, [((0, 0, 1), "DECISION: widen it")]) == ([], "reviewer 1 lists a DECISION ? line"))
    check("3 no owner item at all", A(it, [((0, 1, 0), "1. Blocking: a bug.")]) == ([], "no reviewer lists a DECISION line"))
    money = {"id": "ata-money-rule", "areas": "packages/quote/src/price.ts,apps/web/src/"}
    check("3 a P4 money item keeps its scope with Charlie", A(money, [((0, 0, 1), DEC(T1))])
          == ([], "the item's own areas are P4 money code (owner 9 Dec P4 and M10): its scope stays with Charlie"))

# ---- (4) end to end ----
@section
def g4_end_to_end():
    id = "ata-auto"; add_row(id, "apps/web/src/"); git_wt(id)
    REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    old = read(TSV); b0 = baks()
    ended, it = run(id)
    new = read(TSV); wide = "apps/web/src/," + T1; h0 = head(id, "HEAD~1")   # review 0 saw the implement commit, and fix round 1 made one more
    check("4 implement, review 0, one fix round, review 1", ended and tags(id) == ["implement", "review0", "fix1", "review1"])
    check("4 the fix round starts once", len(logged(id, "fix round 1 of 2 (blocking=0 high=0)")) == 1 and not logged(id, "fix round 2") and S(id, "fix-rounds") == "1")
    check("4 a clean fresh review of the new head ends it", S(id, "status") == "done" and S(id, "note") == "clean after review round 1"
          and S(id, "reviewed-sha") == head(id) and len(h0) == 40 and h0 != head(id))
    ln = next(l for l in old.split("\n") if l.startswith(id + "\t"))
    check("4 queue.tsv: only the areas column of its row changed", new != old and new == old.replace(ln, ln.replace("\tapps/web/src/\t", f"\t{wide}\t"), 1))
    nb = sorted(baks() - b0)
    check("4 one backup, equal to queue.tsv before the write", len(nb) == 1 and nb[0].endswith("-auto-test-areas") and read(nb[0]) == old)
    lines = logged(id, "queue-55 auto-decision")
    check("4 one line in runner.log names the path, the backup and the republish", len(lines) == 1
          and f"added {T1} to its areas in queue.tsv (backup {os.path.basename(nb[0]) if nb else '?'})" in lines[0] and ", commit-scope areas republished" in lines[0]
          and "review round 0 at " + h0[:12] in lines[0] and "fix round 1 of 2 adds the tests" in lines[0])
    ad = (read(bq.P("state", id, "auto-decision")) or "").splitlines()
    check("4 state/<id>/auto-decision holds that line", len(ad) == 1 and lines and ad[0].split("\t", 1)[1] == lines[0].split(f" {id}: ", 1)[1])
    check("4 the commit-scope areas carry the path", f"{id}\t{wide}" in (read(bq.P("state", "commit-scope-areas.tsv")) or "").splitlines())
    check("4 the scheduler's dict for the item has the new areas", it["areas"] == wide)
    fp = prompt_of(id, "fix1"); cut = fp.find("# REVIEW FINDINGS TO FIX")
    check("4 the fix prompt has the runner note before the findings", NOTE55 in fp[:max(cut, 0)] and f"({T1})" in fp[:max(cut, 0)]
          and "Point 3 of your rules does not apply" in fp and "never delete, skip or loosen an existing check" in fp)
    check("4 ... and the new areas in its scope line", f"touch only these areas: {wide};" in fp)
    check("4 the fresh review sees the new areas", f"declared areas ({wide})" in prompt_of(id, "review1"))
    check("4 the first review saw the old ones", "declared areas (apps/web/src/)" in prompt_of(id, "review0"))
    # two reviewers: one clean, one deciding; then the same after a restart in the second review (the first one's verdict is kept)
    _rf = bq.reviewers_for
    bq.reviewers_for = lambda it, runner: [bq.resolve_model("opus"), dict(bq.resolve_model("opus"), key="opus-second")]
    try:
        id = "ata-two"; add_row(id, "apps/web/src/"); git_wt(id)
        REV[id] = {"review0": review(id), "review0-r2": review(id, o=1, body=DEC(T1))}
        run(id)
        check("4 two reviewers, the second decides", tags(id) == ["implement", "review0", "review0-r2", "fix1", "review1", "review1-r2"]
              and S(id, "status") == "done" and row_areas(id) == "apps/web/src/," + T1)
        id = "ata-two-rs"; add_row(id, "apps/web/src/"); git_wt(id)
        REV[id] = {"review0": review(id, o=1, body=DEC(T1)), "review0-r2": review(id)}
        ended, _ = run(id, crash="review0-r2")
        check("4 died in the second review, nothing decided yet", not ended and row_areas(id) == "apps/web/src/" and not os.path.exists(bq.P("state", id, "auto-decision")))
        restart(id); run(id)
        check("4 the kept first review decides after the restart", tags(id) == ["review0-r2", "fix1", "review1", "review1-r2"]
              and S(id, "status") == "done" and row_areas(id) == "apps/web/src/," + T1 and NOTE55 in prompt_of(id, "fix1"))
    finally: bq.reviewers_for = _rf

# ---- (5) mixed decisions and refused shapes: today's stop ----
@section
def g5_no_automation():
    cases = (("ata-mix", "apps/web/src/", 2, DEC(T1) + "\n2. `DECISION gate check-all`: the gate file is off-limits.", "reviewer 1 lists a DECISION gate line"),
             ("ata-other", "apps/web/src/", 1, DEC("packages/chart/test/scale.test.ts"), "its package packages/chart/ holds none of the item's areas"),
             ("ata-src", "apps/web/src/", 1, DEC("apps/web/src/chart.ts"), "not a test file"),
             ("ata-docs", "apps/web/src/,docs/oracles/staged/a.md", 1, DEC("docs/oracles/staged/test/a.test.ts"), "under docs/"),
             ("ata-scripts", "apps/web/src/,scripts/ci/a.mjs", 1, DEC("scripts/ci/test/a.test.mjs"), "under scripts/"),
             ("ata-github", "apps/web/src/,.github/workflows/ci.yml", 1, DEC(".github/workflows/test/ci.test.mjs"), "under .github/"),
             ("ata-prose", "apps/web/src/", 1, "Charlie should widen the areas to the chart test.", "counts 1 owner item(s) but lists 0 DECISION line(s)"),
             ("ata-money", "packages/quote/src/", 1, DEC("packages/quote/test/price.test.ts"), "P4 money"),
             ("ata-semi", "apps/web/src/", 1, f"## Needs Charlie's decision\n\n1. DECISION widen-areas {T1}; apps/web/lib/x.ts", "names another path or DECISION after its paths"),
             ("ata-wrap", "apps/web/src/", 1, f"## Needs Charlie's decision\n\n1. `DECISION widen-areas {T1}`,\n   `apps/web/lib/x.ts`: both.", "names another path or DECISION after its paths"))
    for id, areas, o, body, why in cases:
        add_row(id, areas); git_wt(id); REV[id] = {"review0": review(id, o=o, body=body)}
        old = read(TSV); b0 = baks()
        run(id)
        check(f"5 {id}: the owner stop, word for word", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(o, 0))
        check(f"5 {id}: no fix round", no_fix(id) and S(id, "fix-rounds") is None)
        check(f"5 {id}: queue.tsv, backups, auto-decision untouched", read(TSV) == old and baks() == b0 and not os.path.exists(bq.P("state", id, "auto-decision")))
        check(f"5 {id}: the reason is logged", any(why in l for l in stayed(id, 0)))
        check(f"5 {id}: the label signal is needs-owner-decision", bq.merge_signal_for(S(id, "status"), S(id, "note")) == "needs-owner-decision")

# ---- (6) the off switch ----
@section
def g6_off_switch():
    for val in (False, 0, 1, "true", "on", None, [True]):
        bq.SETTINGS["auto_test_areas"] = val
        check(f"6 auto_test_areas = {val!r} is off", bq.auto_test_on() is False)
    bq.SETTINGS["auto_test_areas"] = True; check("6 true is on", bq.auto_test_on() is True)
    write_settings({}); check("6 no key is on", "auto_test_areas" not in bq.SETTINGS and bq.auto_test_on() is True)
    write_settings({"auto_test_areas": False})
    try:
        id = "ata-off"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
        old = read(TSV); b0 = baks()
        run(id)
        check("6 off: the owner stop, word for word", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 0))
        check("6 off: no fix round, queue.tsv untouched", no_fix(id) and read(TSV) == old and baks() == b0 and not os.path.exists(bq.P("state", id, "auto-decision")))
        check("6 off: no queue-55 line in runner.log", not logged(id, "queue-55"))
    finally: write_settings({})
    tracked = json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8"))
    check("6 the tracked settings.json has the switch on, with its note", tracked.get("auto_test_areas") is True
          and "docs/howto.d/queue-55-auto-test-areas.md" in tracked.get("_auto_test_areas_note", ""))

# ---- (7) the fix-round cap ----
@section
def g7_cap():
    id = "ata-again"; add_row(id, "apps/web/src/"); git_wt(id)
    REV[id] = {"review0": review(id, o=1, body=DEC(T1)), "review1": review(id, o=1, body=DEC(T2)), "review2": review(id, o=1, body=DEC(T3))}
    b0 = baks()
    run(id)
    check("7 a later review decides again while one fix round is still left", tags(id) == ["implement", "review0", "fix1", "review1", "fix2", "review2"])
    check("7 never past max_fix_rounds: the third stops for Charlie", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 2) and S(id, "fix-rounds") == "2")
    check("7 queue.tsv has the two decided paths, not the third", row_areas(id) == f"apps/web/src/,{T1},{T2}" and len(baks() - b0) == 2)
    check("7 the third is logged as no fix round left", len([l for l in stayed(id, 2) if "(no fix round left (2 of 2 used))" in l]) == 1)
    check("7 one auto-decision line per decided round", len((read(bq.P("state", id, "auto-decision")) or "").splitlines()) == 2)

# ---- (8) blocking findings next to a test-file owner item ----
@section
def g8_blocking():
    id = "ata-block"; add_row(id, "apps/web/src/"); git_wt(id)
    REV[id] = {"review0": review(id, b=1, o=1, body="1. Blocking: the scale overflows.\n\n" + DEC(T1))}
    run(id)
    check("8 blocking findings plus a test-file owner item: one fix round, then clean", tags(id) == ["implement", "review0", "fix1", "review1"] and S(id, "status") == "done")
    check("8 ... and that round adds the tests", NOTE55 in prompt_of(id, "fix1") and row_areas(id) == "apps/web/src/," + T1)
    id = "ata-block-gate"; add_row(id, "apps/web/src/"); git_wt(id)
    gate = "## Needs Charlie's decision\n\n1. `DECISION gate check-all`: off-limits."
    REV[id] = {"review0": review(id, b=1, o=1, body="1. Blocking: the scale overflows.\n\n" + gate), "review1": review(id, o=1, body=gate)}
    old = read(TSV)
    run(id)
    check("8 blocking plus a gate item: the fix round runs as before, no note", tags(id) == ["implement", "review0", "fix1", "review1"] and NOTE55 not in prompt_of(id, "fix1"))
    check("8 ... then the gate item stops it, as before", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 1) and read(TSV) == old)

# ---- (9) restarts ----
@section
def g9_restarts():
    unread = "the interrupted fix round's record has no readable test path"
    id = "ata-rs-fix"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    ended, _ = run(id, crash="fix1")
    pend = json.load(open(bq.P("state", id, "fix-pending.json")))
    check("9 died in fix round 1: fix-pending.json keeps the paths", not ended and S(id, "status") == "fix-1" and pend.get("auto_test_areas") == [T1])
    check("9 the fix-round note names the decision, not an owner stop", (S(id, "note") or "").startswith(f"queue-55: the runner decided the owner item(s) of the review: {T1} joined the areas")
          and bq.merge_signal_for(S(id, "status"), S(id, "note")) == "in-progress")
    tsv1 = read(TSV); b1 = baks()
    restart(id); run(id)
    check("9 the next life finishes that fix round, with the note", tags(id) == ["fix1", "review1"] and NOTE55 in prompt_of(id, "fix1") and S(id, "status") == "done")
    check("9 ... and writes queue.tsv no second time", read(TSV) == tsv1 and baks() == b1 and len((read(bq.P("state", id, "auto-decision")) or "").splitlines()) == 1
          and S(id, "fix-rounds") == "1")
    id = "ata-rs-mid"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    ended, _ = run(id, crash="build_prompts")
    check("9 died after the queue.tsv write, before the fix record", not ended and row_areas(id) == "apps/web/src/," + T1
          and not os.path.exists(bq.P("state", id, "fix-pending.json")) and S(id, "fix-rounds") is None)
    tsv1 = read(TSV); b1 = baks()
    restart(id); run(id)
    check("9 the next life keeps review 0 and runs fix round 1 once", tags(id) == ["fix1", "review1"] and S(id, "status") == "done" and NOTE55 in prompt_of(id, "fix1"))
    ad = (read(bq.P("state", id, "auto-decision")) or "").splitlines()
    check("9 ... with no second queue.tsv write, as its line says", read(TSV) == tsv1 and baks() == b1 and len(ad) == 2
          and ad[1].endswith(f"queue.tsv unchanged; already in its areas: {T1}"))
    id = "ata-rs-edit"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    run(id, crash="fix1"); set_row_areas(id, "apps/web/src/"); restart(id); run(id)
    check("9 T3 took the path out of the row: owner stop, no fix round", tags(id) == [] and S(id, "status") == "done-blocked"
          and S(id, "note") == NOTE(1, 0, f"; queue-55: the item's areas no longer hold {T1}"))
    id = "ata-rs-bad"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    run(id, crash="fix1")
    fp = bq.P("state", id, "fix-pending.json"); d = json.load(open(fp)); d["auto_test_areas"] = ["../outside.py"]; json.dump(d, open(fp, "w"))
    restart(id); run(id)
    check("9 a fix record with paths that cannot be read: the owner stop", tags(id) == [] and S(id, "status") == "done-blocked"
          and S(id, "note") == NOTE(1, 0, "; queue-55: " + unread))
    it = {"id": "ata-pend", "areas": "apps/web/src/," + T1}
    check("9 auto_test_pending: no decision, a string, an empty list, a list", bq.auto_test_pending(it, {"round": 1}) == ([], "")
          and bq.auto_test_pending(it, {"auto_test_areas": T1}) == ([], unread) and bq.auto_test_pending(it, {"auto_test_areas": []}) == ([], unread)
          and bq.auto_test_pending(it, {"auto_test_areas": [T1]}) == ([T1], ""))

# ---- (10) unknown state fails closed ----
@section
def g10_fail_closed():
    W = lambda it: bq.widen_test_areas(dict(it), [T1], "probe")
    it = add_row("ata-held", "apps/web/src/", held=True); old, oldh, b0 = read(TSV), read(HELD), baks()
    r = W(it)
    check("10 a held row is not rewritten", r[0] is None and r[1].startswith("queue.tsv line ") and read(TSV) == old and read(HELD) == oldh and baks() == b0)
    it = add_row("ata-edited", "apps/web/src/"); set_row_areas("ata-edited", "apps/web/src/,apps/web/lib/"); old = read(TSV)
    check("10 a row edited since the start", W(it) == (None, "the row's areas changed since the item started") and read(TSV) == old and baks() == b0)
    it = add_row("ata-dup", "apps/web/src/"); add_row("ata-dup", "apps/web/src/"); old = read(TSV)
    check("10 an id listed twice", W(it) == (None, "its id is in queue.tsv more than once") and read(TSV) == old and baks() == b0)
    it = add_row("ata-race", "apps/web/src/"); old = read(TSV); late = row_line("ata-late", "apps/late/src/")
    real_copy2 = shutil.copy2
    def racing_copy2(src, dst, **kw):   # `bqueue add` in another process appends a row between the backup and the write
        out = real_copy2(src, dst, **kw); open(TSV, "a", encoding="utf-8").write(late); return out
    shutil.copy2 = racing_copy2
    try: r = W(it)
    finally: shutil.copy2 = real_copy2
    nb = sorted(baks() - b0)
    check("10 a change during the write: nothing written over it", r[0] is None and r[1].startswith("queue.tsv changed while the runner rewrote it (backup ")
          and read(TSV) == old + late and len(nb) == 1 and read(nb[0]) == old)
    it = add_row("ata-after", "apps/web/src/"); late2 = row_line("ata-late2", "apps/late/src/"); b1 = baks()
    real_write = bq.write_rows
    def racing_write(path, text): real_write(path, text); open(path, "a", encoding="utf-8").write(late2)
    bq.write_rows = racing_write
    try: r = W(it)
    finally: bq.write_rows = real_write
    check("10 a change right after the write: the item stops, T3 is warned", r[0] is None and r[1].startswith("queue.tsv does not hold the new row right after the write") and "(backup " in r[1]
          and len(baks() - b1) == 1 and len(logged("ata-after", "WARNING: queue.tsv changed again right after the queue-55 write")) == 1)
    id = "ata-edit-run"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    HOOK[(id, "review0")] = lambda: set_row_areas("ata-edit-run", "apps/web/src/,apps/web/lib/")
    run(id); b2 = baks()
    check("10 end to end: T3 edits the row during the run: the owner stop", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 0)
          and no_fix(id) and row_areas(id) == "apps/web/src/,apps/web/lib/" and baks() == b2
          and len(logged(id, "stay with Charlie, as before (the row's areas changed since the item started)")) == 1)
    id = "ata-nohead"; add_row(id, "apps/web/src/"); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}   # no git_wt: rev-parse fails
    old = read(TSV); b3 = baks()
    run(id)
    check("10 end to end: a reviewed head git cannot name keeps the owner stop", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 0)
          and no_fix(id) and read(TSV) == old and baks() == b3
          and len(logged(id, "stay with Charlie, as before (the reviewed head is unknown (git rev-parse gave no commit id))")) == 1)
    it = add_row("ata-nosync", "apps/web/src/")
    real_sync = bq.sync_md
    def boom(): raise RuntimeError("disk full")
    bq.sync_md = boom
    try: r = W(it)
    finally: bq.sync_md = real_sync
    check("10 a failed republish still widens, and says so", r[0] == "apps/web/src/," + T1
          and "commit-scope areas not republished here (RuntimeError); the runner loop writes them within one poll" in r[1])

# ---- (11) CI's published copy of the commit-scope areas ----
@section
def g11_published_copy():
    it = add_row("ata-pub", "apps/web/src/")
    bq.DRY = False   # the runner publishes the copy CI reads only outside dry runs
    try:
        bq.sync_md(); before = read(PUB)
        r = bq.widen_test_areas(dict(it), [T1], "probe"); after = read(PUB)
    finally: bq.DRY = DRY0
    check("11 before: the row without the path", "ata-pub\tapps/web/src/" in (before or "").splitlines())
    check("11 after: CI's copy has the path and equals the runner's own file", r[0] == "apps/web/src/," + T1 and f"ata-pub\tapps/web/src/,{T1}" in (after or "").splitlines()
          and after == read(bq.P("state", "commit-scope-areas.tsv")))

# ---- (12) labels ----
@section
def g12_labels():
    id = "ata-lbl-fix"; add_row(id, "apps/web/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T1))}
    run(id, crash="fix1")   # before the fakes below: git runs through sh, and the fake sh gives no commit id
    PRS = {}
    class RR:
        def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
    def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
        if cmd[:3] == ["gh", "pr", "edit"]:
            p = PRS[cmd[3]]
            for a, b in zip(cmd, cmd[1:]):
                if a == "--add-label" and b not in p["labels"]: p["labels"].append(b)
                if a == "--remove-label" and b in p["labels"]: p["labels"].remove(b)
        elif cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd
        return RR(0)   # gh pr comment, gh label create: nothing to keep
    saved = (bq.sh, bq.pr_info, bq.ci_unexpected_failures, bq.money_item, bq.m10_seat_on)
    bq.sh = fake_sh
    bq.pr_info = lambda url: {"state": "OPEN", "isDraft": PRS[url]["draft"], "labels": [{"name": l} for l in PRS[url]["labels"]], "headRefOid": PRS[url]["head"]}
    bq.money_item = lambda id, areas=None, head=None: False
    bq.m10_seat_on = lambda: False
    def label(id, sha, ci=()):
        url = S(id, "pr"); PRS.setdefault(url, {"labels": [], "draft": True})["head"] = sha
        bq.ci_unexpected_failures = lambda i, u, h, labels=None: None if ci is None else list(ci)
        bq.DRY = False
        try: bq.sync_merge_label(id)
        finally: bq.DRY = DRY0
        return [l for l in PRS[url]["labels"] if l in bq.MERGE_LABELS]
    try:
        check("12 the decided fix round: in-progress", S(id, "status") == "fix-1" and label(id, head(id)) == ["in-progress"])
        check("12 the owner stop of a mixed review: needs-owner-decision", label("ata-mix", head("ata-mix")) == ["needs-owner-decision"])
        id = "ata-auto"; rs = S(id, "reviewed-sha") or ""
        check("12 decided and clean, CI unknown: in-progress", len(rs) == 40 and label(id, rs, ci=None) == ["in-progress"])
        check("12 decided and clean, CI red: needs-attention", label(id, rs, ci=["test: 1 failed"]) == ["needs-attention"])
        check("12 a head the fresh review never saw: needs-attention", label(id, "f" * 40) == ["needs-attention"])
        check("12 the reviewed head with green CI: ready-to-merge", label(id, rs) == ["ready-to-merge"] and PRS[S(id, "pr")]["draft"] is False)
    finally: bq.sh, bq.pr_info, bq.ci_unexpected_failures, bq.money_item, bq.m10_seat_on = saved

# ---- (13) the howto ----
@section
def g13_howto():
    h = read(os.path.join(ROOT, "docs", "howto.d", "queue-55-auto-test-areas.md")) or ""
    check("13 the howto names the switch, the backup and the undo", '"auto_test_areas": false' in h and "queue.tsv.bak-" in h and "auto-decision" in h)

# ---- (14) the scheduler's overlap rule (review round 0) ----
@section
def g14_overlap():
    T4, T5 = "apps/ovl/test/ovl.test.ts", "apps/ovl/test/race.test.ts"   # a package no other group uses
    other = {"number": 9001, "url": "https://github.com/o/r/pull/9001", "base": "main", "head": "queue/ata-ovl-other-2026-12-17", "files": [T4]}
    add_row("ata-ovl-hold", "apps/ovl/lib/," + T4)   # another item that declares T4; it runs only while its status is live
    claim = "\n" + "\n".join(["## Claims", "", "| Item | Status | Who | Areas |", "|---|---|---|---|", f"| hand-ovl | claimed | t3 | {T4} |"]) + "\n"
    def setup(kind):
        if kind == "running": bq.sset("ata-ovl-hold", "status", "fix-1")
        elif kind == "pr": OPEN_PRS["r"] = [other]
        elif kind == "claim": open(bq.QUEUE_MD, "a", encoding="utf-8").write(claim)
        elif kind == "unknown": OPEN_PRS["r"] = None
    def undo():
        bq.sset("ata-ovl-hold", "status", "done"); OPEN_PRS.pop("r", None)
        open(bq.QUEUE_MD, "w", encoding="utf-8").write((read(bq.QUEUE_MD) or "").replace(claim, ""))
    rule = f"adding {T4} would break the scheduler's overlap rule: "
    cases = (("running", rule + "areas overlap running item ata-ovl-hold"),
             ("pr", rule + f"areas overlap open PR #9001 ({T4})"),
             ("claim", rule + "areas overlap manual claim hand-ovl (t3) in QUEUE.md"),
             ("unknown", "the open-PR list of r is unknown (a gh error, a timeout or no gh budget left), so the scheduler's overlap rule cannot be checked"))
    for kind, why in cases:
        id = f"ata-ovl-{kind}"; add_row(id, "apps/ovl/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T4))}
        setup(kind); old = read(TSV); b0 = baks()
        try: run(id)
        finally: undo()
        check(f"14 {kind}: the owner stop, word for word", S(id, "status") == "done-blocked" and S(id, "note") == NOTE(1, 0)
              and bq.merge_signal_for(S(id, "status"), S(id, "note")) == "needs-owner-decision")
        check(f"14 {kind}: no fix round", no_fix(id) and S(id, "fix-rounds") is None)
        check(f"14 {kind}: queue.tsv, backups, auto-decision untouched", read(TSV) == old and baks() == b0 and not os.path.exists(bq.P("state", id, "auto-decision")))
        check(f"14 {kind}: the reason is logged", len([l for l in stayed(id, 0) if f"({why})" in l]) == 1)
    check("14 the claim is gone from QUEUE.md again", "hand-ovl" not in (read(bq.QUEUE_MD) or ""))
    # nothing live holds T4: a finished item declares it, a running row sits next to it, and a PR changes other files
    add_row("ata-ovl-near", "apps/ovl/lib/"); bq.sset("ata-ovl-near", "status", "review-1")
    OPEN_PRS["r"] = [dict(other, files=["apps/ovl/lib/near.ts", "apps/web/test/ovl.test.ts"])]
    id = "ata-ovl-free"; add_row(id, "apps/ovl/src/"); git_wt(id); REV[id] = {"review0": review(id, o=1, body=DEC(T4))}
    try: run(id)
    finally: bq.sset("ata-ovl-near", "status", "done"); OPEN_PRS.pop("r", None)
    check("14 nothing live holds the path: the runner decides, and the fix round runs", tags(id) == ["implement", "review0", "fix1", "review1"]
          and S(id, "status") == "done" and row_areas(id) == "apps/ovl/src/," + T4 and len(logged(id, "queue-55 auto-decision")) == 1)
    # two running items add one path in turn: the second one meets the new row of the first in queue.tsv
    a, b = add_row("ata-ovl-a", "apps/ovl/src/"), add_row("ata-ovl-b", "apps/ovl/src/")
    for x in ("ata-ovl-a", "ata-ovl-b"): bq.sset(x, "status", "review-0")
    ra = bq.widen_test_areas(dict(a), [T5], "probe"); old = read(TSV); b1 = baks()
    rb = bq.widen_test_areas(dict(b), [T5], "probe")
    check("14 the first of two items adds the path", ra[0] == "apps/ovl/src/," + T5)
    check("14 the second item stops at the row of the first and writes nothing", rb == (None, f"adding {T5} would break the scheduler's overlap rule: areas overlap running item ata-ovl-a")
          and read(TSV) == old and baks() == b1)
    OPEN_PRS["r"] = None   # a restart after the write: the path is in the row, so no PR list is read
    try: rc = bq.widen_test_areas(dict(bq.queue_row("ata-ovl-a")), [T5], "probe")
    finally: OPEN_PRS.pop("r", None)
    check("14 a path the areas hold already needs no PR list", rc[0] == "apps/ovl/src/," + T5 and rc[1].endswith(f"queue.tsv unchanged; already in its areas: {T5}"))
    for x in ("ata-ovl-a", "ata-ovl-b"): bq.sset(x, "status", "done")
    h = read(os.path.join(ROOT, "docs", "howto.d", "queue-55-auto-test-areas.md")) or ""
    check("14 the howto lists the overlap rule", "overlap_blocks" in h and "open_prs" in h)

if fails:
    sys.stdout.write(OUT.getvalue()[-6000:])
    print(f"FAIL ({len(fails)} of {n_checks[0]} checks): " + "; ".join(fails)); print(f"scratch home kept: {home}"); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print(f"ok: owner-decision shortcut for test files (queue-55), {n_checks[0]} checks")
