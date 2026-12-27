"""cw-quiet-lane-walk: the inactivity guard reads CPU growth first and walks the worktree only when CPU did not grow.
Run: python3 -I tests/test_quiet_lane_walk.py (scratch BQ_HOME, a fake clock and fake process, no network)

The kill decision must be the one the loop took before. before_change() below is that loop, word for word. Both run on the same
scripted ticks; per tick: output or not, CPU growth or not, a worktree write (none, now, a file dated in the future), a
transcript write or not.
 1  every script of three ticks, for two inactivity limits: same return code, same tick, same clock
 2  long random scripts (fixed seed): the same
 3  the walk runs exactly when output is quiet and CPU did not grow; never more often than before
 4  a run that only writes files is still kept, a run that does nothing is still killed, the wall-clock limit still holds
 I1-I6  the invariants of the CPU accounting in docs/howto.d/cw-quiet-lane-walk.md"""
import os, json, random, shutil, tempfile, itertools, subprocess, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqwalk-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
json.dump({"secret_scan": False}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
shutil.copy(os.path.join(ROOT, "models.json"), home)
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_PUBLISHED_AREAS="")
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
import bqlib.agents as A
fails = []
def check(name, cond):
    if not cond: fails.append(name)

T0, POLL = 1_000_000.0, 15.0
class World:
    """One scripted run. A tick is (output, CPU 0 none / 1 grew / 2 a tenth of the step that counts, worktree write: 0 none / 1 now / 2 dated an hour ahead, transcript write)."""
    pid = 1
    def __init__(self, ticks): self.ticks, self.n, self.now, self.walks, self.quiet = ticks, 0, T0, 0, []; self.io = self.wt = self.tx = T0; self.cpu = 0
    def time(self): return self.now
    def wait(self, timeout=None):
        if self.n >= len(self.ticks): return 0
        out, cpu, wt, tx = self.ticks[self.n]; self.n += 1; self.now += timeout
        if out: self.io = self.now
        self.cpu += (0, A.CPU_PROGRESS_NSEC, A.CPU_PROGRESS_NSEC // 10)[cpu]
        if wt: self.wt = self.now + (3600 if wt == 2 else 0)
        if tx: self.tx = self.now
        raise subprocess.TimeoutExpired("agent", timeout)
    def walk(self, wt): self.walks += 1; self.quiet.append(self.n); return self.wt
W = [None]
REAL_TIME = A.time
A.time = type("Clock", (), {"time": staticmethod(lambda: W[0].now)})
A._file_mtime = lambda path: W[0].io
A.latest_worktree_mtime = lambda wt: W[0].walk(wt)
A.agent_cpu_nsec = lambda p, id=None, sandboxed=False: W[0].cpu
REAL_SYSTEMD, REAL_GROUP = A._systemd_cpu_nsec, A._group_cpu
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: W[0].cpu
A._group_cpu = lambda p: (_ for _ in ()).throw(AssertionError("no /proc scan in the scripted runs"))
A.claude_transcript_mtime = lambda sids=None: W[0].tx
A.item_claude_sids = lambda id, sid: ["s"]
A._stop_agent_run = lambda p, id, sandboxed: None
A.log = lambda m: None

def before_change(p, poll, idle, wall):
    """wait_agent_process as it was at aa56d15, from its set-up to its kill (logging and the stop call left out)."""
    time, sandboxed, id, wt = A.time, True, "x", "wt"
    started = time.time()
    last_io = max(A._file_mtime("o"), A._file_mtime("e"), started)
    last_prog = last_io
    last_cpu = A.agent_cpu_nsec(p, id=id, sandboxed=sandboxed)
    last_tx = A.claude_transcript_mtime()
    scan_after = min(60.0, idle / 2) if idle else 60.0
    while True:
        left = wall - (time.time() - started)
        if left <= 0: return 124
        try: return p.wait(timeout=min(poll, max(0.05, left)))
        except subprocess.TimeoutExpired:
            io_now = max(A._file_mtime("o"), A._file_mtime("e"))
            if io_now > last_io:
                last_io = io_now; last_prog = max(last_prog, io_now)
            elif time.time() - last_io >= scan_after:
                wt_now = A.latest_worktree_mtime(wt)
                if wt_now > last_prog: last_prog = wt_now
            cpu_now = A.agent_cpu_nsec(p, id=id, sandboxed=sandboxed)
            if cpu_now >= last_cpu + A.CPU_PROGRESS_NSEC:
                last_cpu = cpu_now; last_prog = time.time()
            tx_now = A.claude_transcript_mtime()
            if tx_now > last_tx:
                last_tx = tx_now; last_prog = max(last_prog, tx_now)
            if idle and time.time() - last_prog >= idle: return 124
def run(which, ticks, idle, wall=1e9):
    w = W[0] = World(ticks)
    if which == "old": rc = before_change(w, POLL, idle, wall)
    else:
        A.SETTINGS["agent_timeout_min"] = wall / 60
        rc = A.wait_agent_process(w, "o.json", "wt", id="x", sandboxed=True, poll_s=POLL, inactivity_min=idle / 60, watch_transcripts=True)
    return (rc, w.n, w.now), w
def same(scripts, idle, label):
    bad = more = kills = old_walks = new_walks = 0
    for ticks in scripts:
        a, wa = run("old", ticks, idle); b, wb = run("new", ticks, idle)
        bad += a != b; more += not set(wb.quiet) <= set(wa.quiet); kills += a[0] == 124
        old_walks += wa.walks; new_walks += wb.walks - (b[0] == 124 and wb.quiet[-2:] == [wb.n, wb.n])
    check(f"{label}: {bad} scripts decide otherwise", bad == 0)
    check(f"{label}: {more} scripts walk where the old loop did not", more == 0)
    check(f"{label}: both outcomes occur, walks fall ({old_walks} -> {new_walks})", kills > 0 and new_walks < old_walks)
TICKS = list(itertools.product((0, 1), (0, 1), (0, 1, 2), (0, 1)))
for idle in (30.0, 45.0): same(itertools.product(TICKS, repeat=3), idle, f"1 idle {idle:g} s")
rng = random.Random(20261225)
WEIGHTED = [(0, 0, 0, 0)] * 200 + [(0, 1, 0, 0)] * 6 + [(0, 2, 0, 0)] * 30 + TICKS
same([[rng.choice(WEIGHTED) for _ in range(40)] for _ in range(1500)], 240.0, "2 random")

# ---- (3) when it walks ----
_, w = run("new", [(0, 1, 1, 0)] * 40, 240.0); check("3 CPU grows on every tick: no walk at all", w.walks == 0 and w.n == 40)
_, w = run("old", [(0, 1, 1, 0)] * 40, 240.0); check("3 the old loop walked on each quiet tick of it", w.walks == 37)
r, w = run("new", [(0, 0, 0, 0)] * 40, 1200.0); check("3 quiet with no CPU: walked on every tick from 60 s on", w.quiet == list(range(4, 41)) and r[0] == 0)
_, w = run("new", [(1, 0, 0, 0)] * 40, 240.0); check("3 output on every tick: no walk", w.walks == 0)

# ---- (4) named cases ----
check("4 only worktree writes: kept", run("new", [(0, 0, 1, 0)] * 40, 240.0)[0][0] == 0)
check("4 nothing at all: killed at the limit", run("new", [(0, 0, 0, 0)] * 40, 240.0)[0] == (124, 16, T0 + 240))
check("4 busy, silent, no writes: kept", run("new", [(0, 1, 0, 0)] * 40, 240.0)[0][0] == 0)
check("4 the wall-clock limit still ends a busy run", run("new", [(1, 1, 1, 1)] * 40, 240.0, wall=300.0)[0] == run("old", [(1, 1, 1, 1)] * 40, 240.0, wall=300.0)[0] == (124, 20, T0 + 300))
A.time = REAL_TIME

shutil.rmtree(home, ignore_errors=True)

# Regression for B1: agent resumes CPU activity during an expensive worktree walk across the inactivity boundary.
class SlowWalkWorld(World):
    def __init__(self, ticks, walk_dt, walk_cpu_at_tick):
        super().__init__(ticks); self.walk_dt = walk_dt; self.walk_cpu_at_tick = walk_cpu_at_tick
    def walk(self, wt):
        self.walks += 1; self.quiet.append(self.n); self.now += self.walk_dt
        if self.n == self.walk_cpu_at_tick: self.cpu += A.CPU_PROGRESS_NSEC
        return self.wt

# idle=300s (5 min), poll=15s: 19 quiet ticks bring elapsed to 285s + walk_dt; tick 20 crosses 300s during walk.
quiet_20 = [(0, 0, 0, 0)] * 20
sw = SlowWalkWorld(quiet_20, walk_dt=1.0, walk_cpu_at_tick=19)
A.time = type("Clock", (), {"time": staticmethod(lambda: W[0].now)})
W[0] = sw
A.SETTINGS["agent_timeout_min"] = 30.0
rc_sw = A.wait_agent_process(sw, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=5.0, watch_transcripts=True)
check(f"CPU growth during worktree walk prevents false inactivity kill (got rc={rc_sw})", rc_sw == 0)

# Same walk without CPU growth still kills on inactivity.
sw_dead = SlowWalkWorld(quiet_20, walk_dt=1.0, walk_cpu_at_tick=-1)
W[0] = sw_dead
rc_dead = A.wait_agent_process(sw_dead, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=5.0, watch_transcripts=True)
check(f"walk without CPU growth still triggers inactivity kill (got rc={rc_dead})", rc_dead == 124)

# ---- Invariants of the CPU accounting (docs/howto.d/cw-quiet-lane-walk.md) ----
MS = 1_000_000
STEP = A.CPU_PROGRESS_NSEC
A.time = type("Clock", (), {"time": staticmethod(lambda: W[0].now)})
A.SETTINGS["agent_timeout_min"] = 60.0
def guard(w, idle=300.0, sandboxed=True, tx=True):
    W[0] = w
    return A.wait_agent_process(w, "o.json", "wt", id="x", sandboxed=sandboxed, poll_s=POLL, inactivity_min=idle / 60, watch_transcripts=tx)
quiet = lambda n: [(0, 0, 0, 0)] * n
def scripted(samples, sandboxed):
    """The answers of one meter over samples; the other source must never be read."""
    it = iter(samples)
    other = lambda *a, **k: (_ for _ in ()).throw(AssertionError("the other source was read"))
    A._systemd_cpu_nsec = (lambda id=None, sandboxed=False: next(it)) if sandboxed else other
    A._group_cpu = other if sandboxed else (lambda p: next(it))
    m = A._CpuProgress(World([]), id="x", sandboxed=sandboxed)
    return [m() for _ in samples[1:]]
L1, L2 = (1, 100), (2, 200)

# 1 one source per run
check("I1 a sandboxed run reads only systemd", scripted([0, None, 0, STEP], True) == [True, True, True])
check("I1 another run reads only /proc", scripted([{L1: 0}, None, {L1: 0}, {L1: STEP}], False) == [True, True, True])

# 2 uncertainty is progress
check("I2 a failed systemd reading and the one after it", scripted([0, None, 0, 0], True) == [True, True, False])
check("I2 an uncertain start", scripted([None, 100 * MS, 100 * MS], True) == [True, False])
check("I2 an unset systemd counter", scripted([0, 2 ** 64 - 1], True) == [True])
check("I2 a counter that went back", scripted([100, 50, 50], True) == [True, False])
check("I2 an incomplete /proc scan", scripted([{L1: 0}, None, {L1: 0}, {L1: 0}], False) == [True, True, False])
check("I2 a new child", scripted([{L1: 0}, {L1: 0, L2: 0}, {L1: 0, L2: 0}], False) == [True, False])
check("I2 a child that left", scripted([{L1: 0, L2: 9 * STEP}, {L1: 0}, {L1: STEP}], False) == [True, True])
check("I2 a reused pid", scripted([{L1: 0, L2: 5}, {L1: 0, (2, 300): 5}], False) == [True])
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: None
w = World(quiet(40)); check("I2 a run whose CPU cannot be read is not stopped for inactivity", guard(w) == 0 and w.n == 40)

# 3 measured growth
check("I3 small growth adds up", scripted([0, STEP // 2, STEP, STEP], True) == [False, True, False])
check("I3 growth of two processes adds up", scripted([{L1: 0, L2: 0}, {L1: STEP // 2, L2: STEP - STEP // 2}], False) == [True])

# 4 an exited process keeps its exit status
class ExitWorld(World):
    def __init__(self, ticks, at, rc=0): super().__init__(ticks); self.at, self.rc, self.gone = at, rc, False
    def poll(self): return self.rc if self.gone else None
def exiting(id=None, sandboxed=False):
    w = W[0]
    if w.n == w.at and not w.gone: w.gone = True; w.now += 20.0
    return w.cpu
A._systemd_cpu_nsec = exiting
for rc in (0, 3):
    check(f"I4 exit {rc} during sampling at the inactivity limit", guard(ExitWorld(quiet(30), 19, rc)) == rc)
    A.SETTINGS["agent_timeout_min"] = 5.0
    check(f"I4 exit {rc} during sampling at the wall-clock limit", guard(ExitWorld(quiet(30), 19, rc), idle=0) == rc)
    A.SETTINGS["agent_timeout_min"] = 60.0
check("I4 a running idle process is still stopped", guard(ExitWorld(quiet(30), -1)) == 124)

# 5 every signal is read again before an inactivity stop
class FinalWorld(World):
    def __init__(self, ticks, kind): super().__init__(ticks); self.kind = kind; self.order = []
    def walk(self, wt):
        r = super().walk(wt)
        if self.n == 20:
            self.order.append("wt")
            if self.order.count("wt") == 2:
                self.now += 0.1
                if self.kind == "cpu": self.cpu += STEP
                elif self.kind == "wt": r = self.wt = self.now
                elif self.kind: setattr(self, self.kind, self.now)
        return r
def rec(name, f):
    def g(*a, **k):
        if W[0].n == 20: W[0].order.append(name)
        return f(*a, **k)
    return g
A._systemd_cpu_nsec = rec("cpu", lambda id=None, sandboxed=False: W[0].cpu)
A.claude_transcript_mtime = rec("tx", lambda sids=None: W[0].tx)
A._file_mtime = rec("io", lambda path: W[0].io)
for kind in ("cpu", "wt", "tx", "io"):
    check(f"I5 {kind} progress during the final walk is seen", guard(FinalWorld(quiet(22), kind)) == 0)
w = FinalWorld(quiet(22), None)
check("I5 no progress on the final read stops it", guard(w) == 124)
check(f"I5 the final read ends with CPU and then output ({w.order[-5:]})", w.order[-5:] == ["wt", "tx", "cpu", "io", "io"])
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: W[0].cpu
A.claude_transcript_mtime = lambda sids=None: W[0].tx
A._file_mtime = lambda path: W[0].io
for kind, want in (("io", 0), ("wt", 0), ("tx", 0), (None, 124)):
    sq = World(quiet(22)); sq.done = False
    def slow(id=None, sandboxed=False, sq=sq, kind=kind):
        if sq.n == 19 and not sq.done:
            sq.done = True; sq.now += 16.0
            if kind: setattr(sq, kind, sq.now - 1.0)
        return 0
    A._systemd_cpu_nsec = slow
    check(f"I5 {kind} progress during a slow CPU query", guard(sq) == want)

# 6 reliable idleness and the wall clock
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: W[0].cpu
A._group_cpu = lambda p: {L1: W[0].cpu}
for sb in (True, False):
    w = World(quiet(30)); check(f"I6 idle is stopped at the limit (sandboxed={sb})", guard(w, sandboxed=sb) == 124 and w.n == 20)
    w = World([(0, 2, 0, 0)] * 30); check(f"I6 noise below the step adds up only as measured (sandboxed={sb})", guard(w, idle=120.0, sandboxed=sb) == 124)
    w = World([(0, 1, 0, 0)] * 30); check(f"I6 busy is kept (sandboxed={sb})", guard(w, sandboxed=sb) == 0)
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: None
A.SETTINGS["agent_timeout_min"] = 5.0
w = World(quiet(30)); check("I6 the wall clock ends a run whose CPU cannot be read", guard(w) == 124 and w.n == 20)
A._systemd_cpu_nsec, A._group_cpu = REAL_SYSTEMD, REAL_GROUP
A.time = REAL_TIME

# The real /proc scan sees a live process group and its growth.
live = subprocess.Popen(["python3", "-c", "import time\nt=time.process_time()\nwhile time.process_time()-t<0.4: pass\ntime.sleep(5)"], start_new_session=True)
try:
    m = A._CpuProgress(live)
    check("live: the group is read", m.base is not None and any(k[0] == live.pid for k in m.base))
    seen = False
    for _ in range(100):
        if m(): seen = True; break
        A.time.sleep(0.05)
    check("live: CPU growth is seen", seen)
    real_listdir = A.os.listdir
    def no_list(path): raise PermissionError(path)
    A.os.listdir = no_list
    try: check("live: an unlistable /proc is unknown", A._group_cpu(live) is None)
    finally: A.os.listdir = real_listdir
    check("live: a running process has no exit status", A._exited(live) is None)
finally:
    live.kill(); live.wait()
check("live: an ended process has its exit status", A._exited(live) == live.returncode)

if fails:
    print("FAIL"); [print(" -", f) for f in fails]; raise SystemExit(1)
print("all probes pass")
