"""queue-51 (Charlie t253u, 16 Dec 2026): register staleness on BLOOM main is not a red main.

After BLOOM #283 (docs-registers-conflict-free: per-package register fragments) a pull request commits only its packages'
fragments (docs/registers.d/<pkg>.json). On main the gates still require the five aggregate registers to equal the rendering of
the fragments, so every merge that adds tests leaves main's CI red until a ci(docs-registers-refresh) pull request lands.
hooks/main-watch.sh asks this module (and then hooks/registers-stale.sh, which re-renders the aggregates at that commit and
re-runs the gates locally; that local run is the authority) whether a red CI run on main is exactly that.

queue-51b (T3, 16 Dec 2026; main 160a0bed, run 49713948386): a pure aggregate staleness fails up to five check-all gates,
index, counts, map, selftest and unit tests, in both gates legs. Each one is accepted only when every detail line check-all
printed for it is one of the aggregate staleness forms below (see docs/howto.d/queue-51-registers-stale.md):
  index        "package index failed (main mode):" then only aggregate problems
  counts       "counts failed:" then only aggregate problems
  map          "map references failed:" then only aggregate problems
  unit tests   npm's "> <pkg> pretest" / "> node scripts/index.mjs --check", then the index form (the tests never started)
  selftest     passing "  ok   " mutation lines, one "  FAIL the real tree does not pass: ..." line that is nonzero only in
               index, map and/or counts, and "selftest failed: 1 check(s)" (so no mutation failed, even one cut off by
               check-all's 25-line tail)
The gate names come only from check-all's final per-job line, the one that is "failed: a, b" right after the timestamp (not
selftest's "selftest failed: 1 check(s)").

queue-51c (T3 review t3rev-bq36): the steps of each failed gates job (gh run view --json jobs) must show exactly one failed
step, "Run npm run check", and every other step that is not a "Post ..." step must have passed (a later if: always() step that
failed, or a step the failure skipped, is work CI never proved). In the log, before the first gate line only the runner's
"##[group]Run ..." echo of the step and npm's "> <pkg> check" / "> node scripts/check-all.mjs" lines may appear, and after the
final line only the runner's own "##[error]Process completed with exit code N." line.

queue-56b (T3 17 Dec 2026, the reviewer's proposal on bark-queue #42): a pull request run checks the registers in BLOOM's PR
mode, so its lines differ from the main-mode forms above. The PR-mode index header is "package index failed (pr mode):"
(scripts/index.mjs:317). Under it, and under the counts and map headers, BLOOM prints one line per aggregate whose generated
parts differ from the PR's base commit: "  - <aggregate> <label>: this pull request changes a generated part, but ... stay as on
<base> ...". Each line is matched in full (PR_PROBLEM_RE). The same line comes from two causes. Main may have refreshed the
aggregates after <base>, which a main merge fixes. Or the PR changed them itself, which a main merge does not fix. So a PR-mode
run is stale-only only when the PR's own diff leaves all five aggregates untouched. verdict() reads that diff itself with
read-only gh calls (pr_own_aggregates), so the runner and this script agree. A run mixing both modes, or naming two bases, is
"not"; so is a run that is not a pull_request run, or a PR that cannot be found at the run's head. See
docs/howto.d/queue-56b-regstale-pr-mode.md.

ci-30 (Charlie, 25 Dec 2026): BLOOM runs the gates in jobs named "shards (<node>, <shard>)", and gates (22)/(24) judge their
results in the same step, "Run npm run check", with the output of one check-all. A shard with a failed gate is red too. So a
failed shard job is accepted when its gate step is the only step that failed (shard_steps_reason) and the gates job of its Node
version failed as well. That gates job still decides: it must show only aggregate staleness, and it fails every gate of a
shard that left no result, which is not staleness. See docs/howto.d/ci-30-regstale-gate-shards.md.

Fails closed: any other failed job or step, failed gate, detail line, missing or repeated final line, or a gh error is "not".
A gh error while reading the PR's own diff raises PrDiffUnknown instead (the script prints "unknown"; the runner asks again).
"""
import json, re, subprocess, sys

AGGREGATES = ("README.md", "docs/package-index.md", "docs/architecture.md", "docs/state-of-the-project.md",
              "docs/research/bark-map.md")   # BLOOM scripts/counts.mjs AGGREGATE_REGISTERS
STALE_GATES = frozenset({"index", "counts", "map", "selftest", "unit tests"})
SELFTEST_STALE_KEYS = frozenset({"index", "map", "counts"})
ALLOWED_FAILED_JOB_RE = re.compile(r"^(gates \((22|24)\)|CI result)$")
# ci-30: known gate shards from BLOOM scripts/gate-shards.mjs. Only shards that own a gate in STALE_GATES can fail
# solely from aggregate register staleness; audit, cli, perf, or any unknown shard name never can.
SHARD_JOB_RE = re.compile(r"^shards \((22|24), ([a-z][a-z0-9-]*)\)$")
STALE_SHARD_GATES = {
    "pool": frozenset({"index", "counts", "map"}),
    "selftest": frozenset({"selftest"}),
    "unit-1": frozenset({"unit tests"}),
    "unit-2": frozenset({"unit tests"}),
    "unit-3": frozenset({"unit tests"}),
    "unit-4": frozenset({"unit tests"}),
}
OK_CONCLUSIONS = ("success", "skipped", "neutral")
LEGACY_SKIP_OK_JOBS = frozenset({"light"})             # legacy ci-07 non-sharded runs skip light
SHARDED_FULL_SKIP_OK_JOBS = frozenset({"matrix.check"})  # ci-30 full sharded runs skip matrix.check only
HEAVY_SHARD_SKIP_OK_JOBS = frozenset({"matrix.check", "unit", "system"})  # ci-30 heavy PR runs skip these three
_HEAVY_SHARDS = ("unit-1", "unit-2", "unit-3", "unit-4", "selftest", "audit", "cli", "pool")
_FULL_SHARDS = _HEAVY_SHARDS + ("perf",)
EXPECTED_FULL_JOBS = frozenset(
    {"changes", "matrix.check", "build (22)", "build (24)", "unit (22)", "unit (24)",
     "system (22)", "system (24)", "gates (22)", "gates (24)", "CI result"} |
    {f"shards ({n}, {s})" for n in ("22", "24") for s in _FULL_SHARDS}
)
EXPECTED_HEAVY_JOBS = frozenset(
    {"changes", "matrix.check", "build (22)", "build (24)", "unit", "system",
     "gates (22)", "gates (24)", "CI result"} |
    {f"shards (22, {s})" for s in _HEAVY_SHARDS}
)

_TS = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z(?: |$)")   # gh --log-failed: a timestamp, one space
FINAL_LINE_RE = re.compile(r"^failed: (\S.*?)\s*$")                       # check-all's last stderr line, nothing before it
GATE_LINE_RE = re.compile(r"^(ok   |FAIL )(\S.*) \(\d+ms\)$")              # check-all's per-gate status line
_REFRESH = "; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs"
AGG_PROBLEMS = frozenset(["  - %s has stale counts; run node scripts/counts.mjs --write" % a for a in AGGREGATES] + [
    "  - docs/package-index.md is stale" + _REFRESH, "  - README.md package table is stale" + _REFRESH])
