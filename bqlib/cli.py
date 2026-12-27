"""bqlib/cli.py: argparse and the cmd_* functions.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, re, sys, json, time, subprocess, shutil, datetime, fcntl, argparse, getpass, calendar, decimal, fractions
from bqlib.common import DRY, DRAINFILE, HELD_TSV, HOME, P, PROMPTS, QUEUE_TSV, STATE, STOPFILE, TERMINAL, now_s
from bqlib.settings import (REPOS, SETTINGS, claude_pools, first_pool, log, multi_pool, pace_boost_until, pace_cfg, pace_lanes, pace_state, paced_total,
    pool_lanes, relhome)
from bqlib.state import pause_file, pause_until, report_dir, sget, sset, status
from bqlib.tsv import (HEADER, bloom_imported, bloom_subject_plan, kind_of, parse_tsv, retry_item, rewrite_subjects, sync_md,
    write_rows)
from bqlib.github import (AGENT_ROOT, AGENT_USER, CI_DISPATCH_WORDS, CI_RUNNING, CI_TIER_FULL_WORDS, _ci_head_runs, _ci_ts, ci_full_run_state, ci_run_full_pass,
    ci_run_two_tier, ensure_merge_labels, gh_dispatch_ok, main_red, sh, unlabeled_prs)
from bqlib.build_cache import bc_cfg, bc_refresh
from bqlib.overlap import admission_warnings, ignore_key_warnings, live_running, plan_check, plan_gate, plan_json, plan_prs, plan_table, plan_total
from bqlib.models import ci_recheck, codex_usage_reading, fable_pace_mode, label_owners, rebind, rebind_all, setstatus, sync_merge_label
from bqlib.refill import add_check, append_rows, refill_report
from bqlib.agents import (OPENCODE_CONFIG, TB_REPO_RE, TB_REQ_RE, TB_SHA_RE, TB_ID_RE, TMUX, claude_perms, install_opencode_config, tb_cfg, tb_dir,
    tb_drop_target, tb_final, tb_queue_load, tb_ready, tb_request_write, tb_slug, tb_status_line, vc_cfg, vc_dir, vc_find, vc_inputs,
    vc_node_major, VC_NODE_PATH)
from bqlib.scheduler import (HEARTBEAT_FILE, drain_deadline_passed, drain_requested, emit_alert, host_cfg, host_sample, host_update,
    last_start_ts, pace_apply, prune_worktrees, read_drain_meta, read_pool_usage, read_stop_meta, read_usage, stop_active, stop_age_seconds,
    stop_expired, write_drain_restart, write_stop)
from bqlib.auto_merge import am_check_report, am_cfg
from bqlib.status import _ts, ci_load_report, cost_totals, host_line, read_costs, ready_items, run_loop, status_note, supply_low_line

def cmd_ci_load(a):
    repo = a.repo; r = REPOS.get(repo)
    if not r: print(f"unknown repo {repo}"); return 1
    slug, trunk = r["slug"], r.get("trunk") or "main"
    q = sh(["gh", "run", "list", "-R", slug, "--limit", str(a.limit), "--json",
            "databaseId,workflowName,headSha,headBranch,event,status,conclusion,createdAt,startedAt,updatedAt,url"], timeout=120)
    if q.returncode != 0: print(f"gh run list failed: {q.stderr.strip()[:200]}"); return 1
    runs = json.loads(q.stdout or "[]")
    p = sh(["gh", "pr", "list", "-R", slug, "--state", "all", "--limit", "300", "--json", "number,headRefName,headRefOid,state,mergedAt,labels"], timeout=120)
    try: prs = json.loads(p.stdout or "[]") if p.returncode == 0 else []
    except Exception: prs = []
    now = datetime.datetime.now(datetime.timezone.utc); since = now - datetime.timedelta(hours=a.hours)
    jobs = {}
    for x in [x for x in runs if (_ts(x.get("createdAt")) or now) >= since and x.get("status") not in ("queued", "waiting", "pending", "requested")][:a.max_views]:
        v = sh(["gh", "run", "view", str(x["databaseId"]), "-R", slug, "--json", "jobs"], timeout=60)
        try: jobs[str(x["databaseId"])] = json.loads(v.stdout or "{}").get("jobs") or [] if v.returncode == 0 else None
        except Exception: pass
    jobs = {k: v for k, v in jobs.items() if v is not None}
    text = ci_load_report(runs, prs, jobs, now, a.hours, trunk, SETTINGS.get("ci_workflow_name", "CI"))
    if not prs: text += "\n(gh pr list failed or empty: superseded heads and merged PRs not counted)\n"
    print(text, end="")
    if a.write:
        out = os.path.join(report_dir(), "ci-load.md"); open(out, "w").write(text); print(f"written: {relhome(out)}")
    return 0
def cmd_plan_check(a):
    """`bqueue plan-check [--n N] [--json] [--offline]`: read-only. Exit 1 with violations, 2 when none were found but a PR list
    was unknown (the check is incomplete), else 0."""
    items = parse_tsv(QUEUE_TSV)
    r = plan_check(items, live_running(items), plan_prs(items, offline=a.offline), n=a.n)
    print(json.dumps(plan_json(r), indent=1) if a.json else plan_table(r))
    sys.exit(1 if plan_total(r) else 2 if r["unknown"] else 0)
def cmd_bloom_subjects(a):
    """Dry run by default: list the BLOOM rows whose commit_subject gate 11 would reject and the new ci(<id>) value.
    --apply backs up each changed file, then rewrites only that column. Rows that already have a status (claimed, running,
    done, failed ...) are never changed; no row is ever added or deleted. Refuses while bloom_imported is off."""
    if not bloom_imported():
        print("refused: settings.json bloom_imported is not true. Set it only after the bark-recon import has merged into BLOOM main.")
        sys.exit(2)
    total = nskip = nunparsed = nprompt = 0
    for path, changes, skipped, unparsed, prompts in bloom_subject_plan():
        name = os.path.basename(path)
        for n, id, was, new in changes: print(f"{name}:{n}\t{id}\t{was}\t->\t{new}")
        for id, why, pr in skipped:
            print(f"{name}\t{id}\tunchanged: {why}, PR {pr} (already started; check its commits by hand before it merges into BLOOM main)")
        for n, id, was in unparsed:
            print(f"{name}:{n}\t{id}\t{was}\tunchanged: no 'type(scope): ' prefix, so its text cannot be kept; T3 sets a ci(<id>) subject by hand")
        for n, id, pf, bad in prompts:
            print(f"{name}:{n}\t{id}\tprompt {pf} names {', '.join(bad)}: not rewritten; the runner tells the implementer its own subject wins")
        if changes and a.apply:
            bak = rewrite_subjects(path, changes)
            print(f"{name}: backup {bak}; rewrote commit_subject on {len(changes)} row(s)")
        total += len(changes); nskip += len(skipped); nunparsed += len(unparsed); nprompt += len(prompts)
    if nskip: print(f"{nskip} started row(s) need a new subject but are left alone (listed above): check their commits by hand")
    if nunparsed: print(f"{nunparsed} row(s) have a subject with no 'type(scope): ' prefix and are left alone (listed above): T3 fixes them by hand")
    if nprompt: print(f"{nprompt} pending row(s) have prompt text naming a subject gate 11 rejects (listed above; prompts are never rewritten)")
    if not total: print("no BLOOM row needs a new commit_subject")
    elif not a.apply: print(f"dry run: {total} row(s) would change; nothing written. Run `bqueue bloom-subjects --apply` to write them (backup first).")
    else: print(f"done: {total} row(s) now use ci(<id>)" + (f"; check the {nskip} started row(s) above by hand" if nskip else ""))
def cmd_add(a):
    """`bqueue add <tsv> [--hold] [--plan-override REASON]`.

    queue-61: the row checks and the append are in bqlib/refill.py.
    So the auto-refill runs the same add_check and append_rows."""
    src = os.path.abspath(a.tsv); sd = os.path.dirname(src)
    rows = parse_tsv(src)
    errs, warns = add_check(rows, sd)
    for w in warns + ignore_key_warnings(rows): print("warn:", w)   # queue-34: ignore keys that name another repo
    if errs:
        for e in errs: print("error:", e)
        print("nothing added"); sys.exit(2)
    try: adm = admission_warnings(rows)   # queue-26: fan-in and chain length; warnings only, the rows are still added
    except Exception as e: adm = [f"fan-in admission check failed ({type(e).__name__}: {str(e)[:120]}); rows added unchecked"]
    for w in adm: print("warn (fan-in):", w)
    plan_gate(rows, sd, getattr(a, "plan_override", None))
    with open(src, encoding="utf-8") as f: lines = [l for l in f.read().splitlines() if l.strip() and not l.startswith("#")]
    append_rows(rows, lines, sd, HELD_TSV if a.hold else QUEUE_TSV)
    print(f"added {len(rows)} item(s) to {'held list' if a.hold else 'queue'}: {', '.join(r['id'] for r in rows[:6])}{' ...' if len(rows)>6 else ''}")
    if not a.hold and not DRY: cmd_start(a)
def cmd_auto_refill(a):
    """`bqueue auto-refill`, read-only (queue-61): prints refill_report().

    It shows the settings, today's count and each plan file.
    For each row it shows what the refill would do before the gate.
    It writes nothing and asks GitHub nothing."""
    print("\n".join(refill_report()))
def cmd_release(a):
    held_lines = [l for l in open(HELD_TSV).read().splitlines()] if os.path.exists(HELD_TSV) else []
    keep, move = [], []
    for l in held_lines:
        if not l.strip() or l.startswith("#"): keep.append(l); continue
        id = l.split("\t")[0]
        (move if a.all or id in a.ids or any(id.startswith(g) for g in (a.group or [])) else keep).append(l)
    if not move: print("nothing matched"); return
    # queue-29b (T3 t250): the planning gate runs on the rows moved into the queue, before anything is written. They are still
    # only in the held file, so plan_add_check counts them once (as incoming) against the live queue. All or nothing: one
    # violating row refuses the whole release (also with --all); release the others by id, or give --plan-override.
    ids = {l.split("\t")[0] for l in move}
    plan_gate([r for r in parse_tsv(HELD_TSV) if r["id"] in ids], PROMPTS, getattr(a, "plan_override", None), verb="release")
    shutil.copy(HELD_TSV, HELD_TSV + f".bak-{int(time.time())}")
    old = open(QUEUE_TSV).read() if os.path.exists(QUEUE_TSV) else HEADER
    write_rows(QUEUE_TSV, old.rstrip("\n") + "\n" + "\n".join(move) + "\n"); write_rows(HELD_TSV, "\n".join(keep) + "\n"); sync_md()
    for l in move:   # queue-57: a released row joins the queue now, so `bqueue stages` starts its lane wait here
        log(l.split("\t")[0] + ": queued by bqueue release")
    print(f"released {len(move)} item(s) to the queue")
    if not DRY: cmd_start(a)
def cmd_retry(a):
    who = a.by or os.environ.get("SUDO_USER") or getpass.getuser()
    ok, msg = retry_item(a.id, who, a.note)
    print(msg)
    if not ok: sys.exit(2)
    if not DRY: cmd_start(a)   # like add/release: the runner exits when its list is empty
def cmd_worktrees(a):
    """queue-09: the worktree prune plan (prune_worktrees), read live. Without --apply nothing is removed or written."""
    plan = prune_worktrees(parse_tsv(QUEUE_TSV), apply=a.apply, force=True)
    if not a.all: plan = [p for p in plan if p["action"] != "keep" or p["why"] in ("settings worktree_keep", "uncommitted or untracked files", "git status failed")]
    for p in plan: print(f"{p['action']}\t{p['id']}\t{p['wt']}\t{p['why']}")
    n = sum(p["action"] in ("remove", "removed") for p in plan)
    print(f"{n} worktree(s) {'removed' if a.apply and not DRY else 'would be removed (dry run; --apply removes them)'}")
def cmd_start(a):
    if subprocess.run(TMUX + ["has-session", "-t", "bqueue"], capture_output=True).returncode == 0: print("runner already running (tmux -L bqueue session bqueue)"); return
    tmux = TMUX + ["new-session", "-d", "-s", "bqueue", f"cd {HOME} && ./bqueue run 2>&1 | tee -a logs/runner-tmux.log"]
    # 9 Dec 2026: a runner started from an agent shell (T3/Claude Code) lived in that agent's cgroup scope and was
    # killed when the agent's tool call ended (03:00). Start the tmux server in its own user scope so it outlives
    # whoever ran `bqueue start`; fall back to plain tmux if the user manager is unreachable.
    env = dict(os.environ); env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    scoped = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", "CPUWeight=200", f"--unit=bqueue-tmux-{int(time.time())}"] + tmux
    if shutil.which("systemd-run") and subprocess.run(scoped, env=env, capture_output=True).returncode == 0:
        print("runner started (tmux session bqueue, own systemd user scope). Status: bqueue status"); return
    subprocess.run(tmux, check=True)
    print("WARNING: systemd user scope not available; runner started in plain tmux (-L bqueue) and may die with the shell that started it. Status: bqueue status")
def cmd_status(a):
    items = parse_tsv(QUEUE_TSV)
    counts = {}
    for it in items: counts[status(it["id"]) or "queued"] = counts.get(status(it["id"]) or "queued", 0) + 1
    stop_meta = read_stop_meta()
    stop_txt = "False"
    if stop_meta:
        stop_txt = "True"
        if stop_meta.get("reason"): stop_txt += f" ({stop_meta['reason']})"
        if stop_meta.get("expires_at"):
            stop_txt += " TTL until " + datetime.datetime.fromtimestamp(float(stop_meta["expires_at"])).astimezone().strftime("%F %H:%M %Z")
        elif not stop_meta.get("legacy"): stop_txt += " (no TTL)"
    drain_meta = read_drain_meta()
    print("counts:", counts, "| held:", len(parse_tsv(HELD_TSV)), "| STOP:", stop_txt, "| pause-until:", datetime.datetime.fromtimestamp(pause_until()).astimezone().strftime("%F %H:%M %Z") if pause_until() > time.time() else "-",
          *(["| drain-restart:", (drain_meta.get("reason") or "yes")] if drain_meta else []),
          *(["| Claude pools:", ", ".join(f"{p['name']} " + (datetime.datetime.fromtimestamp(pause_until("claude", p)).astimezone().strftime("paused until %F %H:%M %Z")
                                                             if pause_until("claude", p) > time.time() else "-") for p in claude_pools())] if multi_pool() else []))   # queue-60
    try:
        ready = ready_items(items)
        if ready:
            print("## Merge now (clean review: out of draft, labeled `ready-to-merge`)\n")
            for id, url, info in ready: print(f"- {id}: {url}" + (" (still draft)" if info.get("isDraft") else ""))
            print()
        print("Only merge PRs that are out of draft and labeled `ready-to-merge`. On bark-recon the `gates` check shows the trunk's known red line (`whole:packages/execution/`) until #52 merges and records its digest; the runner labels `ready-to-merge` only when every other gate is green.\n")
    except Exception as e:
        print(f"(merge-now list unavailable: {str(e)[:120]})")
    if os.path.exists(P("state", "stall-alert")): print("!! " + open(P("state", "stall-alert")).read().strip() + "\n")
    supply = supply_low_line()   # queue-54: read from the file each time, so it is current between runner passes
    if supply: print("!! " + supply + "\n")
    live = [(it["id"], status(it["id"])) for it in items if status(it["id"]) and status(it["id"]) not in TERMINAL]
    if live:   # queue-03: read from state/ now, so it is current even between two runner passes (or with no runner)
        print("## In progress now (phase, reviewer, waiting reason)\n")
        for id, st in live: print(f"- {id} [{st}]: {status_note(id, st)}")
        print()
    print(open(P("STATUS.md")).read() if os.path.exists(P("STATUS.md")) else "(runner has not written STATUS.md yet)")
def cmd_costs(a):
    """Per-item and per-pool totals of costs/all.tsv (queue-03, research-12 F8). Usage-limit errors have no rows; a session with
    no reported cost (OpenCode) is counted as unpriced, never as $0."""
    rows = read_costs()
    if a.item: rows = [r for r in rows if r["item"] == a.item]
    if a.since: rows = [r for r in rows if r["time"][:10] >= a.since]
    if not rows: print("no cost rows" + (f" for {a.item}" if a.item else "") + (f" since {a.since}" if a.since else "")); return
    def table(title, key, extra=None):
        tot = cost_totals(rows, key)
        print(f"## {title}\n")
        print("\t".join([key, "sessions", "unpriced", "cost_usd", "input", "output"] + (["pools"] if extra else [])))
        for k, t in sorted(tot.items(), key=lambda kv: (-kv[1]["cost"], kv[0])):
            print("\t".join([k, str(t["sessions"]), str(t["sessions"] - t["priced"]), f"{t['cost']:.2f}", str(t["input"]), str(t["output"])]
                            + ([extra(k)] if extra else [])))
        print()
    pools_of = lambda item: ",".join(sorted({r["pool"] for r in rows if r["item"] == item}))
    table("Per item", "item", pools_of)
    table("Per pool", "pool")
    t = cost_totals(rows, "pool").values()
    cost, n, u = sum(x["cost"] for x in t), sum(x["sessions"] for x in t), sum(x["sessions"] - x["priced"] for x in t)
    print(f"total: {n} sessions, ${cost:.2f} reported" + (f"; {u} session(s) unpriced (no cost reported)" if u else ""))
def cmd_health(a):
    """Host health and the start guard, read live (no runner needed)."""
    host_sample(); time.sleep(3); host_sample(); host_update()
    print(host_line()); print(f"last start: {max(0, int((time.time() - last_start_ts()) // 60))} min ago")
    if os.path.exists(P("state", "stall-alert")): print(open(P("state", "stall-alert")).read().strip())
    print("guard settings:", json.dumps(host_cfg()))
def cmd_pace(a):
    """queue-21: the usage pacer's bounds and state; --dry reads /usage and prints the step it would take; --step takes it now."""
    # queue-60: the main lines are the first Claude pool's.
    # Each other pool gets one line; --dry and --step cover it.
    c = pace_cfg(); st = pace_state(); others = claude_pools()[1:]
    print("pace settings:", json.dumps(c))
    print(f"lanes now: {pace_lanes(SETTINGS.get('claude_slots')) if c['enabled'] else SETTINGS.get('claude_slots')}"
          + ("" if c["enabled"] else " (pacing off: settings claude_slots)")
          + (f" in pool {first_pool()['name']}; {paced_total()} in all Claude pools (at most {c['max_slots']})" if others and c["enabled"] else ""))
    pb = pace_boost_until()
    print("last-day boost:", datetime.datetime.fromtimestamp(pb).astimezone().strftime("%F %H:%M %Z") if pb else "off")
    print("fable mode:", fable_pace_mode(), "| last step:", st.get("last_why", "none"))
    for p in others:
        pb = pace_boost_until(None, p)
        print(f"pool {p['name']}: lanes {pool_lanes(p)} | last-day boost: " + (datetime.datetime.fromtimestamp(pb).astimezone().strftime("%F %H:%M %Z") if pb else "off")
              + f" | fable mode: {fable_pace_mode(p)} | last step: {pace_state(p).get('last_why', 'none')}")
    if a.dry or a.step:
        r = pace_apply(read_usage(), time.time(), dry=a.dry)
        print(("would do: " if a.dry else "did: ") + str(r.get("why")))
        for p in others:
            r = pace_apply(read_pool_usage(p), time.time(), dry=a.dry, pool=p)
            print(f"pool {p['name']} " + ("would do: " if a.dry else "did: ") + str(r.get("why")) + (f" ({r.get('reason')})" if r.get("why") == "unreadable" else ""))
