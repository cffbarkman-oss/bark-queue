"""queue-56-stale-pr-merge-main (T3 16 Dec 2026 14:25; Charlie t261u). Run: python3 -I tests/test_stale_pr_merge_main.py

A BLOOM PR whose full CI failed only on stale aggregate registers gets one plain merge of origin/main into its branch, once
main is no longer red, and then goes back through review and a fresh full run. A scratch BQ_HOME; every gh call goes to a
fake gh (FakeGH) that keeps the PR's labels and reads the PR head from a throwaway bare repo "origin"; git runs for real in
throwaway repos (origin, a seed clone, the item's worktree). Since queue-56b-regstale-pr-mode (T3 17 Dec 2026), the failed
full run is BLOOM #308's run 49797953425, with its gates jobs' check-all output in BLOOM's PR mode as gh printed it. For
that form hooks/regstale.py reads the PR's own diff (gh pr diff); FakeGH answers with git's diff of the probe's PR branch.
Probes:
 (1) stale-only run, main green: one merge commit (parents: the reviewed head, then origin/main) pushed, state recorded, one log
     line, full-ci withdrawn before the push, the label stays needs-attention; on the new head the reviewed-sha rule holds it
     for a fresh review and nothing at all is promoted on the old run;
 (2) a second call on the same head (GitHub still shows it) does nothing: no merge, no push, no classifier read, no log line;
 (3) a non-stale failure keeps today's needs-attention exactly (the same note as ci_full_gate); its verdict is cached per run and
     re-read when the run's jobs change (a re-run of the failed jobs);
 (4) a conflicting main: merge aborted, worktree back at the head, nothing pushed, full-ci kept, recorded once;
 (5) REGISTERS-STALE (and MAIN-RED) present: waits without touching git, logs once, then merges when the file is gone;
 (6) a merge that changes .github/: aborted, nothing pushed; so is a rename out of .github/ or a non-ASCII name under it
     (git's default listing hides both from a prefix test), and a file name that is not UTF-8 (the list cannot be read);
 (7) fail closed: dirty worktree, unknown verdict (gh error), no clean review on the head, another repo, main already in the
     branch, a full run still going, a failed push (worktree back at the head; the next loop keeps needs-attention and its
     note, though full-ci is gone);
 (8) only the runner process merges: a label sync from another process (`bqueue labels`, `bqueue secret-clear`) waits;
 (9) queue-56b, BLOOM's PR-mode form: the real output of runs 49797953425 and 50070359996 is stale-only when the PR's own
     diff leaves all five aggregates alone. It is "not" when that diff touches one (by a rename too), on a malformed line, on
     two bases or on mixed modes. The PR lookup makes read-only gh calls; a gh error there is unknown. Through the runner, a
     PR that changed an aggregate keeps today's needs-attention; an unknown lookup merges nothing and caches nothing."""
import os, sys, tempfile, importlib.util, json, shutil, subprocess, io, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqq56-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"BLOOM": {"path": os.path.join(home, "bloom"), "slug": "o/BLOOM", "trunk": "main", "check": "true"},
           "r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("Do the thing.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
rspec = importlib.util.spec_from_file_location("regstale_t", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(rspec); rspec.loader.exec_module(rs)
def no_gh(args, timeout=60): raise AssertionError("a real gh call from hooks/regstale.py: gh " + " ".join(args))
rs.gh = no_gh   # this test's copy of the hook never reaches GitHub: a probe that needs gh hands it a fake one
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def g(d, *a, ok=True):
    r = subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True)
    if ok and r.returncode: raise RuntimeError(f"git {a}: {r.stderr}")
    return r.stdout.strip()
def runlog():
    try: return open(bq.P("logs", "runner.log")).read()
    except OSError: return ""

URL, BR = "https://github.com/o/BLOOM/pull/9", "queue/q56-2026-12-16"
PLANA_YML = "on:\n  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review, labeled]\n# full-ci plan A\n"

# ---- the failed full run: BLOOM #308's run 49797953425 (gh run view --json jobs, --log-failed), gates (22)/(24) failed in check-all ----
S = lambda n, c="success": {"name": n, "status": "completed", "conclusion": c}
GATES_STEPS = [S("Set up job"), S("Run actions/checkout@v4"), S("Run npm ci"), S("Run npm run build"), S("Run npm run check", "failure"),
               S("Run actions/upload-artifact@v4"), S("Post Run actions/checkout@v4"), S("Complete job")]
RAN = [S("Set up job"), S("Run"), S("Complete job")]
def job(n, c="success", steps=None, rid=555):   # gh gives each job its URL, and that URL names the run (hooks/regstale.py run_of)
    return {"name": n, "status": "completed", "conclusion": c, "steps": RAN if steps is None else steps,
            "url": f"https://github.com/o/BLOOM/actions/runs/{rid}/job/{1000 + sum(map(ord, n))}"}
RED_JOBS = ([job("changes"), job("light", "skipped", [])] + [job(n) for n in ("build (22)", "build (24)", "unit (22)", "unit (24)", "system (22)", "system (24)")]
            + [job("gates (22)", "failure", GATES_STEPS), job("gates (24)", "failure", GATES_STEPS), job("CI result", "failure")])
