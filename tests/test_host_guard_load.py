"""queue-47-load-guard-loadavg (T3 t302, 13 Dec 2026, under Charlie t228u): load guard v2 also holds Claude starts on load5.
Run: python3 -I tests/test_host_guard_load.py

A scratch BQ_HOME (dry run). host_update() is fed hand-made snapshots (16 CPUs) and the hold flags / host_hold_reason are read.
Probes:
 (1) load5 = 2.0 x nproc with low PSI/busy: the claude pool is held (haiku shares it), the opencode pool is not (off by default);
 (2) load5 = 1.3 x nproc while held: still held (hysteresis, release at 1.2 x nproc);
 (3) load5 = 1.0 x nproc and PSI/busy released: released; load low but PSI/busy not yet released: still held;
 (4) load5 missing: exactly the old PSI/busy behaviour (no hold at low PSI, "no pressure data" release, saturation holds);
 (5) PSI/busy saturation still holds with low load, and its release waits for load too;
 (6) host_guard.enabled=false: host_hold_reason is None whatever the flags;
 (7) the throttle (one trickle start per trickle_minutes) and the memory hard stop are unchanged; a flip logs once;
 (8) settings.host_guard overrides the thresholds; opencode_load5_hold_per_cpu turns the load hold on for opencode."""
