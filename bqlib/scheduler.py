"""bqlib/scheduler.py: lane accounting, the load guard, usage pacing, brake and wait reasons, the stall check, the supply-low alert
(queue-54) and worktree pruning.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, json, re, time, math, glob, subprocess, threading, fnmatch, datetime, shlex, urllib.request
from zoneinfo import ZoneInfo
from bqlib.common import DRY, DRAINFILE, P, PROMPTS, STATE, STOPFILE, TERMINAL, TERMINAL_OK, _IS_RUNNER, drain_requested, now_s
from bqlib.settings import (FABLE_WARN_EVERY, PACE_CUT_WAIT_BOUNDS, PACE_CUT_WAIT_DEFAULT, PACE_FAST, PACE_LOCK, PACE_SESSION_GUARD, PACE_SLOW,
    PACE_STEP, REPOS, SETTINGS, boost_until, claude_pools, cloud_cfg, current_pool, first_pool, log, multi_pool, pace_cfg, pace_log, pace_save, pace_seed_boost,
    pace_start_slots, pace_state, pool_lanes, pool_named, pool_scope, relhome, scrub)
from bqlib.state import item_pool, pause_until, sdir, sget, sset, status
from bqlib.tsv import areas_of, bloom_imported, kind_of, subject_needs_gate11
from bqlib.github import AGENT_ROOT, AGENT_USER, AgentTokenRefused, agent_repo_path, agent_token_check, git, in_agent_root, last_open_prs, pr_listed_open, sandbox_cmd, sh, stop_unit, token_cfg
from bqlib.overlap import (FAN_IN_FILE, _PLAN, blocker_label, blocker_reason, dep_blocks, fan_ctx, fan_in_alert, overlap_blocks, plan_check,
    plan_counts, plan_total)
from bqlib.models import SB_HOLD, fable_mode, fable_only, fable_wait, item_provider, item_runner, opencode_ready, resolve_model
from bqlib.refill import refill_tick
from bqlib.mainred import diag_first
from bqlib.agents import CLAUDE, agent_mode_for, bark_run_reason, codex_run_reason, sweep_effort_grants
from bqlib.claude_cloud import cloud_eligible, cloud_item, mark_cloud, mark_local

_USAGE_MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
def usage_reset(text, now=None):
    """Epoch of 'resets Dec 15, 7am (...)' in a /usage line (the hooks/pace.py parser), None when absent."""
    m = re.search(r"resets (\w{3}) (\d{1,2}), (\d{1,2})(?::(\d{2}))?\s*(am|pm)(?:\s*\(([^)]+)\))?", text)
    if not m or m.group(1) not in _USAGE_MONTHS: return None
    try: z = ZoneInfo(m.group(6)) if m.group(6) else datetime.datetime.now().astimezone().tzinfo
    except Exception: z = datetime.datetime.now().astimezone().tzinfo
    n = datetime.datetime.fromtimestamp(now or time.time(), z)
    h = int(m.group(3)) % 12 + (12 if m.group(5) == "pm" else 0)
    year = n.year + (1 if _USAGE_MONTHS[m.group(1)] < n.month - 6 else 0)
    try: return datetime.datetime(year, _USAGE_MONTHS[m.group(1)], int(m.group(2)), h, int(m.group(4) or 0), tzinfo=z).timestamp()
    except ValueError: return None
def parse_usage(out, now=None):
    """{week, session, reset, fable, fable_reset} from `claude -p /usage` output, None when the weekly line is missing."""
    week = re.search(r"Current week \(all models\):\s*(\d+)% used[^\n]*", out)
    sess = re.search(r"Current session:\s*(\d+)% used", out)
    fable = re.search(r"Current week \(Fable\):\s*(\d+)% used[^\n]*", out)
    if not week: return None
    return {"week": int(week.group(1)), "session": int(sess.group(1)) if sess else None, "reset": usage_reset(week.group(0), now),
            "fable": int(fable.group(1)) if fable else None, "fable_reset": usage_reset(fable.group(0), now) if fable else None}
def pace_cwd():
    """bq6-001 (owner 9 Dec 22:28), kept from hooks/pace.py: never run Claude in the shared host /tmp. A runner-owned 0700 folder
    with no project settings (.claude/, CLAUDE.md, .mcp.json) and its own TMPDIR; raises when that cannot be guaranteed."""
    import stat as _stat
    d = P("state", "pace-cwd")
    os.makedirs(d, mode=0o700, exist_ok=True)
    st = os.lstat(d)
    if not _stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid(): raise RuntimeError(f"{d} is not a folder owned by this user")
    os.chmod(d, 0o700)
    foreign = [n for n in (".claude", "CLAUDE.md", "CLAUDE.local.md", ".mcp.json") if os.path.lexists(os.path.join(d, n))]
    if foreign: raise RuntimeError(f"{d} holds project settings {foreign}; refusing to run claude there")
    tmp = os.path.join(d, "tmp"); os.makedirs(tmp, mode=0o700, exist_ok=True)
    return d, tmp
# queue-21b: the /usage call runs on the runner user's own Claude account login (~/.claude), as hooks/pace.py's call does. With a
# token in the environment (the agents' claude.env, which queue-21 loaded here) this CLI's /usage prints only the session cost
# summary ("Estimated cost", "Total duration", "Usage: 0 input ..."), never the weekly percent, so every step was unreadable.
# Only these variable names are dropped from the call's environment; their values are never read or logged.
USAGE_TOKEN_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
USAGE_CMD_TEXT = "claude --setting-sources user -p /usage (account login, no token)"
def usage_cmd(): return [CLAUDE, "--setting-sources", "user", "-p", "/usage"]
def usage_env(tmp, base=None):
    """The /usage call's environment: the runner's own with TMPDIR set and USAGE_TOKEN_VARS removed (hooks/pace.py's environment)."""
    e = {k: v for k, v in (os.environ if base is None else base).items() if k not in USAGE_TOKEN_VARS}
    e["TMPDIR"] = tmp; return e
def usage_excerpt(out, n=160):
    """The first n characters of /usage output on one line, for a log line; any long token-like word is replaced by [...]."""
    t = re.sub(r"\s+", " ", out or "").strip()
    t = re.sub(r"sk-[A-Za-z0-9_-]+|[A-Za-z0-9_+/=-]{32,}", "[...]", t)
    return t[:n] + ("..." if len(t) > n else "")
def usage_unreadable(out, rc=0):
    """Why parse_usage found no usable reading in `out` (the CLI's stdout + stderr, exit code rc): one line with what was read."""
    week = re.search(r"Current week \(all models\):[^\n]*", out or "")
    if not (out or "").strip(): return f"empty output (exit {rc})"
    if week and not re.search(r"Current week \(all models\):\s*\d+% used", week.group(0)):
        return f"the weekly line has no 'N% used': '{usage_excerpt(week.group(0))}'"
    if week: return f"the weekly line has no reset time: '{usage_excerpt(week.group(0))}'"
    if re.search(r"Estimated cost|Total duration", out):
        return (f"only the session cost summary (exit {rc}), no 'Current week (all models)' line: '{usage_excerpt(out)}'; the CLI prints "
                "this when it runs on a token or API key instead of the account login, or when that login has no plan usage")
    return f"no 'Current week (all models): N% used' line (exit {rc}): '{usage_excerpt(out)}'"
def read_usage(now=None):
    """Run `claude --setting-sources user -p /usage` (user settings only, never a project's hooks) in pace_cwd, on the account login
    (usage_env). The reading (parse_usage) when it has the weekly percent and its reset; otherwise {"error": why} (usage_unreadable,
    or the folder or call failure), which pace_apply logs and treats as unreadable: the lanes stay as they are."""
    try: cwd, tmp = pace_cwd()
    except Exception as e: return {"error": f"private working folder not usable ({e}); no claude run"}
    try: r = subprocess.run(usage_cmd(), cwd=cwd, env=usage_env(tmp), capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired: return {"error": "the call timed out after 120 s"}
    except Exception as e: return {"error": f"the call failed ({type(e).__name__}: {usage_excerpt(str(e), 120)})"}
    out = (r.stdout or "") + (r.stderr or "")
    u = parse_usage(out, now)
    if u and u.get("reset"): return u
    return {"error": usage_unreadable(out, r.returncode)}
def median_item_minutes(path=None, now=None, days=14):
    """queue-38 (rf7-007): the median item duration in minutes, from costs/all.tsv: per item, the time from its first to its last
    cost row in the last `days` days (each row is written when an agent session ends, so the first session's own length is not
    in it). Items with one row are skipped. Fewer than 3 items: PACE_CUT_WAIT_DEFAULT (60). Kept inside PACE_CUT_WAIT_BOUNDS."""
    now = now or time.time(); f = path or P("costs", "all.tsv"); span = {}
    try: lines = open(f, encoding="utf-8", errors="replace").read().splitlines()
    except Exception: return PACE_CUT_WAIT_DEFAULT
    for line in lines:
        v = line.split("\t")
        if len(v) < 2 or v[0] == "time": continue
        try: t = time.mktime(time.strptime(v[0][:16], "%Y-%m-%d %H:%M"))   # now_s(): local time, minutes
        except Exception: continue
        if now - t > days * 86400: continue
        a = span.setdefault(v[1], [t, t]); a[0] = min(a[0], t); a[1] = max(a[1], t)
    d = sorted((b - a) / 60 for a, b in span.values() if b > a)
    if len(d) < 3: return PACE_CUT_WAIT_DEFAULT
    m = d[len(d) // 2] if len(d) % 2 else (d[len(d) // 2 - 1] + d[len(d) // 2]) / 2
    return max(PACE_CUT_WAIT_BOUNDS[0], min(PACE_CUT_WAIT_BOUNDS[1], m))
def _fable_bookkeeping(st, u, now, dry):
    """queue-38 (rf7-006), inside pace_apply on a readable /usage: the Fable weekly reset puts the mode back to `all`; a reading
    with no Fable line keeps the last mode, marks state/usage-pace.json `fable_unread_since` (STATUS.md shows a warning while it
    is set) and logs one line per hour. Returns (why text, changed); the marker alone is not a change (no lane or mode moved)."""
    why, changed = [], False
    fr = float(st.get("fable_reset") or 0)
    if fr and now >= fr:   # the week the mode was decided for is over; the hysteresis starts again from `all`
        if st.get("fable_mode", "all") != "all":
            st["fable_mode"] = "all"; st["fable_since"] = now_s(); changed = True
            why.append("Fable weekly reset: mode back to all")
        st.pop("fable_reset", None)
    if u and u.get("fable") is not None and u.get("fable_reset"):
        st["fable_reset"] = u["fable_reset"]
        if st.pop("fable_unread_since", None) is not None: st.pop("fable_warned", None); why.append("Fable line readable again")
        return why, changed
    if not st.get("fable_unread_since"): st["fable_unread_since"] = now
    if now - float(st.get("fable_warned") or 0) >= FABLE_WARN_EVERY:
        st["fable_warned"] = now
        if not dry:
            since = datetime.datetime.fromtimestamp(float(st["fable_unread_since"])).astimezone().strftime("%a %H:%M")
            pace_log(f"{pace_tag()}: WARNING: the /usage Fable line (\"Current week (Fable)\") " f"cannot be read since {since}; Fable mode stays "
                     f"{st.get('fable_mode') or 'all'} (it goes back to all at the stored Fable reset, if one is known)")
    return why, changed
def pace_apply(u, now=None, dry=False, agents=None, pool=None):
    """pace_step for one Claude pool (queue-60; default: the first pool): its /usage reading `u`, its state entry, its lanes."""
    with pool_scope(pool or first_pool()): return pace_step(u, now, dry, agents)
def pace_promo(c, now):
    """The promo-end plan for this thread's Claude pool while it applies (plan_from <= now < ends), else None."""
    p = c.get("promo_end")
    if not p or not (p["plan_from"] <= now < p["ends"]): return None
    return p if pace_promo_pool(p) else None
def pace_promo_pool(p):
    """True when this thread's Claude pool is the one the promo-end plan names."""
    return current_pool().get("name") == p["pool"]
def pace_plan_hours(p, now, hours_left):
    """hours_left weighted for the end of a promotion: each hour after it ends costs factor times an hour before it."""
    if not p: return hours_left
    before = max(0.0, min(hours_left, (p["ends"] - now) / 3600))
    return before + p["factor"] * (hours_left - before)
def pace_step(u, now=None, dry=False, agents=None):
    """One pacing step on a /usage reading `u` (parse_usage). Updates state/usage-pace.json and returns it, with `why` and `changed`
    (dry=True: decides and returns, writes and logs nothing; `bqueue pace --dry`).
    The lane rule, the rounding error band and the last-day boost are those of hooks/pace.py (logs/pace.log keeps the line).
    queue-38 (rf7-007): `agents` is the average number of Claude-pool items that held a lane since the last step (pace_tick,
    claude_lanes_held): the same count as the lane cap, and above it right after a cut while the items started before it still
    run. The burn is judged per item holding a lane, so those items do not make the next step cut again; samples without the
    count (older state, or no count given) judge it per lane as before. After a cut, no further cut until one median item
    duration (median_item_minutes) has passed. Floor (pace.min_slots / pace_min_slots), 3-lane step and 5-hour guard unchanged."""
    # queue-60: it runs on the pool pace_apply scoped (current_pool).
    # It uses that pool's state entry, memory (pace_mem) and tag (pace_tag).
    # A T3 boost (seed, end) belongs to the first pool only.
    now = now or time.time(); c = pace_cfg(); mem = pace_mem(); tag = pace_tag(); first = not current_pool().get("config_dir")
    with PACE_LOCK:
        st = pace_state()
        if not u or not u.get("reset"):
            # queue-38: no state is written (as before); the runner remembers since when, and STATUS.md warns (fable_warning_line).
            # The Fable weekly reset still ends priority mode: fable_pace_mode reads the stored reset time.
            # queue-21b: the one log line says what was read and why it gave no reading; a bad reading never moves the lanes.
            reason = (u or {}).get("error") or ("no reading" if not u else f"the weekly line has no reset time (week {u.get('week')}%)")
            kept = max(c["min_slots"], min(c["max_slots"], int(st.get("lanes") or pace_start_slots())))
            if not dry:
                mem["unreadable_since"] = mem.get("unreadable_since") or now; mem["unreadable_why"] = reason
                if not first:   # queue-60: kept in a second pool's own entry too, so a runner restart does not hand it new items
                    st["unreadable_since"] = st.get("unreadable_since") or now; st["unreadable_why"] = reason; pace_save(st)
                pace_log(f"{tag}: " f"/usage unreadable: {reason}; read: {usage_cmd_text()}; Claude lanes {kept} kept (no change)")
            return dict(st, why="unreadable", reason=reason, changed=False)
        if not dry: mem["unreadable_since"] = None; mem["unreadable_why"] = None; st.pop("unreadable_since", None); st.pop("unreadable_why", None)
        samples = [s for s in st.get("samples", []) if isinstance(s, list) and len(s) >= 2 and now - s[0] < 6 * 3600]
        new_week = bool(samples and u["week"] < samples[-1][1] - 5) or \
                   bool(st.get("reset") and abs(float(st["reset"]) - u["reset"]) > 3600 and now >= float(st["reset"]) - 300)
        if new_week:   # a new week started: old samples measure the old week's burn, the last-day boost belongs to the old week
            samples = []; st.pop("last_change", None); st.pop("boost_until", None)
        samples.append([now, u["week"], u.get("session"), None if agents is None else round(float(agents), 2)])
        st["samples"] = samples[-16:]; st["reset"] = u["reset"]
        seeded = pace_seed_boost(st, now) if first else False   # first pool only (queue-60): a new T3 boost seeds the lanes; burn is judged from now
        hours_left = max((u["reset"] - now) / 3600, 0.25)
        bu = boost_until() if first else 0   # owner 10 Dec t179u/t189u: during T3's boost the target is the boost end, not the weekly reset
        if bu: hours_left = max(min(hours_left, (bu - now) / 3600), 0.25)
        promo = pace_promo(c, now)
        plan_h = pace_plan_hours(promo, now, hours_left)
        need = max(100 - u["week"], 0) / plan_h
        pe = c.get("promo_end")
        if pe and now >= pe["ends"] and pace_promo_pool(pe):
            samples = [x for x in samples if x[0] >= pe["ends"]]
        # burn since the last lane change only (a cut is judged on the new lane count), over at least 60 minutes
        last = float(st.get("last_change") or 0)
        old = [x for x in samples if x[0] >= last and now - x[0] >= 3600]
        span_h = (now - old[0][0]) / 3600 if old else None
        rate = (u["week"] - old[0][1]) / span_h if old else None
        # queue-38: Claude-pool items that really held a lane over the window, time-weighted (a sample's count covers the gap before it)
        run_avg = None
        if old:
            seg = [(b[0] - a[0], b[3]) for a, b in zip(samples, samples[1:]) if a[0] >= old[0][0] and len(b) > 3 and b[3] is not None]
            if seg and sum(g for g, _ in seg) >= 0.5 * (now - old[0][0]): run_avg = sum(g * n for g, n in seg) / sum(g for g, _ in seg)
        # /usage gives whole percents: each reading can be off by 1 point, so the burn is known to +-1/span_h %/h. Act only when it is
        # out of band even after that error (9 Dec 20:00: a 1-point rounding made the lanes swing 9 -> 6 -> 5 -> 8 -> 5)
        err = 1.0 / span_h if span_h else None
        too_fast = rate is not None and rate - err > PACE_FAST * need
        too_slow = rate is not None and rate + err < PACE_SLOW * need
        slots = max(c["min_slots"], min(c["max_slots"], int(st.get("lanes") or pace_start_slots())))
        new = slots
        session = u.get("session") or 0
        why = f"week {u['week']}%, 5h {u.get('session')}%, {hours_left:.1f} h to reset, need {need:.2f}%/h, burn " + \
              (f"{rate:.2f}+-{err:.2f}%/h" if rate is not None else "n/a (too few samples)") + \
              (f" over {run_avg:.1f} Claude lanes held" if run_avg is not None else "") + (" (new week: samples cleared)" if new_week else "") + \
              (f"; T3 boost claude_slots: lanes set to {slots}" if seeded else "") + \
              (f"; promo end planned at {promo['factor']:g}x ({plan_h:.1f} weighted h)" if promo and plan_h > hours_left else "")
        if too_fast or too_slow:
            # lanes = needed rate / burn per item holding a lane; without a count, per lane as before (lanes x needed / burn)
            per = max(run_avg, 1.0) if run_avg is not None else slots
            target = round(per * need / max(rate, 0.25))
            # per item held, idle lanes can put the target on the wrong side: behind the line never cuts, ahead of it never raises
            target = max(target, slots) if too_slow else min(target, slots)
            if target < slots: target = max(c["min_slots"], target, slots - PACE_STEP)
            else: target = min(c["max_slots"], slots + PACE_STEP, target)
            if target > slots and session >= PACE_SESSION_GUARD:
                target = slots; why += f"; 5-hour window at {session}%: no increase"
            if target < slots and st.get("last_cut"):
                wait = median_item_minutes(now=now); gone = (now - float(st["last_cut"])) / 60
                if gone < wait:   # agents started before the last cut are still running: wait for them before judging again
                    target = slots; why += f"; cut wait: {gone:.0f} of {wait:.0f} min (median item duration) since the last cut: no cut"
            new = target
        changed = new != slots or st.get("lanes") != new or seeded
        if new != slots: st["last_change"] = now
        if new < slots: st["last_cut"] = now
        st["lanes"] = new
        pb = float(st.get("boost_until") or 0) if float(st.get("boost_until") or 0) > now else 0
        # last day, allowance left, lanes already at the top, burn still below the needed rate: xhigh for every Claude run
        if too_slow and hours_left <= 24 and not pb and not bu and new >= c["max_slots"] and u["week"] < 95:
            st["boost_until"] = u["reset"] - 300; changed = True; why += "; last-day xhigh boost on"
        elif pb and rate is not None and rate - err > need * 1.3:
            st.pop("boost_until", None); changed = True; why += "; last-day boost off (burning too fast)"
        elif not pb: st.pop("boost_until", None)
        bwhy, bch = _fable_bookkeeping(st, u, now, dry)
        fmode, fwhy = fable_mode(u, now, st.get("fable_mode") or "all")
        why += "".join("; " + w for w in bwhy) + "; " + fwhy + \
               ("" if fmode else f" (Fable line unreadable since {datetime.datetime.fromtimestamp(float(st['fable_unread_since'])).astimezone().strftime('%a %H:%M')}: mode stays {st.get('fable_mode') or 'all'})")
        changed = changed or bch
        if fmode and st.get("fable_mode") != fmode:
            st["fable_mode"] = fmode; st["fable_since"] = now_s(); changed = True
        st["last_tick"] = now; st["last_why"] = why
        line = f"{tag}: {why}; Claude lanes {slots} -> {new}" + ("" if changed else " (no change)")
        if dry: return dict(st, why=line, changed=changed)
        pace_save(st)
    pace_log(line)
    return dict(st, why=line, changed=changed)
_pace = {"thread": None, "last": 0.0, "acc": None, "unreadable_since": None, "unreadable_why": None, "pool": {}}
def pace_mem():
    """queue-60: the runner's pacing memory of this thread's Claude pool.
    For the first pool it is _pace itself, as before.
    Another pool has its own record in _pace["pool"].
    It holds the lanes-held average and any /usage read failure."""
    p = current_pool()
    if not p.get("config_dir"): return _pace
    return _pace["pool"].setdefault(p["name"], {"acc": None, "unreadable_since": None, "unreadable_why": None})
def pace_tag():
    """The pace.log tag of this thread's Claude pool: "pace" with one pool (as before), "pace <name>" while several run."""
    return f"pace {current_pool()['name']}" if multi_pool() else "pace"
USAGE_POOL_CMD_TEXT = "claude --setting-sources user -p /usage as bark-agent in its sandbox, CLAUDE_CONFIG_DIR = the pool's config_dir (no token)"
def usage_cmd_text(): return USAGE_POOL_CMD_TEXT if current_pool().get("config_dir") else USAGE_CMD_TEXT
def read_pool_usage(pool, now=None):
    """queue-60: /usage of a second Claude pool, in read_usage's shape.
    The pool's login is in its config_dir in the agent home.
    The runner user cannot read that home.
    So the call runs as bark-agent in the sandbox (sandbox_cmd).
    The folder goes in as CLAUDE_CONFIG_DIR; the token names are unset.
    Nothing in that folder is read here, only the call's output."""
    name = pool["name"]
    try: cmd = sandbox_cmd(f"usage-{name}", "/tmp", usage_cmd(), "bqa", claude_dir=pool["config_dir"])
    except Exception as e: return {"error": f"the sandbox call failed to build ({type(e).__name__}: {usage_excerpt(str(e), 120)})"}
    try: r = subprocess.run(cmd, cwd="/", stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        try: stop_unit(f"bqa-usage-{name}")
        except Exception: pass
        return {"error": "the call timed out after 120 s"}
    except Exception as e: return {"error": f"the call failed ({type(e).__name__}: {usage_excerpt(str(e), 120)})"}
    out = (r.stdout or "") + (r.stderr or "")
    u = parse_usage(out, now)
    if u and u.get("reset"): return u
    return {"error": usage_unreadable(out, r.returncode)}
def claude_lanes_held(workers, running):
    """queue-38 (rf7-007): Claude-pool items holding a lane now, counted as the loop counts pool_used["claude"] against the cap.
    An item holds its lane for its whole run, also between agent calls (a non-Claude review, a limit pause, push and gates);
    a Claude reviewer on an OpenCode or Haiku item holds no Claude lane and does not count."""
    return sum(1 for i in workers if i in running and item_provider(running[i]) == "claude")
def pool_lanes_held(workers, running):
    """queue-60: claude_lanes_held per Claude pool ({name: n}, by the pool each item runs on, item_pool); None with one pool."""
    if not multi_pool(): return None
    out = {p["name"]: 0 for p in claude_pools()}
    for i in workers:
        if i in running and item_provider(running[i]) == "claude":
            n = item_pool(i)["name"]; out[n] = out.get(n, 0) + 1
    return out
def pace_note_agents(n, now=None):
    """queue-38: add the Claude lanes-held count `n` to the time-weighted average since the last step (one call per loop)."""
    # queue-60: the average of this thread's Claude pool (pace_mem).
    now = now or time.time(); m = pace_mem(); a = m["acc"]
    if a is None: m["acc"] = [0.0, 0.0, now, n]; return
    dt = max(0.0, now - a[2]); a[0] += a[3] * dt; a[1] += dt; a[2] = now; a[3] = n
def pace_take_agents(now=None, n=None):
    """The average Claude lanes held since the last step (the current count when no time has passed), and restart it. `n`: the
    count now (default: the last one noted). None when nothing was ever noted (the step then judges per lane)."""
    now = now or time.time(); m = pace_mem()
    if n is None and m["acc"] is None: return None
    pace_note_agents(m["acc"][3] if n is None else n, now); a = m["acc"]
    avg = a[0] / a[1] if a[1] > 0 else float(a[3])
    m["acc"] = [0.0, 0.0, now, a[3]]
    return avg
def pace_tick(now=None, held=None, pools_held=None):
    """Called every runner loop: once per pace.minutes, read /usage and take one pacing step in the background (the /usage call can
    take up to 2 minutes). Only the runner process, never a dry run. True when a step started.
    queue-38: `held` (claude_lanes_held, from the loop) is sampled on every call for the step's burn per lane held."""
    # queue-60: with several Claude pools, `pools_held` (pool_lanes_held) feeds each pool's average.
    # The step then reads and paces every pool in turn.
    # The first goes as before; the others go through read_pool_usage.
    now = now or time.time(); c = pace_cfg()
    if DRY or not c["enabled"] or not _IS_RUNNER[0]: return False
    others = claude_pools()[1:]
    if pools_held is not None:
        for p in claude_pools():
            with pool_scope(p): pace_note_agents(pools_held.get(p["name"], 0), now)
    elif held is not None: pace_note_agents(held, now)
    if (_pace["thread"] and _pace["thread"].is_alive()): return False
    if not _pace["last"]:   # after a restart, keep the 30-minute rhythm from the last step in state
        try: _pace["last"] = float(pace_state(first_pool()).get("last_tick") or 0)
        except Exception: pass
    if now - _pace["last"] < c["minutes"] * 60: return False
    _pace["last"] = now
    agents = pace_take_agents(now)
    more = []
    for p in others:
        with pool_scope(p): more.append((p, pace_take_agents(now)))
    def run():
        try: pace_apply(read_usage(), time.time(), agents=agents)
        except Exception as e: pace_log(f"{pace_tag()}: step failed ({type(e).__name__}: {str(e)[:120]}); no change")
        for p, n in more:   # queue-60: each other Claude pool, on its own reading, state entry and lanes
            try: pace_apply(read_pool_usage(p), time.time(), agents=n, pool=p)
            except Exception as e: pace_log(f"pace {p['name']}: " f"step failed ({type(e).__name__}: {str(e)[:120]}); no change")
        try: sweep_effort_grants()
        except Exception: pass
    th = threading.Thread(target=run, daemon=True, name="usage-pace"); _pace["thread"] = th; th.start()
    return True

# ---------- Claude pools (queue-60): where a queued item starts ----------
def pool_usable(pool):
    """(usable, why): may new items start on this Claude pool?
    The first pool always may.
    A second pool needs pacing on and a good /usage reading.
    Its state entry must have lanes, from one good reading.
    And the runner's last read of it must not have failed.
    A good reading also proves that its login works.
    So a pool not logged in never gets an item."""
    if not pool.get("config_dir"): return True, ""
    if not pace_cfg()["enabled"]: return False, "pacing is off (settings pace.enabled), so its /usage is never read"
    with pool_scope(pool): m = pace_mem()
    st = pace_state(pool)
    if m.get("unreadable_since") or st.get("unreadable_since"):
        return False, "its last /usage read failed: " + str(m.get("unreadable_why") or st.get("unreadable_why") or "no reason")[:100]
    if not st.get("lanes"): return False, "no good /usage reading yet (is its account logged in?)"
    return True, ""
def pool_left(pool):
    """Allowance left on a Claude pool, in %.
    It is 100 minus the higher of week and 5-hour use.
    Both come from the last /usage sample in its state entry.
    It is -1 when there is none."""
    s = [x for x in pace_state(pool).get("samples") or [] if isinstance(x, list) and len(x) >= 2]
    if not s: return -1
    try: return max(0, 100 - max(int(s[-1][1]), int((s[-1][2] if len(s[-1]) > 2 else 0) or 0)))
    except Exception: return -1
def pool_view(running, now=None):
    """queue-60: the Claude pools as one scheduling pass sees them.
    It maps each name, in settings order, to a dict.
    pool: the claude_pools entry.
    lanes: its paced lanes (pool_lanes), or the whole cap without pacing.
    used: Claude-lane items running on it (item_pool).
    paused: the end of its Claude pause, 0 when none.
    usable and why: pool_usable; left: pool_left."""
    now = now or time.time(); on = pace_cfg()["enabled"]; out = {}
    for p in claude_pools():
        ok, why = pool_usable(p); pu = pause_until("claude", p)
        out[p["name"]] = {"pool": p, "lanes": pool_lanes(p) if on else int(SETTINGS["claude_slots"]), "used": 0,
                          "local_used": 0, "cloud_used": 0,
                          "paused": pu if pu > now else 0, "usable": ok, "why": why, "left": pool_left(p)}
    for i, it in running.items():
        n = item_pool(i)["name"]
        if item_provider(it) == "claude" and n in out:
            if cloud_item(i): out[n]["cloud_used"] += 1
            else:
                out[n]["local_used"] += 1
                out[n]["used"] += 1   # local lanes only: cloud slots are capped by claude_cloud.max_slots
    return out
def cloud_lane_counts(running):
    """(local_used, cloud_used) among running Claude items. Cloud items occupy running[] like local ones."""
    local = cloud = 0
    for i, it in (running or {}).items():
        if item_provider(it) != "claude": continue
        if cloud_item(i): cloud += 1
        else: local += 1
    return local, cloud
def cloud_overflow_ready(it, running, pool_name, cap, host_held=False, local_full=False):
    """True when this ready Claude item may start on Cloud overflow: enabled, eligible, cloud slots free,
    and (when overflow_only) local lanes are full or host_guard is holding local starts.
    Cloud slots are independent of local pool_lanes: local 12/12 can still launch up to max_slots cloud items.
    `cap` is kept for the caller signature (local lane cap) and is not a cloud quota."""
    cfg = cloud_cfg()
    if not cfg["enabled"]: return False
    if pool_name and pool_name not in cfg["pools"]: return False
    if not cloud_eligible(it, item_runner(it), pool_name or "pool1"): return False
    _local, cloud = cloud_lane_counts(running)
    if cloud >= cfg["max_slots"]: return False
    if cfg["overflow_only"] and not (host_held or local_full): return False
    return True
def note_cloud_or_local(id, cloud):
    if cloud: mark_cloud(id)
    else: mark_local(id)
def pool_sandbox_ok(it):
    """queue-60: do the item's agents run in the bark-agent sandbox?
    Only there is a second pool's account reachable.
    True when its worktree is in the agent root already.
    Or, for an adopt row not started yet, when its adopted worktree is in the agent root.
    Or when agent_mode_for puts a new worktree there.
    A dry run starts no agent, so every item counts."""
    if DRY: return True
    wt = sget(it["id"], "wt-started")
    if wt: return in_agent_root(wt)
    # T3 20 Dec 2026: an adopt row not started yet continues in its adopted worktree (later_gates_src reads it the same way),
    # so it is in the sandbox when that worktree is in the agent root. agent_mode_for is False for every adopt row, which left
    # such rows waiting on a paused first pool while pool 2 had free lanes.
    adopt = str(it.get("adopt") or "-").strip()
    if adopt not in ("-", ""): return in_agent_root(adopt.split("|", 1)[0])
    return bool(agent_mode_for(it))
def pool_session_live(id):
    """Has the item an unfinished Claude phase?
    Its session id is kept in state/<id>/session-<tag> (run_agent).
    That session lives in the account it started on."""
    try: return any(n.startswith("session-") for n in os.listdir(P("state", id)))
    except OSError: return False
def pool_pick(it, view, now=None):
    """queue-60: (pool, pause_reason, lane_reason) for a queued item.
    It is used while several Claude pools run; `view` is pool_view's.
    - A live Claude session keeps the item on its pool.
      Sessions are per account (state/<id>/pool).
      With no record it is the first pool.
      One-pool mode writes none, so older sessions are there.
    - Else the candidates are the usable pools (pool_usable).
      A second pool needs an item in the sandbox (pool_sandbox_ok).
    - A Claude-lane item takes an open pool with free lanes.
      A Fable row prefers a pool where Fable is in.
      Then the lowest lane utilization ratio (-used/lanes) and fewest lanes in use win so active lanes balance across pools.
      Then the most allowance left (pool_left), then the settings order.
    - All candidates paused: a Claude or Haiku item waits (pause_reason).
      An OpenCode or codex item never waits for a Claude pool (queue-65: codex has its own pause).
      Its Claude reviewer waits in run_agent if it must.
    - Open candidates but all full: lane_reason (LANE_WAIT).
      That holds only when nothing else holds the item."""
    now = now or time.time(); lane = item_provider(it); order = list(view)
    name = (sget(it["id"], "pool") or "").strip()
    rec = pool_named(name) if name else first_pool()
    locked = bool(rec) and pool_session_live(it["id"])
    cands = [view[rec["name"]]] if locked else [v for v in view.values() if v["usable"] and (not v["pool"].get("config_dir") or pool_sandbox_ok(it))]
    cands = cands or [view[order[0]]]
    fable = fable_only(it["id"]) or "fable" in str((resolve_model(it.get("model", "")) or {}).get("model", it.get("model", "")))
    strategy = str(SETTINGS.get("claude_pool_strategy") or "balanced").strip().lower()
    if strategy == "priority":
        rank = lambda v: (0 if fable and pause_until("fable", v["pool"]) > now else 1, -order.index(v["pool"]["name"]), -(v["used"] / max(1, v["lanes"])), -v["used"], v["left"])
    else:
        rank = lambda v: (0 if fable and pause_until("fable", v["pool"]) > now else 1, -(v["used"] / max(1, v["lanes"])), -v["used"], v["left"], -order.index(v["pool"]["name"]))
    opened = [v for v in cands if not v["paused"]]
    if not opened:
        first_free = min(cands, key=lambda v: v["paused"])
        if lane not in ("claude", "haiku"): return first_free["pool"], None, None
        why = f"session: {first_free['pool']['name']}" if locked else "paused: " + ",".join(v["pool"]["name"] for v in cands)
        return first_free["pool"], f"{lane} usage-limit pause until " + datetime.datetime.fromtimestamp(first_free["paused"]).astimezone().strftime("%H:%M %Z") + f" ({why})", None
    if lane != "claude": return max(opened, key=rank)["pool"], None, None
    free = [v for v in opened if v["used"] < v["lanes"]]
    if free: return max(free, key=rank)["pool"], None, None
    return max(opened, key=rank)["pool"], None, f"{LANE_WAIT} claude lane (" + ", ".join(f"{v['pool']['name']}: {v['used']} of {v['lanes']}" for v in opened) + ")"

# ---------- scheduler ----------
def start_first_rank(items):
    """{id: rank} of the rows that sort before every other row in the loop; the lowest rank goes first (queue-64).

    Rank 0: the runner's own main-red diagnosis rows (bqlib/mainred.py diag_first).
    Then settings start_first (T3 17 Dec: workflow fixes first), a list of ids, in list order.
    A row not named here sorts after them, as before.
    This is order only: dependencies and every start rule still apply."""
    rank = {it["id"]: 0 for it in items if diag_first(it)}
    sf = SETTINGS.get("start_first")
    for k, id in enumerate(x for x in (sf if isinstance(sf, list) else []) if isinstance(x, str)):
        rank.setdefault(id, 1 + k)
    return rank
def gate_reason():
    for pat in SETTINGS["wait_for_processes"]:
        if not DRY and subprocess.run(["pgrep", "-f", pat], capture_output=True).returncode == 0:
            return f"waiting for {pat} to finish"
        if DRY and os.environ.get("BQ_GATE_BLOCK") == "1": return f"waiting for {pat} to finish (dry)"
    return None
def queue_pr_urls(items): return {u for u in (sget(i["id"], "pr") for i in items) if u}

# ---------- P0: STOP metadata, drain-restart sentinel, push alerts ----------
ALERTS_JSONL = P("state", "alerts.jsonl")
ALERT_RATE_FILE = P("state", "alert-rate.json")
def _read_json_file(path):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except Exception: return None
def read_stop_meta(path=None):
    """STOP file contents. JSON {requested_at, reason, ttl_min, expires_at} from `bqueue stop --reason/--ttl-min`, or a legacy
    plain timestamp / `touch STOP`. None when the file is absent. Never raises."""
    path = path or STOPFILE
    if not os.path.exists(path): return None
    try: text = open(path, encoding="utf-8", errors="replace").read()
    except Exception: text = ""
    meta = {"raw": text, "legacy": True, "reason": "", "requested_at": None, "ttl_min": None, "expires_at": None}
    try: meta["mtime"] = os.path.getmtime(path)
    except OSError: meta["mtime"] = time.time()
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
            if isinstance(data, dict):
                meta["legacy"] = False
                meta["reason"] = str(data.get("reason") or "")
                meta["requested_at"] = data.get("requested_at")
                meta["ttl_min"] = data.get("ttl_min")
                exp = data.get("expires_at")
                try: meta["expires_at"] = float(exp) if exp is not None else None
                except (TypeError, ValueError): meta["expires_at"] = None
        except Exception: pass
    if meta["requested_at"] is None: meta["requested_at"] = meta["mtime"]
    return meta
def stop_expired(meta=None, now=None):
    meta = read_stop_meta() if meta is None else meta
    if not meta or meta.get("expires_at") is None: return False
    try: return (now or time.time()) >= float(meta["expires_at"])
    except (TypeError, ValueError): return False
def stop_active(now=None):
    """True when STOP exists and is not an expired TTL. An expired TTL STOP is removed here."""
    meta = read_stop_meta()
    if not meta: return False
    if stop_expired(meta, now):
        try: os.remove(STOPFILE)
        except OSError: pass
        log("STOP TTL expired; resuming")
        return False
    return True
def stop_age_seconds(meta=None, now=None):
    meta = meta or read_stop_meta()
    if not meta: return 0.0
    now = now or time.time()
    req = meta.get("requested_at")
    try:
        if isinstance(req, (int, float)): return max(0.0, now - float(req))
        if isinstance(req, str) and req.strip():
            try: return max(0.0, now - float(req))
            except ValueError: pass
    except Exception: pass
    return max(0.0, now - float(meta.get("mtime") or now))
def write_stop(reason="", ttl_min=None, now=None):
    """Write STOP as JSON. Never used by drain-restart. ttl_min None: no expiry (manual off switch)."""
    now = now or time.time()
    rec = {"requested_at": now, "reason": str(reason or ""), "by": os.environ.get("SUDO_USER") or os.environ.get("USER") or ""}
    if ttl_min is not None:
        rec["ttl_min"] = float(ttl_min); rec["expires_at"] = now + float(ttl_min) * 60
    tmp = STOPFILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(rec, f); f.write("\n")
    os.replace(tmp, STOPFILE)
    return rec
def read_drain_meta():
    if not os.path.exists(DRAINFILE): return None
    data = _read_json_file(DRAINFILE)
    if isinstance(data, dict): return data
    return {"requested_at": os.path.getmtime(DRAINFILE), "deadline": None, "reason": "", "by": ""}
def write_drain_restart(max_wait_min=45, reason="", by="", now=None):
    """Write state/drain-restart. Never touches STOP."""
    now = now or time.time()
    rec = {"requested_at": now, "deadline": now + float(max_wait_min) * 60, "reason": str(reason or ""),
           "by": by or os.environ.get("SUDO_USER") or os.environ.get("USER") or ""}
    os.makedirs(STATE, exist_ok=True)
    tmp = DRAINFILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(rec, f); f.write("\n")
    os.replace(tmp, DRAINFILE)
    return rec
def drain_deadline_passed(meta=None, now=None):
    meta = meta or read_drain_meta()
    if not meta: return False
    try: return (now or time.time()) > float(meta.get("deadline") or 0)
    except (TypeError, ValueError): return False
def _alert_rate():
    data = _read_json_file(ALERT_RATE_FILE)
    return data if isinstance(data, dict) else {}
def emit_alert(key, message, severity="P0", now=None, force=False):
    """Append one JSON line to state/alerts.jsonl and, when configured, run alert_cmd and/or POST alert_webhook.
    Rate-limited to once per alert_rate_limit_minutes (default 30) per key until the key is cleared. Never raises:
    a webhook or command failure is logged and recorded as delivery status. No secrets belong in git; the webhook URL
    is read from settings.json on the host only."""
    now = now or time.time(); key = str(key or "alert"); message = str(message or "")
    try: os.makedirs(STATE, exist_ok=True)
    except Exception: pass
    limit = float(SETTINGS.get("alert_rate_limit_minutes", 30) or 30) * 60
    rate = _alert_rate(); last = float(rate.get(key) or 0)
    skipped = (not force) and last and (now - last) < limit
    delivery = {"cmd": "skipped-rate-limit" if skipped else "not-configured", "webhook": "skipped-rate-limit" if skipped else "not-configured"}
    if not skipped:
        cmd = SETTINGS.get("alert_cmd")
        if cmd:
            try:
                argv = cmd if isinstance(cmd, (list, tuple)) else shlex_split_alert(cmd)
                env = dict(os.environ); env["BQ_ALERT_KEY"] = key; env["BQ_ALERT_SEVERITY"] = severity; env["BQ_ALERT_MESSAGE"] = message
                r = subprocess.run(list(argv), capture_output=True, text=True, timeout=30, env=env)
                delivery["cmd"] = "ok" if r.returncode == 0 else f"exit {r.returncode}"
                if r.returncode != 0: log(f"alert_cmd failed ({r.returncode}): {(r.stderr or r.stdout or '')[:160]}")
            except Exception as e:
                delivery["cmd"] = f"error:{type(e).__name__}"; log(f"alert_cmd failed: {type(e).__name__}: {str(e)[:160]}")
        hook = SETTINGS.get("alert_webhook")
        if hook:
            try:
                body = json.dumps({"severity": severity, "key": key, "message": message, "ts": now}).encode()
                req = urllib.request.Request(str(hook), data=body, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    delivery["webhook"] = f"http {getattr(resp, 'status', 200)}"
            except Exception as e:
                delivery["webhook"] = f"error:{type(e).__name__}"; log(f"alert_webhook failed: {type(e).__name__}: {str(e)[:160]}")
        rate[key] = now
        try:
            tmp = ALERT_RATE_FILE + ".tmp"
            json.dump(rate, open(tmp, "w")); os.replace(tmp, ALERT_RATE_FILE)
        except Exception: pass
    rec = {"ts": now, "time": now_s(), "severity": severity, "key": key, "message": message, "delivery": delivery, "rate_limited": bool(skipped)}
    try:
        with open(ALERTS_JSONL, "a", encoding="utf-8") as f: f.write(json.dumps(rec, sort_keys=True) + "\n")
    except Exception as e: log(f"alerts.jsonl write failed: {type(e).__name__}: {str(e)[:120]}")
    if not skipped: log(f"{severity} alert [{key}]: {message}")
    return rec
def shlex_split_alert(cmd):
    return shlex.split(str(cmd))
def clear_alert_key(key):
    rate = _alert_rate()
    if key in rate:
        rate.pop(key, None)
        try: json.dump(rate, open(ALERT_RATE_FILE, "w"))
        except Exception: pass
def global_reason(items):
    if stop_active(): return "STOP file present"
    if drain_requested(): return "draining for restart"
    g = gate_reason()
    if g: return g
    return agent_token_reason()
TOKEN_RECHECK_S = 60
_TOKEN_REASON = {"at": 0.0, "key": None, "why": None}
def agent_token_reason(now=None):
    """queue-28 (owner Q8 A, point 1): while agent_user.readonly_token is on and a token check fails (agent_token_check: the write
    token still reachable, the read-only file missing or the same token), the STATUS reason why no agent session starts; None
    when the checks pass or the setting is off (the default: deploying the code changes nothing). Asked at most once a minute
    per settings. Each unit start runs the checks again (sandbox_cmd); a stale pass here never starts a unit."""
    c = token_cfg()
    if not c["on"]: return None
    now = now or time.time(); key = json.dumps(c, sort_keys=True)
    if _TOKEN_REASON["key"] == key and 0 <= now - _TOKEN_REASON["at"] < TOKEN_RECHECK_S: return _TOKEN_REASON["why"]
    try: agent_token_check(); why = None
    except AgentTokenRefused as e: why = str(e)
    except Exception as e: why = f"the check itself failed ({type(e).__name__})"   # fail closed
    if why: why = (f"agent token check failed: {why}; no agent session starts (queue-28, Q8). T3: fix the token files "
                   "(docs/howto.d/queue-28-readonly-agent-token.md), or set agent_user.readonly_token false to roll back")
    _TOKEN_REASON.update(at=now, key=key, why=why)
    return why
def load_per_cpu():
    try: return os.getloadavg()[0] / (os.cpu_count() or 1)
    except Exception: return 0.0

# ---------- host health and the start guard (load guard v2, 9 Dec 2026 audit) ----------
# Why: the old guard held every Claude start while the 1-minute load average was over 1.5 per CPU. The load average counts runnable
# AND uninterruptible (disk-wait) tasks and spikes with bursts of short test processes, so it said "very high" for hours while
# CPUs were not the limit, it had no hysteresis, it ran before the real blocker check (so every waiting item was labelled
# "server load" instead of "depends on X"), and its reason text carried the number (a new log line per item per poll: 25k lines).
# v2 measures real utilisation (/proc/stat busy%) and real CPU pressure (PSI), holds only items that are otherwise ready, uses
# hysteresis, always lets one start through every trickle_minutes (throttle, never block) and only blocks hard on low memory.
# queue-47 (T3 t302, 13 Dec 2026): PSI alone missed an overloaded host (load 34-39 on 16 vCPU, pressure avg60 ~66% < 85%), so the
# claude pool (haiku shares it) is also held while the 5-minute load is above load5_hold_per_cpu x nproc, and released only once it
# is at or below load5_release_per_cpu x nproc AND the PSI/busy release holds. The 5-minute figure (not the 1-minute one the old
# guard used) rides out short test bursts. The opencode pool keeps its PSI/busy-only guard unless opencode_load5_hold_per_cpu is set.
HOST_DEFAULTS = {"enabled": True,
                 "claude_psi_hold": 85.0, "claude_psi_release": 60.0, "claude_busy_hold": 97.0, "claude_busy_release": 90.0,
                 "opencode_psi_hold": 65.0, "opencode_psi_release": 40.0, "opencode_busy_hold": 95.0, "opencode_busy_release": 85.0,
                 "load5_hold_per_cpu": 1.5, "load5_release_per_cpu": 1.2,
                 "opencode_load5_hold_per_cpu": None, "opencode_load5_release_per_cpu": None,
                 "mem_hold_mb": 2500, "mem_release_mb": 4000, "mem_hard_mb": 1200, "io_full_hold": 30.0,
                 "trickle_minutes": 4, "stall_alert_minutes": 30}
def host_cfg():
    d = dict(HOST_DEFAULTS); d.update(SETTINGS.get("host_guard") or {}); return d
_HOST = {"cpu": None, "busy": None, "hold": {"claude": False, "opencode": False, "mem": False}, "since": {}, "trickle": {}, "snap": {}}
def _read_psi(name):
    out = {}
    try:
        for line in open(f"/proc/pressure/{name}"):
            p = line.split()
            out[p[0]] = {kv.split("=")[0]: float(kv.split("=")[1]) for kv in p[1:] if kv.split("=")[0].startswith("avg")}
    except Exception: pass
    return out
def _cpu_times():
    v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]   # user nice system idle iowait irq softirq steal (guest is inside user)
    return v[3] + v[4], sum(v)   # iowait is idle CPU, not work
def _kv_file(path):
    d = {}
    for line in open(path):
        k, _, rest = line.partition(":")
        try: d[k.strip()] = int(rest.split()[0])
        except Exception: pass
    return d
def host_sample(now=None):
    """Sample once per loop. busy% is an exponential average (~2 min) of real CPU use; PSI is the kernel's own pressure figure."""
    now = now or time.time(); h = {"t": now}
    try: h["load1"], h["load5"], _ = os.getloadavg()
    except Exception: pass
    h["nproc"] = os.cpu_count() or 1
    try:
        idle, total = _cpu_times(); prev = _HOST["cpu"]; _HOST["cpu"] = (idle, total, now)
        if prev and total > prev[1] and now - prev[2] >= 1:
            inst = 100.0 * (1.0 - (idle - prev[0]) / float(total - prev[1])); dt = now - prev[2]
            a = 1.0 - 2.718281828 ** (-dt / 120.0); b = _HOST["busy"]
            _HOST["busy"] = inst if b is None else b + a * (inst - b)
            h["busy_now"] = inst
        h["busy"] = _HOST["busy"]
    except Exception: pass
    cpu, io, mem = _read_psi("cpu"), _read_psi("io"), _read_psi("memory")
    h["psi_cpu10"] = cpu.get("some", {}).get("avg10"); h["psi_cpu60"] = cpu.get("some", {}).get("avg60")
    h["psi_io_full60"] = io.get("full", {}).get("avg60"); h["psi_mem_full60"] = mem.get("full", {}).get("avg60")
    try:
        m = _kv_file("/proc/meminfo"); h["mem_avail_mb"] = m["MemAvailable"] // 1024
        h["swap_used_mb"] = (m.get("SwapTotal", 0) - m.get("SwapFree", 0)) // 1024
    except Exception: pass
    try:
        for line in open("/proc/stat"):
            if line.startswith("procs_running"): h["runnable"] = int(line.split()[1]) - 1
            elif line.startswith("procs_blocked"): h["d_state"] = int(line.split()[1])
    except Exception: pass
    _HOST["snap"] = h; return h
def host_update(h=None, cfg=None):
    """Apply hysteresis to the snapshot and flip the per-pool hold flags. Logs only when a flag flips."""
    h = h or _HOST["snap"] or host_sample(); cfg = cfg or host_cfg(); now = h.get("t", time.time())
    psi10, psi60, busy = h.get("psi_cpu10"), h.get("psi_cpu60"), h.get("busy")
    def flip(key, on, why):
        if _HOST["hold"][key] != on:
            _HOST["hold"][key] = on; _HOST["since"][key] = now
            log(f"host guard: {key} starts {'held' if on else 'released'} ({why})")
    load5, nproc = h.get("load5"), h.get("nproc") or os.cpu_count() or 1
    for pool in ("claude", "opencode"):
        hold, rel = cfg[f"{pool}_psi_hold"], cfg[f"{pool}_psi_release"]; bh, br = cfg[f"{pool}_busy_hold"], cfg[f"{pool}_busy_release"]
        cur = _HOST["hold"][pool]
        # queue-47 load hold: an extra OR on the hold, an extra AND on the release; off for a pool without thresholds or without load5
        lh, lr = cfg.get(f"{pool}_load5_hold_per_cpu"), cfg.get(f"{pool}_load5_release_per_cpu")
        if pool == "claude": lh, lr = cfg.get("load5_hold_per_cpu"), cfg.get("load5_release_per_cpu")
        if lr is None: lr = lh
        load_on = load5 is not None and lh is not None
        load_high = load_on and load5 > lh * nproc
        load_ok = not load_on or load5 <= lr * nproc
        load_txt = f"load5 {load5:.1f} on {nproc} CPUs" if load5 is not None else ""
        if psi60 is None or busy is None:
            if not load_on: flip(pool, False, "no pressure data"); continue
            if not cur and load_high: flip(pool, True, f"load high: {load_txt}, no pressure data")
            elif cur and load_ok: flip(pool, False, f"load back down: {load_txt}, no pressure data")
            continue
        cpu_sat = psi60 >= hold and busy >= bh
        cpu_ok = psi10 is not None and psi10 <= rel or busy <= br
        if not cur and cpu_sat: flip(pool, True, f"CPU saturated: pressure {psi60:.0f}%, busy {busy:.0f}%")
        elif not cur and load_high: flip(pool, True, f"load high: {load_txt} (pressure {psi60:.0f}%, busy {busy:.0f}%)")
        elif cur and cpu_ok and load_ok:
            flip(pool, False, f"CPU headroom back: pressure {psi10}%, busy {busy:.0f}%" + (f", {load_txt}" if load_on else ""))
    avail = h.get("mem_avail_mb")
    if avail is not None:
        cur = _HOST["hold"]["mem"]
        if not cur and (avail < cfg["mem_hold_mb"] or (h.get("psi_io_full60") or 0) >= cfg["io_full_hold"]):
            flip("mem", True, f"memory {avail} MB available, I/O stall {h.get('psi_io_full60')}%")
        elif cur and avail >= cfg["mem_release_mb"] and (h.get("psi_io_full60") or 0) < cfg["io_full_hold"] / 2: flip("mem", False, f"memory {avail} MB available")
def host_hold_reason(pool, now=None):
    """None = a start is allowed now. Otherwise a short, stable reason (no numbers: the loop logs a changed reason once).
    CPU or I/O holds are a throttle: one start per trickle_minutes still passes. Memory below mem_hard_mb is a hard stop."""
    cfg = host_cfg()
    if not cfg["enabled"]: return None
    now = now or time.time(); hd = _HOST["hold"]; snap = _HOST["snap"]
    p = host_pool(pool)
    if (snap.get("mem_avail_mb") or 10**9) < cfg["mem_hard_mb"]: return "host memory critically low: new starts stopped until memory frees up"
    if not (hd.get(p) or hd["mem"]): return None
    if now - _HOST["trickle"].get(p, 0) >= cfg["trickle_minutes"] * 60: return None
    return "host busy (CPU, load, memory or disk pressure): starts throttled to one every few minutes until it eases"
def host_pool(pool):
    """The host-guard pool a lane counts in. Haiku and codex (queue-65) agents run their tools and tests on this host as Claude
    agents do, so they share the claude pool's hold and its one-start-per-trickle spacing."""
    return "claude" if pool in ("claude", "haiku", "codex") else pool
def host_note_start(pool, now=None):
    p = host_pool(pool)
    _HOST["trickle"][p] = now or time.time()   # recorded for every start, so a hold that begins right after one still spaces the next
def host_starts_held():
    """queue-39: why the host load guard holds new starts right now, or None. The trial merge with main (bqlib/models.py
    stale_base_gate: npm ci, a build and the scan) runs only when this is None. Unlike host_hold_reason, the trickle never lets
    it through: the one start per trickle_minutes stays an agent's. The claude pool's hold counts, since the check runs on this
    host as the later gates do, and so does the memory hold. With guard v2 off, it is the run loop's old claude load line
    (claude_max_load_per_cpu over the 1-minute load per CPU)."""
    cfg = host_cfg()
    if not cfg["enabled"]:
        return "load high (the old load-average guard)" if load_per_cpu() > SETTINGS.get("claude_max_load_per_cpu", 1.5) else None
    if (_HOST["snap"].get("mem_avail_mb") or 10**9) < cfg["mem_hard_mb"]: return "host memory critically low"
    if _HOST["hold"].get("claude") or _HOST["hold"].get("mem"): return "host busy (CPU, load, memory or disk pressure)"
    return None
SB_HOLD[0] = lambda: host_starts_held()   # read at call time, so a test's bqueue.host_starts_held = ... reaches it

# ---------- start watchdog: nothing started for 30 minutes while runnable items wait ----------
_LAST_START = [0.0]
LAST_START_FILE = P("state", "last-start")
def note_start(now=None):
    _LAST_START[0] = now or time.time()
    try: open(LAST_START_FILE, "w").write(f"{int(_LAST_START[0])}\n")
    except Exception: pass
def last_start_ts():
    if not _LAST_START[0]:
        try: _LAST_START[0] = float(open(LAST_START_FILE).read().strip())
        except Exception: _LAST_START[0] = time.time()
    return _LAST_START[0]
OWNER_WAIT_LABELS = ("ready-to-merge",)
OWNER_DECISION_LABELS = ("needs-owner-decision",)
def brake_count(items, openurls):
    return len([u for u in queue_pr_urls(items) if u in openurls])
def owner_wait_count(items, prs_by_repo):
    """Queue PRs labelled ready-to-merge. P1: brake_open_prs is the merge-loop throughput brake, so
    needs-owner-decision PRs are counted separately and do not halt unrelated packages. Agent-owned PRs
    (in-progress, needs-attention) count only toward the higher safety cap `brake_total_prs`."""
    q = queue_pr_urls(items)
    return len([p for ps in prs_by_repo.values() if ps for p in ps
                if p["url"] in q and any(l in OWNER_WAIT_LABELS for l in p.get("labels") or [])])
def owner_decision_count(items, prs_by_repo):
    """Queue PRs labelled needs-owner-decision. Tracked in STATUS.md; a digest alert fires at the threshold."""
    q = queue_pr_urls(items)
    return len([p for ps in prs_by_repo.values() if ps for p in ps
                if p["url"] in q and any(l in OWNER_DECISION_LABELS for l in p.get("labels") or [])])
def unknown_repo_reasons(prs_by_repo):
    """queue-02 (research-12 F5): {repo: reason} for every repo whose open-PR list is unknown this poll. Nothing starts there."""
    return {r: f"open-PR list for {r} unknown (gh failed, timed out or this poll's gh budget ran out); starting nothing in {r} until it is read (fail closed, queue-02)"
            for r, v in prs_by_repo.items() if v is None}
def brake_counts(items, prs_by_repo):
    """(owner-wait count, open queue PR count, repos never read) for the brake. research-12 F5: an unknown list used to make
    both counts 0, so new code could start past the brake. Now a repo whose list is unknown this poll is counted with the last
    list read in full; a repo never read in full makes the count unknown, and the caller holds code starts (fail closed)."""
    lists, never = {}, []
    for r, v in prs_by_repo.items():
        if v is None: v = last_open_prs(r)
        if v is None: never.append(r)
        else: lists[r] = v
    openurls = {p["url"] for ps in lists.values() for p in ps}
    return owner_wait_count(items, lists), brake_count(items, openurls), sorted(never)
def item_reason(it, items, running, openprs_by_repo):
    id = it["id"]
    if not os.path.exists(os.path.join(PROMPTS, it["prompt_file"])): return "prompt file missing"
    if it["repo"] not in REPOS: return f"unknown repo {it['repo']}"
    rn = item_runner(it)   # queue-65: the runner the row really runs on (a Class 5 row may be routed to money-astra)
    if not rn: return f"unknown model {it['model']}"
    why = bark_run_reason(it) or codex_run_reason(it)   # queue-28 (Q8 A point 3): with require_sandbox on, an item that would run as bark waits; queue-65: codex runs only as bark-agent
    if why: return why
    if rn["runner"] == "opencode" and not opencode_ready(): return "volume model not ready (opencode not logged in)"
    if fable_wait(id):
        return "waiting for Fable (owner 9 Dec P4: this review must run on Fable, no Opus fallback)"
    prs = openprs_by_repo.get(it["repo"])
    if prs is None: return "GitHub PR list unavailable"
    for _d, _key, why in dep_blocks(it): return why
    A = areas_of(it)
    if not A and kind_of(it) != "research": return "no areas declared"
    if it["repo"] == "BLOOM" and kind_of(it) != "research" and not bloom_imported():   # t224: the docs-only/area guard ends with the import (Q6 b)
        bg = SETTINGS.get("bloom_guard") or {}
        if bg.get("mode") == "area":   # owner 9 Dec 21:04: lots of BLOOM work now, but never in what bark-recon covers (its trees reach BLOOM through the Saturday import)
            pre = tuple(bg.get("recon_covered_prefixes", []))
            bad = [a for a in A if pre and a.startswith(pre)]
            if bad: return f"held: BLOOM area {bad[0]} is covered by bark-recon until the import (owner 9 Dec 21:04); build it in bark-recon or pick an area it does not cover"
        elif any(not a.startswith("docs/") for a in A): return "held: BLOOM code work is blocked until the recon import (owner 2026-12-08); build it in bark-recon"
    if subject_needs_gate11(it): return f"commit_subject {it['commit_subject']} fails gate 11 on BLOOM main after the import; run `bqueue bloom-subjects --apply`"
    if kind_of(it) == "research": return None  # read-only research never conflicts (owner 2026-12-08)
    for _key, why in overlap_blocks(it, running, prs): return why
    return None
def fan_in_track(fan, items, running, prs_by_repo, complete=True, now=None, ctx=None):
    """Keep state/fan-in.json: per blocker the count, the held ids and since when it has held >= fan_in_alert items. Returns the
    blockers past fan_in_alert_minutes (default 60) as [(key, ids, minutes, reason)], biggest first, and logs each once when it
    starts. With an incomplete PR list (a gh error) a running alert clock is kept, never restarted by the missing overlaps."""
    now = now or time.time(); limit = fan_in_alert(); mins = float(SETTINGS.get("fan_in_alert_minutes", 60))
    path = P("state", FAN_IN_FILE)
    try: old = json.load(open(path)).get("blockers", {})
    except Exception: old = {}
    pr_meta = {p["url"]: p for ps in prs_by_repo.values() for p in (ps or [])}
    ctx = ctx or fan_ctx(items, prs_by_repo)
    out, alerts = {}, []
    keys = set(fan) | ({k for k, o in old.items() if o.get("since")} if not complete else set())
    for key in keys:
        o = old.get(key) or {}
        ids = fan.get(key, [])
        if not complete and o.get("since") and len(ids) < limit: ids = o.get("items") or ids
        since = (o.get("since") or now) if len(ids) >= limit else None
        rec = {"count": len(ids), "items": ids, "since": since}
        if key in pr_meta: rec.update(number=pr_meta[key]["number"], base=pr_meta[key].get("base"), head=pr_meta[key].get("head"))
        elif o.get("number"): rec.update({k: o[k] for k in ("number", "base", "head") if k in o})
        if since and now - since > mins * 60:
            why = blocker_reason(key, items, running, prs_by_repo, ctx)
            rec.update(alerted=True, reason=why)
            alerts.append((key, ids, int((now - since) // 60), why))
            if not o.get("alerted"):
                log(f"fan-in alert: {blocker_label(key)} has held {len(ids)} queued items for over {int(mins)} minutes ({why}); listed under Waiting for Charlie / T3 in STATUS.md")
        out[key] = rec
    try:
        os.makedirs(STATE, exist_ok=True); tmp = path + ".tmp"
        json.dump({"updated": now, "alert": limit, "blockers": out}, open(tmp, "w"), indent=1, sort_keys=True); os.replace(tmp, path)
    except Exception as e: log(f"fan-in state not written: {str(e)[:150]}")
    alerts.sort(key=lambda a: (-len(a[1]), a[0]))
    return alerts
def plan_status_tick(items, running, prs_by_repo, fan, ctx, now=None):
    """Every plan_check_minutes (60) the loop runs plan_check on its own fan-in count and logs one line; the counts line is kept
    for STATUS.md in between. No extra gh call: the loop's PR lists and merge-state cache are used."""
    now = now or time.time()
    if _PLAN["line"] and now - _PLAN["at"] < float(SETTINGS.get("plan_check_minutes", 60)) * 60: return _PLAN["line"]
    r = plan_check(items, running, prs_by_repo, fan=fan, ctx=ctx)
    at = datetime.datetime.fromtimestamp(now).astimezone().strftime("%H:%M")
    inc = f"; incomplete: PR list unknown for {', '.join(r['unknown'])}" if r["unknown"] else ""
    _PLAN.update(at=now, line=f"- Plan check ({at}, hourly, N={r['n']}): {plan_counts(r)}{inc}. Details: `bqueue plan-check`")
    log(f"plan-check: {plan_total(r)} violation(s): {plan_counts(r)}{inc}")
    return _PLAN["line"]
STALL_STATE = {"alert": "", "logged": 0.0}
HEARTBEAT_FILE = P("state", "loop-heartbeat")
ZERO_LANES_FILE = P("state", "zero-lanes-since")
def write_heartbeat():
    open(HEARTBEAT_FILE, "w").write(f"{int(time.time())}\n")
def stall_limit_seconds(n_workers):
    """No-start stall threshold: stall_alert_idle_minutes (default 20) when workers == 0, stall_alert_minutes (default 30) otherwise."""
    if n_workers:
        mins = SETTINGS.get("stall_alert_minutes", host_cfg().get("stall_alert_minutes", 30))
    else:
        mins = SETTINGS.get("stall_alert_idle_minutes", 20)
    try: return max(0.0, float(mins) * 60)
    except (TypeError, ValueError): return (30 if n_workers else 20) * 60
def classify_stall_cause(pending, workers, running, reason, brake, brake_why, unknown, lanes, held_by_host, ready_free):
    """One label for why nothing started. Order matches the loop's hold priority."""
    r = str(reason or "")
    if r == "STOP file present" or r.startswith("STOP"): return "STOP"
    if "draining for restart" in r: return "drain-restart"
    if r.startswith("waiting for "): return "wait_for_processes"
    if "agent token" in r: return "agent_token_reason"
    if unknown: return "unknown"
    if brake: return "brake"
    if lanes is not None and int(lanes) <= 0: return "lanes == 0"
    if pending and all_needed_pools_paused(pending, time.time()): return "all Claude pools paused"
    if held_by_host and not ready_free: return "host_guard"
    waits = [(sget(it["id"], "waiting") or "") for it in pending]
    if pending and waits and all(w and not w.startswith(LANE_WAIT) and not w.startswith("ready:") for w in waits):
        if any("host busy" in w or "host memory" in w for w in waits): return "host_guard"
        return "100%-blocked queue"
    if ready_free: return "lanes free but not claimed"
    return r or "unknown stall cause"
def all_needed_pools_paused(pending, now=None):
    """True when every pool a pending item would use is in a usage-limit / reset pause with a future end."""
    now = now or time.time()
    if not pending: return False
    pools = set()
    for it in pending:
        try: pools.add(item_provider(it))
        except Exception: pools.add("claude")
    if not pools: return False
    for p in pools:
        if p in ("claude", "haiku"):
            if multi_pool():
                if not claude_pools() or not all(pause_until("claude", pool) > now for pool in claude_pools()): return False
            elif pause_until("claude") <= now: return False
        elif pause_until(p) <= now: return False
    return True
def check_stall(items, ready_free, held_by_host, global_reason_text, workers=None, pending=None, running=None,
                brake=False, brake_why="", unknown=None, lanes=None):
    """Start watchdog v2 (P0.3). Two independent clocks:
    1. No-start stall: pending non-empty AND nothing started for stall_alert_minutes (20 idle / 30 busy), any cause.
    2. ZERO-LANES-ACTIVE: 0 workers and pending > 0 for zero_lanes_alert_minutes (default 10), except an intentional pool reset pause.
    Writes state/stall-alert, logs, and emit_alert (P0.4)."""
    workers = workers or {}; pending = pending if pending is not None else [it for it in items if status(it["id"]) is None]
    running = running or {}; unknown = unknown or {}; now = time.time()
    idle_s = now - last_start_ts(); n_workers = len(workers); msgs = []
    cause = classify_stall_cause(pending, workers, running, global_reason_text, brake, brake_why, unknown, lanes, held_by_host, ready_free)
    if pending and idle_s > stall_limit_seconds(n_workers):
        extra = f"; {len(ready_free)} runnable" if ready_free else ""
        if held_by_host: extra += f"; {len(held_by_host)} held by the host guard"
        msgs.append(f"STALL: nothing has started for {int(idle_s // 60)} min while {len(pending)} item(s) wait (cause: {cause}{extra})")
    # ZERO-LANES-ACTIVE clock
    zero_mins = SETTINGS.get("zero_lanes_alert_minutes", 10)
    try: zero_s = max(0.0, float(zero_mins) * 60)
    except (TypeError, ValueError): zero_s = 600
    intentional = all_needed_pools_paused(pending, now)
    if n_workers == 0 and pending and not intentional:
        try: since = float(open(ZERO_LANES_FILE).read().strip())
        except Exception:
            since = now
            try: os.makedirs(STATE, exist_ok=True); open(ZERO_LANES_FILE, "w").write(f"{since}\n")
            except Exception: pass
        if now - since > zero_s:
            zmsg = (f"P0 ZERO-LANES-ACTIVE: 0 active workers and {len(pending)} pending item(s) for {int((now - since) // 60)} min "
                    f"(cause: {cause})")
            msgs.append(zmsg)
            emit_alert("zero-lanes-active", zmsg, severity="P0", now=now)
    else:
        try:
            if os.path.exists(ZERO_LANES_FILE): os.remove(ZERO_LANES_FILE)
        except Exception: pass
        clear_alert_key("zero-lanes-active")
    msg = " | ".join(msgs)
    STALL_STATE["alert"] = msg
    try:
        if msg: open(P("state", "stall-alert"), "w").write(msg + "\n")
        elif os.path.exists(P("state", "stall-alert")): os.remove(P("state", "stall-alert")); clear_alert_key("stall")
    except Exception: pass
    if msg:
        if time.time() - STALL_STATE["logged"] > 900: STALL_STATE["logged"] = time.time(); log(msg)
        emit_alert("stall", msg, severity="P0" if "ZERO-LANES" in msg else "P1", now=now)

# ---------- supply-low alert (queue-54, T3 16 Dec 2026 13:40 under Charlie's delegation) ----------
# Why: twice on 16 Dec the lanes idled because every remaining row was blocked (held PRs, owner decisions, closed dependencies)
# and nobody noticed for hours. After each scheduling pass the loop calls supply_low_tick. It reads only what that pass decided
# (each queued row's wait reason in state/<id>/waiting, the host guard's list, the lanes in use) and compares, per pool, the rows
# that would start if a lane were free with the lanes that are free now or soon. It never starts, skips or reorders a row, makes
# no gh call, and writes only SUPPLY-LOW (queue home) and state/supply-low.json, which no scheduling decision reads.
SUPPLY_LOW_FILE = P("SUPPLY-LOW")
SUPPLY_STATE = "supply-low.json"   # under state/; per pool: the low clock, the alert flag and the last count
SUPPLY_DEFAULTS = {"enabled": True, "minutes": 5}
SUPPLY_POOLS = ("claude", "opencode", "haiku", "codex")   # the loop's pool_used keys (queue-65: + codex)
SUPPLY_TOP = 5   # blocking reasons named in the line
SUPPLY_COUNTS = ("queued", "runnable", "cap", "used", "soon", "lanes")
LANE_WAIT = "ready: waiting for a free"   # the loop's reason for a row that passed every check but found no free lane (bqlib/status.py)
_REVIEW_STATUS = re.compile(r"(?:reviewing|re-review-(\d+))(?: \(.*\))?")   # run_item: round 0, round N; " (<key>)" for reviewer 2+
def supply_cfg():
    """settings supply_low = {"enabled", "minutes"} over SUPPLY_DEFAULTS. Only a JSON false turns the alert off, and minutes that
    are not a finite number >= 0 read as 5: a bad value fails towards alerting, never towards silence."""
    c = dict(SUPPLY_DEFAULTS); s = SETTINGS.get("supply_low")
    if isinstance(s, dict): c.update(s)
    m = c.get("minutes")
    ok = isinstance(m, (int, float)) and not isinstance(m, bool) and math.isfinite(m) and m >= 0
    return {"enabled": c.get("enabled") is not False, "minutes": float(m) if ok else float(SUPPLY_DEFAULTS["minutes"])}
def supply_last_stage(id, it):
    """True when a running item frees its lane at the end of the stage it is in: it has ended (the loop drops its worker at the
    next pass), a research item is researching, or a code item is in review round max_fix_rounds, after which run_item ends it
    whatever the verdict (no fix round can follow). Any other or unknown status counts as busy."""
    st = status(id) or ""
    if st in TERMINAL: return True
    if kind_of(it) == "research": return st == "researching"
    m = _REVIEW_STATUS.fullmatch(st)
    return bool(m) and int(m.group(1) or 0) >= int(SETTINGS["max_fix_rounds"])
def supply_reason_key(why):
    """A wait reason as the SUPPLY-LOW ranking groups it: on one line and without a trailing "(...)" detail, so the rows that one
    PR, dependency or rule holds count together ("areas overlap open PR #12 (a.ts)" and "... #12 (b.ts)" are one reason)."""
    t = " ".join(str(why or "").split())
    return re.sub(r"\s*\([^()]*\)$", "", t) or t or "no wait reason recorded"
def _supply_num(v): return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
def _supply_pool(o):
    """One pool's record from state/supply-low.json, every field checked: a field of the wrong type reads as absent, and the
    counts are kept only when all of them are whole numbers >= 0."""
    if not isinstance(o, dict): return {}
    out = {} if _supply_num(o.get("since")) is None else {"since": o["since"]}
    out.update({k: True for k in ("alerted", "active") if o.get(k) is True})
    if all(type(o.get(k)) is int and o[k] >= 0 for k in SUPPLY_COUNTS):
        out.update({k: o[k] for k in SUPPLY_COUNTS})
        r = o.get("reasons")
        out["reasons"] = {str(k): v for k, v in r.items() if type(v) is int and v > 0} if isinstance(r, dict) else {}
    return out
def _supply_t(t):
    return "?" if _supply_num(t) is None else datetime.datetime.fromtimestamp(t).astimezone().strftime("%Y-%m-%d %H:%M %Z")
def supply_line(pools, now):
    """The SUPPLY-LOW line for the alerted pools of `pools` (supply_low_tick's records), or None when none of them has a count:
    the time; per pool its runnable rows against its free-or-soon lanes and since when it is low; then the SUPPLY_TOP blocking
    reasons of those pools that hold the most queued rows (most rows first, then by text), each with its row count."""
    segs, why = [], {}
    for p in SUPPLY_POOLS:
        s = pools.get(p) or {}
        if not s.get("alerted") or "lanes" not in s: continue
        segs.append(f"{p} {s['runnable']} runnable of {s['queued']} queued < {s['lanes']} free-or-soon lane{'' if s['lanes'] == 1 else 's'} "
                    f"(cap {s['cap']}, {s['used']} in use, {s['soon']} of them in their last stage), low since {_supply_t(s.get('since'))}"
                    + (f" [not counted now: {s['held']}]" if s.get("held") else ""))
        for k, n in (s.get("reasons") or {}).items(): why[k] = why.get(k, 0) + n
    if not segs: return None
    top = sorted(why.items(), key=lambda kv: (-kv[1], kv[0]))[:SUPPLY_TOP]
    tail = " | ".join(f"{k if len(k) <= 160 else k[:157] + '...'} ({n} row{'' if n == 1 else 's'})" for k, n in top)
    return scrub(f"SUPPLY-LOW {_supply_t(now)}: " + "; ".join(segs) + ". Top blocking reasons: "
                 + (tail or "none, no queued row of these pools is blocked: too few rows are queued"))
def _supply_write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write(text)
    os.replace(tmp, path)   # readers (STATUS.md, `bqueue status`) never see half a line
def supply_low_tick(pending, workers, running, reason=None, held_by_host=(), load_held=None, now=None):
    """queue-54: the supply check after one scheduling pass (bqlib/status.py _loop_once); returns the SUPPLY-LOW line or None.
    Per pool: runnable = queued rows that would start if a lane were free (their wait reason is LANE_WAIT, or they are otherwise
    ready and only throttled by the host guard: held_by_host); lanes = free-or-soon lanes = cap - (in use - in their last stage,
    supply_last_stage), never below 0. A pool is low while runnable < lanes. Once it has been low for supply_low.minutes (5) on
    end it is alerted: SUPPLY-LOW gets one line (supply_line) and one P1 line is logged; the file goes when no pool is alerted.
    Fail closed: a pass that cannot count a pool (global hold `reason`: STOP or a wait-for-process gate; the pool's usage-limit
    pause; the legacy load guard, `load_held`) changes nothing for it, so an unknown state never starts, ends or clears a low
    spell. A gh error holds its rows ("open-PR list ... unknown", the brake), so they count as blocked: it can raise the alert,
    never clear it. A pool the queue does not feed (no queued row, nothing running, no low spell) is skipped, so an unused pool
    never alerts. A pool that has just emptied is still counted, so a queue that runs dry does alert."""
    now = time.time() if now is None else now; c = supply_cfg(); spath = P("state", SUPPLY_STATE)
    if not c["enabled"]:   # rollback switch: nothing is counted, and the two files of the alert go
        had = os.path.exists(SUPPLY_LOW_FILE)
        for f in (SUPPLY_LOW_FILE, spath):
            if os.path.exists(f): os.remove(f)
        if had: log(f"supply-low: settings supply_low.enabled is false: {relhome(SUPPLY_LOW_FILE)} removed (queue-54)")
        return None
    old = None
    try:
        with open(spath, encoding="utf-8") as f: raw = json.load(f)
        if isinstance(raw, dict) and isinstance(raw.get("pools"), dict): old = {p: _supply_pool(raw["pools"].get(p)) for p in SUPPLY_POOLS}
    except Exception: pass   # missing or unreadable: as below
    lost = old is None and os.path.exists(SUPPLY_LOW_FILE)
    # the alert is up but its record is gone: every pool counts as alerted, so a pool that is still low keeps it (no second P1
    # line), a pool that is not low ends it, and a pool that cannot be counted leaves the line as it is
    old = {p: ({"alerted": True} if lost else {}) for p in SUPPLY_POOLS} if old is None else old
    queued = [it for it in pending if status(it["id"]) is None]   # rows the pass started are claimed by now
    host = set(held_by_host or ()); new = {}
    for p in SUPPLY_POOLS:
        o = old[p]
        # queue-60: while several Claude pools run, only the open ones (usable, not paused) can start a Claude or Haiku row
        opened = [v for v in pool_view(running, now).values() if v["usable"] and not v["paused"]] if p in ("claude", "haiku") and multi_pool() else None
        held = (f"global hold: {reason}" if reason else f"{p} usage-limit pause" if (not opened if opened is not None else pause_until(p) > now)
                else "legacy load guard" if (load_held or {}).get(p) else None)
        if held: new[p] = dict(o, held=held); continue   # nothing evaluated: clock, alert and last count stay
        mine = [it for it in queued if item_provider(it) == p]
        busy = [i for i in workers if i in running and item_provider(running[i]) == p]
        if opened is not None and p == "claude": busy = [i for i in busy if item_pool(i)["name"] in {v["pool"]["name"] for v in opened}]
        if not (mine or busy or o.get("since") is not None or o.get("active")): new[p] = {}; continue   # not fed: nothing to run dry
        runnable, reasons = 0, {}
        for it in mine:
            w = sget(it["id"], "waiting") or ""
            if it["id"] in host or w.startswith(LANE_WAIT): runnable += 1
            else: k = supply_reason_key(w); reasons[k] = reasons.get(k, 0) + 1
        cap = max(0, int(SETTINGS.get(f"{p}_slots", SETTINGS["claude_slots"])))   # the loop's own cap
        if opened is not None and p == "claude": cap = min(cap, sum(v["lanes"] for v in opened))   # queue-60: lanes a row can take now
        soon = sum(1 for i in busy if supply_last_stage(i, running[i]))
        lanes = max(0, cap - (len(busy) - soon))
        if p == "claude" and cloud_cfg()["enabled"]:
            # Cloud overflow can take host-held or locally-full work without adding Netcup CPU; count that spare quota
            # so a host_guard hold does not look like SUPPLY-LOW while cloud slots remain.
            _loc, cld = cloud_lane_counts(running)
            spare = max(0, cloud_cfg()["max_slots"] - cld)   # cloud slots are independent of local pool_lanes
            if host or (len(busy) - cld) >= cap: lanes = max(lanes, spare)
        since = min(o["since"], now) if o.get("since") is not None else now
        low = runnable < lanes
        new[p] = {"since": since if low else None, "alerted": bool(low and (o.get("alerted") or now - since >= c["minutes"] * 60)),
                  "active": bool(mine or busy), "queued": len(mine), "runnable": runnable, "cap": cap, "used": len(busy),
                  "soon": soon, "lanes": lanes, "reasons": reasons}
    alerted = [p for p in SUPPLY_POOLS if new[p].get("alerted")]
    newly = [p for p in alerted if not old[p].get("alerted")]
    back = [p for p in SUPPLY_POOLS if old[p].get("alerted") and not new[p].get("alerted") and "lanes" in new[p]]
    line = supply_line(new, now)
    # the file first, then the record, then the log: a write that fails leaves the record as it was, so the next pass does the
    # same again and the P1 line of an alert is never lost (nor logged twice)
    if line:
        try:
            with open(SUPPLY_LOW_FILE, encoding="utf-8") as f: cur = f.read()
        except OSError: cur = None
        if cur != line + "\n": _supply_write(SUPPLY_LOW_FILE, line + "\n")
    elif not alerted and os.path.exists(SUPPLY_LOW_FILE): os.remove(SUPPLY_LOW_FILE)
    os.makedirs(STATE, exist_ok=True)
    _supply_write(spath, json.dumps({"updated": now, "pools": new}, indent=1, sort_keys=True) + "\n")
    if lost: log("supply-low: state/supply-low.json missing or unreadable while SUPPLY-LOW exists: a pool still low keeps the alert "
                 "(no new P1 line), a pool that is not low clears it (queue-54)")
    if newly and line: log(f"P1: {line}")
    again = "; ".join(f"{p} has {new[p]['runnable']} runnable for {new[p]['lanes']} free-or-soon lane(s) again" for p in back)
    if not alerted and any(o.get("alerted") for o in old.values()):
        log(f"supply-low: cleared: {again or 'no pool is low'}; {relhome(SUPPLY_LOW_FILE)} removed (queue-54)")
    elif again: log(f"supply-low: {again}; SUPPLY-LOW still lists {', '.join(alerted)}")
    refill_tick(new["claude"], now)   # queue-61 (owner 17 Dec Q2 A): rows from T3-approved plan files while the Claude pool is alerted
    return line

def requeue_interrupted(items):
    """Items left mid-run by a dead runner resume from their worktree: only the status goes; the round state in state/<id>/
    (review-round, fix-rounds, review-verdicts.json, fix-pending.json) stays, so _run_item continues at the recorded round."""
    for it in items:
        st = status(it["id"])
        if st and st not in TERMINAL:
            rnd = sget(it["id"], "review-round"); fx = sget(it["id"], "fix-rounds")
            log(f"{it['id']}: was '{st}' when the runner stopped; will resume" + (f" (review round {rnd}, {fx or 0} fix round(s) used)" if rnd or fx else ""))
            os.remove(P("state", it["id"], "status"))
_last_prune = 0
WT_ENDED = ("done", "done-blocked", "no-changes", "failed")
def worktree_kept(id):
    """queue-09: settings worktree_keep = item-id globs (fnmatch) whose worktrees are never pruned; ["*"] turns pruning off."""
    g = SETTINGS.get("worktree_keep") or []
    return any(fnmatch.fnmatch(id, x) for x in ([g] if isinstance(g, str) else g))
def owning_clone(wt):
    """cw-prune-temp-worktrees: the agent clone a worktree in the agent root was made from, read from the worktree itself, or None. The row's
    repo can differ: three rows moved to BLOOM after their worktrees were made in the bark-recon clone, and `git worktree remove` in the
    wrong clone failed every hour with "is not a working tree"."""
    r = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir"); d = (r.stdout or "").strip()
    c = os.path.dirname(d)
    return c if r.returncode == 0 and os.path.basename(d) == ".git" and os.path.dirname(c) == AGENT_ROOT + "/repos" and os.path.isdir(c) else None
def agent_units_running():
    """Names (without .service) of the loaded bqa-/bqs-/bqv- units, or None when systemd does not answer."""
    try: r = subprocess.run(["systemctl", "list-units", "--all", "--plain", "--no-legend", "--no-pager", "bqa-*", "bqs-*", "bqv-*"], capture_output=True, text=True, timeout=10)
    except Exception: return None
    return {ln.split()[0].removesuffix(".service") for ln in r.stdout.splitlines() if ln.split()} if r.returncode == 0 else None
def process_cwds():
    """The working directory of every process, or None when they cannot be read (another user's processes need root)."""
    try: r = subprocess.run(["sudo", "-n", "find", "/proc", "-maxdepth", "2", "-name", "cwd", "-printf", "%l\n"], capture_output=True, text=True, timeout=20)
    except Exception: return None
    return {ln.removesuffix(" (deleted)") for ln in r.stdout.splitlines() if ln.startswith("/")} or None   # rc 1: a process ended meanwhile
def drop_agent_dir(path):
    """Remove one folder directly under <AGENT_ROOT>/tmp as bark-agent (it owns them). True when it is gone."""
    subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", path], cwd="/", capture_output=True)
    return not os.path.lexists(path)
PRUNE_LOOP_S = 60   # the hourly pass runs in the runner loop: after this many seconds the rest waits for the next hour
def prune_leftovers(items, remove, now, keep_s, budget_s=None):
    """cw-prune-temp-worktrees: what no row's prune reaches. Returns plan rows like prune_worktrees (temp folders as remove-temp / removed-temp).
    (1) <AGENT_ROOT>/tmp/verify-<id>, the private temp folder of an item's runner check: removed once the item ended. The results are
        published elsewhere and the check removes its own worktree; only temp files of the tests are left.
    (2) <AGENT_ROOT>/wt/t3rev-<pr>-<head8>, the detached checkout of a T3 review, and its temp folder: removed when the review's report
        exists, no review of it runs, the report is older than worktree_keep_days, no process works in it, the tree is clean and its commit
        is on a remote branch or PR ref. Any doubt keeps it."""
    plan = []; t0 = time.monotonic()
    def add(name, path, action, why): plan.append({"id": name, "wt": path, "action": action, "why": why})
    def names(sub, rx):
        d = f"{AGENT_ROOT}/{sub}"
        try: return [n for n in sorted(os.listdir(d)) if re.fullmatch(rx, n) and os.path.isdir(f"{d}/{n}") and not os.path.islink(f"{d}/{n}")]
        except OSError: return []
    checks = names("tmp", r"verify-[a-z0-9][a-z0-9-]*"); trees = names("wt", r"t3rev-[a-z0-9]+-[0-9a-f]{8}")
    known = {it["id"] for it in items}
    if not checks and not trees: return plan
    units = agent_units_running(); cwds = process_cwds()
    if units is None or cwds is None:
        why = "running units or processes unknown"
        for n in checks: add(n, f"{AGENT_ROOT}/tmp/{n}", "keep", why)
        for n in trees: add(n, f"{AGENT_ROOT}/wt/{n}", "keep", why)
        return plan
    def used(path): return any(c == path or c.startswith(path + "/") for c in cwds)
    def late(): return remove and budget_s is not None and time.monotonic() - t0 > budget_s
    for n in checks:
        id = n[len("verify-"):]; path = f"{AGENT_ROOT}/tmp/{n}"; st = status(id)
        # no state here: queued, or this is not the queue that made it (a scratch BQ_HOME sees the same agent root)
        if not st: add(n, path, "keep", "item is queued" if id in known else "no state of such an item"); continue
        if st not in TERMINAL: add(n, path, "keep", f"item is {st}"); continue
        try: age = now - os.path.getmtime(P("state", id, "status"))
        except OSError: continue
        if age < 600: add(n, path, "wait", "item ended minutes ago"); continue
        if worktree_kept(id): add(n, path, "keep", "settings worktree_keep"); continue
        if f"bqv-{n}" in units or used(path): add(n, path, "keep", "in use"); continue
        if late(): add(n, path, "wait", "time limit of this pass"); continue
        why = "temp folder of an ended item's check"
        if not remove: add(n, path, "remove-temp", why)
        elif drop_agent_dir(path): add(n, path, "removed-temp", why)
        else: add(n, path, "failed", "rm failed")
    for n in trees:
        path = f"{AGENT_ROOT}/wt/{n}"; tmp = f"{AGENT_ROOT}/tmp/{n}"
        reps = glob.glob(P("reports", "*", n + ".md"))
        if glob.glob(P("reports", "*", n + ".md.tmp")): add(n, path, "keep", "its review is running"); continue
        if not reps: add(n, path, "keep", "no review report"); continue
        try: age = now - max(os.path.getmtime(r) for r in reps)
        except OSError: continue
        if age < keep_s: add(n, path, "wait", f"reviewed {age / 86400:.1f} of {keep_s / 86400:g} days ago"); continue
        if worktree_kept(n): add(n, path, "keep", "settings worktree_keep"); continue
        if f"bqa-{n}" in units or used(path) or used(tmp): add(n, path, "keep", "in use"); continue
        if late(): add(n, path, "wait", "time limit of this pass"); continue
        clone = owning_clone(path); head = git(path, "rev-parse", "HEAD"); sha = (head.stdout or "").strip()
        if not clone or head.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha): add(n, path, "keep", "git does not know it"); continue
        st = git(path, "status", "--porcelain")
        if st.returncode != 0 or st.stdout.strip(): add(n, path, "keep", "uncommitted or untracked files" if st.returncode == 0 else "git status failed"); continue
        on = git(clone, "for-each-ref", "--count=1", "--contains", sha, "refs/remotes")
        if on.returncode != 0 or not on.stdout.strip(): add(n, path, "keep", "its commit is on no remote ref"); continue
        why = f"clean, reviewed more than {keep_s / 86400:g} days ago"
        if not remove: add(n, path, "remove", why); continue
        r = git(clone, "worktree", "remove", "--force", path)   # --force only drops ignored files: the tree is clean
        if r.returncode != 0: add(n, path, "failed", r.stderr.strip()[:150]); continue
        if os.path.isdir(tmp) and not os.path.islink(tmp): drop_agent_dir(tmp)
        add(n, path, "removed", why)
    done = [p for p in plan if p["action"] in ("removed", "removed-temp")]; bad = [p for p in plan if p["action"] == "failed"]
    if done: log(f"worktree prune: removed {sum(p['action'] == 'removed' for p in done)} review checkout(s) and {sum(p['action'] == 'removed-temp' for p in done)} check temp folder(s)")
    if bad: log(f"worktree prune: {len(bad)} leftover(s) could not be removed, first {bad[0]['id']}: {bad[0]['why']}")
    return plan
def prune_worktrees(items, apply=True, force=False, now=None):
    """Owner pick B2 (9 Dec 2026): remove a runner-made worktree (/home/bark/code/wt/bq-<id>) 7 days (settings worktree_keep_days)
    after its PR merged or closed, or after a research item ended. Work is never lost: the PR's commits stay on GitHub
    (refs/pull/N/head), the local branch is kept, and a worktree with uncommitted or untracked (not ignored) files is skipped.
    Runs at most once an hour from the loop (force=True for `bqueue worktrees`).
    queue-09 (owner Q2 8 Dec 2026, research-12 F12): items in settings worktree_keep are never touched; a worktree whose
    `git status` fails counts as dirty (kept); returns the plan as [{id, wt, action, why}] with action remove / removed /
    keep / wait / failed. apply=False (or BQ_DRY=1) removes nothing and writes no state but the pr-closed-at cache (the dry run of `bqueue worktrees`);
    BQ_DRY=1 also asks GitHub nothing, so an item without a recorded pr-closed-at waits."""
    global _last_prune
    if not force:
        if DRY or time.time() - _last_prune < 3600: return []
        _last_prune = time.time()
    now = time.time() if now is None else now
    remove = apply and not DRY
    days = SETTINGS.get("worktree_keep_days", 7); keep = days * 86400
    live = {it["adopt"].split("|", 1)[0] for it in items if it["adopt"] not in ("-", "") and status(it["id"]) not in WT_ENDED}
    plan = []
    for it in items:
        id = it["id"]; wt = sget(id, "wt-started") or ""
        if not (wt.startswith("/home/bark/code/wt/bq-") or wt.startswith(AGENT_ROOT + "/wt/bq-")) or not os.path.isdir(wt): continue
        add = lambda action, why: plan.append({"id": id, "wt": wt, "action": action, "why": why})
        if status(id) not in WT_ENDED: add("keep", f"item is {status(id) or 'queued'}"); continue
        if wt in live: add("keep", "a queued item adopts this worktree"); continue
        if it["repo"] not in REPOS: add("keep", f"repo {it['repo']} not in repos.json"); continue
        if any(sget(o["id"], "wt-started") == wt and status(o["id"]) not in WT_ENDED for o in items if o["id"] != id):
            add("keep", "another unfinished item works in it"); continue
        if worktree_kept(id): add("keep", "settings worktree_keep"); continue
        if kind_of(it) == "research" or not sget(id, "pr"):
            ended = os.path.getmtime(os.path.join(sdir(id), "end")) if os.path.exists(os.path.join(sdir(id), "end")) else None
            if not ended: add("wait", "no end time recorded"); continue
        else:
            closed = sget(id, "pr-closed-at")
            if not closed:
                url = sget(id, "pr")
                listed = pr_listed_open(url) if url else None
                if listed is True: add("wait", "PR is open"); continue
                if listed is False:
                    # P0.5: bulk open-PR list says this terminal PR is not open; skip gh pr view. First observation time
                    # starts the keep-days clock when GitHub's closedAt was never cached.
                    closed = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    sset(id, "pr-closed-at", closed)
                else:
                    if DRY: add("wait", "PR state not read in a dry run (no pr-closed-at recorded)"); continue
                    r = sh(["gh", "pr", "view", url, "--json", "state,closedAt"], timeout=60)
                    try: info = json.loads(r.stdout)
                    except Exception: add("wait", "PR state unknown (gh failed)"); continue
                    if info.get("state") not in ("MERGED", "CLOSED") or not info.get("closedAt"): add("wait", f"PR is {str(info.get('state') or '?').lower()}"); continue
                    closed = info["closedAt"]; sset(id, "pr-closed-at", closed)   # a cache of a final GitHub fact, also in a dry run
            ended = datetime.datetime.fromisoformat(closed.replace("Z", "+00:00")).timestamp()
        if now - ended < keep: add("wait", f"ended {(now - ended) / 86400:.1f} of {days} days ago"); continue
        st = git(wt, "status", "--porcelain")
        if st.returncode != 0 or st.stdout.strip():
            why = "uncommitted or untracked files" if st.returncode == 0 else "git status failed"
            add("keep", why)
            if remove and not sget(id, "wt-prune-skipped"): sset(id, "wt-prune-skipped", now_s()); log(f"{id}: worktree {wt} kept: {why}")
            continue
        if not remove: add("remove", f"clean, ended more than {days} days ago"); continue
        r = git((owning_clone(wt) or agent_repo_path(it["repo"])) if in_agent_root(wt) else REPOS[it["repo"]]["path"], "worktree", "remove", "--force", wt)   # --force only drops ignored files (node_modules, dist): the tree is clean
        if r.returncode == 0:
            sset(id, "wt-removed", now_s()); log(f"{id}: worktree {wt} removed ({days} days after the item ended; owner B2)"); add("removed", f"ended more than {days} days ago")
        else:
            why = r.stderr.strip()[:150]; add("failed", why)
            if sget(id, "wt-prune-failed") != why: sset(id, "wt-prune-failed", why); log(f"{id}: worktree remove failed: {why} (logged once; `bqueue worktrees` keeps showing it)")
    return plan + prune_leftovers(items, remove, now, keep, None if force else PRUNE_LOOP_S)
