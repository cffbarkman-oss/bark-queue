"""P1.1 hot-reload models.json and repos.json inside reload_settings().
Run: python3 -I tests/test_hot_reload.py (scratch BQ_HOME, no network)."""
import os, sys, json, tempfile, shutil, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqhot-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False, "poll_seconds": 30}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"opus": {"runner": "claude", "model": "opus", "effort": "high", "review": "opus"},
           "sonnet-medium": {"runner": "claude", "model": "sonnet", "effort": "medium", "review": "opus"}},
          open(os.path.join(home, "models.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_DRY="1")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []; bq.log = LOG.append

# identity: other modules imported MODELS/REPOS; reload must keep the same dict objects
import bqlib.settings as settings_mod
import bqlib.models as models_mod
import bqlib.github as github_mod
models_id, repos_id = id(settings_mod.MODELS), id(settings_mod.REPOS)
check("models.py imported the same MODELS object", models_mod.MODELS is settings_mod.MODELS)
check("github.py imported the same REPOS object", github_mod.REPOS is settings_mod.REPOS)
check("bqueue.MODELS is the settings MODELS object", bq.MODELS is settings_mod.MODELS)

# valid update: sonnet-medium -> opus-medium applies in place
json.dump({"opus": {"runner": "claude", "model": "opus", "effort": "high", "review": "opus"},
           "sonnet-medium": {"runner": "claude", "model": "opus", "effort": "medium", "review": "opus-medium"},
           "opus-medium": {"runner": "claude", "model": "opus", "effort": "medium", "review": "opus"}},
          open(os.path.join(home, "models.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"},
           "BLOOM": {"path": "/bloom", "slug": "o/BLOOM", "trunk": "main", "check": "true"}},
          open(os.path.join(home, "repos.json"), "w"))
bq.reload_settings()
check("valid models.json update is visible", bq.MODELS.get("sonnet-medium", {}).get("model") == "opus")
check("valid repos.json update is visible", "BLOOM" in bq.REPOS)
check("MODELS identity preserved after valid reload", id(bq.MODELS) == models_id and bq.MODELS is settings_mod.MODELS)
check("REPOS identity preserved after valid reload", id(bq.REPOS) == repos_id and bq.REPOS is settings_mod.REPOS)
check("imported models.MODELS sees the update", models_mod.MODELS.get("sonnet-medium", {}).get("model") == "opus")
check("imported github.REPOS sees the update", "BLOOM" in github_mod.REPOS)

# removed keys drop; existing keys update in place (no empty dict between clear and update)
json.dump({"opus": {"runner": "claude", "model": "opus", "effort": "low", "review": "opus"},
           "sonnet-medium": {"runner": "claude", "model": "opus", "effort": "medium", "review": "opus-medium"}},
          open(os.path.join(home, "models.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "changed"}},
          open(os.path.join(home, "repos.json"), "w"))
bq.reload_settings()
check("removed models.json key is dropped", "opus-medium" not in bq.MODELS)
check("existing models.json key updates in place", bq.MODELS.get("opus", {}).get("effort") == "low")
check("removed repos.json key is dropped", "BLOOM" not in bq.REPOS)
check("existing repos.json key updates in place", bq.REPOS.get("r", {}).get("check") == "changed")
check("MODELS identity preserved after key drop", id(bq.MODELS) == models_id)
check("REPOS identity preserved after key drop", id(bq.REPOS) == repos_id)

# invalid JSON: fail closed, keep last known-good
open(os.path.join(home, "models.json"), "w").write("{ not json")
open(os.path.join(home, "repos.json"), "w").write("[1, 2]")
LOG.clear()
bq.reload_settings()
check("invalid models.json keeps last good sonnet-medium route", bq.MODELS.get("sonnet-medium", {}).get("model") == "opus")
check("invalid repos.json keeps last good r entry", "r" in bq.REPOS and bq.REPOS["r"].get("check") == "changed")
check("invalid models.json logs a clear error", any("models.json unreadable or invalid" in m and "keeping the last good copy" in m for m in LOG))
check("invalid repos.json logs a clear error", any("repos.json unreadable or invalid" in m and "keeping the last good copy" in m for m in LOG))
check("identity preserved after invalid reload", id(bq.MODELS) == models_id and id(bq.REPOS) == repos_id)

# missing file: fail closed
os.remove(os.path.join(home, "models.json"))
os.remove(os.path.join(home, "repos.json"))
LOG.clear()
bq.reload_settings()
check("missing models.json keeps last good copy", bq.MODELS.get("sonnet-medium", {}).get("model") == "opus")
check("missing repos.json keeps last good copy", "r" in bq.REPOS and bq.REPOS["r"].get("check") == "changed")
check("missing models.json logs a clear error", any("models.json unreadable or invalid" in m for m in LOG))
check("missing repos.json logs a clear error", any("repos.json unreadable or invalid" in m for m in LOG))
check("identity preserved after missing-file reload", id(bq.MODELS) == models_id and id(bq.REPOS) == repos_id)

if fails:
    print("FAIL:", *fails, sep="\n  "); print("scratch home kept:", home); sys.exit(1)
shutil.rmtree(home, ignore_errors=True)
print("all probes pass")
