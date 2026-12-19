"""queue-18-ci-state-hygiene: CI state hygiene (rev-bq-04 bq4-001, bq4-006, bq4-008, bq4-009, bq4-010, bq4-011).
Run: python3 -I tests/test_ci_state.py   (prints "all probes pass").

A scratch BQ_HOME, TMPDIR and git repos. gh is a fake; the later gates run small shell scripts. No network, no live queue,
no systemd unit is listed or stopped (kill_leftover_agents runs with DRY set). Threads meet on Events and a FIFO, never on sleeps.

 A  repos.json "ci": "none": a repo with no CI workflow is judged by its clean review (bq4-001)
 B  a failed job's log is downloaded and parsed once per job, not once per label sync (bq4-008)
 C  a host fault in the later gates waits and runs again; after the last try it blocks, never cached (bq4-006)
 D  bqueue recheck <id> drops the cached CI answers and nothing else (bq4-006)
 E  one start at a time; a restart stops the stray run and removes its folder (bq4-009, bq4-011)
 F  a PR out of draft under any label goes back to draft, except where that starts CI (bq4-010)
 G  the note for T3 in docs/howto.d

Against origin/main 183b84a every group has failing probes (G: the note is new)."""
import os, re, sys, json, shlex, signal, shutil, tempfile, threading, subprocess, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqcistate-")
SCRATCH_TMP = os.path.join(home, "tmp")
for d in ("state", "prompts", "logs", "agent-tmp", "tmp"): os.makedirs(os.path.join(home, d))
os.environ["TMPDIR"] = SCRATCH_TMP; tempfile.tempdir = None   # the run folders (bq-later-<id>-*) land in the scratch, never in a shared /tmp
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({"secret_scan": False, "host_guard": {"enabled": False}}, open(os.path.join(home, "settings.json"), "w"))
REPOS = {"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"},
         "nc": {"path": "/nonexistent", "slug": "o/nc", "trunk": "main", "check": "true", "ci": "none"},
         "odd": {"path": "/nonexistent", "slug": "o/odd", "trunk": "main", "check": "true", "ci": "None"},
         "odd2": {"path": "/nonexistent", "slug": "o/odd2", "trunk": "main", "check": "true", "ci": True},
         "BLOOM": {"path": "/nonexistent", "slug": "o/BLOOM", "trunk": "main", "check": "true", "ci": "none"}}