# Its gates (22) step "Run npm run check" as gh run view --log printed it on 17 Dec (the day-old log came as one block per job,
# cut here to this step). Its gates (24) leg printed the same lines with other timings. BLOOM's PR mode: base ed271e19, and
# main merged two registers refreshes after it. The only change: blank lines lost their trailing space.
CHECK_308 = """\
2026-12-16T12:36:27.5299344Z ##[group]Run npm run check
2026-12-16T12:36:27.5299598Z ^[[36;1mnpm run check^[[0m
2026-12-16T12:36:27.5328389Z shell: /usr/bin/bash -e {0}
2026-12-16T12:36:27.5328608Z env:
2026-12-16T12:36:27.5328780Z   BARK_CI_TRUNK: 1
2026-12-16T12:36:27.5328960Z   BARK_PERF_RUN: 1
2026-12-16T12:36:27.5329209Z   BARK_COMMIT_SCOPE_BASE: ed271e191b6d2365f449e17cb29e20515cd36540
2026-12-16T12:36:27.5329522Z   BARK_SECRET_SCAN_EVENT: pull_request
2026-12-16T12:36:27.5329755Z   BARK_SECRET_SCAN_BEFORE:
2026-12-16T12:36:27.5329959Z ##[endgroup]
2026-12-16T12:36:27.6133725Z
2026-12-16T12:36:27.6134406Z > bark-recon@0.1.0 check
2026-12-16T12:36:27.6134760Z > node scripts/check-all.mjs
2026-12-16T12:36:27.6134912Z
2026-12-16T12:36:28.2479899Z ok   test-reporter-pinned (607ms)
2026-12-16T12:36:28.6073051Z ok   test-reporter-pinned selftests (358ms)
2026-12-16T12:36:28.6499873Z ok   lockfile integrity (42ms)
2026-12-16T12:36:31.3609371Z ok   frontier-boundary (2710ms)
2026-12-16T12:36:32.1354444Z ok   frontier gates (774ms)
2026-12-16T12:36:32.1601420Z ok   recon-decisions (24ms)
2026-12-16T12:36:40.1744118Z ok   recon-fence-sites (8013ms)
2026-12-16T12:36:40.5893894Z ok   recon-fence-sites selftests (414ms)
2026-12-16T12:36:42.7602302Z ok   compliance-sites (2170ms)
2026-12-16T12:36:43.1757559Z ok   compliance-sites selftests (415ms)
2026-12-16T12:36:43.7089652Z ok   commit scope (533ms)
2026-12-16T12:36:46.0052471Z ok   frontier boundary selftests (2296ms)
2026-12-16T12:36:46.0726034Z ok   runtime dependencies (67ms)
2026-12-16T12:36:47.6262611Z ok   licences and notices (1553ms)
2026-12-16T12:36:49.1971919Z ok   SBOM (1570ms)
2026-12-16T12:37:04.8531641Z ok   secret scan (15655ms)
2026-12-16T12:37:07.9504776Z ok   forbidden sources (3097ms)
2026-12-16T12:37:10.1267218Z ok   supply chain selftests (2176ms)
2026-12-16T12:37:10.1592520Z ok   recorded fixtures (32ms)
2026-12-16T12:37:11.1430519Z ok   recorded fixture selftests (983ms)
2026-12-16T12:37:11.4456001Z ok   observability SLO selftests (302ms)
2026-12-16T12:37:11.6895752Z ok   program drift selftests (243ms)
2026-12-16T12:37:16.1690968Z ok   perf-budgets selftests (4479ms)
2026-12-16T12:39:34.6692013Z ok   perf-budgets (138500ms)
2026-12-16T12:39:34.6692837Z perf-budgets: 0 measured breaches (report-only); machine matches calibration: false
2026-12-16T12:39:34.6693657Z perf-budgets: report dist/perf-budgets-report.synthetic.json
2026-12-16T12:39:34.7298726Z ok   claims (60ms)
2026-12-16T12:39:36.0496193Z FAIL index (1319ms)
2026-12-16T12:39:36.0497163Z package index failed (pr mode):
2026-12-16T12:39:36.0499866Z   - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests the aggregate registers stay as on ed271e191b6d2365f449e17cb29e20515cd36540 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from ed271e191b6d2365f449e17cb29e20515cd36540 and update docs/registers.d/chart.json, docs/registers.d/venues.json, docs/registers.d/web.json instead (node scripts/index.mjs writes it)
2026-12-16T12:39:36.0502376Z
2026-12-16T12:39:36.0824841Z ok   package READMEs (32ms)
2026-12-16T12:39:37.6516328Z ok   i18n catalogues (1569ms)
2026-12-16T12:39:39.2669078Z ok   i18n catalogue selftests (1615ms)
2026-12-16T12:39:39.4089486Z ok   counts (142ms)
2026-12-16T12:39:40.2786897Z ok   frontier TODO registry (869ms)
2026-12-16T12:39:41.7597978Z ok   test TODO registry (1481ms)
2026-12-16T12:39:43.8316140Z ok   test hygiene selftests (2071ms)
2026-12-16T12:39:43.8719811Z ok   history pins (40ms)
2026-12-16T12:39:44.0115134Z ok   history pins self test (139ms)
2026-12-16T12:39:44.2048749Z ok   skip record selftests (193ms)
2026-12-16T12:39:44.2439709Z ok   workspace graph (39ms)
2026-12-16T12:39:46.7468598Z ok   protected-regions (2502ms)
2026-12-16T12:39:53.1768531Z ok   audit-status (6429ms)
2026-12-16T12:39:53.2045098Z ok   R3 audit status (27ms)
2026-12-16T12:40:25.4300829Z ok   audit-regressions (32225ms)
2026-12-16T12:40:25.9681148Z ok   audit regression selftests (538ms)
2026-12-16T12:40:26.0224368Z ok   project docs (54ms)
2026-12-16T12:41:53.4759739Z ok   documentation selftests (87453ms)
2026-12-16T12:41:54.9212594Z ok   SQL migrations (1445ms)
2026-12-16T12:41:55.0185579Z ok   sql-lint selftests (97ms)
2026-12-16T12:41:56.7898003Z ok   privacy data map (1771ms)
2026-12-16T12:41:57.1670618Z ok   privacy map selftests (377ms)
2026-12-16T12:43:16.4882439Z FAIL selftest (79321ms)
2026-12-16T12:43:16.4883861Z   ok   SQL migrations rejects nonexact base-unit encoding (column amount must use NUMERIC or TEXT)
2026-12-16T12:43:16.4884947Z   ok   SQL migrations rejects column type drift (column base_units must use NUMERIC or TEXT)
2026-12-16T12:43:16.4885883Z   ok   SQL parity accepts both declared policies (no reference problems)
2026-12-16T12:43:16.4886437Z   ok   SQL parity rejects missing policy (missing table policy)
2026-12-16T12:43:16.4887265Z   ok   SQL parity rejects orphan policy (nonexistent table)
2026-12-16T12:43:16.4888145Z   ok   SQL parity rejects missing revoke (missing append-only REVOKE)
2026-12-16T12:43:16.4888866Z   ok   SQL parity rejects missing truncate trigger (missing append-only mutation triggers)
2026-12-16T12:43:16.4889660Z   ok   SQL parity rejects pass-through trigger (missing append-only mutation triggers)
2026-12-16T12:43:16.4890543Z   ok   SQL parity rejects wrong numeric precision (integer precision)
2026-12-16T12:43:16.4891123Z   ok   SQL parity rejects no primary key (PRIMARY KEY)
2026-12-16T12:43:16.4891726Z   ok   SQL parity rejects legacy number width (expected NNNN_lowercase_slug.sql)
2026-12-16T12:43:16.4892354Z   ok   SQL repository allows append (no repository problems)
2026-12-16T12:43:16.4892965Z   ok   SQL repository allows mutable snapshot update (no repository problems)
2026-12-16T12:43:16.4893598Z   ok   SQL repository ignores source comments (no repository problems)
2026-12-16T12:43:16.4894012Z   ok   SQL repository rejects direct update (append-only mutation rejected)
2026-12-16T12:43:16.4894482Z   ok   SQL repository rejects schema qualified quoted update (append-only mutation rejected)
2026-12-16T12:43:16.4894956Z   ok   SQL repository rejects upsert update (append-only mutation rejected)
2026-12-16T12:43:16.4895365Z   ok   SQL repository rejects deletion (append-only mutation rejected)
2026-12-16T12:43:16.4895753Z   ok   SQL repository rejects truncate (append-only mutation rejected)
2026-12-16T12:43:16.4896213Z   ok   SQL repository rejects SQL comment separating tokens (append-only mutation rejected)
2026-12-16T12:43:16.4896864Z   ok   SQL repository rejects merge mutation (append-only mutation rejected)
2026-12-16T12:43:16.4897314Z   ok   SQL repository rejects constant concatenation (append-only mutation rejected)
2026-12-16T12:43:16.4897916Z   FAIL the real tree does not pass: index=1 claims=0 map=0 cli=0 verify=0 counts=0 routes=0 sources=0 urls=0 frontier=0 migrations=0
2026-12-16T12:43:16.4898379Z selftest failed: 1 check(s)
2026-12-16T12:43:16.4898537Z
2026-12-16T12:43:16.6136289Z ok   map (125ms)
2026-12-16T12:43:16.6590273Z ok   calibration (45ms)
2026-12-16T12:43:16.7136294Z ok   held-out evaluation (54ms)
2026-12-16T12:43:16.7448603Z ok   AstraSol model cards (31ms)
2026-12-16T12:43:45.3348966Z ok   system tests (28589ms)
2026-12-16T12:43:46.0665009Z ok   e2e dry run (731ms)
2026-12-16T12:43:47.4593697Z FAIL unit tests (1392ms)
2026-12-16T12:43:47.4593905Z
2026-12-16T12:43:47.4594019Z > bark-recon@0.1.0 pretest
2026-12-16T12:43:47.4594298Z > node scripts/index.mjs --check
2026-12-16T12:43:47.4594451Z
2026-12-16T12:43:47.4594577Z package index failed (pr mode):
2026-12-16T12:43:47.4596368Z   - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests the aggregate registers stay as on ed271e191b6d2365f449e17cb29e20515cd36540 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from ed271e191b6d2365f449e17cb29e20515cd36540 and update docs/registers.d/chart.json, docs/registers.d/venues.json, docs/registers.d/web.json instead (node scripts/index.mjs writes it)
2026-12-16T12:43:47.4597924Z
2026-12-16T12:43:47.4858486Z ok   serve doc (26ms)
2026-12-16T12:43:47.7538621Z ok   serve self test (267ms)
2026-12-16T12:44:07.5120479Z ok   cli (19758ms)
2026-12-16T12:44:07.5518520Z ok   commands doc (39ms)
2026-12-16T12:44:11.0723579Z ok   review attack surface (3520ms)
2026-12-16T12:44:11.1054464Z ok   routes doc (33ms)
2026-12-16T12:44:11.7012017Z ok   OpenAPI contract (595ms)
2026-12-16T12:44:11.7752472Z ok   api-client-drift (73ms)
2026-12-16T12:44:12.6633603Z ok   api-client-drift selftests (888ms)
2026-12-16T12:44:12.8694586Z ok   api-docs (206ms)
2026-12-16T12:44:13.0357635Z ok   api-changelog (166ms)
2026-12-16T12:44:13.1503917Z ok   api-docs selftests (114ms)
2026-12-16T12:44:13.1796078Z ok   plan (29ms)
2026-12-16T12:44:13.2076602Z ok   blockers (28ms)
2026-12-16T12:44:13.2406323Z ok   sources (32ms)
2026-12-16T12:44:13.4204058Z ok   urls (179ms)
2026-12-16T12:44:13.6117993Z ok   findings refs (191ms)
2026-12-16T12:44:13.6393011Z ok   ranks (27ms)
2026-12-16T12:44:13.6701355Z ok   ledger refs (30ms)
2026-12-16T12:44:13.6988507Z ok   matrix (28ms)
2026-12-16T12:44:13.7338774Z ok   verification index (34ms)
2026-12-16T12:44:13.7680333Z ok   validator (34ms)
2026-12-16T12:44:13.7960150Z ok   unverified (28ms)
2026-12-16T12:44:13.7965283Z failed: index, selftest, unit tests
2026-12-16T12:44:13.8072853Z ##[error]Process completed with exit code 1.
"""
def as_job(text, leg): return "".join(f"{leg}\tRun npm run check\t{l}\n" for l in text.splitlines())
def legs(text): return as_job(text, "gates (22)") + as_job(text, "gates (24)")
STALE_LOG = legs(CHECK_308)
REAL_LOG = legs(CHECK_308.replace("Z ok   claims (60ms)", "Z FAIL claims (60ms)\n2026-12-16T12:39:34.7298727Z   - claim venue-fees has no source")
                .replace("failed: index, selftest, unit tests", "failed: index, claims, selftest, unit tests"))
# git diff --name-only --no-renames ed271e19 03b05eb3 in a BLOOM clone: the files that #308's head changed itself
OWN_308 = ["apps/web/src/screens.tsx", "apps/web/src/watchlist.synthetic.tsx", "apps/web/src/watchlist.tsx", "apps/web/test/watchlist.test.ts",
           "docs/audit/protected-changes.d/web-watchlist-screen.md", "docs/registers.d/web.json"]
def main_mode_log():   # the main-mode form, as the queue-51 main runs print it (built from the hook's own constants)
    out = []
    for leg in ("gates (22)", "gates (24)"):
        lines = ["> bark-recon@0.1.0 check", "> node scripts/check-all.mjs", "ok   claims (62ms)", "FAIL index (1359ms)",
                 "package index failed (main mode):", next(p for p in sorted(rs.AGG_PROBLEMS) if "package-index.md is stale" in p),
                 "failed: index", "##[error]Process completed with exit code 1."]
        out += [f"{leg}\tRun npm run check\t2026-12-16T13:58:0{i % 10}.1234567Z {l}" for i, l in enumerate(lines)]
    return "\n".join(out) + "\n"
