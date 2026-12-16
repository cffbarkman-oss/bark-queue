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

Fails closed: any other failed job or step, failed gate, detail line, missing or repeated final line, or a gh error is "not".
"""
import json, re, subprocess, sys

AGGREGATES = ("README.md", "docs/package-index.md", "docs/architecture.md", "docs/state-of-the-project.md",
              "docs/research/bark-map.md")   # BLOOM scripts/counts.mjs AGGREGATE_REGISTERS
STALE_GATES = frozenset({"index", "counts", "map", "selftest", "unit tests"})
SELFTEST_STALE_KEYS = frozenset({"index", "map", "counts"})
ALLOWED_FAILED_JOB_RE = re.compile(r"^(gates \((22|24)\)|CI result)$")
OK_CONCLUSIONS = ("success", "skipped", "neutral")
SKIP_OK_JOBS = frozenset({"light"})   # the light tier job skips at job level on every push to main (ci-07)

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
PROCESS_DONE_RE = re.compile(r"^##\[error\]Process completed with exit code \d+\.$")


def failed_jobs_reason(jobs):
    """'' when every job passed except failed gates (22)/(24) (and CI result, which fails with them), and only the light job
    skipped (a skipped job that needs gates would hide work that never ran); else why not."""
    if not isinstance(jobs, list) or not jobs: return "no jobs readable"
    failed = [j.get("name", "?") for j in jobs if j.get("conclusion") == "failure"]
    if not failed: return "no failed job"
    other = [n for n in failed if not ALLOWED_FAILED_JOB_RE.match(n)]
    if other: return "other failed jobs: " + ", ".join(sorted(other))
    bad = [j.get("name", "?") for j in jobs if j.get("conclusion") not in ("success", "failure")
           and not (j.get("conclusion") == "skipped" and j.get("name") in SKIP_OK_JOBS)]
    if bad: return "jobs neither passed nor failed: " + ", ".join(sorted(bad))
    if not any(n.startswith("gates (") for n in failed): return "no failed gates job"
    return ""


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
    report), the runner's (its '##[group]' echo of the step as the first lines, its '##[error]Process completed with exit code
    N.' after the final line) or npm's ('> <pkg> check', '> node scripts/check-all.mjs' before the first gate), or a gate fails
    twice. Blank lines are ignored."""
    blocks, cur, started, done, group = {}, None, False, False, bool(lines) and lines[0].startswith("##[group]")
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
        if not started and not NPM_PREAMBLE_RE.match(line): return {}, "unexpected line before the first gate: " + line[:80]
    if group: return {}, "the runner's ##[group] never ends"
    return blocks, ""


def _problems(lines, header):
    """'' when lines (blank lines dropped) are header then at least one aggregate staleness problem; else why not."""
    bad = [l for l in lines if l != header and l not in AGG_PROBLEMS]
    if bad: return "not aggregate staleness: " + bad[0].strip()[:100]
    if not lines or lines[0] != header or header in lines[1:]: return "does not start with '" + header + "' (once)"
    return "" if len(lines) > 1 else "no problem listed"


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


def gate_reason(gate, detail):
    """'' when the detail lines check-all printed for a failed gate are only the aggregate staleness form of that gate."""
    lines = [l for l in detail if l.strip()]
    if gate in HEADERS: return _problems(lines, HEADERS[gate])
    if gate == "unit tests":
        if len(lines) < 2 or not PRETEST_RE.match(lines[0]) or lines[1] != "> node scripts/index.mjs --check":
            return "not npm's pretest index check"
        return _problems(lines[2:], HEADERS["index"])
    if gate == "selftest": return _selftest(lines)
    return "not a staleness gate"


def job_reason(log_text, job):
    """(gates, '') when the failed gates job's check-all output is aggregate staleness only; else (set(), why)."""
    lines = job_lines(log_text, job)
    finals = [l for l in lines if FINAL_LINE_RE.match(l)]
    if not finals: return set(), "no check-all 'failed:' line (it failed before or outside check-all)"
    if len(finals) > 1: return set(), "more than one check-all 'failed:' line"
    gates = failed_gates("\n".join(finals))
    extra = sorted(gates - STALE_GATES)
    if extra: return set(), "other failed gates: " + ", ".join(extra)
    if "index" not in gates: return set(), "the index gate passed, so this is not aggregate staleness"
    blocks, why = gate_blocks(lines)
    if why: return set(), why
    for g in sorted(gates & set(blocks)):
        why = gate_reason(g, blocks[g])
        if why: return set(), g + ": " + why
    if set(blocks) != gates:
        return set(), "the FAIL lines (" + ", ".join(sorted(blocks)) + ") do not match the failed: line"
    return gates, ""


def verdict(jobs, log_text):
    """('stale-only', note) when only the gates jobs failed and each one only on aggregate staleness; else ('not', why)."""
    why = failed_jobs_reason(jobs)
    if why: return "not", why
    allg = set()
    for job in sorted((j for j in jobs if j.get("conclusion") == "failure" and j.get("name", "").startswith("gates (")),
                      key=lambda j: j["name"]):
        name = job["name"]
        why = steps_reason(job)                     # check-all is the only step that failed, and nothing was skipped
        if why: return "not", name + ": " + why
        gates, why = job_reason(log_text, name)   # each failed gates job must itself show only staleness
        if why: return "not", name + ": " + why
        allg |= gates
    return "stale-only", "failed gates: " + ", ".join(sorted(allg)) + " (aggregate staleness only)"


def main(argv):
    if len(argv) != 3: print("not usage: regstale <repo> <run-id>"); return 2
    repo, rid = argv[1], argv[2]
    if not rid.isdigit(): print("not bad run id"); return 2
    try:
        j = subprocess.run(["gh", "run", "view", rid, "-R", repo, "--json", "jobs"], capture_output=True, text=True, timeout=120)
        lg = subprocess.run(["gh", "run", "view", rid, "-R", repo, "--log-failed"], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        print("unknown gh error: " + type(e).__name__); return 1
    if j.returncode or lg.returncode: print("unknown gh failed"); return 1
    try: jobs = json.loads(j.stdout).get("jobs")
    except Exception: print("unknown unreadable jobs"); return 1
    v, note = verdict(jobs, lg.stdout)
    print(v + " " + note)
    return 0 if v == "stale-only" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
