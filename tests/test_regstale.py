import unittest
from bqlib.regstale import failed_gates, failed_jobs_reason, verdict

J = lambda n, c: {"name": n, "conclusion": c}
OK = [J("changes", "success"), J("build (22)", "success"), J("unit (22)", "skipped"), J("system (22)", "success")]


class RegStale(unittest.TestCase):
    def test_stale_only(self):
        jobs = OK + [J("gates (22)", "failure"), J("gates (24)", "failure"), J("CI result", "failure")]
        log = "gates (22)\tRun npm run check\t2026-12-16T03:00:00.0Z failed: index, counts\n"
        self.assertEqual(verdict(jobs, log)[0], "stale-only")

    def test_other_gate(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure")], "failed: index, unit tests")[0], "not")

    def test_other_job(self):
        jobs = OK + [J("gates (22)", "failure"), J("build (24)", "failure")]
        self.assertIn("build (24)", failed_jobs_reason(jobs))
        self.assertEqual(verdict(jobs, "failed: counts")[0], "not")

    def test_cancelled_job_is_not_ok(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "cancelled")], "failed: index")[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("gates (24)", "cancelled")], "failed: index")[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("system (24)", "timed_out")], "failed: index")[0], "not")

    def test_no_failed_line(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure")], "Error: something")[0], "not")

    def test_only_ci_result(self):
        self.assertEqual(verdict(OK + [J("CI result", "failure")], "failed: index")[0], "not")

    def test_no_jobs(self):
        self.assertEqual(verdict([], "failed: index")[0], "not")
        self.assertEqual(verdict(None, "failed: index")[0], "not")

    def test_parse_many_lines(self):
        self.assertEqual(failed_gates("a failed: index\nb failed: counts, index \n"), {"index", "counts"})


if __name__ == "__main__":
    unittest.main()