def cmd_pause(a):
    h, m = a.hhmm.split(":"); n = datetime.datetime.now().astimezone()
    t = n.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    if t <= n: t += datetime.timedelta(days=1)
    # queue-09 (research-12 F16): this is the Claude pool's pause file (Haiku shares it), the same one a Claude usage limit
    # sets. It holds new Claude starts and every Claude agent call of running items (also a Claude reviewer of an OpenCode
    # item) until then; OpenCode starts and calls go on. `bqueue stop` (the STOP file) is the switch that holds every pool.
    # A later pause already set (a usage-limit reset) is kept, so this never shortens it.
    # queue-60: every Claude pool, or with --pool NAME only that one (its own state/pause-until-<name>); one pool reads as before.
    os.makedirs(STATE, exist_ok=True)
    pools = claude_pools()
    want = getattr(a, "pool", "") or ""
    if want:
        pools = [p for p in pools if p["name"] == want]
        if not pools: print(f"no Claude pool named {want} (settings claude_pools: {','.join(p['name'] for p in claude_pools())})"); return 1
    for p in pools:
        name = f"Claude pool {p['name']}" if multi_pool() else "Claude pool"
        cur = pause_until("claude", p)
        if cur > t.timestamp():
            print(f"{name} already paused until", datetime.datetime.fromtimestamp(cur).astimezone().strftime("%F %H:%M %Z"), "(later; kept)"); continue
        open(pause_file("claude", p), "w").write(f"{t.timestamp()}\n")
        print(f"{name} " "paused (no new Claude starts, " "running Claude items wait before their next agent call) until", t.strftime("%F %H:%M %Z"),
              "| OpenCode keeps running; `bqueue stop` holds every pool")
