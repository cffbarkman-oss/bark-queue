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

    # cw-gate-infra-retry: an environment error is retried once and never starts a paid fix agent; a real finding still does.
    am = sys.modules["bqlib.agents"]
    E = lambda step, out, kind="exit", again=False, w=wt: am.pre_review_env_error(step, {"kind": kind, "out": out}, w, "main", again)
    W = "/srv/bark-work/wt/x/packages/a/dist/x.js"
    TS = f"error TS5033: Could not write file '{W}': EACCES: permission denied, open '{W}'."
    BROKEN = "secret-scan: could not complete repository or allowlist read"
    for nm, a in (("env", ("secret-scan", "env: \u2018--\u2019: No such file or directory")), ("sudo", ("typecheck", "sudo: a password is required")),
                  ("scan", ("secret-scan", BROKEN)), ("tsc EACCES", ("typecheck", "> x@0.1.0 typecheck\n> tsc -b\n\n" + TS + "\n" + TS)),
                  ("timeout", ("typecheck", "", "timeout")), ("timeout twice", ("typecheck", "", "timeout", True)),
                  ("exec", ("secret-scan", "", "exec")), ("budget", ("typecheck", "", "budget")), ("first test timeout", ("scoped-tests", "", "timeout"))):
        check(f"environment error: {nm}", bool(E(*a)))
    for nm, a in (("a finding", ("secret-scan", "secret-scan: tree \"a.ts\":3 [token]")), ("a finding next to it", ("secret-scan", "secret-scan: tree \"a.ts\":3 [token]\n" + BROKEN)),
                  ("another step says so", ("scoped-tests", BROKEN)), ("type error", ("typecheck", "a.ts(1,2): error TS2322: Type 'a'")),
                  ("type error next to EACCES", ("typecheck", TS + "\na.ts(1,2): error TS2322: Type 'a'")),
                  ("TS5033 with another reason", ("typecheck", "error TS5033: Could not write file 'x': ENOSPC")),
                  ("a test that meets EACCES", ("scoped-tests", "not ok 1\nEACCES: permission denied, open 'x'")),
                  ("env line inside other output", ("scoped-tests", "env: \u2018x\u2019: No such file or directory\nnot ok 1")),
                  ("no output", ("check-protected", "")), ("unknown kind", ("typecheck", "", "")), ("test timeout twice", ("scoped-tests", "", "timeout", True)),
                  ("git cannot tell", ("secret-scan", BROKEN, "exit", False, TMP + "/no-such-tree"))):
        check(f"real failure: {nm}", E(*a) == "")
    scan = os.path.join(wt, "scripts", "secret-scan.mjs")
    open(scan, "w").write("// changed\nprocess.exit(0);\n"); subprocess.run(["git", "commit", "-qam", "scan"], cwd=wt, check=True)
    check("real failure: the branch changes the scan itself", E("secret-scan", BROKEN) == "")

    def drive(id, results, fixes=1):
        """_run_item with the gate's results given in order; returns (gate runs, fix agents, pushes)."""
        n = {"gate": 0, "fix": 0, "push": 0}
        def gate(_it, _wt, _base, raw=None):
            ok, step, kind, out = results[min(n["gate"], len(results) - 1)]; n["gate"] += 1
            raw.clear(); raw.update(kind=kind, out=out); return ok, step, out
        def agent(aid, role, *_a):
            n["fix"] += role == "pre-review-fix"; return True, "ok"
        keep = (bq.prepare_wt, bq.push, bq.build_prompts, bq.run_agent, bq.run_pre_review_gate)
        bq.SETTINGS["local_pre_review_gate"] = {"enabled": True, "max_fix_rounds": fixes, "run_in_dry": True}
        bq.prepare_wt = lambda _it, _b, _r: (wt, "queue/" + id)
        bq.push = lambda *_a, **_k: (n.__setitem__("push", n["push"] + 1) or False)
        bq.build_prompts = lambda *_a, **_k: ("p", "i", "r", "f", "res"); bq.run_agent = agent; bq.run_pre_review_gate = gate
        try: bq._run_item(dict(it, id=id))
        finally: bq.prepare_wt, bq.push, bq.build_prompts, bq.run_agent, bq.run_pre_review_gate = keep
        return n["gate"], n["fix"], n["push"]
    PASS, ENVE = (True, "", "", ""), (False, "typecheck", "timeout", "typecheck timed out after 150s")
    REAL = (False, "check-protected", "exit", "protected region mismatch")
    check("an environment error that goes away: no fix agent, pushed", drive("env-1", [ENVE, PASS]) == (2, 0, 1))
    check("an environment error twice: no fix agent, no push", drive("env-2", [ENVE]) == (2, 0, 0))
    check("... and the item fails with that reason", bq.status("env-2") == "failed" and "could not run (typecheck: the step timed out)" in bq.sget("env-2", "note"))
    check("a real finding starts the fix round at once", drive("real-1", [REAL, PASS]) == (2, 1, 1))
    check("a real finding on the retry starts the fix round", drive("real-2", [ENVE, REAL, PASS]) == (3, 1, 1))
    check("a real finding that stays fails after the fix rounds", drive("real-3", [REAL]) == (2, 1, 0) and "failed (check-protected)" in bq.sget("real-3", "note"))

    # Non-sandbox: tempfile worktrees stay on the runner user (unit tests / local dev).
    recorded = []
    agents_mod = sys.modules["bqlib.agents"]
    real_run = agents_mod.subprocess.run
    def rec_run(cmd, *a, **k):
        recorded.append({"cmd": list(cmd) if isinstance(cmd, (list, tuple)) else cmd, "cwd": k.get("cwd"),
                         "timeout": k.get("timeout"), "env": k.get("env")})
        return real_run(cmd, *a, **k)
    agents_mod.subprocess.run = rec_run
    try:
        ok, step, out = bq.run_pre_review_gate(it, wt, "main")
    finally:
        agents_mod.subprocess.run = real_run
    gate_cmds = [c["cmd"] for c in recorded if c["cmd"] and c["cmd"][0] in ("node", "npm")]
    check("non-sandbox gate still passes", ok is True and step == "" and out == "")
    check("non-sandbox typecheck runs directly as the runner user",
          ["npm", "run", "typecheck"] in gate_cmds and not any(c and c[0] == "sudo" for c in (x["cmd"] for x in recorded)))
    check("non-sandbox steps keep cwd=worktree and a timeout",
          all(c["cwd"] == wt and isinstance(c["timeout"], (int, float)) and c["timeout"] >= 1
              for c in recorded if c["cmd"] and c["cmd"][0] in ("node", "npm")))

    # Sandbox: worktree under AGENT_ROOT must wrap every node/npm step as bark-agent.
    AGROOT = os.path.join(TMP, "srv-bark-work")
    os.makedirs(os.path.join(AGROOT, "wt"), exist_ok=True)
    sand_wt = mk_wt()
    sand_dest = os.path.join(AGROOT, "wt", "bq-prg-sand")
    shutil.move(sand_wt, sand_dest)
    sand_wt = sand_dest
    prev_root = bq.AGENT_ROOT
    bq.AGENT_ROOT = AGROOT
    real_git = bq.git
    def fake_git(gwt, *args, **kw):
        class R:
            returncode = 0
            stdout = "packages/demo/README.md\n" if args[:2] == ("diff", "--name-only") else ""
            stderr = ""
        if args[:2] == ("diff", "--name-only"): return R()
        return real_git(gwt, *args, **kw)
    bq.git = fake_git
    sand_calls = []
    def sand_run(cmd, *a, **k):
        sand_calls.append({"cmd": list(cmd) if isinstance(cmd, (list, tuple)) else cmd, "cwd": k.get("cwd"),
                           "timeout": k.get("timeout"), "env": k.get("env")})
        return subprocess.CompletedProcess(cmd, 0, "", "")
    agents_mod.subprocess.run = sand_run
    try:
        inv_cmd, inv_cwd, inv_env = bq.pre_review_gate_invocation(["npm", "run", "typecheck"], sand_wt, {"PATH": "/usr/bin", "BARK_BASE_REF": "origin/main"})
        check("sandbox invocation wraps typecheck as bark-agent",
              inv_cmd[:6] == ["sudo", "-n", "-u", bq.AGENT_USER, "-H", "--"]
              and inv_cmd[6:9] == ["env", "-C", os.path.realpath(sand_wt)]
              and inv_cmd[-3:] == ["npm", "run", "typecheck"]
              and inv_cwd == "/" and inv_env is None
              and "BARK_BASE_REF=origin/main" in inv_cmd
              and not any(p.startswith("GH_TOKEN=") or p.startswith("GITHUB_TOKEN=") for p in inv_cmd))
        _gate_env = {"PATH": "/usr/bin", "BARK_BASE_REF": "origin/main"}
        _pairs = bq.pre_review_gate_env_pairs(_gate_env)
        _after_pairs = inv_cmd[inv_cmd.index(_pairs[0]) + len(_pairs):]
        check("sandbox invocation has no '--' after pre_review_gate_env_pairs",
              _after_pairs == ["npm", "run", "typecheck"] and "--" not in _after_pairs)
        ok, step, out = bq.run_pre_review_gate(it, sand_wt, "main")
        wrapped = [c["cmd"] for c in sand_calls]
        def is_wrapped(cmd, tail):
            return (cmd[:4] == ["sudo", "-n", "-u", bq.AGENT_USER] and "-H" in cmd and "env" in cmd
                    and "-C" in cmd and cmd[-len(tail):] == tail)
        check("sandboxed gate passes with wrapped commands", ok is True and step == "" and out == "")
        check("sandboxed typecheck runs as bark-agent", any(is_wrapped(c, ["npm", "run", "typecheck"]) for c in wrapped))
        check("sandboxed secret-scan runs as bark-agent",
              any(is_wrapped(c, ["node", "scripts/secret-scan.mjs", "--check"]) for c in wrapped))
        check("sandboxed check-commit-scope runs as bark-agent",
              any(c[:4] == ["sudo", "-n", "-u", bq.AGENT_USER] and "scripts/check-commit-scope.mjs" in c for c in wrapped))
        check("sandboxed check-protected runs as bark-agent",
              any(is_wrapped(c, ["node", "scripts/check-protected.mjs"]) for c in wrapped))
        check("sandboxed scoped-tests run as bark-agent",
              any(c[:4] == ["sudo", "-n", "-u", bq.AGENT_USER] and "--test" in c for c in wrapped))
        check("sandboxed steps keep timeout and drop runner env",
              all(isinstance(c["timeout"], (int, float)) and c["timeout"] >= 1 and c["cwd"] == "/" and c["env"] is None
                  for c in sand_calls))

        def timeout_run(cmd, *a, **k):
            raise subprocess.TimeoutExpired(cmd, k.get("timeout") or 1)
        agents_mod.subprocess.run = timeout_run
        ok, step, out = bq.run_pre_review_gate(it, sand_wt, "main")
        check("sandboxed timeout path fails cleanly", ok is False and step == "secret-scan" and "timed out" in out)

        def fail_run(cmd, *a, **k):
            sand_calls.append({"cmd": list(cmd), "cwd": k.get("cwd"), "timeout": k.get("timeout"), "env": k.get("env")})
            if list(cmd)[-3:] == ["npm", "run", "typecheck"]:
                return subprocess.CompletedProcess(cmd, 2, "", "error TS5033: Could not write file 'docs/oracles/staged/dist/x.js'")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        agents_mod.subprocess.run = fail_run
        ok, step, out = bq.run_pre_review_gate(it, sand_wt, "main")
        check("sandboxed typecheck failure is reported, not skipped",
              ok is False and step == "typecheck" and "TS5033" in out)

        def oserr_run(cmd, *a, **k):
            raise OSError("sudo: a password is required")
        agents_mod.subprocess.run = oserr_run
        ok, step, out = bq.run_pre_review_gate(it, sand_wt, "main")
        check("sandboxed exec error fails closed", ok is False and "exec error" in out)
    finally:
        agents_mod.subprocess.run = real_run
        bq.git = real_git
        bq.AGENT_ROOT = prev_root

    # Direct invocation helper: a path outside AGENT_ROOT is never wrapped.
    direct_cmd, direct_cwd, direct_env = bq.pre_review_gate_invocation(["npm", "run", "typecheck"], wt, {"PATH": "/usr/bin"})
    check("non-sandbox invocation stays direct",
          direct_cmd == ["npm", "run", "typecheck"] and direct_cwd == wt and isinstance(direct_env, dict))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print("FAIL: " + ", ".join(fails) if fails else "all pre-review gate probes passed")
sys.exit(1 if fails else 0)
