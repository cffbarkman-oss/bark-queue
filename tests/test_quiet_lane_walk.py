"""cw-quiet-lane-walk: the inactivity guard reads CPU growth first and walks the worktree only when CPU did not grow.
Run: python3 -I tests/test_quiet_lane_walk.py (scratch BQ_HOME, a fake clock and fake process, no network)

The kill decision must be the one the loop took before. before_change() below is that loop, word for word. Both run on the same
scripted ticks; per tick: output or not, CPU growth or not, a worktree write (none, now, a file dated in the future), a
transcript write or not.
 1  every script of three ticks, for two inactivity limits: same return code, same tick, same clock
 2  long random scripts (fixed seed): the same
 3  the walk runs exactly when output is quiet and CPU did not grow; never more often than before
 4  a run that only writes files is still kept, a run that does nothing is still killed, the wall-clock limit still holds"""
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

# Regression for disappearing child CPU: child does CPU work during a pre-deadline walk (tick 18), then exits before tick 19.
class TransientChildWorld(World):
    def __init__(self, ticks, burst_tick):
        super().__init__(ticks); self.burst_tick = burst_tick; self.burst_active = False
    def wait(self, timeout=None):
        if self.burst_active:
            self.cpu -= A.CPU_PROGRESS_NSEC; self.burst_active = False
        return super().wait(timeout)
    def walk(self, wt):
        self.walks += 1; self.quiet.append(self.n); self.now += 0.2
        if self.n == self.burst_tick:
            self.cpu += A.CPU_PROGRESS_NSEC; self.burst_active = True
        return self.wt

tc = TransientChildWorld([(0, 0, 0, 0)] * 21, burst_tick=18)
W[0] = tc
rc_tc = A.wait_agent_process(tc, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=5.0, watch_transcripts=True)
check(f"transient child CPU growth during pre-deadline walk is credited before child exits (got rc={rc_tc})", rc_tc == 0)
A.time = REAL_TIME


# Regression for B2: a CPU-heavy child exits, then the parent keeps using 100 ms per poll for longer than the limit.
MS = 1_000_000
class GroupWorld(World):
    def __init__(self, ticks, step):
        super().__init__(ticks); self.step = step; self.group = {(1, 100): 0}
    def wait(self, timeout=None):
        n = self.n + 1
        if n == 4: self.group[(2, 500)] = 10_000 * MS
        if n == 5: self.group.pop((2, 500), None)
        if n >= 5: self.group[(1, 100)] += self.step
        self.cpu = sum(self.group.values())
        return super().wait(timeout)
    def walk(self, wt): self.now += 0.2; return super().walk(wt)
A.time = type("Clock", (), {"time": staticmethod(lambda: W[0].now)})
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: None
REAL_UPTIME = A._uptime_ticks
A._uptime_ticks = lambda: 150 + W[0].n * 100
A._group_cpu = lambda p: (dict(W[0].group), True)
A.SETTINGS["agent_timeout_min"] = 60.0
for sb in (False, True):
    g = W[0] = GroupWorld([(0, 0, 0, 0)] * 100, 100 * MS)
    rc_g = A.wait_agent_process(g, "o.json", "wt", id="x", sandboxed=sb, poll_s=15.0, inactivity_min=20.0)
    check(f"B2 a departed child's CPU does not hide later growth (sandboxed={sb}, rc={rc_g})", rc_g == 0 and g.n == 100)
    g = W[0] = GroupWorld([(0, 0, 0, 0)] * 100, 0)
    rc_g = A.wait_agent_process(g, "o.json", "wt", id="x", sandboxed=sb, poll_s=15.0, inactivity_min=20.0)
    check(f"B2 a departed child and then no CPU is still killed (sandboxed={sb}, rc={rc_g})", rc_g == 124 and 80 <= g.n <= 84)
    g = W[0] = GroupWorld([(0, 0, 0, 0)] * 100, 0.1 * MS)
    rc_g = A.wait_agent_process(g, "o.json", "wt", id="x", sandboxed=sb, poll_s=15.0, inactivity_min=20.0)
    check(f"B2 CPU noise below the step after a departed child is still killed (sandboxed={sb}, rc={rc_g})", rc_g == 124)

# B3: systemd fails once just before the deadline, and the agent then uses CPU.
class FlakyWorld(World):
    def __init__(self, ticks, burst):
        super().__init__(ticks); self.burst = burst; self.sd = 1000 * MS
    def wait(self, timeout=None):
        if self.n + 1 == 79: self.sd += self.burst
        return super().wait(timeout)
    def walk(self, wt): self.now += 0.2; return super().walk(wt)
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: None if W[0].n == 78 else W[0].sd
A._group_cpu = lambda p: ({(1, 100): 10 * MS}, True)
f = W[0] = FlakyWorld([(0, 0, 0, 0)] * 90, 100 * MS)
rc_f = A.wait_agent_process(f, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=20.0)
check(f"B3 systemd growth across one failed reading is credited (rc={rc_f})", rc_f == 0 and f.n == 90)
f = W[0] = FlakyWorld([(0, 0, 0, 0)] * 90, 0)
rc_f = A.wait_agent_process(f, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=20.0)
check(f"B3 one failed systemd reading without growth still kills (rc={rc_f})", rc_f == 124)

# B10: progress made while a slow CPU query crosses the deadline is seen before the agent is stopped.
class SlowQueryWorld(World):
    def __init__(self, ticks, kind):
        super().__init__(ticks); self.kind = kind; self.done = False
