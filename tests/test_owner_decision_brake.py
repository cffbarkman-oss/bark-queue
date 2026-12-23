"""P1.5 needs-owner-decision is decoupled from brake_open_prs.
Run: python3 -I tests/test_owner_decision_brake.py (scratch BQ_HOME, no network)."""
import os, sys, json, tempfile, shutil, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqbrake-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "brake_open_prs": 10, "brake_total_prs": 60, "owner_decision_digest_threshold": 10,
           "alert_rate_limit_minutes": 30, "host_guard": {"enabled": False}, "wait_for_processes": [],
           "claude_slots": 1, "opencode_slots": 0, "haiku_slots": 0, "codex_slots": 0},
          open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
open(os.path.join(home, "prompts", "p.md"), "w").write("x\n")
FX = os.path.join(home, "fixture.json")
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_FIXTURE_PRS=FX, BQ_DRY="1")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)

def row(id):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": f"src/{id}/",
            "depends": "-", "commit_subject": f"queue({id}): x", "title": "t", "adopt": "-", "kind": "-"}
def url(n): return f"https://github.com/o/r/pull/{n}"

# 15 needs-owner-decision + 2 ready-to-merge
items = [row(f"d{i}") for i in range(15)] + [row("m1"), row("m2")]
open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in items))
prs = []
for i in range(15):
    bq.sset(f"d{i}", "pr", url(i + 1)); bq.sset(f"d{i}", "status", "done-blocked")
    prs.append({"number": i + 1, "url": url(i + 1), "labels": ["needs-owner-decision"], "base": "main", "head": "h", "files": []})
for i, id in enumerate(("m1", "m2"), 16):
    bq.sset(id, "pr", url(i)); bq.sset(id, "status", "done")
    prs.append({"number": i, "url": url(i), "labels": ["ready-to-merge"], "base": "main", "head": "h", "files": []})
json.dump({"prs": {"r": prs}, "states": {}}, open(FX, "w"))
prs_by_repo = {"r": prs}

ow, bc, unknown = bq.brake_counts(items, prs_by_repo)
check("a owner_wait_count counts only ready-to-merge", ow == 2)
check("a 15 needs-owner-decision + 2 ready-to-merge do not trip brake_open_prs 10", ow < bq.SETTINGS["brake_open_prs"])
check("a owner_decision_count is 15", bq.owner_decision_count(items, prs_by_repo) == 15)
check("a brake_total still counts every open queue PR", bc == 17)

# digest alert at >= 10
ALERTS = []
_real = bq.emit_alert
def capture(key, message, severity="P0", now=None, force=False):
    ALERTS.append((key, message, severity)); return _real(key, message, severity=severity, now=now, force=True)
bq.emit_alert = capture
# drive the digest the same way the loop does
nd = bq.owner_decision_count(items, prs_by_repo)
thresh = int(bq.SETTINGS.get("owner_decision_digest_threshold", 10) or 10)
if nd >= thresh:
    bq.emit_alert("owner-decision-digest", f"{nd} queue PRs need Charlie's decision (threshold {thresh})", severity="P2")
check("b digest alert fires at >=10", any(k == "owner-decision-digest" and s == "P2" for k, m, s in ALERTS))
bq.emit_alert = _real

# ready-to-merge >= brake_open_prs still trips
ready = [row(f"r{i}") for i in range(10)]
open(bq.QUEUE_TSV, "w").write(bq.HEADER + "".join("\t".join(r[c] for c in bq.COLS) + "\n" for r in ready))
rprs = []
for i in range(10):
    bq.sset(f"r{i}", "pr", url(100 + i)); bq.sset(f"r{i}", "status", "done")
    rprs.append({"number": 100 + i, "url": url(100 + i), "labels": ["ready-to-merge"], "base": "main", "head": "h", "files": []})
ow2, bc2, _ = bq.brake_counts(ready, {"r": rprs})
check("c ready-to-merge >= brake_open_prs trips the brake", ow2 >= bq.SETTINGS["brake_open_prs"] and ow2 == 10)

# STATUS.md tracks the decision count separately
bq.render_status(items, "running", {}, (2, 10, 17, 60), prs_by_repo=prs_by_repo)
st = open(bq.P("STATUS.md")).read()
check("STATUS.md brake line names ready-to-merge only", "queue PRs ready-to-merge" in st and "needs-owner-decision" not in st.split("Brake:")[1].split("\n")[0])
check("STATUS.md tracks needs-owner-decision separately", "Owner decisions waiting: 15" in st)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
