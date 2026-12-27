import json as _json
"""bqlib/status.py: STATUS.md, status notes, the cost and CI-load reports, and the run loop (each pass ends by rendering STATUS.md).

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, sys, time, threading, datetime, glob
from bqlib.common import DRY, DRAINFILE, LOGS, P, PROMPTS, QUEUE_TSV, REVIEWS, STATE, STOPFILE, TERMINAL, TERMINAL_OK, now_s
from bqlib.settings import (REPOS, SETTINGS, claude_pools, cloud_cfg, log, multi_pool, pace_boost_until, pace_cfg, pace_state, pool_scope, pools_fault, relhome,
    reload_settings)
from bqlib.state import acquire_runner_lock, pause_until, release_runner_lock, sget, sset, state_reads_are_cached, state_reads_cached, status
from bqlib.tsv import kind_of, parse_tsv, sync_md
from bqlib.github import sh as _sh
from bqlib.github import (CI_FULL_JOBS, CI_TIER_FULL_JOBS, _gh_budget, ci_job_really_ran, ci_run_two_tier, gh_budget_reset, gh_note, listed_pr, fetch_open_pr_list, repo_of_pr_url, main_red, main_red_runs, main_red_tick,
    _merged, merge_signal_for, open_prs, owner_ok, pr_info, pr_listed_open, prefetch_open_pr_lists)
from bqlib.overlap import _pr_state, blocker_first, blocker_label, fan_ctx, fan_in, fan_in_alert, merge_first, pr_ref_of
from bqlib.models import (codex_login_needed, fable_pace_mode, fable_rank, item_provider, item_runner, label_owners, label_unchanged, _label_seen, opencode_usage_note, resolve_model,
    setstatus, sync_merge_label)
from bqlib.mainred import diag_status_note, main_red_autodiagnose_tick
from bqlib.agents import COST_COLS, adopt_own_pr, kill_leftover_agents, run_item, sweep_tmp, tb_status_line, trunk_baseline_tick
from bqlib.scheduler import (STALL_STATE, SUPPLY_LOW_FILE, _HOST, _pace, brake_counts, check_stall, clear_alert_key, cloud_lane_counts, cloud_overflow_ready,
    drain_deadline_passed, drain_requested,
    emit_alert, fan_in_track, global_reason, host_cfg, host_hold_reason, owner_decision_count,
    host_note_start, host_sample, host_update, item_reason, last_start_ts, load_per_cpu, note_cloud_or_local, note_start, pace_tick, claude_lanes_held, plan_status_tick,
    pool_lanes_held, pool_pick, pool_view, prune_worktrees, read_drain_meta, requeue_interrupted, start_first_rank, supply_low_tick, unknown_repo_reasons, write_heartbeat)
from bqlib.claude_cloud import cloud_item, cloud_status_counts
from bqlib.auto_merge import am_rebind_tick, am_status_line, am_tick
from bqlib.models import fable_priority_any   # queue-60

def pace_status_note():
    """' (paced 3-10[, last-day xhigh boost])' for the STATUS.md slots line, '' while pacing is off."""
    c = pace_cfg()
    if not c["enabled"]: return ""
    if multi_pool():   # queue-60: bounds per pool; the Claude slots are their capped sum
        rng = f"{c['min_slots']}-{c['max_slots']}"; return f" (paced {rng} per Claude pool, at most {c['max_slots']} in total)"
    return f" (paced {c['min_slots']}-{c['max_slots']}" + (", last-day xhigh boost" if pace_boost_until() else "") + ")"
def fable_warning_line():
    """queue-38 (rf7-006): the STATUS.md warning while the pacer cannot read the /usage Fable line (state fable_unread_since)."""
    if not pace_cfg()["enabled"]: return None
    st = pace_state(); since = st.get("fable_unread_since") or _pace.get("unreadable_since")   # no Fable line / no /usage at all
    if not since: return None
    try: at = datetime.datetime.fromtimestamp(float(since)).astimezone().strftime("%a %d %b %H:%M %Z")
    except Exception: at = str(since)
    return (f"- **WARNING: Fable pacing blind** - the /usage Fable line cannot be read since {at}; Fable mode stays "
            f"`{fable_pace_mode()}` until it is readable again or the stored Fable reset passes. Check `bqueue pace --dry`.")
def pool_pauses_line(now=None):
    """The STATUS.md line of the pauses in force, or none.
    queue-60: with several Claude pools it names the paused ones.
    Their times are on the Claude pools line below.
    With one pool the line reads as before."""
    now = now or time.time(); at = lambda t: datetime.datetime.fromtimestamp(t).astimezone().strftime("%a %d %b %H:%M %Z")
    parts = [f"{p} until " + at(pause_until(p)) for p in ("claude", "opencode", "codex") if pause_until(p) > now]
    if multi_pool():
        names = [p["name"] for p in claude_pools() if pause_until("claude", p) > now]
        parts = ([f"claude {','.join(names)} (see below)"] if names else []) + [x for x in parts if not x.startswith("claude ")]
    # queue-65: a codex pause for a lost login names it, and what T3 does
    parts = [x + (f" (codex login needed: {codex_login_needed()}; T3: docs/howto.d/queue-65-codex-astra-runner.md)"
                  if x.startswith("codex ") and codex_login_needed() else "") for x in parts]
    return "- Pool pauses: " + ("; ".join(parts) if parts else "none")
def claude_pools_lines(items=(), workers=(), now=None):
    """queue-60: the STATUS.md lines of the Claude pools.
    With several pools, one line gives each pool's lanes and pause.
    It also gives week and 5-hour use from the last reading.
    It names any Fable pause or boost too.
    And it says why new items do not go there.
    With one pool there is no such line, as before.
    A settings claude_pools that is not valid adds a warning."""
    now = now or time.time(); out = []
    at = lambda t: datetime.datetime.fromtimestamp(t).astimezone().strftime("%a %d %b %H:%M %Z")
    bad = pools_fault()
    if bad: out.append("- **WARNING: settings claude_pools ignored** " f"({bad}); " "only the first Claude pool runs (queue-60)")
    if not multi_pool(): return out
    view = pool_view({it["id"]: it for it in items if it["id"] in workers}, now); parts = []
    for name, v in view.items():
        s = [x for x in pace_state(v["pool"]).get("samples") or [] if isinstance(x, list) and len(x) >= 3]
        use = f"week {s[-1][1]}% (5-hour {s[-1][2] if s[-1][2] is not None else '?'}%)" if s else "week ?% (no /usage reading yet)"
        bits = [f"{v['used']} of {v['lanes']} lanes in use", use, f"paused until {at(v['paused'])}" if v["paused"] else "no pause"]
        if pause_until("fable", v["pool"]) > now: bits.append(f"Fable out until {at(pause_until('fable', v['pool']))}")
        if pace_boost_until(now, v["pool"]): bits.append("last-day xhigh boost")
        if not v["usable"]: bits.append(f"no new items ({v['why']})")
        parts.append(f"{name}: " + ", ".join(bits))
    return out + ["- Claude pools: " + "; ".join(parts)]
def main_red_status_line():
    if not main_red(): return None
    runs = main_red_runs()
    first = f" First failing: {runs[0][0]} at {runs[0][1]} ({runs[0][2]}) {runs[0][3]}." if runs else ""
    rep = (glob.glob(P("reports", "*", f"main-red-{runs[0][1]}.md")) if runs else []) or [""]
    try: diag = " " + diag_status_note()   # queue-64: the diagnosis row, done or due
    except Exception as e: diag = f" Autodiagnosis state unavailable ({type(e).__name__}) (queue-64)."
    return (f"**P0: main red** - every push to main must be fully green; fix forward. No ready-to-merge, no full CI request.{first}"
            + (f" Report: {relhome(rep[0])}" if rep[0] else "") + diag)

def registers_stale_status_line():
    """queue-51: REGISTERS-STALE (hooks/main-watch.sh) - main's only red is stale aggregate registers; T3 opens the refresh PR."""
    try: text = open(P("REGISTERS-STALE"), encoding="utf-8", errors="replace").read()
    except OSError: return None
    since = next((l[6:] for l in text.splitlines() if l.startswith("since=")), "")
    try: at = datetime.datetime.fromtimestamp(float(since)).astimezone().strftime("%a %d %b %H:%M %Z")
    except Exception: at = "?"
    return (f"**Registers stale on main** since {at} (queue-51): only the index and counts gates fail, verified by "
            "hooks/registers-stale.sh. T3: open the refresh PR with ~/bin/t3-registers-refresh.sh; after 6 h it is MAIN-RED.")