HEADERS = {"index": "package index failed (main mode):", "counts": "counts failed:", "map": "map references failed:"}
PRETEST_RE = re.compile(r"^> [\w@./-]+@[\w.+-]+ pretest$")
REAL_TREE_RE = re.compile(r"^  FAIL the real tree does not pass: (\w+=\d+(?: \w+=\d+)*)$")
SELFTEST_OK_RE = re.compile(r"^  ok   \S")
PERF_RE = re.compile(r"^perf-budgets: ")   # check-all prints perf-budgets' report after its ok line
CHECK_STEP = "Run npm run check"           # the gates job step that runs check-all (run 49713948386: step 9)
NPM_PREAMBLE_RE = re.compile(r"^> (?:[\w@./-]+@[\w.+-]+ check|node scripts/check-all\.mjs)$")
# queue-63 (T3 18 Dec 2026, run 50278360075): a pooled check-all run (BLOOM ci-21) writes one stderr note naming the gate start
# order before the first gate. BLOOM scripts/check-all.mjs builds it in startOrder, previousSummary and recordedGateTimes
# (lines 338-407 on main 24f66d1b) and writes it at line 518. START_ORDER_RE is exactly the set of notes its command line
# prints: it reads only dist/gate-summary.json (never the synthetic summary), an unreadable file names its Node error code (or
# "error"), and the longest-first form has at least one timed gate. gate_blocks accepts at most one such note, and only before
# the first gate.
_SUMMARY = r"dist/gate-summary\.json"
_NO_TIMES = (r"no previous " + _SUMMARY + r"|no selected pool-safe gate has a time in " + _SUMMARY +
             r"|previous " + _SUMMARY + r" (?:is oversized or not a regular file|is unreadable \((?:[A-Z][A-Z0-9_]*|error)\)"
             r"|is not JSON|does not match the gate summary schema)")
START_ORDER_RE = re.compile(r"^start order: (?:manifest order \((?:" + _NO_TIMES + r")\)|pool-safe longest first by "
                            + _SUMMARY + r" \([1-9][0-9]* of [1-9][0-9]* timed\), exclusive last)$")
PROCESS_DONE_RE = re.compile(r"^##\[error\]Process completed with exit code \d+\.$")

# queue-56b: BLOOM's PR-mode forms. Each aggregate has the labels BLOOM gives it: scripts/index.mjs pullRequestIndexProblems
# ("is stale", "package table is stale") and scripts/counts.mjs updateCounts ("has stale counts").
PR_HEADERS = {"index": "package index failed (pr mode):", "counts": HEADERS["counts"], "map": HEADERS["map"]}
PR_LABELS = {"README.md": ("package table is stale", "has stale counts"), "docs/package-index.md": ("is stale",),
             "docs/architecture.md": ("has stale counts",), "docs/state-of-the-project.md": ("has stale counts",),
             "docs/research/bark-map.md": ("has stale counts",)}
_AGG_RE = "|".join(re.escape(a) for a in AGGREGATES)
_FRAGMENT_RE = r"docs/registers\.d/[A-Za-z0-9._-]+\.json"
# BLOOM scripts/counts.mjs pullRequestPartProblems: accept both the historical per-PR fragment wording
# ("are refreshed on main after the merge ... and update docs/registers.d/...") and the current nightly wording
# ("are refreshed nightly on main ... (no per-PR docs/registers.d/*.json commit is needed)").
_PR_PREFIX = (r"^  - (" + _AGG_RE + r") (is stale|package table is stale|has stale counts): "
              r"this pull request changes a generated part, but on pull requests the aggregate registers stay as on "
              r"([0-9a-f]{40}) and are refreshed ")
PR_PROBLEM_LEGACY_RE = re.compile(
    _PR_PREFIX + r"on main after the merge "
    r"\(node scripts/registers-refresh\.mjs\)\. Restore (" + _AGG_RE + r")'s generated parts from ([0-9a-f]{40}) and update "
    r"(docs/registers\.d/<package directory>\.json|" + _FRAGMENT_RE + r"(?:, " + _FRAGMENT_RE + r")*) "
    r"instead \(node scripts/index\.mjs writes it\)$")
PR_PROBLEM_NIGHTLY_RE = re.compile(
    _PR_PREFIX + r"nightly on main "
    r"\(node scripts/registers-refresh\.mjs\)\. Restore (" + _AGG_RE + r")'s generated parts from ([0-9a-f]{40}) "
    r"\(no per-PR docs/registers\.d/\*\.json commit is needed\)$")
PR_PROBLEM_RES = (PR_PROBLEM_NIGHTLY_RE, PR_PROBLEM_LEGACY_RE)
RUN_JOB_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/actions/runs/(\d+)/job/\d+$")
PR_BASE = "main"        # a PR-mode run counts only for an open PR on BLOOM's trunk (the runner merges main into such PRs only)
GH_TIMEOUT_S = 60       # each read-only gh call of the PR lookup
TOO_LARGE_RE = re.compile(r"HTTP 406|too_large|maximum number of files|diff exceeded", re.I)   # as bqlib/github.py reads it


def _ci_result_text(jobs, log_text=""):
    """Collect CI result step names and any CI result failed-log lines for tier-consistency checks."""
    parts = []
    for j in jobs:
        if j.get("name") == "CI result" and isinstance(j.get("steps"), list):
            for st in j["steps"]:
                if isinstance(st, dict): parts.append(str(st.get("name", "")))
    if log_text:
        for line in log_text.splitlines():
            if line.startswith("CI result	"): parts.append(line)
    return "\n".join(parts)


# Any mention of shards in the evaluator's command or output ("shards=...", "shards: ...", "CI result: no result given for
# shards", ...), and any trace of BLOOM's gate-shards runner in a job, step or log line, read without colour codes.
SHARDED_EVAL_RE = re.compile(r"\bshards\b")
SHARD_LOG_RE = re.compile(
    r"^shards(?: \(|\t)|gate-shards\.mjs|gate-shard\.json|gate-shard-node-|dist/gate-shard|gate-shards merge|test-shards\.mjs|"
    r"gate shard (?:runner|\S+ \(Node )|unknown gate shard|BARK_TEST_SHARD|from shard unit-\d+ of |no shard ran this gate|"
    r"the unit test parts do not add up|the result belongs to another|this shard's gates|a gate result does not match the schema|"
    r"the result synthetic flag does not match|the result has an invalid revision or run id|invalid or missing GITHUB_(?:SHA|RUN_ID)", re.M)


