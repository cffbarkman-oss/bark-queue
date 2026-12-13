#!/usr/bin/env python3
"""To be RETIRED by queue-21 / queue-21b (12 Dec 2026): the queue runner paces the Claude lanes itself (bqlib/scheduler.py pace_tick /
pace_apply, state in state/usage-pace.json, bounds in settings.pace). Until queue-21b the runner could not read /usage (it loaded
the agents' token, and on a token /usage prints only a cost summary), so T3 keeps bark-pace.timer running (t271). queue-21b makes
the runner's call the one below (no token, the account login); T3 disables the timer once the runner logs a readable step. Kept
afterwards only as the record of the interim rule; see docs/howto.d/queue-21-usage-pacing.md.

Claude allowance pacing (owner pick Q5 A, 9 Dec 2026 late; lanes direction 9 Dec ~16:50).

Every 30 minutes (systemd timer bark-pace.timer, user bark): read `claude -p /usage`, compare the recent burn rate with
the rate that ends the week at about 100% exactly at the weekly reset, and move the Claude lane count one step:
fewer lanes when burning too fast (otherwise the cap is hit early and every lane idles until the reset), more lanes
when behind (allowance would go unused). The runner's CPU load gate still decides whether a lane may start, so more
lanes never means more CPU contention than the gate allows.

Writes only settings.json keys `claude_slots` (or `boost.claude_slots` while a boost is active), in the last 24 h
a pace-owned `boost` with xhigh effort when allowance is left, and `fable_pace` (owner M11, 9 Dec night): Fable is paced
to its own weekly reset. Mode `priority` (Fable ahead of its straight line by more than 5 points, or inside the ~15%
reserve before the last day) keeps Fable for P4 re-reviews and money/wallet/on-chain/authority items; everything else
that would run on Fable runs on Opus high. Mode `all` otherwise; the reserve is released in the last 24 h. Interim until queue-21 moves this into bqueue.py.
Run with --dry to print the decision without writing.
"""
import datetime, json, os, re, subprocess, sys, time

HOME = "/home/bark/code/bark-queue"
SETTINGS = os.path.join(HOME, "settings.json")
STATE = os.path.join(HOME, "state", "pace.json")
LOG = os.path.join(HOME, "logs", "pace.log")
MIN_SLOTS, MAX_SLOTS = 3, 10
FABLE_RESERVE, FABLE_AHEAD = 15, 5   # owner M11: ~15% kept for CRITICAL work until the last day; tolerance above the line
FAST, SLOW = 1.15, 0.85          # rate band around the needed rate
DRY = "--dry" in sys.argv
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def log(msg):
    line = f"{datetime.datetime.now().astimezone():%F %H:%M %Z} {msg}"
    print(line)
    if not DRY:
        with open(LOG, "a", encoding="utf-8") as f: f.write(line + "\n")


def parse_reset(text, now):
    m = re.search(r"resets (\w{3}) (\d{1,2}), (\d{1,2})(?::(\d{2}))?\s*(am|pm)", text)
    if not m or m.group(1) not in MONTHS: return None
    h = int(m.group(3)) % 12 + (12 if m.group(5) == "pm" else 0)
    year = now.year + (1 if MONTHS[m.group(1)] < now.month - 6 else 0)
    return datetime.datetime(year, MONTHS[m.group(1)], int(m.group(2)), h, int(m.group(4) or 0)).astimezone()


PACE_CWD = os.path.join(HOME, "state", "pace-cwd")


def private_cwd():
    """bq6-001 (owner 9 Dec 22:28): never run Claude in the shared host /tmp. A bark-owned 0700 folder that holds no
    project settings (.claude/, CLAUDE.md, .mcp.json) and its own TMPDIR; refuse to run if that cannot be guaranteed."""
    import stat
    os.makedirs(PACE_CWD, mode=0o700, exist_ok=True)
    st = os.lstat(PACE_CWD)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise RuntimeError(f"{PACE_CWD} is not a folder owned by this user")
    os.chmod(PACE_CWD, 0o700)
    foreign = [n for n in (".claude", "CLAUDE.md", "CLAUDE.local.md", ".mcp.json") if os.path.lexists(os.path.join(PACE_CWD, n))]
    if foreign:
        raise RuntimeError(f"{PACE_CWD} holds project settings {foreign}; refusing to run claude there")
    tmp = os.path.join(PACE_CWD, "tmp")
    os.makedirs(tmp, mode=0o700, exist_ok=True)
    return PACE_CWD, tmp


