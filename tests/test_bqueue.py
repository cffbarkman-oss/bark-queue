"""Probe tests for the queue runner (rev-bq-02). Run: python3 -I tests/test_bqueue.py (no network, scratch BQ_HOME)."""
import os, sys, tempfile, importlib.util, json, time, datetime
home = tempfile.mkdtemp(prefix="bqtest-")
os.makedirs(os.path.join(home, "state")); os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({"overlap_ignore_running": ["fold-*"]}, open(os.path.join(home, "settings.json"), "w"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
_real_verify_later_gates = bq.verify_later_gates   # the CI probes below stub it; the bq4-003 guard probes need the real one
fails = []
def check(name, cond):
    if not cond: fails.append(name)
# labels (bq1-001): an open owner item always means needs-owner-decision
check("owner after fix rounds", bq.merge_signal_for("done-blocked", "review still blocking after 2 fix rounds (blocking=1 high=0 owner-decision=2); PR left draft") == "needs-owner-decision")
check("owner direct", bq.merge_signal_for("done-blocked", "needs Charlie's decision on 1 item(s)") == "needs-owner-decision")
check("plain blocked", bq.merge_signal_for("done-blocked", "review still blocking after 2 fix rounds (blocking=1 high=0 owner-decision=0)") == "needs-attention")
check("done", bq.merge_signal_for("done", "") == "ready-to-merge")
# limit detection (bq2-002/003)
check("success mentioning quota", not bq.is_limit_error({}, "Review: quota exceeded handling is wrong " + "x" * 500, "", 0))
check("success only limit text", bq.is_limit_error({}, "You've hit your session limit · resets 1am (Europe/Stockholm)", "", 0))
check("failed run about rate limits", not bq.is_limit_error({"is_error": True}, "rate limit backoff test failed: too many requests 429", "", 124))
check("failed structured", bq.is_limit_error({"is_error": True, "api_error_type": "rate_limit_error"}, "", "", 1))
check("failed reached your limit", bq.is_limit_error({"is_error": True}, "You've reached your Fable limit · resets Dec 10, 7am", "", 1))
check("failed out of extra usage", bq.is_limit_error({"is_error": True}, "You're out of extra usage · resets 3pm", "", 1))
check("opencode go limit", bq.is_limit_error({"is_error": True}, '{"type": "provider.go-limit", "message": "OpenCode Go weekly usage limit reached"}', "", 0))
# reset parsing
now = time.time()
for t in ["resets 1am (Europe/Stockholm)", "resets Dec 10, 7am (Europe/Stockholm)", "resets in 1h 15m", "resets at 07:00", "resets tomorrow at 7am", "resets tomorrow at 07:00"]:
    e = bq.parse_reset(t); check("parse " + t, e is not None and now < e < now + 400 * 86400)
check("parse none", bq.parse_reset("no time here") is None)
e1, e2 = bq.parse_reset("resets at 07:00"), bq.parse_reset("resets tomorrow at 07:00")
check("tomorrow is later or equal", e2 >= e1)
# overlap (bq2-001): fold one-way; protected register exclusive; research never blocks
def it(id, areas, kind="code"): return {"id": id, "repo": "r", "areas": areas, "kind": kind, "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk"}
bq.REPOS["r"] = {"trunk": "t", "slug": "x/y", "path": "/nonexistent"}
open(os.path.join(home, "prompts", "p.md") if os.path.isdir(os.path.join(home, "prompts")) else (os.makedirs(os.path.join(home, "prompts")) or os.path.join(home, "prompts", "p.md")), "w").write("x")
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
fold = it("fold-x", "packages/a/,docs/audit/"); prot = it("prot-x", "packages/b/,docs/audit/protected-changes.md"); other = it("other-x", "packages/a/")
r = lambda x, running: bq.item_reason(x, [], running, {"r": []})
check("fold waits for protected register", r(fold, {"prot-x": prot}) is not None)
check("protected waits for fold on register", r(prot, {"fold-x": fold}) is not None)
check("fold does not wait for other", r(fold, {"other-x": other}) is None)
check("other waits for fold", r(other, {"fold-x": fold}) is not None)
check("research never blocks", r(other, {"res-x": it("res-x", "packages/a/", "research")}) is None)
# rev-bq-03 bq3-006: overload is transient, not a usage limit
check("overload not a limit", not bq.is_limit_error({"is_error": True, "api_error_type": "overloaded_error"}, "", "", 1))
check("overload detected", bq.is_overload({"is_error": True, "api_error_type": "overloaded_error"}, "", 1))
check("success is not overload", not bq.is_overload({"api_error_type": "overloaded_error"}, "", 0))
# rev-bq-03 bq3-002 / bq3-001: CI result is three-state; a known red gate hides later gates
import subprocess as _sp
class R:
    def __init__(s, rc, out=""): s.returncode, s.stdout, s.stderr = rc, out, ""
def ci_with(checks_rc, checks, log="", log_rc=0, later=None):
    bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]
    bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/: protected digest changed (expected aa, got bb)"]}
    def fake_sh(cmd, timeout=None, **k):
        return R(checks_rc, json.dumps(checks)) if cmd[:3] == ["gh", "pr", "checks"] else R(log_rc, log)
    bq.sh = fake_sh; bq.verify_later_gates = lambda id, head, at, jobs=None: later
    for f in os.listdir(bq.sdir("ci-x")) if os.path.isdir(bq.sdir("ci-x")) else []: os.remove(os.path.join(bq.sdir("ci-x"), f))
    return bq.ci_unexpected_failures("ci-x", "u", "a" * 40)
link = "https://github.com/o/r/actions/runs/1/job/2"
check("gh error is inconclusive", ci_with(1, []) is None)
check("no checks is inconclusive", ci_with(0, []) is None)
check("pending is inconclusive", ci_with(8, [{"name": "gates", "bucket": "pending"}]) is None)
check("cancelled needs attention", ci_with(8, [{"name": "gates", "bucket": "cancel"}]) == ["gates: cancelled (re-run it)"])
# t265 (queue-30c): a cancelled check replaced by a newer run of the same check on the head is not a failure; a label change drops the cached answer
_lk = lambda run: f"https://github.com/o/r/actions/runs/{run}/job/2"
check("t265 cancelled check with a newer passing run of the same name is superseded", ci_with(0, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1)}, {"name": "gates (22)", "bucket": "pass", "link": _lk(9)}]) == [])
check("t265 cancelled check with a pending twin is inconclusive", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1)}, {"name": "gates (22)", "bucket": "pending", "link": _lk(9)}]) is None)
check("t265 cancelled check with a different name still needs attention", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1)}, {"name": "build (22)", "bucket": "pass", "link": _lk(9)}]) == ["gates (22): cancelled (re-run it)"])
check("t265 a cancelled twin from the same run does not supersede", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1)}, {"name": "gates (22)", "bucket": "pass", "link": _lk(1)}]) == ["gates (22): cancelled (re-run it)"])
check("t265 a cancel with no run id is still a cancel", ci_with(8, [{"name": "gates (22)", "bucket": "cancel"}, {"name": "gates (22)", "bucket": "pass"}]) == ["gates (22): cancelled (re-run it)"])
check("t265 an OLDER pass does not hide a newer cancel (rev-bq-pr17 B1)", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(9)}, {"name": "gates (22)", "bucket": "pass", "link": _lk(1)}]) == ["gates (22): cancelled (re-run it)"])
check("t265 a skipped twin does not hide a cancel", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1)}, {"name": "gates (22)", "bucket": "skipping", "link": _lk(9)}]) == ["gates (22): cancelled (re-run it)"])
check("t265 a twin of another workflow does not hide a cancel", ci_with(8, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1), "workflow": "CI"}, {"name": "gates (22)", "bucket": "pass", "link": _lk(9), "workflow": "Other"}]) == ["gates (22): cancelled (re-run it)"])
check("t265 a newer pass in the same workflow supersedes (with the workflow field)", ci_with(0, [{"name": "gates (22)", "bucket": "cancel", "link": _lk(1), "workflow": "CI"}, {"name": "gates (22)", "bucket": "pass", "link": _lk(9), "workflow": "CI"}]) == [])
_cached = ci_with(0, [{"name": "gates (22)", "bucket": "pass", "link": _lk(9)}])
bq.sh = lambda cmd, timeout=None, **k: R(8, json.dumps([{"name": "gates (22)", "bucket": "fail", "link": ""}]))
check("t265 same labels reuse the cached answer", _cached == [] and bq.ci_unexpected_failures("ci-x", "u", "a" * 40) == [])
check("t265 adding full-ci drops the cached answer", bq.ci_unexpected_failures("ci-x", "u", "a" * 40, {"full-ci"}) == ["gates (22)"])
check("log unreadable is inconclusive", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], log_rc=1) is None)
known_log = ("2026-12-09T10:00:00.0Z failed: protected-regions\n2026-12-09T10:00:00.1Z FAIL protected-regions (1ms)\n"
             "2026-12-09T10:00:00.2Z protected regions check failed: whole:packages/execution/: protected digest changed (expected aa, got bb)\n"
             "2026-12-09T10:00:00.3Z \n2026-12-09T10:00:00.4Z ##[error]Process completed with exit code 1.\n")
check("known gate waits for later-gate run", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], known_log, later=None) is None)
check("known gate + later gates pass", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], known_log, later=[]) == [])
check("known gate + later gate fails", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], known_log, later=["x: urls"]) == ["x: urls"])
# rev-bq-04 bq4-002 (P12): a known gate that prints a line the trunk does not print is blocking
_new_log = known_log.replace("got bb)", "got cc)")
check("P12 new digest line blocks", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], _new_log, later=[]) == ["gates: protected-regions: new red line not on the trunk: whole:packages/execution/: protected digest changed (expected aa, got cc)"])
_two_log = known_log.replace("got bb)\n", "got bb)\n2026-12-09T10:00:00.25Z whole:packages/launch/: protected digest changed (expected dd, got ee)\n")
check("P12 extra line blocks", any("packages/launch/" in x for x in ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], _two_log, later=[]) or []))
check("P12 no readable line fails closed", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], "2026-12-09T10:00:00.0Z failed: protected-regions\n", later=[]) == ["gates: protected-regions: no error lines found in the log to compare with the trunk"])
check("unknown gate fails", ci_with(8, [{"name": "gates", "bucket": "fail", "link": link}], "2026-12-09T10:00:00.0Z failed: urls\n") == ["gates: urls"])
check("all pass", ci_with(0, [{"name": "gates", "bucket": "pass"}, {"name": "x", "bucket": "skipping"}]) == [])
check("twin-passed failure is re-run, not green", ci_with(8, [{"name": "g", "bucket": "fail", "link": "https://github.com/o/r/actions/runs/5/job/1"}, {"name": "g", "bucket": "pass", "link": "https://github.com/o/r/actions/runs/7/job/2"}]) is None)
_nf = [{"name": "g", "bucket": "pass", "link": "https://github.com/o/r/actions/runs/5/job/1"}, {"name": "g", "bucket": "fail", "link": "https://github.com/o/r/actions/runs/7/job/2"}]
check("twin failure first re-run", ci_with(8, _nf, "2026-12-09T10:00:00.0Z failed: urls\n") is None)
_orig_sset = bq.sget; bq.sget = lambda i, k: "x" if k == "ci-rerun-7" else _orig_sset(i, k)
check("twin failure after re-run counts", ci_with(8, _nf, "2026-12-09T10:00:00.0Z failed: urls\n") == ["g: urls"])
bq.sget = _orig_sset
bq.sh = lambda cmd, timeout=None, **k: _sp.run(cmd, capture_output=True, text=True, timeout=timeout)
# rev-bq-03 bq3-004: push repair never reverts other people's commits, never pushes staged files
bq.DRY = False
def g(d, *a, env=None): return _sp.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True, env=env).stdout.strip()
def setup_push(id):
    base = tempfile.mkdtemp(prefix="bqpush-"); remote = os.path.join(base, "remote.git"); wt = os.path.join(base, "wt"); other = os.path.join(base, "other")
    _sp.run(["git", "init", "-q", "--bare", "-b", "b", remote], check=True)
    _sp.run(["git", "clone", "-q", remote, wt], check=True, capture_output=True)
    for d in (wt,): g(d, "config", "user.email", "q@x"); g(d, "config", "user.name", "q"); g(d, "checkout", "-q", "-b", "b")
    open(os.path.join(wt, "f"), "w").write("1\n"); g(wt, "add", "f"); g(wt, "commit", "-q", "-m", "c1")
    check(id + " first push", bq.push({"id": id}, wt, "b"))
    _sp.run(["git", "clone", "-q", "-b", "b", remote, other], check=True, capture_output=True)
    g(other, "config", "user.email", "t3@x"); g(other, "config", "user.name", "t3")
    return wt, other, remote