def _shard_evidence(jobs, log_text=""):
    """True when a run without shard jobs still shows that it was a sharded run."""
    if SHARDED_EVAL_RE.search(_ANSI_RE.sub("", _ci_result_text(jobs, log_text))): return True
    if SHARD_LOG_RE.search(_ANSI_RE.sub("", log_text or "")): return True
    for j in jobs:
        n = _ANSI_RE.sub("", str(j.get("name", "")))
        if n == "shards" or n.startswith("shards (") or n == "matrix.check" or SHARD_LOG_RE.search(n): return True
        steps = j.get("steps")
        if isinstance(steps, list) and any(isinstance(st, dict) and SHARD_LOG_RE.search(_ANSI_RE.sub("", str(st.get("name", "")))) for st in steps):
            return True
    return False


def _allowed_skips(jobs, log_text=""):
    """Positive inventory allowlist: returns (skip_ok_jobs, '') for legacy, exact 29-job ci-30 full, or exact 17-job
    ci-30 heavy runs with consistent CI result tier evidence; else (None, why)."""
    names = [str(j.get("name", "")) for j in jobs]
    name_set = frozenset(names)
    has_shards = any(SHARD_JOB_RE.match(n) for n in names)
    if not has_shards:
        if _shard_evidence(jobs, log_text):
            return None, "the run shows gate shards, but it has no shard jobs"
        return LEGACY_SKIP_OK_JOBS, ""
    if len(names) != len(set(names)):
        return None, "duplicate job names in run inventory"
    ci_txt = _ci_result_text(jobs, log_text)
    if name_set == EXPECTED_FULL_JOBS:
        for bad_tok in ("tier=light", "tier=heavy", "unit=skipped", "system=skipped"):
            if bad_tok in ci_txt:
                return None, "full sharded run contradicts CI result (" + bad_tok + ")"
        return SHARDED_FULL_SKIP_OK_JOBS, ""
    if name_set == EXPECTED_HEAVY_JOBS:
        if any(j.get("name") == "gates (24)" and j.get("conclusion") == "failure" for j in jobs):
            return None, "heavy sharded run has failing gates (24) without Node 24 shards"
        for bad_tok in ("tier=full", "tier=light"):
            if bad_tok in ci_txt:
                return None, "heavy sharded run contradicts CI result (" + bad_tok + ")"
        return HEAVY_SHARD_SKIP_OK_JOBS, ""
    return None, "unexpected sharded job inventory"


CI_RESULT_STEP_RE = re.compile(
    r"^Run node scripts/ci-tier\.mjs --result tier=([a-z]*) changes=([a-z]*) light=([a-z]*) build=([a-z]*) "
    r"unit=([a-z]*) system=([a-z]*) shards=([a-z]*) gates=([a-z]*)$")


_ANSI_RE = re.compile(r"(?:\x1b|\^\[)\[[0-9;]*m")   # gh prints the runner's colour codes as the text ^[
_ENV_LINE_RE = re.compile(r"^  [A-Za-z_][A-Za-z0-9_]*:( .*)?$")
CI_RESULT_DONE = "##[error]Process completed with exit code 1."   # BLOOM ci-tier.mjs exits 1 on a failed result


def _ci_result_log_reason(jobs, tier, declared, log_text, step_name):
    """'' when the failed CI result log is exactly BLOOM evaluateResult() output for the declared results, and that
    output is only the stale gates/shards failure. Diagnostics are `key: value` (stdout) and `CI result: ...` (stderr);
    the two streams interleave, so each is checked in its own order. Every line must belong to the failed evaluate
    step, open with the runner's echo of that command and end with one exit-code-1 completion. A missing log, a
    contradictory, missing or duplicate diagnostic, an evaluator fault, or a module-load failure is rejected."""
    lines = []
    for raw in (log_text or "").splitlines():
        if not raw.startswith("CI result\t"):
            continue
        parts = raw.split("\t", 2)
        if len(parts) < 3:
            return "CI result log line is not '<job>\\t<step>\\t<text>'"
        if parts[1] != step_name:
            return "CI result log line belongs to another step: " + parts[1][:80]
        lines.append(_TS.sub("", parts[2], count=1).lstrip("\ufeff").rstrip())
    if not lines:
        return "CI result log is missing, so the evaluator output cannot be checked"
    command = step_name[len("Run "):]
    if lines[0] != "##[group]" + step_name:
        return "CI result log does not open with the runner's echo of its evaluate step"
    if len(lines) < 4 or _ANSI_RE.sub("", lines[1]) != command:
        return "CI result runner echo does not repeat the evaluate command"
    if not lines[2].startswith("shell: "):
        return "CI result runner echo has no shell line"
    i = 3
    if lines[i] == "env:":
        i += 1
        while i < len(lines) and _ENV_LINE_RE.match(lines[i]):
            i += 1
    if i >= len(lines) or lines[i] != "##[endgroup]":
        return "CI result runner echo does not end where expected"
    if lines[-1] != CI_RESULT_DONE:
        return "CI result log does not end with the evaluator's exit code 1"
    body = lines[i + 1:-1]
    shard_failed = declared.get("shards") == "failure"
    want_out = [
        "tier: " + tier,
        "changes: success",
        "light: skipped",
        "build: success",
        "unit: " + ("success" if tier == "full" else "skipped"),
        "system: " + ("success" if tier == "full" else "skipped"),
        "shards: " + ("failure" if shard_failed else "success"),
        "gates: failure",
        "CI result: FAIL",
    ]
    if shard_failed:
        want_err = ["CI result: shards failure", "CI result: gates failure",
                    "CI result: shards is required for the " + tier + " tier but is failure",
                    "CI result: gates is required for the " + tier + " tier but is failure"]
    else:
        want_err = ["CI result: gates failure",
                    "CI result: gates is required for the " + tier + " tier but is failure"]
    got_err = [l for l in body if l.startswith("CI result: ") and l != "CI result: FAIL"]
    got_out = [l for l in body if not (l.startswith("CI result: ") and l != "CI result: FAIL")]
    if got_out != want_out or got_err != want_err:
        return "CI result log does not match the stale-only evaluator output: " + " | ".join(body)[:240]
    printed = dict(l.split(": ", 1) for l in want_out[:-1])
    mismatch = [k for k in ("tier", "changes", "light", "build", "unit", "system", "shards", "gates")
                if printed.get(k) != (declared.get(k) or "(none)")]
    if mismatch:
        return "CI result log contradicts the evaluate step declaration: " + ", ".join(mismatch)
    return ""


