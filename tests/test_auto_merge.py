"""PR-BQ-C: opt-in fail-closed auto-merge. Run: python3 -I tests/test_auto_merge.py

Offline: scratch BQ_HOME, fake gh, real git for the merge-main rebind probes. Covers every allow/deny rule named in the
PR-BQ-C requirements: money-path, protected-region, needs-owner-decision, DeepSeek experiment, MAIN-RED, pending/failing CI,
stale-base, head-SHA race pin, merge-main reviewed-sha preservation vs a non-trivial commit, opt-in default false, per-poll cap."""
import os, sys, json, tempfile, shutil, subprocess, importlib.util, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqam-")
scratch = tempfile.mkdtemp(prefix="bqam-git-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"auto_merge": {"enabled": False, "max_per_poll": 1, "max_per_day": 8, "cooldown_sec": 0}},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": os.path.join(home, "bloom"), "slug": "o/BLOOM", "trunk": "main", "check": "true"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"),
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                  GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
for k in ("BQ_DRY", "BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)

HEAD = "a" * 40
OK_INFO = {"state": "OPEN", "isDraft": False, "labels": [{"name": "ready-to-merge"}], "headRefOid": HEAD,
           "headRefName": "queue/ok", "title": "ok pr", "mergeable": True, "mergeStateStatus": "CLEAN",
           "url": "https://github.com/o/BLOOM/pull/7", "number": 7, "changedFiles": 1}
OK_CTX = {"info": OK_INFO, "main_ok": True, "checks_ok": True, "stale_ok": True,
          "files": ["docs/readme-note.md"], "protected": []}

def decide(**kw):
    ctx = dict(OK_CTX); info = dict(OK_INFO); info.update(kw.pop("info", {})); ctx["info"] = info; ctx.update(kw)
    return bq.am_decide(ctx)

# ---- opt-in default false ----
check("opt-in: repo settings.json has auto_merge.enabled false",
      json.load(open(os.path.join(ROOT, "settings.json"))).get("auto_merge", {}).get("enabled") is False)
check("opt-in: omitted enabled is off", bq.am_cfg()["enabled"] is False)
bq.SETTINGS["auto_merge"] = {"enabled": "true"}
check("opt-in: enabled 'true' (string) stays off", bq.am_cfg()["enabled"] is False)
bq.SETTINGS["auto_merge"] = {"enabled": 1}
check("opt-in: enabled 1 stays off", bq.am_cfg()["enabled"] is False)
bq.SETTINGS["auto_merge"] = {"enabled": False}
CALLS = []
class R:
    def __init__(s, rc=0, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
def fake_sh(cmd, timeout=None, **k):
    CALLS.append(list(cmd)); return R(1, "", "no gh in this probe")
bq.sh = fake_sh; bq._IS_RUNNER[0] = True
check("opt-in: tick with enabled false merges nothing and calls no gh", bq.am_tick() == [] and CALLS == [])
bq.SETTINGS.pop("auto_merge", None)
check("opt-in: missing auto_merge key is off", bq.am_cfg()["enabled"] is False and bq.am_tick() == [] and CALLS == [])

# ---- allow ----
d = decide()
check("allow: a fully clean context is ELIGIBLE", d["ok"] and d["verdict"] == "ELIGIBLE" and d["head"] == HEAD)

# ---- deny rules ----
check("deny: closed PR", decide(info={"state": "MERGED"})["reason"] == "NOT_OPEN")
check("deny: draft", decide(info={"isDraft": True})["reason"] == "DRAFT")
check("deny: draft unknown", decide(info={"isDraft": None})["reason"] == "DRAFT")
check("deny: mergeable false", decide(stale_ok=False, stale_reason="NOT_MERGEABLE")["reason"] == "NOT_MERGEABLE")
check("deny: no ready-to-merge", decide(info={"labels": [{"name": "in-progress"}]})["reason"] == "NO_READY_LABEL")
check("deny: needs-owner-decision", decide(info={"labels": [{"name": "ready-to-merge"}, {"name": "needs-owner-decision"}]})["reason"] == "BLOCKING_LABEL")
for lab in ("do-not-merge", "experiment", "exp-deepseek-1214", "hold", "protected", "money-path"):
    check(f"deny: blocking label {lab}", decide(info={"labels": [{"name": "ready-to-merge"}, {"name": lab}]})["reason"] == "BLOCKING_LABEL")
check("deny: DeepSeek experiment branch", decide(info={"headRefName": "exp/deepseek-1214/foo"})["reason"] == "EXP_BRANCH")
check("deny: DeepSeek experiment title", decide(info={"title": "[EXP DeepSeek-1214] try this"})["reason"] == "EXP_TITLE")
check("deny: MAIN-RED", decide(main_ok=False, main_reason="MAIN_RED")["reason"] == "MAIN_RED")
check("deny: main unknown", decide(main_ok=False, main_reason="MAIN_UNKNOWN")["reason"] == "MAIN_UNKNOWN")
check("deny: CI pending", decide(checks_ok=False, checks_reason="CI_PENDING")["reason"] == "CI_PENDING")
check("deny: CI failed", decide(checks_ok=False, checks_reason="CI_FAILED")["reason"] == "CI_FAILED")
check("deny: CI unknown", decide(checks_ok=False, checks_reason="CI_UNKNOWN")["reason"] == "CI_UNKNOWN")
check("deny: stale-base", decide(stale_ok=False, stale_reason="STALE_BASE")["reason"] == "STALE_BASE")
check("deny: files unknown", decide(files=None)["reason"] == "FILES_UNKNOWN")
check("deny: protected manifest unreadable", decide(protected=None)["reason"] == "PROTECTED_PATH")
check("deny: money-path packages/execution", decide(files=["packages/execution/src/order.ts"])["reason"] == "MONEY_PATH")
check("deny: money-path fees", decide(files=["packages/billing/src/fee.ts"])["reason"] == "MONEY_PATH")
check("deny: money-path referral", decide(files=["apps/web/src/referral.ts"])["reason"] == "MONEY_PATH")
check("deny: money-path custody", decide(files=["packages/vault/custody.ts"])["reason"] == "MONEY_PATH")
check("deny: money-path signing", decide(files=["packages/keys/signing.ts"])["reason"] == "MONEY_PATH")
check("deny: protected .github", decide(files=[".github/workflows/ci.yml"])["reason"] == "PROTECTED_PATH")
check("deny: protected programs/", decide(files=["programs/bark/src/lib.rs"])["reason"] == "PROTECTED_PATH")
check("deny: protected-changes register", decide(files=["docs/audit/protected-changes.md"])["reason"] == "PROTECTED_PATH")
check("deny: protected-changes fragment", decide(files=["docs/audit/protected-changes.d/x.md"])["reason"] == "PROTECTED_PATH")
check("deny: register needle", decide(files=["packages/foo/secret-region.ts"], protected=["packages/foo/secret-region.ts"])["reason"] == "PROTECTED_PATH")
check("deny: labels unreadable", decide(info={"labels": "nope"})["reason"] == "API_ERROR")
check("deny: head SHA missing", decide(info={"headRefOid": "abc"})["reason"] == "API_ERROR")
check("path: docs note is allowed", bq.am_path_denied("docs/readme-note.md") == "")
check("path: empty fails closed", bq.am_path_denied("") == "PATH_UNKNOWN")

# ---- merge command: merge only, head SHA pinned ----
cmd = bq.am_merge_cmd("o/BLOOM", 7, HEAD)
check("merge cmd: merge method and match-head-commit", cmd == ["gh", "pr", "merge", "7", "-R", "o/BLOOM", "--merge", "--match-head-commit", HEAD]
      and bq.am_merge_ok(cmd))
check("merge cmd: squash refused", not bq.am_merge_ok(["gh", "pr", "merge", "7", "-R", "o/BLOOM", "--squash", "--match-head-commit", HEAD]))
check("merge cmd: rebase refused", not bq.am_merge_ok(["gh", "pr", "merge", "7", "-R", "o/BLOOM", "--rebase", "--match-head-commit", HEAD]))
check("merge cmd: missing pin refused", not bq.am_merge_ok(["gh", "pr", "merge", "7", "-R", "o/BLOOM", "--merge"]))

# ---- head-SHA race pin ----
def race_sh(cmd, timeout=None, **k):
    CALLS.append(list(cmd))
    if cmd[:3] == ["gh", "pr", "view"]:
        return R(0, json.dumps(dict(OK_INFO, headRefOid="b" * 40)))
    if cmd[:3] == ["gh", "pr", "merge"]:
        return R(0, "merged")
    return R(1, "", "unexpected")
CALLS.clear(); bq.sh = race_sh
ok, reason, detail = bq.am_merge("BLOOM", 7, HEAD)
check("head race: moved head is DENY(HEAD_RACE) and merge is not sent",
      (not ok) and reason == "HEAD_RACE" and not any(c[:3] == ["gh", "pr", "merge"] for c in CALLS))

SAME = {"n": 0}
def pin_sh(cmd, timeout=None, **k):
    CALLS.append(list(cmd))
    if cmd[:3] == ["gh", "pr", "view"]:
        return R(0, json.dumps(OK_INFO))
    if cmd[:3] == ["gh", "pr", "merge"]:
        return R(0, "merged")
    return R(1, "", "unexpected")
CALLS.clear(); bq.sh = pin_sh; bq.DRY = False
ok, reason, detail = bq.am_merge("BLOOM", 7, HEAD)
merge_calls = [c for c in CALLS if c[:3] == ["gh", "pr", "merge"]]
check("head pin: merge sent once with --match-head-commit of the verified SHA",
      ok and reason == "MERGED" and merge_calls == [cmd])

# ---- per-poll cap ----
bq.SETTINGS["auto_merge"] = {"enabled": True, "max_per_poll": 1, "max_per_day": 8, "cooldown_sec": 0, "repos": ["BLOOM"]}
check("cap: first slot open", bq.am_caps_deny(bq.am_cfg(), 0) is None)
check("cap: second merge in the same poll is CAP_POLL", (bq.am_caps_deny(bq.am_cfg(), 1) or {}).get("reason") == "CAP_POLL")
st = bq.am_state(); st["count"] = 8; st["day"] = bq.am_day(); bq.am_write_json(bq.AM_STATE, st)
check("cap: max_per_day", (bq.am_caps_deny(bq.am_cfg(), 0) or {}).get("reason") == "CAP_DAY")
st["count"] = 0; st["last"] = time.time(); bq.am_write_json(bq.AM_STATE, st)
bq.SETTINGS["auto_merge"]["cooldown_sec"] = 300
check("cap: cooldown", (bq.am_caps_deny(bq.am_cfg(), 0) or {}).get("reason") == "COOLDOWN")

# ---- CLI never merges ----
r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), "auto-merge-check", "--help"],
                   capture_output=True, text=True, env=dict(os.environ), timeout=30)