# (amend) the agent amends its own pushed commit: content kept as a new commit on top, tree identical, staged file not pushed
wt, other, remote = setup_push("push-a")
open(os.path.join(wt, "f"), "w").write("2\n"); g(wt, "commit", "-q", "-a", "--amend", "--no-edit")
final_tree = g(wt, "rev-parse", "HEAD^{tree}")
open(os.path.join(wt, "staged"), "w").write("s\n"); g(wt, "add", "staged")
check("amend repaired", bq.push({"id": "push-a"}, wt, "b"))
check("amend pushed final tree", g(wt, "rev-parse", "origin/b^{tree}") == final_tree)
check("amend kept history", g(wt, "rev-list", "--count", "origin/b") == "2")
# (other) someone else pushed: refuse, nothing rewritten
wt, other, remote = setup_push("push-b")
open(os.path.join(other, "g"), "w").write("t3\n"); g(other, "add", "g"); g(other, "commit", "-q", "-m", "t3 fix"); g(other, "push", "-q", "origin", "b")
t3 = g(other, "rev-parse", "HEAD")
open(os.path.join(wt, "f"), "w").write("2\n"); g(wt, "commit", "-q", "-a", "--amend", "--no-edit")
check("other push refused", not bq.push({"id": "push-b"}, wt, "b"))
check("other push untouched", g(other, "ls-remote", remote, "b").split()[0] == t3)
# (no pushed-sha) an adopted branch whose remote has only commits the agent amended is repaired; one with a foreign commit is refused
wt, other, remote = setup_push("push-c"); os.remove(os.path.join(bq.sdir("push-c"), "pushed-sha"))
open(os.path.join(wt, "f"), "w").write("3\n"); g(wt, "commit", "-q", "-a", "--amend", "--no-edit")
check("adopted amend repaired", bq.push({"id": "push-c"}, wt, "b"))
bq.DRY = True
# rev-bq-03 bq3-003: Merge now follows the label
bq.sset("rd-x", "pr", "https://github.com/o/r/pull/9"); bq.setstatus("rd-x", "done", "")
bq.pr_info = lambda url: {"state": "OPEN", "labels": [{"name": "needs-attention"}], "isDraft": False, "headRefOid": "a" * 40}
check("merge-now needs the label", bq.ready_items([{"id": "rd-x", "kind": "code"}]) == [])
bq.pr_info = lambda url: {"state": "OPEN", "labels": [{"name": "ready-to-merge"}], "isDraft": False, "headRefOid": "a" * 40}
check("merge-now with label", len(bq.ready_items([{"id": "rd-x", "kind": "code"}])) == 1)
# rev-bq-03 bq3-005: P4 money areas
check("p4 money", bq.p4_money_areas("packages/execution/src/,docs/audit/protected-changes.md"))
check("p4 docs only", not bq.p4_money_areas("docs/research/ledger-notes.md,docs/audit/x.md"))
check("p4 runner", not bq.p4_money_areas("bqueue.py,settings.json,templates/"))
check("tests never publish the CI areas file", bq.PUBLISHED_AREAS_FILE == "")
# owner pick B1: agent mode selection and the sandbox command
bq.DRY = False
bq.SETTINGS["agent_user"] = {"enabled": True, "kinds": ["research"], "items": ["spec-*"], "exclude_areas_re": "(^|,)programs/"}
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
check("agent mode research", bq.agent_mode_for({"id": "res-x", "repo": "r", "areas": "docs/", "kind": "research", "model": "opus", "adopt": "-"}))
check("agent mode spec glob", bq.agent_mode_for({"id": "spec-x", "repo": "r", "areas": "docs/", "kind": "code", "model": "opus", "adopt": "-"}))
check("agent mode not for code", not bq.agent_mode_for({"id": "pumpswap-x", "repo": "r", "areas": "packages/", "kind": "code", "model": "opus", "adopt": "-"}))
check("agent mode not adopted", not bq.agent_mode_for({"id": "spec-y", "repo": "r", "areas": "docs/", "kind": "code", "model": "opus", "adopt": "/home/bark/code/wt/x|b"}))
check("agent mode not programs", not bq.agent_mode_for({"id": "spec-z", "repo": "r", "areas": "programs/x/", "kind": "code", "model": "opus", "adopt": "-"}))
bq.resolve_model = lambda m: {"runner": "opencode", "model": "x", "key": "x"}
check("agent mode not opencode", not bq.agent_mode_for({"id": "spec-x", "repo": "r", "areas": "docs/", "kind": "code", "model": "x", "adopt": "-"}))
_run = bq.subprocess.run; bq.subprocess.run = lambda *a, **k: R(0)
sc = bq.sandbox_cmd("spec-x", "/srv/bark-work/wt/bq-spec-x", ["claude", "-p", "hi"])
bq.subprocess.run = _run
check("sandbox runs as bark-agent", "User=bark-agent" in sc and "NoNewPrivileges=yes" in sc and sc[-3:] == ["claude", "-p", "hi"])
check("sandbox has no token values", not any("sk-ant" in x or "github_pat" in x for x in sc))
check("git on agent worktree runs as bark-agent", bq.agent_git_cmd(["-C", "/srv/bark-work/wt/x", "status"])[:5] == ["sudo", "-n", "-u", "bark-agent", "-H"])
# brake audit 9 Dec: the main brake counts only PRs waiting on Charlie
_qpu = bq.queue_pr_urls; bq.queue_pr_urls = lambda items: {"u1", "u2", "u3"}
prs = {"r": [{"url": "u1", "labels": ["ready-to-merge"]}, {"url": "u2", "labels": ["in-progress"]},
             {"url": "u3", "labels": ["needs-owner-decision"]}, {"url": "u4", "labels": ["ready-to-merge"]}]}
check("owner-wait counts only queue PRs labelled ready-to-merge", bq.owner_wait_count([], prs) == 1)
check("needs-owner-decision is counted separately from the merge brake", bq.owner_decision_count([], prs) == 1)
check("owner-wait tolerates unlabelled", bq.owner_wait_count([], {"r": [{"url": "u1"}]}) == 0)
bq.queue_pr_urls = _qpu
# allowance boost (owner 9 Dec ~15:40): timed overlay, xhigh only while active, never for Haiku
import datetime as _dt
_fut = (_dt.datetime.now().astimezone() + _dt.timedelta(hours=1)).isoformat(); _past = (_dt.datetime.now().astimezone() - _dt.timedelta(hours=1)).isoformat()
bq.SETTINGS["boost"] = {"until": _fut, "claude_slots": 9, "effort": "xhigh"}
check("boost active", bq.boost_until() > time.time())
check("boost effort opus", bq.boost_effort("opus") == "xhigh")
check("boost effort never haiku", bq.boost_effort("claude-haiku-5-5") is None)
bq.SETTINGS["boost"]["until"] = _past
check("boost expired", bq.boost_until() == 0 and bq.boost_effort("opus") is None)
bq.SETTINGS["boost"] = {"until": "not a date"}
check("boost bad date inactive", bq.boost_until() == 0)
bq.SETTINGS.pop("boost", None)
# per-lane CPU affinity
bq.SETTINGS["agent_cpus"] = 8
_c = bq.agent_cpus("some-item")
check("agent cpus list", _c is None if (os.cpu_count() or 1) <= 8 else (len(_c.split(",")) == 8 and len(set(_c.split(","))) == 8))
bq.SETTINGS["agent_cpus"] = 0
check("agent cpus off", bq.agent_cpus("some-item") is None)
# tmp sweep (D6): only finished items, only after 24 h idle
_d = "/tmp/bq-zz-sweep-probe/"; os.makedirs(_d, exist_ok=True); open(_d + "f", "w").write("x")
_old = time.time() - 2 * 86400; os.utime(_d + "f", (_old, _old)); os.utime(_d, (_old, _old))
_st = bq.status; bq.status = lambda i: "done" if i == "zz-sweep-probe" else None
check("sweep skips unknown item", bq.sweep_tmp([], now=time.time()) == [] and os.path.isdir(_d))
bq._swept[0] = 0
check("sweep removes finished idle item", bq.sweep_tmp([{"id": "zz-sweep-probe"}], now=time.time()) == [_d] and not os.path.exists(_d))
bq.status = _st
bq.DRY = True
# rev-bq-04 bq4-004: P4 hold covers the Fable-routed money items the old regex missed; gates, runner and docs stay out
for a in ["packages/txbuilder/src/signer.ts", "packages/venues/src/jupiter-swap-v2.ts", "packages/solana/src/ws.ts", "scripts/verify-chain.mjs",
          "packages/harness/scenarios/interruption-recovery.synthetic.json", "scripts/frontier/devnet-e2e-rehearsal.mjs", "packages/frontier-solana/test/"]:
    check("P4 covers " + a, bq.p4_money_areas(a))
for a in ["scripts/check-protected.mjs", "bqueue.py,tests/,HOWTO.md", "docs/venues/evm-authority-watch.md", "scripts/licence-check.mjs"]:
    check("P4 leaves out " + a, not bq.p4_money_areas(a))
# rev-bq-05 / bq4-003: later gates run like CI (PR base, event file, Node 22 then 24) and failures name the leg
_cmd = bq.later_gates_cmd("urls", "b" * 40, "/opt/n24/bin")
check("later gates pass the PR base", "BARK_COMMIT_SCOPE_BASE=" + "b" * 40 in _cmd and "GITHUB_EVENT_PATH" in _cmd and '"sha":"%s"' in _cmd)
check("later gates run node 24 after node 22", _cmd.index("node 22 ===") < _cmd.index("node 24 ===") and "PATH=/opt/n24/bin:$PATH node scripts/check-all.mjs" in _cmd)
check("later gates leg named", bq.later_gates_failures("=== later gates on node 22 ===\nok x\n=== later gates on node 24 ===\nfailed: urls\n", 1, "urls") == "local check-all --from urls (node 24): urls")
check("later gates setup failure", bq.later_gates_failures("npm ERR!\n", 1, "urls") == "local check-all --from urls (setup): setup or run failed rc=1")
check("later gates pass", bq.later_gates_failures("whatever", 0, "urls") == "")
# rev-bq-04 bq4-007: only a dated owner decision counts
_sg = bq.sget
for v, want in [("owner 2026-12-09 A5 (morning picks): merge", True), ("ok", False), ("", False), ("T3 cleared it", False)]:
    bq.sget = lambda i, k, v=v: v if k == "owner-approved" else None
    check(f"owner_ok {v!r}", bq.owner_ok("x") is want)