def _ci_result_reason(jobs, tier, log_text=""):
    """'' when the failed CI result job failed only in its completed evaluate step, every other step including Post
    steps completed without failure, that step's declared results match the observed inventory for this tier, and the
    evaluator log is exactly the stale-only evaluateResult() output. Else why not."""
    job = next((j for j in jobs if j.get("name") == "CI result"), None)
    if job is None: return "sharded run is missing CI result job"
    if job.get("conclusion") != "failure": return "CI result did not fail although a gates job failed"
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps): return "CI result steps not readable"
    evals = [s for s in steps if CI_RESULT_STEP_RE.match(str(s.get("name", "")))]
    if len(evals) != 1: return "CI result has no single evaluate step"
    if evals[0].get("status") != "completed" or evals[0].get("conclusion") != "failure":
        return "CI result evaluate step did not complete as a failure"
    failed = [str(s.get("name", "?")) for s in steps if s.get("conclusion") == "failure"]
    if len(failed) != 1 or failed[0] != str(evals[0].get("name", "")):
        return "CI result failed steps are " + (", ".join(failed) or "none") + ", not only its evaluate step"
    bad = [str(s.get("name", "?")) + " " + str(s.get("conclusion")) for s in steps
           if s is not evals[0] and (s.get("status") != "completed" or
                                     (s.get("conclusion") != "success" and not (
                                         str(s.get("name", "")).startswith("Post ") and s.get("conclusion") == "skipped")))]
    if bad: return "CI result failed outside its evaluate step: " + ", ".join(bad)[:200]
    m = CI_RESULT_STEP_RE.match(str(evals[0].get("name", "")))
    got = dict(zip(("tier", "changes", "light", "build", "unit", "system", "shards", "gates"), m.groups()))
    shard_failed = any(j.get("conclusion") == "failure" and SHARD_JOB_RE.match(str(j.get("name", ""))) for j in jobs)
    want = {"tier": tier, "changes": "success", "light": "skipped", "build": "success", "gates": "failure",
            "shards": "failure" if shard_failed else "success",
            "unit": "success" if tier == "full" else "skipped", "system": "success" if tier == "full" else "skipped"}
    diff = [k + "=" + (got[k] or "(none)") + " (expected " + want[k] + ")" for k in want if got[k] != want[k]]
    if diff: return "CI result declares " + ", ".join(diff)
    return _ci_result_log_reason(jobs, tier, got, log_text, str(evals[0].get("name", "")))


def _sharded_steps_reason(jobs, tier):
    """'' when the step results of a sharded run agree with their jobs: every job and step completed, a successful or
    skipped job has only successful or skipped steps, a failed job has one completed failed step and otherwise only
    successful or skipped ones, and each shard and gates job that ran has its own gate step. Else why not."""
    for job in jobs:
        name = str(job.get("name", "?"))
        if job.get("status") != "completed": return name + " did not complete"
        steps = job.get("steps")
        if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps): return name + ": no steps readable"
        failed = job.get("conclusion") == "failure"
        if not steps and job.get("conclusion") != "skipped": return name + ": no steps readable"
        for s in steps:
            c = s.get("conclusion")
            if s.get("status") != "completed" or not (c in ("success", "skipped") or (failed and c == "failure")):
                return name + ": step " + str(s.get("name", "?"))[:80] + " is " + str(c) + " in a " + str(job.get("conclusion")) + " job"
        if name == "build (22)" or (name == "build (24)" and tier == "full") or name.startswith("system (") or (name == "changes" and tier == "heavy"):
            for s in steps:
                sn = str(s.get("name", "?"))
                if s.get("conclusion") == "skipped" and not sn.startswith("Post ") and not (name.startswith("system (") and sn == "Run npm run test:system"):
                    return name + ": step " + sn[:80] + " was skipped"
        m = SHARD_JOB_RE.match(name)
        if m:
            gate = "Run node scripts/gate-shards.mjs run " + m.group(2)
        elif name in ("gates (22)", "gates (24)"):
            gate = CHECK_STEP
        else:
            continue
        names = [str(s.get("name", "?")) for s in steps]
        if names.count(gate) != 1: return name + ": not exactly one '" + gate + "' step"
        at = names.index(gate)
        if tier == "heavy" and name == "gates (24)":
            if steps[at].get("conclusion") != "skipped": return name + ": ran its gate step on a heavy run"
            continue
        if failed: continue          # shard_steps_reason and steps_reason judge a failed job's steps
        if steps[at].get("conclusion") != "success": return name + ": its gate step did not succeed"
        uploads = [i for i in range(at + 1, len(steps)) if names[i].startswith("Run actions/upload-artifact@")]
        if not uploads or steps[uploads[0]].get("conclusion") != "success": return name + ": its result upload did not succeed"
        spare = set(uploads[1:]) if m else set()
        for i, s in enumerate(steps):
            if s.get("conclusion") == "skipped" and i not in spare and not names[i].startswith("Post "):
                return name + ": step " + names[i][:80] + " was skipped"
    return ""


def failed_jobs_reason(jobs, log_text=''):
    """'' when every job passed except failed gates (22)/(24) (and CI result, which fails with them) and stale-capable shards,
    and only tier-expected jobs skipped (legacy light, ci-30 full matrix.check, or ci-30 heavy matrix.check/unit/system); else why not."""
    if not isinstance(jobs, list) or not jobs: return "no jobs readable"
    skip_ok, inv_why = _allowed_skips(jobs, log_text)
    if inv_why: return inv_why
    failed = [j.get("name", "?") for j in jobs if j.get("conclusion") == "failure"]
    if not failed: return "no failed job"
    def allowed_failed(n):
        if ALLOWED_FAILED_JOB_RE.match(n): return True
        m = SHARD_JOB_RE.match(n)
        return bool(m and m.group(2) in STALE_SHARD_GATES)
    other = [n for n in failed if not allowed_failed(n)]
    if other: return "other failed jobs: " + ", ".join(sorted(other))
    bad = [j.get("name", "?") for j in jobs if j.get("conclusion") not in ("success", "failure")
           and not (j.get("conclusion") == "skipped" and j.get("name") in skip_ok)]
    if bad: return "jobs neither passed nor failed: " + ", ".join(sorted(bad))
    if not any(n.startswith("gates (") for n in failed): return "no failed gates job"
    names = frozenset(str(j.get("name", "")) for j in jobs)
    if names == EXPECTED_FULL_JOBS or names == EXPECTED_HEAVY_JOBS:
        why = _ci_result_reason(jobs, "full" if names == EXPECTED_FULL_JOBS else "heavy", log_text)
        if why: return why
        must_skip = SHARDED_FULL_SKIP_OK_JOBS if names == EXPECTED_FULL_JOBS else HEAVY_SHARD_SKIP_OK_JOBS
        not_skipped = [j.get("name", "?") for j in jobs if j.get("name") in must_skip and j.get("conclusion") != "skipped"]
        if not_skipped: return "tier-expected skips did not skip: " + ", ".join(sorted(not_skipped))
        why = _sharded_steps_reason(jobs, "full" if names == EXPECTED_FULL_JOBS else "heavy")
        if why: return why
    unjudged = [n for n in failed if SHARD_JOB_RE.match(n) and "gates (" + SHARD_JOB_RE.match(n).group(1) + ")" not in failed]
    if unjudged: return "failed shards whose gates job passed: " + ", ".join(sorted(unjudged))
    return ""