json.dump(REPOS, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS", "BQ_LATER_RUN"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
bq.DRY = False
fails, GROUP = [], ""
def check(name, cond):
    if not cond: fails.append(f"{GROUP} {name}")
def new_name(name):
    """A name queue-18 adds. On origin/main it is missing: a failed probe, not a crash."""
    f = getattr(bq, name, None)
    check(f"{name} exists", f is not None)
    return f if f is not None else (lambda *a, **k: None)
LOG = []
bq.log = lambda msg: LOG.append(str(msg))
def logged(text): return sum(text in l for l in LOG)
LI = getattr(bq, "LATER_INCONCLUSIVE", "later gates inconclusive")

# ---- fake gh: checks, job logs, PR base, labels and draft state ----
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
_real_sh = bq.sh
GH, CHECKS, LOGS, PRS, PR_BASE = [], {"rc": 0, "out": "[]", "err": ""}, {}, {}, [""]
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
    if cmd and cmd[0] == "gh":
        GH.append(list(cmd))
        if cmd[:3] == ["gh", "pr", "checks"]: return RR(CHECKS["rc"], CHECKS["out"], CHECKS["err"])
        if cmd[:2] == ["gh", "api"] and cmd[-1].endswith("/logs"):
            rc, text = LOGS.get(cmd[-1].split("/jobs/")[1].split("/")[0], (1, ""))
            return RR(rc, text, "" if rc == 0 else "HTTP 404: log gone")
        if cmd[:3] == ["gh", "pr", "view"]: return RR(0, PR_BASE[0] + "\n") if PR_BASE[0] else RR(1, "", "no such PR")
        if cmd[:3] == ["gh", "pr", "edit"]:
            p = PRS[cmd[3]]
            for a, b in zip(cmd, cmd[1:]):
                if a == "--add-label" and b not in p["labels"]: p["labels"].append(b)
                if a == "--remove-label" and b in p["labels"]: p["labels"].remove(b)
            return RR(0)
        if cmd[:3] == ["gh", "pr", "ready"]: PRS[cmd[3]]["draft"] = "--undo" in cmd; return RR(0)
        if cmd[:3] == ["gh", "pr", "comment"]: return RR(0)
        return RR(1, "", "offline test: no gh")
    return _real_sh(cmd, cwd, env, timeout, input)
bq.sh = fake_sh
ITEMS = []
def row(id, repo="r"): return {"id": id, "repo": repo, "areas": "docs/x/", "kind": "code", "prompt_file": "p.md", "model": "opus",
                               "depends": "-", "base": "@trunk", "title": id, "adopt": "-"}
bq.parse_tsv = lambda f: list(ITEMS) if os.path.basename(str(f)) == "queue.tsv" else []
bq.pr_info = lambda url: {"state": "OPEN", "isDraft": PRS[url]["draft"], "labels": [{"name": l} for l in PRS[url]["labels"]], "headRefOid": PRS[url]["head"]}
bq.money_item = lambda id, areas=None, head=None: False
bq.m10_seat_on = lambda: False
bq.pr_comment = lambda *a, **k: None
def ci(id, rc, out="[]", err="", head="a1" * 20):
    """One CI read of `id` at `head` with `gh pr checks` giving (rc, out, err); GH holds only this read's gh calls."""
    CHECKS.update(rc=rc, out=out, err=err); GH.clear()
    return bq.ci_unexpected_failures(id, f"https://github.com/o/r/pull/{abs(hash(id)) % 1000}", head)
def ci_files(id, head): return [n for n in os.listdir(bq.sdir(id)) if n.startswith("ci-" + head[:12])]
def job(name, run, jid, bucket="fail", state="FAILURE"):
    return {"name": name, "bucket": bucket, "state": state, "workflow": "CI", "link": f"https://github.com/o/r/actions/runs/{run}/job/{jid}"}
def log_reads(): return [c for c in GH if c[:2] == ["gh", "api"] and c[-1].endswith("/logs")]
NOCHK = "no checks reported on the 'queue/a-none' branch"

# ---- A: "ci": "none" (bq4-001) ----
GROUP = "A"
ci_none, no_checks = new_name("repo_ci_none"), new_name("gh_no_checks")
check("the exact string none counts", ci_none("nc") is True)
check("a repo with no ci key reads CI", ci_none("r") is False)
check("None and true are not none", ci_none("odd") is False and ci_none("odd2") is False)
check("a CI-policy repo never skips CI", ci_none("BLOOM") is False)
check("unknown or odd repo names read CI", ci_none("zz") is False and ci_none(None) is False and ci_none(["nc"]) is False)
check("gh exit 1 with no checks reported", no_checks(RR(1, "", NOCHK)) is True)
check("gh exit 0 with an empty list", no_checks(RR(0, "[]\n")) is True)
check("a gh error is not no checks", no_checks(RR(1, "", "HTTP 502: bad gateway")) is False and no_checks(RR(4, "", NOCHK)) is False)
check("checks, bad JSON or exit 8 are not no checks", no_checks(RR(0, '[{"name": "x"}]')) is False and no_checks(RR(0, "{oops")) is False
      and no_checks(RR(8, "[]")) is False)
for _id, _repo in (("a-none", "nc"), ("a-ci", "r"), ("a-bloom", "BLOOM"), ("a-odd", "odd")): ITEMS.append(row(_id, _repo))
HA, HB, HC, HD = ("a1" * 20, "b2" * 20, "c3" * 20, "d4" * 20)
check("ci none, no checks: CI is fine", ci("a-none", 1, "", NOCHK, HA) == [])
check("ci none: that answer is not cached", ci_files("a-none", HA) == [])
check("ci none, an empty list: fine, and read again", ci("a-none", 0, "[]", "", HA) == [] and GH and GH[0][:3] == ["gh", "pr", "checks"])
check("ci none: the log says why, once", logged('repos.json sets "ci": "none" for nc') == 1)
check("a repo with CI and no checks yet: waits", ci("a-ci", 1, "", NOCHK, HA) is None and ci_files("a-ci", HA) == [])
check("its log line names the setting", logged('gets "ci": "none" in repos.json') == 1)
check("ci none on a CI-policy repo: waits", ci("a-bloom", 1, "", NOCHK, HA) is None)
check("a misspelt ci value: waits", ci("a-odd", 1, "", NOCHK, HA) is None)
check("ci none, a gh error: inconclusive", ci("a-none", 1, "", "HTTP 502: bad gateway", HB) is None)
check("ci none, a pending check: waits", ci("a-none", 8, json.dumps([job("unit", 1, 1, "pending", "IN_PROGRESS")]), "", HB) is None)
check("ci none, a failed check still blocks", ci("a-none", 8, json.dumps([{"name": "lint", "bucket": "fail", "link": "", "state": "FAILURE"}]), "", HC) == ["lint"])
def label_sync(id, head):
    url = f"https://github.com/o/{id}/pull/5"
    PRS[url] = {"labels": [], "draft": True, "head": head}
    for k, v in (("pr", url), ("status", "done"), ("note", "clean after review round 1"), ("reviewed-sha", head)): bq.sset(id, k, v)
    return bq.sync_merge_label(id), PRS[url]
CHECKS.update(rc=1, out="", err=NOCHK)
_w, _pr = label_sync("a-none", HD)
check("a clean review on a ci none repo: ready-to-merge, and out of draft", _w == "ready-to-merge" and _pr["labels"] == ["ready-to-merge"] and not _pr["draft"])
_w, _pr = label_sync("a-ci", HD)
check("the same on a repo with CI: in-progress, still draft", _w == "in-progress" and _pr["labels"] == ["in-progress"] and _pr["draft"])
_shipped = json.load(open(os.path.join(ROOT, "repos.json")))
check("shipped repos.json: any ci value is the string none", all(v.get("ci", "none") == "none" for v in _shipped.values()))
check("bark-queue has a workflow (#39), so it keeps reading CI",
      os.path.exists(os.path.join(ROOT, ".github", "workflows", "ci.yml")) and _shipped["bark-queue"].get("ci") != "none")

# ---- B: one download and parse per failed job (bq4-008) ----
GROUP = "B"
_real_verify = bq.verify_later_gates
LATER = {"res": None, "calls": 0}
bq.verify_later_gates = lambda id, head, at, jobs=None: (LATER.__setitem__("calls", LATER["calls"] + 1), LATER["res"])[1]
bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]
KNOWN = {"protected-regions": ["whole:packages/execution/ digest changed"]}
bq.SETTINGS["known_trunk_red_lines"] = dict(KNOWN)
TS = "2026-12-19T10:00:00.1234567Z "
PLOG = "\n".join(TS + l for l in ["ok   lockfile (12ms)", "FAIL protected-regions (812ms)",
                                  "protected regions check failed: whole:packages/execution/ digest changed", "ok   urls (40ms)",
                                  "failed: protected-regions", "##[error]Process completed with exit code 1."])
