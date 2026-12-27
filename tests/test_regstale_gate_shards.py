#!/usr/bin/env python3
"""ci-30 (Charlie, 25 Dec 2026): hooks/regstale.py on a BLOOM run whose gates ran in "shards (<node>, <shard>)" jobs.

A stale-registers-only run now also has red shard jobs. They may not hide anything: only known stale-capable shards may fail,
only the shard's own gate step may have failed with the mandatory first artifact upload succeeding, and the gates job of the
same Node version must have failed on aggregate staleness alone with at least one failed gate owned by each red shard.
Tests both observed BLOOM ci-30 inventories (29-job full run 51829937850 and 17-job heavy run 51826022148) and both PR-mode
diagnostic formats (historical fragment wording and current nightly-refresh wording). No gh call, no git."""
import importlib.util, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("regstale_shards", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(spec); spec.loader.exec_module(rs)
def no_gh(args, timeout=60): raise AssertionError("a real gh call: gh " + " ".join(args))
rs.gh = no_gh
fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

S = lambda n, c="success": {"name": n, "status": "completed", "conclusion": c}
UP = "Run actions/upload-artifact@v4"
def shard_steps(shard, c="failure", first_up="success"):
    return [S("Set up job"), S("Run actions/checkout@v4"), S("Run npm ci"), S("Run npm run build"),
            S("Run node scripts/gate-shards.mjs run " + shard, c),
            S(UP, first_up), S(UP, "skipped"), S(UP, "skipped"), S(UP, "skipped"), S(UP, "skipped"),
            S("Post Run actions/checkout@v4"), S("Complete job")]
GATES = [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/download-artifact@v4"), S("Run npm run check", "failure"),
         S(UP), S("Post Run actions/checkout@v4"), S("Complete job")]
def gates_ok(c="success"):
    return [S(s["name"], c if s["name"].startswith("Run ") else "success") for s in GATES]
def job(n, c="success", steps=None):
    return {"name": n, "status": "completed", "conclusion": c, "steps": steps if steps is not None else [S("Set up job"), S("Run"), S("Complete job")],
            "url": "https://github.com/o/BLOOM/actions/runs/555/job/1"}

def ci_steps(tier, shards="failure", **over):
    vals = {"tier": tier, "changes": "success", "light": "skipped", "build": "success",
            "unit": "success" if tier == "full" else "skipped", "system": "success" if tier == "full" else "skipped",
            "shards": shards, "gates": "failure"}
    vals.update(over)
    cmd = "Run node scripts/ci-tier.mjs --result " + " ".join(k + "=" + v for k, v in vals.items())
    return [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/setup-node@v4"), S(cmd, "failure"),
            S("Post Run actions/setup-node@v4"), S("Post Run actions/checkout@v4"), S("Complete job")]
FULL_SHARDS = ("unit-1", "unit-2", "unit-3", "unit-4", "selftest", "audit", "cli", "pool", "perf")
HEAVY_SHARDS = ("unit-1", "unit-2", "unit-3", "unit-4", "selftest", "audit", "cli", "pool")

def run_full(red=("pool", "unit-1"), steps=shard_steps, gates=("failure", "failure"), extra=()):
    """Observed 29-job BLOOM ci-30 full run layout (run 51829937850)."""
    jobs = [job("changes"), job("matrix.check", "skipped", []),
            job("build (22)"), job("build (24)"),
            job("unit (22)"), job("unit (24)"), job("system (22)"), job("system (24)"),
            job("CI result", "failure", ci_steps("full", "failure" if red else "success"))]
    for node, c in zip((22, 24), gates):
        jobs += [job("shards (%d, %s)" % (node, s), "failure" if s in red else "success", steps(s) if s in red else shard_steps(s, "success"))
                 for s in FULL_SHARDS]
        jobs.append(job("gates (%d)" % node, c, GATES if c == "failure" else gates_ok()))
    return jobs + list(extra)

def run_heavy(red=("pool", "unit-1"), steps=shard_steps, gates=("failure", "success"), extra=()):
    """Observed 17-job BLOOM ci-30 heavy PR run layout (run 51826022148)."""
    jobs = [job("changes"), job("matrix.check", "skipped", []),
            job("build (22)"), job("build (24)"),
            job("unit", "skipped", []), job("system", "skipped", []),
            job("CI result", "failure", ci_steps("heavy", "failure" if red else "success"))]
    jobs += [job("shards (22, %s)" % s, "failure" if s in red else "success", steps(s) if s in red else shard_steps(s, "success"))
             for s in HEAVY_SHARDS]
    for node, c in zip((22, 24), gates):
        jobs.append(job("gates (%d)" % node, c, GATES if c == "failure" else gates_ok("skipped" if node == 24 else "success")))
    return jobs + list(extra)

HEAD = "package index failed (main mode):"
PROBLEM = "  - docs/package-index.md is stale; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs"
BASE = "a" * 40
PR_HEAD = "package index failed (pr mode):"
PR_NIGHTLY = (
    "  - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests "
    "the aggregate registers stay as on " + BASE + " and are refreshed nightly on main "
    "(node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from " + BASE +
    " (no per-PR docs/registers.d/*.json commit is needed)"
)
PR_LEGACY = (
    "  - docs/package-index.md is stale: this pull request changes a generated part, but on pull requests "
    "the aggregate registers stay as on " + BASE + " and are refreshed on main after the merge "
    "(node scripts/registers-refresh.mjs). Restore docs/package-index.md's generated parts from " + BASE +
    " and update docs/registers.d/packages-cli.json instead (node scripts/index.mjs writes it)"
)

MERGE = "Run node scripts/gate-shards.mjs merge dist/gate-shards"
def log(more=(), final="failed: index, unit tests", nodes=(22, 24), head=HEAD, problem=PROBLEM, include_selftest=False):
    text = runner_echo(MERGE) + ["ok   lockfile integrity (3ms)",
            "FAIL index (900ms)", head, problem]
    if include_selftest:
        text += ["FAIL selftest (500ms)", "  ok   check", "  FAIL the real tree does not pass: index=1", "selftest failed: 1 check(s)"]
    text += ["FAIL unit tests (4000ms)", "> bark-recon@0.1.0 pretest", "> node scripts/index.mjs --check",
             head, problem, *more, final, "##[error]Process completed with exit code 1."]
    return "\n".join(["gates (%d)\tRun npm run check\t2026-12-25T18:00:00.0000000Z %s" % (n, l) for n in nodes for l in text])

def ci_result_log(jobs):
    """BLOOM evaluateResult() lines for the CI result step declared on these jobs."""
    job = next((j for j in jobs if j.get("name") == "CI result"), None)
    if not job or not isinstance(job.get("steps"), list):
        return ""
    step = next((st for st in job["steps"] if str(st.get("name", "")).startswith("Run node scripts/ci-tier.mjs --result ")), None)
    if step is None:
        return ""
    declared = dict(tok.split("=", 1) for tok in str(step["name"]).split() if "=" in tok)
    tier = declared.get("tier") or "(none)"
    keys = ("changes", "light", "build", "unit", "system", "shards", "gates")
    out = ["tier: " + tier] + [k + ": " + (declared.get(k) or "(none)") for k in keys] + ["CI result: FAIL"]
    err = []
    for k in keys:
        if declared.get(k) in ("failure", "cancelled"):
            err.append("CI result: " + k + " " + declared[k])
    for k in keys:
        if declared.get(k) != "success" and declared.get(k) not in (None, "") and tier in ("full", "heavy", "light"):
            # required-job messages are emitted only for jobs the tier requires and that are not success
            pass
    required = {"full": ("changes", "build", "system", "shards", "gates", "unit"),
                "heavy": ("changes", "build", "shards", "gates")}.get(declared.get("tier"), ())
    for k in required:
        if declared.get(k) != "success":
            err.append("CI result: " + k + " is required for the " + tier + " tier but is " + (declared.get(k) or "missing"))
    # As on BLOOM run 52151132233: the two streams interleave and "CI result: FAIL" comes last.
    lines = err[:1] + out[:-1] + err[1:] + out[-1:]
    return runner_log(str(step["name"]), lines)

def step_of(jobs):
    job = next(j for j in jobs if j.get("name") == "CI result")
    return str(next(st for st in job["steps"] if str(st.get("name", "")).startswith("Run node scripts/ci-tier.mjs --result "))["name"])

def runner_echo(name):
    return ["##[group]" + name, "^[[36;1m" + name[len("Run "):] + "^[[0m", "shell: /usr/bin/bash -e {0}", "env:",
            "  BARK_CI_TRUNK: 1", "  GIT_HTTP_LOW_SPEED_LIMIT: 1000", "##[endgroup]"]

DONE = "##[error]Process completed with exit code 1."

def raw_log(name, lines):
    return "\n".join("CI result\t" + name + "\t" + ("\ufeff" if i == 0 else "") + "2026-12-25T18:00:00.0000000Z " + l
                     for i, l in enumerate(lines))

def runner_log(name, lines, done=(DONE,)):
    return raw_log(name, runner_echo(name) + list(lines) + list(done))

def v(jobs, text=None, pr_paths=None):
    base = log() if text is None else text
    heavy = any(j.get("name") == "unit" for j in jobs)
    EVENT[0] = "pull_request" if heavy else "push"
    if heavy and pr_paths is None: pr_paths = []
    extra = ci_result_log(jobs)
    if extra and "CI result	" not in base:
        base = base + "\n" + extra
    if "shards (" not in base:
        base = base + "\n" + shard_logs(jobs, base)
    elif heavy: base = base.replace("BARK_SECRET_SCAN_EVENT: push", "BARK_SECRET_SCAN_EVENT: pull_request")
    return rs.verdict(jobs, base, pr_paths=pr_paths)

EVENT = ["push"]
def shard_log(node, shard, body, done=(DONE,)):
    name = "Run node scripts/gate-shards.mjs run " + shard
    echo = runner_echo(name)
    echo.insert(-1, "  BARK_SECRET_SCAN_EVENT: " + EVENT[0])
    return "\n".join("shards (%s, %s)	%s	2026-12-25T18:00:00.0000000Z %s" % (node, shard, name, l)
                     for l in echo + list(body) + list(done))

def shard_body(text, node, shard):
    blocks, _ = rs.gate_blocks(rs.job_lines(text, "gates (%s)" % node))
    owned = [g for g in blocks if g in rs.STALE_SHARD_GATES.get(shard, ())]
    body = ["start order: manifest order (no previous dist/gate-summary.json)"]
    for g in owned: body += ["FAIL %s (100ms)" % g] + blocks[g]
    return body + ["failed: " + ", ".join(owned or ["index"])]

def shard_logs(jobs, text, skip=()):
    out = []
    for j in jobs:
        m = rs.SHARD_JOB_RE.match(str(j.get("name", "")))
        if m and j.get("conclusion") == "failure" and j["name"] not in skip:
            out.append(shard_log(m.group(1), m.group(2), shard_body(text, m.group(1), m.group(2))))
    return "\n".join(out)

# Observed inventories: 29-job full & 17-job heavy
check("29-job full inventory has 29 jobs", len(run_full()) == 29)
check("17-job heavy inventory has 17 jobs", len(run_heavy()) == 17)
check("full run with red pool + unit-1 shards is stale-only", v(run_full())[0] == "stale-only")
check("full run with red pool + selftest + unit-1 when selftest also failed is stale-only",
      v(run_full(red=("pool", "selftest", "unit-1")), log(final="failed: index, selftest, unit tests", include_selftest=True))[0] == "stale-only")
check("heavy run with red pool + unit-1 (current nightly PR-mode diagnostic) is stale-only",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_NIGHTLY), pr_paths=[])[0] == "stale-only")
check("heavy run with historical legacy PR-mode diagnostic is still stale-only",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_LEGACY), pr_paths=[])[0] == "stale-only")
check("heavy run where PR itself touched an aggregate is not",
      v(run_heavy(), log(nodes=(22,), head=PR_HEAD, problem=PR_NIGHTLY), pr_paths=["README.md"])[0] == "not")