def shard_steps_reason(job):
    """'' when the failed shard job's only failed step is its own gate step (exactly one step has that name), the mandatory
    first artifact upload after that step succeeded, and every other non-'Post ...' step succeeded (or is a subsequent conditional
    artifact upload that this shard skipped); else why not."""
    steps = job.get("steps") if isinstance(job, dict) else None
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps): return "no steps readable"
    name = lambda s: str(s.get("name", "?"))
    m = SHARD_JOB_RE.match(str(job.get("name", "")))
    if not m or m.group(2) not in STALE_SHARD_GATES: return "ineligible shard job"
    gate = "Run node scripts/gate-shards.mjs run " + m.group(2)
    if [name(s) for s in steps].count(gate) != 1: return "not exactly one '" + gate + "' step"
    failed = [name(s) for s in steps if s.get("conclusion") == "failure"]
    if failed != [gate]: return "failed steps are " + (", ".join(failed) or "none") + ", not only its gate step"
    gate_idx = [name(s) for s in steps].index(gate)
    upload_idxs = [i for i, s in enumerate(steps) if i > gate_idx and name(s).startswith("Run actions/upload-artifact@")]
    if not upload_idxs: return "missing mandatory shard result upload step"
    mandatory_upload_idx = upload_idxs[0]
    if steps[mandatory_upload_idx].get("status") != "completed" or steps[mandatory_upload_idx].get("conclusion") != "success":
        return "mandatory shard result upload did not succeed (" + str(steps[mandatory_upload_idx].get("conclusion")) + ")"
    conditional_uploads = set(upload_idxs[1:])
    done = lambda i, s: s.get("conclusion") == "success" or name(s).startswith("Post ") or (
        i in conditional_uploads and s.get("conclusion") == "skipped")
    bad = [name(s) + " " + str(s.get("conclusion")) for i, s in enumerate(steps)
           if i != gate_idx and (s.get("status") != "completed" or not done(i, s))]
    return "other steps did not pass: " + ", ".join(bad)[:200] if bad else ""


def steps_reason(job):
    """'' when the job's only failed step is CHECK_STEP (exactly one step has that name) and every other step that is not a
    'Post ...' step completed with success; else why not."""
    steps = job.get("steps") if isinstance(job, dict) else None
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps): return "no steps readable"
    name = lambda s: str(s.get("name", "?"))
    if [name(s) for s in steps].count(CHECK_STEP) != 1: return "not exactly one '" + CHECK_STEP + "' step"
    failed = [name(s) for s in steps if s.get("conclusion") == "failure"]
    if failed != [CHECK_STEP]: return "failed steps are " + (", ".join(failed) or "none") + ", not only '" + CHECK_STEP + "'"
    bad = [name(s) + " " + str(s.get("conclusion")) for s in steps
           if name(s) != CHECK_STEP and (s.get("status") != "completed" or
                                         (s.get("conclusion") != "success" and not name(s).startswith("Post ")))]
    return "other steps did not pass: " + ", ".join(bad)[:200] if bad else ""


def job_lines(log_text, job=None):
    """The text of each --log-failed line (of one job when job is given; gh prefixes each line with '<job>\\t<step>\\t'), with
    the timestamp and the line end removed and leading spaces kept."""
    out = []
    for raw in (log_text or "").splitlines():
        if job is not None and not raw.startswith(job + "\t"): continue
        text = raw.split("\t", 2)[2] if raw.count("\t") >= 2 else raw
        out.append(_TS.sub("", text, count=1).lstrip("\ufeff").rstrip())
    return out


def failed_gates(log_text, job=None):
    """The gates named on check-all's final 'failed: a, b' lines (only a line that is exactly that after the timestamp)."""
    out = set()
    for line in job_lines(log_text, job):
        m = FINAL_LINE_RE.match(line)
        if m: out.update(g.strip() for g in m.group(1).split(",") if g.strip())
    return out


def gate_blocks(lines):
    """(blocks, why): the detail lines check-all printed under each 'FAIL <gate> (Nms)' line, up to the next status line or the
    final 'failed:' line. why is non-empty when a line outside a FAIL block is not check-all's own (an 'ok' line, perf-budgets'
    report, one START_ORDER_RE note before the first gate), the runner's (its '##[group]' echo of the step as the first lines,
    its '##[error]Process completed with exit code N.' after the final line) or npm's ('> <pkg> check', '> node
    scripts/check-all.mjs' before the first gate), or a gate fails twice. Blank lines are ignored."""
    blocks, cur, started, done, ordered = {}, None, False, False, False
    group = bool(lines) and lines[0].startswith("##[group]")
    for i, line in enumerate(lines):
        if group:                               # the runner's echo of the step's script, shell and env: not BLOOM output
            if i and line == "##[endgroup]": group = False
            continue
        if done:
            if line and not PROCESS_DONE_RE.match(line): return {}, "unexpected line after check-all's failed: line: " + line[:80]
            continue
        if FINAL_LINE_RE.match(line): done = True; continue
        m = GATE_LINE_RE.match(line)
        if m:
            started, cur = True, None
            if m.group(1) == "FAIL ":
                if m.group(2) in blocks: return {}, "gate " + m.group(2) + " failed twice"
                cur = m.group(2); blocks[cur] = []
            continue
        if cur is not None: blocks[cur].append(line); continue
        if not line: continue
        if started and not PERF_RE.match(line): return {}, "unexpected line between passing gates: " + line[:80]
        if not started and not ordered and START_ORDER_RE.match(line): ordered = True; continue   # check-all prints one per run
        if not started and not NPM_PREAMBLE_RE.match(line): return {}, "unexpected line before the first gate: " + line[:80]
    if group: return {}, "the runner's ##[group] never ends"
    return blocks, ""


def _problems(lines, header):
    """'' when lines (blank lines dropped) are header then at least one aggregate staleness problem; else why not."""
    bad = [l for l in lines if l != header and l not in AGG_PROBLEMS]
    if bad: return "not aggregate staleness: " + bad[0].strip()[:100]
    if not lines or lines[0] != header or header in lines[1:]: return "does not start with '" + header + "' (once)"
    return "" if len(lines) > 1 else "no problem listed"


def pr_line_base(line):
    """The base commit that a BLOOM PR-mode problem line names, or '' when the line is not exactly that form. That form names
    an aggregate with one of its BLOOM labels, the same path in "Restore <path>'s" and one 40-hex base twice."""
    for pat in PR_PROBLEM_RES:
        m = pat.match(line)
        if m and m.group(4) == m.group(1) and m.group(5) == m.group(3) and m.group(2) in PR_LABELS[m.group(1)]:
            return m.group(3)
    return ""


def _pr_problems(lines, header):
    """('', bases) when lines (blank lines dropped) are the header, then one or more PR-mode problem lines; else (why, set())."""
    bad = [l for l in lines if l != header and not pr_line_base(l)]
    if bad: return "not PR-mode aggregate staleness: " + bad[0].strip()[:100], set()
    if not lines or lines[0] != header or header in lines[1:]: return "PR-mode header missing or repeated", set()
    if len(lines) < 2: return "no problem listed", set()
    return "", {pr_line_base(l) for l in lines[1:]}