for kind, want in (("io", 0), ("wt", 0), ("tx", 0), (None, 124)):
    sq = W[0] = SlowQueryWorld([(0, 0, 0, 0)] * 21, kind)
    def slow(id=None, sandboxed=False, sq=sq):
        if sq.n == 20 and not sq.done:
            sq.done = True; sq.now += 5.0
            if sq.kind: setattr(sq, sq.kind, sq.now - 1.0)
        return 0
    A._systemd_cpu_nsec = slow
    rc_sq = A.wait_agent_process(sq, "o.json", "wt", id="x", sandboxed=True, poll_s=15.0, inactivity_min=5.0, watch_transcripts=True)
    check(f"B10 {kind} progress during a slow CPU query (rc={rc_sq})", rc_sq == want)

# The meter itself: only CPU that was used is credited.
S = {"sd": None, "g": None, "up": 0, "ok": True}
A._systemd_cpu_nsec = lambda id=None, sandboxed=False: S["sd"]
A._group_cpu = lambda p: ({}, False) if S["g"] is None else (dict(S["g"]), S["ok"])
A._uptime_ticks = lambda: S["up"]
def meter(samples):
    m, out = A._MonotonicAgentCpu(World([]), id="x", sandboxed=True), []
    for i, smp in enumerate(samples):
        S["sd"], S["g"], S["ok"], S["up"] = smp[0], smp[1], (smp[2] if len(smp) > 2 else True), 1000 + 100 * i; out.append(m())
    return out
L = (1, 100)
check("meter: the first sample is a baseline", meter([(None, {L: 500})]) == [0])
check("meter: growth per process", meter([(None, {L: 500}), (None, {L: 600, (2, 1050): 50}), (None, {L: 700})]) == [0, 150, 250])
check("meter: B6 a child started in the same tick as the scan is credited", meter([(None, {L: 0}), (None, {L: 0, (2, 1000): 100})]) == [0, 100])
check("meter: B7 a partial scan keeps the evidence that a child is new",
      meter([(None, {L: 0}), (None, {L: 0}, False), (None, {L: 0, (2, 1050): 100})]) == [0, 0, 100])
check("meter: a reused pid is a new process", meter([(None, {L: 0, (2, 150): 900}), (None, {L: 0, (2, 1050): 20})]) == [0, 20])
check("meter: a process that is briefly unreadable is not credited twice",
      meter([(None, {L: 0, (2, 150): 900}), (None, {L: 0}, False), (None, {L: 0, (2, 150): 900})]) == [0, 0, 0])
check("meter: a process missed by a partial first scan adds only its growth",
      meter([(None, {L: 0}, False), (None, {L: 0, (2, 150): 900}), (None, {L: 0, (2, 150): 910})]) == [0, 0, 10])
check("meter: a failed scan changes nothing", meter([(None, None), (None, {L: 500}), (None, None), (None, {L: 500})]) == [0, 0, 0, 0])
check("meter: a lower reading of one process is not credited later", meter([(None, {L: 500}), (None, {L: 0}), (None, {L: 500})]) == [0, 0, 0])
check("meter: systemd growth", meter([(1000, None), (1100, None), (1100, None)]) == [0, 100, 100])
check("meter: a lower systemd reading is not credited later", meter([(1000, None), (0, None), (1000, None)]) == [0, 0, 0])
check("meter: systemd growth across a failed reading is credited",
      meter([(1000, None), (None, {L: 800}), (None, {L: 810}), (1100, None), (1110, None)]) == [0, 0, 0, 100, 110])
check("meter: B8 launcher CPU is not counted once systemd answers",
      meter([(None, {L: 10}), (1000, None), (None, {L: 110}), (1100, None)]) == [0, 0, 0, 100])
check("meter: B9 a child seen again after systemd answers is not counted",
      meter([(None, {L: 0, (2, 150): 0}), (5000, None), (5100, None), (None, {L: 0}, False), (None, {L: 0, (2, 150): 100})]) == [0, 0, 100, 100, 100])
A._uptime_ticks = REAL_UPTIME
A._systemd_cpu_nsec, A._group_cpu = REAL_SYSTEMD, REAL_GROUP
A.time = REAL_TIME

# The real /proc scan sees a live process group and its growth.
live = subprocess.Popen(["python3", "-c", "import time\nt=time.process_time()\nwhile time.process_time()-t<0.4: pass\ntime.sleep(5)"], start_new_session=True)
try:
    m = A._MonotonicAgentCpu(live); m()
    for _ in range(100):
        if m() >= A.CPU_PROGRESS_NSEC: break
        A.time.sleep(0.05)
    check("meter: a live process group's CPU growth is seen", m.total >= A.CPU_PROGRESS_NSEC and any(k[0] == live.pid for k in m.seen))
    real_listdir = A.os.listdir
    def no_list(path): raise PermissionError(path)
    A.os.listdir = no_list
    try: only, whole = A._group_cpu(live)
    finally: A.os.listdir = real_listdir
    check("B5 the leader is still read when /proc cannot be listed", bool(only) and not whole and set(only) <= set(m.seen) and [k[0] for k in only] == [live.pid])
finally:
    live.kill(); live.wait()

if fails:
    print("FAIL"); [print(" -", f) for f in fails]; raise SystemExit(1)
print("all probes pass")