def supply_low_line():
    """queue-54: the SUPPLY-LOW line (the runner's supply_low_tick writes it in the queue home), or None when the file is absent.
    Read fresh on every call, so `bqueue status` is current between runner passes; whatever the file holds comes back as one line."""
    try:
        with open(SUPPLY_LOW_FILE, encoding="utf-8", errors="replace") as f: text = f.read()
    except OSError: return None
    return " ".join(text.split()) or "SUPPLY-LOW (the file is there but empty)"

# ---------- bqueue ci-load (queue-30 task 6): from gh run list / gh run view / gh pr list only (no gh api) ----------
def _ts(s):
    try: return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception: return None
def ci_load_report(runs, prs, jobs, now, hours, trunk="main", wf="CI"):
    """Markdown: runs per hour, queued and in-progress counts, duplicate runs (same head and workflow, more than one run that took
    a runner), superseded-head runs, the average queue wait (first job start - run creation), full-ci runs per merged PR.
    runs: gh run list JSON; prs: gh pr list JSON; jobs: {run id: gh run view jobs list}; now: aware datetime."""
    since = now - datetime.timedelta(hours=hours)
    win = [r for r in runs if (_ts(r.get("createdAt")) or now) >= since]
    def jobs_of(r): return jobs.get(str(r.get("databaseId")))
    def label_only(r):
        j = jobs_of(r); return bool(j) and r.get("status") == "completed" and all(x.get("conclusion") == "skipped" for x in j)
    def is_full(r):
        j = jobs_of(r)
        if r.get("workflowName") != wf or not j: return False
        ran = [x for x in j if ci_job_really_ran(x)]   # fix1: a light run's idle legs report success with every step skipped
        if ci_run_two_tier(j):   # queue-45 (t296): a two-tier full run: the 7 of CI_TIER_FULL_JOBS really ran (unit may skip its steps)
            names = {x.get("name") for x in ran}
            return all(n in names for n in CI_TIER_FULL_JOBS) or any(str(n or "").endswith("(24)") for n in names)
        return len(ran) >= len(CI_FULL_JOBS) or any(str(x.get("name", "")).endswith("(24)") for x in ran)
    L = [f"# CI load: last {hours} h (until {now.astimezone().strftime('%Y-%m-%d %H:%M %Z')})", "",
         f"- Runs: {len(win)} ({sum(1 for r in win if r.get('workflowName') == wf)} {wf}); label-only runs (every job skipped): {sum(1 for r in win if label_only(r))}"]
    q = [r for r in runs if r.get("status") in ("queued", "waiting", "pending", "requested")]
    ip = [r for r in runs if r.get("status") == "in_progress"]
    oldest = min((_ts(r.get("createdAt")) for r in q if _ts(r.get("createdAt"))), default=None)
    L.append(f"- Now: {len(q)} queued ({sum(1 for r in q if r.get('workflowName') == wf)} {wf}), {len(ip)} in progress"
             + (f"; oldest queued {int((now - oldest).total_seconds() // 60)} min" if oldest else ""))
    waits = []
    for r in win:
        j = jobs_of(r) or []; c = _ts(r.get("createdAt"))
        st = [t for t in (_ts(x.get("startedAt")) for x in j if x.get("conclusion") != "skipped") if t and t.year > 2000]
        if c and st: waits.append(max(0.0, (min(st) - c).total_seconds()))
    L.append(f"- Average queue wait: {int(sum(waits) / len(waits) // 60)} min over {len(waits)} run(s) that started a job" if waits else "- Average queue wait: no started run with job times in the window")
    L += ["", "## Runs per hour", "", "| Hour | Runs | " + wf + " |", "|---|---|---|"]
    per = {}
    for r in win:
        t = _ts(r.get("createdAt"))
        if t: k = t.astimezone().strftime("%Y-%m-%d %H:00"); a = per.setdefault(k, [0, 0]); a[0] += 1; a[1] += r.get("workflowName") == wf
    L += [f"| {k} | {a[0]} | {a[1]} |" for k, a in sorted(per.items())] or ["| - | 0 | 0 |"]
    groups = {}
    for r in win:
        if not label_only(r): groups.setdefault((r.get("headSha"), r.get("workflowName")), []).append(r)
    dup = {k: v for k, v in groups.items() if len(v) > 1}
    L += ["", f"## Duplicate runs (same head and workflow, more than one run): {sum(len(v) - 1 for v in dup.values())} extra", ""]
    L += [f"- {w} on {str(s)[:8]}: " + ", ".join(f"{x.get('databaseId')} ({x.get('event')}, {x.get('status')}/{x.get('conclusion') or '-'})" for x in v) for (s, w), v in sorted(dup.items(), key=lambda kv: str(kv[0]))] or ["- none"]
    by_branch = {}
    for p in sorted(prs, key=lambda p: (p.get("state") == "OPEN", int(p.get("number") or 0))): by_branch[p.get("headRefName")] = p   # open PR wins, else the newest
    sup = [r for r in win if r.get("headBranch") != trunk and r.get("headBranch") in by_branch and by_branch[r["headBranch"]].get("headRefOid")
           and r.get("headSha") != by_branch[r["headBranch"]]["headRefOid"] and not label_only(r)]
    L += ["", f"## Superseded-head runs (not on their PR's current or final head): {len(sup)}"
          + (f", {sum(1 for r in sup if r.get('status') != 'completed')} still queued or running" if sup else ""), ""]
    L += [f"- {r.get('databaseId')} {r.get('workflowName')} #{by_branch[r['headBranch']].get('number')} {str(r.get('headSha'))[:8]} (head now {str(by_branch[r['headBranch']]['headRefOid'])[:8]}): {r.get('status')}/{r.get('conclusion') or '-'}" for r in sup] or ["- none"]
    merged = [p for p in prs if p.get("mergedAt") and (_ts(p.get("mergedAt")) or since) >= since]
    L += ["", f"## Full CI runs per merged PR (merged in the window): {len(merged)} PR(s)", ""]
    for p in sorted(merged, key=lambda p: int(p.get("number") or 0)):
        rs = [r for r in runs if r.get("headBranch") == p.get("headRefName") and r.get("workflowName") == wf]
        lab = "full-ci" in {l.get("name") for l in p.get("labels") or []}
        L.append(f"- #{p.get('number')}{' (full-ci)' if lab else ''}: {sum(1 for r in rs if is_full(r))} full of {len(rs)} {wf} run(s)"
                 + (f"; {sum(1 for r in rs if is_full(r) and r.get('headSha') == p.get('headRefOid'))} on the merged head" if rs else ""))
    if not merged: L.append("- none")
    return "\n".join(L) + "\n"

