"""PR #97 follow-up: implement and fix prompts override item-level full-check instructions; the promotion pool is matched by name.
Run: python3 -I tests/test_full_check_override.py

Offline: scratch BQ_HOME. Nothing here starts an agent."""
import os, sys, json, shutil, tempfile, importlib.util, unittest, atexit, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="bqfco-"))
atexit.register(shutil.rmtree, BASE, True)
home = os.path.join(BASE, "home")
for d in ("state", "prompts", "logs", "reports"): os.makedirs(os.path.join(home, d))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  TMPDIR=os.path.join(BASE, "tmp"))
os.makedirs(os.environ["TMPDIR"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
AG = sys.modules["bqlib.agents"]; SCH = sys.modules["bqlib.scheduler"]; ST = sys.modules["bqlib.settings"]

def src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f: return f.read()

class Override(unittest.TestCase):
    def test_override_comes_after_the_item_text_and_names_the_override(self):
        item = "3. Run the full check yourself: npm run check must be green.\nDONE: npm run check passes.\n"
        out = AG.with_full_check_override("template\n\n# ITEM PROMPT\n\n" + item, {"id": "x", "kind": "code"})
        self.assertIn(item, out)                                   # item text unchanged
        self.assertGreater(out.index("Runner override (implement and fix only)"), out.index("DONE: npm run check passes."))
        self.assertTrue(out.endswith(AG.FULL_CHECK_OVERRIDE))
        for s in ("do not run it yourself", "overrides any instruction in the item prompt above", "numbered steps", "DONE criteria",
                  "npm run typecheck", "pending or unavailable"):
            self.assertIn(s, AG.FULL_CHECK_OVERRIDE, s)

    def test_research_items_are_untouched(self):
        self.assertEqual(AG.with_full_check_override("p", {"id": "r", "kind": "research"}), "p")

    def test_every_implement_and_fix_assembly_gets_the_override(self):
        a = src("bqlib/agents.py")
        self.assertIn("impl_t_full = with_full_check_override(impl_t_full, it)", a)
        self.assertIn("_fp = with_full_check_override(_fp, it)", a)
        self.assertIn("fprompt = with_full_check_override(fprompt, it)", a)
        # review prompts keep the item text as written
        self.assertEqual(a.count("with_full_check_override("), 4)   # the definition plus the implement, pre-review-fix and fix assemblies
        self.assertNotIn("Runner override (implement and fix only)", src("templates/review.md"))

    def test_templates_do_not_ask_implementers_for_the_full_check(self):
        impl, fix = src("templates/implement.md"), src("templates/fix.md")
        for name, text in (("implement", impl), ("fix", fix)):
            self.assertIn("Leave the full", text, name)
            self.assertIn("do not run it yourself", text, name)
            self.assertNotIn("mandatory", text, name)
            self.assertNotIn("run the full check yourself", text, name)
        self.assertIn("npm run typecheck", impl)
        self.assertIn("npm run typecheck", fix)
        self.assertIn("otherwise pending or unavailable", impl)

    def test_verified_output_does_not_tell_implementers_to_run_the_full_check(self):
        c = src("bqlib/cli.py")
        self.assertNotIn("run the full check yourself", c)
        self.assertEqual(c.count("leave the full check to the runner; do not run it yourself"), 3)
        # status and reason stay
        self.assertIn("is stale (its runner is gone)", c)
        self.assertIn("ended without a usable result", c)

    def test_reviewer_fallback_is_unchanged(self):
        self.assertIn("Targeted tests are still yours to run.", src("bqlib/agents.py"))   # vc_review_note keeps the reviewer fallback

class PromoPool(unittest.TestCase):
    def setUp(self):
        self.saved = ST.SETTINGS.get("claude_pools")
    def tearDown(self):
        if self.saved is None: ST.SETTINGS.pop("claude_pools", None)
        else: ST.SETTINGS["claude_pools"] = self.saved
        ST._POOLS["v"] = (None, None, "")

    def pools(self, first, second):
        ST.SETTINGS["claude_pools"] = [{"name": first}, {"name": second, "config_dir": "/home/bark-agent/.claude-pool2"}]
        ST._POOLS["v"] = (None, None, "")
        return ST.claude_pools()

    def test_matches_configured_name_even_when_names_are_swapped(self):
        p = {"pool": "pool1"}
        ps = self.pools("pool2", "pool1")
        with ST.pool_scope(ps[0]): self.assertFalse(SCH.pace_promo_pool(p))   # first pool is named pool2
        with ST.pool_scope(ps[1]): self.assertTrue(SCH.pace_promo_pool(p))    # second pool is named pool1
        ps = self.pools("pool1", "pool2")
        with ST.pool_scope(ps[0]): self.assertTrue(SCH.pace_promo_pool(p))
        with ST.pool_scope(ps[1]): self.assertFalse(SCH.pace_promo_pool(p))
        with ST.pool_scope(None): self.assertTrue(SCH.pace_promo_pool(p))     # default: first pool, named pool1

    def test_plan_window_and_weighting(self):
        ends = datetime.datetime(2027, 1, 4, 1, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1))).timestamp()
        start = datetime.datetime(2026, 12, 31, 7, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1))).timestamp()
        c = {"promo_end": {"pool": "pool1", "plan_from": start, "ends": ends, "factor": 2.0}}
        ps = self.pools("pool1", "pool2")
        with ST.pool_scope(ps[0]):
            self.assertIsNone(SCH.pace_promo(c, start - 1))
            pr = SCH.pace_promo(c, start)
            self.assertIsNotNone(pr)
            self.assertIsNone(SCH.pace_promo(c, ends))
            # 10 h left, 4 h of them before the promotion ends: 4 + 2 * 6 = 16
            self.assertAlmostEqual(SCH.pace_plan_hours(pr, ends - 4 * 3600, 10.0), 16.0)
            self.assertAlmostEqual(SCH.pace_plan_hours(None, ends, 10.0), 10.0)
        with ST.pool_scope(ps[1]):
            self.assertIsNone(SCH.pace_promo(c, start))

if __name__ == "__main__":
    unittest.main()
