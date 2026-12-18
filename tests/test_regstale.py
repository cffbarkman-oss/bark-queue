"""queue-51 / queue-51b: hooks/regstale.py (the CI log classifier) and hooks/registers-stale.sh (the local verification, with a
stub BLOOM checkout, a fake gh and a fake npm). Run: python3 -I tests/test_regstale.py"""
import importlib.util, json, os, shutil, signal, subprocess, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("regstale", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(spec); spec.loader.exec_module(rs)
failed_gates, failed_jobs_reason, verdict, gate_reason = rs.failed_gates, rs.failed_jobs_reason, rs.verdict, rs.gate_reason

J = lambda n, c: {"name": n, "conclusion": c}
S = lambda n, c="success", st="completed": {"name": n, "status": st, "conclusion": c}
# The steps of gates (22) and (24) in run 49713948386 (gh run view --json jobs): check-all's step 9 failed, the if: always()
# upload-artifact steps passed, setup-node's post step skipped.
GATES_STEPS = [S("Set up job"), S("Run actions/checkout@v4"), S("Run actions/checkout@v4"),
               S("Run test \"$(git rev-parse --is-shallow-repository)\" = false && git rev-parse --verify 'refs/remotes/origin/main^{commit}'"),
               S("Run actions/setup-node@v4"), S("Run node scripts/lockfile-check.mjs"), S("Run npm ci"), S("Run npm run build"),
               S("Run npm run check", "failure")] + [S("Run actions/upload-artifact@v4")] * 5 + [
               S("Post Run actions/setup-node@v4", "skipped"), S("Post Run actions/checkout@v4"), S("Post Run actions/checkout@v4"),
               S("Complete job")]
G = lambda n, steps=None: {"name": n, "conclusion": "failure", "steps": GATES_STEPS if steps is None else steps}
OK = [J("changes", "success"), J("light", "skipped"), J("build (22)", "success"), J("unit (22)", "success"), J("system (22)", "success")]
RED = OK + [G("gates (22)"), G("gates (24)"), J("CI result", "failure")]

# Run 49707948737 (main 28238a8e), gates (22), exactly as quoted in the queue-51b item: a stale fragment, a real red.
LOG_28238A8E = """\
gates (22)\tRun npm run check\t2026-12-16T03:15:25.8461939Z FAIL index (968ms)
gates (22)\tRun npm run check\t2026-12-16T03:15:25.8463386Z   - docs/registers.d/venues.json is stale; run node scripts/index.mjs
gates (22)\tRun npm run check\t2026-12-16T03:18:25.9953233Z FAIL selftest (61611ms)
gates (22)\tRun npm run check\t2026-12-16T03:18:25.9966951Z   FAIL the real tree does not pass: index=1 claims=0 map=0 cli=0 verify=0 counts=0 routes=0 sources=0 urls=0 frontier=0 migrations=0
gates (22)\tRun npm run check\t2026-12-16T03:18:25.9967451Z selftest failed: 1 check(s)
gates (22)\tRun npm run check\t2026-12-16T03:19:14.8661868Z failed: index, selftest, unit tests
"""

# Run 49713948386 (main 160a0bed), gates (22), step "Run npm run check": check-all's whole output as gh run view --log-failed
# printed it, from the runner's "##[group]Run npm run check" echo (its env values shortened here) to the runner's last line. A
# pure aggregate staleness: index, counts, selftest, map, unit tests. The gates (24) leg differs only in timings and
# perf-budgets' breach count.
CHECK_ALL_160A0BED = """\
\ufeff2026-12-16T03:58:02.2530746Z ##[group]Run npm run check
2026-12-16T03:58:02.2531222Z \x1b[36;1mnpm run check\x1b[0m
2026-12-16T03:58:02.2552526Z shell: /usr/bin/bash -e {0}
2026-12-16T03:58:02.2552930Z env:
2026-12-16T03:58:02.2553237Z   BARK_CI_TRUNK: 1
2026-12-16T03:58:02.2553642Z   BARK_PERF_RUN: 1
2026-12-16T03:58:02.2554045Z   BARK_COMMIT_SCOPE_BASE: 688b4e5f
2026-12-16T03:58:02.2554675Z   BARK_SECRET_SCAN_EVENT: push
2026-12-16T03:58:02.2555121Z   BARK_SECRET_SCAN_BEFORE: 688b4e5f
2026-12-16T03:58:02.2555599Z ##[endgroup]
2026-12-16T03:58:02.3443627Z
2026-12-16T03:58:02.3444896Z > bark-recon@0.1.0 check
2026-12-16T03:58:02.3445586Z > node scripts/check-all.mjs
2026-12-16T03:58:02.3446055Z
2026-12-16T03:58:03.0482423Z ok   test-reporter-pinned (670ms)
2026-12-16T03:58:03.5064988Z ok   test-reporter-pinned selftests (457ms)
2026-12-16T03:58:03.5547800Z ok   lockfile integrity (47ms)
2026-12-16T03:58:06.5143195Z ok   frontier-boundary (2959ms)
2026-12-16T03:58:07.4258249Z ok   frontier gates (910ms)
2026-12-16T03:58:07.4569418Z ok   recon-decisions (30ms)
2026-12-16T03:58:16.1676100Z ok   recon-fence-sites (8709ms)
2026-12-16T03:58:16.6781726Z ok   recon-fence-sites selftests (510ms)
2026-12-16T03:58:19.1180894Z ok   compliance-sites (2439ms)
2026-12-16T03:58:19.6235149Z ok   compliance-sites selftests (505ms)
2026-12-16T03:58:20.1860814Z ok   commit scope (561ms)
2026-12-16T03:58:22.6281737Z ok   frontier boundary selftests (2438ms)
2026-12-16T03:58:22.7024951Z ok   runtime dependencies (74ms)
2026-12-16T03:58:24.5265069Z ok   licences and notices (1823ms)
2026-12-16T03:58:26.3148417Z ok   SBOM (1787ms)
2026-12-16T03:58:44.1247880Z ok   secret scan (17809ms)
2026-12-16T03:58:48.0879832Z ok   forbidden sources (3962ms)
2026-12-16T03:58:50.6112960Z ok   supply chain selftests (2522ms)
2026-12-16T03:58:50.6500382Z ok   recorded fixtures (38ms)
2026-12-16T03:58:51.8074245Z ok   recorded fixture selftests (1157ms)
2026-12-16T03:58:52.1510624Z ok   observability SLO selftests (340ms)
2026-12-16T03:58:52.4392277Z ok   program drift selftests (287ms)
2026-12-16T03:58:53.2162101Z ok   perf-budgets selftests (776ms)
2026-12-16T04:01:35.4971490Z ok   perf-budgets (162280ms)
2026-12-16T04:01:35.4972833Z perf-budgets: 1 measured breaches (report-only); machine matches calibration: false
2026-12-16T04:01:35.4975990Z perf-budgets: report dist/perf-budgets-report.synthetic.json
2026-12-16T04:01:35.5602721Z ok   claims (62ms)
2026-12-16T04:01:36.9199629Z FAIL index (1359ms)
2026-12-16T04:01:36.9200452Z package index failed (main mode):
2026-12-16T04:01:36.9201678Z   - docs/research/bark-map.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:36.9202750Z   - README.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:36.9203697Z   - docs/architecture.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:36.9205062Z   - docs/state-of-the-project.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:36.9206146Z   - docs/package-index.md is stale; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs
2026-12-16T04:01:36.9207126Z
2026-12-16T04:01:36.9562219Z ok   package READMEs (35ms)
2026-12-16T04:01:38.7891651Z ok   i18n catalogues (1832ms)
2026-12-16T04:01:40.6945399Z ok   i18n catalogue selftests (1904ms)
2026-12-16T04:01:40.7797830Z FAIL counts (84ms)
2026-12-16T04:01:40.7798557Z counts failed:
2026-12-16T04:01:40.7799238Z   - docs/research/bark-map.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:40.7799964Z   - README.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:40.7800947Z   - docs/architecture.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:40.7801854Z   - docs/state-of-the-project.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:01:40.7802398Z
2026-12-16T04:01:41.8519172Z ok   frontier TODO registry (1071ms)
2026-12-16T04:01:43.5639498Z ok   test TODO registry (1711ms)
2026-12-16T04:01:46.0735380Z ok   test hygiene selftests (2509ms)
2026-12-16T04:01:46.1197185Z ok   history pins (45ms)
2026-12-16T04:01:46.2711505Z ok   history pins self test (151ms)
2026-12-16T04:01:46.5062458Z ok   skip record selftests (234ms)
2026-12-16T04:01:46.5533698Z ok   workspace graph (46ms)
2026-12-16T04:01:49.0972659Z ok   protected-regions (2543ms)
2026-12-16T04:01:55.9899412Z ok   audit-status (6892ms)
2026-12-16T04:01:56.0265963Z ok   R3 audit status (36ms)
2026-12-16T04:02:29.7210814Z ok   audit-regressions (33693ms)
2026-12-16T04:02:30.3489089Z ok   audit regression selftests (627ms)
2026-12-16T04:02:30.4146210Z ok   project docs (65ms)
2026-12-16T04:04:09.2949630Z ok   documentation selftests (98880ms)
2026-12-16T04:04:10.9491967Z ok   SQL migrations (1653ms)
2026-12-16T04:04:11.0616870Z ok   sql-lint selftests (112ms)
2026-12-16T04:04:13.1085786Z ok   privacy data map (2046ms)
2026-12-16T04:04:13.5715345Z ok   privacy map selftests (462ms)
2026-12-16T04:05:32.3850575Z FAIL selftest (78813ms)
2026-12-16T04:05:32.3851391Z   ok   SQL migrations rejects nonexact base-unit encoding (column amount must use NUMERIC or TEXT)
2026-12-16T04:05:32.3852186Z   ok   SQL migrations rejects column type drift (column base_units must use NUMERIC or TEXT)
2026-12-16T04:05:32.3852881Z   ok   SQL parity accepts both declared policies (no reference problems)
2026-12-16T04:05:32.3853431Z   ok   SQL parity rejects missing policy (missing table policy)
2026-12-16T04:05:32.3854043Z   ok   SQL parity rejects orphan policy (nonexistent table)
2026-12-16T04:05:32.3854849Z   ok   SQL parity rejects missing revoke (missing append-only REVOKE)
2026-12-16T04:05:32.3855598Z   ok   SQL parity rejects missing truncate trigger (missing append-only mutation triggers)
2026-12-16T04:05:32.3856599Z   ok   SQL parity rejects pass-through trigger (missing append-only mutation triggers)
2026-12-16T04:05:32.3857306Z   ok   SQL parity rejects wrong numeric precision (integer precision)
2026-12-16T04:05:32.3857921Z   ok   SQL parity rejects no primary key (PRIMARY KEY)
2026-12-16T04:05:32.3858633Z   ok   SQL parity rejects legacy number width (expected NNNN_lowercase_slug.sql)
2026-12-16T04:05:32.3859376Z   ok   SQL repository allows append (no repository problems)
2026-12-16T04:05:32.3860081Z   ok   SQL repository allows mutable snapshot update (no repository problems)
2026-12-16T04:05:32.3860758Z   ok   SQL repository ignores source comments (no repository problems)
2026-12-16T04:05:32.3861329Z   ok   SQL repository rejects direct update (append-only mutation rejected)
2026-12-16T04:05:32.3862009Z   ok   SQL repository rejects schema qualified quoted update (append-only mutation rejected)
2026-12-16T04:05:32.3862662Z   ok   SQL repository rejects upsert update (append-only mutation rejected)
2026-12-16T04:05:32.3863232Z   ok   SQL repository rejects deletion (append-only mutation rejected)
2026-12-16T04:05:32.3863864Z   ok   SQL repository rejects truncate (append-only mutation rejected)
2026-12-16T04:05:32.3865063Z   ok   SQL repository rejects SQL comment separating tokens (append-only mutation rejected)
2026-12-16T04:05:32.3865976Z   ok   SQL repository rejects merge mutation (append-only mutation rejected)
2026-12-16T04:05:32.3866648Z   ok   SQL repository rejects constant concatenation (append-only mutation rejected)
2026-12-16T04:05:32.3867470Z   FAIL the real tree does not pass: index=1 claims=0 map=1 cli=0 verify=0 counts=1 routes=0 sources=0 urls=0 frontier=0 migrations=0
2026-12-16T04:05:32.3868174Z selftest failed: 1 check(s)
2026-12-16T04:05:32.3868376Z
2026-12-16T04:05:32.4651562Z FAIL map (79ms)
2026-12-16T04:05:32.4653660Z map references failed:
2026-12-16T04:05:32.4654867Z   - docs/research/bark-map.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:05:32.4655666Z
2026-12-16T04:05:32.5127751Z ok   calibration (47ms)
2026-12-16T04:05:32.5718117Z ok   held-out evaluation (58ms)
2026-12-16T04:05:32.6110353Z ok   AstraSol model cards (39ms)
2026-12-16T04:06:08.7044246Z ok   system tests (36091ms)
2026-12-16T04:06:09.4360015Z ok   e2e dry run (732ms)
2026-12-16T04:06:10.8718553Z FAIL unit tests (1435ms)
2026-12-16T04:06:10.8719391Z
2026-12-16T04:06:10.8719691Z > bark-recon@0.1.0 pretest
2026-12-16T04:06:10.8720414Z > node scripts/index.mjs --check
2026-12-16T04:06:10.8720835Z
2026-12-16T04:06:10.8721175Z package index failed (main mode):
2026-12-16T04:06:10.8722105Z   - docs/research/bark-map.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:06:10.8723116Z   - README.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:06:10.8724082Z   - docs/architecture.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:06:10.8725150Z   - docs/state-of-the-project.md has stale counts; run node scripts/counts.mjs --write
2026-12-16T04:06:10.8726204Z   - docs/package-index.md is stale; run node scripts/index.mjs (on main) or node scripts/registers-refresh.mjs
2026-12-16T04:06:10.8726862Z
2026-12-16T04:06:10.9033207Z ok   serve doc (31ms)
2026-12-16T04:06:11.1753185Z ok   serve self test (271ms)
2026-12-16T04:06:30.3890781Z ok   cli (19213ms)
2026-12-16T04:06:30.4334312Z ok   commands doc (43ms)
2026-12-16T04:06:34.2734111Z ok   review attack surface (3839ms)
2026-12-16T04:06:34.3114210Z ok   routes doc (37ms)
2026-12-16T04:06:35.0020293Z ok   OpenAPI contract (690ms)
2026-12-16T04:06:35.0863596Z ok   api-client-drift (83ms)
2026-12-16T04:06:36.1072484Z ok   api-client-drift selftests (1020ms)
2026-12-16T04:06:36.3444215Z ok   api-docs (236ms)
2026-12-16T04:06:36.5283507Z ok   api-changelog (183ms)
2026-12-16T04:06:36.6646505Z ok   api-docs selftests (136ms)
2026-12-16T04:06:36.6972730Z ok   plan (32ms)
2026-12-16T04:06:36.7286083Z ok   blockers (31ms)
2026-12-16T04:06:36.7676719Z ok   sources (38ms)
2026-12-16T04:06:36.9677076Z ok   urls (199ms)
2026-12-16T04:06:37.1809073Z ok   findings refs (212ms)
2026-12-16T04:06:37.2160150Z ok   ranks (34ms)
2026-12-16T04:06:37.2480335Z ok   ledger refs (31ms)
2026-12-16T04:06:37.2821267Z ok   matrix (33ms)
2026-12-16T04:06:37.3246334Z ok   verification index (42ms)
2026-12-16T04:06:37.3648107Z ok   validator (39ms)
2026-12-16T04:06:37.3959701Z ok   unverified (30ms)
2026-12-16T04:06:37.3967703Z failed: index, counts, selftest, map, unit tests
2026-12-16T04:06:37.4068029Z ##[error]Process completed with exit code 1.
"""


def as_job(text, job="gates (22)"):
    return "".join(job + "\tRun npm run check\t" + line + "\n" for line in text.splitlines())


REAL = as_job(CHECK_ALL_160A0BED) + as_job(CHECK_ALL_160A0BED, "gates (24)")


def edit(old, new, count=1):
    """The 160a0bed fixture with one edit applied to both gates legs (the edit must apply)."""
    assert old in CHECK_ALL_160A0BED, old
    t = CHECK_ALL_160A0BED.replace(old, new, count)
    return as_job(t) + as_job(t, "gates (24)")


# queue-63: every "start order:" note that BLOOM scripts/check-all.mjs (main 24f66d1b: startOrder, previousSummary,
# recordedGateTimes) prints on its command line; an unreadable summary names its Node error code, or "error" when the error has none
START_NOTES = ("manifest order (no previous dist/gate-summary.json)",
               "manifest order (previous dist/gate-summary.json is oversized or not a regular file)",
               "manifest order (previous dist/gate-summary.json is unreadable (EACCES))",
               "manifest order (previous dist/gate-summary.json is unreadable (error))",
               "manifest order (previous dist/gate-summary.json is not JSON)",
               "manifest order (previous dist/gate-summary.json does not match the gate summary schema)",
               "manifest order (no selected pool-safe gate has a time in dist/gate-summary.json)",
               "pool-safe longest first by dist/gate-summary.json (61 of 74 timed), exclusive last")
FIRST_GATE = "2026-12-16T03:58:03.0482423Z ok   test-reporter-pinned (670ms)\n"
SECOND_GATE = "2026-12-16T03:58:03.5064988Z ok   test-reporter-pinned selftests (457ms)\n"


def start_order(*notes, before=FIRST_GATE, then=""):
    """The 160a0bed fixture with timestamped "start order: <note>" lines (and the line `then`, if given) inserted right before
    `before`. Run 50278360075 shows where CI prints a pooled run's note: after npm's lines and their blank line, right before
    the first gate."""
    lines = ["start order: " + n for n in notes] + ([then] if then else [])
    return edit(before, "".join(before[:29] + l + "\n" for l in lines) + before)


def put(path, text):
    with open(path, "w") as f: f.write(text)


def get(path):
    with open(path) as f: return f.read()


def ts(line):
    return "2026-12-16T04:00:00.0000000Z " + line


class FinalLine(unittest.TestCase):
    def test_28238a8e_final_line_only(self):
        # selftest's own "selftest failed: 1 check(s)" is not check-all's final line: no bogus gate "1 check(s)"
        self.assertEqual(failed_gates(LOG_28238A8E, job="gates (22)"), {"index", "selftest", "unit tests"})
        self.assertEqual(failed_gates(LOG_28238A8E), {"index", "selftest", "unit tests"})

    def test_28238a8e_stale_fragment_is_not(self):
        v, why = verdict(RED, LOG_28238A8E + LOG_28238A8E.replace("gates (22)", "gates (24)"))
        self.assertEqual(v, "not")
        self.assertIn("docs/registers.d/venues.json", why)

    def test_28238a8e_selftest_alone_is_stale_compatible(self):
        # its selftest block (index=1 only) is fine by itself; the index gate's fragment line is what makes the run "not"
        block = [l.split("Z ", 1)[1] for l in LOG_28238A8E.splitlines()[3:5]]
        self.assertEqual(gate_reason("selftest", block), "")

    def test_prefixed_failed_lines_are_not_final_lines(self):
        self.assertEqual(failed_gates("a failed: index\nselftest failed: 1 check(s)\n  failed: x\n"), set())
        self.assertEqual(failed_gates(ts("failed: counts, index ") + "\n" + "failed: map\n"), {"counts", "index", "map"})

    def test_parse_per_job(self):
        self.assertEqual(failed_gates(REAL, job="gates (24)"), {"index", "counts", "selftest", "map", "unit tests"})
        self.assertEqual(failed_gates(REAL, job="gates (20)"), set())


class Real160a0bed(unittest.TestCase):
    def test_pure_staleness_is_stale_only(self):
        v, note = verdict(RED, REAL)
        self.assertEqual(v, "stale-only", note)
        self.assertEqual(note, "failed gates: counts, index, map, selftest, unit tests (aggregate staleness only)")

    def test_light_success_is_fine(self):   # in run 49713948386 light succeeded instead of skipping
        self.assertEqual(verdict([J("light", "success") if j["name"] == "light" else j for j in RED], REAL)[0], "stale-only")

    def assertNot(self, log, contains=None, jobs=RED):
        v, why = verdict(jobs, log)
        self.assertEqual(v, "not", why)
        if contains: self.assertIn(contains, why)

    def test_selftest_other_real_tree_check(self):
        self.assertNot(edit("index=1 claims=0 map=1", "index=1 claims=1 map=1"), "claims")
        self.assertNot(edit("cli=0 verify=0 counts=1", "cli=1 verify=0 counts=1"), "cli")
        self.assertNot(edit("counts=1 routes=0", "counts=1 routes=2"), "routes")

    def test_selftest_more_than_one_failed_check(self):
        # a mutation that failed above check-all's 25-line tail still shows in the count
        self.assertNot(edit("selftest failed: 1 check(s)", "selftest failed: 2 check(s)"), "selftest")

    def test_selftest_failed_mutation_line(self):
        self.assertNot(edit("  ok   SQL repository rejects truncate", "  FAIL SQL repository rejects truncate"), "selftest")

    def test_selftest_without_summary_or_real_tree_line(self):
        self.assertNot(edit("selftest failed: 1 check(s)\n", ""), "selftest")
        self.assertNot(edit("  FAIL the real tree does not pass:", "  ok   the real tree does not pass:"), "selftest")

    def test_selftest_stack_trace(self):
        self.assertNot(edit("selftest failed: 1 check(s)", "    at file:///x/scripts/selftest.mjs:12:3\nselftest failed: 1 check(s)"),
                       "selftest")

    def test_index_stale_fragment(self):
        self.assertNot(edit("  - docs/package-index.md is stale; run node scripts/index.mjs (on main)",
                            "  - docs/registers.d/venues.json is stale; run node scripts/index.mjs\n"
                            "  - docs/package-index.md is stale; run node scripts/index.mjs (on main)"), "index")

    def test_index_pr_mode_or_other_problem(self):
        self.assertNot(edit("package index failed (main mode):", "package index failed (pr mode):"), "index")
        self.assertNot(edit("  - README.md has stale counts", "  - packages without a description: x\n  - README.md has stale counts"),
                       "index")

    def test_counts_non_aggregate_file(self):
        self.assertNot(edit("counts failed:\n", "counts failed:\n  - docs/other.md has stale counts; run node scripts/counts.mjs --write\n"),
                       "counts")
        self.assertNot(edit("counts failed:\n", "counts failed:\n  - matrix distribution is stale; run node scripts/counts.mjs --write\n"),
                       "counts")

    def test_map_other_error(self):
        self.assertNot(edit("map references failed:\n", "map references failed:\n  - rank position 3 is missing from the table\n"), "map")

    def test_unit_tests_ran_and_failed(self):
        self.assertNot(edit("> node scripts/index.mjs --check\n", "> node scripts/index.mjs --check\nnot ok 3 - something\n", 1), "unit tests")

    def test_unit_tests_without_pretest(self):
        self.assertNot(edit("> bark-recon@0.1.0 pretest\n", ""), "unit tests")

    def test_gate_process_error(self):
        self.assertNot(edit("FAIL map (79ms)\n", "FAIL map (79ms)\ngate process error: spawnSync node ENOBUFS\n"), "map")

    def test_other_gate(self):
        self.assertNot(edit("ok   cli (19213ms)", "FAIL cli (19213ms)\n  - x").replace("map, unit tests", "map, unit tests, cli"), "cli")

    def test_fail_lines_and_final_line_disagree(self):
        self.assertNot(edit("failed: index, counts, selftest, map, unit tests", "failed: index, counts, selftest, unit tests"), "do not match")
        self.assertNot(edit("FAIL map (79ms)", "ok   map (79ms)"))

    def test_index_must_fail(self):
        t = CHECK_ALL_160A0BED
        t = t.replace("FAIL index (1359ms)", "ok   index (1359ms)").replace("failed: index, counts", "failed: counts")
        self.assertNot(as_job(t) + as_job(t, "gates (24)"), "index gate passed")

    def test_two_final_lines(self):
        self.assertNot(REAL + as_job(ts("failed: index")), "more than one")

    def test_stray_line_between_passing_gates(self):
        self.assertNot(edit("ok   serve doc (31ms)\n", "ok   serve doc (31ms)\nError: something odd\n"), "unexpected line")

    def test_gate_fails_twice(self):
        self.assertNot(edit("ok   calibration (47ms)", "FAIL map (1ms)\n  - docs/research/bark-map.md has stale counts; "
                                                     "run node scripts/counts.mjs --write"), "twice")

    def test_one_leg_is_not_staleness(self):
        t = CHECK_ALL_160A0BED.replace("index=1 claims=0", "index=1 claims=1")
        self.assertNot(as_job(CHECK_ALL_160A0BED) + as_job(t, "gates (24)"), "gates (24)")

    def test_a_leg_without_its_own_log(self):
        self.assertNot(as_job(CHECK_ALL_160A0BED), "gates (24)")

    def test_line_after_the_final_line(self):   # queue-51c: only the runner's own "Process completed" line may follow
        self.assertNot(REAL + as_job(ts("Error: artifact upload failed")), "after check-all's failed: line")
        self.assertNot(edit("##[error]Process completed with exit code 1.", "##[error]Process completed with exit code 1.\nnpm error x"),
                       "after check-all's failed: line")
        self.assertNot(edit("##[error]Process completed with exit code 1.", "##[warning]something"), "after check-all's failed: line")

    def test_line_before_the_first_gate(self):
        self.assertNot(edit("> node scripts/check-all.mjs\n", "> node scripts/check-all.mjs\nError: cannot find module\n"),
                       "before the first gate")
        self.assertNot(edit("##[endgroup]\n", "##[endgroup]\nnode: warning\n"), "before the first gate")

    def test_ci21_start_order_line(self):   # queue-63: a pooled check-all run (BLOOM ci-21) prints one note before the first gate
        self.assertEqual(len(START_NOTES), 8)
        for note in START_NOTES:
            v, why = verdict(RED, start_order(note))
            self.assertEqual(v, "stale-only", note + ": " + why)
            self.assertEqual(why, "failed gates: counts, index, map, selftest, unit tests (aggregate staleness only)")

    def test_ci21_notes_check_all_never_prints(self):   # free reasons, other files, nothing timed, a leading zero, an empty error code
        for note in ("anything else", "manifest order (x)", "manifest order ()",
                     "manifest order (no previous dist/gate-summary.json) and more",
                     "manifest order (no previous dist/gate-summary.synthetic.json)",
                     "manifest order (previous dist/gate-summary.json is unreadable ())",
                     "pool-safe longest first by other.json (1 of 2 timed), exclusive last",
                     "pool-safe longest first by dist/gate-summary.synthetic.json (1 of 2 timed), exclusive last",
                     "pool-safe longest first by dist/gate-summary.json (0 of 2 timed), exclusive last",
                     "pool-safe longest first by dist/gate-summary.json (01 of 2 timed), exclusive last"):
            self.assertNot(start_order(note), "before the first gate: start order: " + note[:20])

    def test_ci21_one_note_only_before_the_first_gate(self):
        self.assertNot(start_order(START_NOTES[0], START_NOTES[0]), "before the first gate: start order: manifest order")
        self.assertNot(start_order(START_NOTES[0], START_NOTES[-1]), "before the first gate: start order: pool-safe")
        self.assertNot(start_order(START_NOTES[-1], before=SECOND_GATE), "between passing gates: start order: pool-safe")
        self.assertNot(start_order(START_NOTES[0], then="Error: y"), "before the first gate: Error: y")

    def test_output_before_the_runner_group(self):
        self.assertNot(edit("\ufeff2026-12-16T03:58:02.2530746Z ##[group]", "2026-12-16T03:58:02.2Z stray\n2026-12-16T03:58:02.2530746Z ##[group]"),
                       "before the first gate")

    def test_runner_group_never_ends(self):
        self.assertNot(edit("##[endgroup]\n", ""), "never ends")

    def test_without_the_runner_preamble_is_still_stale_only(self):
        t = CHECK_ALL_160A0BED[CHECK_ALL_160A0BED.index("2026-12-16T03:58:02.3443627Z"):]
        self.assertEqual(verdict(RED, as_job(t) + as_job(t, "gates (24)"))[0], "stale-only")

    def test_selftest_real_tree_key_twice(self):
        self.assertNot(edit("index=1 claims=0 map=1", "index=1 claims=1 claims=0 map=1"), "named twice")

    def test_selftest_real_tree_keys_run_together(self):
        self.assertNot(edit("index=1 claims=0 map=1", "index=1map=1 claims=0"), "other selftest line")


def with_steps(edit_steps, job="gates (22)"):
    """RED with the steps of one gates job changed by edit_steps(list) -> list."""
    return [G(j["name"], edit_steps(list(GATES_STEPS))) if j["name"] == job else j for j in RED]


def replace_step(name, new, last=False):
    def f(steps):
        idx = [i for i, s in enumerate(steps) if s["name"] == name]
        steps[idx[-1] if last else idx[0]] = new
        return steps
    return f


class Steps(unittest.TestCase):
    """queue-51c: check-all's step must be the only failed step of each failed gates job, and nothing else may be skipped."""
    def assertNot(self, jobs, contains):
        v, why = verdict(jobs, REAL)
        self.assertEqual(v, "not", why)
        self.assertIn(contains, why)

    def test_real_steps_pass(self):
        self.assertEqual(rs.steps_reason(G("gates (22)")), "")

    def test_later_always_step_fails(self):   # an if: always() upload after check-all that failed for a real reason
        self.assertNot(with_steps(replace_step("Run actions/upload-artifact@v4", S("Run actions/upload-artifact@v4", "failure"), last=True)),
                       "failed steps are Run npm run check, Run actions/upload-artifact@v4")
        self.assertNot(with_steps(replace_step("Run actions/upload-artifact@v4", S("Run actions/upload-artifact@v4", "failure")),
                                  "gates (24)"), "gates (24)")

    def test_later_step_skipped(self):
        self.assertNot(with_steps(lambda st: st[:9] + [S("Run node scripts/coverage.mjs", "skipped")] + st[9:]),
                       "Run node scripts/coverage.mjs skipped")

    def test_earlier_step_failed_or_skipped(self):
        self.assertNot(with_steps(replace_step("Run npm run build", S("Run npm run build", "failure"))), "Run npm run build")
        self.assertNot(with_steps(replace_step("Run npm run build", S("Run npm run build", "skipped"))), "Run npm run build skipped")
        self.assertNot(with_steps(replace_step("Run npm ci", S("Run npm ci", "cancelled"))), "Run npm ci cancelled")

    def test_post_step_failure_or_incomplete(self):
        self.assertNot(with_steps(replace_step("Post Run actions/checkout@v4", S("Post Run actions/checkout@v4", "failure"))),
                       "Post Run actions/checkout@v4")
        self.assertNot(with_steps(replace_step("Post Run actions/checkout@v4", S("Post Run actions/checkout@v4", None, "in_progress"))),
                       "other steps did not pass")

    def test_check_step_passed_or_renamed(self):
        self.assertNot(with_steps(replace_step("Run npm run check", S("Run npm run check"))), "failed steps are none")
        self.assertNot(with_steps(replace_step("Run npm run check", S("Run npm run check:all", "failure"))), "not exactly one")

    def test_two_check_steps(self):
        self.assertNot(with_steps(lambda st: st + [S("Run npm run check", "failure")]), "not exactly one")

    def test_no_steps(self):
        self.assertNot(with_steps(lambda st: []), "no steps readable")
        self.assertNot([dict(j, steps=None) if j["name"] == "gates (24)" else j for j in RED], "no steps readable")
        self.assertNot([{k: v for k, v in j.items() if k != "steps"} for j in RED], "no steps readable")


class Jobs(unittest.TestCase):
    def test_other_job(self):
        jobs = OK + [J("gates (22)", "failure"), J("build (24)", "failure")]
        self.assertIn("build (24)", failed_jobs_reason(jobs))
        self.assertEqual(verdict(jobs, REAL)[0], "not")

    def test_skipped_job_other_than_light_is_not_ok(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("system (24)", "skipped")], REAL)[0], "not")

    def test_cancelled_job_is_not_ok(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "cancelled")], REAL)[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("gates (24)", "cancelled")], REAL)[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("system (24)", "timed_out")], REAL)[0], "not")

    def test_no_failed_line(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure")], "gates (22)\tx\tError: something")[0], "not")

    def test_only_ci_result(self):
        self.assertEqual(verdict(OK + [J("CI result", "failure")], REAL)[0], "not")

    def test_no_jobs(self):
        self.assertEqual(verdict([], REAL)[0], "not")
        self.assertEqual(verdict(None, REAL)[0], "not")


# hooks/registers-stale.sh against a stub BLOOM: every stub script logs its call to $STUBCTL/log and exits with the code in
# $STUBCTL/fail/<name> (default 0); registers-refresh --check reports stale unless told otherwise, and the refresh writes
# README.md (or the file named in $STUBCTL/refresh-writes).
# $STUBCTL is baked into the stub at CTL, since registers-stale.sh runs BLOOM code under env -i. Each stub also writes its
# environment to $STUBCTL/env-<name>; one named in $STUBCTL/hang/<name> never ends (and ignores TERM if the file says so).
STUB = r"""import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
const ctl = CTL, name = process.argv[2], args = process.argv.slice(3);
const at = (f) => join(ctl, f);
writeFileSync(at("log"), readFileSync(at("log"), "utf8") + name + " " + args.join(" ") + "\n");
writeFileSync(at("env-" + name), JSON.stringify(process.env));
if (existsSync(at("hang/" + name))) {
  if (readFileSync(at("hang/" + name), "utf8").trim() === "ignore-term") process.on("SIGTERM", () => {});
  writeFileSync(at("pid"), String(process.pid));
  setInterval(() => {}, 1000);
} else {
  const set = existsSync(at("fail/" + name));
  const code = set ? Number(readFileSync(at("fail/" + name), "utf8")) : 0;
  if (name === "registers-refresh" && args[0] === "--check") process.exit(set ? code : 1);   // stale unless told otherwise
  if (name === "registers-refresh") {
    const f = existsSync(at("refresh-writes")) ? readFileSync(at("refresh-writes"), "utf8").trim() : "README.md";
    if (f) writeFileSync(f, "rendered\n");
  }
  process.exit(code);
}
"""
FAKE_NPM = """#!/bin/bash
case "$1" in ci) exec node scripts/stub.mjs npm-ci;; test) exec node scripts/stub.mjs npm-test;; run) [ "$2" = build ] && exec node scripts/stub.mjs build;; esac
exit 3
"""
# Only what registers-stale.sh passes (PATH, HOME, LANG, TZ, CI) and what bash adds when the fake npm runs.
BLOOM_ENV = {"PATH", "HOME", "LANG", "TZ", "CI", "PWD", "SHLVL", "_", "OLDPWD"}


class StubBloom(unittest.TestCase):
    """The stub BLOOM harness (no tests of its own; tests/test_regstale_precompute.py reuses it)."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="bqregstale-")
        t = cls.tmp
        cls.q = os.path.join(t, "q"); os.makedirs(os.path.join(cls.q, "hooks"))
        shutil.copy(os.path.join(ROOT, "hooks", "regstale.py"), os.path.join(cls.q, "hooks", "regstale.py"))
        cls.bin = os.path.join(t, "bin"); os.makedirs(cls.bin)
        with open(os.path.join(t, "jobs.json"), "w") as f: json.dump({"jobs": RED}, f)
        with open(os.path.join(t, "log.txt"), "w") as f: f.write(REAL)
        with open(os.path.join(cls.bin, "gh"), "w") as f:
            f.write('#!/bin/bash\ncase "$*" in *--json*) cat %s;; *--log-failed*) cat %s;; *) exit 1;; esac\n'
                    % (os.path.join(t, "jobs.json"), os.path.join(t, "log.txt")))
        with open(os.path.join(cls.bin, "npm"), "w") as f: f.write(FAKE_NPM)
        for b in ("gh", "npm"): os.chmod(os.path.join(cls.bin, b), 0o755)
        origin = os.path.join(t, "origin"); os.makedirs(os.path.join(origin, "scripts"))
        g = lambda *a, cwd=origin: subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True)
        g("init", "-q", "-b", "main")
        cls.ctl = os.path.join(t, "ctl")
        with open(os.path.join(origin, "scripts", "stub.mjs"), "w") as f: f.write(STUB.replace("CTL", json.dumps(cls.ctl), 1))
        for s in ("registers-refresh", "index", "counts", "map-check", "selftest"):
            with open(os.path.join(origin, "scripts", s + ".mjs"), "w") as f:
                f.write('import { spawnSync } from "node:child_process";\nprocess.exit(spawnSync(process.execPath, '
                        '["scripts/stub.mjs", "%s", ...process.argv.slice(2)], { stdio: "inherit" }).status);\n' % s)
        for f in ("README.md", "other.md"): put(os.path.join(origin, f), "old\n")
        g("add", "-A"); g("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "stub")
        cls.sha = g("rev-parse", "HEAD").stdout.strip()
        cls.src = os.path.join(t, "src")
        subprocess.run(["git", "clone", "-q", origin, cls.src], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def prepare(self, fails=None, refresh_writes=None, budget=None, hang=None, extra_env=None):
        """A fresh verdict directory and stub control; fails maps a stub name to its exit code, hang a stub name to '' or
        'ignore-term'. Returns the environment for registers-stale.sh."""
        self.d = os.path.join(self.q, "registers-stale"); shutil.rmtree(self.d, ignore_errors=True)
        ctl = self.ctl; shutil.rmtree(ctl, ignore_errors=True); os.makedirs(os.path.join(ctl, "fail")); os.makedirs(os.path.join(ctl, "hang"))
        for name, code in (fails or {}).items(): put(os.path.join(ctl, "fail", name), str(code))
        for name, how in (hang or {}).items(): put(os.path.join(ctl, "hang", name), how)
        if refresh_writes is not None: put(os.path.join(ctl, "refresh-writes"), refresh_writes)
        put(os.path.join(ctl, "log"), "")
        env = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], MAIN_WATCH_Q=self.q, REGSTALE_CHECKOUT=self.src, **(extra_env or {}))
        if budget is not None: env["REGSTALE_BUDGET_S"] = str(budget)
        return env

    def assertCheckoutRemoved(self):
        self.assertEqual(subprocess.run(["git", "-C", self.src, "worktree", "list"], capture_output=True, text=True).stdout.count("\n"), 1,
                         "the private checkout is removed")
        self.assertEqual([f for f in os.listdir(self.d) if f.startswith("wt.")], [], "the private directory is removed")

    def run_check(self, fails=None, refresh_writes=None, budget=None, sha=None, hang=None, extra_env=None, before=None, args=None):
        """Runs registers-stale.sh (with args, default run 49713948386 and the stub sha) with stub failures (see prepare).
        Returns the printed line."""
        env = self.prepare(fails, refresh_writes, budget, hang, extra_env)
        if before: before()
        r = subprocess.run(["bash", os.path.join(ROOT, "hooks", "registers-stale.sh"), *(args or ["49713948386", sha or self.sha])],
                           env=env, capture_output=True, text=True, timeout=120)
        self.log = get(os.path.join(self.ctl, "log"))
        self.assertCheckoutRemoved()
        return r.stdout.strip()

    def verdict_file(self):
        return get(os.path.join(self.d, self.sha + ".verdict")).strip()


class LocalVerification(StubBloom):

    def test_all_pass_is_stale_only(self):
        out = self.run_check()
        self.assertTrue(out.startswith("stale-only " + self.sha + " run 49713948386: failed gates: counts, index, map, selftest, unit tests"), out)
        self.assertIn("index, counts, map, selftest and npm test pass", out)
        self.assertEqual(get(os.path.join(self.q, "registers-stale", self.sha + ".verdict")).strip(), out)
        self.assertEqual(self.log.split("\n")[:4], ["npm-ci ", "registers-refresh --check", "registers-refresh ",
                                                   "index --check --mode=main"])
        self.assertIn("selftest \nnpm-test \n", self.log)

    def test_each_failing_step_is_a_cached_not(self):
        for stub, why in (("index", "not index still fails"), ("counts", "not counts still fail"), ("map-check", "not map still fails"),
                          ("build", "not npm run build failed"), ("selftest", "not selftest still fails"),
                          ("npm-test", "not npm test (unit tests) fails")):
            with self.subTest(stub=stub):
                out = self.run_check({stub: 1})
                self.assertTrue(out.startswith(why), out)
                self.assertEqual(get(os.path.join(self.q, "registers-stale", self.sha + ".verdict")).strip(), out)

    def test_selftest_runs_after_the_build(self):
        self.run_check({"selftest": 1})
        self.assertIn("build \nselftest \n", self.log)

    def test_refresh_changes_another_file(self):
        self.assertTrue(self.run_check(refresh_writes="other.md").startswith("not the refresh changed other.md"))

    def test_aggregates_already_current(self):
        self.assertTrue(self.run_check({"registers-refresh": 0}).startswith("not aggregates are current"))

    def test_out_of_budget_is_a_cached_not(self):
        out = self.run_check(budget=0)   # budget 0 must not become "timeout 0" (no limit)
        self.assertEqual(out, "not out of time before regstale (budget 0s)")
        self.assertEqual(self.verdict_file(), out)

    def test_hanging_step_is_a_cached_time_out(self):
        out = self.run_check(budget=6, hang={"build": ""})
        self.assertTrue(out.startswith("not npm run build failed after the refresh timed out after ") or
                        out.startswith("not out of time before"), out)
        self.assertEqual(self.verdict_file(), out)

    def test_bloom_code_gets_no_queue_credentials(self):
        home = os.path.join(self.tmp, "callerhome"); os.makedirs(home, exist_ok=True)
        out = self.run_check(extra_env={"GH_TOKEN": "fake-gh-token-for-test", "GITHUB_TOKEN": "fake-github-token-for-test",
                                        "GH_CONFIG_DIR": home, "STUBCTL": self.ctl, "HOME": home})
        self.assertTrue(out.startswith("stale-only"), out)
        names = ("npm-ci", "registers-refresh", "index", "counts", "map-check", "build", "selftest", "npm-test")
        for name in names:
            with self.subTest(stub=name):
                env = json.loads(get(os.path.join(self.ctl, "env-" + name)))
                self.assertEqual(set(env) - BLOOM_ENV, set(), "only PATH, HOME, LANG, TZ and CI reach BLOOM code")
                self.assertNotIn("GH_TOKEN", env); self.assertNotIn("GITHUB_TOKEN", env)
                self.assertNotEqual(env["HOME"], home)
                self.assertTrue(env["HOME"].startswith(os.path.join(self.d, "wt.")), env["HOME"])
                self.assertEqual(env["CI"], "1")
        self.assertFalse(os.path.exists(json.loads(get(os.path.join(self.ctl, "env-npm-test")))["HOME"]), "the throwaway HOME is removed")

    def test_term_kills_a_step_that_ignores_it_and_removes_the_checkout(self):
        env = self.prepare(hang={"build": "ignore-term"})
        p = subprocess.Popen(["bash", os.path.join(ROOT, "hooks", "registers-stale.sh"), "49713948386", self.sha], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        pidf = os.path.join(self.ctl, "pid")
        try:
            for _ in range(600):
                if os.path.exists(pidf) and get(pidf).strip(): break
                time.sleep(0.1)
            else: self.fail("the build never started")
            pid = int(get(pidf))
            t0 = time.time(); p.send_signal(signal.SIGTERM); p.communicate(timeout=20)
            self.assertLess(time.time() - t0, 10, "TERM is handled at once, not after the step's own time-out")
        finally:
            if p.poll() is None: p.kill(); p.communicate()
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.d, self.sha + ".verdict")), "a killed verification caches nothing")
        self.assertCheckoutRemoved()
        for _ in range(50):
            try:
                with open("/proc/%d/stat" % pid) as f: alive = f.read().rsplit(")", 1)[1].split()[0] != "Z"
            except FileNotFoundError: alive = False
            if not alive: break
            time.sleep(0.1)
        self.assertFalse(alive, "the step that ignored TERM is killed")

    def test_leftover_checkout_of_a_killed_run_is_removed(self):
        def leftover():
            os.makedirs(self.d, exist_ok=True)
            for w in (os.path.join(self.d, "wt.oldrun", "src"), os.path.join(self.d, "wt.olderrun")):
                subprocess.run(["git", "-C", self.src, "worktree", "add", "-q", "--detach", w, self.sha], check=True, capture_output=True)
        self.assertTrue(self.run_check(before=leftover).startswith("stale-only"))

    def test_regstale_not_is_cached_without_a_checkout(self):
        with open(os.path.join(self.tmp, "log.txt"), "w") as f: f.write(LOG_28238A8E)
        try: out = self.run_check()
        finally:
            with open(os.path.join(self.tmp, "log.txt"), "w") as f: f.write(REAL)
        self.assertTrue(out.startswith("not gates (2"), out)
        self.assertEqual(self.log, "")


if __name__ == "__main__":
    unittest.main()
