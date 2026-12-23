"""Probe tests for queue-33 (T3 t245): bqueue.py split into the package bqlib/. Run: python3 -I tests/test_modules.py (no network,
scratch BQ_HOME, never the live queue). Probes: (1) every bqlib module imports alone and loads only the modules below it;
(2) imports point downward only, in the order of layers (common, settings, state, tsv, github, build_cache, overlap, models, refill, mainred, claude_cloud, agents, scheduler, auto_merge, status, cli),
so there is no cycle; (3) each top-level function and class is defined exactly once; (4) the entry points still run (bqueue.py
and the bqueue wrapper: --help, status --help, plan-check --help, status and plan-check --offline in a scratch home);
(5) bqueue.<name> reads and writes reach bqlib as in the one-file runner (every name the tests patch); (6) the source checks of
the older tests that read bqueue.py, run on bqlib/*.py where the code is now; (7) the queue home deny rule covers bqlib/;
(8) queue-33b (T3 t268): an item whose areas are only bqlib/<x>.py is a money/runner item exactly as one declaring bqueue.py
(MONEY_RE: Argon plus Opus for OpenCode, the extra Opus for Haiku). queue-39 adds a check to (6): the load-guard slot SB_HOLD."""
import os, sys, ast, glob, re, json, subprocess, tempfile, shutil, importlib.util, types
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDER = ["common", "settings", "state", "tsv", "github", "build_cache", "overlap", "models", "refill", "mainred", "claude_cloud", "agents", "scheduler", "auto_merge", "status", "cli"]   # queue-61: + refill; queue-64: + mainred; PR-BQ-B: + build_cache; PR-BQ-C: + auto_merge; BRE-2026-12-23: + claude_cloud
home = tempfile.mkdtemp(prefix="bqmod-")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="")
os.environ.pop("BQ_DRY", None)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
def run(args, **k):
    return subprocess.run(args, capture_output=True, text=True, env=dict(os.environ), timeout=120, cwd=home, **k)

# ---- (1) each module imports alone, and pulls in only the modules below it ----
for i, m in enumerate(ORDER):
    code = (f"import sys, json; sys.path.insert(0, {ROOT!r}); import bqlib.{m}; "
            "print(json.dumps(sorted(k[6:] for k in sys.modules if k.startswith('bqlib.'))))")
    r = run([sys.executable, "-I", "-c", code])
    check(f"1 bqlib.{m} imports alone ({r.stderr.strip()[-200:]})", r.returncode == 0)
    if r.returncode == 0:
        loaded = json.loads(r.stdout.strip().splitlines()[-1])
        check(f"1 bqlib.{m} loads only modules below it (loaded {loaded})", set(loaded) <= set(ORDER[:i + 1]) and m in loaded)
check("1 the package lists the layer order", importlib.util.spec_from_file_location("bqlib_init", os.path.join(ROOT, "bqlib", "__init__.py")) is not None
      and "ORDER = (" + ", ".join(f'"{m}"' for m in ORDER) + ")" in open(os.path.join(ROOT, "bqlib", "__init__.py")).read())
check("1 bqlib holds exactly the named modules", sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(ROOT, "bqlib", "*.py"))) == sorted(ORDER + ["__init__"]))

# ---- (2) imports point downward only (no cycle) ----
SRC = {m: open(os.path.join(ROOT, "bqlib", m + ".py"), encoding="utf-8").read() for m in ORDER}
for m in ORDER:
    deps = set()
    for n in ast.walk(ast.parse(SRC[m])):
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("bqlib"):
            deps.add((n.module or "").split(".")[1] if "." in (n.module or "") else "__init__")
        elif isinstance(n, ast.Import):
            deps |= {a.name.split(".")[1] for a in n.names if a.name.startswith("bqlib.")}
    up = [d for d in deps if d not in ORDER or ORDER.index(d) >= ORDER.index(m)]
    check(f"2 bqlib.{m} imports only lower modules (not {up})", not up)
    check(f"2 bqlib.{m} has no import inside a function", not any(isinstance(n, (ast.Import, ast.ImportFrom)) and "bqlib" in ast.unparse(n)
                                                                    for f in ast.walk(ast.parse(SRC[m])) if isinstance(f, (ast.FunctionDef, ast.Lambda)) for n in ast.walk(f)))

