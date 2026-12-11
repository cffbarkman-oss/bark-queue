"""Probe tests for queue-bloom-subjects-after-import (import-04 F2): BLOOM rows use gate-11 subjects once bark-recon is
imported into BLOOM main. Run: python3 -I tests/test_bloom_subjects.py (no network, scratch BQ_HOME, never the live queue)."""
import os, sys, tempfile, importlib.util, json, glob, io, contextlib, subprocess, shutil, atexit
BQ_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py")
home = tempfile.mkdtemp(prefix="bqtest-bloom-")
atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
os.environ.pop("BQ_PUBLISHED_AREAS", None)
json.dump({"bark-recon": {"slug": "x/recon", "trunk": "t", "path": "/nonexistent"}, "BLOOM": {"slug": "x/bloom", "trunk": "main", "path": "/nonexistent"}},
          open(os.path.join(home, "repos.json"), "w"))
def settings(**kw): json.dump(kw, open(os.path.join(home, "settings.json"), "w"))
settings()
open(os.path.join(home, "prompts", "p.md"), "w").write("x")
# a prompt whose own text names subjects: docs(<the id>) and feat(x) fail gate 11; ci(<id>) and fix(review-<id>) pass
BP = "Commit subject: `docs(bloom-p): <summary>`\n- or `ci(<id>): <summary>`, fix(review-<id>): ok, feat(x): no\n"
for f in ("bp.md", "bd.md"): open(os.path.join(home, "prompts", f), "w").write(BP.replace("bloom-p", "bloom-done") if f == "bd.md" else BP)
shutil.copytree(os.path.join(os.path.dirname(BQ_PY), "templates"), os.path.join(home, "templates"))
fails = []
def check(name, cond):
    if not cond: fails.append(name)

COLS = ["id", "repo", "base", "model", "prompt_file", "areas", "depends", "commit_subject", "title", "adopt", "kind"]
def row(id, repo, subject, kind="code", areas="docs/x/", prompt="p.md", adopt="-"):
    return "\t".join([id, repo, "@trunk", "claude:opus", prompt, areas, "-", subject, f"title {id}", adopt, kind])
QUEUE = ("#" + "\t".join(COLS) + "\n"
         + row("recon-a", "bark-recon", "ci(<id>): <summary>") + "\n"
         + "# a comment line stays as it is\n"
         + row("bloom-done", "BLOOM", "docs(<id>): <summary>", prompt="bd.md") + "\n"
         + row("bloom-res", "BLOOM", "-", kind="research", areas="-") + "\n"
         + row("bloom-a", "BLOOM", "docs(<id>): <summary>") + "\n"
         + "\n"
         + row("bloom-ok", "BLOOM", "ci(<id>): <summary>") + "\n"
         # an old row with no kind column (kind defaults to code) and its own summary text
         + "\t".join(["bloom-b", "BLOOM", "@trunk", "claude:opus", "p.md", "docs/y/", "-", "docs(bloom-b): keep this text", "title"]) + "\n"
         # a row that continues an existing branch: its earlier commits keep their docs() subjects
         + row("bloom-adopt", "BLOOM", "docs(<id>): <summary>", adopt="/wt/bloom-adopt|feat/bloom-adopt") + "\n"
         # a pending row whose subject is already fine but whose prompt text still names docs(<id>)
         + row("bloom-p", "BLOOM", "ci(<id>): <summary>", prompt="bp.md") + "\n"
         # what a runner restart leaves: pr and branch state but no status file (queue-bloom-fix3 fix 1)
         + row("bloom-r", "BLOOM", "docs(<id>): <summary>") + "\n"
         # a subject with no type(scope): prefix: its text would be lost, so it is flagged, never rewritten (fix 3)
         + row("bloom-free", "BLOOM", "free text no type") + "\n")
HELD = "#" + "\t".join(COLS) + "\n" + row("bloom-held", "BLOOM", "docs(<id>): <summary>") + "\n"
def reset_queue():
    for f in glob.glob(os.path.join(home, "queue*.tsv*")): os.remove(f)
    open(os.path.join(home, "queue.tsv"), "w").write(QUEUE); open(os.path.join(home, "queue-held.tsv"), "w").write(HELD)