check("0 fixture: run 49797953425 reads stale-only when the PR's own diff leaves all five aggregates alone",
      rs.verdict(RED_JOBS, STALE_LOG, pr_paths=OWN_308)[0] == "stale-only")
check("0 fixture: ... the claims failure is not", rs.verdict(RED_JOBS, REAL_LOG, pr_paths=OWN_308)[0] == "not")
check("0 fixture: the main-mode form still reads stale-only, with no PR lookup (no_gh raises)",
      rs.verdict(RED_JOBS, main_mode_log())[0] == "stale-only")

class R:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
class FakeGH:
    """gh for one PR whose head is origin's branch tip (or `head` when set: GitHub not caught up yet); runs and the failed log
    are set per probe. It also answers hooks/regstale.py's PR lookup: a pull_request run at the PR head, PR #9 on main, and
    gh pr diff as git's diff of that head against its merge base with origin's main (diff_rc makes it fail). Every other
    command runs for real (git), except a `git push` when the probe sets push_rc."""
    def __init__(s, origin, runs=None, jobs=None, log=STALE_LOG, labels=("full-ci",), head=None, log_rc=0, diff_rc=0):
        s.origin, s.labels, s.head, s.log, s.log_rc, s.diff_rc = origin, set(labels), head, log, log_rc, diff_rc
        s.runs = runs if runs is not None else [run(555)]
        s.jobs = jobs if jobs is not None else {"555": RED_JOBS}
        s.calls, s.push_rc, s.events, s.rs_calls = [], None, [], []
    def pr_head(s): return s.head or g(s.origin, "rev-parse", f"refs/heads/{BR}")
    def __call__(s, cmd, cwd=None, env=None, timeout=300, input=None, ci_dispatch=False):
        cmd = [str(c) for c in cmd]
        if cmd[0] == "git" and "push" in cmd and s.push_rc is not None:
            s.events.append("push"); return R(s.push_rc, "", "remote: rejected (fake)")
        if cmd[0] != "gh":
            if cmd[0] == "git": s.events.append("push" if "push" in cmd else "git " + (cmd[3] if len(cmd) > 3 and cmd[1] == "-C" else cmd[1]))
            return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
        s.calls.append(cmd); a = cmd[1:3]
        if a == ["pr", "view"]:
            return R(0, json.dumps({"state": "OPEN", "isDraft": False, "labels": [{"name": l} for l in sorted(s.labels)],
                                    "headRefOid": s.pr_head(), "mergeStateStatus": "CLEAN", "headRefName": BR, "baseRefName": "main"}))
        if a == ["pr", "list"] and "--head" in cmd:
            return R(0, json.dumps([{"number": 9, "headRefOid": s.pr_head(), "baseRefName": "main", "isCrossRepository": False}]))
        if a == ["pr", "diff"]:
            if s.diff_rc: return R(s.diff_rc, "", "HTTP 502: Bad Gateway (fake)")
            head = s.pr_head()
            return R(0, subprocess.run(["git", "-C", s.origin, "diff", g(s.origin, "merge-base", "refs/heads/main", head), head],
                                       capture_output=True, text=True).stdout)
        if a == ["pr", "edit"]:
            for i, w in enumerate(cmd):
                if w == "--add-label": s.labels.add(cmd[i + 1])
                if w == "--remove-label": s.labels.discard(cmd[i + 1]); s.events.append("remove " + cmd[i + 1])
            return R(0)
        if a == ["run", "list"]:
            want = cmd[cmd.index("--commit") + 1]
            return R(0, json.dumps([dict(x, headSha=want) for x in s.runs if x.get("_head") in (None, want)]))
        if a == ["run", "view"]:
            if "--log-failed" in cmd: return R(s.log_rc, s.log if s.log_rc == 0 else "", "" if s.log_rc == 0 else "HTTP 502")
            if "event,headSha,headBranch" in cmd: return R(0, json.dumps({"event": "pull_request", "headSha": s.pr_head(), "headBranch": BR}))
            return R(0, json.dumps({"status": "completed", "conclusion": "failure", "jobs": s.jobs.get(cmd[3], [])}))
        return R(0)
    def n_log_reads(s): return sum(1 for c in s.calls if "--log-failed" in c)
def regstale_gh(args, timeout=60):
    """The runner's own copy of hooks/regstale.py (bq.REGSTALE) asks the probe's FakeGH, never GitHub. FakeGH keeps these
    calls apart in rs_calls."""
    if not isinstance(bq.sh, FakeGH): raise AssertionError("regstale gh outside a probe: gh " + " ".join(args))
    bq.sh.rs_calls.append([str(a) for a in args])
    return bq.sh(["gh"] + list(args), timeout=timeout)
bq.REGSTALE.gh = regstale_gh
def run(rid, status="completed", concl="failure", created="2026-12-16T13:40:00Z", head=None):
    return {"databaseId": rid, "createdAt": created, "status": status, "conclusion": concl, "workflowName": "CI", "event": "pull_request", "_head": head}

def repos(name, main_files=None, branch_files=None, init_files=None):
    """origin (bare), main with one register fragment (and `init_files`), the PR branch with one commit; then main moves
    (`main_files`, the refresh PR by default; a None text deletes the file). The item's worktree is a clone on the branch at the
    reviewed head. Returns (origin, wt, head, main)."""
    base = os.path.join(home, "git", name); os.makedirs(base)
    origin, seed, wt = os.path.join(base, "origin.git"), os.path.join(base, "seed"), os.path.join(base, "wt")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
    subprocess.run(["git", "clone", "-q", origin, seed], check=True, capture_output=True)
    def commit(files, msg):
        for p, t in files.items():
            if t is None: os.remove(os.path.join(seed, p)); continue
            os.makedirs(os.path.dirname(os.path.join(seed, p)) or seed, exist_ok=True); open(os.path.join(seed, p), "w").write(t)
        g(seed, "add", "-A"); g(seed, "commit", "-q", "-m", msg)
    g(seed, "checkout", "-q", "-b", "main")
    first = {"README.md": "registers v1\n", "src/a.txt": "a\n"}; first.update(init_files or {})
    commit(first, "init"); g(seed, "push", "-q", "origin", "main")
    g(seed, "checkout", "-q", "-b", BR)
    commit(branch_files or {"src/b.txt": "pr work\n"}, "queue(q56): pr work"); g(seed, "push", "-q", "origin", BR)
    head = g(seed, "rev-parse", "HEAD")
    g(seed, "checkout", "-q", "main")
    commit(main_files or {"README.md": "registers v2 (refreshed)\n"}, "ci(docs-registers-refresh): render"); g(seed, "push", "-q", "origin", "main")
    main = g(seed, "rev-parse", "HEAD")
    subprocess.run(["git", "clone", "-q", "-b", BR, origin, wt], check=True, capture_output=True)
    return origin, wt, head, main

ITEMS = []
_real_sh = bq.sh
bq.parse_tsv = lambda f: list(ITEMS)
bq.money_item = lambda id, areas=None, head=None: True      # a full-ci PR (money/protected): ci_policy_gate -> ci_full_gate
bq.pr_changed_files = lambda id, head=None: []
bq.m10_seat_on = lambda: False
bq.ci_main_yml = lambda repo: PLANA_YML
bq.DRY = False
bq._IS_RUNNER[0] = True   # these syncs are the runner's own; probe (8) is a sync from another process
def row(id, repo="BLOOM"):
    return {"id": id, "repo": repo, "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "src/", "depends": "-",
            "commit_subject": "queue(<id>): <summary>", "title": "t", "adopt": "-", "kind": "code", "_line": 1}
def fresh(id, wt, head, repo="BLOOM", reviewed=None):
    shutil.rmtree(bq.P("state", id), ignore_errors=True)
    for k, v in (("pr", URL), ("status", "done"), ("reviewed-sha", reviewed or head), ("ci-full-sha", head), ("ci-full-at", "any"),
                 ("wt-started", wt), ("branch", BR), ("pushed-sha", head)):
        bq.sset(id, k, v)
    ITEMS[:] = [row(id, repo)]
def sync(id, gh):
    bq.sh = gh
    try: return bq.sync_merge_label(id)
    finally: bq.sh = _real_sh
def gate(id, gh, head):
    """stale_merge_gate on ci_full_gate's answer, as ci_policy_gate calls it (for the probes that need the gate alone)."""
    bq.sh = gh
    try: return bq.stale_merge_gate(id, bq.item_row(id), URL, head, *bq.ci_full_gate(id, URL, head, "t247", "plan-a"))
    finally: bq.sh = _real_sh
def origin_tip(origin): return g(origin, "rev-parse", f"refs/heads/{BR}")
def clean(wt): return g(wt, "status", "--porcelain") == ""
for f in ("MAIN-RED", "REGISTERS-STALE"):
    if os.path.exists(bq.P(f)): os.remove(bq.P(f))

# ---- (1) stale-only run, main green: one plain merge pushed; the new head goes back to review ----
origin, wt, H, M = repos("p1")
fresh("p1", wt, H)
gh = FakeGH(origin)
n0 = runlog().count("queue-56: full CI run 555")
w = sync("p1", gh)
new = origin_tip(origin)
parents = g(origin, "rev-list", "--parents", "-n", "1", new).split()
check("1 exactly one merge commit pushed: parents are the reviewed head, then origin/main", new != H and parents == [new, H, M])
check("1 the merge is plain: it only brings main's change (README.md), the PR's own file stays",
      g(origin, "diff", "--name-only", H, new) == "README.md" and g(origin, "show", f"{new}:src/b.txt") == "pr work")
