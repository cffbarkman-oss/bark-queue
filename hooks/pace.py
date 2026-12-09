#!/usr/bin/env python3
"""Claude allowance pacing (owner pick Q5 A, 9 Dec 2026 late; lanes direction 9 Dec ~16:50).

Every 30 minutes (systemd timer bark-pace.timer, user bark): read `claude -p /usage`, compare the recent burn rate with
the rate that ends the week at about 100% exactly at the weekly reset, and move the Claude lane count one step:
fewer lanes when burning too fast (otherwise the cap is hit early and every lane idles until the reset), more lanes
when behind (allowance would go unused). The runner's CPU load gate still decides whether a lane may start, so more
lanes never means more CPU contention than the gate allows.

Writes only settings.json keys `claude_slots` (or `boost.claude_slots` while a boost is active) and, in the last 24 h,
a pace-owned `boost` with xhigh effort when allowance is left. Interim until queue-21 moves this into bqueue.py.
Run with --dry to print the decision without writing.
"""
import datetime, json, os, re, subprocess, sys, time

HOME = "/home/bark/code/bark-queue"
SETTINGS = os.path.join(HOME, "settings.json")
STATE = os.path.join(HOME, "state", "pace.json")
LOG = os.path.join(HOME, "logs", "pace.log")
MIN_SLOTS, MAX_SLOTS = 3, 10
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


def read_usage(now):
    r = subprocess.run(["claude", "-p", "/usage"], cwd="/tmp", capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    week = re.search(r"Current week \(all models\):\s*(\d+)% used[^\n]*", out)
    sess = re.search(r"Current session:\s*(\d+)% used", out)
    if not week: return None
    reset = parse_reset(week.group(0), now)
    return {"week": int(week.group(1)), "session": int(sess.group(1)) if sess else None, "reset": reset}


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
    need = max(100 - u["week"], 0) / hours_left
    # burn since the last lane change only (so a cut is judged on the new lane count), over at least 60 minutes
    last = st.get("last_change", 0)
    old = [x for x in samples if x[0] >= last and now.timestamp() - x[0] >= 3600]
    rate = (u["week"] - old[0][1]) / ((now.timestamp() - old[0][0]) / 3600) if old else None

    s = json.load(open(SETTINGS))
    boost = s.get("boost") or {}
    try: b_until = datetime.datetime.fromisoformat(boost.get("until", "")).timestamp()
    except Exception: b_until = 0
    boost_on = b_until > now.timestamp()
    key_holder = boost if boost_on else s
    slots = int(key_holder.get("claude_slots", s.get("claude_slots", 5)))
    new = slots
    why = f"week {u['week']}%, 5h {u['session']}%, {hours_left:.1f} h to reset, need {need:.2f}%/h, burn " + (f"{rate:.2f}%/h" if rate is not None else "n/a (too few samples)")
    if rate is not None and not (SLOW * need <= rate <= FAST * need):
        target = round(slots * need / max(rate, 0.25))          # proportional: lanes x needed / actual burn
        target = max(MIN_SLOTS, target, slots - 3) if target < slots else min(MAX_SLOTS, slots + 3, target)   # at most 3 lanes per step
        if target > slots and (u["session"] or 0) >= 90: target = slots   # the 5-hour window is nearly used: adding lanes would only queue
        new = target
    changed = new != slots
    if changed:
        key_holder["claude_slots"] = new
        st["last_change"] = now.timestamp()
        if not DRY: json.dump(st, open(STATE, "w"))
    # last day, allowance left, lanes already at the top: xhigh for the rest of the week (pace-owned boost)
    if rate is not None and hours_left <= 24 and not boost_on and new >= MAX_SLOTS and rate < need * SLOW and u["week"] < 95:
        s["boost"] = {"until": (u["reset"] - datetime.timedelta(minutes=5)).isoformat(timespec="minutes"), "claude_slots": MAX_SLOTS,
                      "claude_max_load_per_cpu": 2.5, "agent_cpus": 8, "effort": "xhigh", "_by": "pace",
                      "_note": "pace: last day with allowance left (owner Q5 A, 9 Dec late)"}
        changed = True; why += "; last-day xhigh boost on"
    elif boost_on and boost.get("_by") == "pace" and rate is not None and rate > need * 1.3:
        s.pop("boost", None); changed = True; why += "; pace boost off (burning too fast)"
    if changed and not DRY:
        tmp = SETTINGS + ".pace-tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
        os.replace(tmp, SETTINGS)
    log(f"pace: {why}; Claude lanes {slots} -> {new}" + (" (boost)" if boost_on else "") + ("" if changed else " (no change)"))


if __name__ == "__main__":
    main()
