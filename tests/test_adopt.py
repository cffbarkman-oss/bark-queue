"""adopt_migratable + gh guard path + programs toolchain props. Run: python3 -I tests/test_adopt.py"""
import os, sys, tempfile, importlib.util, json, subprocess
home = tempfile.mkdtemp(prefix="bqtest-ad-")
for d in ("state", "prompts"): os.makedirs(os.path.join(home, d))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({"agent_user": {"enabled": True, "adopted": True, "exclude_areas_re": "(^|,)programs/|Cargo\\.toml|Anchor\\.toml"}}, open(os.path.join(home, "settings.json"), "w"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(n, c):
    if not c: fails.append(n)
def run(*a, cwd=None): return subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout
o = os.path.join(home, "origin.git"); run("git", "init", "-q", "--bare", o)
w = os.path.join(home, "wt"); run("git", "clone", "-q", o, w); run("git", "-C", w, "config", "user.email", "a@b"); run("git", "-C", w, "config", "user.name", "a")
open(os.path.join(w, "f"), "w").write("1"); run("git", "-C", w, "add", "f"); run("git", "-C", w, "commit", "-qm", "c1"); run("git", "-C", w, "push", "-q", "origin", "HEAD:refs/heads/br")
bq.DRY = False; bq.resolve_model = lambda m: {"runner": "claude", "model": "opus"}
it = {"id": "x1", "model": "opus", "areas": "docs/a.md", "adopt": f"{w}|br"}
check("clean+pushed migrates", bq.adopt_migratable(it, w, "br"))
open(os.path.join(w, "g"), "w").write("u"); check("untracked file blocks", not bq.adopt_migratable(it, w, "br")); os.remove(os.path.join(w, "g"))
open(os.path.join(w, "f"), "w").write("2"); check("uncommitted change blocks", not bq.adopt_migratable(it, w, "br")); run("git", "-C", w, "checkout", "f")
run("git", "-C", w, "commit", "-q", "--allow-empty", "-m", "c2"); check("unpushed commit blocks", not bq.adopt_migratable(it, w, "br"))
run("git", "-C", w, "push", "-q", "origin", "HEAD:refs/heads/br"); check("pushed again migrates", bq.adopt_migratable(it, w, "br"))
check("missing remote branch blocks", not bq.adopt_migratable(it, w, "nope"))
check("programs item blocks", not bq.adopt_migratable(dict(it, areas="programs/x/"), w, "br"))
bq.resolve_model = lambda m: {"runner": "opencode", "model": "m"}; check("opencode item blocks", not bq.adopt_migratable(it, w, "br"))
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus"}
bq.SETTINGS["agent_user"]["adopted"] = False; check("setting off blocks", not bq.adopt_migratable(it, w, "br"))
# programs toolchain props only when enabled
bq.SETTINGS["agent_user"].update(adopted=True, programs_enabled=True)
bq.parse_tsv = lambda p: [{"id": "p1", "areas": "programs/curve/", "repo": "r"}]; bq.agent_tmpdir = lambda i: "/tmp/none"
subprocess.run = (lambda real: (lambda *a, **k: real(["true"], **{x: y for x, y in k.items() if x in ("capture_output", "cwd")})))(subprocess.run)
cmd = bq.sandbox_cmd("p1", "/srv/bark-work/wt/bq-p1", ["echo"], "bqa")
check("programs toolchain bound", any(c.startswith("BindReadOnlyPaths=/home/bark/.cargo") for c in cmd) and any("CARGO_HOME=/tmp/cargo-home" in c for c in cmd))
bq.SETTINGS["agent_user"]["programs_enabled"] = False
check("no toolchain when off", not any("/home/bark/.cargo" in c for c in bq.sandbox_cmd("p1", "/srv/bark-work/wt/bq-p1", ["echo"], "bqa")))
# BLOOM routing guard (owner 9 Dec 21:04): area mode lets BLOOM code through unless it sits in a tree bark-recon covers
bq.REPOS["BLOOM"] = {"trunk": "main", "slug": "x/y", "path": "/nonexistent"}; open(os.path.join(home, "prompts", "p.md"), "w").write("x")
bq.resolve_model = lambda m: {"runner": "claude", "model": "opus", "key": "opus"}
def bl(areas): return {"id": "b1", "repo": "BLOOM", "areas": areas, "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk", "adopt": "-", "title": "t", "commit_subject": "x"}
bq.SETTINGS.pop("bloom_guard", None)
check("default: BLOOM code held", (bq.item_reason(bl("phase-a/x/"), [], {}, {"BLOOM": []}) or "").startswith("held: BLOOM code work"))
bq.SETTINGS["bloom_guard"] = {"mode": "area", "recon_covered_prefixes": ["packages/", "programs/", "apps/", "review-tests/"]}
check("area mode: uncovered BLOOM area runs", bq.item_reason(bl("phase-a/x/,engineering/y.md"), [], {}, {"BLOOM": []}) is None)
check("area mode: recon-covered area held", "covered by bark-recon" in (bq.item_reason(bl("phase-a/x/,packages/z/"), [], {}, {"BLOOM": []}) or ""))
print("FAIL: " + ", ".join(fails) if fails else "adopt tests ok"); sys.exit(1 if fails else 0)
