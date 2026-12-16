import importlib.util, os, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("regstale", os.path.join(ROOT, "hooks", "regstale.py"))
rs = importlib.util.module_from_spec(spec); spec.loader.exec_module(rs)
failed_gates, failed_jobs_reason, verdict = rs.failed_gates, rs.failed_jobs_reason, rs.verdict

J = lambda n, c: {"name": n, "conclusion": c}
OK = [J("changes", "success"), J("light", "skipped"), J("build (22)", "success"), J("unit (22)", "success"), J("system (22)", "success")]
L22 = "gates (22)\tRun npm run check\t2026-12-16T03:00:00.0Z failed: index, counts\n"
L24 = "gates (24)\tRun npm run check\t2026-12-16T03:00:00.0Z failed: counts\n"


class RegStale(unittest.TestCase):
    def test_stale_only(self):
        jobs = OK + [J("gates (22)", "failure"), J("gates (24)", "failure"), J("CI result", "failure")]
        self.assertEqual(verdict(jobs, L22 + L24)[0], "stale-only")

    def test_each_gates_job_must_name_its_gates(self):
        jobs = OK + [J("gates (22)", "failure"), J("gates (24)", "failure")]
        self.assertEqual(verdict(jobs, L22)[0], "not")   # gates (24) failed before check-all: no line of its own

    def test_other_gate(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure")], "gates (22)\tx\tfailed: index, unit tests")[0], "not")

    def test_other_job(self):
        jobs = OK + [J("gates (22)", "failure"), J("build (24)", "failure")]
        self.assertIn("build (24)", failed_jobs_reason(jobs))
        self.assertEqual(verdict(jobs, L22)[0], "not")

    def test_skipped_job_other_than_light_is_not_ok(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("system (24)", "skipped")], L22)[0], "not")

    def test_cancelled_job_is_not_ok(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "cancelled")], L22)[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("gates (24)", "cancelled")], L22)[0], "not")
        self.assertEqual(verdict(OK + [J("gates (22)", "failure"), J("system (24)", "timed_out")], L22)[0], "not")

    def test_no_failed_line(self):
        self.assertEqual(verdict(OK + [J("gates (22)", "failure")], "gates (22)\tx\tError: something")[0], "not")

    def test_only_ci_result(self):
        self.assertEqual(verdict(OK + [J("CI result", "failure")], L22)[0], "not")

    def test_no_jobs(self):
        self.assertEqual(verdict([], L22)[0], "not")
        self.assertEqual(verdict(None, L22)[0], "not")

    def test_parse(self):
        self.assertEqual(failed_gates("a failed: index\nb failed: counts, index \n"), {"index", "counts"})
        self.assertEqual(failed_gates(L22 + L24, job="gates (24)"), {"counts"})


if __name__ == "__main__":
    unittest.main()