reset_queue()
os.makedirs(os.path.join(home, "state", "bloom-done")); open(os.path.join(home, "state", "bloom-done", "status"), "w").write("done\n")
open(os.path.join(home, "state", "bloom-done", "pr"), "w").write("https://example.invalid/BLOOM/pull/7\n")
os.makedirs(os.path.join(home, "state", "bloom-r"))
open(os.path.join(home, "state", "bloom-r", "pr"), "w").write("https://example.invalid/BLOOM/pull/9\n")
open(os.path.join(home, "state", "bloom-r", "branch"), "w").write("queue/bloom-r\n")

spec = importlib.util.spec_from_file_location("bq", BQ_PY)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
check("tests never publish the CI areas file", bq.PUBLISHED_AREAS_FILE == "")
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
def cli(*args):
    """The real command line, as a fresh process: settings.json is read at start."""
    r = subprocess.run([sys.executable, "-I", BQ_PY, *args], capture_output=True, text=True, env=dict(os.environ), timeout=120)
    return r.returncode, r.stdout + r.stderr
def rows_of(text): return bq.parse_tsv(text)
def tsv(text):
    p = os.path.join(home, "add.tsv"); open(p, "w").write(text); return bq.parse_tsv(p)
def verrs(line): return bq.validate_rows(tsv(line + "\n"), set(), home)[0]

# ---- setting off: nothing changes ----
check("default is off", bq.DEFAULT_SETTINGS["bloom_imported"] is False and bq.SETTINGS["bloom_imported"] is False and not bq.bloom_imported())
check("off: BLOOM docs(<id>) passes the validator", verrs(row("new-bloom", "BLOOM", "docs(<id>): <summary>")) == [])
check("off: bark-recon docs(<id>) still fails", any("gate 11" in e for e in verrs(row("new-recon", "bark-recon", "docs(<id>): <summary>"))))
check("off: bark-recon ci(<id>) passes", verrs(row("new-recon", "bark-recon", "ci(<id>): <summary>")) == [])
qrows = bq.parse_tsv(bq.QUEUE_TSV); bloom_a = [r for r in qrows if r["id"] == "bloom-a"][0]
check("off: no BLOOM row needs a new subject", not any(bq.subject_needs_gate11(r) for r in qrows))
check("off: the runner does not hold a BLOOM docs row", "gate 11" not in str(bq.item_reason(bloom_a, qrows, {}, {"BLOOM": []})))
bloom_p = [r for r in qrows if r["id"] == "bloom-p"][0]
RUNNER = {"runner": "claude", "model": "opus", "key": "opus"}
def prompts_for(it): return bq.build_prompts(it, "main", "/wt/x", "b", RUNNER)
check("off: the BLOOM item prompt is the prompt file as it is", prompts_for(bloom_p)[0] == BP)
rc, out = cli("bloom-subjects")
check("off: dry run refuses", rc == 2 and "refused" in out)
rc, out = cli("bloom-subjects", "--apply")
check("off: apply refuses", rc == 2 and "refused" in out)
check("off: queue untouched, no backup", open(bq.QUEUE_TSV).read() == QUEUE and open(bq.HELD_TSV).read() == HELD
      and not glob.glob(os.path.join(home, "queue*.tsv.bak-*")))
settings(bloom_imported="true")   # only a JSON true turns it on
bq.reload_settings()
check("a string is not true", not bq.bloom_imported())
rc, out = cli("bloom-subjects")
check("string setting: refuses", rc == 2)
rc, out = cli("status")
check("off: status still works", rc == 0 and "counts:" in out)

# ---- setting on ----
settings(bloom_imported=True); bq.reload_settings()
check("on: reload picks it up", bq.bloom_imported())
check("on: BLOOM docs(<id>) is a validator error", any("BLOOM commit_subject must be" in e for e in verrs(row("new-bloom", "BLOOM", "docs(<id>): <summary>"))))
for s in ("ci(<id>): <summary>", "fix(review-<id>): <summary>", "review(<id>): <summary>"):
    check(f"on: BLOOM {s} passes", verrs(row("new-bloom", "BLOOM", s)) == [])
check("on: BLOOM research row without a subject passes", verrs(row("new-res", "BLOOM", "-", kind="research", areas="-")) == [])
check("on: bark-recon unchanged", any("gate 11" in e for e in verrs(row("new-recon", "bark-recon", "docs(<id>): <summary>"))))
check("on: the runner holds a BLOOM docs row", "bloom-subjects --apply" in str(bq.item_reason(bloom_a, qrows, {}, {"BLOOM": []})))
bloom_ok = [r for r in qrows if r["id"] == "bloom-ok"][0]
check("on: the runner does not hold a BLOOM ci row", "gate 11" not in str(bq.item_reason(bloom_ok, qrows, {}, {"BLOOM": []})))