def open_pr_map():
    """T3 17/19 Dec: {url: info} of every open PR, one gh pr list per repo, or None for a repo whose list failed."""
    out = {}
    for name, r in REPOS.items():
        slug = (r or {}).get("slug")
        if not slug: continue
        res = _sh(["gh", "pr", "list", "--repo", slug, "--state", "open", "--limit", "300", "--json", "url,state,isDraft,labels,headRefOid"], timeout=60)
        if res.returncode != 0: out[slug] = None; continue
        try:
            for pr in _json.loads(res.stdout): out[pr["url"]] = pr
            out[slug] = True
        except Exception: out[slug] = None
    return out
def ready_items(items, prmap=None, prs_by_repo=None):
    if prmap is None and prs_by_repo is None: prmap = open_pr_map()
    out = []
    # cw-poll-state-cache: a listing pass reads cached state, so it records no PR as final for later passes.
    final = set(_final_prs) if state_reads_are_cached() else _final_prs
    for it in items:
        id = it["id"]; url = sget(id, "pr")
        if url and status(id) == "done" and kind_of(it) != "research" and url not in final:
            slug = "/".join(url.split("/")[3:5]) if url.startswith("https://github.com/") else ""
            listed = pr_listed_open(url)
            if listed is False:
                final.add(url); continue   # P0.5: not in the bulk open list: settled, no gh pr view
            if prmap is not None and prmap.get(slug) is True:
                info = prmap.get(url) or {"state": "NOT_OPEN"}
            elif listed is True and prs_by_repo is not None:
                p = next((x for ps in prs_by_repo.values() for x in (ps or []) if isinstance(x, dict) and x.get("url") == url), None)
                if p:
                    labels = p.get("labels") or []
                    labels = [{"name": n} if isinstance(n, str) else n for n in labels]
                    info = {"state": "OPEN", "isDraft": bool(p.get("isDraft")), "labels": labels,
                            "headRefOid": p.get("headRefOid") or ""}
                else:
                    info = pr_info(url)
            else:
                info = pr_info(url)
            if info is not None and info.get("state") in ("MERGED", "CLOSED"): final.add(url)   # audit 2026-12-08: 30 gh calls per loop
            if info is not None and info.get("state") == "OPEN":
                labels = {l["name"] for l in info.get("labels", [])}
                seen = sget(id, "ready-sha")
                if "on-hold" in labels or sget(id, "on-hold"): continue
                if "ready-to-merge" not in labels or info.get("isDraft"): continue   # rev-bq-03 bq3-003: Merge now follows the label
                if seen and info.get("headRefOid") and info["headRefOid"] != seen: continue   # pushed after the review (bq1-002)
                out.append((id, url, info))
    return out
_final_prs = set()

# ---------- queue-59: the decision list drops closed and merged PRs ----------
# T3 audit, 17 Dec 2026: the list showed 11 BLOOM PRs that were closed.
# A recreate or continuation of each had merged.
# A PR now leaves it once GitHub says CLOSED or MERGED.
# Only answers the runner already holds count, so no gh call is added.
# Display only: labels, merge signals, the brake and gates are unchanged.
def _pr_key(url):
    """(owner/repo casefolded, number) for a github.com PR URL; else the text.
    Case or a trailing slash never splits one PR in two."""
    ref = pr_ref_of(url)
    return (ref[0].casefold(), ref[1]) if ref else str(url or "").strip()
def open_pr_keys(prs_by_repo):
    """The _pr_key of each PR that this pass's open-PR lists name.
    prs_by_repo is {repo: list or None}, as the brake gets it.
    An unknown list (None) adds nothing; nor does an entry without a URL."""
    out = set()
    for ps in prs_by_repo.values() if isinstance(prs_by_repo, dict) else ():
        for p in ps if isinstance(ps, list) else ():
            u = p.get("url") if isinstance(p, dict) else None
            if isinstance(u, str): out.add(_pr_key(u))
    return out