import os, tempfile, importlib.util, json, shutil, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqhostload-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
SETTINGS_FILE = os.path.join(home, "settings.json")
BASE_SETTINGS = {"claude_slots": 5}
json.dump(BASE_SETTINGS, open(SETTINGS_FILE, "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
FX = os.path.join(home, "fixture.json")
json.dump({"prs": {"r": []}, "states": {}}, open(FX, "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0", BQ_FIXTURE_PRS=FX)
for k in ("BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []
bq.log = lambda m: LOG.append(m)

N = 16; NOW = time.time()
def settings(**guard):
    s = json.loads(json.dumps(BASE_SETTINGS))
    if guard: s["host_guard"] = guard
    json.dump(s, open(SETTINGS_FILE, "w")); bq.reload_settings()
def reset(claude=False, opencode=False):
    H = bq._HOST; H["hold"].update(claude=claude, opencode=opencode, mem=False); H["since"].clear(); H["snap"].clear()
    H["trickle"].update(claude=NOW, opencode=NOW, haiku=NOW)   # a start just now: the throttle is in force during a hold
    LOG.clear()
LOW = {"psi_cpu10": 20.0, "psi_cpu60": 30.0, "busy": 50.0}       # PSI/busy hold and release both say "fine"
SAT = {"psi_cpu10": 95.0, "psi_cpu60": 95.0, "busy": 99.0}       # PSI/busy saturated
MID = {"psi_cpu10": 70.0, "psi_cpu60": 70.0, "busy": 93.0}       # neither saturated nor released (between the claude thresholds)
def upd(cpu, load=None, nproc=N, **extra):
    h = {"t": NOW, "nproc": nproc, "mem_avail_mb": 20000, "psi_io_full60": 0.0}; h.update(cpu); h.update(extra)
    if load is not None: h["load1"] = h["load5"] = load * nproc
    bq._HOST["snap"].clear(); bq._HOST["snap"].update(h); bq.host_update(h); return dict(bq._HOST["hold"])
held = lambda p: bq._HOST["hold"][p]
def reason(pool, at=NOW): return bq.host_hold_reason(pool, at)

settings()
cfg = bq.host_cfg()
check("0 defaults: load5 hold 1.5, release 1.2 per CPU, opencode load hold off",
      cfg["load5_hold_per_cpu"] == 1.5 and cfg["load5_release_per_cpu"] == 1.2 and cfg["opencode_load5_hold_per_cpu"] is None)

# ---- (1) load5 = 2.0 x nproc, low PSI/busy: claude (and haiku) held, opencode not ----
reset(); upd(LOW, 2.0)
check("1 load5 2.0 x nproc, low PSI/busy: claude held", held("claude"))
check("1 opencode pool keeps its PSI/busy-only guard", not held("opencode"))
check("1 claude and haiku starts throttled", reason("claude") and reason("haiku") and reason("claude").startswith("host busy"))
check("1 opencode starts not throttled", reason("opencode") is None)
check("1 the flip is logged once with the load", len(LOG) == 1 and "claude starts held" in LOG[0] and "load5 32.0 on 16 CPUs" in LOG[0])
upd(LOW, 2.0); upd(LOW, 2.2)
check("1 still high on the next polls: no new log line", len(LOG) == 1 and held("claude"))
# exactly at the hold line is not above it
reset(); upd(LOW, 1.5)
check("1 load5 exactly 1.5 x nproc does not hold", not held("claude"))
reset(); upd(LOW, 1.51)
check("1 load5 just above 1.5 x nproc holds", held("claude"))

# ---- (2) hysteresis: 1.3 x nproc while held stays held; 1.3 x nproc while open does not hold ----
reset(); upd(LOW, 2.0); upd(LOW, 1.3)
check("2 load5 1.3 x nproc while held: still held", held("claude") and len(LOG) == 1)
reset(); upd(LOW, 1.3)
check("2 load5 1.3 x nproc while open: not held", not held("claude") and not LOG)

# ---- (3) release: load at or below 1.2 x nproc AND the PSI/busy release ----
reset(); upd(LOW, 2.0); upd(LOW, 1.0)
check("3 load5 1.0 x nproc and PSI/busy released: released", not held("claude"))
check("3 release logged once", len(LOG) == 2 and "claude starts released" in LOG[1])
check("3 released: starts allowed", reason("claude") is None and reason("haiku") is None)
reset(); upd(LOW, 2.0); upd(LOW, 1.2)
check("3 load5 exactly 1.2 x nproc releases", not held("claude"))
reset(); upd(LOW, 2.0); upd(MID, 1.0)
check("3 load low but PSI/busy not released (pressure 70%, busy 93%): still held", held("claude"))
upd(LOW, 1.0)
check("3 then PSI/busy released too: released", not held("claude"))

# ---- (4) load5 missing: the old behaviour ----
reset(); upd(LOW)
check("4 no load5, low PSI/busy: open", not held("claude") and not held("opencode") and not LOG)
reset(); upd(SAT)
check("4 no load5, PSI/busy saturated: both pools held", held("claude") and held("opencode"))
upd(MID)
check("4 no load5, held, between thresholds: claude still held", held("claude"))
upd(LOW)
check("4 no load5, PSI/busy released: released", not held("claude") and not held("opencode"))
reset(claude=True, opencode=True); upd({})
check("4 no load5 and no pressure data: released as before", not held("claude") and not held("opencode") and "no pressure data" in LOG[0])

# ---- (4b) load5 present but no pressure data: the load hold still works for claude, opencode releases as before ----
reset(); upd({}, 2.0)
check("4b no pressure data, load5 2.0 x nproc: claude held, opencode open", held("claude") and not held("opencode"))
upd({}, 1.3)
check("4b no pressure data, load5 1.3 x nproc: still held", held("claude"))
upd({}, 1.0)
check("4b no pressure data, load5 1.0 x nproc: released", not held("claude"))

# ---- (5) PSI/busy saturation still holds with low load; its release now also needs load at or below 1.2 x nproc ----
reset(); upd(SAT, 0.5)
check("5 PSI/busy saturated, load5 0.5 x nproc: both pools held", held("claude") and held("opencode"))
check("5 the hold reason names the CPU", "CPU saturated" in LOG[0])
upd(LOW, 0.5)
check("5 PSI/busy released, load low: both released", not held("claude") and not held("opencode"))
reset(); upd(SAT, 1.4); upd(LOW, 1.4)
check("5 held by PSI, PSI released but load5 1.4 x nproc: claude still held, opencode released", held("claude") and not held("opencode"))

# ---- (6) host_guard.enabled=false: no throttle at all, as before ----
settings(enabled=False)
reset(); upd(LOW, 2.5)
check("6 enabled=false: claude and haiku never throttled", reason("claude") is None and reason("haiku") is None)
reset(); upd(SAT, 2.5)
check("6 enabled=false, saturated and high load: still no throttle", reason("claude") is None and reason("opencode") is None)
settings()

# ---- (7) throttle and memory hard stop unchanged ----
reset(); upd(LOW, 2.0)
tm = bq.host_cfg()["trickle_minutes"] * 60
check("7 held: throttled right after a start", reason("claude", NOW + 1) is not None)
check("7 held: one trickle start after trickle_minutes", reason("claude", NOW + tm) is None)
bq.host_note_start("haiku", NOW + tm)
check("7 a haiku start resets the claude-pool trickle", reason("claude", NOW + tm + 1) is not None)
reset(); upd(LOW, 0.5, mem_avail_mb=1000)
check("7 memory below mem_hard_mb: hard stop, even with low load", (reason("claude") or "").startswith("host memory critically low"))
reset(); upd(LOW, 2.0, mem_avail_mb=1000)
check("7 hard stop with high load: still the hard stop, trickle or not", (reason("claude", NOW + tm) or "").startswith("host memory critically low"))

# ---- (8) overrides through settings.host_guard ----
settings(load5_hold_per_cpu=99, load5_release_per_cpu=98)
reset(); upd(LOW, 3.0)
check("8 thresholds set very high: load never holds (the undo)", not held("claude"))
settings(load5_hold_per_cpu=None)
reset(); upd(LOW, 3.0)
check("8 load5_hold_per_cpu null: load hold off", not held("claude"))
settings(load5_hold_per_cpu=2.0, load5_release_per_cpu=1.0)
reset(); upd(LOW, 1.8)
check("8 hold 2.0: 1.8 x nproc does not hold", not held("claude"))
upd(LOW, 2.1); upd(LOW, 1.1)
check("8 release 1.0: 1.1 x nproc stays held", held("claude"))
upd(LOW, 1.0)
check("8 release 1.0: 1.0 x nproc releases", not held("claude"))
settings(opencode_load5_hold_per_cpu=1.5, opencode_load5_release_per_cpu=1.2)
reset(); upd(LOW, 2.0)
check("8 opencode load hold opted in: opencode held too", held("opencode") and held("claude") and reason("opencode") is not None)
upd(LOW, 1.3)
check("8 opencode hysteresis", held("opencode"))
upd(LOW, 1.0)
check("8 opencode released", not held("opencode") and not held("claude"))
settings()

# ---- (9) host_sample records nproc for host_update ----
h = bq.host_sample()
check("9 host_sample records nproc", h.get("nproc") == (os.cpu_count() or 1))
h2 = dict(h); h2.pop("nproc"); h2.update(LOW, load5=2.0 * (os.cpu_count() or 1)); reset(); bq.host_update(h2)
check("9 a snapshot without nproc falls back to os.cpu_count()", held("claude"))

shutil.rmtree(home, ignore_errors=True)
if fails:
    print("FAIL:"); [print("  " + f) for f in fails]; raise SystemExit(1)
print("all probes pass")