check("1 the fake sees the runner's git steps (so probe 5's no-git check can really fail)", {"git fetch", "git merge", "git commit", "push"} <= set(gh.events))
check("1 the worktree is at the pushed merge and clean", g(wt, "rev-parse", "HEAD") == new and clean(wt))
check("1 the label stays needs-attention", w == "needs-attention" and "needs-attention" in gh.labels and "ready-to-merge" not in gh.labels)
check("1 state records the head, so never twice", (bq.sget("p1", "stale-merge-main") or "").startswith(H + " "))
check("1 one log line for the merge", runlog().count("queue-56: full CI run 555") == n0 + 1 and f"pushed {new[:8]}" in runlog())
check("1 full-ci is withdrawn before the push (the new head runs light CI, no full run before its review)",
      "remove full-ci" in gh.events and gh.events.index("remove full-ci") < gh.events.index("push") and "full-ci" not in gh.labels)
note1 = bq.sget("p1", "note") or ""
check("1 PR mode: the verdict read the PR's own diff once, with these four read-only gh calls",
      gh.rs_calls == [["run", "view", "555", "-R", "o/BLOOM", "--json", "event,headSha,headBranch"],
                      ["pr", "list", "-R", "o/BLOOM", "--head", BR, "--state", "open", "--json", "number,headRefOid,baseRefName,isCrossRepository"],
                      ["pr", "diff", "9", "-R", "o/BLOOM", "--color", "never"], ["pr", "view", "9", "-R", "o/BLOOM", "--json", "headRefOid,baseRefName,state"]])
check("1 PR mode: the note names it, with run 49797953425's base", "PR mode, base ed271e19" in note1)
check("1 the note keeps the full-CI failure and says what the runner did",
      f"full CI on {H[:8]} is not" in note1 and "stale aggregate registers" in note1 and f"pushed {new[:8]}" in note1)
check("1 the old run promotes nothing: reviewed-sha, ci-full-sha and pushed-sha all stay at the old head",
      bq.sget("p1", "reviewed-sha") == H and bq.sget("p1", "ci-full-sha") == H and bq.sget("p1", "pushed-sha") == H)
# the next loop: GitHub shows the merge as the PR head
gh2 = FakeGH(origin, labels=gh.labels, runs=[run(556, status="completed", concl="success", head=new)], jobs={"556": [job(n) for n in bq.CI_FULL_JOBS]})
w2 = sync("p1", gh2)
check("1 new head: needs-attention for a fresh review (by the reviewed-sha rule), never ready-to-merge, even on a green run",
      w2 == "needs-attention" and "new commits since the last review" in (bq.sget("p1", "note") or "") and "ready-to-merge" not in gh2.labels)
check("1 new head: no second merge, no full-CI request before its own review",
      origin_tip(origin) == new and "full-ci" not in gh2.labels and bq.sget("p1", "ci-full-sha") == H)
check("1 new head: a clean review of it is what the full-CI request needs", not bq.ci_request_ok("p1", new))

# ---- (2) a second call on the same head (GitHub still shows the old head) does nothing ----
gh3 = FakeGH(origin, head=H)
n1 = runlog().count("queue-56")
w3 = gate("p1", gh3, H)
check("2 same head: no merge, no push, no classifier read, no log line",
      origin_tip(origin) == new and "push" not in gh3.events and gh3.n_log_reads() == 0 and not gh3.rs_calls and runlog().count("queue-56") == n1)
check("2 same head: still needs-attention, the same note as on the first call", w3[0] == "needs-attention" and w3[1] == note1)

# ---- (3) a non-stale failure keeps today's needs-attention exactly ----
origin, wt, H, M = repos("p3")
fresh("p3", wt, H)
gh = FakeGH(origin, log=REAL_LOG)
bq.sh = gh
try: expect = bq.ci_full_gate("p3", URL, H, "t247", "plan-a")
finally: bq.sh = _real_sh
w = sync("p3", gh)
check("3 non-stale: needs-attention with exactly ci_full_gate's note", w == "needs-attention" and bq.sget("p3", "note") == expect[1] and expect[0] == "needs-attention")
check("3 non-stale: nothing merged, nothing recorded, full-ci kept",
      origin_tip(origin) == H and clean(wt) and bq.sget("p3", "stale-merge-main") is None and "full-ci" in gh.labels)
check("3 non-stale: the verdict is cached for this run", (bq.sget("p3", "stale-merge-main-verdict") or "").split(" ")[::2][:2] == ["555", "not"])
gh_b = FakeGH(origin, log=REAL_LOG); sync("p3", gh_b)
check("3 non-stale: the cached verdict is not read again", gh_b.n_log_reads() == 0 and origin_tip(origin) == H)
# a re-run of the failed jobs keeps the run id; its jobs differ, so the verdict is read again (here: now stale-only)
RERUN = [dict(j, steps=[s for s in j["steps"] if s["name"] != "Re-run"] + [S("Post Re-run")]) if j["name"].startswith("gates") else j for j in RED_JOBS]
check("3 fixture: the re-run's jobs are still stale-only for regstale", rs.verdict(RERUN, STALE_LOG, pr_paths=["src/b.txt"])[0] == "stale-only")
gh_c = FakeGH(origin, jobs={"555": RERUN}); sync("p3", gh_c)
check("3 re-run: new jobs, the verdict is read again and the merge follows", gh_c.n_log_reads() == 1 and origin_tip(origin) != H)

# ---- (4) a conflicting main: merge aborted, needs-attention kept, nothing pushed ----
origin, wt, H, M = repos("p4", main_files={"src/b.txt": "main's own b\n", "README.md": "registers v2\n"})
fresh("p4", wt, H)
gh = FakeGH(origin)
w = sync("p4", gh)
check("4 conflict: nothing pushed, worktree back at the head and clean",
      origin_tip(origin) == H and "push" not in gh.events and g(wt, "rev-parse", "HEAD") == H and clean(wt)
      and not os.path.exists(os.path.join(wt, ".git", "MERGE_HEAD")))
check("4 conflict: needs-attention kept, full-ci kept (no withdraw without a push)", w == "needs-attention" and "full-ci" in gh.labels)
n4 = bq.sget("p4", "note") or ""
check("4 conflict: the note says refused and why", "main merge was refused" in n4 and "conflicts" in n4 and "merge aborted" in n4)
check("4 conflict: recorded, so never tried again at this head", (bq.sget("p4", "stale-merge-main") or "").startswith(H + " ")
      and "refused" in runlog().split("p4: queue-56")[-1])
gh_b = FakeGH(origin); n = runlog().count("p4: queue-56"); sync("p4", gh_b)
check("4 conflict: a second loop neither merges again nor logs again",
      origin_tip(origin) == H and runlog().count("p4: queue-56") == n and g(wt, "rev-parse", "HEAD") == H)

# ---- (5) REGISTERS-STALE / MAIN-RED: waits without touching git; merges once the refresh landed ----
origin, wt, H, M = repos("p5")
fresh("p5", wt, H)
open(bq.P("REGISTERS-STALE"), "w").write("since=1797000000\n")
gh = FakeGH(origin)
n = runlog().count("p5: queue-56")
w = sync("p5", gh)
check("5 REGISTERS-STALE: waits: no merge, no fetch result, no record", origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H
      and bq.sget("p5", "stale-merge-main") is None and w == "needs-attention")
check("5 REGISTERS-STALE: no git command ran in the worktree while waiting (no fetch, merge or push)", not [e for e in gh.events if e.startswith("git ") or e == "push"])
check("5 REGISTERS-STALE: the note says it waits for the refresh", "REGISTERS-STALE" in (bq.sget("p5", "note") or "") and "stale aggregate registers" in (bq.sget("p5", "note") or ""))
sync("p5", FakeGH(origin))
check("5 REGISTERS-STALE: one log line, not one per loop", runlog().count("p5: queue-56") == n + 1)
os.remove(bq.P("REGISTERS-STALE"))
open(bq.P("MAIN-RED"), "w").write("CI abc1234 failure https://example.invalid/run\n")
bq.sh = FakeGH(origin)
try: wr = bq.stale_merge_gate("p5", bq.item_row("p5"), URL, H, "needs-attention", "full CI on x is not full")
finally: bq.sh = _real_sh
check("5 MAIN-RED: waits too (stale_merge_gate alone; ci_policy_gate already holds in-progress)", origin_tip(origin) == H
      and wr[0] == "needs-attention" and "MAIN-RED" in wr[1] and bq.sget("p5", "stale-merge-main") is None)
os.remove(bq.P("MAIN-RED"))
gh = FakeGH(origin); w = sync("p5", gh)
check("5 refresh landed (both files gone): the merge is pushed", origin_tip(origin) != H and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])

# ---- (6) a merge that changes .github/: aborted, nothing pushed ----
origin, wt, H, M = repos("p6", main_files={"README.md": "registers v2\n", ".github/workflows/ci.yml": "on: push\n"})
fresh("p6", wt, H)
gh = FakeGH(origin); w = sync("p6", gh)
check("6 .github: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H and "push" not in gh.events
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".github")))
check("6 .github: needs-attention, refused with the path named", w == "needs-attention" and ".github/workflows/ci.yml" in (bq.sget("p6", "note") or "")
      and "refused" in (bq.sget("p6", "note") or "") and "full-ci" in gh.labels)
