"""Tests for the load guard v2, the start watchdog and the OpenCode variants (9 Dec 2026). Run: python3 -I tests/test_hostguard.py (no network, scratch BQ_HOME)."""
import os, sys, tempfile, importlib.util, json, time
home = tempfile.mkdtemp(prefix="bqtest-hg-")
os.makedirs(os.path.join(home, "state")); os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
spec = importlib.util.spec_from_file_location("bq", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
bq.log = lambda m: None
def snap(psi60, psi10, busy, mem=20000, io=0.0, t=None):
    return {"t": t or time.time(), "psi_cpu60": psi60, "psi_cpu10": psi10, "busy": busy, "mem_avail_mb": mem, "psi_io_full60": io}
def fresh():
    bq._HOST["hold"] = {"claude": False, "opencode": False, "mem": False}; bq._HOST["trickle"] = {}; bq._HOST["since"] = {}
# a high load average alone never holds anything
fresh(); s = snap(30, 25, 70); s["load1"] = 60.0; bq._HOST["snap"] = s; bq.host_update(s)
check("high loadavg alone does not hold", bq.host_hold_reason("claude") is None and bq.host_hold_reason("opencode") is None)
# saturated CPU holds opencode first, then claude
s = snap(70, 70, 96); bq._HOST["snap"] = s; bq.host_update(s)
check("opencode held at 70/96", bq._HOST["hold"]["opencode"] and not bq._HOST["hold"]["claude"])
check("claude still open at 70/96", bq.host_hold_reason("claude") is None)
s = snap(95, 95, 99); bq._HOST["snap"] = s; bq.host_update(s)
check("claude held at 95/99", bq._HOST["hold"]["claude"])
r1 = bq.host_hold_reason("claude", now=time.time())
check("hold is a throttle: first start passes (no earlier start)", r1 is None)
bq.host_note_start("claude", now=time.time())
r2 = bq.host_hold_reason("claude", now=time.time() + 30)
check("second start inside trickle window held", r2 is not None and "throttled" in r2)
check("reason text has no digits (stable log)", not any(c.isdigit() for c in r2))
check("trickle: passes again after trickle_minutes", bq.host_hold_reason("claude", now=time.time() + 4 * 60 + 5) is None)
check("haiku shares the claude gate", bq.host_hold_reason("haiku", now=time.time() + 30) is not None)
# hysteresis: stays held at 80/95, releases when 10 s pressure falls or busy drops
s = snap(80, 80, 98); bq._HOST["snap"] = s; bq.host_update(s)
check("hysteresis keeps hold at 80/98", bq._HOST["hold"]["claude"])
s = snap(80, 40, 98); bq._HOST["snap"] = s; bq.host_update(s)
check("released when 10s pressure <= release", not bq._HOST["hold"]["claude"])
# memory: soft hold throttles, hard stop blocks entirely
fresh(); s = snap(10, 10, 20, mem=2000); bq._HOST["snap"] = s; bq.host_update(s)
check("low memory holds all pools", bq._HOST["hold"]["mem"] and bq.host_hold_reason("opencode") is None)   # first start passes
bq.host_note_start("opencode"); check("low memory throttles", bq.host_hold_reason("opencode", now=time.time() + 10) is not None)
s = snap(10, 10, 20, mem=900); bq._HOST["snap"] = s; bq.host_update(s)
check("hard memory stop even with trickle open", "critically low" in (bq.host_hold_reason("claude", now=time.time() + 9999) or ""))
s = snap(10, 10, 20, mem=6000); bq._HOST["snap"] = s; bq.host_update(s)
check("memory release", not bq._HOST["hold"]["mem"] and bq.host_hold_reason("claude") is None)
# long hold can never become a stall: after 3 h of CPU saturation a start still passes every trickle window
fresh(); s = snap(99, 99, 100); bq._HOST["snap"] = s; bq.host_update(s)
passes = 0; t0 = time.time()
for k in range(0, 180):   # 180 minutes, one poll per minute
    if bq.host_hold_reason("claude", now=t0 + k * 60) is None: passes += 1; bq.host_note_start("claude", now=t0 + k * 60)
check("3 h saturated: at least 40 starts allowed", passes >= 40)
# disabled guard
bq.SETTINGS["host_guard"] = {"enabled": False}; check("disabled", bq.host_hold_reason("claude") is None); bq.SETTINGS.pop("host_guard")
# real sampling works on this machine
h = bq.host_sample(); time.sleep(1.2); h = bq.host_sample()
check("sample has psi and mem", h.get("psi_cpu60") is not None and h.get("mem_avail_mb", 0) > 0)
check("busy sampled", h.get("busy") is not None)
check("line renders", "CPU busy" in bq.host_line())
# stall watchdog
bq._LAST_START[0] = time.time() - 40 * 60
bq.check_stall([], ["a", "b"], ["a", "b"], None)
check("stall alert when runnable items wait 40 min", bq.STALL_STATE["alert"].startswith("STALL") and os.path.exists(os.path.join(home, "state", "stall-alert")))
bq.check_stall([], [], [], None); check("no alert when nothing runnable", bq.STALL_STATE["alert"] == "")
bq.note_start(); bq.check_stall([], ["a"], [], None); check("no alert right after a start", bq.STALL_STATE["alert"] == "")
# OpenCode: each model at its highest reasoning variant
for m, v in [("opencode-go/kimi-k3.1-pro", "max"), ("opencode-go/qwen4-max", "xhigh"), ("opencode-go/minimax-m4", "max"), ("opencode-go/gemini-4-argon", "high")]:
    check("variant " + m, bq.oc_model_arg({"runner": "opencode", "model": m}) == m + "#" + v)
check("explicit variant kept", bq.oc_model_arg({"runner": "opencode", "model": "opencode-go/kimi-k3.1-pro#low"}).endswith("#low"))
check("unknown model bare", bq.oc_model_arg({"runner": "opencode", "model": "opencode-go/zzz"}) == "opencode-go/zzz")
bq.SETTINGS["opencode_variant"] = {"qwen4-max": "high"}; check("settings override", bq.oc_model_arg({"runner": "opencode", "model": "opencode-go/qwen4-max"}).endswith("#high"))
print("FAIL: " + ", ".join(fails) if fails else "hostguard tests ok"); sys.exit(1 if fails else 0)