CHK = json.dumps([job("gates (22)", 500, 71), job("gates (24)", 500, 72)])
LOGS.update({"71": (0, PLOG), "72": (0, PLOG)})
_r1 = ci("b1", 8, CHK, "", HB); _n1 = len(log_reads())
_r2 = ci("b1", 8, CHK, "", HB); _n2 = len(log_reads())
check("later gates still running: inconclusive both times", _r1 is None and _r2 is None and LATER["calls"] == 2)
check("each failed job's log is downloaded once", _n1 == 2 and _n2 == 0)
try: _kept = json.loads(bq.sget("b1", "ci-job-500-71") or "null")
except ValueError: _kept = None
check("the parse is kept per run and job", _kept == {"v": 1, "names": ["protected-regions"], "lines": {"protected-regions": ["whole:packages/execution/ digest changed"]}})
LATER["res"] = []
check("later gates pass: CI is fine with no download", ci("b1", 8, CHK, "", HB) == [] and not log_reads())
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["region:fees digest changed"]}
_new = "protected-regions: new red line not on the trunk: whole:packages/execution/ digest changed"
check("other known lines: decided from the kept parse", ci("b1", 8, CHK, "", HB) == [f"gates (22): {_new}", f"gates (24): {_new}"] and not log_reads())
bq.SETTINGS["known_trunk_red_lines"] = dict(KNOWN)
CHK2 = json.dumps([job("gates (22)", 500, 73), job("gates (24)", 500, 72)]); LOGS["73"] = (0, PLOG)
check("a re-run's new job is downloaded, the old one is not", ci("b1", 8, CHK2, "", HC) == [] and [c[-1] for c in log_reads()] == ["repos/o/r/actions/jobs/73/logs"])
MIX = "\n".join(TS + l for l in ["FAIL protected-regions (10ms)", "protected regions check failed: whole:packages/launch/ digest changed", "",
                                 "region:packages/fees/src/fee.ts#bark-fee digest changed", "FAIL urls (100ms)", "dead: docs/a.md",
                                 "##[endgroup]", "dead: docs/b.md", "failed: protected-regions, urls"])
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["whole:packages/launch/ digest changed"], "urls": ["dead: docs/a.md"]}
_p = new_name("ci_job_parse")(MIX)
check("a parse names the gates in log order", isinstance(_p, dict) and _p.get("names") == ["protected-regions", "urls"])
for _g in ("protected-regions", "urls"):
    _lines = (_p or {}).get("lines", {}).get(_g, []) if isinstance(_p, dict) else []
    check(f"kept lines give the log's own answer for {_g}", isinstance(_p, dict) and bq.unknown_red_lines(_g, "", _lines) == bq.unknown_red_lines(_g, MIX))
bq.SETTINGS["known_trunk_red_lines"] = dict(KNOWN)
for _n, _bad in enumerate(["not json", json.dumps({"v": 2, "names": [], "lines": {}}), json.dumps({"v": 1, "names": ["urls"], "lines": {}}),
                           json.dumps({"v": 1, "names": [7], "lines": {}}), json.dumps({"v": 1, "names": ["protected-regions"], "lines": {"protected-regions": "x"}})]):
    _id = f"b-bad{_n}"; bq.sset(_id, "ci-job-500-71", _bad)
    _r = ci(_id, 8, json.dumps([job("gates (22)", 500, 71)]), "", HB)
    try: _fixed = json.loads(bq.sget(_id, "ci-job-500-71") or "null")
    except ValueError: _fixed = None
    check(f"a kept parse of the wrong shape ({_n}) is read again and replaced", _r == [] and len(log_reads()) == 1 and _fixed == _kept)
LOGS["81"] = (1, "")
check("an unreadable log: inconclusive, nothing kept", ci("b3", 8, json.dumps([job("gates (22)", 501, 81)]), "", HB) is None
      and bq.sget("b3", "ci-job-501-81") is None)
BIG = TS + "FAIL urls (1ms)\n" + "".join(f"{TS}dead: docs/{i:06d}-{'x' * 200}.md\n" for i in range(1500)) + TS + "failed: urls\n"
LOGS["82"] = (0, BIG)
check("a parse too big to keep: same answer, not kept", ci("b4", 8, json.dumps([job("gates (22)", 501, 82)]), "", HB) == ["gates (22): urls"]
      and bq.sget("b4", "ci-job-501-82") is None)
bq.verify_later_gates = _real_verify