def read_usage(now):
    try: cwd, tmp = private_cwd()
    except Exception as e:
        log(f"pace: private working folder not usable ({e}); no claude run, no change"); return None
    # --setting-sources user: load only ~/.claude settings, never a project or local settings file (hooks) from the cwd (bq6-001)
    r = subprocess.run(["claude", "--setting-sources", "user", "-p", "/usage"], cwd=cwd, env=dict(os.environ, TMPDIR=tmp),
                       capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    week = re.search(r"Current week \(all models\):\s*(\d+)% used[^\n]*", out)
    sess = re.search(r"Current session:\s*(\d+)% used", out)
    fable = re.search(r"Current week \(Fable\):\s*(\d+)% used[^\n]*", out)
    if not week: return None
    reset = parse_reset(week.group(0), now)
    return {"week": int(week.group(1)), "session": int(sess.group(1)) if sess else None, "reset": reset,
            "fable": int(fable.group(1)) if fable else None, "fable_reset": parse_reset(fable.group(0), now) if fable else None}


def fable_mode(u, now):
    """Owner M11 (9 Dec night): pace Fable to its own weekly reset with a ~15% reserve until the last day."""
    if u.get("fable") is None or not u.get("fable_reset"): return None, "fable n/a"
    left = max((u["fable_reset"] - now).total_seconds() / 3600, 0)
    line = max(0.0, min(100.0, (168 - left) / 168 * 100))
    f = u["fable"]
    try:   # owner 10 Dec t191u/t192u: no Fable pacing while the boost runs (use Fable as much as possible until 23:00); restore: hooks/pace.py.bak-20261210-1240-t191
        _bu = datetime.datetime.fromisoformat((json.load(open(SETTINGS)).get("boost") or {}).get("until", "")).timestamp()
        if _bu > now.timestamp(): return "all", f"fable {f}% (boost active: Fable not paced) -> all"
    except Exception: pass
    if f >= 100: mode = "all"                                    # at the limit the runner's Fable pause and P4 hold take over
    elif left > 24 and f >= 100 - FABLE_RESERVE: mode = "priority"
    elif f > line + FABLE_AHEAD: mode = "priority"
    else: mode = "all"
    return mode, f"fable {f}% (line {line:.0f}%, {left:.0f} h to its reset) -> {mode}"


def main():
    now = datetime.datetime.now().astimezone()
    u = read_usage(now)
    if not u or not u["reset"]:
        log("pace: /usage unreadable; no change"); return
    try: st = json.load(open(STATE))
    except Exception: st = {"samples": []}
    samples = [s for s in st.get("samples", []) if now.timestamp() - s[0] < 6 * 3600]
    if samples and u["week"] < samples[-1][1] - 5: samples = []          # a new week started
    samples.append([now.timestamp(), u["week"], u["session"]])
    st["samples"] = samples[-16:]
    if not DRY:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        json.dump(st, open(STATE, "w"))

    hours_left = max((u["reset"] - now).total_seconds() / 3600, 0.25)
    # owner 10 Dec t179u/t189u (Charlie): while a boost is active the goal is to use the allowance by the boost end (23:00), not
    # by the weekly reset; measuring against the reset made the pacer cut the lanes from 10 to 3 (burn looked "too fast").
    try:
        _b = (json.load(open(SETTINGS)).get("boost") or {}).get("until", "")
        _bu = datetime.datetime.fromisoformat(_b).timestamp()
        if _bu > now.timestamp(): hours_left = max(min(hours_left, (_bu - now.timestamp()) / 3600), 0.25)
    except Exception: pass
    need = max(100 - u["week"], 0) / hours_left
    # burn since the last lane change only (so a cut is judged on the new lane count), over at least 60 minutes
    last = st.get("last_change", 0)
    old = [x for x in samples if x[0] >= last and now.timestamp() - x[0] >= 3600]
    span_h = (now.timestamp() - old[0][0]) / 3600 if old else None
    rate = (u["week"] - old[0][1]) / span_h if old else None
    # /usage gives whole percents: over the window each reading can be off by up to 1 point, so the burn is only known
    # to +-1/span_h %/h. Act only when it is out of band even after that error (9 Dec 20:00: a 1-point rounding at
    # ~1.5-3 %/h made the lanes swing 9 -> 6 -> 5 -> 8 -> 5).
    err = 1.0 / span_h if span_h else None
    too_fast = rate is not None and rate - err > FAST * need
    too_slow = rate is not None and rate + err < SLOW * need

    s = json.load(open(SETTINGS))
    boost = s.get("boost") or {}
    try: b_until = datetime.datetime.fromisoformat(boost.get("until", "")).timestamp()
    except Exception: b_until = 0
    boost_on = b_until > now.timestamp()
    key_holder = boost if boost_on else s
    slots = int(key_holder.get("claude_slots", s.get("claude_slots", 5)))
    new = slots
    why = f"week {u['week']}%, 5h {u['session']}%, {hours_left:.1f} h to reset, need {need:.2f}%/h, burn " + (f"{rate:.2f}+-{err:.2f}%/h" if rate is not None else "n/a (too few samples)")
    # owner t220 (Charlie 11 Dec 13:50): lane floor set by the owner; the pacer never cuts below settings.pace_min_slots
    floor = max(MIN_SLOTS, int(s.get("pace_min_slots", MIN_SLOTS)))
    if too_fast or too_slow:
        target = round(slots * need / max(rate, 0.25))          # proportional: lanes x needed / actual burn
        target = max(floor, target, slots - 3) if target < slots else min(MAX_SLOTS, slots + 3, target)   # at most 3 lanes per step
        if target > slots and (u["session"] or 0) >= 90: target = slots   # the 5-hour window is nearly used: adding lanes would only queue
        new = target
    changed = new != slots
    if changed:
        key_holder["claude_slots"] = new
        st["last_change"] = now.timestamp()
        if not DRY: json.dump(st, open(STATE, "w"))
    # last day, allowance left, lanes already at the top: xhigh for the rest of the week (pace-owned boost)
    if too_slow and hours_left <= 24 and not boost_on and new >= MAX_SLOTS and u["week"] < 95:
        s["boost"] = {"until": (u["reset"] - datetime.timedelta(minutes=5)).isoformat(timespec="minutes"), "claude_slots": MAX_SLOTS,
                      "claude_max_load_per_cpu": 2.5, "agent_cpus": 8, "effort": "xhigh", "_by": "pace",
                      "_note": "pace: last day with allowance left (owner Q5 A, 9 Dec late)"}
        changed = True; why += "; last-day xhigh boost on"
    elif boost_on and boost.get("_by") == "pace" and rate is not None and rate - err > need * 1.3:
        s.pop("boost", None); changed = True; why += "; pace boost off (burning too fast)"
    fmode, fwhy = fable_mode(u, now)
    why += "; " + fwhy
    if fmode and (s.get("fable_pace") or {}).get("mode") != fmode:
        s["fable_pace"] = {"mode": fmode, "_by": "pace", "_since": now.isoformat(timespec="minutes"),
                           "_note": "owner M11 (9 Dec night): priority = Fable only for P4 re-reviews and money/wallet/on-chain/authority items"}
        changed = True
    if changed and not DRY:
        tmp = SETTINGS + ".pace-tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
        os.replace(tmp, SETTINGS)
    log(f"pace: {why}; Claude lanes {slots} -> {new}" + (" (boost)" if boost_on else "") + ("" if changed else " (no change)"))


if __name__ == "__main__":
    main()