def pr_known_closed(url, open_keys=frozenset()):
    """True when the runner holds a GitHub answer: url's PR is CLOSED or MERGED.
    Three records count, and calls the runner makes anyway fill them.
    _final_prs: pr_info saw it not open (label resync, merge-now list).
    _pr_state: the queue-53 successor walk's answers, of any age.
    _merged: the MERGED answers of pr_merged.
    A fresh OPEN answer beats them all: the PR was reopened.
    Fresh means open_keys names it (this pass's lists).
    Or _pr_state says OPEN within pr_merged_ttl_seconds, as pr_state trusts it.
    No answer, or an error here, is unknown, so the PR stays listed.
    Better a stale line than a hidden question."""
    try:
        hit = _pr_state.get(url); st = hit[1] if hit else None
        if _pr_key(url) in open_keys or (st == "OPEN" and time.time() - hit[0] < int(SETTINGS.get("pr_merged_ttl_seconds", 120))):
            return False
        return url in _final_prs or st in ("CLOSED", "MERGED") or _merged.get(url) is True
    except Exception: return False
def host_line():
    h = _HOST["snap"]; hd = _HOST["hold"]
    f = lambda v, u="": "n/a" if v is None else f"{v:.0f}{u}"
    held = [k for k in ("claude", "opencode", "mem") if hd.get(k)]
    return (f"CPU busy {f(h.get('busy'), '%')} (2-min average), CPU pressure {f(h.get('psi_cpu60'), '%')} (1 min) / {f(h.get('psi_cpu10'), '%')} (10 s), "
            f"memory free {f(h.get('mem_avail_mb'), ' MB')}, I/O stall {f(h.get('psi_io_full60'), '%')}, load average {f(h.get('load1'))} on {os.cpu_count()} CPUs, "
            f"runnable {h.get('runnable', 'n/a')}, in disk wait {h.get('d_state', 'n/a')}; start guard: "
            + ("THROTTLING " + "/".join(held) + " (one start per few minutes)" if held else "open"))
def blocker_summary(items):
    """Counts of what every waiting queued item waits on, to show why lanes are idle."""
    c = {}
    for it in items:
        if status(it["id"]) is not None: continue
        w = sget(it["id"], "waiting") or "not evaluated yet"
        k = ("dependencies (a merge or a finished item)" if w.startswith("depends on") else
             "overlap with an open PR or running item" if w.startswith(("areas overlap", "both edit")) else
             "Fable usage window" if "Fable" in w else "owner-wait brake" if w.startswith("brake") else
             "usage-limit pause" if "pause" in w else "a free lane (normal)" if w.startswith("ready:") else
             "host load throttle" if w.startswith(("host busy", "host memory")) else "other: " + w[:50])
        c[k] = c.get(k, 0) + 1
    return c
def fan_in_status_lines(fan, alerts, items, running, prs_by_repo, ctx=None):
    """STATUS.md lines: the Blockers header line (top fan_in_show) and the Waiting for Charlie / T3 section for fan-in alerts."""
    top = sorted(fan.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:int(SETTINGS.get("fan_in_show", 5))]
    head = "- Blockers: " + ("; ".join(f"{blocker_label(k)} holds {len(v)} item{'s' if len(v) != 1 else ''} ({', '.join(v[:4])}{', ...' if len(v) > 4 else ''})"
                                         for k, v in top) if top else "none (no queued item waits on a PR, a running item or a dependency)")
    sec = []
    if alerts:
        sec = [f"## Waiting for Charlie / T3 (fan-in alert: one blocker holds {fan_in_alert()} or more queued items for over {int(float(SETTINGS.get('fan_in_alert_minutes', 60)))} minutes)", ""]
        for key, ids, mins, why in alerts:
            where = "" if key.startswith(("item:", "claim:")) else f" {key}"
            sec.append(f"- {blocker_label(key)}{where} holds {len(ids)} items for {mins} min: {why}. Held: {', '.join(ids[:12])}{' ...' if len(ids) > 12 else ''}")
        sec.append("")
    return head, sec

def model_label(it):
    rn = item_runner(it) or {}   # queue-65: a routed row shows its route: "opus -> money-astra (gpt-6.3-astra)"
    k = " [research]" if kind_of(it) == "research" else ""
    key = rn.get("key") or it["model"]
    name = it["model"] if key == it["model"] else f"{it['model']} -> {key}"
    return (name if rn.get("model", it["model"]) == it["model"] else f"{name} ({rn['model'].split('/')[-1]})") + k
def status_note(id, st):
    """The STATUS.md Note. queued: the waiting reason; terminal: the outcome note. queue-03 (research-12 F4): every other status
    (claimed, preparing, implementing, reviewing, re-review-N, fix-N, rate-limited, researching ...) shows the current phase and
    reviewer (state/<id>/phase, written by run_agent), the waiting reason (state/<id>/waiting, written by wait_pause) and the note."""
    if st == "queued": return sget(id, "waiting") or ""
    if st in TERMINAL: return sget(id, "note") or ""
    w = sget(id, "waiting"); n = sget(id, "note")
    parts = (["[cloud]"] if cloud_item(id) else []) + ["phase: " + (sget(id, "phase") or f"{st} (no agent running)")]
    if w: parts.append("WAITING: " + w)
    if n: parts.append(n)
    return "; ".join(parts)