def cmd_stop(a):
    """`bqueue stop [--reason ...] [--ttl-min N]`: JSON STOP metadata. Plain `touch STOP` stays valid."""
    rec = write_stop(reason=getattr(a, "reason", "") or "", ttl_min=getattr(a, "ttl_min", None))
    extra = ""
    if rec.get("reason"): extra += f"; reason: {rec['reason']}"
    if rec.get("ttl_min") is not None: extra += f"; TTL {rec['ttl_min']} min"
    print("STOP set: no new starts; running items finish" + extra)
def cmd_resume(a):
    if os.path.exists(STOPFILE): os.remove(STOPFILE)
    print("STOP removed")
def _runner_pid():
    try: return int(open(P("state", "runner.lock")).read().strip() or "0")
    except Exception: return 0
def cmd_drain_restart(a):
    """`bqueue drain-restart [--max-wait-min 45] [--reason ...] [--wait]`. Writes state/drain-restart; never touches STOP."""
    max_wait = float(getattr(a, "max_wait_min", 45) or 45)
    rec = write_drain_restart(max_wait_min=max_wait, reason=getattr(a, "reason", "") or "")
    print(f"drain-restart requested: no new starts; runner execv-restarts when active workers reach 0 "
          f"(deadline in {max_wait:g} min). STOP is not touched.")
    if not getattr(a, "wait", False): return 0
    pid0 = _runner_pid(); deadline = float(rec["deadline"])
    while True:
        if not drain_requested():
            print("drain-restart complete (sentinel removed)"); return 0
        pid = _runner_pid()
        if pid0 and pid and pid != pid0:
            print(f"drain-restart complete (runner pid {pid0} -> {pid})"); return 0
        if time.time() > deadline:
            msg = f"P0 drain-restart deadline expired while waiting (workers may still be active; reason: {rec.get('reason') or '-'})"
            log(msg); emit_alert("drain-restart-deadline", msg, severity="P0")
            print(msg); return 1
        time.sleep(2)
def cmd_watchdog(a):
    """Cron, every 5 minutes and at boot: start the runner if it is not running while unfinished items wait (audit 2026-12-08:
    a crash or a reboot left the queue idle until someone noticed). Never starts while a valid non-expired STOP exists; never
    adds prompts. P0.4: heartbeat, stall-alert and long STOP escalate through emit_alert even when tmux is alive."""
    try: open(P("state", "watchdog-last"), "w").write(now_s() + "\n")   # heartbeat: shows cron really runs it
    except Exception: pass
    tmux_alive = subprocess.run(TMUX + ["has-session", "-t", "bqueue"], capture_output=True).returncode == 0
    try:   # a runner whose loop stopped beating is alive but doing nothing (never restarted automatically: that would stop running agents)
        age = time.time() - float(open(HEARTBEAT_FILE).read().strip())
        if age > 600 and tmux_alive:
            msg = f"STALL: the runner loop has not completed a pass for {int(age // 60)} min (hung?). Check logs/runner.log; do not restart while agents run."
            open(P("state", "stall-alert"), "w").write(msg + "\n")
            log(f"watchdog: runner loop heartbeat is {int(age // 60)} min old; stall alert written")
            emit_alert("heartbeat", msg, severity="P0")
    except Exception: pass
    stall_path = P("state", "stall-alert")
    try:
        if os.path.exists(stall_path) and time.time() - os.path.getmtime(stall_path) > 600:
            emit_alert("stall-alert-stale", open(stall_path).read().strip() or "stall-alert older than 10 min", severity="P0")
    except Exception as e: log(f"watchdog: stall-alert check failed: {type(e).__name__}: {str(e)[:120]}")
    meta = read_stop_meta()
    if meta and stop_expired(meta):
        try: os.remove(STOPFILE)
        except OSError: pass
        log("STOP TTL expired; resuming"); meta = None
    if meta and meta.get("expires_at") is None:
        mins = float(SETTINGS.get("stop_alert_minutes", 30) or 30)
        if stop_age_seconds(meta) > mins * 60:
            why = meta.get("reason") or ("legacy STOP" if meta.get("legacy") else "no reason")
            emit_alert("stop-held", f"P0 STOP present for {int(stop_age_seconds(meta) // 60)} min without TTL ({why})", severity="P0")
    if drain_requested() and drain_deadline_passed():
        d = read_drain_meta() or {}
        emit_alert("drain-restart-deadline", f"P0 drain-restart deadline expired (reason: {d.get('reason') or '-'})", severity="P0")
    if stop_active(): return
    if tmux_alive: return
    try:
        fh = open(P("state", "runner.lock"), "a"); fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(fh, fcntl.LOCK_UN); fh.close()
    except OSError: return   # a runner holds the lock outside tmux
    if not [it for it in parse_tsv(QUEUE_TSV) if status(it["id"]) not in TERMINAL]: return
    log("watchdog: runner not running while unfinished items wait; starting it"); cmd_start(a)
def cmd_labels(a):
    """Create the merge-signal labels (if missing) and sync every queue item's PR label with its status."""
    ensure_merge_labels()
    items = parse_tsv(QUEUE_TSV)
    owner_of = label_owners(items)   # shared PR: only the row that last worked on it labels it, as in the loop (queue-42)
    for it in items:
        id = it["id"]
        if not sget(id, "pr") or kind_of(it) == "research" or owner_of.get(sget(id, "pr")) != id: continue
        try: res = sync_merge_label(id)
        except Exception as e: res = f"error: {str(e)[:150]}"
        print(f"{id}\t{status(id) or 'queued'}\t{res}\t{sget(id, 'pr')}")
    for url, title in unlabeled_prs(): print(f"UNLABELED\t{url}\t{title}")
def cmd_recheck(a):
    """queue-18 (rev-bq-04 bq4-006): T3, after fixing what kept a PR from green (a host fault, a CI job re-run by hand): remove the
    item's cached CI answers, so the next label sync reads CI on the PR head again and the runner may run the later gates again.
    Nothing is posted to GitHub here; `bqueue labels` syncs the label at once."""
    try: gone = ci_recheck(a.id)
    except ValueError as e: print(f"bqueue recheck: {e}", file=sys.stderr); sys.exit(2)
    if gone is None: print(f"{a.id}: no state folder; nothing to recheck", file=sys.stderr); sys.exit(1)
    print(f"{a.id}: removed {len(gone)} cached CI answer file(s)" + (": " + ", ".join(gone) if gone else ""))
    print(f"{a.id}: the next label sync reads CI on the head again: the runner's resync, or `bqueue labels` at once")
def cmd_rebind(a):
    """queue-40 (rev-fable-mig-14 L4, rev-bq-08 L4): after T3 merged main into a reviewed PR branch, check that the new head is
    only that merge with the PR's own diff unchanged (bqlib/models.py rebind_checks); with --apply, move reviewed-sha, ready-sha and
    fable-reviewed-sha to the head. Dry run by default. Nothing is posted to GitHub here; `bqueue labels` syncs the label."""
    if a.all:   # Master Scaling Plan (22 Dec 2026): every done/done-blocked row whose note is "new commits since the last review"
        res = rebind_all(apply=a.apply, who=a.by or getpass.getuser(), skip_tried=a.skip_tried, include_blocked=not a.done_only)
        for _, _, lines in res: print("\n".join(lines))
        ok = [i for i, rc, _ in res if rc == 0]
        print(f"rebind --all{' --apply' if a.apply else ''}: {len(res)} candidate(s) checked, {len(ok)} passed"
              + (" and moved" if a.apply else " (dry run)") + f", {len(res) - len(ok)} refused")
        return
    if not a.id: print("bqueue rebind: give an item id or --all", file=sys.stderr); sys.exit(2)
    rc, lines = rebind(a.id, apply=a.apply, who=a.by or getpass.getuser())
    print("\n".join(lines))
    if rc: sys.exit(rc)
def cmd_auto_merge_check(a):
    """PR-BQ-C: evaluate open PRs and print ELIGIBLE / DENY(<reason>). Never merges. Works while auto_merge.enabled is false."""
    repo = a.repo or "BLOOM"
    if repo not in REPOS: print(f"unknown repo {repo}"); return 1
    cfg = am_cfg()
    print(f"auto-merge-check {repo}: enabled={cfg['enabled']} (dry-run; nothing is merged)")
    rows = am_check_report(repo)
    if rows is None: print(f"DENY(API_ERROR)\topen PR list for {repo} unknown"); return 1
    if not rows: print("(no open PRs)")
    for _, _, line in rows: print(line)
    return 0
def cmd_codex_usage(a):
    """Master Scaling Plan guardrail input: record the ChatGPT Pro 100 weekly reading (percent used, reset time) in
    state/codex-usage.json; codex_review_overflow reads it. Without arguments: print the last reading."""
    if a.pct is None:
        u = codex_usage_reading()
        print("no reading" if not u else f"Pro 100 week {u['weekly_pct']:.0f}% used, resets "
              + datetime.datetime.fromtimestamp(u["resets_at"]).astimezone().strftime("%F %H:%M %Z") + ", read "
              + datetime.datetime.fromtimestamp(u["at"]).astimezone().strftime("%F %H:%M %Z"))
        return
    try:
        rd = datetime.datetime.fromisoformat(a.resets)
        if rd.tzinfo is None: raise ValueError("no offset")
        reset = rd.timestamp()
    except (TypeError, ValueError): print("bqueue codex-usage: --resets needs an ISO time with its offset", file=sys.stderr); sys.exit(2)
    if not 0 <= a.pct <= 100: print("bqueue codex-usage: pct must be 0-100", file=sys.stderr); sys.exit(2)
    tmp = P("state", "codex-usage.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f: json.dump({"weekly_pct": a.pct, "resets_at": reset, "at": time.time()}, f)
    os.replace(tmp, P("state", "codex-usage.json")); print(f"recorded: Pro 100 week {a.pct:.0f}% used, resets {a.resets}")
def cmd_secret_clear(a):
    """T3, after reading the redacted files of an item blocked with "possible secret in transcript": the hit was a false alarm
    (or the secret has been rotated). Sets the marker aside and gives the item back the outcome it had before the block. The
    item's files are scanned again on the way; a file that still has a hit blocks it again. Nothing is posted to GitHub here."""
    id = a.id; d = P("state", id); mark = os.path.join(d, "secret-hit")
    if not os.path.lexists(mark): print(f"{id}: no secret-hit marker; nothing to clear"); return
    print(f"{id}: recorded hits (time, file, shape):"); print(open(mark, encoding="utf-8", errors="replace").read().rstrip("\n"))
    os.replace(mark, os.path.join(d, "secret-hit.cleared-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")))
    try: o = json.loads(sget(id, "secret-outcome") or "")
    except Exception: o = None
    if status(id) in TERMINAL and isinstance(o, dict) and o.get("status") in TERMINAL:
        why = f" ({a.note.strip()})" if a.note and a.note.strip() else ""
        setstatus(id, o["status"], (str(o.get("note") or "") + f" [secret-hit cleared {now_s()}{why}]").strip())
    log(f"{id}: secret-hit marker cleared by hand; status now '{status(id)}'")
    if os.path.lexists(mark): print(f"{id}: blocked again: a file still has a secret-shaped hit (see logs/runner.log)"); return
    un = sorted({l.split("\t", 1)[1] for l in (sget(id, "secret-unposted") or "").splitlines() if "\t" in l})
    if un: print(f"{id}: these were withheld from GitHub and are still not posted (post by hand if wanted: gh pr comment <pr> --body-file <file>):\n  " + "\n  ".join(un))
    print(f"{id}: status '{status(id)}'. Run `bqueue labels` to sync the PR label.")