def _form(lines, gate):
    """(why, mode, bases) for the output of the index, counts or map gate. It must be BLOOM's main-mode form ("main") or its
    PR-mode form ("pr", with the base commits its lines name), never a mix. The PR-mode index header or any PR-mode line
    selects the PR-mode rules; a main-mode line beside them is then "not"."""
    pr_header = PR_HEADERS[gate] != HEADERS[gate] and bool(lines) and lines[0] == PR_HEADERS[gate]
    if pr_header or any(pr_line_base(l) for l in lines):
        why, bases = _pr_problems(lines, PR_HEADERS[gate])
        return why, "pr", bases
    return _problems(lines, HEADERS[gate]), "main", set()


def _selftest(lines):
    if not lines or lines[-1] != "selftest failed: 1 check(s)": return "no 'selftest failed: 1 check(s)' line"
    body, real = lines[:-1], None
    for l in body:
        if SELFTEST_OK_RE.match(l): continue
        m = REAL_TREE_RE.match(l)
        if not m or real is not None: return "other selftest line: " + l.strip()[:100]
        pairs = [kv.split("=") for kv in m.group(1).split()]
        real = dict(pairs)
        if len(real) != len(pairs): return "a check is named twice on the real tree line"
    if real is None: return "no 'the real tree does not pass' line"
    nonzero = {k for k, v in real.items() if int(v) != 0}
    if not nonzero: return "the real tree line names no failing check"
    extra = sorted(nonzero - SELFTEST_STALE_KEYS)
    return "the real tree also fails " + ", ".join(extra) if extra else ""


def gate_form(gate, detail):
    """(why, mode, bases). why: '' when check-all printed only an aggregate staleness form of that gate under its FAIL line.
    mode is "main" or "pr" for the forms that differ between BLOOM's register modes (None for selftest).
    bases are the base commits that its PR-mode lines name."""
    lines = [l for l in detail if l.strip()]
    if gate in HEADERS: return _form(lines, gate)
    if gate == "unit tests":
        if len(lines) < 2 or not PRETEST_RE.match(lines[0]) or lines[1] != "> node scripts/index.mjs --check":
            return "not npm's pretest index check", None, set()
        return _form(lines[2:], "index")
    if gate == "selftest": return _selftest(lines), None, set()
    return "not a staleness gate", None, set()


def gate_reason(gate, detail):
    """'' when the detail lines check-all printed for a failed gate are only the aggregate staleness form of that gate, in
    either register mode (verdict() then adds the PR mode's own condition)."""
    return gate_form(gate, detail)[0]


def job_reason(log_text, job):
    """(gates, '', modes, bases) when the failed gates job's check-all output shows aggregate staleness and nothing else.
    modes are the register modes of its forms, and bases the base commits its PR-mode lines name. Else (set(), why, set(),
    set())."""
    no = lambda why: (set(), why, set(), set())
    lines = job_lines(log_text, job)
    finals = [l for l in lines if FINAL_LINE_RE.match(l)]
    if not finals: return no("no check-all 'failed:' line (it failed before or outside check-all)")
    if len(finals) > 1: return no("more than one check-all 'failed:' line")
    gates = failed_gates("\n".join(finals))
    extra = sorted(gates - STALE_GATES)
    if extra: return no("other failed gates: " + ", ".join(extra))
    if "index" not in gates: return no("the index gate passed, so this is not aggregate staleness")
    blocks, why = gate_blocks(lines)
    if why: return no(why)
    modes, bases = set(), set()
    for g in sorted(gates & set(blocks)):
        why, mode, b = gate_form(g, blocks[g])
        if why: return no(g + ": " + why)
        if mode: modes.add(mode)
        bases |= b
    if set(blocks) != gates:
        return no("the FAIL lines (" + ", ".join(sorted(blocks)) + ") do not match the failed: line")
    return gates, "", modes, bases


def run_of(jobs):
    """(repo slug, run id) named by the URL of every failed gates job; None when one lacks such a URL or two differ."""
    runs = set()
    for j in jobs:
        if j.get("conclusion") == "failure" and str(j.get("name", "")).startswith("gates ("):
            m = RUN_JOB_URL_RE.match(str(j.get("url") or ""))
            if not m: return None
            runs.add(m.groups())
    return runs.pop() if len(runs) == 1 else None


class PrDiffUnknown(Exception):
    """gh cannot answer now (an error, a time-out, output unlike what gh prints): no verdict yet, so ask again later."""


def gh(args, timeout=GH_TIMEOUT_S):
    """One read-only gh call (the tests replace this function)."""
    return subprocess.run(["gh"] + list(args), capture_output=True, text=True, timeout=timeout)