check("the same run without red shards is not", v(run_full(red=()))[0] == "not")

# Unexpectedly skipped jobs are rejected
check("full run with skipped unit (22) is not",
      v([job("unit (22)", "skipped", []) if j["name"] == "unit (22)" else j for j in run_full()])[0] == "not")
check("full run with extra skipped unparameterized unit is not",
      v(run_full(extra=[job("unit", "skipped", [])]))[0] == "not")
check("heavy run with skipped build (22) is not",
      v([job("build (22)", "skipped", []) if j["name"] == "build (22)" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("non-sharded run with skipped unit is not",
      v([job("changes"), job("light", "skipped", []), job("unit", "skipped", []), job("gates (22)", "failure", GATES), job("CI result", "failure")], log(nodes=(22,)))[0] == "not")

# Unexplained / ineligible shard failures are rejected (Finding 3)
for bad_shard in ("audit", "cli", "perf", "unexpected"):
    check("failed " + bad_shard + " shard is rejected",
          v(run_full(red=("pool", bad_shard)) if bad_shard != "unexpected"
            else run_full(red=("pool",), extra=[job("shards (22, unexpected)", "failure", shard_steps("unexpected"))]))[0] == "not")
check("red selftest shard without selftest failure in gates log is rejected",
      v(run_full(red=("pool", "selftest", "unit-1")), log(final="failed: index, unit tests", include_selftest=False))[0] == "not")
check("red unit-1 shard without unit tests failure in gates log is rejected",
      v(run_full(red=("pool", "unit-1")), "\n".join(
          "gates (%d)\tRun npm run check\t2026-12-25T18:00:00.0000000Z %s" % (n, l)
          for n in (22, 24) for l in runner_echo(MERGE) + [
                                      "FAIL index (900ms)", HEAD, PROBLEM, "failed: index", DONE]))[0] == "not")
check("shard with mandatory first upload skipped is rejected",
      v(run_full(steps=lambda s: shard_steps(s, first_up="skipped")))[0] == "not")

# Existing negative probes
check("another red gate is not", v(run_full(), log(more=["FAIL cli (5ms)", "boom"], final="failed: index, unit tests, cli"))[0] == "not")
check("a shard without a result (its gates fail in the gates job) is not", v(run_full(), log(
    more=["FAIL map (0ms)", "gate shard pool (Node 22): no result: the job failed before or outside its gates"], final="failed: index, unit tests, map"))[0] == "not")
def broken(where, c="failure"):
    def steps(shard):
        out = shard_steps(shard)
        for s in out:
            if s["name"] == where: s["conclusion"] = c
        return out
    return steps
check("a shard whose build failed is not", v(run_full(steps=broken("Run npm run build")))[0] == "not")
check("a shard with a skipped build is not", v(run_full(steps=broken("Run npm run build", "skipped")))[0] == "not")
check("a shard whose upload failed is not", v(run_full(steps=broken(UP)))[0] == "not")
check("a shard that ran another shard's gates is not", v(run_full(red=("pool",), steps=lambda s: shard_steps("audit")))[0] == "not")
check("a red shard without steps is not", v(run_full(steps=lambda s: []))[0] == "not")
check("a red shard under a passing gates job is not", v(run_full(gates=("failure", "success")), log(nodes=(22,)))[0] == "not")
check("a cancelled shard is not", v(run_full(extra=[job("shards (22, unit-3)", "cancelled")]))[0] == "not")
for name in ("shards (20, pool)", "shards", "shards (22, pool) x", "build (22)"):
    check("a red job named " + name + " is not", v(run_full(extra=[job(name, "failure", shard_steps("pool"))]))[0] == "not")

# Contradictory tier/job inventories are rejected
check("heavy inventory with failing gates (24) is rejected",
      v(run_heavy(gates=("failure", "failure")), log(nodes=(22, 24)))[0] == "not")
check("heavy inventory with CI result step declaring tier=full is rejected",
      v([job("CI result", "failure", [S("Set up job"), S("Run evaluateResult tier=full unit=skipped system=skipped", "failure"), S("Complete job")])
         if j["name"] == "CI result" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("full inventory with CI result replaced by duplicate matrix.check is rejected",
      v([job("matrix.check", "skipped", []) if j["name"] == "CI result" else j for j in run_full()])[0] == "not")
check("incomplete heavy shard inventory (missing audit shard) is rejected",
      v([j for j in run_heavy() if j["name"] != "shards (22, audit)"], log(nodes=(22,)))[0] == "not")
check("legacy non-sharded run with skipped matrix.check alongside light is rejected",
      v([job("changes"), job("light", "skipped", []), job("matrix.check", "skipped", []), job("gates (22)", "failure", GATES), job("CI result", "failure")], log(nodes=(22,)))[0] == "not")

check("heavy inventory declaring tier=light is rejected",
      v([job("CI result", "failure", [S("Set up job"), S("Run evaluateResult tier=light", "failure"), S("Complete job")])
         if j["name"] == "CI result" else j for j in run_heavy()], log(nodes=(22,)))[0] == "not")
check("full inventory missing all Node 24 shards is rejected",
      v([j for j in run_full() if not j["name"].startswith("shards (24, ")], log(nodes=(22, 24)))[0] == "not")
check("full inventory missing system jobs is rejected",
      v([j for j in run_full() if not j["name"].startswith("system (")])[0] == "not")
check("full inventory missing any single shard (e.g. perf on 24) is rejected",
      v([j for j in run_full() if j["name"] != "shards (24, perf)"])[0] == "not")
check("full inventory with CI result log reporting system=skipped is rejected",
      v(run_full(), log() + "\nCI result\tEvaluate\t2026-12-25T18:00:00Z tier=full system=skipped")[0] == "not")

def with_ci(jobs, steps, c="failure"):
    return [job("CI result", c, steps) if j["name"] == "CI result" else j for j in jobs]
for tier, mk in (("full", run_full), ("heavy", run_heavy)):
    lg = log() if tier == "full" else log(nodes=(22,))
    check(tier + " run declaring build=skipped in CI result is rejected", v(with_ci(mk(), ci_steps(tier, build="skipped")), lg)[0] == "not")
    check(tier + " run declaring build=failure in CI result is rejected", v(with_ci(mk(), ci_steps(tier, build="failure")), lg)[0] == "not")
    check(tier + " run with empty tier declaration is rejected", v(with_ci(mk(), [S(s["name"].replace("tier=" + tier, "tier="), s["conclusion"]) for s in ci_steps(tier)]), lg)[0] == "not")
    setup_fail = ci_steps(tier); setup_fail[2] = S("Run actions/setup-node@v4", "failure"); setup_fail[3] = S(setup_fail[3]["name"], "skipped")
    check(tier + " run whose CI result failed in setup-node is rejected", v(with_ci(mk(), setup_fail), lg)[0] == "not")
    check(tier + " run declaring shards=success while a shard failed is rejected", v(with_ci(mk(), ci_steps(tier, shards="success")), lg)[0] == "not")
    check(tier + " run whose CI result passed is rejected", v(with_ci(mk(), ci_steps(tier), "success"), lg)[0] == "not")
check("heavy run declaring unit=success in CI result is rejected", v(with_ci(run_heavy(), ci_steps("heavy", unit="success")), log(nodes=(22,)))[0] == "not")
check("full run with no red shards and shards=success in CI result is not", v(run_full(red=()))[0] == "not")


def ci_lines_for(jobs, lines, done=(DONE,)):
    nodes = tuple(n for n in (22, 24) if any(j.get("name") == "gates (%d)" % n and j.get("conclusion") == "failure" for j in jobs)) or (22,)
    return log(nodes=nodes) + "\n" + runner_log(step_of(jobs), lines, done)

def stale_colon(tier, shards="failure", **over):
    vals = {"tier": tier, "changes": "success", "light": "skipped", "build": "success",
            "unit": "success" if tier == "full" else "skipped", "system": "success" if tier == "full" else "skipped",
            "shards": shards, "gates": "failure"}
    vals.update(over)
    lines = ["tier: " + vals["tier"]] + [k + ": " + vals[k] for k in ("changes", "light", "build", "unit", "system", "shards", "gates")]
    lines.append("CI result: FAIL")
    return lines

for tier, mk in (("full", run_full), ("heavy", run_heavy)):
    lg = None if tier == "full" else log(nodes=(22,))
    bad = stale_colon(tier, system="skipped")
    bad += ["CI result: shards failure", "CI result: gates failure", "CI result: system is required for the full tier but is skipped",
            "CI result: shards is required for the full tier but is failure", "CI result: gates is required for the full tier but is failure"]
    check(tier + " run whose evaluator log reports system: skipped against a full declaration is rejected",
          v(mk(), ci_lines_for(mk(), bad))[0] == "not")
    bad = stale_colon(tier, build="failure")
    bad += ["CI result: build failure", "CI result: shards failure", "CI result: gates failure"]
    check(tier + " run whose evaluator log reports build: failure is rejected",
          v(mk(), ci_lines_for(mk(), bad))[0] == "not")
    bad = stale_colon(tier)
    bad[0] = "tier: (none)"
    check(tier + " run whose evaluator log reports tier: (none) is rejected",
          v(mk(), ci_lines_for(mk(), bad))[0] == "not")
    check(tier + " run whose evaluator log is an evaluator fault is rejected",
          v(mk(), ci_lines_for(mk(), ["CI result: evaluator fault"]))[0] == "not")
    check(tier + " run whose evaluator could not be loaded is rejected",
          v(mk(), ci_lines_for(mk(), ["Error: Cannot find module 'scripts/ci-tier.mjs'"]))[0] == "not")
    raw = log() if tier == "full" else log(nodes=(22,))
    check(tier + " run with no CI result log is rejected", rs.verdict(mk(), raw, pr_paths=[] if tier == "heavy" else None)[0] == "not")
    post = ci_steps(tier)
    post[4] = S("Post Run actions/setup-node@v4", "failure")
    check(tier + " run with a failed Post setup-node beside the evaluator is rejected", v(with_ci(mk(), post), lg)[0] == "not")
    post = ci_steps(tier)
    post[5] = S("Post Run actions/checkout@v4", "failure")
    check(tier + " run with a failed Post checkout beside the evaluator is rejected", v(with_ci(mk(), post), lg)[0] == "not")

check("full run whose matrix.check succeeded is rejected",
      v([job("matrix.check", "success", []) if j["name"] == "matrix.check" else j for j in run_full()])[0] == "not")
check("heavy run whose matrix.check succeeded is rejected",
      v([job("matrix.check", "success", []) if j["name"] == "matrix.check" else j for j in run_heavy()], log(nodes=(22,)), pr_paths=[])[0] == "not")
check("heavy run whose unit succeeded is rejected",
      v([job("unit", "success") if j["name"] == "unit" else j for j in run_heavy()], log(nodes=(22,)), pr_paths=[])[0] == "not")
check("heavy run whose system succeeded is rejected",
      v([job("system", "success") if j["name"] == "system" else j for j in run_heavy()], log(nodes=(22,)), pr_paths=[])[0] == "not")


def stale_err(tier):
    return ["CI result: shards failure", "CI result: gates failure",
            "CI result: shards is required for the " + tier + " tier but is failure",
            "CI result: gates is required for the " + tier + " tier but is failure"]

for tier, mk in (("full", run_full), ("heavy", run_heavy)):
    jobs = mk(); name = step_of(jobs)
    out, err = stale_colon(tier), stale_err(tier)
    good = err[:1] + out[:-1] + err[1:] + out[-1:]
    base = log() if tier == "full" else log(nodes=(22,))
    vv = lambda text: v(jobs, text, pr_paths=[])[0]
    check(tier + " interleaved evaluator output is stale-only", vv(ci_lines_for(jobs, good)) == "stale-only")
    check(tier + " stdout before stderr is stale-only", vv(ci_lines_for(jobs, out + err)) == "stale-only")
    check(tier + " stderr before stdout is stale-only", vv(ci_lines_for(jobs, err + out)) == "stale-only")
    check(tier + " missing diagnostic is rejected", vv(ci_lines_for(jobs, good[1:])) == "not")
    check(tier + " duplicate diagnostic is rejected", vv(ci_lines_for(jobs, good + err[:1])) == "not")
    check(tier + " unexpected diagnostic is rejected", vv(ci_lines_for(jobs, good + ["CI result: evaluator fault"])) == "not")
    check(tier + " reordered stdout is rejected", vv(ci_lines_for(jobs, out[1:2] + out[:1] + out[2:] + err)) == "not")
    check(tier + " reordered stderr is rejected", vv(ci_lines_for(jobs, out + err[::-1])) == "not")
    check(tier + " blank line in output is rejected", vv(ci_lines_for(jobs, good + [""])) == "not")
    check(tier + " second group is rejected", vv(ci_lines_for(jobs, good + ["##[group]x", "##[endgroup]"])) == "not")
    for code in (0, 2, 137, 139):
        check(tier + " exit code %d is rejected" % code,
              vv(ci_lines_for(jobs, good, ("##[error]Process completed with exit code %d." % code,))) == "not")
    check(tier + " missing completion is rejected", vv(ci_lines_for(jobs, good, ())) == "not")
    check(tier + " duplicate completion is rejected", vv(ci_lines_for(jobs, good, (DONE, DONE))) == "not")
    check(tier + " conflicting completion is rejected",
          vv(ci_lines_for(jobs, good, ("##[error]Process completed with exit code 2.", DONE))) == "not")
    check(tier + " output after completion is rejected", vv(ci_lines_for(jobs, good, (DONE, "CI result: FAIL"))) == "not")
    echo = runner_echo(name)
    check(tier + " no runner echo is rejected", vv(base + "\n" + raw_log(name, good + [DONE])) == "not")
    check(tier + " unclosed runner echo is rejected", vv(base + "\n" + raw_log(name, echo[:-1] + good + [DONE])) == "not")
    check(tier + " other command in runner echo is rejected",
          vv(base + "\n" + raw_log(name, [echo[0], "node other.mjs"] + echo[2:] + good + [DONE])) == "not")
    check(tier + " other group name is rejected",
          vv(base + "\n" + raw_log(name, ["##[group]Run node other.mjs"] + echo[1:] + good + [DONE])) == "not")
    check(tier + " diagnostic hidden in runner echo is rejected",
          vv(base + "\n" + raw_log(name, echo[:-1] + ["CI result: evaluator fault", echo[-1]] + good + [DONE])) == "not")
    check(tier + " raw escape codes in runner echo are stale-only",
          vv(base + "\n" + raw_log(name, [echo[0], echo[1].replace("^[", "\x1b")] + echo[2:] + good + [DONE])) == "stale-only")
    check(tier + " no env block is stale-only",
          vv(base + "\n" + raw_log(name, echo[:3] + ["##[endgroup]"] + good + [DONE])) == "stale-only")
    check(tier + " diagnostics under another step are rejected",
          vv(base + "\n" + raw_log("Run actions/setup-node@v4", echo + good) + "\n" + raw_log(name, [DONE])) == "not")
    check(tier + " whole log under another step is rejected", vv(base + "\n" + runner_log("Run actions/setup-node@v4", good)) == "not")
    check(tier + " unattributed log is rejected", vv(base + "\n" + runner_log("UNKNOWN STEP", good)) == "not")
    check(tier + " malformed log line is rejected", vv(ci_lines_for(jobs, good) + "\nCI result\tbroken") == "not")


# Failed shard logs must agree with the gates job.
for tier, mk, nodes in (("full", run_full, (22, 24)), ("heavy", run_heavy, (22,))):
    jobs = mk(); base = log(nodes=nodes)
    body = shard_body(base, 22, "pool")
    def with_shard(text, jobs=jobs, base=base):
        return v(jobs, base + "\n" + shard_logs(jobs, base, skip=("shards (22, pool)",)) + "\n" + text, pr_paths=[])[0]
    check(tier + " matching shard log is stale-only", with_shard(shard_log(22, "pool", body)) == "stale-only")
    check(tier + " missing shard log is rejected", with_shard("shards (22, unit-9)\tx\ty") == "not")
    check(tier + " shard log failing another gate is rejected",
          with_shard(shard_log(22, "pool", ["FAIL privacy data map (5ms)", "changed storage evidence: x", "failed: privacy data map"])) == "not")
    check(tier + " shard log with other details is rejected",
          with_shard(shard_log(22, "pool", [l.replace("docs/package-index.md is stale", "README.md package table is stale") for l in body])) == "not")
    check(tier + " shard exit code 137 is rejected",
          with_shard(shard_log(22, "pool", body, ("##[error]Process completed with exit code 137.",))) == "not")
    check(tier + " shard without completion is rejected", with_shard(shard_log(22, "pool", body, ())) == "not")
    check(tier + " shard with two completions is rejected", with_shard(shard_log(22, "pool", body, (DONE, DONE))) == "not")
    check(tier + " shard log under another step is rejected",
          with_shard(shard_log(22, "pool", body).replace("\tRun node scripts/gate-shards.mjs run pool\t", "\tRun npm ci\t")) == "not")
    check(tier + " shard runner unavailable is rejected", with_shard(shard_log(22, "pool", ["gate shard runner unavailable"])) == "not")
    check(tier + " stale gate without its failed shard is rejected", v(mk(red=("pool",)), base, pr_paths=[])[0] == "not")
    check(tier + " gates exit code 137 is rejected",
          v(jobs, base.replace(DONE, "##[error]Process completed with exit code 137."), pr_paths=[])[0] == "not")
    check(tier + " all four unit shards red is stale-only",
          v(mk(red=("pool", "unit-1", "unit-2", "unit-3", "unit-4")), base, pr_paths=[])[0] == "stale-only")

# A run without shard jobs stays on the legacy rules.
legacy = [job("changes"), job("light", "skipped", []), job("gates (22)", "failure", GATES), job("CI result", "failure")]
def llog(**kw): return log(nodes=(22,), **kw).replace(MERGE[4:], "npm run check")
check("legacy run is stale-only", v(legacy, llog())[0] == "stale-only")
check("legacy run with a duplicate successful job name is unchanged", v(legacy + [job("changes")], llog())[0] == "stale-only")
check("legacy run with the nightly PR-mode diagnostic is not",
      v(legacy, llog(head=PR_HEAD, problem=PR_NIGHTLY), pr_paths=[])[0] == "not")
check("legacy run with the historical PR-mode diagnostic is unchanged",
      v(legacy, llog(head=PR_HEAD, problem=PR_LEGACY), pr_paths=[])[0] == "stale-only")
stripped = [j for j in run_full() if not j["name"].startswith("shards (") and j["name"] != "matrix.check"]
check("sharded evaluator without shard jobs is rejected", v(stripped)[0] == "not")
check("sharded evaluator log without shard jobs is rejected", v(legacy, log(nodes=(22,)) + "\n" + ci_result_log(run_full()))[0] == "not")

check("merge echo without shard jobs is rejected", v(legacy, log(nodes=(22,)))[0] == "not")
check("shard log without shard jobs is rejected", v(legacy, llog() + "\n" + shard_log(22, "pool", ["failed: index"]))[0] == "not")
for diag in ("CI result: shards failure", "CI result: shards is required for the full tier but is failure"):
    check("'" + diag + "' without shard jobs is rejected",
          v(legacy, llog() + "\nCI result\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z " + diag)[0] == "not")

for tier, mk, nodes in (("full", run_full, (22, 24)), ("heavy", run_heavy, (22,))):
    base = log(nodes=nodes, final="failed: index, selftest, unit tests", include_selftest=True)
    jobs = mk(red=("pool", "selftest", "unit-1"))
    full = base + "\n" + shard_logs(jobs, base)
    def early(text, job):
        rows = text.split("\n")
        fin = next(r for r in rows if r.startswith(job + "\t") and "Z failed: " in r)
        rows.remove(fin)
        at = next(i for i, r in enumerate(rows) if r.startswith(job + "\t") and r.endswith("##[endgroup]"))
        rows.insert(at + 1, fin)
        return "\n".join(rows)
    for jn in ("shards (22, unit-1)", "shards (22, selftest)", "shards (22, pool)", "gates (22)"):
        check(tier + " summary before the output of " + jn + " is stale-only", v(jobs, early(full, jn), pr_paths=[])[0] == "stale-only")
    check(tier + " selftest exit code 2 is rejected", v(jobs, full.replace("index=1", "index=2"), pr_paths=[])[0] == "not")
    check(tier + " selftest naming a passing gate is rejected", v(jobs, full.replace("index=1", "index=1 counts=1"), pr_paths=[])[0] == "not")
    check(tier + " failed log of a successful job is rejected",
          v(jobs, full + "\nshards (22, audit)\t" + UP + "\t2026-12-25T18:00:00.0000000Z " + DONE, pr_paths=[])[0] == "not")

for diag in ("CI result: no result given for shards", 'CI result: shards has the unknown result ""', "shards: (none)",
             "^[[31mCI result: shards failure^[[0m"):
    check("'" + diag + "' without shard jobs is rejected",
          v(legacy, llog() + "\nCI result\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z " + diag)[0] == "not")
fault = "\nCI result\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z CI result: evaluator fault"
for colour in ("^[", "\x1b"):
    coloured = llog().replace("^[[36;1mnpm run check^[[0m", colour + "[36;1m" + MERGE[4:] + colour + "[0m")
    check("coloured merge command echo without shard jobs is rejected " + repr(colour), v(legacy, coloured + fault)[0] == "not")
check("a gate-shards step without shard jobs is rejected",
      v(legacy + [job("build (22)", steps=[S("Run node scripts/gate-shards.mjs run pool")])], llog())[0] == "not")

def edit_step(jobs, jn, step, **kv):
    return [dict(j, steps=[dict(s, **kv) if s["name"] == step else s for s in j["steps"]]) if j["name"] == jn else j for j in jobs]
for tier, mk, nodes in (("full", run_full, (22, 24)), ("heavy", run_heavy, (22,))):
    jobs = mk(); base = log(nodes=nodes)
    full = base + "\n" + shard_logs(jobs, base)
    vv = lambda text, js=jobs: v(js, text, pr_paths=[])[0]
    for jn in ("gates (22)", "shards (22, pool)"):
        rows = full.split("\n")
        fin = next(r for r in rows if r.startswith(jn + "\t") and "Z failed: " in r)
        rest = [r for r in rows if r is not fin]
        first = next(i for i, r in enumerate(rest) if r.startswith(jn + "\t"))
        end = next(i for i, r in enumerate(rest) if r.startswith(jn + "\t") and r.endswith("##[endgroup]"))
        for at in range(first, end + 1):
            check(tier + " summary at header line %d of %s is rejected" % (at - first, jn),
                  vv("\n".join(rest[:at] + [fin] + rest[at:])) == "not")
        pre = fin.rsplit("Z ", 1)[0] + "Z "
        for extra in ("FAIL privacy data map (5ms)", "  changed storage evidence: x", "failed: index"):
            check(tier + " '" + extra + "' inside the header of " + jn + " is rejected",
                  vv("\n".join(rows[:end] + [pre + extra] + rows[end:])) == "not")
        other = [r.replace("36;1mnode", "36;1mnode other.mjs #") if i == first + 1 else r for i, r in enumerate(rows)]
        check(tier + " another echoed command in " + jn + " is rejected", vv("\n".join(other)) == "not")
        check(tier + " a second group in " + jn + " is rejected",
              vv("\n".join(rows[:end + 1] + [pre + "##[group]x"] + rows[end + 1:])) == "not")
    for c in ("failure", "cancelled", "timed_out", "neutral", None):
        check(tier + " successful audit shard with a %s upload is rejected" % c, vv(full, edit_step(jobs, "shards (22, audit)", UP, conclusion=c)) == "not")
        check(tier + " successful build with a %s step is rejected" % c, vv(full, edit_step(jobs, "build (22)", "Run", conclusion=c)) == "not")
        for jn in ("shards (22, pool)", "gates (22)"):
            check(tier + " %s with a %s cleanup is rejected" % (jn, c),
                  vv(full, edit_step(jobs, jn, "Post Run actions/checkout@v4", conclusion=c)) == "not")
    check(tier + " skipped cleanup is stale-only", vv(full, edit_step(jobs, "gates (22)", "Post Run actions/checkout@v4", conclusion="skipped")) == "stale-only")
    check(tier + " unfinished gates step is rejected", vv(full, edit_step(jobs, "gates (22)", "Run npm run check", status="in_progress")) == "not")
    check(tier + " unfinished shard step is rejected",
          vv(full, edit_step(jobs, "shards (22, pool)", "Run node scripts/gate-shards.mjs run pool", status="in_progress")) == "not")
    check(tier + " successful shard that skipped its gates is rejected",
          vv(full, edit_step(jobs, "shards (22, audit)", "Run node scripts/gate-shards.mjs run audit", conclusion="skipped")) == "not")
    check(tier + " successful job without steps is rejected",
          vv(full, [dict(j, steps=[]) if j["name"] == "changes" else j for j in jobs]) == "not")

for trace in ("  pattern: gate-shard-node-24-*", "Unable to download artifact(s): gate-shard-node-24-unit-1",
              "the unit test parts do not add up to one complete file list", "no shard ran this gate", "from shard unit-1 of 4:",
              "^[[36;1mgate-shard-node-22-pool^[[0m"):
    check("'" + trace + "' without shard jobs is rejected", v(legacy, llog() + fault + "\nCI result\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z " + trace)[0] == "not")
check("a coloured gate-shards step without shard jobs is rejected",
      v(legacy + [job("build (22)", steps=[S("Run node scripts/gate-^[[1mshards.mjs run pool")])], llog())[0] == "not")
check("a coloured shards job without shard jobs is rejected", v(legacy + [job("^[[1msh^[[0mards (22, pool)")], llog())[0] == "not")
check("a branch named gate-shards is no shard evidence",
      not rs._shard_evidence(legacy, llog() + "\ngates (22)\tUNKNOWN STEP\t2026-12-25T18:00:00.0000000Z  * [new branch] queue/ci-30-gate-shards-2026-12-25"))
for tier, mk, nodes in (("full", run_full, (22, 24)), ("heavy", run_heavy, (22,))):
    jobs = mk(); base = log(nodes=nodes)
    EVENT[0] = "pull_request"
    full = base + "\n" + shard_logs(jobs, base) + "\n" + ci_result_log(jobs)
    rv = lambda text, paths=(), js=jobs: rs.verdict(js, text, pr_paths=list(paths))[0]
    check(tier + " main-mode output of a pull request with an untouched diff is stale-only", rv(full) == "stale-only")
    check(tier + " main-mode output of a pull request that changes an aggregate is rejected", rv(full, ["docs/package-index.md"]) == "not")
    check(tier + " a shard header without its event is rejected", rv(full.replace("BARK_SECRET_SCAN_EVENT", "OTHER")) == "not")
    check(tier + " shards naming two events are rejected", rv(full.replace("EVENT: pull_request", "EVENT: push", 1)) == "not")
    check(tier + " an unknown event is rejected", rv(full.replace("EVENT: pull_request", "EVENT: other")) == "not")
    for jn in ("gates (22)", "shards (22, pool)"):
        rows = full.split("\n")
        at = next(i for i, r in enumerate(rows) if r.startswith(jn + "\t") and "Z failed: " in r)
        pre, rest = rows[at].split("Z failed: ")
        for bad in ("privacy data map\t\tfailed: " + rest, rest + ", " + rest.split(", ")[0], rest + ",", rest.replace(", ", ",")):
            if bad == rest: continue
            check(tier + " summary %r in %s is rejected" % (bad, jn), rv("\n".join(rows[:at] + [pre + "Z failed: " + bad] + rows[at + 1:])) == "not")
    check(tier + " a skipped build step is rejected", rv(full, js=edit_step(jobs, "build (22)", "Run", conclusion="skipped")) == "not")
    if tier == "heavy":
        check("heavy run of a push is rejected", rv(full.replace("EVENT: pull_request", "EVENT: push")) == "not")
        check("heavy run with a skipped classifier is rejected", rv(full, js=edit_step(jobs, "changes", "Run", conclusion="skipped")) == "not")
    else:
        check("full run of a push needs no diff", rs.verdict(jobs, full.replace("EVENT: pull_request", "EVENT: push"))[0] == "stale-only")
        check("full run with a skipped system step is rejected", rv(full, js=edit_step(jobs, "system (22)", "Run", conclusion="skipped")) == "not")
EVENT[0] = "push"

if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("all probes pass")