# review round 0: by default git lists a renamed file by its new path only and C-quotes a non-ASCII path
WF = "on: push\njobs: {}\n"
origin, wt, H, M = repos("p6b", init_files={".github/workflows/x.yml": WF}, main_files={".github/workflows/x.yml": None, "ci/x.yml": WF, "README.md": "registers v2\n"})
check("6b fixture: git's default listing shows only the new path ci/x.yml, never .github/",
      sorted(g(origin, "diff", "--name-only", f"{H}...{M}").split("\n")) == ["README.md", "ci/x.yml"])
fresh("p6b", wt, H)
gh = FakeGH(origin); w = sync("p6b", gh); n6 = bq.sget("p6b", "note") or ""
check("6b rename out of .github/: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H and "push" not in gh.events
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and os.path.exists(os.path.join(wt, ".github", "workflows", "x.yml")))
check("6b rename out of .github/: needs-attention, refused, the old path named", w == "needs-attention" and "refused" in n6
      and ".github/workflows/x.yml under .github/" in n6 and "full-ci" in gh.labels)
origin, wt, H, M = repos("p6c", main_files={"README.md": "registers v2\n", ".github/workflows/prüf.yml": "on: push\n"})
check("6c fixture: git's default listing quotes the non-ASCII path (a prefix test missed it)",
      sorted(g(origin, "diff", "--name-only", f"{H}...{M}").split("\n")) == ['".github/workflows/pr\\303\\274f.yml"', "README.md"])
fresh("p6c", wt, H)
gh = FakeGH(origin); w = sync("p6c", gh); n6 = bq.sget("p6c", "note") or ""
check("6c non-ASCII name under .github/workflows/: nothing pushed, worktree back at the head and clean", origin_tip(origin) == H
      and "push" not in gh.events and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".github")))
check("6c non-ASCII name: needs-attention, refused, the path named as it is", w == "needs-attention" and "refused" in n6
      and ".github/workflows/prüf.yml under .github/" in n6 and "full-ci" in gh.labels)
# a file name that is not UTF-8 (byte 0xff): the raw list cannot be decoded, so nothing can say .github/ is untouched
origin, wt, H, M = repos("p6d", main_files={"README.md": "registers v2\n", "src/x\udcff.txt": "x\n"})
fresh("p6d", wt, H)
gh = FakeGH(origin); w = sync("p6d", gh); n6 = bq.sget("p6d", "note") or ""
check("6d a file name that is not UTF-8: the listing fails, so the merge is aborted and nothing pushed",
      origin_tip(origin) == H and "push" not in gh.events and "cannot be listed" in n6 and "merge aborted" in n6)
check("6d not UTF-8: needs-attention and refused, with the worktree back at the head", w == "needs-attention" and "refused" in n6
      and g(wt, "rev-parse", "HEAD") == H and clean(wt) and not os.path.exists(os.path.join(wt, ".git", "MERGE_HEAD")))

# ---- (7) fail closed ----
origin, wt, H, M = repos("p7a")
fresh("p7a", wt, H)
open(os.path.join(wt, "scratch.txt"), "w").write("left over\n")
gh = FakeGH(origin); w = sync("p7a", gh)
check("7 dirty worktree: refused, nothing merged or pushed, the file kept", origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H
      and os.path.exists(os.path.join(wt, "scratch.txt")) and "dirty" in (bq.sget("p7a", "note") or "") and w == "needs-attention")

origin, wt, H, M = repos("p7b")
fresh("p7b", wt, H)
gh = FakeGH(origin, log_rc=1)
bq.sh = gh
try: expect = bq.ci_full_gate("p7b", URL, H, "t247", "plan-a")
finally: bq.sh = _real_sh
w = sync("p7b", gh)
check("7 unknown verdict (gh error on the log): today's needs-attention exactly, nothing merged and nothing cached",
      w == "needs-attention" and bq.sget("p7b", "note") == expect[1] and origin_tip(origin) == H
      and bq.sget("p7b", "stale-merge-main-verdict") is None and bq.sget("p7b", "stale-merge-main") is None)

origin, wt, H, M = repos("p7c")
fresh("p7c", wt, H, reviewed="c" * 40)
w = gate("p7c", FakeGH(origin), H)
check("7 no clean review on the head: unchanged, nothing merged", origin_tip(origin) == H and "stale" not in w[1] and w[0] == "needs-attention")

origin, wt, H, M = repos("p7d")
fresh("p7d", wt, H, repo="r")
bq.sh = FakeGH(origin)
try: w = bq.stale_merge_gate("p7d", bq.item_row("p7d"), URL, H, "needs-attention", "n")
finally: bq.sh = _real_sh
check("7 not a BLOOM PR: unchanged", w == ("needs-attention", "n") and origin_tip(origin) == H)
bq.sh = FakeGH(origin)
try: w = bq.stale_merge_gate("p7d", bq.item_row("p7d"), URL, H, "in-progress", "pending")
finally: bq.sh = _real_sh
check("7 anything but needs-attention passes through", w == ("in-progress", "pending"))

origin, wt, H, M = repos("p7e")
g(wt, "fetch", "-q", "origin", "main"); g(wt, "merge", "-q", "--no-edit", "origin/main"); g(wt, "push", "-q", "origin", BR)
H = origin_tip(origin)
fresh("p7e", wt, H)
gh = FakeGH(origin); w = sync("p7e", gh)
check("7 main already in the branch: refused, nothing pushed", origin_tip(origin) == H and "already in the branch" in (bq.sget("p7e", "note") or ""))

origin, wt, H, M = repos("p7f")
fresh("p7f", wt, H)
gh = FakeGH(origin, runs=[run(555), run(554, status="in_progress", concl="", created="2026-12-16T13:30:00Z")],
            jobs={"555": RED_JOBS, "554": [dict(j, status="in_progress", conclusion="") for j in RED_JOBS]})
w = sync("p7f", gh)
check("7 another full run still going on the head: waits, and nothing is recorded", origin_tip(origin) == H and bq.sget("p7f", "stale-merge-main") is None
      and "still going" in (bq.sget("p7f", "note") or ""))

origin, wt, H, M = repos("p7g")
fresh("p7g", wt, H)
gh = FakeGH(origin); gh.push_rc = 1
w = sync("p7g", gh)
check("7 failed push: nothing on origin, worktree back at the reviewed head and clean, recorded as refused",
      origin_tip(origin) == H and g(wt, "rev-parse", "HEAD") == H and clean(wt) and "git push failed" in (bq.sget("p7g", "note") or "")
      and (bq.sget("p7g", "stale-merge-main") or "").startswith(H + " ") and w == "needs-attention")
# review round 0: full-ci was removed before the push, so the next loop must not fall to "the label is gone" (in-progress)
n7, n = bq.sget("p7g", "note"), runlog().count("p7g: queue-56")
gh_b = FakeGH(origin, labels=gh.labels); w = sync("p7g", gh_b)
check("7 failed push, next loop: still needs-attention (full-ci is gone), the same note, no merge, no comment",
      w == "needs-attention" and "full-ci" not in gh_b.labels and "needs-attention" in gh_b.labels and bq.sget("p7g", "note") == n7
      and not [e for e in gh_b.events if e.startswith("git ") or e == "push"] and not [c for c in gh_b.calls if c[1:3] == ["pr", "comment"]]
      and runlog().count("p7g: queue-56") == n and origin_tip(origin) == H)

origin, wt, H, M = repos("p7h")
fresh("p7h", wt, H)
bq.sset("p7h", "branch", "other-branch")
gh = FakeGH(origin); sync("p7h", gh)
check("7 the worktree has another branch checked out: refused", origin_tip(origin) == H and "not other-branch" in (bq.sget("p7h", "note") or ""))

# ---- (8) only the runner process merges (review round 0): `bqueue labels` in another process waits ----
origin, wt, H, M = repos("p8")
fresh("p8", wt, H)
bq._IS_RUNNER[0] = False
try: gh = FakeGH(origin); w = sync("p8", gh)
finally: bq._IS_RUNNER[0] = True
n8 = bq.sget("p8", "note") or ""
check("8 not the runner process: nothing merged or recorded, no git command, full-ci kept", origin_tip(origin) == H
      and not [e for e in gh.events if e.startswith("git ") or e == "push"] and bq.sget("p8", "stale-merge-main") is None and "full-ci" in gh.labels)
check("8 not the runner process: needs-attention, and the note says only the runner merges",
      w == "needs-attention" and "only the runner process merges" in n8 and "stale aggregate registers" in n8)
gh = FakeGH(origin); w = sync("p8", gh)
check("8 the runner's own next sync then merges and pushes once", origin_tip(origin) != H and w == "needs-attention"
      and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])

# ---- (9) queue-56b: BLOOM's PR-mode form as the real runs print it; the PR lookup; malformed lines; the CLI; the runner ----
PR_LINE = next(l.split("Z ", 1)[1] for l in CHECK_308.splitlines() if "this pull request" in l)   # "  - docs/package-index.md is stale: ..."
BASE_308, BASE_500 = "ed271e191b6d2365f449e17cb29e20515cd36540", "836fc3ac7a47778f3c8a1cfcabab96b0869b39e4"
TAIL = ("the PR's own diff leaves all five aggregate registers untouched, "
        "so the lines come from main's newer registers)")
NOTE_308 = "failed gates: index, selftest, unit tests (aggregate staleness only; BLOOM's PR mode, base ed271e19: " + TAIL
def sub(text, old, new):
    """text with every `old` replaced; `old` must be there, so a variant never reads as the real run by mistake."""
    if old not in text or old == new: raise AssertionError("fixture: no " + old[:60])
    return text.replace(old, new)
def bad_line(new): return legs(sub(CHECK_308, PR_LINE, new))   # #308's two PR-mode lines (index gate, unit tests pretest) as `new`