def _gh_call(args):
    try: return gh(args, timeout=GH_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise PrDiffUnknown("gh " + " ".join(args[:2]) + ": " + type(e).__name__) from None


def _gh_json(args, kind):
    r = _gh_call(args)
    if r.returncode: raise PrDiffUnknown("gh " + " ".join(args[:2]) + " failed (rc " + str(r.returncode) + ")")
    try: out = json.loads(r.stdout or "")
    except ValueError: out = None
    if not isinstance(out, kind): raise PrDiffUnknown("gh " + " ".join(args[:2]) + " printed no JSON " + kind.__name__)
    return out


def touched_aggregates(diff_text):
    """The aggregates that a git-format diff (gh pr diff prints one) adds, changes, deletes, copies or renames, by old or new
    path. Each file's diff starts with a 'diff --git a/<old> b/<new>' line, and git never quotes a plain ASCII path such as an
    aggregate's. A header that only seems to name one, such as an odd name with ' b/README.md' inside it, counts too (stricter,
    never laxer)."""
    hit = set()
    for line in (diff_text or "").split("\n"):
        line = line[:-1] if line.endswith("\r") else line
        if line.startswith("diff --git "):
            hit.update(a for a in AGGREGATES if line.startswith("diff --git a/" + a + " ") or line.endswith(" b/" + a))
    return hit


def pr_own_aggregates(slug, rid):
    """(aggregates, '') with the aggregates the PR's own diff touches ([] for none), or (None, why) when that cannot be a fact
    for run `rid`. The run must be a pull_request run, and its branch must have exactly one open PR on main at the run's head.
    gh pr diff is GitHub's diff of the PR against its merge base with main, so main's own commits are not in it. The head is
    checked before and after the diff is read. Read-only gh calls; raises PrDiffUnknown when gh cannot answer now."""
    run = _gh_json(["run", "view", rid, "-R", slug, "--json", "event,headSha,headBranch"], dict)
    event, head, branch = run.get("event"), str(run.get("headSha") or ""), str(run.get("headBranch") or "")
    if event != "pull_request": return None, "run " + rid + " is not a pull_request run (" + str(event) + ")"
    if not re.fullmatch(r"[0-9a-f]{40}", head) or not branch: return None, "run " + rid + " names no head commit and branch"
    prs = _gh_json(["pr", "list", "-R", slug, "--head", branch, "--state", "open", "--json",
                    "number,headRefOid,baseRefName,isCrossRepository"], list)
    at = [p for p in prs if isinstance(p, dict) and p.get("headRefOid") == head and p.get("baseRefName") == PR_BASE
          and p.get("isCrossRepository") is False and str(p.get("number", "")).isdigit()]
    if len(at) != 1: return None, str(len(at)) + " open PRs on " + PR_BASE + " at " + branch + "@" + head[:8]
    n = str(at[0]["number"])
    d = _gh_call(["pr", "diff", n, "-R", slug, "--color", "never"])
    if d.returncode:
        if TOO_LARGE_RE.search((d.stderr or "") + (d.stdout or "")):
            return None, "PR #" + n + "'s diff is too large for GitHub"
        raise PrDiffUnknown("gh pr diff failed (rc " + str(d.returncode) + ")")
    diff = d.stdout or ""
    if diff and not diff.startswith("diff --git "): raise PrDiffUnknown("gh pr diff printed no git diff")
    after = _gh_json(["pr", "view", n, "-R", slug, "--json", "headRefOid,baseRefName,state"], dict)
    if (after.get("headRefOid"), after.get("baseRefName"), after.get("state")) != (head, PR_BASE, "OPEN"):
        return None, "PR #" + n + " changed during the diff read"
    return sorted(touched_aggregates(diff)), ""


MERGE_ECHO = "Run node scripts/gate-shards.mjs merge dist/gate-shards"   # what the gates job's CHECK_STEP runs on ci-30


def _summary_last(log_text):
    """(log, '') for a sharded run: each failed gates and shard log is checked as it is against the runner's header of
    its command, and then its one check-all 'failed:' line is moved to just before its completion. check-all writes that
    line to stderr and the gate output to stdout, so the two may interleave inside the command's output. Else ('', why)."""
    out, groups = [], {}
    for raw in (log_text or "").splitlines():
        job = raw.split("\t", 1)[0]
        if job not in groups: groups[job] = []; out.append(job)
        groups[job].append(raw)
    lines = []
    for job in out:
        g = groups[job]
        m = SHARD_JOB_RE.match(job)
        if job.startswith("gates (") or m:
            if m: body, why = _step_log("\n".join(g), job, "Run node scripts/gate-shards.mjs run " + m.group(2))
            else: body, why = _step_log("\n".join(g), job, CHECK_STEP, MERGE_ECHO)
            if why: return "", job + ": " + why
            start = body.index("##[endgroup]") + 1
            fin = [i for i in range(start, len(body) - 1) if FINAL_LINE_RE.match(body[i])]
            if any("\t" in body[i] for i in fin): return "", job + ": a tab in its failed: line"
            if len(fin) == 1:
                g = g[:fin[0]] + g[fin[0] + 1:-1] + [g[fin[0]], g[-1]]
        lines += g
    return "\n".join(lines), ""


def _step_log(log_text, job, step, echo=None):
    """(lines, '') of one failed step's log, which must be attributed to that step, open with the runner's echo of it
    and end with one exit-code-1 completion. Else ([], why)."""
    lines = []
    for raw in (log_text or "").splitlines():
        if not raw.startswith(job + "\t"): continue
        parts = raw.split("\t", 2)
        if len(parts) < 3 or parts[1] != step: return [], "log is not attributed to '" + step + "'"
        lines.append(_TS.sub("", parts[2], count=1).lstrip("\ufeff").rstrip())
    if not lines: return [], "no log"
    echo = echo or step
    if lines[0] != "##[group]" + echo: return [], "log does not open with the runner's echo of '" + echo + "'"
    if lines[-1] != CI_RESULT_DONE or sum(1 for l in lines if PROCESS_DONE_RE.match(l)) != 1:
        return [], "log does not end with one exit code 1"
    if len(lines) < 4 or _ANSI_RE.sub("", lines[1]) != echo[len("Run "):]:
        return [], "runner echo does not repeat '" + echo[len("Run "):] + "'"
    if not lines[2].startswith("shell: "): return [], "runner echo has no shell line"
    i = 3
    if lines[i] == "env:":
        i += 1
        while i < len(lines) and _ENV_LINE_RE.match(lines[i]):
            i += 1
    if i >= len(lines) or lines[i] != "##[endgroup]": return [], "runner echo does not end where expected"
    if any(l.startswith("##[") for l in lines[i + 1:-1]): return [], "unexpected runner line in the command's output"
    return lines, ""


def _summary_gates(line):
    """The gates one extracted 'failed:' line names, or None when it is not exactly a list of distinct gate names."""
    m = FINAL_LINE_RE.match(line)
    if not m or "\t" in line: return None
    names = m.group(1).split(", ")
    if len(set(names)) != len(names) or any(not n or n != n.strip() or "," in n for n in names): return None
    return set(names)


def _details(blocks, gate):
    return [l for l in blocks.get(gate, []) if l.strip()]


def shard_logs_reason(jobs, log_text, gates_by_node):
    """'' when each failed shard's own check-all log shows exactly the stale gates it owns that its gates job reports,
    with the same details, and every stale gate a gates job reports comes from a failed shard. Else why not."""
    failed = {str(j.get("name", "")) for j in jobs if j.get("conclusion") == "failure"}
    stray = sorted({r.split("	", 1)[0] for r in (log_text or "").splitlines() if r} - failed)
    if stray: return "failed log of a job that did not fail: " + ", ".join(stray)[:120]
    for node, gates in sorted(gates_by_node.items()):
        name = "gates (" + node + ")"
        lines, why = _step_log(log_text, name, CHECK_STEP, MERGE_ECHO)
        if why: return name + ": " + why
        merged, why = gate_blocks(lines)
        if why: return name + ": " + why
        mfinals = [l for l in lines if FINAL_LINE_RE.match(l)]
        if len(mfinals) != 1 or _summary_gates(mfinals[0]) != set(merged) or set(merged) != gates:
            return name + ": its failed: line does not name exactly its failed gates"
        seen = set()
        for job in sorted(jobs, key=lambda j: str(j.get("name", ""))):
            jn = str(job.get("name", ""))
            m = SHARD_JOB_RE.match(jn)
            if not m or m.group(1) != node or job.get("conclusion") != "failure": continue
            owned = STALE_SHARD_GATES.get(m.group(2), frozenset()) & gates
            slines, why = _step_log(log_text, jn, "Run node scripts/gate-shards.mjs run " + m.group(2))
            if why: return jn + ": " + why
            finals = [l for l in slines if FINAL_LINE_RE.match(l)]
            if len(finals) != 1: return jn + ": not exactly one check-all 'failed:' line"
            got = _summary_gates(finals[0])
            if got is None: return jn + ": its failed: line is malformed"
            if got != owned: return jn + ": its log fails " + ", ".join(sorted(got)) + ", not " + ", ".join(sorted(owned))
            blocks, why = gate_blocks(slines)
            if why: return jn + ": " + why
            if set(blocks) != got: return jn + ": its FAIL lines do not match its failed: line"
            for g in sorted(got):
                if _details(blocks, g) != _details(merged, g): return jn + ": its " + g + " output differs from " + name
            seen |= got
        missing = sorted(gates - seen)
        if missing: return name + ": no failed shard accounts for " + ", ".join(missing)
        for l in _details(merged, "selftest"):
            rt = REAL_TREE_RE.match(l)
            if not rt: continue
            for kv in rt.group(1).split():
                k, val = kv.split("=")
                if val == "0": continue
                if val != "1" or k not in gates: return name + ": selftest " + kv + " is not a stale gate of this run"
    return ""


EVENT_RE = re.compile(r"^  BARK_SECRET_SCAN_EVENT: ([a-z_]+)$")
MAIN_EVENTS = ("push", "schedule", "workflow_dispatch")


def _sharded_event(jobs, log_text):
    """(event, '') named once in the runner header of every failed shard, else (None, why)."""
    events = set()
    for job in jobs:
        jn = str(job.get("name", ""))
        m = SHARD_JOB_RE.match(jn)
        if not m or job.get("conclusion") != "failure": continue
        lines, why = _step_log(log_text, jn, "Run node scripts/gate-shards.mjs run " + m.group(2))
        if why: return None, jn + ": " + why
        header = lines[:lines.index("##[endgroup]")]
        named = [l for l in header if l.startswith("  BARK_SECRET_SCAN_EVENT:")]
        e = EVENT_RE.match(named[0]) if len(named) == 1 else None
        if not e: return None, jn + ": its runner header does not name the event"
        events.add(e.group(1))
    if len(events) != 1: return None, "the shards name no single event"
    return events.pop(), ""


def verdict(jobs, log_text, pr_paths=None):
    """('stale-only', note) when only the gates jobs failed, each one only on aggregate staleness; else ('not', why).

    queue-56b: a run in BLOOM's PR mode also needs the PR's own diff to touch none of the five aggregates. pr_paths is what
    that diff changes; it must hold every aggregate the diff touches, and other paths do not matter. None makes verdict() read
    it with pr_own_aggregates (read-only gh), which raises PrDiffUnknown when gh cannot answer now."""
    why = failed_jobs_reason(jobs, log_text)
    if why: return "not", why
    sharded = frozenset(str(j.get("name", "")) for j in jobs) in (EXPECTED_FULL_JOBS, EXPECTED_HEAVY_JOBS)
    if sharded:
        log_text, why = _summary_last(log_text)
        if why: return "not", why
    for job in jobs:
        if job.get("conclusion") == "failure" and SHARD_JOB_RE.match(str(job.get("name", ""))):
            why = shard_steps_reason(job)
            if why: return "not", job["name"] + ": " + why
    allg, modes, bases, gates_by_node = set(), set(), set(), {}
    for job in sorted((j for j in jobs if j.get("conclusion") == "failure" and j.get("name", "").startswith("gates (")),
                      key=lambda j: j["name"]):
        name = job["name"]
        why = steps_reason(job)                     # check-all is the only step that failed, and nothing was skipped
        if why: return "not", name + ": " + why
        gates, why, m, b = job_reason(log_text, name)   # each failed gates job must itself show only staleness
        if why: return "not", name + ": " + why
        allg |= gates; modes |= m; bases |= b
        node_m = ALLOWED_FAILED_JOB_RE.match(name)
        if node_m and node_m.group(2): gates_by_node[node_m.group(2)] = gates
    # Every failed shard must be explained by at least one failed stale gate owned by that shard on the same Node version.
    for job in sorted((j for j in jobs if j.get("conclusion") == "failure" and SHARD_JOB_RE.match(str(j.get("name", "")))),
                      key=lambda j: str(j.get("name", ""))):
        sm = SHARD_JOB_RE.match(str(job["name"]))
        node, shard = sm.group(1), sm.group(2)
        expected = STALE_SHARD_GATES.get(shard, frozenset())
        if not (gates_by_node.get(node, set()) & expected):
            return "not", job["name"] + ": failed shard has no matching stale gate failure in gates (" + node + ")"
    if sharded:
        why = shard_logs_reason(jobs, log_text, gates_by_node)
        if why: return "not", why
    elif any(PR_PROBLEM_NIGHTLY_RE.match(l) for l in job_lines(log_text)):
        return "not", "the nightly PR-mode diagnostic is read only on a sharded run"
    # The PR-mode notes built here and in pr_own_aggregates keep every variable part to a single word, while the stale-only
    # note stays long. So no real value gives a note whose length has the seed-phrase shape.
    note = "failed gates: " + ", ".join(sorted(allg)) + " (aggregate staleness only"
    if modes == {"main"}:
        if not sharded: return "stale-only", note + ")"
        # BLOOM falls back to main mode when Git cannot place the checkout, so a pull request's diff is checked either way.
        event, why = _sharded_event(jobs, log_text)
        if why: return "not", why
        if event in MAIN_EVENTS and len(jobs) == len(EXPECTED_FULL_JOBS): return "stale-only", note + ")"
        if event != "pull_request": return "not", "unexpected event " + event + " for this run"
        if pr_paths is None:
            run = run_of(jobs)
            if run is None: return "not", "pull request run: the failed gates jobs do not name one run"
            pr_paths, why = pr_own_aggregates(*run)
            if pr_paths is None: return "not", "pull request run: " + why
        touched = sorted(({pr_paths} if isinstance(pr_paths, str) else set(pr_paths)) & set(AGGREGATES))
        if touched: return "not", "pull request run: the PR itself changes " + ",".join(touched)
        return "stale-only", note + "; a pull request run whose own diff leaves all five aggregate registers untouched)"
    if modes != {"pr"}: return "not", "the gates mix BLOOM's main-mode and PR-mode forms"
    if len(bases) != 1: return "not", "PR mode: the lines name more than one base (" + "/".join(sorted(x[:8] for x in bases)) + ")"
    base = min(bases)
    if pr_paths is None:
        run = run_of(jobs)
        if run is None: return "not", "PR mode: the failed gates jobs do not name one run, so the PR's own diff cannot be read"
        pr_paths, why = pr_own_aggregates(*run)
        if pr_paths is None: return "not", "PR mode: " + why
    touched = sorted(({pr_paths} if isinstance(pr_paths, str) else set(pr_paths)) & set(AGGREGATES))
    if touched: return "not", "PR mode: the PR itself changes " + ",".join(touched) + ", so no main merge fixes it"
    return "stale-only", (note + "; BLOOM's PR mode, base " + base[:8] + ": the PR's own diff leaves all five aggregate registers "
                          "untouched, so the lines come from main's newer registers)")


def main(argv):
    if len(argv) != 3: print("not usage: regstale <repo> <run-id>"); return 2
    repo, rid = argv[1], argv[2]
    if not rid.isdigit(): print("not bad run id"); return 2
    try:
        j = gh(["run", "view", rid, "-R", repo, "--json", "jobs"], timeout=120)
        lg = gh(["run", "view", rid, "-R", repo, "--log-failed"], timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        print("unknown gh error: " + type(e).__name__); return 1
    if j.returncode or lg.returncode: print("unknown gh failed"); return 1
    try: jobs = json.loads(j.stdout).get("jobs")
    except Exception: print("unknown unreadable jobs"); return 1
    try: v, note = verdict(jobs, lg.stdout)
    except PrDiffUnknown as e: print("unknown PR mode: " + str(e)); return 1
    print(v + " " + note)
    return 0 if v == "stale-only" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