# the task text's own subject: the runner's subject is stated first and wins over it (prompt files are never rewritten)
ip = prompts_for(bloom_p)[0]
check("on: BLOOM item prompt starts with the runner's subject, then the unchanged task text",
      ip.startswith("Runner note: commit subject `ci(bloom-p): <summary>`") and "overrides any commit subject the task text" in ip and ip.endswith("\n\n" + BP))
# fix 2: a row whose own subject fails gate 11 gets a plain note for T3, never "this subject overrides"
bloom_a_ip = prompts_for(bloom_a)[0]
check("on: a row whose subject fails gate 11 gets the needs-T3 note, not the override note",
      bloom_a_ip.startswith("Runner note: this row's commit subject `docs(bloom-a): <summary>` fails gate 11")
      and "needs T3" in bloom_a_ip and "overrides" not in bloom_a_ip and bloom_a_ip.endswith("\n\nx"))
check("on: implement and fix templates still carry the runner's subject", all("ci(bloom-p): <summary>" in t for t in prompts_for(bloom_p)[1:4]))
recon_a = [r for r in qrows if r["id"] == "recon-a"][0]
check("on: bark-recon item prompt unchanged", prompts_for(recon_a)[0] == "x")
check("on: BLOOM research item prompt unchanged", prompts_for([r for r in qrows if r["id"] == "bloom-res"][0])[0] == "x")

# areas file: BLOOM code rows are published exactly as bark-recon rows (already the case before this change; kept)
pub = os.path.join(home, "published-areas.tsv")
_dry, _pub = bq.DRY, bq.PUBLISHED_AREAS_FILE
bq.DRY, bq.PUBLISHED_AREAS_FILE = False, pub
try: bq.write_areas_file()
finally: bq.DRY, bq.PUBLISHED_AREAS_FILE = _dry, _pub
pl = open(pub).read().splitlines() if os.path.exists(pub) else []
check("areas file: published copy matches the state copy", pl == open(os.path.join(home, "state", "commit-scope-areas.tsv")).read().splitlines())
for id, areas in (("recon-a", "docs/x/"), ("bloom-a", "docs/x/"), ("bloom-b", "docs/y/"), ("bloom-held", "docs/x/"), ("bloom-ok", "docs/x/")):
    check(f"areas file has {id}", f"{id}\t{areas}" in pl)

# dry run: lists each row that changes, writes nothing
rc, out = cli("bloom-subjects")
check("dry run exit 0", rc == 0)
check("dry run lists bloom-a", "queue.tsv:6\tbloom-a\tdocs(<id>): <summary>\t->\tci(<id>): <summary>" in out)
check("dry run keeps the summary text", "bloom-b\tdocs(bloom-b): keep this text\t->\tci(<id>): keep this text" in out)
check("dry run lists held rows", "queue-held.tsv:2\tbloom-held\tdocs(<id>): <summary>\t->\tci(<id>): <summary>" in out)
check("dry run names the started row but leaves it", "bloom-done\tunchanged: status done, PR https://example.invalid/BLOOM/pull/7" in out
      and "bloom-done\tdocs" not in out)
check("dry run skips research, ok and bark-recon rows", not any(x in out for x in ("bloom-res", "bloom-ok", "recon-a")))
check("dry run leaves the adopted row alone and names its branch", "bloom-adopt\tunchanged: adopts feat/bloom-adopt, PR -" in out
      and "bloom-adopt\tdocs" not in out)
check("dry run: pr and branch state without status counts as started", "bloom-r\tunchanged: state pr, branch, PR https://example.invalid/BLOOM/pull/9 "
      "(already started; check its commits by hand" in out and "bloom-r\tdocs" not in out)
check("dry run flags a subject with no type(scope) prefix", "queue.tsv:13\tbloom-free\tfree text no type\tunchanged: no 'type(scope): ' prefix" in out
      and "bloom-free\tfree text no type\t->" not in out and "1 row(s) have a subject with no 'type(scope): ' prefix" in out)
check("dry run counts the started rows", "3 started row(s) need a new subject but are left alone" in out)
check("dry run lists a pending row whose prompt names docs(<id>)", "queue.tsv:11\tbloom-p\tprompt bp.md names docs(<id>), feat(x): not rewritten" in out
      and "1 pending row(s) have prompt text naming a subject gate 11 rejects" in out)