# (9a) run 49797953425 and each aggregate
check("9a run 49797953425 with #308's own diff: stale-only, this exact note", rs.verdict(RED_JOBS, STALE_LOG, pr_paths=OWN_308) == ("stale-only", NOTE_308))
for a in rs.AGGREGATES:
    v = rs.verdict(RED_JOBS, STALE_LOG, pr_paths=OWN_308 + [a])
    check(f"9a #308's run, the PR's own diff also changes {a}: not, the path named", v[0] == "not" and f"itself changes {a}, so" in v[1])
check("9a one path given as a plain string still counts as that path", rs.verdict(RED_JOBS, STALE_LOG, pr_paths="README.md")[0] == "not")

# (9b) run 50070359996 (branch queue/indexer-checkpoint-2026-12-15) shows all five aggregates under the index, counts and map
# headers, and in the pretest. Its gates (22) step's FAIL blocks, as gh run view --log printed them on 17 Dec; its ok lines are left out.
WIDE_500 = """\
2026-12-17T14:02:54.7121257Z FAIL index (1659ms)
2026-12-17T14:02:54.7122118Z package index failed (pr mode):
2026-12-17T14:02:54.7124447Z   - docs/research/bark-map.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/research/bark-map.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:54.7128735Z   - README.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore README.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:54.7132308Z   - docs/architecture.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/architecture.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:54.7135876Z   - docs/state-of-the-project.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/state-of-the-project.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:54.7138750Z   - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:54.7140030Z
2026-12-17T14:02:56.5836231Z FAIL counts (276ms)
2026-12-17T14:02:56.5838734Z counts failed:
2026-12-17T14:02:56.5841210Z   - docs/research/bark-map.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/research/bark-map.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:56.5843206Z   - README.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore README.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:56.5845137Z   - docs/architecture.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/architecture.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:56.5847295Z   - docs/state-of-the-project.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/state-of-the-project.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:02:56.5848264Z
2026-12-17T14:06:10.7777011Z FAIL selftest (69846ms)
2026-12-17T14:06:10.7777882Z   ok   SQL migrations rejects nonexact base-unit encoding (column amount must use NUMERIC or TEXT)
2026-12-17T14:06:10.7778743Z   ok   SQL migrations rejects column type drift (column base_units must use NUMERIC or TEXT)
2026-12-17T14:06:10.7781531Z   ok   SQL parity accepts both declared policies (no reference problems)
2026-12-17T14:06:10.7782464Z   ok   SQL parity rejects missing policy (missing table policy)
2026-12-17T14:06:10.7783445Z   ok   SQL parity rejects orphan policy (nonexistent table)
2026-12-17T14:06:10.7784007Z   ok   SQL parity rejects missing revoke (missing append-only REVOKE)
2026-12-17T14:06:10.7784659Z   ok   SQL parity rejects missing truncate trigger (missing append-only mutation triggers)
2026-12-17T14:06:10.7785385Z   ok   SQL parity rejects pass-through trigger (missing append-only mutation triggers)
2026-12-17T14:06:10.7786042Z   ok   SQL parity rejects wrong numeric precision (integer precision)
2026-12-17T14:06:10.7786611Z   ok   SQL parity rejects no primary key (PRIMARY KEY)
2026-12-17T14:06:10.7787211Z   ok   SQL parity rejects legacy number width (expected NNNN_lowercase_slug.sql)
2026-12-17T14:06:10.7787815Z   ok   SQL repository allows append (no repository problems)
2026-12-17T14:06:10.7788470Z   ok   SQL repository allows mutable snapshot update (no repository problems)
2026-12-17T14:06:10.7789125Z   ok   SQL repository ignores source comments (no repository problems)
2026-12-17T14:06:10.7789938Z   ok   SQL repository rejects direct update (append-only mutation rejected)
2026-12-17T14:06:10.7790666Z   ok   SQL repository rejects schema qualified quoted update (append-only mutation rejected)
2026-12-17T14:06:10.7791369Z   ok   SQL repository rejects upsert update (append-only mutation rejected)
2026-12-17T14:06:10.7791958Z   ok   SQL repository rejects deletion (append-only mutation rejected)
2026-12-17T14:06:10.7792545Z   ok   SQL repository rejects truncate (append-only mutation rejected)
2026-12-17T14:06:10.7793192Z   ok   SQL repository rejects SQL comment separating tokens (append-only mutation rejected)
2026-12-17T14:06:10.7793860Z   ok   SQL repository rejects merge mutation (append-only mutation rejected)
2026-12-17T14:06:10.7794527Z   ok   SQL repository rejects constant concatenation (append-only mutation rejected)
2026-12-17T14:06:10.7795389Z   FAIL the real tree does not pass: index=1 claims=0 map=1 cli=0 verify=0 counts=1 routes=0 sources=0 urls=0 frontier=0 migrations=0
2026-12-17T14:06:10.7796120Z selftest failed: 1 check(s)
2026-12-17T14:06:10.7796418Z
2026-12-17T14:06:10.9497687Z FAIL map (174ms)
2026-12-17T14:06:10.9498161Z map references failed:
2026-12-17T14:06:10.9500920Z   - docs/research/bark-map.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/research/bark-map.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:10.9502922Z
2026-12-17T14:06:37.0431224Z FAIL unit tests (1351ms)
2026-12-17T14:06:37.0431478Z
2026-12-17T14:06:37.0431579Z > bark-recon@0.1.0 pretest
2026-12-17T14:06:37.0431807Z > node scripts/index.mjs --check
2026-12-17T14:06:37.0431920Z
2026-12-17T14:06:37.0432007Z package index failed (pr mode):
2026-12-17T14:06:37.0433235Z   - docs/research/bark-map.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/research/bark-map.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:37.0435611Z   - README.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore README.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:37.0438524Z   - docs/architecture.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/architecture.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:37.0442147Z   - docs/state-of-the-project.md has stale counts: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/state-of-the-project.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:37.0445375Z   - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests the aggregate registers stay as on 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and are refreshed on main after the merge (node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from 836fc3ac7a47778f3c8a1cfcabab96b0869b39e4 and update docs/registers.d/chart.json, docs/registers.d/indexer.json, docs/registers.d/telemetry.json instead (node scripts/index.mjs writes it)
2026-12-17T14:06:37.0446834Z
2026-12-17T14:06:58.1621679Z failed: index, counts, selftest, map, unit tests
2026-12-17T14:06:58.1863147Z ##[error]Process completed with exit code 1.
"""
v = rs.verdict(RED_JOBS, legs(WIDE_500), pr_paths=["apps/web/src/x.ts"])
check("9b run 50070359996, the wide form: stale-only, with its own base", v == ("stale-only", "failed gates: counts, index, map, selftest, unit tests "
      "(aggregate staleness only; BLOOM's PR mode, base 836fc3ac: " + TAIL))
check("9b run 50070359996 when the PR's own diff changes the map page too: not", rs.verdict(RED_JOBS, legs(WIDE_500), pr_paths=["docs/research/bark-map.md"])[0] == "not")

# (9c) git's own diffs (gh pr diff prints this format) for touched_aggregates, from a throwaway repo
dr = os.path.join(home, "git", "diffs"); os.makedirs(dr)
def put(files):
    for p, t in files.items():
        f = os.path.join(dr, p)
        if t is None: os.remove(f); continue
        os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "w").write(t)
g(dr, "init", "-q", "-b", "main")
put({"README.md": "r\n", "docs/package-index.md": "p\n", "docs/architecture.md": "a\n", "docs/research/bark-map.md": "m\n",
     "notes.md": "n\n", "src/a.txt": "a\n", "x/README.md": "nested\n"})
g(dr, "add", "-A"); g(dr, "commit", "-q", "-m", "base"); B0 = g(dr, "rev-parse", "HEAD")
def diff_of(change, *opts):
    g(dr, "checkout", "-q", "-B", "case", B0); change(); g(dr, "add", "-A"); g(dr, "commit", "-q", "--allow-empty", "-m", "case")
    return subprocess.run(["git", "-C", dr, "diff"] + list(opts) + [B0, "HEAD"], capture_output=True, text=True, check=True).stdout
DIFF = {"src": diff_of(lambda: put({"src/a.txt": "a2\n"})),
        "README.md changed": diff_of(lambda: put({"README.md": "r2\n"})),
        "README.md renamed away": diff_of(lambda: g(dr, "mv", "README.md", "docs/readme-old.md")),
        "a file renamed onto the state page": diff_of(lambda: g(dr, "mv", "notes.md", "docs/state-of-the-project.md")),
        "architecture deleted": diff_of(lambda: g(dr, "rm", "-q", "docs/architecture.md")),
        "map mode change": diff_of(lambda: os.chmod(os.path.join(dr, "docs/research/bark-map.md"), 0o755)),
        "index copied": diff_of(lambda: put({"docs/package-index.copy.md": "p\n"}), "-C", "--find-copies-harder"),
        "a file in a folder named x b": diff_of(lambda: put({"x b/README.md": "odd\n"})),
        "a nested README": diff_of(lambda: put({"x/README.md": "nested 2\n"})),
        "a non-ASCII name": diff_of(lambda: put({"docs/prüf.md": "ü\n"})),
        "a header line inside a file": diff_of(lambda: put({"src/a.txt": "a\ndiff --git a/README.md b/README.md\n"}))}
WANT = {"src": set(), "README.md changed": {"README.md"}, "README.md renamed away": {"README.md"},
        "a file renamed onto the state page": {"docs/state-of-the-project.md"}, "architecture deleted": {"docs/architecture.md"},
        "map mode change": {"docs/research/bark-map.md"}, "index copied": {"docs/package-index.md"},
        "a file in a folder named x b": {"README.md"}, "a nested README": set(), "a non-ASCII name": set(), "a header line inside a file": set()}
