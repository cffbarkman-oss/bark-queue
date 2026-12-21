"""queue-41-areas-claims-hygiene (rev-fable-mig-14 decision 1; research-12 F15, F16, F17). Run: python3 -I tests/test_areas_claims.py

A scratch BQ_HOME with BLOOM (bloom_imported on), bark-recon and bark-queue, and an empty fake PR fixture: no gh, no network, no sleep.
Probes:
 (1) `bqueue add` refuses a row whose areas hold *, ?, [ or ] in a gate 11 repo (BLOOM, bark-recon), with the explicit-list rule
     in the message, and writes nothing; in bark-queue (no gate 11) the same row is added with a warning; with bloom_imported off a
     BLOOM glob row only warns; a plain row gets no glob line at all;
 (2) write_areas_file logs one warning per row that still has such an area (queue rows and extra_area_rows), once a process,
     and writes the row unchanged;
 (3) a manual claim in QUEUE.md holds its areas on every status but done (case-insensitive): draft-pr, blocked, held, queued,
     running and claimed block an overlapping item, done does not; an unknown or empty status blocks and is logged once;
 (4) cmd_start has no runner.lock branch, and the flock in acquire_runner_lock is still the guard;
     restart-watcher.sh and its .bak are gone.
Against origin/main before queue-41, probes (1), (2), the draft-pr/blocked/held/unknown claims of (3) and the files of (4) all fail."""
import os, io, sys, json, inspect, argparse, tempfile, contextlib, importlib.util
tempfile.tempdir = None   # another probe in the same interpreter may have removed its own TMPDIR
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqareasclaims-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
json.dump({"bloom_imported": True}, open(os.path.join(home, "settings.json"), "w"))
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {}, "states": {}}, open(FX, "w"))
QMD = os.path.join(home, "QUEUE.md")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=QMD, BQ_FIXTURE_PRS=FX, BQ_PUBLISHED_AREAS="")
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.REPOS.clear()
bq.REPOS.update({"bark-recon": {"trunk": "main", "slug": "acme/bark-recon", "path": "/nonexistent"},
                 "bark-queue": {"trunk": "main", "slug": "acme/bark-queue", "path": "/nonexistent"},
                 "BLOOM": {"trunk": "main", "slug": "acme/BLOOM", "path": "/nonexistent"}})
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
LOG = []; bq.log = LOG.append
def said(text): return sum(1 for m in LOG if text in m)
fails = []
def check(name, fn):
    """A probe that raises (a helper missing on the old code, say) fails like a false one."""
    try: ok = fn()
    except Exception as e: ok = False; name += f" (raised {type(e).__name__}: {str(e)[:160]})"
    if ok is not True: fails.append(name)

RULE = "list every path explicitly"
def line(id, repo, areas):
    subject = "ci(<id>): x" if repo in ("BLOOM", "bark-recon") else f"queue({id}): x"   # gate 11 takes ci(<id>) as written
    return "\t".join([id, repo, "@trunk", "opus", "p.md", areas, "-", subject, "t", "-", "-"])
def queued_ids(): return [r["id"] for r in bq.parse_tsv(bq.QUEUE_TSV)]
def add(*rows):
    """`bqueue add` on a TSV of `rows`: (exit code, printed text). The planning gate is overridden: it is not under test here."""
    src = tempfile.mkdtemp(dir=home, prefix="add-"); open(os.path.join(src, "p.md"), "w").write("x\n")
    path = os.path.join(src, "rows.tsv"); open(path, "w").write("\n".join(rows) + "\n")
    out, rc = io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try: bq.cmd_add(argparse.Namespace(tsv=path, hold=False, plan_override="probe: the planning gate is not under test"))
        except SystemExit as e: rc = e.code
    return rc, out.getvalue()

# ---- (1) `bqueue add`: refused in a gate 11 repo, warned elsewhere ----
for n, area in enumerate(("apps/web/*.ts", "docs/?.md", "packages/[ab]/", "packages/x]/", "apps/**")):
    rc, out = add(line(f"bloom-glob-{n}", "BLOOM", f"apps/api/,{area}"))
    check(f"1 BLOOM row with area {area} is refused, with the explicit-list rule, and nothing is added",
          lambda: rc == 2 and out.count("error:") == 1 and RULE in out and f"area {area} holds" in out and "nothing added" in out and f"bloom-glob-{n}" not in queued_ids())
rc, out = add(line("recon-glob", "bark-recon", "src/*.ts"))
check("1 bark-recon glob row is refused", lambda: rc == 2 and RULE in out and out.count("error:") == 1 and "recon-glob" not in queued_ids())
rc, out = add(line("bloom-ok", "BLOOM", "apps/web/"), line("bloom-bad", "BLOOM", "apps/api/,docs/*"))
check("1 one glob row refuses the whole file (all or nothing)", lambda: rc == 2 and "bloom-ok" not in queued_ids() and "bloom-bad" not in queued_ids())
rc, out = add(line("queue-glob", "bark-queue", "tests/test_*.py,bqlib/cli.py"))
check("1 bark-queue glob row is added with a warning that names the rule",
      lambda: rc == 0 and "queue-glob" in queued_ids() and "warn: queue-glob (line 1): area tests/test_*.py holds" in out
      and RULE in out and "repo bark-queue has no gate 11" in out)
