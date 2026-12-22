"""Probe tests for prompt path verification in plan_check / plan_add_check (Zero-Waste B3)."""
import os, sys, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="bq-plan-paths-")
for _fn in ("models.json", "settings.json"):
    if os.path.isfile(os.path.join(ROOT, _fn)): shutil.copy(os.path.join(ROOT, _fn), os.path.join(TMP, _fn))
os.environ["BQ_HOME"] = TMP
os.environ["BQ_DRY"] = "1"
sys.path.insert(0, ROOT)
import bqueue as bq

fails = []
def check(name, ok):
    if not ok: fails.append(name); print("FAIL:", name)
    else: print("ok:", name)

def mk_row(id_, areas, pf):
    return {"id": id_, "repo": "BLOOM", "base": "@trunk", "model": "opus", "prompt_file": pf,
            "areas": areas, "depends": "-", "commit_subject": "test", "title": id_, "adopt": "-", "kind": "code"}

BT = chr(96)
FENCE = BT * 3

try:
    pdir = os.path.join(TMP, "prompts"); os.makedirs(pdir, exist_ok=True)
    main_files = {
        "packages/launch/src/config.ts",
        "packages/launch/src/routes.ts",
        "packages/launch/test/already-exists.test.ts",
    }
    bq.REPOS["BLOOM"] = {"dir": TMP, "trunk": "main", "slug": "cffbarkman-oss/BLOOM"}

    p1 = os.path.join(pdir, "ok.md")
    open(p1, "w").write(
        "# ok\n"
        "## 2. Concrete files & symbols\n"
        f"- **Read-only existing source files verified on {BT}origin/main{BT}:**\n"
        f"  - {BT}packages/launch/src/config.ts{BT}\n"
        "- **Files to create (exact disjoint area):**\n"
        f"  - Create {BT}packages/launch/test/new-invariants.synthetic.test.ts{BT}\n"
        "## 4. Exact verification command\n"
        f"{FENCE}bash\n"
        "node --test packages/launch/dist/test/new-invariants.synthetic.test.js && node scripts/secret-scan.mjs --check\n"
        f"{FENCE}\n"
        "## 5. Out-of-scope\n"
        f"- Do **not** touch {BT}docs/test-todos.md{BT} or {BT}packages/launch/src/does-not-exist.ts{BT}.\n"
    )
    r_ok = bq.plan_check([mk_row("ok-1", "packages/launch/test/new-invariants.synthetic.test.ts", "ok.md")],
                         {}, {"BLOOM": []}, prompt_path=lambda _it: p1, repo_files={"BLOOM": main_files})
    check("clean prompt has 0 violations", bq.plan_total(r_ok) == 0 and r_ok["prompt_paths"] == [])

    p2 = os.path.join(pdir, "bad.md")
    open(p2, "w").write(
        "# bad\n"
        "## 2. Concrete files & symbols\n"
        f"- **Read-only existing source files verified on {BT}origin/main{BT}:**\n"
        f"  - {BT}packages/launch/src/missing-file.ts{BT}\n"
        "- **Files to edit:**\n"
        f"  - Edit {BT}packages/launch/src/routes.ts{BT}\n"
        "- **Files to create:**\n"
        f"  - Create {BT}packages/launch/test/already-exists.test.ts{BT}\n"
        f"  - Create {BT}packages/launch/test/uncovered-new.test.ts{BT}\n"
    )
    r_bad = bq.plan_check([mk_row("bad-1", "packages/launch/test/already-exists.test.ts", "bad.md")],
                          {}, {"BLOOM": []}, prompt_path=lambda _it: p2, repo_files={"BLOOM": main_files})
    kinds = {(p, k) for _i, p, k, _w in r_bad["prompt_paths"]}
    check("catches missing readonly file on origin/main", ("packages/launch/src/missing-file.ts", "missing") in kinds)
    check("catches create target that already exists on origin/main", ("packages/launch/test/already-exists.test.ts", "existing_new") in kinds)
    check("catches uncovered edit target", ("packages/launch/src/routes.ts", "uncovered") in kinds)
    check("catches uncovered create target", ("packages/launch/test/uncovered-new.test.ts", "uncovered") in kinds)
    check("plan_table and plan_json include prompt_paths",
          "prompt path violations" in bq.plan_table(r_bad) and len(bq.plan_json(r_bad)["prompt_paths"]) == 4)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("FAIL: " + ", ".join(fails) if fails else "all plan prompt path probes passed")
sys.exit(1 if fails else 0)