# ---- C: host faults in the later gates (bq4-006) ----
GROUP = "C"
def run(*a, cwd=None): return subprocess.run(list(a), cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
def g(repo, *a): return run("git", "-C", repo, *a)
def write(repo, path, text):
    p = os.path.join(repo, path); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(text)
CLONE = os.path.join(home, "clone"); os.makedirs(CLONE)
g(CLONE, "init", "-q", "-b", "main"); g(CLONE, "config", "user.email", "q@x"); g(CLONE, "config", "user.name", "q"); g(CLONE, "config", "commit.gpgsign", "false")
write(CLONE, "a", "a\n"); g(CLONE, "add", "a"); g(CLONE, "commit", "-q", "-m", "base"); BASE = g(CLONE, "rev-parse", "HEAD")
write(CLONE, "scripts/check-all.mjs", 'const GATES = [\n  ["protected-regions", ["node", "p.mjs"]],\n  ["urls", ["node", "u.mjs"]],\n  ["openapi", ["node", "o.mjs"]],\n];\n')
g(CLONE, "add", "."); g(CLONE, "commit", "-q", "-m", "head"); HEAD = g(CLONE, "rev-parse", "HEAD"); H12 = HEAD[:12]
WT = os.path.join(home, "wt-item"); g(CLONE, "worktree", "add", "-q", "-b", "item", WT, HEAD)
bq._IS_RUNNER[0] = True
bq.NODE24 = shutil.which("true") or "/bin/true"
PR_BASE[0] = BASE
URL = "https://github.com/o/r/pull/7"
PREV, FACTS = {}, os.path.join(home, "facts.txt")
def vrun(id, script, stopped=("protected-regions",)):
    """One verify_later_gates call; waits for the run it started. Returns (value, kept text, whether a run started)."""
    bq.sset(id, "pr", URL); bq.sset(id, "wt-started", WT)
    bq.later_gates_cmd = lambda nxt, b, d: script
    r = bq.verify_later_gates(id, HEAD, list(stopped))
    th = bq._verify.get(id); started = th is not None and th is not PREV.get(id)
    if th: th.join(120)
    PREV[id] = th
    return r, bq.sget(id, f"later-gates-{H12}"), started
def env_n(id):
    v = (bq.sget(id, f"later-gates-{H12}.env") or "").split()
    return int(v[0]) if v and v[0].isdigit() else None
def backoff_over(id): bq.sset(id, f"later-gates-{H12}.env", f"{env_n(id) or 0} 0")   # the last host fault was at the epoch, so the wait is over
NPM_DOWN = 'echo "npm ERR! code ECONNREFUSED"; echo "npm ERR! request to https://registry.npmjs.org/ failed"; exit 1'
GATE_RED = 'echo "=== later gates on node 22 ==="; echo "failed: urls"; exit 1'
SETUP = "local check-all --from urls (setup): setup or run failed rc=1"
envf = new_name("later_gates_env_failure")
check("rc 0 is no host fault", envf("anything", 0) is False)
check("a timeout is a host fault", envf("failed: urls", 124) is True)
check("an exit with no failed line is a host fault", envf("npm ERR! ECONNREFUSED\n", 1) is True and envf("", 137) is True)
check("a failed line is a gate's answer", envf("=== later gates on node 24 ===\nfailed: urls\n", 1) is False)
check("a failed line with no gate name is no answer", envf("failed: \n", 1) is True)
r, k, s = vrun("c-npm", NPM_DOWN)
check("a registry outage: the run starts", r is None and s)
check("its text is kept with a count of one", k == SETUP and env_n("c-npm") == 1)
LOG.clear(); r, k, s = vrun("c-npm", NPM_DOWN)
check("within the backoff: in-progress, no new run", r is None and not s)
check("the wait is logged with its end", logged("run 1 of 3 ended in a host fault; next run") == 1)
backoff_over("c-npm"); r, k, s = vrun("c-npm", NPM_DOWN)
check("after the backoff: a second run", r is None and s and env_n("c-npm") == 2)
backoff_over("c-npm"); r, k, s = vrun("c-npm", NPM_DOWN)
check("the third run is the last", r is None and s and env_n("c-npm") == 3)
r, k, s = vrun("c-npm", NPM_DOWN)
check("after the last try: one inconclusive line, no run", not s and isinstance(r, list) and len(r) == 1 and r[0].startswith(LI))
check("the line names the fault and the command", bool(r) and SETUP in r[0] and "bqueue recheck c-npm" in r[0])
bq.SETTINGS["known_trunk_red_lines"] = dict(KNOWN)
CHKC = json.dumps([job("gates (22)", 600, 91)]); LOGS["91"] = (0, PLOG)
_rc = ci("c-npm", 8, CHKC, "", HEAD)
check("the CI read blocks on it", isinstance(_rc, list) and len(_rc) == 1 and _rc[0].startswith(LI))
check("and does not cache it for the head", ci_files("c-npm", HEAD) == [])
_url = "https://github.com/o/c-npm/pull/8"; PRS[_url] = {"labels": [], "draft": True, "head": HEAD}
for _k, _v in (("pr", _url), ("status", "done"), ("reviewed-sha", HEAD)): bq.sset("c-npm", _k, _v)
CHECKS.update(rc=8, out=CHKC, err="")
check("the label is needs-attention with a host-fault note", bq.sync_merge_label("c-npm") == "needs-attention"
      and (bq.sget("c-npm", "note") or "").startswith(f"CI on {HEAD[:8]} is not settled: the local later gates gave no answer"))
bq.sset("c-npm", "pr", URL)
_gone = new_name("ci_recheck")("c-npm") or []
check("recheck drops the kept text, its stop and its count", {f"later-gates-{H12}", f"later-gates-{H12}.at", f"later-gates-{H12}.env"} <= set(_gone))
r, k, s = vrun("c-npm", "true")
check("the host is back: a pass is kept and the count is gone", s and k == "" and env_n("c-npm") is None)
check("and CI on the head is fine", ci("c-npm", 8, CHKC, "", HEAD) == [])
vrun("c-mixed", NPM_DOWN); backoff_over("c-mixed"); r, k, s = vrun("c-mixed", GATE_RED)
check("a gate's answer after a host fault is kept for good", s and k == "local check-all --from urls (node 22): urls" and env_n("c-mixed") is None
      and bq.verify_later_gates("c-mixed", HEAD, ["protected-regions"]) == ["local check-all --from urls (node 22): urls"])
vrun("c-stop", NPM_DOWN); r, k, s = vrun("c-stop", NPM_DOWN, stopped=("urls",))
check("another stop starts its own count", s and env_n("c-stop") == 1 and k == "local check-all --from openapi (setup): setup or run failed rc=1")
vrun("c-rec", NPM_DOWN); bq.sset("c-rec", f"later-gates-{H12}.env", "two 0")
r, k, s = vrun("c-rec", NPM_DOWN)
check("a count that does not parse: inconclusive at once, no run", not s and isinstance(r, list) and len(r) == 1 and r[0].startswith(LI))
KILLED = []
def fake_kill_group(pid):
    KILLED.append(pid)
    try: os.killpg(pid, signal.SIGKILL)
    except OSError: pass
_saved_kill = bq.kill_group; bq.kill_group = fake_kill_group
bq.SETTINGS["later_gates_timeout_s"] = 1
r, k, s = vrun("c-slow", "exec tail -f /dev/null")
check("a timeout is kept as a host fault", s and len(KILLED) == 1 and k == "local check-all --from urls: timed out" and env_n("c-slow") == 1)
r, k, s = vrun("c-slow", "exec tail -f /dev/null")
check("so the next call waits and is not red", r is None and not s)
bq.SETTINGS.pop("later_gates_timeout_s", None); bq.kill_group = _saved_kill
ITEMS.append(row("c-none", "zz"))
_rn = bq.verify_later_gates("c-none", HEAD, ["protected-regions"])
check("no worktree and no clone: inconclusive, names the cause", isinstance(_rn, list) and len(_rn) == 1 and _rn[0].startswith(LI) and "no worktree or clone" in _rn[0])
check("and the CI read does not cache it", ci("c-none", 8, CHKC, "", HEAD) == _rn and ci_files("c-none", HEAD) == [])
_tries, _back = new_name("later_env_tries_max"), new_name("later_env_backoff")
for _v, _want in ((5, 5), ("5", 3), (0, 3), (True, 3), (11, 3), (1, 1), (None, 3)):
    bq.SETTINGS["later_gates_env_tries"] = _v
    check(f"later_gates_env_tries {_v!r} gives {_want}", _tries() == _want)
bq.SETTINGS.pop("later_gates_env_tries", None)
check("the backoff doubles from 15 minutes", [_back(n) for n in (1, 2, 3)] == [900, 1800, 3600])
check("the backoff stops at 6 hours", _back(30) == 6 * 3600 and _back(999) == 6 * 3600)
bq.SETTINGS["later_gates_env_backoff_s"] = 60.5
check("a backoff that is not a whole number is the default", _back(1) == 900)
bq.SETTINGS["later_gates_env_backoff_s"] = 0
check("a zero backoff runs again at once", _back(2) == 0)
bq.SETTINGS.pop("later_gates_env_backoff_s", None)

# ---- D: bqueue recheck <id> (bq4-006) ----
GROUP = "D"
recheck = new_name("ci_recheck")
H = "c" * 40; X12 = H[:12]
KEEP = {"ci-full-sha": H, "ci-full-at": "any", "ci-rerun-48441636155": "re-ran", "reviewed-sha": H, "ready-sha": H, "note": "n", "pr": URL,
        "ci-policy-note": "p", "attention-commented": "t", "ci-full-dispatch-needed": H, "later-gates.run": "{}", "status": "done"}
DROP = {f"ci-{X12}": "gates (22)", f"ci-{X12}.known": "k1", f"ci-{X12}-w0badf00d": "", f"ci-{X12}-w0badf00d.known": "k2",
        f"ci-{X12}-full-20261219": "", f"ci-{X12}-fci": "", f"later-gates-{X12}": SETUP, f"later-gates-{X12}.at": "t",
        f"later-gates-{X12}.env": "3 0", "ci-job-500-71": "{}"}
for _k, _v in list(KEEP.items()) + list(DROP.items()): bq.sset("d1", _k, _v)
bq.sset("d1", "attention-reason", f"ci-{H}")
_gone = recheck("d1")
check("every cached CI answer goes", isinstance(_gone, list) and sorted(_gone) == sorted(list(DROP) + ["attention-reason"]))
check("no CI answer is left in the folder", not any(os.path.exists(bq.P("state", "d1", n)) for n in DROP))
check("nothing else in the state folder changes", all(bq.sget("d1", k) == v for k, v in KEEP.items()))
_s1 = bq.sget("d1", "ci-recheck"); recheck("d1")
check("ci-recheck is written, new each time", bool(_s1) and bq.sget("d1", "ci-recheck") not in (None, _s1))
bq.sset("d2", "attention-reason", f"reviewed-{H}")
check("a review-binding reason stays", recheck("d2") == [] and bq.sget("d2", "attention-reason") == f"reviewed-{H}")
_bad = []
for _odd in ("../d1", "d1/x", "", "-d1", ".", "d1\n"):
    try: recheck(_odd); _bad.append(_odd)
    except ValueError: pass
check("ids that are paths or odd names are refused", _bad == [])
check("an item with no state folder: None", recheck("never-seen-item") is None and not os.path.exists(bq.P("state", "never-seen-item")))
MM = 'echo "=== later gates on node 24 ==="; echo "=== later gates: node v22.23.5 is not 24 ==="; exit 97'
_runs = [vrun("d-node", MM)[2] for _ in range(bq.LATER_TRIES + 1)]
check("a wrong node: the runner gives up on the head", _runs == [True] * bq.LATER_TRIES + [False])
recheck("d-node")
check("after recheck the head runs again", vrun("d-node", "true")[1:] == ("", True))
def cli(*args):
    return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bqueue.py"), *args], capture_output=True, text=True, timeout=120, env=dict(os.environ), cwd=home)
bq.sset("d-cli", f"ci-{X12}", "gates (22)"); bq.sset("d-cli", "reviewed-sha", H)
_p = cli("recheck", "d-cli")
check("bqueue recheck: exit 0, names what it removed", _p.returncode == 0 and f"ci-{X12}" in _p.stdout and not os.path.exists(bq.P("state", "d-cli", f"ci-{X12}")))
check("bqueue recheck: other files stay", bq.sget("d-cli", "reviewed-sha") == H)
_p = cli("recheck", "../d-cli")
check("bqueue recheck of a path: refused, exit 2", _p.returncode == 2 and "not an item id" in _p.stderr)
check("bqueue recheck of an unknown item: exit 1", cli("recheck", "nope-item").returncode == 1)
bq.sdel("d1", "later-gates.run")   # group D's stand-in record; group E plants its own

# ---- E: one start at a time; a restart leaves no stray run and no folder (bq4-009, bq4-011) ----
GROUP = "E"
_lock = getattr(bq, "_LATER_START", None)
check("the start lock exists", _lock is not None)
if _lock is not None:
    _held = _lock.acquire(blocking=False)
    r, k, s = vrun("e-lock", "true")
    check("while another thread starts a run: None, no run", _held and r is None and not s)
    _lock.release()
    r, k, s = vrun("e-lock", "true")
    check("then the run starts", s and k == "")
inside, go, entered, OUT = threading.Event(), threading.Event(), [], {}
_real_src = bq.later_gates_src
def slow_src(id):
    entered.append(id)
    if id == "e-a": inside.set(); go.wait(30)
    return _real_src(id)
bq.later_gates_src = slow_src; bq.later_gates_cmd = lambda nxt, b, d: "true"
for _id in ("e-a", "e-b"): bq.sset(_id, "pr", URL); bq.sset(_id, "wt-started", WT)
_ta = threading.Thread(target=lambda: OUT.__setitem__("a", bq.verify_later_gates("e-a", HEAD, ["protected-regions"])), daemon=True)
_ta.start(); inside.wait(30)
_rb = bq.verify_later_gates("e-b", HEAD, ["protected-regions"])
check("a second caller does not start a run meanwhile", _rb is None and entered == ["e-a"] and "e-b" not in bq._verify)
go.set(); _ta.join(30)
if bq._verify.get("e-a"): bq._verify["e-a"].join(120)
check("the first caller's run starts and passes", OUT.get("a") is None and bq.sget("e-a", f"later-gates-{H12}") == "")
bq.later_gates_src = _real_src
_real_note = getattr(bq, "later_run_note", None)
check("later_run_note exists", _real_note is not None)
if _real_note is not None:
    FIFO = os.path.join(home, "hold.fifo"); os.mkfifo(FIFO); noted = threading.Event()
    def note_spy(id, **f):
        _real_note(id, **f)
        if "pid" in f: noted.set()
    bq.later_run_note = note_spy
    bq.sset("e-rec", "pr", URL); bq.sset("e-rec", "wt-started", WT)
    bq.later_gates_cmd = lambda nxt, b, d: f'echo "$$ $BQ_LATER_RUN" > {shlex.quote(FACTS)}; read x < {shlex.quote(FIFO)}'
    bq.verify_later_gates("e-rec", HEAD, ["protected-regions"])
    noted.wait(60)
    try: _rec = json.loads(bq.sget("e-rec", "later-gates.run") or "null")
    except ValueError: _rec = None
    _w = threading.Thread(target=lambda: open(FIFO, "w").write("go\n"), daemon=True); _w.start(); _w.join(60)
    if bq._verify.get("e-rec"): bq._verify["e-rec"].join(120)
    _pid, _marker = (open(FACTS).read().split() + ["", ""])[:2]
    check("the run record names its folder, clone and mark", isinstance(_rec, dict) and _rec.get("sandboxed") is False and _rec.get("src") == WT
          and os.path.dirname(_rec.get("dir", "")) == SCRATCH_TMP and os.path.basename(_rec.get("dir", "")).startswith("bq-later-e-rec-")
          and re.fullmatch(r"[0-9a-f]{16}", str(_rec.get("mark"))) is not None)
    check("the record holds the run's process group", isinstance(_rec, dict) and str(_rec.get("pid")) == _pid)
    check("the run carries its marker", isinstance(_rec, dict) and _marker == f"e-rec:{_rec.get('mark')}")
    check("a finished run leaves no record and no folder", bq.sget("e-rec", "later-gates.run") is None and isinstance(_rec, dict) and not os.path.exists(_rec["dir"]))
    bq.later_run_note = _real_note
_real_clear = bq.later_gates_clear
def clear_fails(src, d, co, sandboxed, whole=False):
    if whole: raise OSError("disk went read-only")
    return _real_clear(src, d, co, sandboxed, whole)
bq.later_gates_clear = clear_fails
r, k, s = vrun("e-stuck", "true")
try: _stuck = json.loads(bq.sget("e-stuck", "later-gates.run") or "null")
except ValueError: _stuck = None
check("a failed cleanup keeps the run record", s and k == "" and isinstance(_stuck, dict) and os.path.isdir(_stuck.get("dir", "")))
bq.later_gates_clear = _real_clear
# the previous runner was killed: a stray run, an ended run, a sandboxed run's folder, and records that the runner never wrote
def spawn(marker):
    env = dict(os.environ, **({"BQ_LATER_RUN": marker} if marker else {}))
    return subprocess.Popen(["bash", "-c", "exec tail -f /dev/null"], start_new_session=True, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def run_dir(id, wt=True):
    d = tempfile.mkdtemp(prefix=f"bq-later-{id}-")
    if wt: g(CLONE, "worktree", "add", "-q", "--detach", d + "/wt", HEAD)
    write(d, "bq-later-event.json", "{}"); return d
def record(id, **rec): bq.sset(id, "later-gates.run", json.dumps(rec))
M1, M2 = "1" * 16, "2" * 16
p1 = spawn(f"e-left:{M1}"); p2 = spawn(f"e-other:{'3' * 16}")
d1, d2 = run_dir("e-left"), run_dir("e-other")
record("e-left", dir=d1, src=CLONE, sandboxed=False, pid=p1.pid, mark=M1)
record("e-other", dir=d2, src=CLONE, sandboxed=False, pid=p2.pid, mark=M2)
d3 = run_dir("e-gone", wt=False); record("e-gone", dir=d3, src=os.path.join(home, "pruned-worktree"), sandboxed=False, pid=0, mark=M1)
AGENT_TMP, SUDO = os.path.join(home, "agent-tmp"), []
def fake_sudo_n(args):
    SUDO.append(list(args))
    if args[:2] == ["-u", bq.AGENT_USER] and args[2:5] == ["rm", "-rf", "--"]: shutil.rmtree(args[5], ignore_errors=True)
    return subprocess.CompletedProcess(args, 0, "", "")
_esaved = {k: getattr(bq, k) for k in ("agent_tmpdir", "_sudo_n", "kill_group")}
bq.agent_tmpdir = lambda x: os.path.join(AGENT_TMP, x); bq._sudo_n = fake_sudo_n
BOX = os.path.join(AGENT_TMP, "later-e-box"); os.makedirs(BOX); g(CLONE, "worktree", "add", "-q", "--detach", BOX + "/wt", HEAD)
record("e-box", dir=BOX, src=CLONE, sandboxed=True, pid=0, mark=M1)
VICTIMS = {n: os.path.join(home, "victim-" + n) for n in ("root", "box", "json", "pid", "link", "other", "mark")}
for _v in VICTIMS.values(): os.makedirs(_v); write(_v, "keep.txt", "keep")
_link = os.path.join(SCRATCH_TMP, "bq-later-e-bad5-link"); os.symlink(VICTIMS["link"], _link)
_other = tempfile.mkdtemp(prefix="bq-later-e-left-"); write(_other, "keep.txt", "keep")
record("e-bad1", dir=VICTIMS["root"], src=CLONE, sandboxed=False, pid=0, mark=M1)                      # not in the temp dir
record("e-bad2", dir=VICTIMS["box"], src=CLONE, sandboxed=True, pid=0, mark=M1)                        # not agent_tmpdir("later-e-bad2")
bq.sset("e-bad3", "later-gates.run", "{not json")
record("e-bad4", dir=tempfile.mkdtemp(prefix="bq-later-e-bad4-"), src=CLONE, sandboxed=False, pid="7", mark=M1)   # pid not a number
record("e-bad5", dir=_link, src=CLONE, sandboxed=False, pid=0, mark=M1)                                # a link
record("e-bad6", dir=_other, src=CLONE, sandboxed=False, pid=0, mark=M1)                               # another item's folder
record("e-bad7", dir=tempfile.mkdtemp(prefix="bq-later-e-bad7-"), src=CLONE, sandboxed=False, pid=0, mark="zz")   # a mark of the wrong shape
record("e-bad8", dir=tempfile.mkdtemp(prefix="bq-later-e-bad8-"), src="clone", sandboxed=False, pid=0, mark=M1)   # a clone path that is not absolute
_bad_dirs = [json.loads(bq.sget(i, "later-gates.run"))["dir"] for i in ("e-bad4", "e-bad7", "e-bad8")]
KILLED.clear(); bq.kill_group = fake_kill_group
LOG.clear(); bq.DRY = True; bq.kill_leftover_agents(); bq.DRY = False
check("the stray run's group is stopped", KILLED == [p1.pid] and p1.wait(30) == -signal.SIGKILL)
check("a group with another marker is never signalled", p2.poll() is None)
p2.kill(); p2.wait(30)
_wts = g(CLONE, "worktree", "list", "--porcelain")
check("the stray run's folder and checkout are gone", not os.path.exists(d1) and d1 not in _wts)
check("an ended run's folder is gone", not os.path.exists(d2) and d2 not in _wts)
check("a record whose clone is gone: its folder is still removed", not os.path.exists(d3))
check("a sandboxed run's folder is removed as bark-agent", ["-u", bq.AGENT_USER, "rm", "-rf", "--", BOX] in SUDO and not os.path.exists(BOX))
check("the failed cleanup is finished", isinstance(_stuck, dict) and not os.path.exists(_stuck["dir"]))
check("records the runner did not write remove nothing", all(os.path.exists(os.path.join(v, "keep.txt")) for v in VICTIMS.values())
      and os.path.islink(_link) and os.path.exists(os.path.join(_other, "keep.txt")) and all(os.path.isdir(x) for x in _bad_dirs))
check("each of them is logged", logged("is not one the runner wrote; nothing was stopped or removed") == 8)
check("every record is read once and dropped", not [i for i in os.listdir(bq.P("state")) if os.path.exists(bq.P("state", i, "later-gates.run"))])
check("a second start finds nothing to do", new_name("later_gates_leftovers")() == [])
for k, v in _esaved.items(): setattr(bq, k, v)

# ---- F: back to draft under any label, except where leaving draft starts CI (bq4-010) ----
GROUP = "F"
_saved_mode = bq.ci_mode
MODE = ["two-tier"]; bq.ci_mode = lambda repo: MODE[0]
def draft_sync(id, repo, labels, status="running", mode=None):
    """A PR out of draft that carries `labels`; one label sync of an item in `status`. Returns (label, draft, ready calls)."""
    if mode: MODE[0] = mode
    if not any(x["id"] == id for x in ITEMS): ITEMS.append(row(id, repo))
    url = f"https://github.com/o/{id}/pull/3"; PRS[url] = {"labels": list(labels), "draft": False, "head": HD}
    bq.sset(id, "pr", url); bq.sset(id, "status", status); GH.clear()
    want = bq.sync_merge_label(id)
    return want, PRS[url]["draft"], [c for c in GH if c[:3] == ["gh", "pr", "ready"]]
_w, _d, _rc = draft_sync("f-plain", "r", ["needs-attention"])
check("out of draft under another label: back to draft", _w == "in-progress" and _d is True and len(_rc) == 1 and "--undo" in _rc[0])
check("the log names the case", logged("it was out of draft without ready-to-merge, bq4-010") >= 1)
_w, _d, _rc = draft_sync("f-blocked", "r", [], status="done-blocked")
check("out of draft with no label, blocked: back to draft", _w == "needs-attention" and _d is True)
_w, _d, _rc = draft_sync("f-two", "BLOOM", ["in-progress"], mode="two-tier")
check("two-tier mode (leaving draft starts no run): back to draft", _d is True and len(_rc) == 1)
_w, _d, _rc = draft_sync("f-trunk", "BLOOM", ["in-progress"], mode="trunk")
check("trunk mode, out of draft by hand: stays out (keeps its one full run)", _w == "in-progress" and _d is False and _rc == [])
_w, _d, _rc = draft_sync("f-unknown", "BLOOM", ["in-progress"], mode="unknown")
check("CI mode unknown: stays out of draft", _d is False and _rc == [])
_w, _d, _rc = draft_sync("f-trunk-ready", "BLOOM", ["ready-to-merge"], mode="trunk")
check("trunk mode, ready-to-merge taken away: back to draft as before", _d is True and len(_rc) == 1)
bq.sset("f-trunk-asked", "ci-full-sha", HD); bq.sset("f-trunk-asked", "ci-full-at", "any")
_w, _d, _rc = draft_sync("f-trunk-asked", "BLOOM", ["ready-to-merge"], mode="trunk")
check("trunk mode, the runner asked for this head's run: stays out", _d is False and _rc == [])
MODE[0] = "two-tier"
_url = "https://github.com/o/f-draft/pull/3"; ITEMS.append(row("f-draft")); PRS[_url] = {"labels": ["needs-attention"], "draft": True, "head": HD}
bq.sset("f-draft", "pr", _url); bq.sset("f-draft", "status", "running"); GH.clear(); bq.sync_merge_label("f-draft")
check("a draft PR: no ready call at all", not [c for c in GH if c[:3] == ["gh", "pr", "ready"]] and PRS[_url]["draft"] is True)
bq.ci_mode = _saved_mode

# ---- G: the note for T3 ----
GROUP = "G"
NOTE = os.path.join(ROOT, "docs", "howto.d", "queue-18-ci-state-hygiene.md")
_txt = open(NOTE, encoding="utf-8").read() if os.path.exists(NOTE) else ""
for _w in ("bqueue recheck", '"ci": "none"', "later_gates_env_tries", "later_gates_env_backoff_s", "later-gates.run", "ci-job-", "Unverified"):
    check(f"the note names {_w}", _w in _txt)

shutil.rmtree(home, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_ci_state: all probes pass")