def cmd_agent_flags(a):
    """Print, one argument per line, the permission flags a Claude agent of the given role gets (queue-08). For a live check of
    the deny rules after a Claude Code update: mapfile -t F < <(bqueue agent-flags implement); claude -p '<probe>' "${F[@]}"."""
    allow, deny, dirs = claude_perms(a.role, a.id, a.wt, P("reports", datetime.date.today().isoformat(), a.id + ".md"))
    out = ["--permission-mode", "acceptEdits", "--allowedTools"] + allow + ["--disallowedTools"] + deny
    for d in dirs: out += ["--add-dir", d]
    print("\n".join(out))
def cmd_opencode_config(a):
    """Write the OpenCode permission configuration now, exactly as an OpenCode run would, and print where it is (queue-08).
    For the check against the installed OpenCode before the first volume item (HOWTO)."""
    if not SETTINGS.get("opencode_permissions", True): sys.exit("settings opencode_permissions is false: the runner writes no OpenCode configuration")
    why = install_opencode_config(a.wt)
    if why: sys.exit(f"OpenCode permission configuration not in place: {why}")
    print(os.path.join(os.path.dirname(os.path.abspath(a.wt).rstrip("/")), OPENCODE_CONFIG))

# ---------- queue-46 (T3, DECISIONS "CI cuts round 2", 13 Dec 2026, t228u): `bqueue dispatch-full`, the guarded hand dispatch ----------
# T3 dispatches full CI by hand only through this command. It refuses (exit 2, one line why) when a CI run on the PR head already
# passes the full rule (legacy 8/8 or two-tier full, ci_run_full_pass), when a CI run on the head is queued or in progress, or while
# MAIN-RED exists for a PR that is not a main fix (--main-fix). Every gh error refuses (fail closed). Otherwise it sends exactly
# `gh workflow run ci.yml -R <slug> --ref <PR branch>` through sh with its ci_dispatch flag, so gh_dispatch_ok's rules hold. It never
# cancels a run and never calls gh api or gh auth. Home: bqlib/cli.py, not a new bqlib/dispatch.py (T3 t313, 14 Dec 2026, as both
# round-0 reviewers recommended; a new module would also need bqlib/__init__.py ORDER and tests/test_modules.py).
# tests/test_ci_policy.py check 5 allows exactly two dispatch senders (sh with the ci_dispatch flag): ci_dispatch_full_once (the
# runner, queue-30e) and cmd_dispatch_full (this command) (queue-46b, T3 t313).
# queue-46b (round-0 medium): when the PR's queue item has state/<id>/ci-full-at, the merge gate (ci_full_run_state) reads only the
# newest qualifying run since that time. A passing full run the gate does not read then refuses nothing (else the gate waits
# forever and every new full run is refused); the guard refuses only when the gate itself reads "pass". And a dispatch recorded
# in state/<id>/dispatch-<head12> less than DISPATCH_REPEAT_S ago, with no CI run on the head listed since, refuses a repeat.
DISPATCH_REPEAT_S = 600
def dispatch_full_decision(repo, pr, main_fix=False):
    """The decision of `bqueue dispatch-full <repo> <pr>`, read-only: a dict with ok (bool), why (one line) and, as far as it got,
    slug, url, head, branch, cmd (the dispatch command, when ok). Reads the PR (gh pr view) and the CI runs on its head
    (_ci_head_runs: gh run list --commit, gh run view --json jobs). Each run on the head counts, not only the newest one the gate
    reads: a passing full run anywhere on the head means a new full run repeats work (t285). Except (queue-46b) when the PR's queue
    item has state/<id>/ci-full-at: then only the merge gate's own read (ci_full_run_state) reading "pass" refuses, so the gate
    can never wait on a full run the guard refuses. A recorded dispatch under DISPATCH_REPEAT_S old with no run listed since
    refuses a repeat."""
    d = {"ok": False, "why": "", "slug": None, "url": None, "head": None, "branch": None, "cmd": None, "item": None}
    def no(why): d["why"] = why; return d
    if getpass.getuser() == AGENT_USER: return no(f"run as {AGENT_USER}: agents never dispatch a workflow (queue-30e, queue-46)")
    r = REPOS.get(repo)
    if not r or not r.get("slug"): return no(f"unknown repo {repo} (repos.json)")
    slug = d["slug"] = r["slug"]; trunk = r.get("trunk") or "main"
    if main_red() and not main_fix:
        return no(f"main is red (MAIN-RED): no full CI for a PR that is not a main fix; give --main-fix if {slug}#{pr} fixes main (t248)")
    try: v = sh(["gh", "pr", "view", str(pr), "-R", slug, "--json", "number,url,state,headRefName,headRefOid,isCrossRepository"], timeout=60)
    except subprocess.TimeoutExpired: return no(f"gh pr view {slug}#{pr} timed out: refused (fail closed)")
    try: pv = json.loads(v.stdout or "{}") if v.returncode == 0 else None
    except Exception: pv = None
    if not isinstance(pv, dict):
        return no(f"gh pr view {slug}#{pr} failed ({(v.stderr or v.stdout or 'no output').strip()[:120]}): refused (fail closed)")
    head, br = str(pv.get("headRefOid") or ""), str(pv.get("headRefName") or "")
    url = d["url"] = str(pv.get("url") or f"https://github.com/{slug}/pull/{pr}"); d["head"], d["branch"] = head, br
    if pv.get("state") != "OPEN": return no(f"{slug}#{pr} is {pv.get('state') or 'in an unknown state'}, not open")
    if not re.fullmatch(r"[0-9a-f]{40}", head): return no(f"{slug}#{pr}: gh gave no head commit: refused (fail closed)")
    if pv.get("isCrossRepository") is not False: return no(f"{slug}#{pr}: the PR branch is not in {slug} (or gh did not say)")
    cmd = ["gh"] + CI_DISPATCH_WORDS + ["-R", slug, "--ref", br]
    if not br or br == trunk or not gh_dispatch_ok(cmd): return no(f"{slug}#{pr}: the branch {br or '(none)'} is not one ci.yml may be dispatched on (queue-30e)")
    try: got = _ci_head_runs(url, head, None)
    except subprocess.TimeoutExpired: got = None
    if got is None: return no(f"gh run list on {head[:8]} failed: refused (fail closed)")
    runs, run_jobs = got
    id = d["item"] = dispatch_full_item(url)
    if id:   # queue-46b: a dispatch a moment ago that GitHub does not list yet is not repeated
        rec = (sget(id, f"dispatch-{head[:12]}") or "").split("\t")
        t = _ci_ts(rec[0]) if rec and rec[0] else None
        res = rec[2] if len(rec) > 2 else ""
        if t is not None and (res == "ok" or res.startswith("timed out")) and time.time() - t < DISPATCH_REPEAT_S \
                and not any((_ci_ts(x.get("createdAt")) or 0) >= t - 60 for x in runs):
            return no(f"ci.yml was dispatched on {head[:8]} {int(time.time() - t)} s ago (state/{id}/dispatch-{head[:12]}) and GitHub lists "
                      f"no CI run since: wait for it (queue-46b)")
    going = [x for x in runs if (x.get("status") or "") in CI_RUNNING]
    if going:
        x = going[0]
        return no(f"CI run {x.get('databaseId')} on {head[:8]} is {x.get('status')}: wait for it ({len(going)} run(s) queued or in progress)")
    for x in runs:
        try: jobs = run_jobs(x)
        except subprocess.TimeoutExpired: jobs = None
        if jobs is None: return no(f"gh run view {x.get('databaseId')} failed: refused (fail closed)")
        if ci_run_full_pass(jobs):
            words = CI_TIER_FULL_WORDS if ci_run_two_tier(jobs) else "8/8"
            at = sget(id, "ci-full-at") if id else None
            if not at:
                return no(f"CI run {x.get('databaseId')} on {head[:8]} already passed full ({words}): a new full run repeats it (t285)")
            # queue-46b: the item's merge gate reads only the newest qualifying run since ci-full-at; ask it
            try: gate = ci_full_run_state(id, url, head)
            except subprocess.TimeoutExpired: gate = None
            if gate is None: return no(f"the merge gate's CI read of {head[:8]} (item {id}) failed: refused (fail closed)")
            if gate == "pass":
                return no(f"CI run {x.get('databaseId')} on {head[:8]} already passed full ({words}) and the merge gate of item {id} reads "
                          f"a pass: a new full run repeats it (t285)")
            d.update(ok=True, cmd=cmd, why=f"CI run {x.get('databaseId')} on {head[:8]} passed full ({words}), but the merge gate of item {id} "
                     f"(ci-full-at {at}) does not read it ({gate if isinstance(gate, str) else 'failed: ' + ', '.join(gate)}): a new full run "
                     f"is allowed (queue-46b)")
            return d
    d.update(ok=True, cmd=cmd, why=f"no CI run on {head[:8]} passed full and none is queued or in progress ({len(runs)} run(s) read)")
    return d
def dispatch_full_item(url):
    """The queue item a PR belongs to (state/<id>/pr), the row that owns its label when several share it (queue-42), or None."""
    want = (url or "").rstrip("/")
    for u, id in label_owners(parse_tsv(QUEUE_TSV)).items():
        if (u or "").rstrip("/") == want: return id
    return None
