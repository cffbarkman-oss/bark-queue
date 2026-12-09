"""Probe tests for the queue runner (rev-bq-02). Run: python3 -I tests/test_bqueue.py (no network, scratch BQ_HOME)."""
import os, sys, tempfile, importlib.util, json, time, datetime
home = tempfile.mkdtemp(prefix="bqtest-")
os.makedirs(os.path.join(home, "state")); os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({"overlap_ignore_running": ["fold-*"]}, open(os.path.join(home, "settings.json"), "w"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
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
    bq.sh = fake_sh; bq.verify_later_gates = lambda id, head, at: later
    for f in os.listdir(bq.sdir("ci-x")) if os.path.isdir(bq.sdir("ci-x")) else []: os.remove(os.path.join(bq.sdir("ci-x"), f))
    return bq.ci_unexpected_failures("ci-x", "u", "a" * 40)
link = "https://github.com/o/r/actions/runs/1/job/2"
check("gh error is inconclusive", ci_with(1, []) is None)
check("no checks is inconclusive", ci_with(0, []) is None)
check("pending is inconclusive", ci_with(8, [{"name": "gates", "bucket": "pending"}]) is None)
check("cancelled needs attention", ci_with(8, [{"name": "gates", "bucket": "cancel"}]) == ["gates: cancelled (re-run it)"])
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
check("owner-wait counts only queue PRs waiting on Charlie", bq.owner_wait_count([], prs) == 2)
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
bq.ci_unexpected_failures = lambda id, url, head: []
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
bq.pr_changed_files = lambda id: ["review-tests/money-ledger/a.test.ts"] if id == "m10-broad" else []
def _revs(id, areas, model="opus"):
    x = it(id, areas); x["model"] = model; x["title"] = "t"
    return [r["model"] for r in bq.reviewers_for(x, bq.resolve_model(model))]
check("M10 opus money item gets a fable review", _revs("m10-a", "packages/quote/src/x.ts") == ["opus", "fable"])
check("M10 broad area with money files", _revs("m10-broad", "review-tests/,docs/review/") == ["opus", "fable"])
check("M10 non-money item stays opus", _revs("m10-b", "scripts/check-protected.mjs,docs/audit/protected-changes.md") == ["opus"])
check("M10 fable item not doubled", _revs("m10-c", "packages/frontier-ledger/src/", "fable") == ["fable"])
check("M10 haiku money item ends with fable", _revs("m10-d", "packages/pnl/src/", "haiku")[-1] == "fable")
_pu = bq.pause_until
bq.pause_until = lambda prov="claude": time.time() + 3600 if prov == "fable" else 0
check("M10 while Fable is out: no Opus stand-in, P4 hold set", _revs("m10-e", "packages/quote/src/x.ts") == ["opus"] and bool(bq.sget("m10-e", "needs-fable-review")))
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
# owner 9 Dec 21:45: while Fable is out, Opus 5.5 high does everything meant for Fable (P4 re-reviews and money reviews), and it counts
_pu2 = bq.pause_until
bq.pause_until = lambda prov="claude": time.time() + 3600 if prov == "fable" else 0
bq.SETTINGS["fable_pace"] = {"mode": "all"}
bq.SETTINGS.pop("opus_for_fable_while_out", None)
check("stand-in off: P4 item still waits", bq.fable_wait("rev-fable-x") and not bq.fable_standin())
bq.SETTINGS["opus_for_fable_while_out"] = True
check("stand-in on: P4 item does not wait", not bq.fable_wait("rev-fable-x") and bq.fable_standin())
check("stand-in on: P4 re-review runs on opus high", _ran("rev-fable-s1", "all", "packages/execution/src/") == ("opus", "fable") and bq.LAST_EFF["rev-fable-s1"].get("effort") == "high")
check("stand-in on: money review on opus sets no P4 hold", _ran("s2-money", "all", "packages/execution/src/") == ("opus", "fable") and not bq.sget("s2-money", "needs-fable-review"))
check("stand-in on: money item gets the fable reviewer slot (runs as opus)", _revs("s3-money", "packages/quote/src/x.ts") == ["opus", "fable"] and not bq.sget("s3-money", "needs-fable-review"))
bq.pause_until = lambda prov="claude": 0
check("stand-in ends with the Fable pause", not bq.fable_standin() and _ran("rev-fable-s4", "all", "scripts/x.mjs") == ("fable", None))
bq.SETTINGS.pop("opus_for_fable_while_out", None); bq.pause_until = _pu2
bq.parse_tsv = _pt; bq.resolve_model, bq.pr_changed_files = _rm, _pcf
if _fp is None: bq.SETTINGS.pop("fable_pace", None)
else: bq.SETTINGS["fable_pace"] = _fp
if _fo is None: bq.SETTINGS.pop("fable_only", None)
else: bq.SETTINGS["fable_only"] = _fo
# owner 9 Dec 22:28 (Charlie): same-model review, Fable only where still routed to Fable, Haiku retired
_rm3, _pcf3, _pt3 = bq.resolve_model, bq.pr_changed_files, bq.parse_tsv
bq.resolve_model = lambda m: dict(_M[m], key=m) if m in _M else None
bq.pr_changed_files = lambda id: ["packages/execution/src/a.ts"]
_sr = bq.SETTINGS.get("second_review"); _fo3 = bq.SETTINGS.get("fable_only")
bq.SETTINGS["review_same_model"] = True; bq.SETTINGS["second_review"] = {"sr-*": "fable"}; bq.SETTINGS["fable_only"] = ["rev-fable-*"]
check("2228 opus money item: opus only, no P4 hold", _revs("o2228-a", "packages/quote/src/x.ts") == ["opus"] and not bq.sget("o2228-a", "needs-fable-review"))
check("2228 opus second review is a fresh opus", _revs("sr-a", "packages/quote/src/x.ts") == ["opus", "opus"])
check("2228 fable item: fable + fresh fable", _revs("sr-b", "packages/execution/src/", "fable") == ["fable", "fable"])
check("2228 plain fable item: fable", _revs("o2228-c", "packages/execution/src/", "fable") == ["fable"])
bq.parse_tsv = lambda f: ([dict(it("rev-fable-o", "x"), model="opus"), dict(it("rev-fable-f", "x"), model="fable")] if f == bq.QUEUE_TSV else [])
check("2228 rev-fable row moved to opus: not fable_only, still a P4 re-review", not bq.fable_only("rev-fable-o") and bq.p4_rereview("rev-fable-o"))
check("2228 rev-fable row on fable: fable_only", bq.fable_only("rev-fable-f"))
_pu3 = bq.pause_until; bq.pause_until = lambda prov="claude": time.time() + 3600 if prov == "fable" else 0
bq.SETTINGS.pop("opus_for_fable_while_out", None)
check("2228 rev-fable row moved to opus does not wait for Fable", not bq.fable_wait("rev-fable-o") and bq.fable_wait("rev-fable-f"))
bq.pause_until = _pu3
bq.SETTINGS["review_same_model"] = False
check("2228 flag off: old M10 behaviour", _revs("o2228-d", "packages/quote/src/x.ts") == ["opus", "fable"] and bq.fable_only("rev-fable-o"))
bq.SETTINGS.pop("review_same_model", None)
if _sr is None: bq.SETTINGS.pop("second_review", None)
else: bq.SETTINGS["second_review"] = _sr
if _fo3 is None: bq.SETTINGS.pop("fable_only", None)
else: bq.SETTINGS["fable_only"] = _fo3
bq.resolve_model, bq.pr_changed_files, bq.parse_tsv = _rm3, _pcf3, _pt3
_bq2 = importlib.util.module_from_spec(spec); spec.loader.exec_module(_bq2)
_bq2.SETTINGS["haiku_retired"] = True
check("2228 haiku resolves to opus in the claude pool", _bq2.resolve_model("haiku")["key"] == "opus" and _bq2.item_provider({"model": "haiku"}) == "claude")
check("2228 claude:haiku resolves to opus", _bq2.resolve_model("claude:claude-haiku-5-5")["key"] == "opus")
check("2228 opus unaffected", _bq2.resolve_model("opus") is None or _bq2.resolve_model("opus").get("key") == "opus")
_bq2.SETTINGS["haiku_retired"] = False
check("2228 flag off: haiku not redirected", (_bq2.resolve_model("claude:claude-haiku-5-5") or {}).get("key") == "claude:claude-haiku-5-5")
print("FAIL: " + ", ".join(fails) if fails else "all probes pass"); sys.exit(1 if fails else 0)
