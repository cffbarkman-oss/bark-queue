"""Probe tests for the 15-30s $0 local pre-review gate in bqlib/agents.py (Zero-Waste B2)."""
import os, sys, json, tempfile, shutil, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="bq-prereview-")
for _fn in ("models.json", "settings.json"):
    if os.path.isfile(os.path.join(ROOT, _fn)): shutil.copy(os.path.join(ROOT, _fn), os.path.join(TMP, _fn))
os.environ["BQ_HOME"] = TMP
os.environ["BQ_DRY"] = "1"
os.environ["BQ_MD"] = os.path.join(TMP, "QUEUE.md")
sys.path.insert(0, ROOT)
import bqueue as bq
bq.QUEUE_MD = os.path.join(TMP, 'QUEUE.md'); bq.sync_md = lambda: None

fails = []
def check(name, ok):
    if not ok: fails.append(name); print("FAIL:", name)
    else: print("ok:", name)

def mk_wt():
    wt = tempfile.mkdtemp(prefix="wt-", dir=TMP)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=wt, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=wt, check=True)
    os.makedirs(os.path.join(wt, "scripts"), exist_ok=True)
    os.makedirs(os.path.join(wt, "packages", "demo", "dist", "test"), exist_ok=True)
    open(os.path.join(wt, "package.json"), "w").write(json.dumps({"scripts": {"typecheck": "node -e 'process.exit(0)'"}}))
    for s in ("secret-scan.mjs", "check-commit-scope.mjs", "check-protected.mjs"):
        open(os.path.join(wt, "scripts", s), "w").write("process.exit(0);\n")
    open(os.path.join(wt, "packages", "demo", "dist", "test", "ok.test.js"), "w").write(
        "import test from 'node:test'; import assert from 'node:assert/strict'; test('ok', () => assert.equal(1, 1));\n"
    )
    subprocess.run(["git", "add", "."], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=wt, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=wt, check=True)
    open(os.path.join(wt, "packages", "demo", "README.md"), "w").write("hi\n")
    subprocess.run(["git", "add", "."], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "change demo"], cwd=wt, check=True)
    return wt

try:
    wt = mk_wt()
    it = {"id": "prg-1", "repo": "BLOOM", "base": "main", "model": "opus", "prompt_file": "x.md",
          "areas": "packages/demo/", "depends": "-", "commit_subject": "x", "title": "t", "adopt": "-", "kind": "code"}

    steps = [s[0] for s in bq.pre_review_gate_steps(wt, "main")]
    check("all 5 gate steps detected", steps == ["secret-scan", "check-commit-scope", "check-protected", "typecheck", "scoped-tests"])
    ok, step, out = bq.run_pre_review_gate(it, wt, "main")
    check("pass path succeeds", ok is True and step == "" and out == "")

    env_dump = os.path.join(TMP, "env-dump.json")
    open(os.path.join(wt, "scripts", "secret-scan.mjs"), "w").write(
        "import fs from 'node:fs'; fs.writeFileSync(" + json.dumps(env_dump) + ", JSON.stringify(process.env)); process.exit(0);\n"
    )
    os.environ["GIT_CONFIG_COUNT"] = "1"
    os.environ["GIT_CONFIG_KEY_0"] = "core.autocrlf"
    os.environ["GIT_CONFIG_VALUE_0"] = "false"
    try:
        ok_sd, _, _ = bq.run_pre_review_gate(it, wt, "main")
    finally:
        for _k in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"): os.environ.pop(_k, None)
    seen_env = json.load(open(env_dump))
    check("pre-review gate appends scoped safe.directory for worktree",
          ok_sd is True and seen_env.get("GIT_CONFIG_COUNT") == "2"
          and seen_env.get("GIT_CONFIG_KEY_1") == "safe.directory"
          and seen_env.get("GIT_CONFIG_VALUE_1") == os.path.realpath(wt))
    open(os.path.join(wt, "scripts", "secret-scan.mjs"), "w").write("process.exit(0);\n")

    open(os.path.join(wt, "scripts", "check-protected.mjs"), "w").write("console.error('protected region mismatch'); process.exit(1);\n")
    ok, step, out = bq.run_pre_review_gate(it, wt, "main")
    check("fail path catches check-protected", ok is False and step == "check-protected" and "protected region mismatch" in out)

    open(os.path.join(wt, "scripts", "check-protected.mjs"), "w").write("setTimeout(() => {}, 10000);\n")
    bq.SETTINGS["local_pre_review_gate"] = {"enabled": True, "step_timeout_s": 1, "total_timeout_s": 5, "max_fix_rounds": 1}
    ok, step, out = bq.run_pre_review_gate(it, wt, "main")
    check("timeout path fails cleanly", ok is False and step == "check-protected" and "timed out" in out)

    bq.SETTINGS["local_pre_review_gate"] = {"enabled": True, "step_timeout_s": 10, "total_timeout_s": 20, "max_fix_rounds": 0, "run_in_dry": True}
    open(os.path.join(wt, "scripts", "check-protected.mjs"), "w").write("console.error('boom'); process.exit(1);\n")
    subprocess.run(["git", "add", "."], cwd=wt, check=True); subprocess.run(["git", "commit", "-q", "-m", "break gate"], cwd=wt, check=True)
    pushed = []
    real_prep, real_push, real_bp, real_ra = bq.prepare_wt, bq.push, bq.build_prompts, bq.run_agent
    bq.REPOS["BLOOM"] = {"dir": wt, "trunk": "main", "slug": "cffbarkman-oss/BLOOM"}
    bq.prepare_wt = lambda _it, _b, _r: (wt, "queue/prg-1")
    bq.push = lambda *_a, **_kw: (pushed.append(1) or False)
    bq.build_prompts = lambda *_a, **_kw: ("p", "i", "r", "f", "res")
    bq.run_agent = lambda *_a, **_kw: (True, "done")
    try:
        bq._run_item(it)
    finally:
        bq.prepare_wt, bq.push, bq.build_prompts, bq.run_agent = real_prep, real_push, real_bp, real_ra
    check("failed local gate blocks push & LLM review", len(pushed) == 0 and bq.status("prg-1") == "failed" and "check-protected" in (bq.sget("prg-1", "note") or ""))

    it2 = dict(it, id="prg-2")
    bq.SETTINGS["local_pre_review_gate"] = {"enabled": True, "step_timeout_s": 10, "total_timeout_s": 20, "max_fix_rounds": 1, "run_in_dry": True}
    pushed.clear(); fix_calls = []
    def fake_agent(aid, role, runner, cwd, prompt, tag, resume):
        if role == "pre-review-fix":
            fix_calls.append(tag)
            open(os.path.join(cwd, "scripts", "check-protected.mjs"), "w").write("process.exit(0);\n")
            subprocess.run(["git", "add", "."], cwd=cwd, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "fix gate"], cwd=cwd, check=True)
        return True, "ok"
    bq.prepare_wt = lambda _it, _b, _r: (wt, "queue/prg-2")
    bq.push = lambda *_a, **_kw: (pushed.append(1) or False)
    bq.build_prompts = lambda *_a, **_kw: ("p", "i", "r", "f", "res")
    bq.run_agent = fake_agent
    try:
        bq._run_item(it2)
    finally:
        bq.prepare_wt, bq.push, bq.build_prompts, bq.run_agent = real_prep, real_push, real_bp, real_ra
    check("local pre-review-fix repairs gate and proceeds to push", fix_calls == ["prereview-fix1"] and len(pushed) == 1)
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("FAIL: " + ", ".join(fails) if fails else "all pre-review gate probes passed")
sys.exit(1 if fails else 0)