@state_reads_cached()
def render_status(items, reason, workers, brake, fan_lines=None, plan_line=None, prs_by_repo=None):
    """fan_lines (queue-26): (the "- Blockers:" header line, the "Waiting for Charlie / T3" fan-in alert section lines).
    plan_line (queue-29): the hourly plan-check counts line.
    prs_by_repo (queue-59): this pass's open-PR lists, as the brake gets them.
    A PR they name stays on Charlie's decision list (pr_known_closed)."""
    try: red = main_red_status_line()   # queue-30 (t248): a red main is the first thing in STATUS.md
    except Exception as e: red = f"**P0: main red** (details unavailable: {str(e)[:80]})"
    try: stale = registers_stale_status_line()   # queue-51
    except Exception: stale = None
    try: supply = supply_low_line()   # queue-54: shown while the file is there, whoever reads it
    except Exception as e: supply = f"SUPPLY-LOW (the file could not be read: {type(e).__name__})"
    supply = (f"**P1:** {supply} (queue-54: T3 queues rows that can run now or clears the top reasons; the runner removes this line "
              "once each pool it lists has as many runnable rows as free-or-soon lanes)") if supply else None
    L = ["# Bark queue status", ""] + ([red, ""] if red else []) + ([stale, ""] if stale else []) + ([supply, ""] if supply else []) + [f"- Updated: {now_s()}", f"- Runner: pid {os.getpid()}; slots: Claude {SETTINGS['claude_slots']}{pace_status_note()}, OpenCode {SETTINGS['opencode_slots']}, Codex {SETTINGS.get('codex_slots', 0)}; fix rounds max {SETTINGS['max_fix_rounds']}",
         pool_pauses_line(),
         f"- Global: {reason or 'running'}",
         f"- Host: {host_line()}",
         f"- Last start: {max(0, int((time.time() - last_start_ts()) // 60))} min ago" + (f"; **{STALL_STATE['alert']}**" if STALL_STATE.get("alert") else ""),
         "- Waiting on: " + ("; ".join(f"{n} {k}" for k, n in sorted(blocker_summary(items).items(), key=lambda kv: -kv[1])) or "nothing queued"),
         f"- Brake: {brake[0]} of {brake[1]} queue PRs ready-to-merge; {brake[2]} of {brake[3]} queue PRs open in total (no new code starts at either limit)"]
    try:
        nd = owner_decision_count(items, prs_by_repo or {})
        L.append(f"- Owner decisions waiting: {nd} queue PRs labelled needs-owner-decision (digest alert at {int(SETTINGS.get('owner_decision_digest_threshold', 10) or 10)})")
    except Exception:
        pass
    try: L.append(tb_status_line())   # queue-50: trunk baseline mode, today's runs and the pending requests
    except Exception as e: L.append(f"- Trunk baseline: (unavailable: {type(e).__name__}: {str(e)[:100]})")
    try: L.append(am_status_line())   # PR-BQ-C: auto-merge is off unless settings.auto_merge.enabled is true
    except Exception as e: L.append(f"- Auto-merge: (unavailable: {type(e).__name__}: {str(e)[:100]})")
    try: fw = fable_warning_line()
    except Exception as e: fw = f"- **WARNING: Fable pacing state unreadable** ({type(e).__name__})"
    if fw: L.append(fw)
    try: L += claude_pools_lines(items, workers)   # queue-60: the Claude pools line while several run, and any warning
    except Exception as e: L.append(f"- Claude pools: (unavailable: {type(e).__name__}: {str(e)[:100]})")
    try:
        used, mx, on = cloud_status_counts({it["id"]: it for it in items if it["id"] in workers})
        if on: L.append(f"- Claude Cloud: [cloud] {used} of {mx} overflow slots in use (implement-only)")
    except Exception as e: L.append(f"- Claude Cloud: (unavailable: {type(e).__name__}: {str(e)[:100]})")
    if fan_lines: L.append(fan_lines[0])
    if plan_line: L.append(plan_line)
    L += [f"- STOP file: `bqueue stop` / `touch {STOPFILE}` stops new starts; `bqueue resume` / `rm` it to resume. Drain-restart: `bqueue drain-restart` (never touches STOP).", ""]
    if fan_lines and fan_lines[1]: L += fan_lines[1]
    try:
        ready = ready_items(items, prs_by_repo=prs_by_repo)
        if ready:
            L += ["## Merge now (clean review: out of draft, labeled `ready-to-merge`)", ""] + \
                 [f"- {id}: {url}" + (" (still draft: run `bqueue labels`)" if info and info.get("isDraft") else "") for id, url, info in ready] + [""]
        L += ["Only merge PRs that are out of draft and labeled `ready-to-merge`. On bark-recon the `gates` check shows the trunk's known red line (`whole:packages/execution/`) until #52 merges and records its digest; the runner labels `ready-to-merge` only when every other gate is green.", ""]
    except Exception as e:
        L += [f"(merge-now list unavailable: {str(e)[:120]})", ""]
    owner_of = {sget(it["id"], "pr"): it["id"] for it in items if sget(it["id"], "pr")}
    # queue-17 (rev-bq-05 bq5-010): an approval counts here only when owner_ok() accepts it, as for the label. An undated or
    # future-dated owner-approved file no longer takes the PR off this list while its label stays needs-owner-decision.
    ask = [(it["id"], sget(it["id"], "pr")) for it in items if sget(it["id"], "pr") and owner_of.get(sget(it["id"], "pr")) == it["id"] and not owner_ok(it["id"]) and not sget(it["id"], "cleared")
           and merge_signal_for(status(it["id"]) or "queued", sget(it["id"], "note") or "") == "needs-owner-decision"]
    # queue-59: a PR known CLOSED or MERGED leaves the list (pr_known_closed).
    # One line counts them; their rows stay in the table below.
    # With nothing hidden the section reads exactly as before.
    open_keys = open_pr_keys(prs_by_repo)
    shown = [(i, u) for i, u in ask if not pr_known_closed(u, open_keys)]
    hidden = len(ask) - len(shown)
    if shown or hidden:
        L += ["## Waiting for Charlie's decision (labeled `needs-owner-decision`; "
              "the question is in the PR's review comment)", ""] + [f"- {i}: {u}" for i, u in shown] + ([""] if shown else [])
        if hidden: L += [f"{hidden} closed or merged PR(s) with an unanswered question are hidden.", ""]
    L += ["| ID | Status | Model | PR | Note |", "|---|---|---|---|---|"]
    for it in items:
        id = it["id"]; st = status(id) or "queued"
        note = status_note(id, st); lim = 120 if st in TERMINAL or st == "queued" else 320
        oa = (sget(id, "owner-approved") or "").strip(); oa_ok = bool(oa) and owner_ok(id)
        if oa_ok: note = "owner-approved: " + oa.splitlines()[0][:90]
        elif sget(id, "cleared") and st == "done-blocked": note = "blocker cleared: " + (sget(id, "cleared") or "").splitlines()[0][:90]
        if oa and not oa_ok: note = "owner-approved file ignored (undated, or dated after tomorrow). " + (note or "")
        L.append(f"| {id} | {st} | {model_label(it)} | {sget(id,'pr') or '-'} | {(note or '').replace('|', '/')[:lim]} |")
    open(P("STATUS.md.tmp"), "w").write("\n".join(L) + "\n"); os.replace(P("STATUS.md.tmp"), P("STATUS.md"))
def restart_runner():
    """Replace this process with a fresh `bqueue run` (P0 drain-restart). Tests rebind this."""
    os.execv(sys.executable, [sys.executable, P("bqueue.py"), "run"])