check("9c fixture: git wrote the renames, the copy, the mode change, the odd and quoted headers and the body line as named",
      "rename from README.md" in DIFF["README.md renamed away"] and "rename to docs/state-of-the-project.md" in DIFF["a file renamed onto the state page"]
      and "copy from docs/package-index.md" in DIFF["index copied"] and "new mode 100755" in DIFF["map mode change"]
      and "diff --git a/x b/README.md b/x b/README.md" in DIFF["a file in a folder named x b"]
      and '"a/docs/pr\\303\\274f.md"' in DIFF["a non-ASCII name"] and "\n+diff --git a/README.md b/README.md\n" in DIFF["a header line inside a file"])
for k, want in WANT.items():   # a copy source and an odd name that only seems to be an aggregate count as well (stricter, never laxer)
    check(f"9c touched_aggregates, {k}: {', '.join(sorted(want)) or 'nothing'}", rs.touched_aggregates(DIFF[k]) == want)
check("9c CRLF line ends: read the same, by the new path as well",
      rs.touched_aggregates(DIFF["a file renamed onto the state page"].replace("\n", "\r\n")) == {"docs/state-of-the-project.md"}
      and rs.touched_aggregates(DIFF["src"].replace("\n", "\r\n")) == set())
check("9c an empty diff touches nothing; all the cases at once touch all five", rs.touched_aggregates("") == set()
      and rs.touched_aggregates("".join(DIFF.values())) == set(rs.AGGREGATES))

# (9d) the PR lookup, through a fake gh that answers as GitHub would: a pull_request run at PRH, PR #308 on main, and a src/ change
PRH = "5" * 40
J = lambda x: R(0, json.dumps(x))
PR308 = {"number": 308, "headRefOid": PRH, "baseRefName": "main", "isCrossRepository": False}
class Script:
    """gh for hooks/regstale.py alone. A test swaps one answer for another R, or for an exception to raise. Each call is
    recorded with its time-out."""
    def __init__(s, **over):
        s.calls = []
        s.ans = {"jobs": J({"jobs": RED_JOBS}), "log": R(0, STALE_LOG), "pr diff": R(0, DIFF["src"]),
                 "run view": J({"event": "pull_request", "headSha": PRH, "headBranch": "web-watchlist"}), "pr list": J([PR308]),
                 "pr view": J({"headRefOid": PRH, "baseRefName": "main", "state": "OPEN"})}
        s.ans.update({k.replace("_", " "): v for k, v in over.items()})
    def __call__(s, args, timeout=None):
        args = [str(a) for a in args]; s.calls.append((args, timeout))
        k = " ".join(args[:2])
        if k == "run view": k = "log" if "--log-failed" in args else "jobs" if args[-1] == "jobs" else k
        if isinstance(s.ans[k], BaseException): raise s.ans[k]
        return s.ans[k]
    def kinds(s): return [" ".join(a[:2]) for a, _ in s.calls]
def with_gh(fake, f, *a, **k):
    rs.gh = fake
    try: return f(*a, **k)
    finally: rs.gh = no_gh
def lookup(fake, log=STALE_LOG, jobs=RED_JOBS):
    """verdict() with `fake` as gh; ('raised', message) when it raises PrDiffUnknown."""
    try: return with_gh(fake, rs.verdict, jobs, log)
    except rs.PrDiffUnknown as e: return "raised", str(e)
READ_ONLY = [["run", "view", "555", "-R", "o/BLOOM", "--json", "event,headSha,headBranch"],
             ["pr", "list", "-R", "o/BLOOM", "--head", "web-watchlist", "--state", "open", "--json", "number,headRefOid,baseRefName,isCrossRepository"],
             ["pr", "diff", "308", "-R", "o/BLOOM", "--color", "never"], ["pr", "view", "308", "-R", "o/BLOOM", "--json", "headRefOid,baseRefName,state"]]
sc = Script(); v = lookup(sc)
check("9d lookup, a PR that changes src/ only: stale-only, with this exact note", v == ("stale-only", NOTE_308))
check("9d lookup: four read-only gh calls, 60 s each, for the run and the repo that the job URLs name",
      [a for a, _ in sc.calls] == READ_ONLY and [t for _, t in sc.calls] == [60] * 4)
ALL4 = ["run view", "pr list", "pr diff", "pr view"]
NOT = [("a workflow_dispatch run", {"run_view": J({"event": "workflow_dispatch", "headSha": PRH, "headBranch": "main"})}, "is not a pull_request run (workflow_dispatch)", 1),
       ("a run naming no head commit", {"run_view": J({"event": "pull_request", "headSha": "", "headBranch": "web-watchlist"})}, "names no head commit", 1),
       ("no open PR at the head of the run", {"pr_list": J([dict(PR308, headRefOid="6" * 40)])}, "0 open PRs on main at web-watchlist@55555555", 2),
       ("two open PRs at the head", {"pr_list": J([PR308, dict(PR308, number=309)])}, "2 open PRs on main at", 2),
       ("the PR is on another base", {"pr_list": J([dict(PR308, baseRefName="release")])}, "0 open PRs", 2),
       ("the PR comes from a fork", {"pr_list": J([dict(PR308, isCrossRepository=True)])}, "0 open PRs", 2),
       ("a PR number that is not a number", {"pr_list": J([dict(PR308, number="308 --web")])}, "0 open PRs", 2),
       ("GitHub refuses a diff this large (HTTP 406 error)", {"pr_diff": R(1, "", "could not find pull request diff: HTTP 406: Sorry, "
                                                                "the diff exceeded the maximum number of files (300).")}, "PR #308's diff is too large for GitHub", 3),
       ("the head moved while the diff was read", {"pr_view": J({"headRefOid": "6" * 40, "baseRefName": "main", "state": "OPEN"})}, "PR #308 changed during the diff read", 4),
       ("the PR was closed meanwhile", {"pr_view": J({"headRefOid": PRH, "baseRefName": "main", "state": "CLOSED"})}, "changed during", 4),
       ("the PR's base changed meanwhile", {"pr_view": J({"headRefOid": PRH, "baseRefName": "release", "state": "OPEN"})}, "changed during", 4),
       ("the PR itself changes README.md", {"pr_diff": R(0, DIFF["README.md changed"])}, "the PR itself changes README.md, so no main merge fixes it", 4),
       ("the PR renames README.md away", {"pr_diff": R(0, DIFF["README.md renamed away"])}, "itself changes README.md, so", 4),
       ("the PR deletes the architecture page", {"pr_diff": R(0, DIFF["architecture deleted"])}, "itself changes docs/architecture.md, so", 4)]
for title, over, words, n in NOT:
    sc = Script(**over); v = lookup(sc)
    check(f"9d lookup, {title}: not, and its calls stop there", v[0] == "not" and v[1].startswith("PR mode: ") and words in v[1] and sc.kinds() == ALL4[:n])
UNKNOWN = [("gh run view fails", {"run_view": R(1, "", "HTTP 502")}, "gh run view failed (rc 1)"),
           ("gh pr list fails", {"pr_list": R(4, "", "HTTP 401")}, "gh pr list failed (rc 4)"),
           ("gh pr diff fails", {"pr_diff": R(1, "", "HTTP 502: Bad Gateway")}, "gh pr diff failed (rc 1)"),
           ("gh pr view fails", {"pr_view": R(1, "", "HTTP 502")}, "gh pr view failed (rc 1)"),
           ("gh run view prints a web page", {"run_view": R(0, "<html>busy</html>")}, "gh run view printed no JSON dict"),
           ("gh pr list prints one object", {"pr_list": J(PR308)}, "gh pr list printed no JSON list"),
           ("gh pr diff prints something else", {"pr_diff": R(0, "<html>Sorry</html>")}, "gh pr diff printed no git diff"),
           ("gh pr diff runs out of time", {"pr_diff": subprocess.TimeoutExpired(["gh"], 60)}, "gh pr diff: TimeoutExpired"),
           ("gh is missing", {"run_view": FileNotFoundError("gh")}, "gh run view: FileNotFoundError")]
for title, over, words in UNKNOWN:
    check(f"9d lookup, {title}: unknown (PrDiffUnknown), never a verdict", lookup(Script(**over)) == ("raised", words))
sc = Script(); v = lookup(sc, log=main_mode_log())
check("9d main mode: stale-only with no gh call at all", v[0] == "stale-only" and sc.calls == [])
sc = Script(); v = with_gh(sc, rs.verdict, RED_JOBS, STALE_LOG, pr_paths=[])
check("9d pr_paths given: no gh call", v == ("stale-only", NOTE_308) and sc.calls == [])
check("9d run_of: the run that the failed gates jobs' URLs name", rs.run_of(RED_JOBS) == ("o/BLOOM", "555"))
URLS = [("a gates job without a URL", lambda j: dict(j, url=None) if j["name"] == "gates (24)" else j),
        ("the gates jobs in two runs", lambda j: dict(j, url=j["url"].replace("/runs/555/", "/runs/556/")) if j["name"] == "gates (24)" else j),
        ("a job URL on another host", lambda j: dict(j, url=j["url"].replace("github.com", "github.example")) if j["name"].startswith("gates") else j),
        ("more text after the job id", lambda j: dict(j, url=j["url"] + "/x") if j["name"].startswith("gates") else j)]