rc, out = add(line("bloom-plain", "BLOOM", "apps/web/,docs/x.md"))
check("1 a plain BLOOM row is added with no glob line", lambda: rc == 0 and "bloom-plain" in queued_ids() and "holds *" not in out)
bq.SETTINGS["bloom_imported"] = False
rc, out = add(line("bloom-preimport", "BLOOM", "docs/*.md"))
check("1 with bloom_imported off, a BLOOM glob row only warns", lambda: rc == 0 and "bloom-preimport" in queued_ids() and "warn: bloom-preimport" in out)
bq.SETTINGS["bloom_imported"] = True
check("1 the row is written as given, never rewritten",
      lambda: next(r for r in bq.parse_tsv(bq.QUEUE_TSV) if r["id"] == "queue-glob")["areas"] == "tests/test_*.py,bqlib/cli.py")

# ---- (2) write_areas_file: one warning per glob row, the row itself unchanged ----
LOG.clear(); getattr(bq, "_areas_glob_said", set()).clear()   # a fresh process logs each glob row again
bq.SETTINGS["extra_area_rows"] = {"review-lane-x": "tests/review_*.py,docs/review/"}
bq.write_areas_file(); bq.write_areas_file()
AREAS = open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines()
check("2 one warning for the queue glob row over two writes", lambda: said("row queue-glob has area tests/test_*.py") == 1)
check("2 one warning for the pre-import BLOOM glob row", lambda: said("row bloom-preimport has area docs/*.md") == 1)
check("2 one warning for a glob extra_area_rows row", lambda: said("row review-lane-x has area tests/review_*.py") == 1)
check("2 no warning for a plain row", lambda: said("row bloom-plain ") == 0)
check("2 exactly three glob warnings in all", lambda: said("commit-scope-areas.tsv row ") == 3)
check("2 the glob rows are written unchanged", lambda: "queue-glob\ttests/test_*.py,bqlib/cli.py" in AREAS and "review-lane-x\ttests/review_*.py,docs/review/" in AREAS)
bq.SETTINGS["extra_area_rows"] = {"review-lane-x": "tests/review_a.py,docs/review/"}
bq.write_areas_file()
check("2 a row whose areas lost the glob is not warned again", lambda: said("commit-scope-areas.tsv row ") == 3)
bq.SETTINGS.pop("extra_area_rows")

# ---- (3) manual claims: every status but done holds the claim's areas ----
IT = {"id": "bloom-claimprobe", "repo": "BLOOM", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "apps/web/src/",
      "depends": "-", "commit_subject": "ci(bloom-claimprobe): x", "title": "t", "adopt": "-", "kind": "-"}
def blocks(claims): return [k for k, _w in bq.overlap_blocks(IT, {}, [], claims)]
def claim(st, areas="apps/web/"): return [("sol-1", st, "Sol", [areas])]
for st in ("draft-pr", "blocked", "held", "queued", "running", "claimed", "Draft-PR", "BLOCKED", " held "):
    check(f"3 a {st.strip()!r} claim blocks an overlapping item", lambda: blocks(claim(st)) == ["claim:sol-1"])
for st in ("done", "Done", "DONE", " done "):
    check(f"3 a {st.strip()!r} claim does not block", lambda: blocks(claim(st)) == [])
check("3 a draft-pr claim on other areas does not block", lambda: blocks(claim("draft-pr", "apps/api/")) == [])
LOG.clear()
check("3 an unknown status blocks", lambda: blocks(claim("parked")) == ["claim:sol-1"] and blocks(claim("parked")) == ["claim:sol-1"])
check("3 the unknown status is logged once", lambda: said("claim sol-1 has unknown status 'parked'") == 1 and len(LOG) == 1)
check("3 an empty status blocks and is logged once",
      lambda: blocks(claim("")) == ["claim:sol-1"] and blocks(claim(None)) == ["claim:sol-1"] and said("unknown status '(empty)'") == 1)
check("3 a known status is never logged", lambda: blocks(claim("draft-pr")) and blocks(claim("done")) == [] and said("unknown status") == 2)
open(QMD, "w").write("# Pipeline queue\n\n## Claims\n\n| Item | Status | Who | Areas |\n|---|---|---|---|\n"
                     "| sol-a | Draft-PR | Sol | apps/web/src/a.ts |\n| sol-b | done | Sol | apps/web/ |\n"
                     "| sol-c | blocked | Astra | apps/api/ |\n| sol-d | held | Astra | apps/web/src/b/ |\n\n## Other\n")
check("3 read from QUEUE.md: the draft-pr and held claims block, done and the other area do not",
      lambda: [k for k, _w in bq.overlap_blocks(IT, {}, [])] == ["claim:sol-a", "claim:sol-d"])

# ---- (4) dead restart code: the no-op lock check and the restart-watcher.sh script ----
check("4 cmd_start has no runner.lock branch", lambda: "runner.lock" not in inspect.getsource(bq.cmd_start))
for f in ("restart-watcher.sh", "restart-watcher.sh.bak"):
    check(f"4 {f} is deleted", lambda: not os.path.lexists(os.path.join(ROOT, f)))
def second_runner():
    held = bq.acquire_runner_lock()
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try: bq.acquire_runner_lock(); return False
            except SystemExit as e: return e.code == 0 and "already running" in out.getvalue()
    finally: held.close(); bq._IS_RUNNER[0] = False
check("4 the flock in acquire_runner_lock still stops a second runner", second_runner)
check("4 the lock is free again once the first runner's file closes", lambda: (bq.acquire_runner_lock().close(), bq._IS_RUNNER.__setitem__(0, False)) == (None, None))

if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("test_areas_claims: all probes pass")
