"""bqlib/cli.py: argparse and the cmd_* functions.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, re, sys, json, time, subprocess, shutil, datetime, fcntl, argparse, getpass
from bqlib.common import DRY, HELD_TSV, HOME, P, PAUSEFILE, PROMPTS, QUEUE_TSV, STATE, STOPFILE, TERMINAL, now_s
from bqlib.settings import REPOS, SETTINGS, log, pace_boost_until, pace_cfg, pace_lanes, pace_state, relhome
from bqlib.state import pause_until, report_dir, sget, sset, status
from bqlib.tsv import (HEADER, bloom_imported, bloom_subject_plan, find_prompt, kind_of, parse_tsv, retry_item, rewrite_subjects, sync_md,
    write_rows)
from bqlib.github import (AGENT_ROOT, AGENT_USER, CI_DISPATCH_WORDS, CI_RUNNING, CI_TIER_FULL_WORDS, _ci_head_runs, _ci_ts, ci_full_run_state, ci_run_full_pass,
    ci_run_two_tier, ensure_merge_labels, gh_dispatch_ok, main_red, sh, unlabeled_prs)
from bqlib.overlap import admission_warnings, live_running, plan_check, plan_gate, plan_json, plan_prs, plan_table, plan_total
from bqlib.models import fable_pace_mode, label_owners, setstatus, sync_merge_label, validate_rows
from bqlib.agents import OPENCODE_CONFIG, TMUX, claude_perms, install_opencode_config, vc_cfg, vc_dir, vc_find, vc_inputs
from bqlib.scheduler import HEARTBEAT_FILE, host_cfg, host_sample, host_update, last_start_ts, pace_apply, prune_worktrees, read_usage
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
    src = os.path.abspath(a.tsv); sd = os.path.dirname(src)
    rows = parse_tsv(src)
    existing = {i["id"] for i in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)}
    errs, warns = validate_rows(rows, existing, sd)
    if SETTINGS.get("recon_closed"):   # t226: BLOOM main is the single trunk; bark-recon takes no new items
        errs += [f"{r['id']}: repo bark-recon is closed for new items since t226; use repo BLOOM (base @trunk = main)" for r in rows if r.get("repo") == "bark-recon"]
    for w in warns: print("warn:", w)
    if errs:
        for e in errs: print("error:", e)
        print("nothing added"); sys.exit(2)
    try: adm = admission_warnings(rows)   # queue-26: fan-in and chain length; warnings only, the rows are still added
    except Exception as e: adm = [f"fan-in admission check failed ({type(e).__name__}: {str(e)[:120]}); rows added unchecked"]
    for w in adm: print("warn (fan-in):", w)
    plan_gate(rows, sd, getattr(a, "plan_override", None))
    os.makedirs(PROMPTS, exist_ok=True)
    for it in rows:
        s = find_prompt(sd, it["prompt_file"])
        if s and os.path.abspath(s) != os.path.abspath(os.path.join(PROMPTS, it["prompt_file"])): shutil.copy(s, os.path.join(PROMPTS, it["prompt_file"]))
    dest = HELD_TSV if a.hold else QUEUE_TSV
    with open(src, encoding="utf-8") as f: lines = [l for l in f.read().splitlines() if l.strip() and not l.startswith("#")]
    old = open(dest).read() if os.path.exists(dest) else HEADER
    if os.path.exists(dest): shutil.copy(dest, dest + f".bak-{int(time.time())}")
    write_rows(dest, old.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
    sync_md()
    print(f"added {len(rows)} item(s) to {'held list' if a.hold else 'queue'}: {', '.join(r['id'] for r in rows[:6])}{' ...' if len(rows)>6 else ''}")
    if not a.hold and not DRY: cmd_start(a)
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
    if os.path.exists(P("state", "runner.lock")):
        pass
    tmux = TMUX + ["new-session", "-d", "-s", "bqueue", f"cd {HOME} && ./bqueue run 2>&1 | tee -a logs/runner-tmux.log"]
    # 9 Dec 2026: a runner started from an agent shell (T3/Claude Code) lived in that agent's cgroup scope and was
    # killed when the agent's tool call ended (03:00). Start the tmux server in its own user scope so it outlives
    # whoever ran `bqueue start`; fall back to plain tmux if the user manager is unreachable.
    env = dict(os.environ); env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    scoped = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit=bqueue-tmux-{int(time.time())}"] + tmux
    if shutil.which("systemd-run") and subprocess.run(scoped, env=env, capture_output=True).returncode == 0:
        print("runner started (tmux session bqueue, own systemd user scope). Status: bqueue status"); return
    subprocess.run(tmux, check=True)
    print("WARNING: systemd user scope not available; runner started in plain tmux (-L bqueue) and may die with the shell that started it. Status: bqueue status")
def cmd_status(a):
    items = parse_tsv(QUEUE_TSV)
    counts = {}
    for it in items: counts[status(it["id"]) or "queued"] = counts.get(status(it["id"]) or "queued", 0) + 1
    print("counts:", counts, "| held:", len(parse_tsv(HELD_TSV)), "| STOP:", os.path.exists(STOPFILE), "| pause-until:", datetime.datetime.fromtimestamp(pause_until()).astimezone().strftime("%F %H:%M %Z") if pause_until() > time.time() else "-")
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
    c = pace_cfg(); st = pace_state()
    print("pace settings:", json.dumps(c))
    print(f"lanes now: {pace_lanes(SETTINGS.get('claude_slots')) if c['enabled'] else SETTINGS.get('claude_slots')}"
          + ("" if c["enabled"] else " (pacing off: settings claude_slots)"))
    pb = pace_boost_until()
    print("last-day boost:", datetime.datetime.fromtimestamp(pb).astimezone().strftime("%F %H:%M %Z") if pb else "off")
    print("fable mode:", fable_pace_mode(), "| last step:", st.get("last_why", "none"))
    if a.dry or a.step:
        r = pace_apply(read_usage(), time.time(), dry=a.dry)
        print(("would do: " if a.dry else "did: ") + str(r.get("why")))
def cmd_pause(a):
    h, m = a.hhmm.split(":"); n = datetime.datetime.now().astimezone()
    t = n.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    if t <= n: t += datetime.timedelta(days=1)
    # queue-09 (research-12 F16): this is the Claude pool's pause file (Haiku shares it), the same one a Claude usage limit
    # sets. It holds new Claude starts and every Claude agent call of running items (also a Claude reviewer of an OpenCode
    # item) until then; OpenCode starts and calls go on. `bqueue stop` (the STOP file) is the switch that holds every pool.
    # A later pause already set (a usage-limit reset) is kept, so this never shortens it.
    os.makedirs(STATE, exist_ok=True)
    cur = pause_until("claude")
    if cur > t.timestamp():
        print("Claude pool already paused until", datetime.datetime.fromtimestamp(cur).astimezone().strftime("%F %H:%M %Z"), "(later; kept)"); return
    open(PAUSEFILE, "w").write(f"{t.timestamp()}\n")
    print("Claude pool paused (no new Claude starts, running Claude items wait before their next agent call) until", t.strftime("%F %H:%M %Z"),
          "| OpenCode keeps running; `bqueue stop` holds every pool")
def cmd_watchdog(a):
    """Cron, every 5 minutes and at boot: start the runner if it is not running while unfinished items wait (audit 2026-12-08:
    a crash or a reboot left the queue idle until someone noticed). Never starts while STOP exists; never adds prompts."""
    try: open(P("state", "watchdog-last"), "w").write(now_s() + "\n")   # heartbeat: shows cron really runs it
    except Exception: pass
    try:   # a runner whose loop stopped beating is alive but doing nothing (never restarted automatically: that would stop running agents)
        age = time.time() - float(open(HEARTBEAT_FILE).read().strip())
        if age > 600 and subprocess.run(TMUX + ["has-session", "-t", "bqueue"], capture_output=True).returncode == 0:
            open(P("state", "stall-alert"), "w").write(f"STALL: the runner loop has not completed a pass for {int(age // 60)} min (hung?). Check logs/runner.log; do not restart while agents run.\n")
            log(f"watchdog: runner loop heartbeat is {int(age // 60)} min old; stall alert written")
    except Exception: pass
    if os.path.exists(STOPFILE): return
    if subprocess.run(TMUX + ["has-session", "-t", "bqueue"], capture_output=True).returncode == 0: return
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
    if not inp: return 1, f"none: {why}; run the full check yourself"
    f = vc_find(inp, wt, c)
    key, base, s = (f["key"], f["base"], f["status"]) if f else (inp["key"], inp["base"], {})
    d = vc_dir(inp["repo"], key, c["root"])
    now = "" if base == inp["base"] else f", now {inp['base'][:12]}"
    tail = (f"(commit {inp['head']}, tree {inp['tree'][:12]}, base BARK_BASE_REF=BARK_COMMIT_SCOPE_BASE={base} = origin/{inp['trunk']} "
            f"when the check started{now}, node {inp['node']}, key {key[:12]}; holds while HEAD prints this commit and the tree is clean)")
    if f and f["state"] == "done":
        try: rc = open(os.path.join(d, "exit-code"), encoding="utf-8").read().strip()
        except OSError: rc = "?"
        return 0, f"done {d} check exit code {rc}: read check.txt, exit-code and gate-summary.json there {tail}"
    if f and f["state"] == "pending": return 3, f"{s['state']} {d} since {s.get('at', '?')} {tail}"
    if f and f["state"] == "stale":
        return 1, f"none: the runner's {s['state']} record from {s.get('at', '?')} is stale (its runner is gone); run the full check yourself {tail}"
    if f and f["state"] == "ended":
        return 1, f"none: the runner's check for this commit ended without a usable result ({s.get('why') or s.get('state')}); run the full check yourself {tail}"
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
    sp.add_parser("start").set_defaults(f=cmd_start); sp.add_parser("run").set_defaults(f=lambda a: run_loop())
    sp.add_parser("status").set_defaults(f=cmd_status)
    s = sp.add_parser("costs", help="per-item and per-pool totals of costs/all.tsv"); s.add_argument("--item"); s.add_argument("--since", help="YYYY-MM-DD")
    s.set_defaults(f=cmd_costs)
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
    sp.add_parser("stop").set_defaults(f=lambda a: (open(STOPFILE, "w").write(now_s() + "\n"), print("STOP set: no new starts; running items finish")))
    sp.add_parser("resume").set_defaults(f=lambda a: (os.path.exists(STOPFILE) and os.remove(STOPFILE), print("STOP removed")))
    s = sp.add_parser("pause", help="Claude pool only (Haiku included); OpenCode keeps running; `stop` holds everything"); s.add_argument("hhmm"); s.set_defaults(f=cmd_pause)
    s = sp.add_parser("retry", help="queue a failed or no-changes item again (owner Q3 8 Dec 2026); branch and PR are kept")
    s.add_argument("id"); s.add_argument("--by", default="", help="who asked (default: the login)"); s.add_argument("--note", default="", help="why")
    s.set_defaults(f=cmd_retry)
    s = sp.add_parser("worktrees", help="worktree prune plan; --apply removes the clean ones that are due")
    s.add_argument("--apply", action="store_true"); s.add_argument("--all", action="store_true", help="also list worktrees kept for a plain reason")
    s.set_defaults(f=cmd_worktrees)
    s = sp.add_parser("verified", help="the runner's one full check for the item's current HEAD (queue-51): done <folder> / running / none; read-only")
    s.add_argument("id"); s.add_argument("--wt", default=None, help="worktree (default: the item's)")
    s.add_argument("--wait", type=int, default=0, help="seconds to wait while the runner's check is queued or running"); s.set_defaults(f=cmd_verified)
    s = sp.add_parser("secret-clear"); s.add_argument("id"); s.add_argument("--note", default=""); s.set_defaults(f=cmd_secret_clear)
    s = sp.add_parser("agent-flags"); s.add_argument("role", choices=["implement", "review", "fix", "research"])
    s.add_argument("--id", default="probe"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_agent_flags)
    s = sp.add_parser("opencode-config"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_opencode_config)
    a = ap.parse_args(); a.f(a)