check("cli: auto-merge-check --help", r.returncode == 0 and "auto-merge-check" in r.stdout and "never merges" in r.stdout)

# ---- rebind transient is not a one-shot skip ----
check("rebind: GitHub unreadable is transient", bq.rebind_transient(["x: refused: cannot read https://github.com/o/r/pull/1 from GitHub", "Try again later."]))
check("rebind: a failed merges-only check is not transient",
      not bq.rebind_transient(["x: refused: check merges-only failed: the head is not just main merged into the reviewed commit with the PR diff unchanged"]))

# ---- merge-main preservation vs a non-trivial commit (real git) ----
def g(d, *a, ok=True):
    r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if ok and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
def write(d, files):
    for n, body in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, n)) or d, exist_ok=True)
        open(os.path.join(d, n), "w").write(body)
def commit(d, files, msg):
    write(d, files); g(d, "add", "-A"); g(d, "commit", "-q", "-m", msg); return g(d, "rev-parse", "HEAD")

w = os.path.join(scratch, "w"); origin, seed = os.path.join(w, "origin.git"), os.path.join(w, "seed")
os.makedirs(w); g(w, "init", "-q", "--bare", "-b", "main", origin)
g(w, "init", "-q", "-b", "main", seed); g(seed, "remote", "add", "origin", origin)
commit(seed, {"a.txt": "base\n", "docs/n.md": "n\n"}, "m0"); g(seed, "push", "-q", "origin", "main")
g(seed, "checkout", "-q", "-b", "pr")
Rsha = commit(seed, {"a.txt": "pr\n"}, "pr change"); g(seed, "push", "-q", "origin", "pr")
clone = os.path.join(w, "clone"); g(w, "clone", "-q", origin, clone)
g(seed, "checkout", "-q", "main"); commit(seed, {"main.txt": "m1\n"}, "m1"); g(seed, "push", "-q", "origin", "main")
g(seed, "checkout", "-q", "pr"); g(seed, "fetch", "-q", "origin"); g(seed, "merge", "-q", "--no-ff", "--no-edit", "-m", "merge main", "origin/main")
Hmerge = g(seed, "rev-parse", "HEAD"); g(seed, "push", "-q", "origin", "pr")
g(clone, "fetch", "-q", "origin"); g(clone, "fetch", "-q", "origin", "pr:refs/remotes/origin/pr")
main = g(clone, "rev-parse", "origin/main")
ok, checks = bq.rebind_checks(clone, Rsha, Hmerge, main)
check("merge-main: clean merge of main keeps the reviewed diff", ok and all(c[1] for c in checks))
Hbad = commit(seed, {"extra.txt": "nope\n"}, "ordinary commit after review"); g(seed, "push", "-q", "origin", "pr")
g(clone, "fetch", "-q", "origin", "pr:refs/remotes/origin/pr")
ok2, checks2 = bq.rebind_checks(clone, Rsha, Hbad, main)
check("merge-main: an ordinary commit after review is refused", (not ok2) and checks2[-1][0] == "merges-only")

# CI git identity: another author must be set in the environment, not only with -c (CI sets GIT_AUTHOR_NAME)
env2 = dict(os.environ); env2.update(GIT_AUTHOR_NAME="other", GIT_COMMITTER_NAME="other")
r = subprocess.run(["git", "-C", seed, "-c", "user.name=ignored", "commit", "--allow-empty", "-q", "-m", "id"],
                   capture_output=True, text=True, env=env2)
who = subprocess.run(["git", "-C", seed, "log", "-1", "--format=%an"], capture_output=True, text=True, env=env2).stdout.strip()
check("git identity: environment wins over -c (CI sets GIT_AUTHOR_NAME)", r.returncode == 0 and who == "other")

# STATUS line while off
bq.SETTINGS["auto_merge"] = {"enabled": False}
check("status: off line names the default", "off" in bq.am_status_line() and "auto_merge.enabled" in bq.am_status_line())

shutil.rmtree(home, ignore_errors=True); shutil.rmtree(scratch, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_auto_merge: all probes pass")