def drain_complete_restart(pending):
    """0 active workers and state/drain-restart present: remove the sentinel, release the lock, execv. pending may be non-empty."""
    log("drain-restart complete (0 active workers); execv-restarting cleanly")
    try:
        if os.path.exists(DRAINFILE): os.remove(DRAINFILE)
    except OSError as e: log(f"drain-restart: could not remove {DRAINFILE}: {e}")
    release_runner_lock()
    if DRY: return True
    restart_runner()
    return True
def run_loop():
    lock = acquire_runner_lock()
    for d in (PROMPTS, STATE, LOGS, REVIEWS): os.makedirs(d, exist_ok=True)
    log(f"bqueue runner start pid={os.getpid()} dry={DRY}")
    kill_leftover_agents()
    requeue_interrupted(parse_tsv(QUEUE_TSV))
    workers = {}; running = {}
    while True:
        try:
            if _loop_once(workers, running): break
        except Exception as e:   # audit 2026-12-08: a gh call that timed out raised here and would have ended the runner, idling every lane
            log(f"runner loop error (continuing): {type(e).__name__}: {str(e)[:200]}")
        time.sleep(SETTINGS["poll_seconds"])
def _loop_once(workers, running):
    if True:
        reload_settings()
        for id in [i for i, t in workers.items() if not t.is_alive()]: workers.pop(id); running.pop(id, None)
        items = parse_tsv(QUEUE_TSV)
        pending = [it for it in items if status(it["id"]) is None]
        if drain_requested() and not workers:
            return drain_complete_restart(pending)
        if drain_requested() and workers and drain_deadline_passed():
            meta = read_drain_meta() or {}
            msg = (f"P0 drain-restart deadline expired with {len(workers)} active worker(s) still running"
                   f" (reason: {meta.get('reason') or '-'}; deadline {meta.get('deadline')})")
            log(msg); emit_alert("drain-restart-deadline", msg, severity="P0")
        try: sweep_tmp(items)
        except Exception as e: log(f"tmp sweep failed: {str(e)[:150]}")
        try: trunk_baseline_tick()   # queue-10/queue-50: a trunk-check run per requested SHA (every-sha: per new trunk SHA), in the background thread
        except Exception as e: log(f"trunk baseline start failed: {str(e)[:150]}")
        try: main_red_tick()   # queue-30 (t248): MAIN-RED log line per hour and its report once per failing main commit
        except Exception as e: log(f"main-red check failed: {str(e)[:150]}")
        try:   # queue-64: a diagnosis row once main has been red for after_minutes; this pass can start it
            if main_red_autodiagnose_tick(): items = parse_tsv(QUEUE_TSV)
        except Exception as e: log(f"main-red autodiagnose failed: {type(e).__name__}: {str(e)[:150]}")
        try: pace_tick(held=claude_lanes_held(workers, running), pools_held=pool_lanes_held(workers, running))   # queue-21: usage pacing every pace.minutes, in the background
        except Exception as e: log(f"pace step start failed: {str(e)[:150]}")
        pending = [it for it in items if status(it["id"]) is None]
        if not pending and not workers:
            log("queue empty; stopping. No new prompts are generated automatically."); sync_md()
            render_status(items, "finished (list empty)", workers, (0, SETTINGS["brake_open_prs"], 0, SETTINGS.get("brake_total_prs", SETTINGS["brake_open_prs"]))); return True
        reason = global_reason(items)   # STOP file / drain-restart / wait-for-process gate (applies to every pool)
        gh_budget_reset()   # queue-02: at most gh_calls_per_poll scheduler gh calls in this poll
        # P0.5: bulk open-PR lists first, before prune / resync / ready_items / per-PR gh pr view
        repos_needed = sorted({it["repo"] for it in items if it["repo"] in REPOS})
        prefetch_open_pr_lists(repos_needed)
        prs_by_repo = {r: open_prs(r) for r in sorted({it["repo"] for it in pending if it["repo"] in REPOS})}
        try: prune_worktrees(items)   # after lists, so terminal PRs not on the open list skip gh pr view
        except Exception as e: log(f"worktree prune failed: {str(e)[:150]}")
        unknown = unknown_repo_reasons(prs_by_repo)
        for r, why in unknown.items(): gh_note("unknown-prs:" + r, f"{r}: {why}")
        if _gh_budget["refused"]: gh_note("gh-budget", f"gh call budget for this poll used up ({SETTINGS.get('gh_calls_per_poll', 20)} calls, {_gh_budget['refused']} refused); the rest waits for the next poll")
        ow, bc, brake_unknown = brake_counts(items, prs_by_repo)
        bc += len([i for i in workers if not sget(i, "pr") and kind_of(running[i]) != "research"])  # running code items will open a PR
        total_cap = SETTINGS.get("brake_total_prs", SETTINGS["brake_open_prs"])
        brake = bool(brake_unknown) or ow >= SETTINGS["brake_open_prs"] or bc >= total_cap
        brake_why = (f"brake: open-PR list of {', '.join(brake_unknown)} never read, so the queue PR count is unknown (fail closed, queue-02)" if brake_unknown
                     else f"brake: {ow} queue PRs ready-to-merge (limit {SETTINGS['brake_open_prs']})" if ow >= SETTINGS["brake_open_prs"]
                     else f"brake: {bc} queue PRs open in total (safety cap {total_cap})")
        try:
            nd = owner_decision_count(items, prs_by_repo)
            thresh = int(SETTINGS.get("owner_decision_digest_threshold", 10) or 10)
            if nd >= thresh:
                emit_alert("owner-decision-digest", f"{nd} queue PRs need Charlie's decision (threshold {thresh})", severity="P2")
            else:
                clear_alert_key("owner-decision-digest")
        except Exception as e:
            log(f"owner-decision digest failed: {type(e).__name__}: {str(e)[:120]}")
        pool_used = {"claude": 0, "opencode": 0, "haiku": 0, "codex": 0}   # queue-65: + codex
        for i in workers:
            prov = item_provider(running[i])
            if prov == "claude" and cloud_item(i): continue   # cloud slots are independent of local pool_lanes
            pool_used[prov] += 1
        legacy_guard = not host_cfg()["enabled"]   # set host_guard.enabled=false to get the old load-average guard back
        load_high = legacy_guard and load_per_cpu() > SETTINGS["max_load_per_cpu"]
        claude_load_high = legacy_guard and load_per_cpu() > SETTINGS.get("claude_max_load_per_cpu", 1.5)
        try: host_update(host_sample())
        except Exception as e: log(f"host sample failed (guard open): {type(e).__name__}: {str(e)[:100]}")
        held_by_host = []; ready_free = []
        tier_rank = {"hard": 1, "standard": 2, "simple": 3}
        # queue-26: count what each blocker holds; a free lane goes first to the item that clears the biggest blocker
        fan, alerts, first, fctx, mfirst = {}, [], {}, None, {}
        try:
            with state_reads_cached():   # cw-poll-state-cache: orders and shows items; item_reason below reads the files again
                fctx = fan_ctx(items, prs_by_repo)
                fan = fan_in(items, running, prs_by_repo, fctx)
                alerts = fan_in_track(fan, items, running, prs_by_repo, complete=all(v is not None for v in prs_by_repo.values()), ctx=fctx)
                first = {it["id"]: blocker_first(it, fan, fctx) for it in pending}
                mfirst = {it["id"]: merge_first(it, fan, fctx) for it in pending}   # queue-29: review/fix work on a PR that holds >= 2 items
        except Exception as e: log(f"fan-in count failed (scheduling in file order): {type(e).__name__}: {str(e)[:150]}")
        # queue-29 merge-first fast lane: the review/fix work (continuations, rev-fable-*, an item's own PR) of a PR that holds
        # merge_first_min or more queued items sorts before any new implementation, so the first free lane of the loop (one start
        # per pool per loop) goes to it; within each group blocker-first (queue-26) orders as before; file order breaks ties
        # queue-38 (owner M11 order, rf7-005): in Fable priority mode, P4 re-reviews (fable_only) go first, then the Fable rows
        # that keep Fable (money_item / settings.fable_paths); every other row keeps the order below. fable_rank is 2 for all in `all`.
        frank = {}
        try:
            if fable_priority_any(): frank = {it["id"]: fable_rank(it) for it in pending}   # queue-60: any Claude pool's Fable mode
        except Exception as e: log(f"Fable priority order failed (file order): {type(e).__name__}: {str(e)[:150]}")
        # queue-64: main-red diagnosis rows first, then settings start_first (T3 17 Dec), ahead of every rank below
        try: sfirst = start_first_rank(pending)
        except Exception as e: sfirst = {}; log(f"start-first order failed (left out): {type(e).__name__}: {str(e)[:150]}")
        pending.sort(key=lambda x: (sfirst.get(x["id"], float("inf")), frank.get(x["id"], 2),
                                    0 if mfirst.get(x["id"], (0, None))[0] else 1,
                                    -first.get(x["id"], (0, None))[0],   # blocker-first; stable sort, so file order breaks ties
                                    0 if item_provider(x) in ("claude", "haiku") else tier_rank.get((resolve_model(x["model"]) or {}).get("tier"), 2)))
        if not reason:
            opencode_usage_note()
            started = set()
            pools_on = pool_view(running) if multi_pool() else None   # queue-60: several Claude pools (None: one pool, as before)
            # queue-60: rows a paused pool gave back (run_item) hold no lane but keep their areas, as their sleeping worker did.
            # A new row that overlaps one waits; the rows given back skip each other, so none waits on itself.
            parked = {it["id"]: it for it in pending if sget(it["id"], "parked")} if pools_on else {}
            for it in pending:
                pool = item_provider(it)
                cap = SETTINGS.get(f"{pool}_slots", SETTINGS["claude_slots"])
                full = pool_used[pool] >= cap or pool in started   # one start per pool per loop, so the load reading stays true (bq2-006)
                pick = pool_pick(it, pools_on) if pools_on else None   # queue-60: (Claude pool, pause reason, lane reason)
                passed_gates = False
                if pick and pick[1]: r = pick[1]
                elif (not pick or pool in ("opencode", "codex")) and time.time() < pause_until(pool):   # queue-60: pool_pick gives OpenCode and codex no pause
                    r = ("codex login needed: codex pool paused" if pool == "codex" and codex_login_needed() else f"{pool} usage-limit pause") + \
                        " until " + datetime.datetime.fromtimestamp(pause_until(pool)).astimezone().strftime("%H:%M %Z")
                elif pool == "opencode" and load_high:
                    r = f"server load high ({load_per_cpu():.1f} per CPU); holding OpenCode starts so Claude work keeps its speed"
                elif pool in ("claude", "haiku", "codex") and claude_load_high:
                    r = f"server load very high ({load_per_cpu():.1f} per CPU); holding Claude starts"
                elif it["repo"] in unknown:   # queue-02: nothing starts in a repo whose open-PR list is unknown, research included
                    r = unknown[it["repo"]]
                elif brake and kind_of(it) != "research":
                    r = brake_why
                else:
                    if not full: adopt_own_pr(it, prs_by_repo.get(it["repo"]))
                    claims = {**running, **parked} if parked and it["id"] not in parked else running   # queue-60: see parked above
                    with pool_scope(pick[0] if pick else None): r = item_reason(it, items, claims, prs_by_repo)   # queue-60: on the pool it would run on
                    passed_gates = not r   # overlap, max 1 PR/package, areas: cloud overflow must not bypass these
                if not r and full: r = f"ready: waiting for a free {pool} lane ({cap} in use)"   # audit 2026-12-08: stale reasons stayed in the status
                if not r and pick and pick[2]: r = pick[2]   # queue-60: the Claude pools it can use are full, though the total is not
                host_held = False
                if not r:
                    ready_free.append(it["id"])
                    hr = host_hold_reason(pool)   # load guard v2: only an item that is otherwise ready can be held, and only as a throttle
                    if hr: held_by_host.append(it["id"]); host_held = True; r = hr
                use_cloud = False
                if passed_gates and pool == "claude" and r and cloud_cfg()["enabled"]:
                    local_used, _cloud_n = cloud_lane_counts(running)
                    local_full = local_used >= cap
                    pool_name = (pick[0]["name"] if pick else None) or "pool1"
                    if (host_held or local_full) and cloud_overflow_ready(
                            it, running, pool_name, cap, host_held=host_held, local_full=local_full):
                        use_cloud, r = True, None
                if r:
                    if sget(it["id"], "waiting") != r: sset(it["id"], "waiting", r); log(f"{it['id']}: waiting - {r}")
                    continue
                sset(it["id"], "waiting", ""); sset(it["id"], "claimed", f"queue-runner {now_s()}")
                if pick:   # queue-60: run_item runs the item on this pool, resumes too
                    sset(it["id"], "pool", pick[0]["name"])
                    if pool == "claude" and not use_cloud: pools_on[pick[0]["name"]]["used"] += 1
                if pool == "claude" and cloud_cfg()["enabled"]: note_cloud_or_local(it["id"], use_cloud)
                bf = first.get(it["id"], (0, None)); mf = mfirst.get(it["id"], (0, None))
                setstatus(it["id"], "claimed"); log(f"{it['id']}: claimed and started ({pool} pool" + (f"; Claude pool {pick[0]['name']}" if pick else "") + (", Claude Cloud overflow" if use_cloud else "") + ")"
                                                    + (f"; blocker-first: clears {blocker_label(bf[1])}, which holds {bf[0]} queued item(s)" if bf[0] else "")
                                                    + (f"; merge-first: works on {blocker_label(mf[1])}, which holds {mf[0]} queued item(s)" if mf[0] else ""))
                t = threading.Thread(target=run_item, args=(it,), daemon=True); workers[it["id"]] = t; running[it["id"]] = it; t.start()
                if not use_cloud: pool_used[pool] += 1
                if not use_cloud: started.add(pool); host_note_start(pool)
                note_start()
                time.sleep(2)
        if time.time() - _resync[0] > SETTINGS.get("label_resync_seconds", 600):
            _resync[0] = time.time()
            resync_labels(items, prs_by_repo)
        try: am_rebind_tick()   # PR-BQ-C: carry reviewed-sha across a clean merge-main; retry transient failures
        except Exception as e: log(f"auto-rebind tick failed: {type(e).__name__}: {str(e)[:150]}")
        try: am_tick()   # PR-BQ-C: no-op unless auto_merge.enabled is true
        except Exception as e: log(f"auto-merge tick failed: {type(e).__name__}: {str(e)[:150]}")
        try:
            lanes_n = sum(int(SETTINGS.get(f"{p}_slots", SETTINGS.get("claude_slots", 0)) or 0) for p in ("claude", "opencode", "haiku", "codex"))
        except Exception: lanes_n = None
        try: write_heartbeat(); check_stall(items, ready_free if not reason else [], held_by_host, reason, workers=workers, pending=pending,
                                           running=running, brake=brake, brake_why=brake_why, unknown=unknown, lanes=lanes_n)
        except Exception as e: log(f"stall check failed: {type(e).__name__}: {str(e)[:100]}")
        try: supply_low_tick(pending, workers, running, reason, held_by_host, {"claude": claude_load_high, "haiku": claude_load_high, "codex": claude_load_high, "opencode": load_high})   # queue-54: reads this pass's decisions, changes none
        except Exception as e: log(f"supply-low check failed (nothing recorded for this pass; the next pass counts again): {type(e).__name__}: {str(e)[:100]}")
        try: fan_lines = fan_in_status_lines(fan, alerts, items, running, prs_by_repo, fctx)
        except Exception as e: fan_lines = (f"- Blockers: (unavailable: {str(e)[:120]})", [])
        try: plan_line = plan_status_tick(items, running, prs_by_repo, fan, fctx) if fctx else None   # queue-29: hourly, counts only
        except Exception as e: plan_line = f"- Plan check: (unavailable: {type(e).__name__}: {str(e)[:120]})"
        render_status(items, reason, workers, (ow, SETTINGS["brake_open_prs"], bc, total_cap), fan_lines, plan_line, prs_by_repo=prs_by_repo); sync_md()
        return False