check("prompt listing: not for started rows or rows with a clean prompt", not any(f"{x}\tprompt " in out for x in ("bloom-done", "bloom-a", "bloom-b")))
check("dry run says nothing written", "dry run: 3 row(s) would change; nothing written" in out)
check("dry run: files untouched, no backup", open(bq.QUEUE_TSV).read() == QUEUE and open(bq.HELD_TSV).read() == HELD
      and not glob.glob(os.path.join(home, "queue*.tsv.bak-*")))

# apply: backup first, then only the commit_subject column changes
rc, out = cli("bloom-subjects", "--apply")
check("apply exit 0", rc == 0 and "done: 3 row(s) now use ci(<id>); check the 3 started row(s) above by hand" in out)
check("apply also lists the adopted, restarted and unprefixed rows as unchanged", all(f"{x}\tunchanged: " in out for x in ("bloom-adopt", "bloom-r"))
      and "bloom-free\tfree text no type\tunchanged: " in out)
qb = glob.glob(os.path.join(home, "queue.tsv.bak-*-bloom-subjects")); hb = glob.glob(os.path.join(home, "queue-held.tsv.bak-*-bloom-subjects"))
check("apply wrote one backup per file", len(qb) == 1 and len(hb) == 1)
check("backups hold the old bytes", qb and open(qb[0]).read() == QUEUE and hb and open(hb[0]).read() == HELD)
new_q, new_h = open(bq.QUEUE_TSV).read(), open(bq.HELD_TSV).read()
check("apply: exactly the planned changes", new_q == QUEUE.replace(row("bloom-a", "BLOOM", "docs(<id>): <summary>"), row("bloom-a", "BLOOM", "ci(<id>): <summary>"))
      .replace("docs(bloom-b): keep this text", "ci(<id>): keep this text"))
check("apply: adopted, restarted (pr+branch, no status) and unprefixed rows unchanged",
      all(r in new_q for r in (row("bloom-adopt", "BLOOM", "docs(<id>): <summary>", adopt="/wt/bloom-adopt|feat/bloom-adopt"),
                               row("bloom-r", "BLOOM", "docs(<id>): <summary>"), row("bloom-free", "BLOOM", "free text no type")))
      and not os.path.exists(os.path.join(home, "state", "bloom-r", "status")))
check("apply: prompt files are never rewritten", open(os.path.join(home, "prompts", "bp.md")).read() == BP)
check("apply: held row rewritten", new_h == HELD.replace("docs(<id>)", "ci(<id>)"))
check("apply: done row and its history untouched", row("bloom-done", "BLOOM", "docs(<id>): <summary>", prompt="bd.md") in new_q
      and open(os.path.join(home, "state", "bloom-done", "status")).read() == "done\n")
ol, nl = QUEUE.split("\n"), new_q.split("\n")
check("apply: same lines, only column 8 differs", len(ol) == len(nl) and all(
    a == b or (a.split("\t")[:7] == b.split("\t")[:7] and a.split("\t")[8:] == b.split("\t")[8:]) for a, b in zip(ol, nl)))
check("apply: validator now passes for every BLOOM row", not any(bq.subject_needs_gate11(r) for r in bq.parse_tsv(bq.QUEUE_TSV) + bq.parse_tsv(bq.HELD_TSV) if r["id"] not in ("bloom-done", "bloom-adopt", "bloom-r", "bloom-free")))
rc, out = cli("bloom-subjects", "--apply")
check("second apply changes nothing and writes no backup", rc == 0 and "no BLOOM row needs a new commit_subject" in out
      and len(glob.glob(os.path.join(home, "queue*.tsv.bak-*"))) == 2 and open(bq.QUEUE_TSV).read() == new_q)

# a queue edited between plan and write is refused, nothing written
reset_queue()
plan = bq.bloom_subject_plan()[0]
open(bq.QUEUE_TSV, "w").write(QUEUE.replace("bloom-a\tBLOOM", "bloom-z\tBLOOM"))
try: bq.rewrite_subjects(plan[0], plan[1]); check("stale plan refused", False)
except SystemExit as e: check("stale plan refused", "nothing written" in str(e))
check("stale plan: file and backups untouched", open(bq.QUEUE_TSV).read() == QUEUE.replace("bloom-a\tBLOOM", "bloom-z\tBLOOM")
      and not glob.glob(os.path.join(home, "queue*.tsv.bak-*")))

print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