def cmd_dispatch_full(a):
    """`bqueue dispatch-full <repo> <pr> [--reason ...] [--main-fix] [--dry-run]` (queue-46). Exit 2 refused, 1 the gh call failed, 0
    dispatched (or, with --dry-run or BQ_DRY=1, would dispatch: nothing is sent)."""
    d = dispatch_full_decision(a.repo, a.pr, main_fix=a.main_fix)
    if not d["ok"]: print(f"refused: {d['why']}"); sys.exit(2)
    if a.dry_run or DRY: print(f"dry run, nothing sent; would run: {' '.join(d['cmd'])} ({d['why']})"); return 0
    reason = " ".join(str(a.reason or "").split()) or "(no reason given)"
    try:
        r = sh(d["cmd"], timeout=60, ci_dispatch=True)
        ok, err = r.returncode == 0, (r.stderr or r.stdout or "").strip()[:160]
        res = "ok" if ok else f"failed: {err or 'gh returned an error'}"
    except subprocess.TimeoutExpired: ok, res = False, "timed out (the run may still have started)"
    id = d.get("item"); when = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if id and (ok or res.startswith("timed out")): sset(id, f"dispatch-{d['head'][:12]}", f"{when}\t{reason}\t{res}")
    log(f"dispatch-full: {d['slug']}#{a.pr} ({d['branch']}, head {d['head'][:8]}){' item ' + id if id else ''}: ci.yml dispatched by hand: {res}; "
        f"reason: {reason}{'; --main-fix' if a.main_fix else ''} (queue-46)")
    if not ok: print(f"failed: {res}"); sys.exit(1)
    print(f"dispatched ci.yml on {d['branch']} (head {d['head'][:8]})" + (f"; recorded in state/{id}/dispatch-{d['head'][:12]}" if id else ""))
    return 0

def verified_lookup(id, wt=None):
    """queue-51: (code, line) for item `id`'s worktree as it is now. 0 `done <folder>` (the runner's published check of exactly this
    clean commit, node and command); 3 `running`/`queued` (the runner's check of it has not finished; a `running` record older than
    the check time-out is left from a runner that died and counts as none); 1 `none: <why>` (no usable result: run the full check
    yourself). Review fix round 2: the check is the head's whatever origin/<trunk> tip it was pinned to when it started (vc_find:
    still on origin/<trunk> and not older than the fork point), so a moved tip does not turn a running or published check into
    `none`; the line names that base. Read-only: computes the inputs the way the runner does and writes nothing, so it also works
    inside the agent sandbox, where state/ is hidden (the worktree then defaults to the item's own under /srv)."""
    it = next((x for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV) if x["id"] == id), None)
    if not it: return 1, f"none: unknown item {id}"
    repo = REPOS.get(it["repo"])
    if not repo: return 1, f"none: unknown repo {it['repo']}"
    trunk = (repo.get("trunk") or "main") if it.get("base") in ("@trunk", "-", "", None) else it["base"]
    wt = os.path.abspath(wt or sget(id, "wt-started") or f"{AGENT_ROOT}/wt/bq-{id}")
    c = vc_cfg()
    inp, why = vc_inputs(it["repo"], wt, trunk, c)
    if not inp: return 1, f"none: {why}; do not start the full check yourself while the verified cache is on; run only the affected tests and typecheck"
    f = vc_find(inp, wt, c)
    key, base, s = (f["key"], f["base"], f["status"]) if f else (inp["key"], inp["base"], {})
    d = vc_dir(inp["repo"], key, c["root"])
    now = "" if base == inp["base"] else f", now {inp['base'][:12]}"
    ran = f" checked as commit {f['ran']}, same tree and history," if f and f.get("ran") else ""
    tail = (f"(commit {inp['head']},{ran} tree {inp['tree'][:12]}, base BARK_BASE_REF=BARK_COMMIT_SCOPE_BASE={base} = origin/{inp['trunk']} "
            f"when the check started{now}, node {inp['node']}, key {key[:12]}; holds while HEAD prints this commit and the tree is clean)")
    if f and f["state"] == "done":
        try: rc = open(os.path.join(d, "exit-code"), encoding="utf-8").read().strip()
        except OSError: rc = "?"
        return 0, f"done {d} check exit code {rc}: read check.txt, exit-code and gate-summary.json there {tail}"
    if f and f["state"] == "pending": return 3, f"{s['state']} {d} since {s.get('at', '?')} {tail}"
    if f and f["state"] == "stale":
        return 1, f"none: the runner's {s['state']} record from {s.get('at', '?')} is stale (its runner is gone); do not start the full check yourself while the verified cache is on; run only the affected tests and typecheck {tail}"
    if f and f["state"] == "ended":
        return 1, f"none: the runner's check for this commit ended without a usable result ({s.get('why') or s.get('state')}); do not start the full check yourself while the verified cache is on; run only the affected tests and typecheck {tail}"
    return 1, f"none: the runner has no check for this commit yet {tail}"
def cmd_verified(a):
    """`bqueue verified <id> [--wt PATH] [--wait S]`: prints the status and folder of the runner's check for the item's current
    HEAD (verified_lookup). --wait S: while it is queued or running, and for up to settle_s + two polls when the runner has not
    picked up a fresh commit yet, look again every 20 s for at most S seconds. Exit code 0 done, 1 none, 3 still running."""
    end = time.time() + max(0, a.wait); c = vc_cfg(); grace = time.time() + c["settle_s"] + 2 * c["poll_s"] + 30
    while True:
        code, line = verified_lookup(a.id, a.wt)
        pending = code == 1 and "has no check for this commit yet" in line and time.time() < grace
        if not (code == 3 or pending) or time.time() >= end: break
        time.sleep(min(20, max(1, end - time.time())))
    print(line); sys.exit(code)

def cmd_cache_refresh(a):
    """`bqueue cache-refresh [--repo R]` (PR-BQ-B): bring the build cache up to date with the trunk tip: golden node_modules and npm cache
    for its lockfile, a dist/ seed for its commit. Run it as the runner's user (it needs sudo), by hand or from a timer. It works while
    build_cache.enabled is false. Exit code 0 when everything asked for is there, 1 otherwise; the runs then stay cold."""
    v = vc_cfg(); node = vc_node_major(v); code = 0
    path = ":".join(([os.path.dirname(v["node"])] if v["node"] else []) + [VC_NODE_PATH])
    for repo in ([a.repo] if a.repo else bc_cfg()["repos"]):
        rc = v["repos"].get(repo) or {}
        ok, lines = bc_refresh(repo, node, path, rc.get("build"), (rc.get("summary"),))
        print("\n".join(lines)); code = code or (0 if ok else 1)
    sys.exit(code)

# ---------- queue-50 (T3 t321, load t320): the trunk baseline on demand ----------
# `bqueue baseline-request` is the reviewer's side of the on-demand trunk baseline (bqlib/agents.py, "trunk baseline on demand"):
# called only after a gate failed on the reviewer's branch, to tell "already red on the trunk" from "this branch broke it". It works
# inside the agent sandbox: it writes one file to the request inbox (reports/, the folder agent units may write) and otherwise only
# reads the runner's baseline root. `bqueue baseline-plan` is read-only: what the next pass would start next, and why.
def tb_done_line(repo, sha, c):
    return (f"done {tb_dir(repo, sha, c['root'])}: trunk {repo} at {sha}; compare against protected.txt, check-from-audit-status.txt "
            "and exit-codes.json there")