for title, f in URLS:
    jobs = [f(j) for j in RED_JOBS]; sc = Script(); v = lookup(sc, jobs=jobs)
    check(f"9d {title}: no single run, so not, and no gh call", jobs != RED_JOBS and rs.run_of(jobs) is None and v[0] == "not"
          and "do not name one run" in v[1] and sc.calls == [])

# (9e) malformed PR-mode output: not, before any gh call (the fake would answer a clean PR, so a line taken by mistake shows)
MAIN_LINE = "  - docs/package-index.md is stale" + rs._REFRESH   # BLOOM's main-mode line for the same file
MAIN_LEG = sub(sub(CHECK_308, "package index failed (pr mode):", "package index failed (main mode):"), PR_LINE, MAIN_LINE)
check("9e fixture: #308's output in main mode, alone, is stale-only", lookup(Script(), log=legs(MAIN_LEG))[0] == "stale-only")
check("9e fixture: #308's output with run 50070359996's base, alone, is stale-only",
      lookup(Script(), log=legs(sub(CHECK_308, BASE_308, BASE_500)))[0] == "stale-only")
L, T = PR_LINE, "\n2026-12-16T12:39:36.0500000Z "
LINE = "gates (22): index: not PR-mode aggregate staleness: "   # the reason each malformed line gets (its first bad line follows)
ONCE = "gates (22): index: PR-mode header missing or repeated"
MALFORMED = [("one line, two bases", bad_line(sub(L, "from " + BASE_308, "from " + BASE_500)), LINE + "- docs/package-index.md is stale"),
             ("Restore names another aggregate", bad_line(sub(L, "Restore docs/package-index.md's", "Restore README.md's")), LINE + "- docs/package-index.md"),
             ("a label BLOOM never gives that file", bad_line(sub(L, "package-index.md is stale:", "package-index.md has stale counts:")),
              LINE + "- docs/package-index.md has stale counts:"),
             ("a path that is not an aggregate", bad_line(sub(L, "docs/package-index.md", "docs/package-list.md")), LINE + "- docs/package-list.md"),
             ("a base one hex digit short", bad_line(sub(L, BASE_308, BASE_308[:39])), LINE + "- docs/package-index.md"),
             ("an upper-case base", bad_line(sub(L, BASE_308, BASE_308.upper())), LINE + "- docs/package-index.md"),
             ("text after the end of the line", bad_line(L + " (and more)"), LINE + "- docs/package-index.md"),
             ("a fragment name with a space", bad_line(sub(L, "registers.d/web.json", "registers.d/web app.json")), LINE + "- docs/package-index.md"),
             ("the placeholder next to a real fragment", bad_line(sub(L, "update docs/", "update docs/registers.d/<package directory>.json, docs/")),
              LINE + "- docs/package-index.md"),
             ("three leading spaces", bad_line(" " + L), LINE + "- docs/package-index.md"),
             ("another problem line under the header", bad_line(L + T + "  - docs/registers.d/web.json is not valid JSON"),
              LINE + "- docs/registers.d/web.json is not valid JSON"),
             ("a main-mode line next to it", bad_line(L + T + MAIN_LINE), LINE + "- docs/package-index.md is stale; run node scripts/index.mjs"),
             ("the main-mode header above the line", legs(sub(CHECK_308, "package index failed (pr mode):", "package index failed (main mode):")),
              LINE + "package index failed (main mode):"),
             ("the header with no problem line", legs("".join(l + "\n" for l in CHECK_308.splitlines() if L not in l)), "gates (22): index: no problem listed"),
             ("the header twice", legs(sub(CHECK_308, "package index failed (pr mode):", "package index failed (pr mode):" + T + "package index failed (pr mode):")), ONCE),
             ("the line without its header, as a cut-off tail", legs("".join(l + "\n" for l in CHECK_308.splitlines() if not l.endswith("(pr mode):"))), ONCE),
             ("main mode in one leg, PR mode in the other", as_job(CHECK_308, "gates (22)") + as_job(MAIN_LEG, "gates (24)"),
              "the gates mix BLOOM's main-mode and PR-mode forms"),
             ("the two legs name two bases", as_job(CHECK_308, "gates (22)") + as_job(sub(CHECK_308, BASE_308, BASE_500), "gates (24)"),
              "PR mode: the lines name more than one base (836fc3ac/ed271e19)")]
for title, log, why in MALFORMED:
    sc = Script(); v = lookup(sc, log=log)
    check(f"9e malformed, {title}: not, for that reason, before any gh call", log != STALE_LOG and v[0] == "not" and v[1].startswith(why) and sc.calls == [])

# (9f) the script itself: python3 hooks/regstale.py <repo> <run id>
def cli(fake):
    out = io.StringIO()
    with contextlib.redirect_stdout(out): rc = with_gh(fake, rs.main, ["regstale", "o/BLOOM", "555"])
    return rc, out.getvalue().strip()
sc = Script(); rc, out = cli(sc)
check("9f CLI, a clean PR: rc 0, stale-only and the same note as verdict()", (rc, out) == (0, "stale-only " + NOTE_308))
check("9f CLI: its own two reads keep 120 s and 300 s, then the lookup's four calls take 60 s",
      [(" ".join(a[:2]), t) for a, t in sc.calls] == [("run view", 120), ("run view", 300)] + [(k, 60) for k in ALL4])
check("9f CLI, gh pr diff fails: rc 1, unknown", cli(Script(pr_diff=R(1, "", "HTTP 502"))) == (1, "unknown PR mode: gh pr diff failed (rc 1)"))
check("9f CLI, the PR changes README.md: rc 1, not", cli(Script(pr_diff=R(0, DIFF["README.md changed"])))
      == (1, "not PR mode: the PR itself changes README.md, so no main merge fixes it"))
check("9f CLI, gh times out on the jobs: rc 1, unknown", cli(Script(jobs=subprocess.TimeoutExpired(["gh"], 120))) == (1, "unknown gh error: TimeoutExpired"))

# (9g) through the runner (FakeGH answers the lookup with git's diff of the probe's PR branch)
def full_gate_note(id, gh, head):
    bq.sh = gh
    try: return bq.ci_full_gate(id, URL, head, "t247", "plan-a")
    finally: bq.sh = _real_sh
def cached(id): return (bq.sget(id, "stale-merge-main-verdict") or "").split(" ", 3)[2:]
origin, wt, H, M = repos("p9a", branch_files={"src/b.txt": "pr work\n", "docs/package-index.md": "rows the PR wrote itself\n"})
fresh("p9a", wt, H)
gh = FakeGH(origin); expect = full_gate_note("p9a", gh, H); w = sync("p9a", gh)
check("9g the PR changed docs/package-index.md itself: needs-attention with exactly ci_full_gate's note, nothing merged",
      w == expect[0] == "needs-attention" and bq.sget("p9a", "note") == expect[1] and origin_tip(origin) == H and clean(wt)
      and bq.sget("p9a", "stale-merge-main") is None and "full-ci" in gh.labels and len(gh.rs_calls) == 4)
check("9g the verdict for that run is cached as not, naming the file", cached("p9a") == ["not", "PR mode: the PR itself changes docs/package-index.md, so no main merge fixes it"])
origin, wt, H, M = repos("p9b", branch_files={"README.md": None, "docs/readme-old.md": "registers v1\n"})
check("9g fixture: git's default listing of #9's own diff shows only the new path", g(origin, "diff", "--name-only", f"main...{H}") == "docs/readme-old.md")
fresh("p9b", wt, H)
gh = FakeGH(origin); expect = full_gate_note("p9b", gh, H); w = sync("p9b", gh)
check("9g the PR renamed README.md away: needs-attention, ci_full_gate's note, nothing merged, cached as not",
      w == "needs-attention" and bq.sget("p9b", "note") == expect[1] and origin_tip(origin) == H and cached("p9b")[:1] == ["not"]
      and "itself changes README.md," in cached("p9b")[1])
origin, wt, H, M = repos("p9c")
fresh("p9c", wt, H)
gh = FakeGH(origin, diff_rc=1); expect = full_gate_note("p9c", gh, H); w = sync("p9c", gh)
check("9g gh pr diff fails: needs-attention, ci_full_gate's note; nothing merged, recorded or cached",
      w == "needs-attention" and bq.sget("p9c", "note") == expect[1] and origin_tip(origin) == H and gh.rs_calls[-1][:2] == ["pr", "diff"]
      and bq.sget("p9c", "stale-merge-main-verdict") is None and bq.sget("p9c", "stale-merge-main") is None)
gh = FakeGH(origin); w = sync("p9c", gh)
check("9g then the next loop reads the diff again and merges main once", w == "needs-attention" and len(gh.rs_calls) == 4
      and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])
origin, wt, H, M = repos("p9d")
fresh("p9d", wt, H)
gh = FakeGH(origin, log=MALFORMED[-1][1]); w = sync("p9d", gh)
check("9g malformed lines (two bases): needs-attention, nothing merged, no lookup, and cached as not",
      w == "needs-attention" and origin_tip(origin) == H and gh.rs_calls == [] and cached("p9d")[:1] == ["not"] and "more than one base" in cached("p9d")[1])
origin, wt, H, M = repos("p9e")
fresh("p9e", wt, H)
gh = FakeGH(origin, log=main_mode_log()); w = sync("p9e", gh)
check("9g main mode: merged once with no lookup at all", gh.rs_calls == [] and g(origin, "rev-list", "--parents", "-n", "1", origin_tip(origin)).split()[1:] == [H, M])

shutil.rmtree(home, ignore_errors=True)
print("test_stale_pr_merge_main: " + ("FAIL: " + ", ".join(fails) if fails else "all probes pass")); sys.exit(1 if fails else 0)