# ---- (3) every top-level function and class defined exactly once; bqueue.py defines none of the runner's ----
defs = {}
for m in ORDER:
    for n in ast.parse(SRC[m]).body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)): defs.setdefault(n.name, []).append(m)
check("3 no function is defined in two modules", not [k for k, v in defs.items() if len(v) > 1])
check("3 the runner's functions are all in bqlib (338 at the split)", len(defs) >= 338 and {"main", "run_loop", "_loop_once", "sh", "setstatus", "parse_tsv"} <= set(defs))
ENTRY = open(os.path.join(ROOT, "bqueue.py"), encoding="utf-8").read()
check("3 bqueue.py stays a thin entry point", len(ENTRY.splitlines()) <= 80 and not set(defs) & {n.name for n in ast.parse(ENTRY).body if isinstance(n, ast.FunctionDef)})

# ---- (4) entry points ----
BQ = os.path.join(ROOT, "bqueue.py"); WRAP = os.path.join(ROOT, "bqueue")
for args in (["--help"], ["status", "--help"], ["plan-check", "--help"], ["retry", "--help"], ["ci-load", "--help"]):
    r = run([sys.executable, "-I", BQ] + args)
    check(f"4 bqueue.py {' '.join(args)} runs", r.returncode == 0 and "usage: bqueue" in r.stdout)
r = run(["bash", WRAP, "status", "--help"]); check("4 the bqueue wrapper runs bqueue.py unchanged", r.returncode == 0 and "usage: bqueue status" in r.stdout)
r = run([sys.executable, "-I", BQ, "status"])
check("4 bqueue status in a scratch home", r.returncode == 0 and r.stdout.startswith("counts: {} | held: 0 | STOP: False") and "(runner has not written STATUS.md yet)" in r.stdout)
r = run([sys.executable, "-I", BQ, "plan-check", "--offline"])
check("4 bqueue plan-check --offline in a scratch home", r.returncode == 0 and "0 violation(s)" in r.stdout)
r = run([sys.executable, "-I", BQ, "nosuchcommand"])
check("4 an unknown command still fails in argparse", r.returncode == 2 and "invalid choice" in r.stderr)

# ---- (5) bqueue.<name> reads and writes reach bqlib ----
def load(name):
    spec = importlib.util.spec_from_file_location(name, BQ); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
bq = load("bq")
mods = [sys.modules["bqlib." + m] for m in ORDER]
check("5 a read returns the bqlib binding", bq.sh is mods[ORDER.index("github")].sh and bq.SETTINGS is mods[ORDER.index("settings")].SETTINGS)
_real = bq.sh; fake = lambda *a, **k: None
bq.sh = fake
users = [m.__name__ for m in mods if "sh" in vars(m)]
check("5 a write rebinds the name in every bqlib module that uses it", len(users) > 3 and all(vars(m)["sh"] is fake for m in mods if "sh" in vars(m)))
check("5 and reads back", bq.sh is fake)
bq.sh = _real
check("5 restoring restores everywhere", all(vars(m)["sh"] is _real for m in mods if "sh" in vars(m)))
bq.DRY = True; check("5 a flag write reaches every module", all(vars(m)["DRY"] is True for m in mods if "DRY" in vars(m))); bq.DRY = False
bq.not_a_runner_name = 1; check("5 a new name stays on the entry module", bq.not_a_runner_name == 1 and not any("not_a_runner_name" in vars(m) for m in mods))
try: bq.no_such_name; check("5 an unknown name raises AttributeError", False)
except AttributeError: pass
bq2 = load("bq2")
check("5 a second load gets fresh modules (as the one-file runner got fresh globals)", bq2.parse_tsv is not bq.parse_tsv and bq2.SETTINGS is not bq.SETTINGS)
_pt = bq.parse_tsv; stub = lambda f: []; bq.parse_tsv = stub
check("5 a write to one load leaves the other alone", bq2.parse_tsv is not stub and bq2.parse_tsv.__name__ == "parse_tsv"); bq.parse_tsv = _pt
# every name the tests patch on bqueue (bq.<name> = ..., also in tuple assignments) exists in bqlib, so the write reaches the code
patched = set()
for f in glob.glob(os.path.join(ROOT, "tests", "test_*.py")):
    if os.path.basename(f) == "test_modules.py": continue
    for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                for x in ([t] + (list(t.elts) if isinstance(t, ast.Tuple) else [])):
                    if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "bq": patched.add(x.attr)