def tb_mins(s): return max(1, -(-int(s) // 60))
def baseline_lookup(repo, sha, accept_newer=False, c=None, now=None):
    """(code, line) for a trunk baseline request, read-only: 0 `done <folder>`; 3 `pending ...` with the position and the ETA;
    1 `none: <why>` (run the trunk checks yourself). Exact SHA: the folder of another SHA is given only with accept_newer, when
    the runner dropped this request for a newer trunk SHA (queue.json `dropped`), and the line then names both SHAs."""
    c = c or tb_cfg(); now = now or time.time()
    if not TB_REPO_RE.fullmatch(str(repo)) or repo not in REPOS: return 1, f"none: unknown repo {str(repo)[:40]!r}"
    if not TB_SHA_RE.fullmatch(str(sha)): return 1, f"none: {str(sha)[:60]!r} is not a full 40-hex SHA (take `git rev-parse origin/<trunk>`)"
    if tb_ready(repo, sha, c["root"]): return 0, tb_done_line(repo, sha, c)
    fall = "; run the trunk checks yourself"
    if not c["enabled"]: return 1, "none: the trunk baseline is off (trunk_baseline.enabled)" + fall
    if repo not in c["repos"]: return 1, f"none: {repo} has no trunk baseline (trunk_baseline.repos)" + fall
    if c["mode"] == "every-sha":
        return 1, f"none: mode every-sha runs only each new trunk tip and it takes no request; {sha[:12]} has no `done`" + fall
    q = tb_queue_load(repo, c["root"]); eta = q["eta_s"] or c["eta_default_s"]
    target = (tb_drop_target(repo, q, sha, c, now) if accept_newer else None) or sha   # a stand-in that cannot answer: sha itself
    stand = f" (newer trunk SHA {target}, standing in for the requested {sha} because you passed --accept-newer: compare against {target[:12]}, not {sha[:12]})" if target != sha else ""
    if target != sha and tb_ready(repo, target, c["root"]): return 0, tb_done_line(repo, target, c) + stand
    e = q["ended"].get(target)
    if tb_final(e, c["request_ttl_s"], now):
        return 1, f"none: the runner's baseline of {repo} at {target[:12]} ended {e.get('outcome')}: {e.get('why', '')}{stand}" + fall
    run = q["running"]; left = max(60, eta - (now - run["since"])) if run else 0
    if run and run["sha"] == target:
        return 3, f"pending {repo} {target}: running since {time.strftime('%H:%M', time.localtime(run['since']))}; ETA ~{tb_mins(left)} min{stand}"
    ids = [p["sha"] for p in q["pending"]]
    if target in ids:
        i = ids.index(target)
        return 3, (f"pending {repo} {target}: position {i + 1} of {len(ids)} (newest trunk SHA first)"
                   + (f", after the run of {run['sha'][:12]}" if run else "") + f"; ETA ~{tb_mins(left + (i + 1) * eta)} min{stand}")
    return 3, (f"pending {repo} {target}: request written, not read by the runner yet (it reads requests every {c['request_poll_seconds']} s); "
               f"ETA ~{tb_mins(left + eta)} min if no newer trunk SHA is requested meanwhile{stand}")
def cmd_baseline_request(a):
    """`bqueue baseline-request <repo> <sha> --gate G [--accept-newer] [--by ID] [--wait S]`: ask for the trunk baseline of exactly
    `sha` (call it only after gate G failed on your branch), then wait while it is pending, looking every 20 s for at most S s
    (default trunk_baseline.wait_s 300, at most wait_max_s 1800). Prints one line; exit code 0 done, 3 pending, 1 none, 2 usage."""
    c = tb_cfg(); sha = str(a.sha).strip()
    by = tb_slug(a.by or os.environ.get("BQ_ITEM") or getpass.getuser(), 80); gate = tb_slug(a.gate)
    if not TB_ID_RE.fullmatch(by) or not gate:
        print("usage: --gate names the gate that failed on your branch (e.g. --gate 11 or --gate commit-scope); --by is a plain id"); sys.exit(2)
    code, line = baseline_lookup(a.repo, sha, a.accept_newer, c)
    if code == 3:   # done (0) and none (1) are answers a request cannot change: no request is written for them
        try: tb_request_write(a.repo, sha, by, a.accept_newer, gate, c)
        except (OSError, ValueError) as e:
            print(f"none: the request could not be written to {c['request_dir']} ({type(e).__name__}); run the trunk checks yourself"); sys.exit(1)
        end = time.time() + min(max(0, c["wait_s"] if a.wait is None else a.wait), c["wait_max_s"])
        while True:
            code, line = baseline_lookup(a.repo, sha, a.accept_newer, c)
            if code != 3 or time.time() >= end: break
            time.sleep(min(20, max(1, end - time.time())))
    print(line); sys.exit(code)
def cmd_baseline_plan(a):
    """`bqueue baseline-plan`: read-only (no fetch, no delete, no write). The mode, the inbox, each repo's queue as the runner last
    ordered it, and what the next pass would start: on-demand starts nothing without a request."""
    c = tb_cfg(); print(tb_status_line())
    try: names = sorted(n for n in os.listdir(c["request_dir"]) if not n.startswith("."))
    except OSError: names = []
    reqs = [m for m in map(TB_REQ_RE.fullmatch, names) if m]
    print(f"inbox {c['request_dir']}: {len(reqs)} request(s)" + (f", {len(names) - len(reqs)} other name(s) (the runner removes them unread)" if len(names) > len(reqs) else ""))
    for m in reqs: print(f"  {m['repo']} {m['sha'][:12]} by {m['by']} ({m['accept']}, gate {m['gate']})")
    for repo in c["repos"]:
        if not TB_REPO_RE.fullmatch(str(repo)): continue
        q = tb_queue_load(repo, c["root"]); mine = [m for m in reqs if m["repo"] == repo]
        if not c["enabled"]: nxt = "nothing (trunk_baseline.enabled is off)"
        elif c["mode"] == "every-sha": nxt = "the trunk tip after a fetch, when it has no `done` (mode every-sha)"
        elif q["running"]: nxt = f"nothing new: {q['running']['sha'][:12]} is running"
        elif q["pending"]: nxt = f"{q['pending'][0]['sha'][:12]} for {', '.join(q['pending'][0]['by'])} (the newest pending SHA, as last ordered)"
        elif mine: nxt = f"the newest of {len(mine)} inbox request(s), once the runner reads them"
        else: nxt = "nothing: no request (mode on-demand starts no baseline without one)"
        print(f"{repo}: {len(q['pending'])} pending, {len(q['dropped'])} dropped for a newer SHA, {len(q['ended'])} ended; next start: {nxt}")
        for p in q["pending"]: print(f"  pending {p['sha'][:12]} by {', '.join(p['by'])} ({'exact' if p['exact'] else 'newer accepted'}; gates {', '.join(p['gates'])})")
    return 0

# ---------- queue-57 (T3 audit, 16 Dec 2026): `bqueue stages`, the daily report of stage times and cost ----------
# On 16 Dec T3 timed each item's stages by hand from logs/runner.log and costs/all.tsv. This command does that audit for any day.
# So the 10x time-per-item target is tracked with real numbers. Read-only: it opens files for reading only. It writes no state and
# no log line. It calls no gh, uses no network and starts no process. Home: bqlib/cli.py, not a new bqlib/stagereport.py, as T3
# decided for queue-46 (t313 on 14 Dec 2026). A new module would also need bqlib/__init__.py ORDER, tests/test_modules.py and
# docs/bqueue-modules.md. The exact lines each stage reads: docs/howto.d/queue-57-stage-cost-report.md.
STAGE_KEYS = ("lane_wait", "implement", "review_until_clean", "ci_wait", "ready_merged")
STAGE_LABELS = {"lane_wait": "lane wait", "implement": "implement", "review_until_clean": "review until clean", "ci_wait": "CI wait",
                "ready_merged": "ready -> merged"}
STAGE_COST_KEYS = ("implement", "review", "review-r", "fix", "other")
# log() writes "YYYY-MM-DD HH:MM:SS <zone> <message>" (%F %T %Z, the host's local time); a boundary line is "<id>: <message>"
STAGE_HEAD_RE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{2}:[0-9]{2}:[0-9]{2}) (\S*) ([A-Za-z0-9][A-Za-z0-9._-]*): (.*)")
# The runner.log lines that mark a stage boundary, by kind (each one is "<id>: <message>"; the pattern matches the message)
STAGE_LINES = (("waiting", r"waiting - "), ("queued", r"queued by bqueue (?:add|release|auto-refill)$"), ("claim", r"claimed and started(?: |$)"),
               ("pr", r"draft PR \S"), ("fix", r"fix round [0-9]+ of [0-9]+(?: |$)"), ("ready", r"merge label -> ready-to-merge on \S"),
               ("marked", r"PR marked ready for review(?: |$)"))
STAGE_MSG_RE = re.compile("|".join(f"(?P<{k}>{p})" for k, p in STAGE_LINES))
STAGE_ZONES = {"UTC": 0, "GMT": 0, "Z": 0, "CET": 3600, "CEST": 7200}
STAGE_MAX_COST = decimal.Decimal(10) ** 9   # a cost_usd of a billion or more is no cost of a session: unreadable
def stage_epoch(day, hms, zone):
    """Epoch seconds of a runner.log time, or None when the date or time is not a real one: the line is then skipped, never guessed.
    log() writes the host's local time and its zone name (%Z). CET, CEST, UTC, GMT and +HH[MM] have fixed offsets, so a stage
    across a clock change keeps its true length; another name is read in the host's own zone, the one log() wrote."""
    try: wall = datetime.datetime.strptime(f"{day} {hms}", "%Y-%m-%d %H:%M:%S")
    except ValueError: return None
    off = STAGE_ZONES.get(zone)
    m = re.fullmatch(r"([+-])([0-9]{2}):?([0-9]{2})?", zone)
    if off is None and m: off = (1 if m.group(1) == "+" else -1) * (int(m.group(2)) * 3600 + int(m.group(3) or 0) * 60)
    if off is not None: return calendar.timegm(wall.timetuple()) - off
    dst = 0 if zone == time.tzname[0] else 1 if zone == time.tzname[1] else -1
    try: return int(time.mktime(wall.timetuple()[:8] + (dst,)))
    except (OverflowError, ValueError): return None
def stage_log_files():
    """The files to read: logs/runner.log and the old copies rotate_log keeps (runner.log.1 is the newest of those), oldest
    first. No other file in logs/ is read: not runner.log.lock, not runner-tmux.log (a copy of the runner's output), nor the
    folders per item."""
    try: names = os.listdir(P("logs"))
    except OSError: return []
    old = sorted((int(m.group(1)), n) for n in names for m in [re.fullmatch(r"runner\.log\.([0-9]+)", n)] if m)
    return [P("logs", n) for _, n in reversed(old)] + ([P("logs", "runner.log")] if "runner.log" in names else [])
def stage_events(paths):
    """The runner.log lines that mark a stage boundary (STAGE_MSG_RE), per item id: {id: [(epoch, line number, kind, local
    time)]}, and the number of such lines whose time is not a real one (skipped). Kinds: waiting, queued, claim, pr, fix, ready,
    marked. The line number runs on across the files, oldest first, so it orders two lines of the same second."""
    ev, bad, n = {}, 0, 0
    for path in paths:
        try: f = open(path, encoding="utf-8", errors="replace")
        except OSError: continue
        with f:
            for line in f:
                n += 1
                h = STAGE_HEAD_RE.match(line)
                k = STAGE_MSG_RE.match(h.group(5)) if h else None
                if not k: continue
                t = stage_epoch(h.group(1), h.group(2), h.group(3))
                if t is None: bad += 1; continue
                ev.setdefault(h.group(4), []).append((t, n, k.lastgroup, f"{h.group(1)} {h.group(2)}"))
    return ev, bad
def stage_bounds(evs, merged=None):
    """{stage key: (start, end)} for one item; start and end are (epoch, line number, kind, local time) points, and a stage
    with a missing start or end is left out. merged is the item's (epoch, local time) from stage_merged_at, or None.
    The claim is the first "claimed and started" line: a resumed or retried item has more than one, and the first counts.
    Lane wait runs from the first "waiting - " or "queued by bqueue add|release|auto-refill" line before the claim up to the claim.
    Implement runs from the claim to the first "draft PR" line. Review until clean runs from that line to the clean line.
    That is the first "merge label -> ready-to-merge" or "PR marked ready for review" line after the last "fix round N of M"
    line, or after the draft PR line when no fix round ran, or after the claim with neither. CI wait runs from the clean line
    to the first "merge label -> ready-to-merge" line at or after it, so it is 0 when they are one line. Ready -> merged runs
    from that ready line to merged."""
    pts = sorted(evs)
    def first(kinds, after=None, same=False):
        return next((p for p in pts if p[2] in kinds and (after is None or p[:2] > after[:2] or (same and p[:2] == after[:2]))), None)
    claim = first(("claim",))
    wait = next((p for p in pts if p[2] in ("waiting", "queued") and p[:2] < claim[:2]), None) if claim else None
    pr = first(("pr",)); fixes = [p for p in pts if p[2] == "fix"]
    anchor = max([p for p in (pr, fixes[-1] if fixes else None) if p], default=None) or claim
    clean = first(("ready", "marked"), anchor)
    ready = first(("ready",), clean, same=True) if clean else None
    done = (merged[0], 0, "merged", merged[1]) if merged else None
    pairs = (("lane_wait", wait, claim), ("implement", claim, pr), ("review_until_clean", pr, clean), ("ci_wait", clean, ready),
             ("ready_merged", ready, done))
    return {k: (a, b) for k, a, b in pairs if a and b}
def stage_merged_at(id):
    """state/<id>/pr-closed-at as (epoch, local time), or None. It holds GitHub's closedAt; prune_worktrees writes it once the PR
    is merged or closed (the runner logs no merge line). A value with no zone is not used. Read-only (sget); an id that is not a
    plain name is never looked up."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", id) or ".." in id: return None
    try: t = datetime.datetime.fromisoformat((sget(id, "pr-closed-at") or "").replace("Z", "+00:00"))
    except ValueError: return None
    if t.tzinfo is None: return None
    e = int(t.timestamp())
    return e, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e))
def stage_in_window(when, day, since):
    """True for a local time "YYYY-MM-DD HH:MM..." on `day`, at `since` (HH:MM) or later. A None `since` means 00:00."""
    return when[:10] == day and when[11:16] >= (since or "00:00")
def stage_stats(secs):
    """n, median, p90 and max of a list of seconds. p90 is the nearest rank: the value at rank ceil(0.9 n) of the sorted list,
    worked out in integers, so no float rounding can move the rank. The median of an even count is the mean of the two middle
    values."""
    v = sorted(secs); n = len(v)
    if not n: return {"n": 0, "median_s": None, "p90_s": None, "max_s": None}
    mid = v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2
    return {"n": n, "median_s": int(mid) if mid == int(mid) else mid, "p90_s": v[(90 * n + 99) // 100 - 1], "max_s": v[-1]}
def stage_tenths(x):
    """A number of at least 0 as text, rounded half up to one decimal, exactly (with Fraction). Float formatting rounds the
    binary value instead: 87 s is 1.45 min, and f"{87 / 60:.1f}" prints it as 1.4."""
    t = int(fractions.Fraction(x) * 10 + fractions.Fraction(1, 2))
    return f"{t // 10}.{t % 10}"
def stage_min(s):
    """Seconds as minutes with one decimal (stage_tenths); None for no value."""
    return None if s is None else stage_tenths(fractions.Fraction(s) / 60)
def stage_cost_key(phase):
    """The cost stage of a costs/all.tsv phase (run_agent's tag): implement; review is reviewer 1 (review<N>, and review<N>b, its
    verdict retry); review-r is reviewer 2 or later (review<N>-r<M>[b]); fix is fix<N>. Any other tag (research, or an unknown
    one) is other, so the stages always add up to the total."""
    if phase == "implement": return "implement"
    if re.fullmatch(r"review[0-9]+b?", phase): return "review"
    if re.fullmatch(r"review[0-9]+-r[0-9]+b?", phase): return "review-r"
    return "fix" if re.fullmatch(r"fix[0-9]+", phase) else "other"
def stage_cost_value(text):
    """cost_usd as an exact Decimal, or None: no cost reported (OpenCode reports none), or not a finite amount from 0 up to a
    billion with at most 30 decimals. The caller counts a None as unpriced, never as $0."""
    try: d = decimal.Decimal(str(text).strip())
    except (decimal.InvalidOperation, ValueError): return None
    return d if d.is_finite() and 0 <= d < STAGE_MAX_COST and d.as_tuple().exponent >= -30 else None
def stage_costs(rows, day, since):
    """The cost half of the report from costs/all.tsv rows (read_costs) whose time is in the window: (total, {cost stage: totals
    with "efforts": {effort: totals}}, rows with an unreadable cost_usd, rows with an unreadable time). Totals: the runs, the
    unpriced runs and the exact Decimal sum of cost_usd. A row whose time cannot be read is on no day, so it is only counted."""
    zero = lambda: {"runs": 0, "unpriced": 0, "cost": decimal.Decimal(0)}
    tot, per, bad_cost, bad_time = zero(), {k: dict(zero(), efforts={}) for k in STAGE_COST_KEYS}, 0, 0
    # 60 digits hold every sum of the amounts stage_cost_value accepts, exactly. Inexact fails closed if one ever would not.
    with decimal.localcontext(decimal.Context(prec=60, traps=[decimal.Inexact, decimal.InvalidOperation])):
        for r in rows:
            when = str(r.get("time") or "")
            if not re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}", when): bad_time += 1; continue
            if not stage_in_window(when, day, since): continue
            raw = str(r.get("cost_usd") or "").strip(); c = stage_cost_value(raw)
            if c is None and raw: bad_cost += 1
            s = per[stage_cost_key(str(r.get("phase") or "").strip())]
            e = s["efforts"].setdefault(str(r.get("effort") or "").strip() or "(none)", zero())
            for t in (tot, s, e):
                t["runs"] += 1
                if c is None: t["unpriced"] += 1
                else: t["cost"] += c
    return tot, per, bad_cost, bad_time
def stage_money(t, total):
    """A cost entry for the report: runs, unpriced, cost_usd (the exact sum as a string) and its share of the total in percent,
    rounded half up to 0.1 from the exact quotient (None while nothing is priced)."""
    share = stage_tenths(fractions.Fraction(t["cost"]) * 100 / fractions.Fraction(total)) if total > 0 else None
    return {"runs": t["runs"], "unpriced": t["unpriced"], "cost_usd": format(t["cost"], "f"), "share_pct": share}
def stage_report(day, since=None):
    """The `bqueue stages` report as a dict: what --json prints and stage_text renders. It reads logs/runner.log, its rotated
    copies, state/<id>/pr-closed-at and costs/all.tsv, and it writes nothing. A stage counts on the day its end falls in, from
    `since` on. So each stage counts once, on one day. Its start may be on an earlier day, as far back as the kept logs reach.
    An item with a missing stage counts only in the stages it has. A stage that would end before it starts is not counted;
    it is listed under skipped."""
    paths = stage_log_files()
    ev, bad_lines = stage_events(paths)
    per, items, skipped = {k: [] for k in STAGE_KEYS}, {}, []
    for id in sorted(ev):
        for k, (a, b) in stage_bounds(ev[id], stage_merged_at(id)).items():
            if not stage_in_window(b[3], day, since): continue
            s = b[0] - a[0]
            if s < 0: skipped.append({"item": id, "stage": k, "seconds": s}); continue
            per[k].append(s); items.setdefault(id, {})[k] = s
    stages = []
    for k in STAGE_KEYS:
        st = stage_stats(per[k])
        st.update({f"{x}_min": None if st[f"{x}_s"] is None else float(stage_min(st[f"{x}_s"])) for x in ("median", "p90", "max")})
        stages.append(dict(stage=k, label=STAGE_LABELS[k], **st))
    tot, cst, bad_cost, bad_time = stage_costs(read_costs(), day, since)
    costs = dict(file=relhome(P("costs", "all.tsv")), unreadable_cost=bad_cost, unreadable_time=bad_time, **stage_money(tot, tot["cost"]))
    costs["stages"] = []
    for k in STAGE_COST_KEYS:   # effort rows: the dearest first, then by name
        eff = sorted(cst[k]["efforts"].items(), key=lambda kv: (-kv[1]["cost"], kv[0]))
        costs["stages"].append(dict(stage=k, **stage_money(cst[k], tot["cost"]), efforts=[dict(effort=e, **stage_money(t, tot["cost"])) for e, t in eff]))
    ranked = sorted(items.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    return {"day": day, "since": since or "00:00", "logs": [relhome(p) for p in paths], "unreadable_log_times": bad_lines,
            "stages": stages, "skipped": skipped, "costs": costs,
            "items": [{"item": id, "total_s": sum(v.values()), "stages_s": {k: v.get(k) for k in STAGE_KEYS}} for id, v in ranked]}
def stage_text(r):
    """The report as text: stage times, cost per stage and the 5 slowest items, in tab-separated columns (as `bqueue costs`)."""
    mins = lambda s: stage_min(s) or "-"
    pct = lambda x: "-" if x is None else x + "%"
    cents = lambda x: str(decimal.Decimal(x).quantize(decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP))
    c = r["costs"]
    L = [f"# bqueue stages: {r['day']} from {r['since']} (read-only)", "",
         "A stage counts on the day it ends, from the --since time on. Its start may be on an earlier day.",
         f"Read: {', '.join(r['logs']) or 'no logs/runner.log'}; state/<id>/pr-closed-at; {c['file']}.", "",
         "## Stage times in minutes (p90: nearest rank)", "", "stage\tn\tmedian\tp90\tmax"]
    L += [f"{s['label']}\t{s['n']}\t{mins(s['median_s'])}\t{mins(s['p90_s'])}\t{mins(s['max_s'])}" for s in r["stages"]]
    for x in r["skipped"]:
        L.append(f"skipped: {x['item']} {STAGE_LABELS[x['stage']]} ends {-x['seconds']} s before its start")
    if r["unreadable_log_times"]: L.append(f"not read: {r['unreadable_log_times']} runner.log boundary line(s) with an impossible time")
    L += ["", "## Cost per stage (costs/all.tsv): runs and summed cost_usd, split by effort; the share of the total", "",
          "stage\teffort\truns\tunpriced\tcost_usd\tshare"]
    for s in c["stages"]:
        if s["stage"] == "other" and not s["runs"]: continue
        L.append(f"{s['stage']}\tall\t{s['runs']}\t{s['unpriced']}\t{cents(s['cost_usd'])}\t{pct(s['share_pct'])}")
        L += [f"{s['stage']}\t{e['effort']}\t{e['runs']}\t{e['unpriced']}\t{cents(e['cost_usd'])}\t{pct(e['share_pct'])}" for e in s["efforts"]]
    L.append(f"total\tall\t{c['runs']}\t{c['unpriced']}\t{cents(c['cost_usd'])}\t{pct(c['share_pct'])}")
    if c["unpriced"]: L.append(f"unpriced: {c['unpriced']} run(s) with no cost_usd, never counted as $0")
    if c["unreadable_cost"]: L.append(f"of those, {c['unreadable_cost']} have a cost_usd that is not an amount")
    if c["unreadable_time"]: L.append(f"not read: {c['unreadable_time']} cost row(s) with no readable time, counted over the whole file")
    L += ["", "## The 5 slowest items (minutes per stage counted above)", "",
          "item\t" + "\t".join(STAGE_LABELS[k] for k in STAGE_KEYS) + "\ttotal minutes"]
    L += [f"{x['item']}\t" + "\t".join(mins(x["stages_s"][k]) for k in STAGE_KEYS) + f"\t{mins(x['total_s'])}" for x in r["items"][:5]]
    if not r["items"]: L.append("- none: no stage ended in this window")
    return "\n".join(L)
def cmd_stages(a):
    """`bqueue stages [--day YYYY-MM-DD] [--since HH:MM] [--json]` (queue-57), read-only: prints stage_report as text or as JSON."""
    r = stage_report(a.day or datetime.date.today().isoformat(), a.since)
    print(json.dumps(r, indent=1, allow_nan=False) if a.json else stage_text(r))
def stage_day_arg(s):
    """--day: a real calendar date written YYYY-MM-DD; anything else is refused (argparse exits 2)."""
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s): return datetime.date.fromisoformat(s).isoformat()
    except ValueError: pass
    raise argparse.ArgumentTypeError(f"not a date YYYY-MM-DD: {s!r}")
def stage_since_arg(s):
    """--since: HH:MM on the 24-hour clock, 00:00 to 23:59; anything else is refused (argparse exits 2)."""
    m = re.fullmatch(r"([0-9]{2}):([0-9]{2})", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60: return s
    raise argparse.ArgumentTypeError(f"not a time HH:MM: {s!r}")

def main():
    ap = argparse.ArgumentParser(prog="bqueue"); sp = ap.add_subparsers(dest="c", required=True)
    s = sp.add_parser("add"); s.add_argument("tsv"); s.add_argument("--hold", action="store_true")
    s.add_argument("--plan-override", default=None, metavar="REASON", help="add rows the planning gate refuses; the reason is logged (queue-29)")
    s.set_defaults(f=cmd_add)
    s = sp.add_parser("plan-check", help="planning gate, read-only: hubs, runnable overlaps, unexplained directory areas, shared-file depends (queue-29)")
    s.add_argument("--n", type=int, default=None, help="max queued items one blocker may hold (default settings plan_max_fan_in, 3)")
    s.add_argument("--json", action="store_true"); s.add_argument("--offline", action="store_true", help="read no PR list and ask GitHub nothing")
    s.set_defaults(f=cmd_plan_check)
    s = sp.add_parser("release"); s.add_argument("ids", nargs="*"); s.add_argument("--all", action="store_true"); s.add_argument("--group", action="append")
    s.add_argument("--plan-override", default=None, metavar="REASON", help="release rows the planning gate refuses; the reason is logged (queue-29b)")
    s.set_defaults(f=cmd_release)
    sp.add_parser("auto-refill", help="read-only (queue-61): auto-refill settings, today's count and what each approved plan would add").set_defaults(f=cmd_auto_refill)
    sp.add_parser("start").set_defaults(f=cmd_start); sp.add_parser("run").set_defaults(f=lambda a: run_loop())
    sp.add_parser("status").set_defaults(f=cmd_status)
    s = sp.add_parser("costs", help="per-item and per-pool totals of costs/all.tsv"); s.add_argument("--item"); s.add_argument("--since", help="YYYY-MM-DD")
    s.set_defaults(f=cmd_costs)
    s = sp.add_parser("stages", help="read-only (queue-57): per-stage median/p90/max minutes from logs/runner.log, cost per stage from "
                                     "costs/all.tsv and the 5 slowest items, for one day")
    s.add_argument("--day", type=stage_day_arg, default=None, help="YYYY-MM-DD (default: today, the host's local date)")
    s.add_argument("--since", type=stage_since_arg, default=None, help="HH:MM: only stages and cost rows from this time of the day on")
    s.add_argument("--json", action="store_true", help="the report as JSON (costs as exact decimal strings; all times in seconds)")
    s.set_defaults(f=cmd_stages)
    sp.add_parser("labels").set_defaults(f=cmd_labels)
    s = sp.add_parser("ci-load", help="CI load from gh run list (no gh api): runs per hour, queued, duplicates, superseded heads, queue wait")
    s.add_argument("--hours", type=float, default=6); s.add_argument("--repo", default="BLOOM"); s.add_argument("--write", action="store_true", help="also write reports/<date>/ci-load.md")
    s.add_argument("--limit", type=int, default=400, help="runs read from gh run list"); s.add_argument("--max-views", type=int, default=150, help="gh run view calls for job times")
    s.set_defaults(f=cmd_ci_load)
    s = sp.add_parser("dispatch-full", help="T3's only way to dispatch full CI by hand (queue-46): refused when a run on the head passed full or is still going, or MAIN-RED")
    s.add_argument("repo"); s.add_argument("pr", type=int); s.add_argument("--reason", default="", help="why (written to runner.log and state/<id>/dispatch-<head12>)")
    s.add_argument("--main-fix", action="store_true", help="the PR fixes main: allowed while MAIN-RED exists")
    s.add_argument("--dry-run", action="store_true", help="print the decision only; dispatch nothing"); s.set_defaults(f=cmd_dispatch_full)
    sp.add_parser("health").set_defaults(f=cmd_health)
    s = sp.add_parser("pace", help="usage pacer (queue-21): bounds, lanes, last-day boost; --dry prints the next step, --step takes it")
    s.add_argument("--dry", action="store_true"); s.add_argument("--step", action="store_true"); s.set_defaults(f=cmd_pace)
    sp.add_parser("watchdog").set_defaults(f=cmd_watchdog)
    s = sp.add_parser("bloom-subjects", help="after the bark-recon import: BLOOM rows docs(<id>) -> ci(<id>) (dry run unless --apply)")
    s.add_argument("--apply", action="store_true"); s.set_defaults(f=cmd_bloom_subjects)
    s = sp.add_parser("stop", help="hold every pool (STOP file); --reason and optional --ttl-min write JSON metadata")
    s.add_argument("--reason", default="", help="why starts are held"); s.add_argument("--ttl-min", type=float, default=None, dest="ttl_min",
                   help="minutes until STOP expires and starts resume automatically")
    s.set_defaults(f=cmd_stop)
    sp.add_parser("resume").set_defaults(f=cmd_resume)
    s = sp.add_parser("drain-restart", help="drain active workers then execv-restart the runner; never touches STOP")
    s.add_argument("--max-wait-min", type=float, default=45, dest="max_wait_min", help="deadline minutes (default 45); expiry alerts, does not kill workers")
    s.add_argument("--reason", default="", help="why the restart was requested")
    s.add_argument("--wait", action="store_true", help="poll until the sentinel is removed or the runner PID changes, or the deadline expires")
    s.set_defaults(f=cmd_drain_restart)
    s = sp.add_parser("pause", help="Claude pool only (Haiku included); OpenCode keeps running; `stop` holds everything"); s.add_argument("hhmm"); s.set_defaults(f=cmd_pause)
    s.add_argument("--pool", default="", help="queue-60: pause only this Claude pool (settings claude_pools name); default: every Claude pool")
    s = sp.add_parser("retry", help="queue a failed or no-changes item again (owner Q3 8 Dec 2026); branch and PR are kept")
    s.add_argument("id"); s.add_argument("--by", default="", help="who asked (default: the login)"); s.add_argument("--note", default="", help="why")
    s.set_defaults(f=cmd_retry)
    s = sp.add_parser("worktrees", help="worktree prune plan; --apply removes the clean ones that are due")
    s.add_argument("--apply", action="store_true"); s.add_argument("--all", action="store_true", help="also list worktrees kept for a plain reason")
    s.set_defaults(f=cmd_worktrees)
    s = sp.add_parser("verified", help="the runner's one full check for the item's current HEAD (queue-51): done <folder> / running / none; read-only")
    s.add_argument("id"); s.add_argument("--wt", default=None, help="worktree (default: the item's)")
    s.add_argument("--wait", type=int, default=0, help="seconds to wait while the runner's check is queued or running"); s.set_defaults(f=cmd_verified)
    s = sp.add_parser("cache-refresh", help="PR-BQ-B: build or renew the read-only build cache (node_modules, npm cache, dist/ seed) for the trunk tip; needs sudo")
    s.add_argument("--repo", default="", help="one repo (default: settings build_cache.repos)"); s.set_defaults(f=cmd_cache_refresh)
    s = sp.add_parser("auto-merge-check", help="PR-BQ-C: print ELIGIBLE / DENY(<reason>) for open PRs; never merges")
    s.add_argument("--repo", default="BLOOM", help="repo name from repos.json (default BLOOM)")
    s.add_argument("--dry-run", action="store_true", help="accepted for explicitness; this command never merges")
    s.set_defaults(f=cmd_auto_merge_check)
    s = sp.add_parser("baseline-request", help="queue-50: ask for the trunk baseline of exactly <sha>, only after a gate failed on your branch: done <folder> / pending (ETA) / none")
    s.add_argument("repo"); s.add_argument("sha"); s.add_argument("--gate", required=True, help="the gate that failed on your branch (e.g. 11, commit-scope)")
    s.add_argument("--accept-newer", action="store_true", help="a newer trunk SHA's baseline may stand in (the answer names that SHA); default: exactly <sha>")
    s.add_argument("--by", default="", help="requester id (default: $BQ_ITEM, the item of the agent unit)")
    s.add_argument("--wait", type=int, default=None, help="seconds to wait while pending (default trunk_baseline.wait_s 300; at most wait_max_s)")
    s.set_defaults(f=cmd_baseline_request)
    sp.add_parser("baseline-plan", help="queue-50, read-only: trunk baseline mode, inbox, pending requests and what the next pass would start").set_defaults(f=cmd_baseline_plan)
    s = sp.add_parser("rebind", help="move the review binding across a pure main merge once the PR diff is checked unchanged (queue-40); a dry run unless --apply")
    s.add_argument("id", nargs="?"); s.add_argument("--apply", action="store_true", help="set the SHAs when every check passes")
    s.add_argument("--all", action="store_true", help="every done/done-blocked row whose note is 'new commits since the last review'")
    s.add_argument("--skip-tried", action="store_true", help="with --all: skip rows already refused on the same note (auto rebind)")
    s.add_argument("--done-only", action="store_true", help="with --all: only done rows, not done-blocked ones (the unattended auto rebind uses this)")
    s.add_argument("--by", default="", help="who (default: the login)"); s.set_defaults(f=cmd_rebind)
    s = sp.add_parser("codex-usage", help="record (or show) the ChatGPT Pro 100 weekly reading for the codex review overflow guardrail")
    s.add_argument("pct", nargs="?", type=float); s.add_argument("--resets", default=None, help="reset time, ISO with offset")
    s.set_defaults(f=cmd_codex_usage)
    s = sp.add_parser("secret-clear"); s.add_argument("id"); s.add_argument("--note", default=""); s.set_defaults(f=cmd_secret_clear)
    s = sp.add_parser("recheck", help="drop the item's cached CI answers (ci-*, later-gates-*, job log parses); the next label sync reads CI again (queue-18)")
    s.add_argument("id"); s.set_defaults(f=cmd_recheck)
    s = sp.add_parser("agent-flags"); s.add_argument("role", choices=["implement", "review", "fix", "research"])
    s.add_argument("--id", default="probe"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_agent_flags)
    s = sp.add_parser("opencode-config"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_opencode_config)
    a = ap.parse_args(); a.f(a)