_resync = [0.0]
def resync_labels(items, prs_by_repo=None):
    """The periodic label resync (settings label_resync_seconds) of the ended rows. A PR shared by several items (fold-11 then
    fold-11b on #11, audit 2026-12-09): only its label owner syncs it, the row that last worked on it (label_owners, queue-42;
    before, the later row in file order). Returns the ids synced.
    P0.5: a terminal PR that this poll's bulk open list does not name is settled: no gh pr view. A done-blocked row whose PR
    GitHub says MERGED still upgrades to done (pr_merged, cached).
    cw-label-resync-bulk: a held draft PR whose label, draft state and comment already match (label_settled, read from the bulk
    open list) is left alone without a gh pr view; every other PR gets the full sync with a fresh read."""
    owner_of = label_owners(items); done = []
    for repo in sorted({repo_of_pr_url(u) for u in list(_label_seen)} - {None}):
        try: fetch_open_pr_list(repo, fresh=True)   # cw-label-resync-bulk: one list of this poll instead of a view per held PR
        except Exception as e: log(f"label resync list of {repo} failed: {str(e)[:150]}")
    for it in items:
        i = it["id"]; u = sget(i, "pr")
        # A fresh open list that names the PR overrides an earlier final record.
        if u and owner_of.get(u) == i and (u not in _final_prs or pr_listed_open(u) is True) and status(i) in TERMINAL_OK and kind_of(it) != "research":
            listed = pr_listed_open(u)
            if listed is False:
                # Not on the bulk open list: closed or merged. No gh pr view and no label sync. Merge state for dependents
                # is still read by pr_merged when a pending row depends on this PR (after the lists, against the budget).
                _final_prs.add(u)
                continue
            done.append(i)
            try:
                if label_unchanged(i, u, listed_pr(u)): continue   # cw-label-resync-bulk: nothing to change, so no gh pr view
                if sync_merge_label(i) == "closed": _final_prs.add(u)
            except Exception as e: log(f"{i}: label resync failed: {str(e)[:150]}")
    return done
