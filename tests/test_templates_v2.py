"""Probe tests for queue-48-prompt-templates-v2 (T3 DECISIONS t319): the implement, review and fix templates v2, filled through
build_prompts. Run: python3 -I tests/test_templates_v2.py (no network, scratch BQ_HOME, never the live queue).
 (1) no {placeholder} is left unfilled in the three prompts;
 (2) the strings older tests and the runner pin are still there: the areas lines, the subject, the REVIEW last-line format, DONE lines;
 (3) implement: the AREAS-NEEDED stop with the item id, and the BLOOM secret scan before every commit;
 (4) review: the DECISION widen-areas line and the ## Nits rule;
 (5) no template says "only merger" (no longer true);
 (6) each template file is at most 5,200 bytes;
 (7) a review written to the template's last-line format still parses with parse_review."""
import os, sys, re, json, tempfile, importlib.util, shutil, atexit
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BQ_PY = os.path.join(ROOT, "bqueue.py")
home = tempfile.mkdtemp(prefix="bqtest-tplv2-")
atexit.register(shutil.rmtree, home, True)
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
os.environ.pop("BQ_PUBLISHED_AREAS", None)
CHECK = "python3 -m py_compile bqueue.py && run the tests"
json.dump({"bark-queue": {"slug": "x/bq", "trunk": "main", "path": "/nonexistent", "check": CHECK}},
          open(os.path.join(home, "repos.json"), "w"))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("item text\n")
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
fails = []
def check(name, cond):
    if not cond: fails.append(name)

spec = importlib.util.spec_from_file_location("bq", BQ_PY)
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
check("0 tests never publish the CI areas file", bq.PUBLISHED_AREAS_FILE == "")
RUNNER = {"runner": "claude", "model": "opus", "key": "opus"}
ID, AREAS = "tv2-item", "templates/x.md,tests/test_x.py"
IT = {"id": ID, "repo": "bark-queue", "base": "@trunk", "model": "claude:opus", "prompt_file": "p.md", "areas": AREAS, "depends": "-",
      "commit_subject": "queue(<id>): <summary>", "title": "Templates probe", "adopt": "-", "kind": "code"}
item, impl, rev, fix, _research = bq.build_prompts(IT, "main", "/wt/tv2", "queue/tv2-item", RUNNER)
PROMPTS = {"implement": impl, "review": rev, "fix": fix}
check("0 the item prompt is the prompt file as it is", item == "item text\n")

# (1) every {name} in the three files is one tpl() fills; none is left in the filled prompts
PH = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
for n, p in PROMPTS.items():
    check(f"1 {n}: no unfilled placeholder (left: {sorted(set(PH.findall(p)))})", not PH.findall(p))
for n in ("implement", "review", "fix"):
    raw = open(os.path.join(ROOT, "templates", n + ".md"), encoding="utf-8").read()
    check(f"1 {n}: the raw template does use placeholders", "{id}" in raw and "{areas}" in raw and "{subject}" in raw)
check("1 the filled values arrive", all(x in impl for x in ("`tv2-item`", '"Templates probe"', "`bark-queue`", "model `opus`", "/wt/tv2",
                                                          "`queue/tv2-item`", "`origin/main`", CHECK)))
check("1 review fills the trunk-baseline root", bq.tb_cfg()["root"] + "/bark-queue/<sha>/done" in rev)

# (2) pinned strings
check("2 implement: Touch only these areas", f"Touch only these areas: {AREAS}." in impl)
check("2 fix: touch only these areas", f"touch only these areas: {AREAS};" in fix)
check("2 review: declared areas", f"declared areas ({AREAS})" in rev)
SUBJ = "queue(tv2-item): <summary>"
for n, p in PROMPTS.items(): check(f"2 {n}: carries the subject", f"`{SUBJ}`" in p)
check("2 review: REVIEW last-line format", rev.rstrip("\n").split("\n")[-1].startswith("Guardrails:")
      and f"The last line must be exactly:\nREVIEW {ID} blocking=<n> residual-high=<n> owner-decision=<n> note=<one short sentence>\n" in rev)
check("2 implement: DONE line", f"The last line must be exactly: DONE {ID}\n" in impl)
check("2 implement: the item prompt still follows the template", impl.rstrip("\n").endswith("The task follows."))
check("2 fix: DONE fix line", fix.rstrip("\n").endswith(f"The last line must be exactly: DONE {ID} fix"))

# (3) implement: scope check first, AREAS-NEEDED with the item id, secret scan before each commit
check("3 implement: AREAS-NEEDED with the item id", f"`AREAS-NEEDED {ID} <path> <one-line reason>`, then `DONE {ID}`" in impl)
check("3 implement: secret-scan --check", "node scripts/secret-scan.mjs --check" in impl)
check("3 implement: a stop line the runner reads", bq.areas_needed_note(ID, f"AREAS-NEEDED {ID} bqlib/x.py needs a new hook\nDONE {ID}")
      == "areas needed: bqlib/x.py (needs a new hook)")
check("3 fix: AREAS-NEEDED with the item id", f"`AREAS-NEEDED {ID} <path> <reason>`" in fix)

# (4) review: decisions and nits
check("4 review: DECISION widen-areas", "`DECISION widen-areas <paths>`" in rev)
check("4 review: all four DECISION kinds", all(f"`DECISION {k}" in rev for k in ("widen-areas", "continuation", "waiver", "recreate-branch")))
check("4 review: ## Nits rule", "`## Nits` section" in rev and "never count and never block" in rev)

# (5) no "only merger" in the filled prompts or any template file (research.md too)
for n, p in PROMPTS.items(): check(f"5 {n}: no only merger", "only merger" not in p.lower())
for f in os.listdir(os.path.join(ROOT, "templates")):
    if f.endswith(".md"): check(f"5 templates/{f}: no only merger", "only merger" not in open(os.path.join(ROOT, "templates", f), encoding="utf-8").read().lower())

# (6) size cap on the template files (bytes, UTF-8)
for n in ("implement", "review", "fix"):
    size = os.path.getsize(os.path.join(ROOT, "templates", n + ".md"))
    check(f"6 {n}.md is at most 5200 bytes ({size})", 0 < size <= 5200)

# (7) parse_review on a review that follows the template's last-line format
fmt = rev.split("The last line must be exactly:\n")[1].split("\n")[0]
sample = ("## Findings\nblocking | bqlib/x.py:12 | wrong count | count from 0\n\n## Nits\n- wording\n\n"
          + fmt.replace("blocking=<n>", "blocking=1").replace("residual-high=<n>", "residual-high=2")
               .replace("owner-decision=<n>", "owner-decision=3").replace("<one short sentence>", "one fix round clears it") + "\n")
check("7 a filled last line parses", bq.parse_review(sample) == (1, 2, 3))
check("7 the unfilled format line alone does not parse", bq.parse_review(fmt) is None)
check("7 the last REVIEW line wins over a quoted earlier one", bq.parse_review(f"REVIEW {ID} blocking=9 residual-high=9 owner-decision=9\n" + sample) == (1, 2, 3))
check("7 a reply with no REVIEW line does not parse", bq.parse_review("looks fine\nDONE " + ID) is None)

print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