bq.sget = _sg
# rev-bq-04 bq1-002 (c): the green label needs the head the last clean review saw, before CI is even read
bq.DRY = False
_calls = []
_saved = (bq.pr_info, bq.status, bq.sh, bq.ci_unexpected_failures, bq.parse_tsv, bq.pr_comment)
bq.parse_tsv = lambda f: [it("rs-x", "packages/a/")]
bq.status = lambda i: "done"
bq.sh = lambda cmd, timeout=None, **k: (_calls.append(cmd), R(0))[1]
bq.pr_comment = lambda *a, **k: None
bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
def _label(head, reviewed=None, pushed=None, ready=None):
    for f in os.listdir(bq.sdir("rs-x")) if os.path.isdir(bq.sdir("rs-x")) else []: os.remove(os.path.join(bq.sdir("rs-x"), f))
    bq.sset("rs-x", "pr", "https://github.com/o/r/pull/9")
    for k, v in (("reviewed-sha", reviewed), ("pushed-sha", pushed), ("ready-sha", ready)):
        if v: bq.sset("rs-x", k, v)
    bq.pr_info = lambda url: {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": head}
    _calls.clear(); bq.sync_merge_label("rs-x")
    adds = [c[c.index("--add-label") + 1] for c in _calls if "--add-label" in c]
    return adds[-1] if adds else None
check("reviewed head goes green", _label("a" * 40, reviewed="a" * 40) == "ready-to-merge")
check("unreviewed head needs attention", _label("b" * 40, reviewed="a" * 40) == "needs-attention")
check("dirty review needs attention", _label("a" * 40, reviewed="dirty:" + "a" * 40) == "needs-attention")
check("pushed-sha fallback catches a foreign push", _label("b" * 40, pushed="a" * 40) == "needs-attention")
check("pushed-sha fallback not used once bound", _label("a" * 40, pushed="c" * 40, ready="a" * 40) == "ready-to-merge")
bq.pr_info, bq.status, bq.sh, bq.ci_unexpected_failures, bq.parse_tsv, bq.pr_comment = _saved
bq.DRY = True
# owner 9 Dec M10: every money PR gets one Fable review, whatever its routing; M11: priority mode keeps Fable for money work
_rm, _pcf = bq.resolve_model, bq.pr_changed_files
_M = {"fable": {"runner": "claude", "model": "fable", "review": "fable"}, "opus": {"runner": "claude", "model": "opus", "review": "opus"},
      "haiku": {"runner": "claude", "model": "claude-haiku-5-5", "review": "haiku", "pool": "haiku"}}
bq.resolve_model = lambda m: dict(_M[m], key=m) if m in _M else None
bq.pr_changed_files = lambda id, head=None: ["review-tests/money-ledger/a.test.ts"] if id == "m10-broad" else []
def _revs(id, areas, model="opus"):
    x = it(id, areas); x["model"] = model; x["title"] = "t"
    return [r["model"] for r in bq.reviewers_for(x, bq.resolve_model(model))]
check("zero Fable: opus money item gets no fable review", _revs("m10-a", "packages/quote/src/x.ts") == ["opus"])
check("zero Fable: broad area with money files gets no fable review", _revs("m10-broad", "review-tests/,docs/review/") == ["opus"])
check("M10 non-money item stays opus", _revs("m10-b", "scripts/check-protected.mjs,docs/audit/protected-changes.md") == ["opus"])
check("legacy C6 row gets Opus then Astra", _revs("m10-c", "packages/frontier-ledger/src/", "fable") == ["opus", "gpt-6.3-astra"])
check("zero Fable: haiku money item gets no fable review", "fable" not in _revs("m10-d", "packages/pnl/src/", "haiku"))
_pu = bq.pause_until
bq.pause_until = lambda prov="claude": time.time() + 3600 if prov == "fable" else 0
check("zero Fable: a Fable pause sets no hold", _revs("m10-e", "packages/quote/src/x.ts") == ["opus"] and not bq.sget("m10-e", "needs-fable-review"))
bq.pause_until = _pu
_fp = bq.SETTINGS.get("fable_pace"); _fo = bq.SETTINGS.get("fable_only")
bq.SETTINGS["fable_only"] = ["rev-fable-*"]
_ld = os.path.join(home, "logs"); os.makedirs(_ld, exist_ok=True)
def _ran(id, mode, areas=""):
    bq.SETTINGS["fable_pace"] = {"mode": mode}
    bq.parse_tsv = lambda f: [it(id, areas)]
    bq.run_agent(id, "review", dict(_M["fable"], key="fable"), home, "p", "t-" + id, "r")
    return bq.LAST_EFF[id]["model"], bq.LAST_EFF[id].get("fallback")
_pt = bq.parse_tsv
os.environ["BQ_STUB_SECONDS"] = "0"
check("M11 all mode keeps fable", _ran("m11-a", "all", "scripts/x.mjs") == ("fable", None))
check("M11 priority sends non-money fable work to opus", _ran("m11-b", "priority", "scripts/x.mjs") == ("opus", "fable-pace"))
check("M11 priority keeps fable for money work", _ran("m11-c", "priority", "packages/execution/src/") == ("fable", None))
check("M11 priority keeps fable for P4 re-reviews", _ran("rev-fable-m11", "priority", "scripts/x.mjs") == ("fable", None))
check("M11 paced run sets no P4 hold", not bq.sget("m11-b", "needs-fable-review"))
bq.parse_tsv = _pt; bq.resolve_model, bq.pr_changed_files = _rm, _pcf
if _fp is None: bq.SETTINGS.pop("fable_pace", None)
else: bq.SETTINGS["fable_pace"] = _fp
if _fo is None: bq.SETTINGS.pop("fable_only", None)
else: bq.SETTINGS["fable_only"] = _fo

# ======== queue-22-pr1-mustfix (rev-bq-07 / rev-fable-bq-07 must-fixes on PR #1) ========
import shutil, stat, subprocess, types, glob
_here = os.path.dirname(os.path.abspath(__file__))
_real_sh = lambda cmd, cwd=None, env=None, timeout=300, input=None: _sp.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
class RR:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
_M2 = dict(_M, **{"go": {"runner": "opencode", "model": "opencode-go/kimi-k3.1-pro", "review": "go-review"},
                  "go-review": {"runner": "opencode", "model": "opencode-go/gemini-4-argon"}})
bq.resolve_model = lambda m: dict(_M2[m], key=m) if m in _M2 else None
_S0 = dict(bq.SETTINGS)
def _fable_out(on):
    if on: open(bq.pause_file("fable"), "w").write(f"{time.time() + 3600}\n")
    elif os.path.exists(bq.pause_file("fable")): os.remove(bq.pause_file("fable"))

# --- step 1, bq6-001: the pacer never runs claude in the shared /tmp ---
_ps = importlib.util.spec_from_file_location("pace", os.path.join(_here, "..", "hooks", "pace.py"))
pace = importlib.util.module_from_spec(_ps); _ps.loader.exec_module(pace)
pace.DRY = True; pace.PACE_CWD = os.path.join(home, "state", "pace-cwd")
_pcalls = []
pace.subprocess = types.SimpleNamespace(run=lambda cmd, **k: (_pcalls.append((cmd, k)), RR(0, "Current week (all models): 40% used · resets Dec 15, 7am (Europe/Stockholm)\n"))[1])
os.makedirs(pace.PACE_CWD, mode=0o755); os.chmod(pace.PACE_CWD, 0o755)
_u = pace.read_usage(datetime.datetime.now().astimezone())
_cmd, _kw = _pcalls[-1] if _pcalls else ([], {})
check("bq6-001 pacer passes --setting-sources user", _cmd[:3] == ["claude", "--setting-sources", "user"] and _cmd[-2:] == ["-p", "/usage"])
check("bq6-001 pacer cwd is the private folder, not /tmp", _kw.get("cwd") == pace.PACE_CWD and _kw.get("cwd") != "/tmp")
check("bq6-001 pacer gets its own TMPDIR", (_kw.get("env") or {}).get("TMPDIR") == os.path.join(pace.PACE_CWD, "tmp"))
check("bq6-001 pacer folders are 0700", stat.S_IMODE(os.stat(pace.PACE_CWD).st_mode) == 0o700 and stat.S_IMODE(os.stat(os.path.join(pace.PACE_CWD, "tmp")).st_mode) == 0o700)
check("bq6-001 pacer still reads /usage", _u is not None and _u["week"] == 40)
os.makedirs(os.path.join(pace.PACE_CWD, ".claude")); _pcalls.clear()
check("bq6-001 pacer refuses a folder with project settings", pace.read_usage(datetime.datetime.now().astimezone()) is None and not _pcalls)

# --- step 2, bq4-003 guards in verify_later_gates: (ii) head must contain its base, (i) re-check after the run ---
bq.DRY = False
_vg = tempfile.mkdtemp(prefix="bqvg-")
def gv(*a): return _sp.run(["git", "-C", _vg] + list(a), capture_output=True, text=True, check=True).stdout.strip()
gv("init", "-q", "-b", "main"); gv("config", "user.email", "q@x"); gv("config", "user.name", "q")
open(os.path.join(_vg, "a"), "w").write("a\n"); gv("add", "a"); gv("commit", "-q", "-m", "base"); _base = gv("rev-parse", "HEAD")
gv("checkout", "-q", "-b", "side"); open(os.path.join(_vg, "s"), "w").write("s\n"); gv("add", "s"); gv("commit", "-q", "-m", "side"); _side = gv("rev-parse", "HEAD")
gv("checkout", "-q", "main"); os.makedirs(os.path.join(_vg, "scripts"))
open(os.path.join(_vg, "scripts", "check-all.mjs"), "w").write('const G = [\n  ["protected-regions", ["x"]],\n  ["urls", ["y"]],\n];\n')
gv("add", "scripts"); gv("commit", "-q", "-m", "head"); _head = gv("rev-parse", "HEAD")
_vbase = [_base]
bq.sh = lambda cmd, cwd=None, env=None, timeout=300, input=None: RR(0, _vbase[0] + "\n") if cmd[:3] == ["gh", "pr", "view"] else _real_sh(cmd, cwd, env, timeout, input)
_saved_v = (bq._IS_RUNNER[0], bq.NODE24, bq.later_gates_cmd)
bq._IS_RUNNER[0] = True; bq.NODE24 = "/bin/true"
def _vrun(id, script, base=None):
    _vbase[0] = base or _base
    bq.sset(id, "wt-started", _vg); bq.sset(id, "pr", "https://github.com/o/r/pull/5")
    bq.later_gates_cmd = lambda nxt, b, d: script
    r = _real_verify_later_gates(id, _head, ["protected-regions"])
    th = bq._verify.get(id)
    if th: th.join(60)
    return r, bq.sget(id, f"later-gates-{_head[:12]}")
_r, _k = _vrun("vg-behind", "true", base=_side)
check("bq4-003 (ii) head without its base is refused", _r is not None and any("does not contain its PR base" in x for x in _r) and _k is None)
_r, _k = _vrun("vg-pass", "echo '=== later gates on node 22 ==='; true")
check("bq4-003 control: unchanged tree records the result", _r is None and _k == "")
_r, _k = _vrun("vg-fail", "echo '=== later gates on node 22 ==='; echo 'failed: urls'; exit 1")
check("bq4-003 control: a failure is recorded", _k == "local check-all --from urls (node 22): urls")
_r, _k = _vrun("vg-moved", "git commit -q --allow-empty -m moved; true")
check("bq4-003 (i) HEAD moved during the run: result discarded", _k is None)
gv("reset", "-q", "--hard", _head)
_r, _k = _vrun("vg-dirty", "echo x >> scripts/check-all.mjs; true")
check("bq4-003 (i) tracked file changed during the run: result discarded", _k is None)
gv("checkout", "-q", "--", ".")
_r, _k = _vrun("vg-untracked", "touch stray; true")
check("bq4-003 (i) untracked file appeared during the run: result discarded", _k is None)
if os.path.exists(os.path.join(_vg, "stray")): os.remove(os.path.join(_vg, "stray"))
bq._IS_RUNNER[0], bq.NODE24, bq.later_gates_cmd = _saved_v
for _id in ("vg-behind", "vg-pass", "vg-fail", "vg-moved", "vg-dirty", "vg-untracked"): shutil.rmtree(f"/tmp/bq-{_id}", ignore_errors=True)

# --- step 3, bq7-002 / bq6-003 / rf7-001: changed files fail closed; >300 files via the paginated API; cached per head ---
_gh = {"diff": RR(0, ""), "api": RR(0, ""), "n": 0, "head": ""}
bq.PR_HEAD_WAIT = 0
def _gh_pr_info(url):
    h = _gh["head"]
    if isinstance(h, list): h = h.pop(0) if len(h) > 1 else h[0]   # a list: GitHub's head on each successive read
    return {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": h}
bq.pr_info = _gh_pr_info
def _gh_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:3] == ["gh", "pr", "diff"]:
        _gh["n"] += 1
        if _gh["diff"] == "timeout": raise subprocess.TimeoutExpired(cmd, timeout)
        return _gh["diff"]
    if cmd[:2] == ["gh", "api"]: return _gh["api"]
    if cmd[:3] == ["gh", "pr", "edit"] or cmd[:3] == ["gh", "pr", "ready"]: _calls.append(cmd); return RR(0)
    return _real_sh(cmd, cwd, env, timeout, input)
bq.sh = _gh_sh
def _pcf(diff, api=None, id="pcf-a", head="a" * 40):
    bq._pr_files_cache.clear(); _gh.update(diff=diff, api=api or RR(1, "", "boom"), n=0, head=head)
    bq.sset(id, "pr", "https://github.com/o/r/pull/7"); bq.sset(id, "pushed-sha", head)
    return bq.pr_changed_files(id)
_406 = RR(1, "", "could not find pull request diff: HTTP 406: Sorry, the diff exceeded the maximum number of files (300). (https://api.github.com/repos/o/r/pulls/7)")
_301 = "\n".join([f"docs/n{i}.md" for i in range(300)] + ["packages/orderentry/src/sign.ts"]) + "\n"
check("bq7-002 gh error gives unknown (None)", _pcf(RR(1, "", "HTTP 502: Bad Gateway")) is None)
check("bq6-003 gh timeout gives unknown (None)", _pcf("timeout") is None)
check("bq7-002 301-file PR read from the paginated API", len(_pcf(_406, RR(0, _301)) or []) == 301)
check("bq7-002 301-file PR: API failure gives unknown", _pcf(_406, RR(1, "", "HTTP 500")) is None)
check("bq7-002 API list at its 3,000-file cap gives unknown", _pcf(_406, RR(0, "\n".join(f"f{i}" for i in range(3000)))) is None)
_pcf(_406, RR(0, _301))
check("bq7-002 301-file PR with a money file is money", bq.money_item("pcf-a", "docs/x.md"))
_pcf(RR(1, "", "HTTP 502"))
check("rf7-001 gh failure: money_item fails closed", bq.money_item("pcf-a", "docs/x.md"))
_pcf(RR(0, "docs/a.md\nscripts/x.mjs\n"))
check("bq7-002 definite non-money list is not money", not bq.money_item("pcf-a", "docs/x.md"))
_n0 = _gh["n"]; bq.pr_changed_files("pcf-a"); bq.pr_changed_files("pcf-a")
check("bq7-002 definite answer cached per run and head", _gh["n"] == _n0)
_gh["diff"] = RR(0, "packages/quote/src/x.ts\n"); _gh["head"] = "b" * 40; bq.sset("pcf-a", "pushed-sha", "b" * 40)
check("rf7-003 a new push reads the files again", bq.money_item("pcf-a", "docs/x.md") and _gh["n"] == _n0 + 1)
_gh.update(diff=RR(1, "", "HTTP 502"), n=0); bq._pr_files_cache.clear()
bq.pr_changed_files("pcf-a"); bq.pr_changed_files("pcf-a")
check("bq6-003 unknown is never cached (asked again)", _gh["n"] == 2)
# queue-22 review: the list is cached under a head only when GitHub reports that head before and after the read
_HA, _HB = "a" * 40, "b" * 40
_pcf(RR(0, "scripts/x.mjs\n"), head=_HA)                                    # the old head was read and cached
bq.sset("pcf-a", "pushed-sha", _HB); _gh.update(head=_HA, n=0)                # a push to B; GitHub still shows A with A's files
check("cache race: GitHub still at the old head gives unknown (money)", bq.pr_changed_files("pcf-a") is None and bq.money_item("pcf-a", "docs/x.md"))
check("cache race: nothing cached under the new head", ("https://github.com/o/r/pull/7", _HB) not in bq._pr_files_cache)
_gh.update(head=_HB, diff=RR(0, "scripts/x.mjs\npackages/orderentry/src/sign.ts\n"), n=0)   # GitHub catches up; the push added a money file
check("cache race: the label step at the new head reads again and sees the money file", bq.money_item("pcf-a", "docs/x.md", head=_HB) and _gh["n"] == 1)
_pcf(RR(0, "scripts/x.mjs\n"), head=_HB); _gh.update(head=[_HB, _HA], n=0); bq._pr_files_cache.clear()   # head moves during the read
check("cache race: head moved during the read gives unknown, nothing cached", bq.pr_changed_files("pcf-a") is None and not bq._pr_files_cache)
_gh.update(head=[_HA, _HB], n=0)                                               # GitHub lags one read, then shows the push
check("cache race: a short lag is retried and the list cached", bq.pr_changed_files("pcf-a") == ["scripts/x.mjs"] and ("https://github.com/o/r/pull/7", _HB) in bq._pr_files_cache)
# every caller treats None as money: reviewers_for, M11 pacing, the P4 hold after a fallback review, the label step
def _revs2(id, areas, model="opus", title="t"):
    x = it(id, areas); x["model"] = model; x["title"] = title
    return [r["model"] for r in bq.reviewers_for(x, bq.resolve_model(model))]
_pcf(RR(1, "", "HTTP 502"), id="pcf-rev")
check("rf7-001 gh failure: broad-area opus item counts as money, with no Fable seat", bq.money_item("pcf-rev", "review-tests/,docs/review/") and _revs2("pcf-rev", "review-tests/,docs/review/") == ["opus"])
_fable_out(True); _pcf(RR(1, "", "HTTP 502"), id="pcf-hold")
check("rf7-001 gh failure while Fable is out: no Fable hold", _revs2("pcf-hold", "review-tests/") == ["opus"] and not bq.sget("pcf-hold", "needs-fable-review"))
_fable_out(False)
bq.DRY = True; _pcf_real = bq.pr_changed_files
bq.pr_changed_files = lambda id, head=None: None
check("bq7-002 gh failure in M11 priority mode keeps Fable", _ran("pcf-m11", "priority", "scripts/x.mjs") == ("fable", None))
_fable_out(True)
check("bq7-002 gh failure after a fallback review sets the P4 hold", _ran("pcf-fb", "all", "scripts/x.mjs") == ("opus", "fable") and bool(bq.sget("pcf-fb", "needs-fable-review")))
_fable_out(False)
bq.pr_changed_files = _pcf_real; bq.parse_tsv = _pt; bq.DRY = False

# --- step 4, bq7-001: M10 and second_review for OpenCode-routed items ---
bq.pr_changed_files = lambda id, head=None: ["review-tests/money-ledger/a.test.ts"] if id == "oc-broad" else []
check("bq7-001 OpenCode money item gets Argon and Opus",
      _revs2("oc-money", "packages/execution/src/order-state.ts", "go") == ["opencode-go/gemini-4-argon", "opus"])
check("bq7-001 OpenCode money by PR files only", _revs2("oc-broad", "review-tests/", "go") == ["opencode-go/gemini-4-argon", "opus"])
check("bq7-001 OpenCode non-money item: Argon only", _revs2("oc-plain", "scripts/x.mjs", "go") == ["opencode-go/gemini-4-argon"])
_fable_out(True)
check("bq7-001 OpenCode money item while Fable is out: no hold", _revs2("oc-out", "packages/quote/src/x.ts", "go") == ["opencode-go/gemini-4-argon", "opus"] and not bq.sget("oc-out", "needs-fable-review"))
bq.SETTINGS["opus_for_fable_while_out"] = True
check("R7 stand-in on: still no Fable seat, no hold", "fable" not in _revs2("oc-standin", "packages/quote/src/x.ts", "go") and not bq.sget("oc-standin", "needs-fable-review"))
bq.SETTINGS.pop("opus_for_fable_while_out"); _fable_out(False)
bq.SETTINGS["second_review"] = {"oc-crit-*": "fable"}
check("bq7-001 OpenCode second_review item gets Opus then Astra", _revs2("oc-crit-a", "scripts/x.mjs", "go") == ["opus", "gpt-6.3-astra"])
bq.SETTINGS.pop("second_review")
bq.SETTINGS["review_same_model"] = True
check("R2 review_same_model on: no automatic Fable seat, no hold", _revs2("oc-r2", "packages/quote/src/x.ts", "go") == ["opencode-go/gemini-4-argon", "opus"]
      and _revs2("cl-r2", "packages/quote/src/x.ts") == ["opus"] and not bq.sget("oc-r2", "needs-fable-review"))
bq.SETTINGS.pop("review_same_model")
check("R2 switched back off: the Fable seat stays retired", _revs2("cl-r2b", "packages/quote/src/x.ts") == ["opus"] and not bq.m10_seat_on())

# --- step 5, bq7-003: the shared path list covers the trunk's money, wallet and on-chain packages ---
for a in ["packages/orderentry/src/guards.ts", "packages/bags/src/ix.ts", "packages/embedded/src/x.ts", "packages/venues/src/dexscreener.ts",
          "packages/frontier-migration/src/x.ts", "packages/frontier-e2e/test/x.test.ts", "review-tests/decoders/x.test.ts",
          "config/programs.json", "scripts/program-drift.mjs"]:
    check("bq7-003 P4 covers " + a, bq.p4_money_areas(a))
import re as _re
_KW = _re.compile(r"\b(orders?|wallets?|keys?|fees?|curves?|ledgers?|settlements?)\b", _re.I)
def _p4_pkg_misses(rows):
    return [p for p, d in rows if _KW.search(d) and not bq.p4_money_areas(p + "/src/index.ts")]
_snap = [tuple(l.rstrip("\n").split("\t", 1)) for l in open(os.path.join(_here, "p4_trunk_packages.tsv"), encoding="utf-8") if l.strip() and not l.startswith("#")]
check("bq7-003 snapshot has the trunk packages", len(_snap) > 60)
check("bq7-003 every trunk money package (snapshot) is in P4_RE: " + ",".join(_p4_pkg_misses(_snap)), not _p4_pkg_misses(_snap))
check("bq7-003 the package probe catches a new money package", _p4_pkg_misses([("packages/newthing", "Fee router for partner wallets.")]) == ["packages/newthing"])
def _live_trunk_rows():
    """The bark-recon trunk's packages when a clone is readable (the runner host); None elsewhere (CI uses the snapshot)."""
    try: rj = json.load(open(os.path.join(_here, "..", "repos.json")))["bark-recon"]
    except Exception: return None
    ref = "origin/" + rj["trunk"]
    for path in [os.environ.get("BQ_RECON_REPO"), "/srv/bark-work/repos/bark-recon", rj.get("path")]:
        if not path or not os.path.isdir(path): continue
        ls = _sp.run(["git", "--no-optional-locks", "-C", path, "ls-tree", "--name-only", "-r", ref], capture_output=True, text=True)
        if ls.returncode != 0: continue
        rows = []
        for f in ls.stdout.splitlines():
            if not _re.fullmatch(r"(packages|apps)/[^/]+/package\.json", f): continue
            sh_ = _sp.run(["git", "--no-optional-locks", "-C", path, "show", f"{ref}:{f}"], capture_output=True, text=True)
            try: rows.append((f[:-len("/package.json")], str(json.loads(sh_.stdout).get("description") or "")))
            except Exception: continue
        return rows
    return None
_live = _live_trunk_rows()
if _live is not None:
    check("bq7-003 every trunk money package (live trunk) is in P4_RE: " + ",".join(_p4_pkg_misses(_live)), not _p4_pkg_misses(_live))

# --- step 6, bq7-005 / rf7-003: M10 at label time, by the files at the current head ---
_saved_l = (bq.pr_info, bq.status, bq.ci_unexpected_failures, bq.parse_tsv, bq.pr_comment)
bq.pr_changed_files = _pcf_real
bq.parse_tsv = lambda f: [it("lt-x", "packages/a/"), it("rev-fable-lt-x", "packages/a/")]
bq.status = lambda i: "done"; bq.pr_comment = lambda *a, **k: None; bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
_calls = []
def _lt(head, files, seat=None, other_seat=None, diff=None):
    for i in ("lt-x", "rev-fable-lt-x"):
        for f in os.listdir(bq.sdir(i)): os.remove(os.path.join(bq.sdir(i), f))
    bq.sset("lt-x", "pr", "https://github.com/o/r/pull/11"); bq.sset("lt-x", "reviewed-sha", head)
    if seat: bq.sset("lt-x", "fable-reviewed-sha", seat)
    if other_seat: bq.sset("rev-fable-lt-x", "pr", "https://github.com/o/r/pull/11"); bq.sset("rev-fable-lt-x", "fable-reviewed-sha", other_seat)
    bq._pr_files_cache.clear(); _gh.update(diff=diff or RR(0, "\n".join(files) + "\n"), api=RR(1, "", "x"), n=0)
    bq.pr_info = lambda url: {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": head}
    _calls.clear(); bq.sync_merge_label("lt-x")
    adds = [c[c.index("--add-label") + 1] for c in _calls if "--add-label" in c]
    return adds[-1] if adds else None
H1, H2 = "1" * 40, "2" * 40
check("bq7-005 non-money PR goes green without a Fable seat", _lt(H1, ["scripts/x.mjs"]) == "ready-to-merge")
check("zero Fable: a clean money PR goes green with default settings", _lt(H1, ["packages/quote/src/disclosure.ts"]) == "ready-to-merge")
_m10 = bq.m10_seat_on; bq.m10_seat_on = lambda: True   # the retired label-time hold, kept covered while its code remains
check("bq7-005 money PR without a Fable-seat review stays in-progress", _lt(H1, ["packages/quote/src/disclosure.ts"]) == "in-progress"
      and (bq.sget("lt-x", "note") or "").startswith("P4/M10:"))
check("bq7-005 money PR with a Fable-seat review at this head goes green", _lt(H1, ["packages/quote/src/disclosure.ts"], seat=H1) == "ready-to-merge")
check("bq7-005 a rev-fable row's Fable-seat review on the same PR counts", _lt(H1, ["packages/quote/src/disclosure.ts"], other_seat=H1) == "ready-to-merge")
check("rf7-003 fix push adds money files: old Fable-seat review does not count", _lt(H2, ["scripts/x.mjs", "packages/orderentry/src/sign.ts"], seat=H1) == "in-progress")
check("bq7-005 gh failure at label time holds (fail closed)", _lt(H1, [], diff=RR(1, "", "HTTP 502")) == "in-progress")
check("bq7-005 301-file money PR at label time holds", _lt(H1, [], diff=_406) == "in-progress")
bq.m10_seat_on = _m10
bq.SETTINGS["review_same_model"] = True
check("R2 review_same_model on: label step honours it", _lt(H1, ["packages/quote/src/disclosure.ts"]) == "ready-to-merge")
bq.SETTINGS.pop("review_same_model")
bq.sset("lt-x", "owner-approved", "owner 2026-12-10 Q1 A")
bq.pr_info, bq.status, bq.ci_unexpected_failures, bq.parse_tsv, bq.pr_comment = _saved_l
# the review loop: the reviewer set is recomputed after a fix push, and the Fable-seat review is recorded for the label step
check("bq7-005 seat: real Fable run counts", bq.fable_seat_counts({"model": "fable"}))
check("bq7-005 seat: M11-paced Opus run does not count", not bq.fable_seat_counts({"model": "opus", "fallback": "fable-pace"}))
check("bq7-005 seat: Opus fallback without the R7 stand-in does not count", not bq.fable_seat_counts({"model": "opus", "fallback": "fable"}))
_fable_out(True); bq.SETTINGS["opus_for_fable_while_out"] = True
check("R7 seat: Opus stand-in while Fable is out counts", bq.fable_seat_counts({"model": "opus", "fallback": "fable"}))
bq.SETTINGS.pop("opus_for_fable_while_out"); _fable_out(False)
bq.DRY = True
os.makedirs(os.path.join(home, "templates"), exist_ok=True)
for _t in ("implement.md", "review.md", "fix.md", "research.md"): shutil.copy(os.path.join(_here, "..", "templates", _t), os.path.join(home, "templates", _t))
_fid = "lt-fix-money"
_dwt = bq.P("dry-wt", _fid); os.makedirs(_dwt, exist_ok=True)
for _a in (["init", "-q"], ["config", "user.email", "q@x"], ["config", "user.name", "q"], ["commit", "-q", "--allow-empty", "-m", "c"]):
    _sp.run(["git", "-C", _dwt] + _a, check=True, capture_output=True)
_fitem = {"id": _fid, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "scripts/", "depends": "-",
          "commit_subject": "x", "title": "t", "adopt": "-", "kind": "code"}
bq.parse_tsv = lambda f: [_fitem]
# the fix round adds a money file: the PR's files turn money after the first review
bq.pr_changed_files = lambda id, head=None: ["scripts/x.mjs"] + (["packages/orderentry/src/sign.ts"] if int(bq.sget(id, "dry-reviews") or 0) >= 1 else [])
bq.SETTINGS["fable_pace"] = {"mode": "all"}
bq._run_item(_fitem)
check("rf7-003 round 0 (no money files) had one reviewer", os.path.exists(bq.P("reviews", f"{_fid}.round0.md")) and not os.path.exists(bq.P("reviews", f"{_fid}.round0.r2.md")))
check("zero Fable: re-review after a fix that adds money files adds no Fable seat", os.path.exists(bq.P("reviews", f"{_fid}.round1.md")) and not os.path.exists(bq.P("reviews", f"{_fid}.round1.r2.md")) and bq.status(_fid) == "done")
check("zero Fable: no Fable-seat head is recorded", not bq.sget(_fid, "fable-reviewed-sha"))
_did = "lt-dual"; _dwt2 = bq.P("dry-wt", _did); os.makedirs(_dwt2, exist_ok=True)
for _a in (["init", "-q"], ["config", "user.email", "q@x"], ["config", "user.name", "q"], ["commit", "-q", "--allow-empty", "-m", "c"]):
    _sp.run(["git", "-C", _dwt2] + _a, check=True, capture_output=True)
_ditem = dict(_fitem, id=_did); bq.parse_tsv = lambda f: [_ditem]
bq.SETTINGS["second_review"] = {_did: "astra-xhigh"}
_ra = bq.run_agent; _seen_r = []
def _spy(id, role, runner, *a, **k):
    if role == "review": _seen_r.append((runner["model"], runner.get("effort")))
    return _ra(id, role, runner, *a, **k)
bq.run_agent = _spy
try: bq._run_item(_ditem)
finally: bq.run_agent = _ra; bq.SETTINGS.pop("second_review")
check("second_review item is reviewed by Opus xhigh then Astra xhigh", _seen_r[:2] == [("opus", "xhigh"), ("gpt-6.3-astra", "xhigh")] and bq.status(_did) == "done")
check("the dual review is bound to its head", bool(bq.sget(_did, "dual-reviewed-sha")) and bq.sget(_did, "dual-reviewed-sha") == bq.sget(_did, "reviewed-sha"))
bq.parse_tsv = _pt; bq.pr_changed_files = _pcf_real

# --- step 7, bq7-006: a key deleted from settings.json leaves the running settings on reload ---
_sf = os.path.join(home, "settings.json"); _sorig = open(_sf).read()
json.dump({"fable_pace": {"mode": "priority"}, "x_extra": 1, "claude_slots": 5,
           "boost": {"until": (datetime.datetime.now().astimezone() + datetime.timedelta(hours=1)).isoformat(), "claude_slots": 9}}, open(_sf, "w"))
bq.reload_settings()
check("bq7-006 reload reads the file", bq.fable_pace_mode() == "priority" and bq.SETTINGS.get("x_extra") == 1 and bq.SETTINGS["claude_slots"] == 9)
json.dump({"claude_slots": 5}, open(_sf, "w")); bq.reload_settings()
check("bq7-006 deleted fable_pace is gone", "fable_pace" not in bq.SETTINGS and bq.fable_pace_mode() == "all")
check("bq7-006 deleted boost is gone and its lanes end", "boost" not in bq.SETTINGS and bq.SETTINGS["claude_slots"] == 5 and bq.boost_until() == 0)
check("bq7-006 deleted top-level key is gone", "x_extra" not in bq.SETTINGS)
check("bq7-006 defaults stay", bq.SETTINGS["max_fix_rounds"] == 2 and bq.SETTINGS["poll_seconds"] == 30)
open(_sf, "w").write("{ not json"); bq.reload_settings()
check("bq7-006 unreadable file keeps the last good settings", bq.SETTINGS["claude_slots"] == 5)
open(_sf, "w").write(_sorig)
bq.SETTINGS.clear(); bq.SETTINGS.update(_S0)
shutil.rmtree(_vg, ignore_errors=True)

# ======== queue-23-owner-ok-ci-gate (owner t183u, 10 Dec 2026): an owner approval never turns a red or pending CI head green ========
# Incident 03:06: bark-recon #67 kept ready-to-merge at f116d8eb (T3's trunk merge after the approval; ready-sha moved by hand) while
# gates (22) and (24) failed there on the 30-min job limit, because owner_ok() skipped the CI check. These probes run the real
# sync_merge_label and ci_unexpected_failures against a fake gh that keeps the PR's labels and draft state between syncs.
_saved_q = (bq.pr_info, bq.sh, bq.verify_later_gates, bq.parse_tsv, bq.pr_changed_files, bq.DRY, bq._IS_RUNNER[0], bq.NODE24, bq.later_gates_cmd)
bq.DRY = False
bq.SETTINGS["known_trunk_red_gates"] = []; bq.SETTINGS.pop("known_trunk_red_lines", None)   # as live since #52: only a waiver masks a gate
bq.parse_tsv = lambda f: [it("q23-own", "scripts/"), it("q23-plain", "scripts/")]
bq.pr_changed_files = lambda id, head=None: ["scripts/x.mjs"]   # not money: the M10 label-time hold stays out of these probes
_qg = {"rc": 8, "checks": [], "logs": {}, "head": "", "labels": [], "draft": True, "calls": []}
_ql = {"res": [], "calls": []}   # the later-gates run: its answer, and what it was asked
bq.verify_later_gates = lambda id, head, at, jobs=None: (_ql["calls"].append((list(at), jobs)), _ql["res"])[1]
bq.pr_info = lambda url: {"state": "OPEN", "isDraft": _qg["draft"], "labels": [{"name": l} for l in _qg["labels"]], "headRefOid": _qg["head"]}
def _q_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    _qg["calls"].append(cmd)
    if cmd[:3] == ["gh", "pr", "checks"]: return RR(_qg["rc"], json.dumps(_qg["checks"]))
    if cmd[:2] == ["gh", "api"] and cmd[-1].endswith("/logs"): return RR(0, _qg["logs"].get(cmd[-1].split("/jobs/")[1].split("/")[0], ""))
    if cmd[:3] == ["gh", "pr", "edit"]:
        for a, b in zip(cmd, cmd[1:]):
            if a == "--add-label": _qg["labels"].append(b)
            if a == "--remove-label" and b in _qg["labels"]: _qg["labels"].remove(b)
        return RR(0)
    if cmd[:3] == ["gh", "pr", "ready"]: _qg["draft"] = "--undo" in cmd; return RR(0)
    if cmd[:3] == ["gh", "pr", "comment"]: return RR(0)
    return RR(1, "", "probe: unexpected command " + " ".join(cmd[:3]))
bq.sh = _q_sh
def _job(name, job, bucket="fail", state="FAILURE"):
    return {"name": name, "bucket": bucket, "state": state, "link": f"https://github.com/o/r/actions/runs/48441636155/job/{job}"}
def _flog(*gates):   # a gates job log in which check-all names its red gates
    return ("".join(f"2026-12-10T01:50:0{i}.0Z FAIL {g} (730000ms)\n" for i, g in enumerate(gates))
            + f"2026-12-10T01:51:00.0Z failed: {', '.join(gates)}\n2026-12-10T01:51:00.1Z ##[error]Process completed with exit code 1.\n")
_TLOG = ("2026-12-10T02:13:00.0Z ok   lockfile (1200ms)\n"   # the 30-min job limit: no gate is named
         "2026-12-10T02:43:00.0Z ##[error]The job running on runner netcup-recon-2 has exceeded the maximum execution time of 30 minutes.\n")
def _ci(kind, *gates, state="FAILURE"):
    """CI on the head: pending, green, cancel, timeout (both gates jobs fail, no gate named), gate (both fail naming `gates`)."""
    if kind == "pending": return 8, [_job("gates (22)", 1, "pending", "IN_PROGRESS"), _job("gates (24)", 2, "pending", "QUEUED")], {}
    if kind == "green": return 0, [_job("gates (22)", 1, "pass", "SUCCESS"), _job("gates (24)", 2, "pass", "SUCCESS")], {}
    if kind == "cancel": return 8, [_job("gates (22)", 1, "cancel", "CANCELLED"), _job("gates (24)", 2, "pass", "SUCCESS")], {}
    if kind == "timeout": return 8, [_job("gates (22)", 1, state=state), _job("gates (24)", 2, state=state)], {"1": _TLOG, "2": _TLOG}
    return 8, [_job("gates (22)", 1, state=state), _job("gates (24)", 2, state=state)], {"1": _flog(*gates), "2": _flog(*gates)}
_QA, _QB = "f116d8eb" + "a" * 32, "0c3b2a33" + "b" * 32
OWN = "owner 2026-12-10 (Charlie t173u/t183u): merge as is"
WAIVE = OWN + "\nwaive-gates: perf-budgets"
def _q(id, ci, approved=None, head=None, reviewed=None, ready=None, cleared=False, st=None, fresh=True):
    """One label sync of `id` with CI `ci` on PR head `head`; returns the label the runner chose. fresh: new item state and PR."""
    if fresh:
        for f in os.listdir(bq.sdir(id)): os.remove(os.path.join(bq.sdir(id), f))
        _qg.update(labels=[], draft=True)
        bq.sset(id, "pr", "https://github.com/o/r/pull/67"); bq.sset(id, "status", st or ("done-blocked" if approved else "done"))
        if approved: bq.sset(id, "owner-approved", approved)
        if cleared: bq.sset(id, "cleared", "T3 2026-12-10: the follow-up is queued")
        for k, v in (("reviewed-sha", reviewed), ("ready-sha", ready)):
            if v: bq.sset(id, k, v)
    if head is not None: _qg["head"] = head
    _qg["rc"], _qg["checks"], _qg["logs"] = ci
    _qg["calls"].clear(); _ql["calls"].clear()
    return bq.sync_merge_label(id)
_note = lambda id: bq.sget(id, "note") or ""
_ci_read = lambda: any(c[:3] == ["gh", "pr", "checks"] for c in _qg["calls"])

# 1. the CI check runs on the current head, owner-approved or not
check("q23 owner-approved with pending CI gives in-progress", _q("q23-own", _ci("pending"), OWN, _QA) == "in-progress" and "ready-to-merge" not in _qg["labels"])
check("q23 owner-approved with a failed gates job (gate named, not waived) gives needs-attention, check names in the note",
      _q("q23-own", _ci("gate", "perf-budgets"), OWN, _QA) == "needs-attention"
      and "gates (22): perf-budgets; gates (24): perf-budgets" in _note("q23-own") and "owner-approved" in _note("q23-own"))
check("q23 owner-approved with a job timeout (no gate name) gives needs-attention, check names in the note",
      _q("q23-own", _ci("timeout"), OWN, _QA) == "needs-attention" and _note("q23-own").endswith(": gates (22); gates (24)"))
check("q23 owner-approved with no head from GitHub is not green", _q("q23-own", _ci("green"), OWN, "") == "in-progress" and not _ci_read())
_qg["head"] = _QA
# 2. waive-gates: only the named gates, only on a plain job failure, and the later gates must still pass
check("q23 owner-approved with a waived named gate gives ready-to-merge (later gates verified from it)",
      _q("q23-own", _ci("gate", "perf-budgets"), WAIVE, _QA) == "ready-to-merge" and _ql["calls"] == [(["perf-budgets"], None)])
_ql["res"] = ["local check-all --from openapi (node 22): openapi"]
check("q23 waiver: a later gate that fails still blocks", _q("q23-own", _ci("gate", "perf-budgets"), WAIVE, _QA) == "needs-attention" and "openapi" in _note("q23-own"))
_ql["res"] = None
check("q23 waiver: later gates still running keep in-progress", _q("q23-own", _ci("gate", "perf-budgets"), WAIVE, _QA) == "in-progress")
_ql["res"] = []
check("q23 waiver: a failure outside the waived gates blocks", _q("q23-own", _ci("gate", "perf-budgets", "urls"), WAIVE, _QA) == "needs-attention"
      and "gates (22): urls" in _note("q23-own") and "gates (22): perf-budgets" not in _note("q23-own"))
check("q23 waiver: exact gate names only", _q("q23-own", _ci("gate", "perf-budgets"), OWN + "\nwaive-gates: perf", _QA) == "needs-attention")
check("q23 waiver: a job with no gate name (30-min limit) is never waived", _q("q23-own", _ci("timeout"), WAIVE, _QA) == "needs-attention")
check("q23 waiver: a timed-out job is never waived, even when its log names the gate",
      _q("q23-own", _ci("gate", "perf-budgets", state="TIMED_OUT"), WAIVE, _QA) == "needs-attention")
check("q23 waiver: a cancelled job is never waived", _q("q23-own", _ci("cancel"), WAIVE, _QA) == "needs-attention")
bq.sset("q23-parse", "owner-approved", "owner 2026-12-10 t183u: merge\nwaive-gates: perf-budgets, protected-regions\n  waive-gates:urls,\nnot a waive-gates: x")
check("q23 waive-gates lines are read", bq.owner_waived_gates("q23-parse") == {"perf-budgets", "protected-regions", "urls"})
bq.sset("q23-parse", "owner-approved", "owner 2026-12-10 t183u: merge, waive-gates: perf-budgets")
check("q23 waive-gates must be a line of its own", bq.owner_waived_gates("q23-parse") == set())
bq.sset("q23-parse", "owner-approved", "T3 2026-12-10: Charlie said ok\nwaive-gates: perf-budgets")
check("q23 waive-gates needs a dated owner decision", bq.owner_waived_gates("q23-parse") == set())
_c1 = _q("q23-own", _ci("gate", "perf-budgets"), OWN, _QA)                     # red, and cached for this head
bq.sset("q23-own", "owner-approved", WAIVE)                                     # Charlie then waives perf-budgets
_c2 = _q("q23-own", _ci("gate", "perf-budgets"), fresh=False)
check("q23 waiver given after a red result: CI is read again under it", _c1 == "needs-attention" and _c2 == "ready-to-merge" and _ci_read())
_c1 = _q("q23-own", _ci("gate", "perf-budgets"), WAIVE, _QA)                   # green under the waiver, and cached
bq.sset("q23-own", "owner-approved", OWN)                                       # the waiver is withdrawn
_c2 = _q("q23-own", _ci("gate", "perf-budgets"), fresh=False)
check("q23 waiver withdrawn: the green result cached under it is not reused", _c1 == "ready-to-merge" and _c2 == "needs-attention")
bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/execution/: protected digest changed (expected aa, got bb)"]}
_P12 = ("2026-12-10T01:50:00.0Z FAIL protected-regions (10ms)\n2026-12-10T01:50:00.1Z protected regions check failed: "
        "whole:packages/launch/: protected digest changed (expected dd, got ee)\n2026-12-10T01:50:00.2Z \n2026-12-10T01:51:00.0Z failed: protected-regions\n")
_ci_p12 = (8, [_job("gates (22)", 1), _job("gates (24)", 2)], {"1": _P12, "2": _P12})
check("q23 owner-approved: a known gate with a new red line still blocks (P12)", _q("q23-own", _ci_p12, OWN, _QA) == "needs-attention")
check("q23 owner-approved: a known gate the owner names in waive-gates does not block", _q("q23-own", _ci_p12, OWN + "\nwaive-gates: protected-regions", _QA) == "ready-to-merge")
bq.SETTINGS["known_trunk_red_gates"] = []; bq.SETTINGS.pop("known_trunk_red_lines", None)
# check-all stops at its first red gate: jobs that stopped at different waived gates must not skip each other's later gates
_ord = ["lockfile", "protected-regions", "urls", "perf-budgets", "openapi"]
check("q23 later gates: one stop (as before)", bq.later_gates_from(_ord, ["protected-regions"]) == "urls")
check("q23 later gates: jobs with the same stops start after the last (as before)", bq.later_gates_from(_ord, ["protected-regions", "perf-budgets"]) == "openapi")
check("q23 later gates: jobs that stopped at different gates start after the earliest stop",
      bq.later_gates_from(_ord, ["perf-budgets", "protected-regions"], [["protected-regions"], ["perf-budgets"]]) == "urls")
check("q23 later gates: a keep-going job's last red gate is its stop",
      bq.later_gates_from(_ord, ["perf-budgets", "protected-regions"], [["perf-budgets", "protected-regions"], ["perf-budgets"]]) == "openapi")
check("q23 later gates: nothing after the last gate; an unknown stop is unknown", bq.later_gates_from(_ord, ["openapi"]) == ""
      and bq.later_gates_from(_ord, ["nope"]) is None and bq.later_gates_from(_ord, ["perf-budgets"], [["perf-budgets"], ["nope"]]) is None)
_ci_jobs = (8, [_job("gates (22)", 1), _job("gates (24)", 2)], {"1": _flog("protected-regions"), "2": _flog("perf-budgets")})
_q("q23-own", _ci_jobs, OWN + "\nwaive-gates: protected-regions, perf-budgets", _QA)
check("q23 waived gates on different jobs: each job's stop goes to the later-gates run",
      _ql["calls"] == [(["perf-budgets", "protected-regions"], [["protected-regions"], ["perf-budgets"]])])
_lg = tempfile.mkdtemp(prefix="bqlg-")
def glg(*a): return _sp.run(["git", "-C", _lg] + list(a), capture_output=True, text=True, check=True).stdout.strip()
glg("init", "-q", "-b", "main"); glg("config", "user.email", "q@x"); glg("config", "user.name", "q"); os.makedirs(os.path.join(_lg, "scripts"))
open(os.path.join(_lg, "scripts", "check-all.mjs"), "w").write("const G = [\n" + "".join(f'  ["{g}", ["x"]],\n' for g in _ord) + "];\n")
glg("add", "scripts"); glg("commit", "-q", "-m", "gates"); _lgh = glg("rev-parse", "HEAD")
bq.sset("q23-lg", "wt-started", _lg); bq.sset("q23-lg", "pr", "https://github.com/o/r/pull/67")
bq.sh = lambda cmd, cwd=None, env=None, timeout=300, input=None: RR(0, _lgh + "\n") if cmd[:3] == ["gh", "pr", "view"] else _real_sh(cmd, cwd, env, timeout, input)
bq._IS_RUNNER[0] = True; bq.NODE24 = "/bin/true"; _lnxt = []
bq.later_gates_cmd = lambda nxt, b, d: (_lnxt.append(nxt), "true")[1]
_real_verify_later_gates("q23-lg", _lgh, ["perf-budgets", "protected-regions"], [["protected-regions"], ["perf-budgets"]])
if bq._verify.get("q23-lg"): bq._verify["q23-lg"].join(60)
check("q23 the real later-gates run starts after the earliest job's stop", _lnxt == ["urls"])
bq.sh = _q_sh; bq._IS_RUNNER[0], bq.NODE24, bq.later_gates_cmd = _saved_q[6:9]
shutil.rmtree(_lg, ignore_errors=True); shutil.rmtree("/tmp/bq-q23-lg", ignore_errors=True)
# 3. a new head drops the label at once, owner-approved or not, until CI on the new head is green (the #67 sequence)
_s1 = _q("q23-own", _ci("green"), OWN, _QB)                                     # approved and green at 0c3b2a33: the label is given
_ok1 = _s1 == "ready-to-merge" and bq.sget("q23-own", "ready-sha") == _QB and not _qg["draft"]
_s2 = _q("q23-own", _ci("pending"), head=_QA, fresh=False)                      # T3's trunk merge f116d8eb; CI pending
_ok2 = (_s2 == "needs-attention" and "ready-to-merge" not in _qg["labels"] and _qg["draft"] and not _ci_read()
        and "now f116d8eb" in _note("q23-own"))
bq.sset("q23-own", "ready-sha", _QA)                                            # T3 re-checks the merge and moves ready-sha (as on 10 Dec)
_s3 = _q("q23-own", _ci("pending"), fresh=False)
_ok3 = _s3 == "in-progress" and "ready-to-merge" not in _qg["labels"] and _qg["draft"] and _ci_read()
_s4 = _q("q23-own", _ci("timeout"), fresh=False)                                # gates (22) and (24) hit the 30-min job limit
_ok4 = _s4 == "needs-attention" and "ready-to-merge" not in _qg["labels"] and _qg["draft"] and _note("q23-own").endswith(": gates (22); gates (24)")
bq.sdel("q23-own", "ci-" + _QA[:12])                                            # T3 re-runs the failed jobs and clears the cached result
_s5 = _q("q23-own", _ci("green"), fresh=False)
_ok5 = _s5 == "ready-to-merge" and _qg["labels"] == ["ready-to-merge"] and not _qg["draft"]
check("q23 owner-approved: the label is given at the approved head when CI is green", _ok1)
check("q23 owner-approved, then a new head with pending CI: the label drops at once, before CI is read", _ok2)
check("q23 owner-approved: ready-sha moved to the new head, CI still pending: no label (#67 replay)", _ok3)
check("q23 owner-approved: the new head's gates jobs time out: needs-attention", _ok4)
check("q23 owner-approved: green CI on the new head gives the label back", _ok5)
check("q23 a new head takes the same path with or without an approval",
      _q("q23-own", _ci("pending"), OWN, _QA, ready=_QB) == _q("q23-plain", _ci("pending"), head=_QA, reviewed=_QB, ready=_QB) == "needs-attention")
# review round 0 (both reviewers, high): the approval is bound to the PR head at the first label sync after it, before CI is read. Bound
# only with the label, a push made while CI at the approved head was pending or red went green unreviewed once its own CI passed.
for _k, _cia, _l1 in (("pending", _ci("pending"), "in-progress"), ("red", _ci("gate", "perf-budgets"), "needs-attention"),
                      ("timed-out", _ci("timeout"), "needs-attention")):
    _a1 = _q("q23-own", _cia, OWN, _QA)                                         # approved at f116d8eb; CI there is not green
    _okA = _a1 == _l1 and bq.sget("q23-own", "ready-sha") == _QA and "ready-to-merge" not in _qg["labels"]
    _a2 = _q("q23-own", _ci("green"), head=_QB, fresh=False)                    # then a push 0c3b2a33 whose own CI is green
    _okB = (_a2 == "needs-attention" and "ready-to-merge" not in _qg["labels"] and _qg["draft"] and not _ci_read()
            and "was f116d8eb, now 0c3b2a33" in _note("q23-own"))
    bq.sset("q23-own", "ready-sha", _QB)                                        # T3 re-checks the pushed commits and moves ready-sha
    _a3 = _q("q23-own", _ci("green"), fresh=False)
    check(f"q23 owner-approved with {_k} CI at the approved head: the approval is bound to that head", _okA)
    check(f"q23 owner-approved with {_k} CI at the approved head: a push with green CI needs a fresh look, not the label", _okB)
    check(f"q23 owner-approved with {_k} CI at the approved head: green once T3 moves ready-sha to the push",
          _a3 == "ready-to-merge" and _qg["labels"] == ["ready-to-merge"] and not _qg["draft"])
# 4. non-owner paths behave as before
check("q23 non-owner: pending CI gives in-progress", _q("q23-plain", _ci("pending"), head=_QA, reviewed=_QA) == "in-progress")
check("q23 non-owner: CI not green yet binds no ready-sha (only the label binds it)", bq.sget("q23-plain", "ready-sha") is None)
check("q23 non-owner: a failed named gate gives needs-attention with the same note as before",
      _q("q23-plain", _ci("gate", "perf-budgets"), head=_QA, reviewed=_QA) == "needs-attention"
      and _note("q23-plain") == "review clean but CI fails beyond the known trunk line: gates (22): perf-budgets; gates (24): perf-budgets")
check("q23 non-owner: a job timeout gives needs-attention", _q("q23-plain", _ci("timeout"), head=_QA, reviewed=_QA) == "needs-attention")
check("q23 non-owner: green CI gives ready-to-merge and binds ready-sha",
      _q("q23-plain", _ci("green"), head=_QA, reviewed=_QA) == "ready-to-merge" and bq.sget("q23-plain", "ready-sha") == _QA)
check("q23 non-owner: a head the review did not see is refused before CI is read", _q("q23-plain", _ci("green"), head=_QA, reviewed=_QB) == "needs-attention" and not _ci_read())
check("q23 non-owner: a push after the label needs a fresh look", _q("q23-plain", _ci("green"), head=_QA, reviewed=_QA, ready=_QB) == "needs-attention")
check("q23 non-owner: cleared still needs CI", _q("q23-plain", _ci("pending"), head=_QA, reviewed=_QA, cleared=True, st="done-blocked") == "in-progress")
check("q23 non-owner: an undated waive-gates line waives nothing",
      _q("q23-plain", _ci("gate", "perf-budgets"), "T3 2026-12-10: Charlie said ok\nwaive-gates: perf-budgets", _QA, reviewed=_QA, st="done") == "needs-attention")
(bq.pr_info, bq.sh, bq.verify_later_gates, bq.parse_tsv, bq.pr_changed_files, bq.DRY) = _saved_q[:6]
bq.SETTINGS.clear(); bq.SETTINGS.update(_S0)
# live-reconcile round 0 (both reviewers): fable_rereview_done counts a clean P4 re-review whatever model ran it. With
# review_same_model on, a rev-fable row the owner moved to Opus (9 Dec 23:26 R7) must still lift needs-fable-review.
_lr = (bq.parse_tsv, bq.resolve_model, dict(bq.SETTINGS))
bq.SETTINGS["fable_only"] = ["rev-fable-*"]; bq.SETTINGS["review_same_model"] = True
bq.resolve_model = lambda m: {"runner": "claude", "model": m, "key": m}
_LRU = "https://github.com/o/r/pull/801"
bq.parse_tsv = lambda f: [dict(it("lr-impl", "packages/quote/src/"), model="opus", title="t"), dict(it("rev-fable-lr", "packages/quote/src/"), model="opus", title="t")]
bq.sset("rev-fable-lr", "pr", _LRU); bq.setstatus("rev-fable-lr", "done")
check("live-reconcile: rev-fable row routed to Opus is not fable_only under review_same_model", not bq.fable_only("rev-fable-lr"))
check("live-reconcile: its clean P4 re-review still clears the hold (review_same_model on)", bq.fable_rereview_done("lr-impl", _LRU))
bq.SETTINGS.pop("review_same_model")
check("live-reconcile: and with review_same_model off", bq.fable_rereview_done("lr-impl", _LRU))
bq.setstatus("rev-fable-lr", "reviewing")
check("live-reconcile: an unfinished P4 re-review does not clear it", not bq.fable_rereview_done("lr-impl", _LRU))
bq.parse_tsv, bq.resolve_model = _lr[0], _lr[1]; bq.SETTINGS.clear(); bq.SETTINGS.update(_lr[2])
# --- queue-10: trunk baseline, computed once per trunk SHA and published read-only (no network: local git, local commands) ---
_tbs = (bq.sh, bq.tb_repo_path, bq.tb_worktree, bq.tb_run_step, bq._tb_write, bq.DRY, bq._IS_RUNNER[0], dict(bq.SETTINGS), dict(bq.REPOS))
bq.sh = _real_sh
_tbr = tempfile.mkdtemp(prefix="bqtb-"); _tbroot = os.path.join(_tbr, "baseline")
bq.SETTINGS["trunk_baseline"] = {"root": _tbroot}
_c = bq.tb_cfg()
check("queue-10 defaults: on, BLOOM (t226 single trunk), keep 20, setup is npm ci + build", _c["enabled"] and _c["repos"] == ["BLOOM"] and _c["keep"] == 20
      and _c["setup"] == "npm ci --no-audit --no-fund && npm run build")
check("queue-10 default root is /srv/bark-queue/baseline", bq.TB_ROOT == "/srv/bark-queue/baseline")
for _off in (False, "false", "off", 0):
    bq.SETTINGS["trunk_baseline"] = {"root": _tbroot, "enabled": _off}
    check(f"queue-10 trunk_baseline.enabled={_off!r} switches it off", not bq.tb_cfg()["enabled"])
bq.SETTINGS["trunk_baseline"] = {"root": _tbroot, "enabled": False}; bq._IS_RUNNER[0] = True; bq.DRY = False; bq._tb["last"] = 0
check("queue-10 switched off: the runner loop starts no baseline", bq.trunk_baseline_tick() is False and bq._tb["thread"] is None)
bq.SETTINGS["trunk_baseline"] = {"root": _tbroot}; bq.DRY = True
check("queue-10 dry runs start no baseline", bq.trunk_baseline_tick() is False)
bq.DRY = False
_S1 = "1" * 40
check("queue-10 path layout <root>/<repo>/<sha>", bq.tb_dir("bark-recon", _S1) == os.path.join(_tbroot, "bark-recon", _S1))
for _bad in (("bark-recon", "abc"), ("../x", _S1), ("bark-recon", "A" * 40), ("", _S1), (".git", _S1)):
    try: bq.tb_dir(*_bad); _ok = False
    except ValueError: _ok = True
    check(f"queue-10 tb_dir refuses {_bad!r}", _ok)
# done is written last: when any other file is written `done` is absent, and when `done` is written every other file is there
_order = []
def _rec_write(d, name, text):
    _order.append((name, os.path.exists(os.path.join(d, "done")), sorted(f for f in os.listdir(d) if not f.startswith("."))))
    _tbs[4](d, name, text)
bq._tb_write = _rec_write
os.makedirs(os.path.join(_tbroot, "bark-recon", _S1)); open(os.path.join(_tbroot, "bark-recon", _S1, "stale.txt"), "w").write("old")
_d = bq.tb_publish("bark-recon", _S1, {"protected.txt": "P\n", "check-from-audit-status.txt": "C\n"}, {"setup": 0, "protected": 1, "check-from-audit-status": 0})
bq._tb_write = _tbs[4]
check("queue-10 publish writes the files, exit-codes.json, then done", [n for n, _, _ in _order] == ["protected.txt", "check-from-audit-status.txt", "exit-codes.json", "done"])
check("queue-10 done is absent while the other files are written", not any(had for n, had, _ in _order if n != "done"))
check("queue-10 done is written after every other file is complete",
      _order[-1][2] == ["check-from-audit-status.txt", "exit-codes.json", "protected.txt"])
check("queue-10 an interrupted run's leftover is removed before publishing", not os.path.exists(os.path.join(_d, "stale.txt")))
check("queue-10 published files are read-only for others (0644, folder 0755)", all(stat.S_IMODE(os.stat(os.path.join(_d, f)).st_mode) == 0o644 for f in os.listdir(_d))
      and stat.S_IMODE(os.stat(_d).st_mode) == 0o755 and not any(f.startswith(".") for f in os.listdir(_d)))
check("queue-10 exit-codes.json keeps the exit codes", json.load(open(os.path.join(_d, "exit-codes.json"))) == {"setup": 0, "protected": 1, "check-from-audit-status": 0})
check("queue-10 tb_ready only with done", bq.tb_ready("bark-recon", _S1) and not bq.tb_ready("bark-recon", "2" * 40))
# prune: the newest 20 SHAs stay (by the time of `done`), older ones go; other names are never touched
_pr = os.path.join(_tbroot, "bark-recon"); shutil.rmtree(_pr)
_shas = [f"{i:040x}" for i in range(23)]
for _i, _s in enumerate(_shas):
    os.makedirs(os.path.join(_pr, _s)); open(os.path.join(_pr, _s, "done"), "w").write(_s)
    os.utime(os.path.join(_pr, _s, "done"), (1_000_000 + _i * 10, 1_000_000 + _i * 10))
os.makedirs(os.path.join(_pr, "not-a-sha")); os.makedirs(os.path.join(_pr, "f" * 40))   # no done: its folder time (now) counts, so it is newest
_gone = bq.tb_prune("bark-recon")
check("queue-10 prune keeps the newest 20 SHAs", sorted(s for s in os.listdir(_pr) if bq.TB_SHA_RE.fullmatch(s)) == sorted(_shas[4:] + ["f" * 40]))
check("queue-10 prune removes the oldest ones", sorted(_gone) == sorted(_shas[:4]))
check("queue-10 prune never removes a non-SHA name", os.path.isdir(os.path.join(_pr, "not-a-sha")))
check("queue-10 keep is a setting", bq.tb_prune("bark-recon", keep=5) and len([s for s in os.listdir(_pr) if bq.TB_SHA_RE.fullmatch(s)]) == 5)
shutil.rmtree(_pr)
# end to end with a local origin: a new trunk SHA is computed once, at that SHA, and published; a new commit gets its own baseline
_org = os.path.join(_tbr, "origin"); _agent = os.path.join(_tbr, "agent"); _bwt = os.path.join(_tbr, "wt", "bqbase-tbr")
def gt(d, *a): return _sp.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
os.makedirs(_org); gt(_org, "init", "-q", "-b", "trunk"); gt(_org, "config", "user.email", "q@x"); gt(_org, "config", "user.name", "q")
open(os.path.join(_org, "f"), "w").write("one\n"); gt(_org, "add", "f"); gt(_org, "commit", "-q", "-m", "one"); _t1 = gt(_org, "rev-parse", "HEAD")
_sp.run(["git", "clone", "-q", _org, _agent], check=True, capture_output=True)
bq.REPOS["tbr"] = {"trunk": "trunk", "slug": "x/tbr", "path": _org}
# queue-50: these probes pin queue-10's behaviour, which is mode every-sha since on-demand became the default (on-demand's own
# probes: tests/test_baseline_on_demand.py)
bq.SETTINGS["trunk_baseline"] = {"root": _tbroot, "repos": ["tbr"], "mode": "every-sha"}
bq.tb_repo_path = lambda repo: _agent; bq.tb_worktree = lambda repo: _bwt
_steps = []; _pins = []
_mode = {"setup": 0, "secret": False}
# queue-10b: the shared clone's refs/remotes/origin/main is stale (it points at a commit that is not the trunk SHA) and another lane
# moves it during every step. check-protected.mjs and base-ref.mjs compare against BARK_COMMIT_SCOPE_BASE, then BARK_BASE_REF, then
# origin/main; each step must resolve both to the worktree's own SHA, as the reviewer's fresh fallback clone (origin/main = SHA) does.
_et = gt(_agent, "hash-object", "-t", "tree", "-w", "--stdin")
_stale = [gt(_agent, "commit-tree", _et, "-m", f"stale{_n}") for _n in range(2)]
gt(_agent, "update-ref", "refs/remotes/origin/main", _stale[0])
_ENVQ = {k: v for k, v in os.environ.items() if k not in ("BARK_BASE_REF", "BARK_COMMIT_SCOPE_BASE")}
def _resolved_bases(wt, prefix):
    o = _sp.run(["bash", "-c", prefix + 'printf "%s %s" "${BARK_COMMIT_SCOPE_BASE:-${BARK_BASE_REF:-origin/main}}" "${BARK_BASE_REF:-origin/main}"'],
                cwd=wt, env=_ENVQ, capture_output=True, text=True, check=True).stdout.split()
    return tuple(gt(wt, "rev-parse", x) for x in o)
def _fake_step(repo, wt, cmd, timeout):
    raw = next((r for r in [bq.tb_cfg()["setup"]] + [c for _, _, c in bq.TB_CHECKS] if cmd.endswith(r)), cmd)
    head = gt(wt, "rev-parse", "HEAD")
    cur = gt(_agent, "rev-parse", "refs/remotes/origin/main")   # another lane moves the shared origin/main during the run
    gt(_agent, "update-ref", "refs/remotes/origin/main", _stale[1] if cur == _stale[0] else _stale[0])
    _pins.append((raw, head, _resolved_bases(wt, cmd[:len(cmd) - len(raw)])))
    _steps.append((raw, head))
    if raw == bq.tb_cfg()["setup"]: return _mode["setup"], "installed\n", ""
    if "check-protected" in cmd: return 1, "protected regions check failed: whole:packages/execution/: protected digest changed (expected aa, got bb)\n", "warn\n"
    return 0, ("ok\nAPI_KEY=" + "Zq9" * 8 + "x!\n" if _mode["secret"] else "ok: audit-status\n"), ""
bq.tb_run_step = _fake_step
bq._tb["last"] = 0; bq._tb["tries"].clear()
check("queue-10 the runner loop starts a pass when a poll is due", bq.trunk_baseline_tick())
bq._tb["thread"].join(60)
_d1 = bq.tb_dir("tbr", _t1)
check("queue-10 the trunk SHA seen by the fetch gets its baseline", bq.tb_ready("tbr", _t1))
check("queue-10 setup and both checks ran in a worktree at exactly that SHA", [c for c, _ in _steps] == [bq.TB_SETUP, "node scripts/check-protected.mjs", "node scripts/check-all.mjs --from audit-status"]
      and all(h == _t1 for _, h in _steps))
check("queue-10 protected.txt keeps stdout, stderr and the exit code", all(x in open(os.path.join(_d1, "protected.txt")).read() for x in ("got bb)", "warn", "# exit code: 1")))
_ec = json.load(open(os.path.join(_d1, "exit-codes.json")))
check("queue-10 exit-codes.json: setup 0, protected 1, check-all 0, the SHA", _ec["setup"] == 0 and _ec["protected"] == 1 and _ec["check-from-audit-status"] == 0 and _ec["sha"] == _t1)
check("queue-10b the shared origin/main was stale and moved during every step (the test is not vacuous)",
      len(_pins) == 3 and gt(_agent, "rev-parse", "refs/remotes/origin/main") in _stale and _t1 not in _stale)
check("queue-10b every baseline step (setup and both checks) compares against the trunk SHA, not the stale or moving origin/main",
      [p[0] for p in _pins] == [bq.TB_SETUP, "node scripts/check-protected.mjs", "node scripts/check-all.mjs --from audit-status"]
      and all(p[2] == (_t1, _t1) for p in _pins))
check("queue-10b exit-codes.json and the output headers record the pinned base",
      _ec["base"] == {"BARK_BASE_REF": _t1, "BARK_COMMIT_SCOPE_BASE": _t1}
      and f"# base: BARK_BASE_REF={_t1} BARK_COMMIT_SCOPE_BASE={_t1}" in open(os.path.join(_d1, "protected.txt")).read())
check("queue-10b tb_pinned exports both variables before the command", bq.tb_pinned("true", _S1) == f"export BARK_BASE_REF={_S1} BARK_COMMIT_SCOPE_BASE={_S1}; true")
for _bad in ("abc", "origin/main", "1" * 39 + ";", "$(id)"):
    try: bq.tb_pinned("true", _bad); _ok = False
    except ValueError: _ok = True
    check(f"queue-10b tb_pinned refuses a base that is not a full SHA {_bad!r}", _ok)
check("queue-10 a second tick inside poll_seconds starts nothing", bq.trunk_baseline_tick() is False)
_steps.clear(); bq._tb["last"] = 0; bq.trunk_baseline_tick(); bq._tb["thread"].join(60)
check("queue-10 the same SHA is never computed twice", _steps == [])
open(os.path.join(_org, "f"), "w").write("two\n"); gt(_org, "commit", "-q", "-am", "two"); _t2 = gt(_org, "rev-parse", "HEAD")
bq._tb["last"] = 0; bq.trunk_baseline_tick(); bq._tb["thread"].join(60)
check("queue-10 a new trunk SHA gets its own baseline at the next poll", bq.tb_ready("tbr", _t2) and _steps and all(h == _t2 for _, h in _steps) and bq.tb_ready("tbr", _t1))
check("queue-10b the new SHA's steps are pinned to the new SHA", _pins[-3:] and all(p[1] == _t2 and p[2] == (_t2, _t2) for p in _pins[-3:]))
# review round 1: the baseline fetch writes only refs/bark-baseline/<trunk>, never origin/<trunk> (items' prepare_wt fetches that
# ref in the same clone; two writers raced on its lock and failed the item) and never FETCH_HEAD
check("queue-10 the baseline fetch leaves refs/remotes/origin/<trunk> and FETCH_HEAD alone",
      gt(_agent, "rev-parse", "refs/remotes/origin/trunk") == _t1 and gt(_agent, "rev-parse", "refs/bark-baseline/trunk") == _t2
      and not os.path.exists(os.path.join(_agent, ".git", "FETCH_HEAD")) and bq.tb_ref("main") == "refs/bark-baseline/main")
_race = []
for _n in range(6):   # the item-start fetch and the baseline fetch at the same moment, the trunk moved each round: both succeed
    open(os.path.join(_org, "f"), "w").write(f"race{_n}\n"); gt(_org, "commit", "-q", "-am", f"race{_n}")
    _th = bq.threading.Thread(target=lambda: _race.append(bq.tb_trunk_sha("tbr"))); _th.start()
    _race.append(_sp.run(["git", "-C", _agent, "fetch", "-q", "origin", "trunk"], capture_output=True, text=True).returncode); _th.join(60)
check("queue-10 an item-start fetch running with the baseline fetch never fails (no shared ref lock)",
      len(_race) == 12 and _race.count(0) == 6 and all(isinstance(x, str) and bq.TB_SHA_RE.fullmatch(x) for x in _race if x != 0))
gt(_org, "reset", "-q", "--hard", _t2); gt(_agent, "fetch", "-q", "origin", "+trunk:refs/bark-baseline/trunk")
# a failed setup publishes nothing (reviewers fall back) and is tried at most max_attempts times per SHA
open(os.path.join(_org, "f"), "w").write("three\n"); gt(_org, "commit", "-q", "-am", "three"); _t3 = gt(_org, "rev-parse", "HEAD")
_mode["setup"] = 1; _steps.clear()
for _ in range(3): bq._tb["last"] = 0; bq.trunk_baseline_tick(); bq._tb["thread"].join(60)
check("queue-10 failed setup: no done, no check run", not bq.tb_ready("tbr", _t3) and not os.path.exists(bq.tb_dir("tbr", _t3)) and all(c == bq.TB_SETUP for c, _ in _steps))
check("queue-10 failed setup is retried at most max_attempts (2) times", len(_steps) == 2)
# secret-shaped output: nothing is published for that SHA, and it is not retried
_mode.update(setup=0, secret=True); _steps.clear()
open(os.path.join(_org, "f"), "w").write("four\n"); gt(_org, "commit", "-q", "-am", "four"); _t4 = gt(_org, "rev-parse", "HEAD")
for _ in range(2): bq._tb["last"] = 0; bq.trunk_baseline_tick(); bq._tb["thread"].join(60)
check("queue-10 secret-shaped output is withheld (no folder, no done)", not os.path.exists(bq.tb_dir("tbr", _t4)))
check("queue-10 a withheld SHA is not run again", len(_steps) == 3)
# review round 0: a tree that changed during the run (tracked edit, or a new untracked file that is not ignored) publishes nothing
_mode.update(secret=False)
for _n, _how in ((5, "tracked"), (6, "untracked")):
    open(os.path.join(_org, "f"), "w").write(f"{_n}\n"); gt(_org, "commit", "-q", "-am", str(_n)); _tn = gt(_org, "rev-parse", "HEAD")
    def _tamper(repo, wt, cmd, timeout, _how=_how):
        r = _fake_step(repo, wt, cmd, timeout)
        if "check-all" in cmd: open(os.path.join(wt, "f" if _how == "tracked" else "planted.txt"), "w").write("changed\n")
        return r
    bq.tb_run_step = _tamper; _steps.clear()
    for _ in range(2): bq._tb["last"] = 0; bq.trunk_baseline_tick(); bq._tb["thread"].join(60)
    check(f"queue-10 a {_how} change during the run: nothing published (no folder, no done)", len(_steps) == 6 and not os.path.exists(bq.tb_dir("tbr", _tn)))
bq.tb_run_step = _fake_step
# the baseline worktree lives in the unit's own private tmp (bound as /tmp only into bqv-baseline-<repo>), not in the shared wt/
check("queue-10 baseline worktree is in the unit's private tmp, not the shared wt/",
      _tbs[2]("BLOOM") == bq.agent_tmpdir("baseline-BLOOM") + "/wt" and not _tbs[2]("BLOOM").startswith(bq.AGENT_ROOT + "/wt/"))
check("queue-10 the sandbox sees that worktree as /tmp/wt", bq.tb_sandbox_path("BLOOM", _tbs[2]("BLOOM")) == "/tmp/wt"
      and bq.tb_sandbox_path("BLOOM", "/elsewhere/wt") == "/elsewhere/wt")
_rs = (bq.sandbox_cmd, bq.agent_cpus, bq.subprocess.Popen); _seen = {}
def _fake_sandbox(id, wt, cmd, prefix="bqa", etherscan=False): _seen.update(id=id, wt=wt, prefix=prefix); return ["systemd-run", "--", *cmd]
class _FakePopen:
    def __init__(self, cmd, **kw): _seen["cmd"] = cmd; self.returncode = 0
    def communicate(self, timeout=None): return "out\n", ""
bq.sandbox_cmd, bq.agent_cpus, bq.subprocess.Popen = _fake_sandbox, (lambda id: "3,4"), _FakePopen
try: _r = _tbs[3]("BLOOM", _tbs[2]("BLOOM"), "true", 10)
finally: bq.sandbox_cmd, bq.agent_cpus, bq.subprocess.Popen = _rs
check("queue-10 tb_run_step: unit bqv-baseline-<repo>, working directory /tmp/wt, CPU affinity before --",
      _r == (0, "out\n", "") and _seen.get("id") == "baseline-BLOOM" and _seen.get("prefix") == "bqv" and _seen.get("wt") == "/tmp/wt"
      and _seen["cmd"][:4] == ["systemd-run", "-p", "CPUAffinity=3 4", "--"])
# the review prompt: point 4 uses the baseline when done exists and falls back otherwise; P12 is unchanged
_rv = bq.build_prompts(dict(it("tb-rev", "scripts/"), repo="r", commit_subject="x", title="t"), "t", "/wt", "b", {"key": "opus"})[2]
check("queue-10 review prompt names <root>/<repo>/<sha>/done", f"`{_tbroot}/r/<sha>/done` exists" in _rv and "git rev-parse origin/t" in _rv)
check("queue-10 review prompt names the three files", all(f"`{f}`" in _rv for f in ("protected.txt", "check-from-audit-status.txt", "exit-codes.json")))
check("queue-10 review prompt keeps the fallback (throwaway clone of origin/<base>)", "Otherwise (no folder, no `done`" in _rv and "run the trunk checks yourself in a throwaway clone under `$TMPDIR`, never straight in `/tmp`." in _rv)
check("queue-10 review prompt: the branch checks still run every time", "Either way, run every check on this branch yourself" in _rv)
check("queue-10 review prompt: P12 comparison rule (v2 wording, T3 16 Dec)",
      "Any protected-regions line on this branch that the trunk does not show is **blocking** (owner 9 Dec P12)." in _rv
      and "So is any gate that passes on `origin/t` and fails here (for example gate 11 `commit scope` or `secret scan` history): name the exact gate and error." in _rv)
check("queue-10 review prompt has no unfilled placeholder", "{baseline}" not in _rv and "{repo}" not in _rv and "{base}" not in _rv)
# queue-33b: the runner's code is in bqlib/*.py (bqueue.py is the entry point only), so the check reads every module
_bqsrc = [open(_p, encoding="utf-8").read() for _p in sorted(glob.glob(os.path.join(_here, "..", "bqlib", "*.py")))]
check("queue-10 the runner loop calls the baseline tick", [_s for _s in _bqsrc if "def _loop_once" in _s]
      and all("trunk_baseline_tick()" in _s.split("def _loop_once", 1)[1].split("\ndef ", 1)[0] for _s in _bqsrc if "def _loop_once" in _s))
bq.sh, bq.tb_repo_path, bq.tb_worktree, bq.tb_run_step, bq._tb_write, bq.DRY, bq._IS_RUNNER[0] = _tbs[:7]
bq.SETTINGS.clear(); bq.SETTINGS.update(_tbs[7]); bq.REPOS.clear(); bq.REPOS.update(_tbs[8]); bq._tb.update(thread=None, last=0.0)
shutil.rmtree(_tbr, ignore_errors=True)
# CI runs only this file, so the other probe files in tests/ run from here (review round 0 of queue-bloom-subjects-after-import:
# tests/test_bloom_subjects.py never ran in CI). Each runs as its own python3 -I process with no BQ_* variables from this run.
_tdir = os.path.dirname(os.path.abspath(__file__))
_env = {k: v for k, v in os.environ.items() if not k.startswith("BQ_")}
_others = sorted(f for f in os.listdir(_tdir) if f.startswith("test_") and f.endswith(".py") and f != os.path.basename(__file__))
check("the other probe files in tests/ are found (test_bloom_subjects.py at least)", "test_bloom_subjects.py" in _others)
for _f in _others:
    _r = subprocess.run([sys.executable, "-I", os.path.join(_tdir, _f)], env=_env, capture_output=True, text=True, timeout=600)
    if _r.returncode != 0: sys.stdout.write(_r.stdout[-4000:] + _r.stderr[-4000:])
    check(f"{_f} passes (rc {_r.returncode})", _r.returncode == 0)
print("FAIL: " + ", ".join(fails) if fails else "all probes passed"); sys.exit(1 if fails else 0)