def read_costs(path=None):
    """Rows of costs/all.tsv as dicts (COST_COLS names; a row from before queue-03 has no effort/pool: the pool is read from the
    model then)."""
    f = path or P("costs", "all.tsv"); rows = []
    if not os.path.exists(f): return rows
    for line in open(f, encoding="utf-8", errors="replace").read().splitlines():
        if not line.strip() or line.startswith("time\t"): continue
        v = line.split("\t"); r = dict(zip(COST_COLS, v + [""] * (len(COST_COLS) - len(v))))
        if not r["pool"]:
            m = r["model"].lower()
            r["pool"] = "opencode" if "opencode" in m or "/" in m else "haiku" if "haiku" in m else "claude"
        rows.append(r)
    return rows
def cost_totals(rows, key):
    """{key value: {sessions, priced, cost, input, output}}; a row with no cost_usd (OpenCode reports none) counts as unpriced."""
    out = {}
    for r in rows:
        t = out.setdefault(r[key], {"sessions": 0, "priced": 0, "cost": 0.0, "input": 0, "output": 0})
        t["sessions"] += 1
        try: t["cost"] += float(r["cost_usd"]); t["priced"] += 1
        except ValueError: pass
        for k in ("input", "output"):
            try: t[k] += int(float(r[k]))
            except ValueError: pass
    return out