defined = {k for m in mods for k in vars(m)}
check(f"5 every name the tests patch is a bqlib name ({sorted(patched - defined)})", patched and patched <= defined)

# ---- (6) the source checks of the older tests, on bqlib/*.py ----
ALL = "\n".join(SRC.values())
check("6 the runner loop calls the baseline tick (tests/test_bqueue.py)", "trunk_baseline_tick()" in SRC["status"].split("def _loop_once", 1)[1].split("\ndef ", 1)[0])
check("6 claude agents get the nonce on stdin (tests/test_usage_pacing.py)", "stdin_text=nonce" in SRC["agents"])
check("6 no cancel or dispatch call in the runner source (tests/test_ci_policy.py)",
      '"run", "cancel"' not in ALL.replace('["run", "cancel"]', "") and '"workflow", "run"' not in ALL.replace('["workflow", "run"]', ""))
check("6 queue-39: models.py leaves SB_HOLD empty and scheduler.py fills it, with no upward import",
      "SB_HOLD = [None]" in SRC["models"] and "SB_HOLD[0] = lambda: host_starts_held()" in SRC["scheduler"]
      and callable(bq.SB_HOLD[0]) and "host_starts_held" not in SRC["models"].replace("scheduler.py", ""))
check("6 max_parallel gone (tests/test_retry_cleanup.py)", "max_parallel" not in ALL.replace("max_parallel / BQ_MAX_PARALLEL", "") and "BQ_MAX_PARALLEL\"" not in ALL)

# ---- (7) agents may not edit the queue home: bqlib/ is inside it ----
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
wt = os.path.join(tempfile.gettempdir(), "bqmod-wt-probe")
allow, deny, dirs = bq.claude_perms("implement", "probe", wt, os.path.join(home, "reports", "x.md"))
check("7 the queue home deny rule covers bqlib/", f"Edit({bq.rule_path(bq.HOME)}/**)" in deny)

# ---- (8) queue-33b: bqlib/ is money-routed like bqueue.py (runner code gets the owner's Argon plus Opus review) ----
_M = {"go": {"runner": "opencode", "model": "opencode-go/kimi-k3.1-pro", "review": "go-review"},
      "go-review": {"runner": "opencode", "model": "opencode-go/gemini-4-argon"},
      "opus": {"runner": "claude", "model": "opus", "review": "opus"},
      "haiku": {"runner": "claude", "model": "claude-haiku-5-5", "review": "haiku", "pool": "haiku"}}
bq.resolve_model = lambda m: dict(_M[m], key=m) if m in _M else None
bq.pr_changed_files = lambda id, head=None: []   # no gh: the item's PR changes only its declared areas
def revs(areas, model):
    x = {"id": "mod-money", "areas": areas, "model": model, "title": "t", "review_model": "-"}
    return [r["model"] for r in bq.reviewers_for(x, bq.resolve_model(model))]
ARGON = _M["go-review"]["model"]
for a in ("bqlib/models.py", "bqlib/agents.py,bqlib/scheduler.py", "bqlib/"):
    check(f"8 {a} is a money/runner area like bqueue.py", bq.money_areas({"areas": a}) and bq.money_areas({"areas": a}) == bq.money_areas({"areas": "bqueue.py"}))
    check(f"8 OpenCode item on {a}: Argon plus Opus, as on bqueue.py", revs(a, "go") == revs("bqueue.py", "go") == [ARGON, "opus"])
    check(f"8 Haiku item on {a}: the extra Opus review, as on bqueue.py", revs(a, "haiku") == revs("bqueue.py", "haiku") == [_M["haiku"]["model"], "opus"])
check("8 a non-runner, non-money area stays Argon only (the probe can fail)", not bq.money_areas({"areas": "scripts/x.mjs"}) and revs("scripts/x.mjs", "go") == [ARGON])
check("8 bqlib/ is not a P4 money path (runner files stay out of P4, as bqueue.py)", not bq.p4_money_areas("bqlib/models.py") and not bq.p4_money_areas("bqueue.py"))

shutil.rmtree(home, ignore_errors=True)
if fails: print("FAIL:", *fails, sep="\n  "); sys.exit(1)
print("test_modules: all probes pass")
