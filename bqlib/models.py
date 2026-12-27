"""bqlib/models.py: resolve_model, routing, money_item, reviewers_for, fable pacing and effort; plus the merge-signal cycle (setstatus, sync_merge_label, the CI gates) that needs them.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, json, re, time, subprocess, threading, fnmatch, datetime, urllib.request, hashlib, importlib.util, shutil, tempfile, glob
from bqlib.common import DRY, HELD_TSV, P, QUEUE_TSV, TERMINAL, _IS_RUNNER, drain_requested, now_s
from bqlib.settings import (FABLE_AHEAD, FABLE_LEAVE, FABLE_RESERVE, MODELS, REPOS, SECRET_NOTE, SETTINGS, astra_flag, boost_effort, boost_until, log,
    claude_pools, high_capped, pace_boost_until, pace_cfg, pace_state, pool_note, scrub)
from bqlib.state import LOCK, MONTHS, history_stamp, parse_reset, pause_until, sdel, sdir, secret_gate, secret_sweep, sget, sset, status
from bqlib.tsv import GATE11_SUBJECT_RE, areas_of, deps_of, overlap_areas, find_prompt, gate11_repos, glob_area_message, glob_areas, kind_of, parse_tsv, queue_row, sync_md
from bqlib.github import (_gh_poll_id, ci_head_label_trigger, CI_FULL_PATHS, CI_TIER_RESULT, _ci_head_runs, _ci_pick_run, _ci_ts, ci_full_names, ci_run_full_pass,
    ci_withdraw_before_push, full_ci_in_progress, CI_LABEL_MODES, GATE_FAILED_RE, MAIN_RED_NOTE, MERGE_LABELS, NODE24, OWNER_NOTE_RE, _prn, _verify,
    cancel_superseded, ci_full_gate, ci_full_tag, ci_full_words, ci_mode, ci_ordinary_run_state, ci_read_layout, ci_policy_repo, ci_request_block_note, ci_request_ok,
    ci_request_time, ci_runner_requested, git, in_agent_root, is_dirty, item_row, kill_group, later_gates_cmd, later_gates_failures,
    later_gates_from, latest_worktree_mtime, main_red, main_red_note_sync, merge_signal_for, owner_ok, owner_waived_gates, pr_changed_files, _pr_files_cache, pr_files_note_base, pr_info,
    rerun_failed_once, sandbox_cmd, sandbox_required, sh, stop_unit, unknown_red_lines, waiver_tag, ci_job_read, gh_no_checks, repo_ci_none, _utc,
    AGENT_USER, agent_git_cmd, LATER_NODE_MISMATCH, LATER_NODE_MISMATCH_RE, agent_repo_path, agent_tmpdir, known_red_tag, stray_files,
    SHA_RE, AgentTokenRefused, agent_bundle, mirror_fetch, mirror_git, push_auth_env, push_branch_ok, push_mirror, push_mirror_root,
    push_remote_url, push_token, redact_token, token_cfg)
from bqlib.overlap import any_overlap, base_of, file_in_area

def setstatus(id, st, note=None):
    if st in TERMINAL: st, note = secret_gate(id, st, note)   # queue-08: the item's files are scanned before it can end
    sset(id, "status", st)
    if note is not None: sset(id, "note", note)
    sync_md()
    try: sync_merge_label(id)
    except Exception as e: log(f"{id}: merge-label sync failed: {str(e)[:200]}")
def secret_block_if_hit(id):
    """A hit found after the item ended (the later-gates log is written then): give the ended item its blocked status now."""
    st = status(id)
    if st in TERMINAL and os.path.lexists(P("state", id, "secret-hit")) and not str(sget(id, "note") or "").startswith(SECRET_NOTE):
        setstatus(id, st, sget(id, "note"))

# ---------- models / runners ----------
_HAIKU_WARNED = set()
def haiku_retired(spec):
    """Owner 9 Dec 22:28 (Charlie): Haiku is no longer used. settings.haiku_retired = true routes every Haiku row (queued or
    new) to Opus 5.5 high, and `bqueue add` refuses new Haiku rows. Rows already running keep the model they started with
    only for the phase in progress; the next phase resolves to Opus."""
    return bool(SETTINGS.get("haiku_retired")) and "haiku" in str(spec).lower()
def resolve_model(spec):
    if haiku_retired(spec) or haiku_retired((MODELS.get(spec) or {}).get("model", "")):
        if spec not in _HAIKU_WARNED:
            _HAIKU_WARNED.add(spec)
            try: log(f"model {spec}: Haiku is retired (owner 9 Dec 22:28); running it on opus (high)")
            except Exception: pass
        return dict(MODELS.get("opus") or {"runner": "claude", "model": "opus", "effort": "high", "review": "opus"}, key="opus", retired_from=spec)
    if spec in MODELS: return dict(MODELS[spec], key=spec)
    m = re.match(r"^(claude|opencode|codex):(.+)$", spec)
    if m:
        r = {"runner": m.group(1), "model": m.group(2), "review": "opus"}
        if m.group(1) == "claude": r["effort"] = "xhigh"
        if m.group(1) == "codex": r["effort"] = "high"   # queue-65: a codex run is never above high (settings.capped_effort)
        return dict(r, key=spec)
    return None
OC_MAX_VARIANT = {"kimi-k3.1-pro": "max", "qwen4-max": "xhigh", "minimax-m4": "max", "gemini-4-argon": "high", "deepseek-v4-pro": "max",
                  "deepseek-v4.1-flash": "max"}   # deepseek-v4.1-flash (DeepSeek V4.1 Flash 1214): Master Scaling Plan, 22 Dec 2026   # highest variant each model offers (opencode api GET /api/model, 9 Dec 2026)
def oc_model_arg(runner):
    """`provider/model#variant` for opencode run. Owner 9 Dec 21:04: every OpenCode model runs at its highest reasoning variant.
    settings.opencode_variant overrides the table above; a model with no known variant runs bare (logged once)."""
    m = runner["model"]
    if "#" in m: return m
    base = m.split("/")[-1]
    v = runner.get("variant") or (SETTINGS.get("opencode_variant") or {}).get(base) or OC_MAX_VARIANT.get(base)
    if not v:
        if base not in _OC_WARNED: _OC_WARNED.add(base); log(f"opencode model {base} has no known reasoning variant; running it without one (add it to settings.opencode_variant)")
        return m
    return f"{m}#{v}"
_OC_WARNED = set()
_ocache = [0, None]
def opencode_ready():
    if DRY: return os.environ.get("BQ_OPENCODE_READY") == "1"
    if time.time() - _ocache[0] < 60: return _ocache[1]
    r = sh([os.path.expanduser("~/.opencode/bin/opencode"), "auth", "list"])
    out = (r.stdout + r.stderr).lower()
    ok = r.returncode == 0 and "no authenticated" not in out and out.strip() != ""
    _ocache[0], _ocache[1] = time.time(), ok
    return ok
def opencode_usage_note():
    key = os.environ.get("OPENCODE_GO_API_KEY")
    if not key or DRY: return
    try:
        req = urllib.request.Request("https://opencode.ai/inference/go/v1/usage", headers={"Authorization": f"Bearer {key}"})
        data = urllib.request.urlopen(req, timeout=15).read().decode()
        open(P("state", "opencode-usage.json"), "w").write(data)
    except Exception as e:
        log(f"opencode usage check failed: {e}")
class DrainRestart(Exception):
    """P1: drain-restart is active. wait_pause raises this so the worker requeues without failing the item."""
def wait_pause(id=None, provider="claude", what=None):
    """Sleep while the provider's pool is paused. queue-03 (research-12 F2/F4): a running item that waits here shows why in
    state/<id>/waiting (STATUS.md and `bqueue status` show it for every non-terminal status), including the case where the
    reviewer's pool is paused while the item's implementer runs in the other pool; the reason is cleared when the wait ends.
    P1: while state/drain-restart exists, yield immediately so a paused reviewer wait cannot block a drain until pool reset."""
    shown = False; extra = None
    if drain_requested():
        if id and sget(id, "waiting"): sset(id, "waiting", "")
        raise DrainRestart("draining for restart")
    while time.time() < pause_until(provider):
        if drain_requested():
            if id and shown: sset(id, "waiting", "")
            raise DrainRestart("draining for restart")
        if id:
            if extra is None:
                ip = impl_pool_of(id)
                extra = (f" (the item's implementer is in the {ip} pool; only this {provider} step waits and resumes by itself at the reset)"
                         if ip and ip != pool_of_provider(provider) else "")
            msg = (f"{what}: " if what else "") + pause_words(provider) + pool_note(provider) + " until " + \
                  datetime.datetime.fromtimestamp(pause_until(provider)).astimezone().strftime("%H:%M %Z") + extra
            if sget(id, "waiting") != msg: sset(id, "waiting", msg)
            shown = True
        time.sleep(min(1, max(0.05, pause_until(provider) - time.time())))
        if drain_requested():
            if id and shown: sset(id, "waiting", "")
            raise DrainRestart("draining for restart")
    if id and shown: sset(id, "waiting", "")
def pool_of_provider(provider): return "claude" if provider in ("claude", "fable", "haiku") else provider
def impl_pool_of(id):
    """The pool of the item's own model (the implementer), or None when the item is not in the queue file."""
    try: it = next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
    except Exception: return None
    return pool_of_provider(item_provider(it)) if it else None
def provider_of(runner):
    """The pool that a runner entry's calls count against and pause: opencode, codex (queue-65), else claude."""
    r = (runner or {}).get("runner")
    return r if r in ("opencode", "codex") else "claude"
def pause_words(provider):
    """What a pause of `provider` is called in wait reasons: "codex login needed" while the codex pool waits for T3's login
    (codex_login_needed), else "<provider> usage limit"."""
    return "codex login needed (pool paused)" if provider == "codex" and codex_login_needed() else f"{provider} usage limit"
def p4_rereview(id):
    """A settings.fable_only row (rev-fable-*): the P4 extra review of a money PR. fable_rereview_done counts it whatever model
    ran it, except for a codex-built item (Gate B), where only a Fable row counts."""
    return any(fnmatch.fnmatch(id, g) for g in SETTINGS.get("fable_only", []))
def fable_only(id):
    """Items that must run on Fable itself (owner 9 Dec P4: the extra Fable review of money/wallet/on-chain/authority items).
    With review_same_model on, only while the row is still routed to Fable (model column): a rev-fable row the owner moved to
    Opus (9 Dec 22:28) runs as a normal Opus review and never waits for Fable."""
    if not p4_rereview(id): return False
    if not review_same_model(): return True
    m = next((x["model"] for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV) if x["id"] == id), "fable")
    return "fable" in str((resolve_model(m) or {}).get("model", m))
def fable_wait(id):
    """A fable_only item has to wait for Fable: Fable is out and no Opus stand-in is allowed. queue-65: a Gate B re-review
    (gate_b_rereview) never takes the stand-in, so it waits for Fable even while opus_for_fable_while_out is on."""
    return fable_only(id) and time.time() < pause_until("fable") and (not fable_standin() or gate_b_rereview(id))
def gate_b_rereview(id):
    """queue-65 (Gate B, owner 19 Dec 2026): a P4 re-review row (rev-fable-*) of an item that a codex runner built. Astra's money
    work needs a real Fable 5.2 review. The R7 Opus stand-in never runs this row: fable_wait and run_agent hold it until Fable is back.
    The item is the row named by the id after "rev-fable-" (the runner cuts it to 38 characters, so any row that starts with it,
    as overlap.item_targets reads it), or any row on the same PR. Fails closed: one such row on codex is enough."""
    if not p4_rereview(id): return False
    stem = id[len("rev-fable-"):] if id.startswith("rev-fable-") else ""
    url = sget(id, "pr")
    for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV):
        if x["id"] == id or not ((stem and x["id"].startswith(stem)) or (url and sget(x["id"], "pr") == url)): continue
        if provider_of(item_runner(x)) == "codex": return True
    return False
def item_provider(it):
    """The lane pool an item runs in. Haiku items have their own pool (owner 9 Dec 2026), so they never take an Opus/Fable lane.
    queue-65: by the runner the item really runs on (item_runner), so a row routed to Astra takes a codex lane."""
    r = item_runner(it) or {}
    return r.get("pool") or provider_of(r)
# ---------- Astra routing (queue-65; owner 19 Dec 2026 17:26, Money Gate #1: Gate A + Gate B before Class 6) ----------
# The classes, as the runner reads the owner's words from what a queue row already says (no new column):
#   Class 6 Hard Money Path: a code row on Fable with P4 money areas (owner 9 Dec 22:28 R1: Fable is for hard money code).
#     It stays on Fable (high) until Gate B passes: nothing here ever moves a Fable row.
#   Class 5 Money Path: a code row on Opus that has P4 money areas (p4_money_areas: money, wallet, on-chain, authority).
#     While settings astra_money_path names it, it runs on money-astra: Astra writes, Fable 5.2 high reviews (Gate B).
# The route is recorded in state/<id>/model-route when the item starts, so a switch turned on or off later never changes the
# implementer in the middle of an item. The record holds "<routed key> <row's model>" and counts only while the row's model
# column is still that model: T3 moving the row to another model always wins.
ROUTE_KEY = "model-route"
MONEY_ASTRA = "money-astra"
def money_path_class(it):
    """5 (Class 5 Money Path), 6 (Class 6 Hard Money Path) or 0 for a queue row, by its model and declared areas. A P4 re-review
    row (rev-fable-*) is 0: it is the extra Fable review of a money PR, not Astra work."""
    if kind_of(it) == "research" or p4_rereview(it.get("id", "")) or not p4_money_areas(it.get("areas")): return 0
    m = str((resolve_model(it.get("model", "")) or {}).get("model", ""))
    if "fable" in m: return 6
    return 5 if m == "opus" else 0
def route_key(it):
    """The model key a row starts on: money-astra for a Class 5 row that settings astra_money_path names, else its own.
    A row that already started (state/<id>/wt-started) with no route record keeps its own model: turning the switch on later
    never moves an item that is under way (a routed row keeps its route through route_record, which item_runner reads first).
    Only a row the bark-agent sandbox takes is routed (codex_sandbox_row): codex runs nowhere else, so any other row would wait
    in codex_run_reason for good, where on Opus it runs."""
    if sget(it.get("id", ""), "wt-started"): return it.get("model", "")
    if (astra_flag("astra_money_path", it.get("id")) and money_path_class(it) == 5 and MONEY_ASTRA in MODELS
            and codex_sandbox_row(it)): return MONEY_ASTRA
    return it.get("model", "")
def codex_sandbox_row(it):
    """queue-65: True when the bark-agent sandbox would take this row on a codex runner. The checks are agents.agent_mode_for's,
    read from SETTINGS here, since models.py cannot import agents.py. They are: agent_user.enabled, a new row (adopt "-", never
    a continuation of a PR someone else wrote), no agent_user.exclude match, and no programs areas (exclude_areas_re) unless
    programs_enabled. A setting that cannot be read counts as no, so the row keeps its own model."""
    cfg = SETTINGS.get("agent_user") or {}
    try:
        if not cfg.get("enabled") or it.get("adopt") not in ("-", "", None): return False
        if any(fnmatch.fnmatch(it.get("id", ""), g) for g in cfg.get("exclude", [])): return False
        return not (cfg.get("exclude_areas_re") and not cfg.get("programs_enabled") and re.search(cfg["exclude_areas_re"], it.get("areas", "")))
    except (TypeError, re.error, AttributeError): return False
def route_record(it):
    """The routed model key recorded for this row (state/<id>/model-route), or None when none applies."""
    rec = str(sget(it.get("id", ""), ROUTE_KEY) or "").split()
    return rec[0] if len(rec) == 2 and rec[1] == it.get("model") and rec[0] in MODELS else None
def item_runner(it):
    """The runner entry an item runs on: its recorded route, or else route_key. Same as resolve_model(model) unless routed."""
    return resolve_model(route_record(it) or route_key(it))
def record_route(it, runner):
    """Called when the item starts (run_item): record a route away from the row's model, or drop a stale record."""
    if runner and runner.get("key") != it.get("model"):
        if route_record(it) != runner["key"]:
            sset(it["id"], ROUTE_KEY, f"{runner['key']} {it['model']}")
            log(f"{it['id']}: Class 5 Money Path row routed {it['model']} -> {runner['key']} (settings astra_money_path; Gate B, queue-65)")
    elif sget(it["id"], ROUTE_KEY) is not None: sdel(it["id"], ROUTE_KEY)
LIMIT_RE = re.compile(r"hit your [^\n]{0,40}limit|usage[_ ]limit|weekly limit|rate[ _-]?limit|quota|too many requests|\b429\b|limit (?:reached|exceeded)|insufficient (?:balance|credits?)|credits? (?:exhausted|depleted)", re.I)
STRICT_LIMIT_RE = re.compile(r"hit your [^\n]{0,40}limit|reached your [^\n]{0,30}limit|out of [^\n]{0,20}usage|usage limit reached|limit reached\s*[|\u00b7\u2219]|limit[^\n]{0,40}\bresets (?:in|at|tomorrow|\d|[A-Z][a-z]{2})|provider\.go-limit|UsageLimitError|rate_limit_error|usage_limit_reached", re.I)
# queue-36 (rev-bq-08 rn1-003): the start of a usage-limit message as the Claude CLI itself prints it in place of an answer.
# Each form needs the CLI's separator (" · ", " ∙ ", "|") and then "resets" or an epoch, or the old "Your limit will reset"
# sentence. So an answer that only quotes a limit ("You have hit your secondary rate limit") never matches. The wordings come
# from runs on this host and the rev-bq-02/03 tests. The CLI may change them; the zero-output-token rule still catches that.
CLI_LIMIT_START_RE = re.compile(
    r"(?:API Error:\s*)?(?:"
    r"(?:You['\u2019]ve (?:hit|reached) your [^\n\u00b7\u2219\u2022|]{0,40}limit|You['\u2019]re out of [^\n\u00b7\u2219\u2022|]{0,20}usage"
    r"|(?:[\w'\u2019-]+ ){0,3}limit reached)\s*[\u00b7\u2219\u2022|]\s*(?:resets?\b|\d{10}\b)"
    r"|Claude (?:AI )?usage limit reached\.\s*Your limit will reset\b)", re.I)
def output_tokens_zero(d):
    """True only when the result's `usage` says outright, as the integer 0, that the model wrote no output token. A missing,
    odd or non-integer count is unknown, never zero."""
    u = d.get("usage") if isinstance(d, dict) else None
    n = u.get("output_tokens") if isinstance(u, dict) else None
    return type(n) is int and n == 0
def is_limit_error(d, text, err_text="", rc=0, report_written=False):
    """A usage limit counts only when the run failed. A successful answer that merely mentions limits (for example a review of
    rate-limit code) is not one (glitch 2026-12-08 22:54: such a review paused the Claude pool for 30 minutes; rev-bq-01 bq1-007)."""
    if not (d.get("is_error") or rc != 0):
        # ...but a "successful" run whose whole answer is a short limit message is one: otherwise the item would end as
        # no-changes and never be retried (audit 2026-12-08). queue-36 (rev-bq-08 rn1-003): only when the model wrote nothing
        # (zero output tokens) or the answer starts with the CLI's own limit message. A short answer that quotes a limit
        # ("rate_limit_error (429)", "... rate limit resets at 00:00 UTC") is an answer. A research run that wrote its report
        # finished its work, whatever its last words were.
        if report_written: return False
        t = str(text or "").strip()
        if len(t) >= 400 or not STRICT_LIMIT_RE.search(t): return False
        return output_tokens_zero(d) or bool(CLI_LIMIT_START_RE.match(t))
    # a failed run counts as a limit only on structured or unambiguous signals: a failure of an item that is *about* rate limits
    # (timeout, crash) must not pause a pool and loop for a day (rev-bq-02 bq2-002)
    structured = " ".join([str(d.get("api_error") or ""), str(d.get("api_error_type") or ""), str(d.get("subtype") or "")])
    if re.search(r"rate_limit|usage_limit", structured, re.I): return True   # overloaded_error is transient, not a limit (rev-bq-03 bq3-006)
    blob = " ".join([str(text or "")[:600], str(err_text or "")[-1500:]])
    return bool(STRICT_LIMIT_RE.search(blob)) or bool(re.search(r'"status":\s*429', blob))

def is_overload(d, err_text="", rc=0):
    """HTTP 529 / overloaded_error: transient. Retried after a short backoff, never a pool pause (rev-bq-03 bq3-006)."""
    if not (d.get("is_error") or rc != 0): return False
    structured = " ".join([str(d.get("api_error") or ""), str(d.get("api_error_type") or ""), str(d.get("subtype") or "")])
    return bool(re.search(r"overloaded", structured, re.I) or re.search(r'"type":\s*"overloaded_error"|\b529\b[^\n]{0,40}overloaded', str(err_text or "")[-1500:], re.I))
# ---------- codex failures (queue-65) ----------
# A codex run fails in one of four ways the runner tells apart, from codex's own error events (read_codex: d["api_error"]) and
# the tail of its stderr only, never from the agent's answer (an item about 401 handling may well say "401"), and only when the
# run failed: a usage limit pauses the codex pool until the reset it names; a lost login (401, token_expired, a refresh token
# that is expired, reused or revoked, "Not logged in") pauses it for settings codex_login_wait_min and logs "codex login needed"
# until T3 logs bark-agent in again; a busy or failing server is retried like Claude's 529; anything else is a plain failure.
CODEX_AUTH_RE = re.compile(r"\b401\b|unauthori[sz]ed|token[_ ]expired|refresh[_ ]token|sign in again|log ?in again|not logged in|"
                           r"codex login|missing (?:an? )?(?:access token|refresh token|token data)|(?:token|auth) data is not available|invalid_grant", re.I)
CODEX_LIMIT_RE = re.compile(r"usage[_ ]limit|hit your [^\n]{0,40}limit|reached your [^\n]{0,30}limit|out of credits|rate[_ -]?limit|"
                            r"too many requests|\b429\b|quota", re.I)
CODEX_BUSY_RE = re.compile(r"\b50[0234]\b|high (?:load|demand)|service unavailable|temporarily unavailable|overloaded|server_error|"
                           r"stream disconnected", re.I)
CODEX_LOGIN_FILE = "codex-login-needed"   # state/<this>: "<epoch> <matched words>" while the codex pool waits for a T3 login
def codex_failure(d, err_text="", rc=0):
    """"auth", "limit", "busy" or "" for one finished codex run (see the block above)."""
    if not (d.get("is_error") or rc != 0): return ""
    blob = " ".join([str(d.get("api_error") or ""), str(err_text or "")[-1500:]])
    if CODEX_AUTH_RE.search(blob): return "auth"   # first: a login problem needs T3, whatever else the text says
    if CODEX_LIMIT_RE.search(blob): return "limit"
    if CODEX_BUSY_RE.search(blob): return "busy"
    return ""
def codex_reset_after(text, now=None):
    """Seconds until the codex usage limit in `text` resets, or None when it names no time. Forms: "resets_in_seconds": N,
    "resets_at": <epoch>, "try again in 2 days 3 hours 4 minutes" (or 20s), "try again at 3:04 PM" (today, parse_reset) and
    "try again at Dec 22nd, 2026 8:47 AM" (a later day). Clock times are local, as codex prints them on this host."""
    now = time.time() if now is None else now; t = str(text or "")
    m = re.search(r"resets_in_seconds\"?\s*[:=]\s*(\d{1,9})", t)
    if m: return float(m.group(1))
    m = re.search(r"resets_at\"?\s*[:=]\s*(\d{10})\b", t)
    if m and float(m.group(1)) > now: return float(m.group(1)) - now
    m = re.search(r"try again in\s+(?:(\d+)\s*d(?:ays?)?,?\s*)?(?:(\d+)\s*h(?:ours?|rs?)?,?\s*)?(?:(\d+)\s*m(?:in(?:ute)?s?)?(?![a-z]),?\s*)?"
                  r"(?:(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?(?![a-z]))?", t, re.I)
    if m and any(m.groups()):
        d, h, mi, s = m.groups()
        return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)
    # codex 0.179.0 (format_retry_timestamp) prints "%-I:%M %p" for a reset today and "%b %-d<st|nd|rd|th>, %Y %-I:%M %p" for a later day
    m = re.search(r"try again at\s+([A-Z][a-z]{2})\s+(\d{1,2})(?:st|nd|rd|th)?,\s*(\d{4})\s+(\d{1,2}):(\d{2})\s*([AP]M)", t, re.I)
    if m and m.group(1).lower() in MONTHS:
        mon, day, year, hh, mm, ap = m.groups()
        try: ep = datetime.datetime(int(year), MONTHS.index(mon.lower()) + 1, int(day), int(hh) % 12 + (12 if ap.upper() == "PM" else 0),
                                    int(mm)).timestamp()   # naive: local time, as codex wrote it
        except (ValueError, OverflowError): ep = None
        if ep and ep > now: return ep - now
    m = re.search(r"try again at\s+(\d{1,2}:\d{2}(?:\s*[ap]m)?)", t, re.I)
    if m:
        ep = parse_reset(f"resets {m.group(1)}")
        if ep and ep > now: return ep - now
    return None
def codex_login_needed():
    """The words of the last codex login failure while the codex pool waits for T3's login, else "" (state/codex-login-needed)."""
    try: rec = open(P("state", CODEX_LOGIN_FILE), encoding="utf-8").read().split(None, 1)
    except OSError: return ""
    words = rec[1].strip() if len(rec) == 2 else ""
    return words or "login failed"   # an empty or odd marker still means the login is needed
def codex_login_mark(words):
    """Record that codex needs T3's login. `words` is the matched phrase only (never codex's full error text)."""
    os.makedirs(P("state"), exist_ok=True)
    tmp = P("state", CODEX_LOGIN_FILE + f".tmp{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f: f.write(f"{int(time.time())} {scrub(words)[:80]}\n")
    os.replace(tmp, P("state", CODEX_LOGIN_FILE))
def codex_login_clear():
    """A codex run got through: the login works again."""
    try: os.remove(P("state", CODEX_LOGIN_FILE)); log("codex login works again; state/codex-login-needed removed")
    except OSError: pass
def wants_full_ci(it):
    """t265 (queue-30c, plan A, BLOOM #144): a BLOOM PR whose declared areas are money code or a gate / protected path (the same
    test as full_ci_item, from the areas only: no PR exists yet to list files from) is created with the full-ci label, so the
    run is already the full 8/8 run and no label is added later, by the runner, over a light run it is waiting for (that cancels
    it, t239). gh pr create --label still fires opened (light) and then labeled (full) in one group, so the opened run is cancelled
    seconds later: cancel_superseded keeps that cancel from counting as a failure. Only while main's ci.yml is in plan-a or two-tier mode (ci_mode, queue-45) and settings.full_ci_at_creation is not false. The label does
    not outlive the first head: ci_withdraw_before_push drops it before a fix push, and the usual queue-30 request follows a
    clean review. Everything else keeps the queue-30 request after the light run."""
    if not SETTINGS.get("full_ci_at_creation", True) or not ci_policy_repo(it) or ci_mode(it["repo"]) not in CI_LABEL_MODES: return False
    paths = [str(p) for p in list(SETTINGS.get("fable_paths") or []) + list(SETTINGS.get("full_ci_paths", CI_FULL_PATHS))]
    return bool(p4_money_areas(it.get("areas")) or any_overlap(areas_of(it), paths))
def open_pr(it, wt, branch, base, model_key):
    id = it["id"]
    body = (f"Draft PR from the Bark queue runner (`bqueue`), item `{id}`.\n\n- Model: {model_key}\n- Areas: {it['areas']}\n- Base: {base}\n"
            f"- Commit subject convention: `{it['commit_subject']}`\n\nDraft only. Charlie merges. A fresh-session review is posted below; "
            "same-model review is not an independent or human audit. Devnet/localnet only.\n")
    if DRY:
        _prn[0] += 1; return f"https://example.invalid/{it['repo']}/pull/{_prn[0]}"
    bf = P("state", id, "pr-body.md"); open(bf, "w").write(body)
    cmd = ["gh", "pr", "create", "-R", REPOS[it["repo"]]["slug"], "--draft", "--base", base, "--head", branch,
           "--title", f"queue: {id} - {it['title'][:90]}", "--body-file", bf]
    try: full = wants_full_ci(it)
    except Exception as e: log(f"{id}: full-ci at creation not decided ({type(e).__name__}: {str(e)[:100]}); opening the PR without it"); full = False
    if full: cmd += ["--label", "full-ci"]   # t265: money, protected and gate areas
    r = sh(cmd)
    if full and r.returncode != 0 and "already exists" not in (r.stderr or ""):
        log(f"{id}: pr create with --label full-ci failed ({r.stderr.strip()[:160]}); retrying without the label (queue-30 adds it after the light run)")
        r = sh(cmd[:-2])
    if r.returncode != 0:
        # the branch may already have an open PR (an adopted branch such as a fold item on #11/#12): use that PR, if it is really
        # this item's (queue-34, rev-bq-01 bq1-016: it used to adopt .[0] of any open PR with the same head branch name)
        e = sh(["gh", "pr", "list", "-R", REPOS[it["repo"]]["slug"], "--head", branch, "--state", "open", "--json", "url,baseRefName,headRepositoryOwner"])
        try: listed = json.loads(e.stdout) if e.returncode == 0 else []
        except ValueError: listed = None
        if listed is None or not isinstance(listed, list):
            log(f"{id}: pr create failed and the open PRs of branch {branch} are unreadable; nothing adopted: {r.stderr.strip()[:200]}"); return None
        if listed:
            url, why = adoptable_pr(it, branch, base, listed)
            if not url:
                log(f"{id}: pr create failed ({r.stderr.strip()[:200]}); the open PR(s) on branch {branch} are not this item's own: {why}")
                raise PrAdoptRefused(f"draft PR not created and none adopted: {why}")
            log(f"{id}: branch {branch} already has open PR {url} into {base} from {REPOS[it['repo']]['slug'].split('/')[0]}; adopting that PR"); return url
        log(f"{id}: pr create failed: {r.stderr.strip()[:300]}"); return None
    return r.stdout.strip().splitlines()[-1]
class PrAdoptRefused(RuntimeError):
    """open_pr found an open PR on the item's branch that it must not adopt (queue-34). run_item's handler ends the item failed
    with this text as its note ("worker error: draft PR not created and none adopted: <why>"); nothing is recorded."""
def pr_holders(url, but):
    """Items other than `but` whose state/<id>/pr records url (every state folder, queued or not: a recorded PR is held)."""
    try: ids = sorted(os.listdir(P("state")))
    except OSError: return []
    return [x for x in ids if x != but and os.path.isdir(P("state", x)) and sget(x, "pr") == url]
def adoptable_pr(it, branch, base, listed):
    """queue-34 (rev-bq-01 bq1-016): (url, "") of the one open PR on `branch` that open_pr may adopt, else (None, why). A PR qualifies
    when its base is the item's base, its head is in the repo owner's account (a fork's branch of the same name is not ours), and
    no other item records its URL in state/<other>/pr. The one exception to the last rule is a continuation: a row whose adopt
    column names this branch may share the PR of the item that recorded the same branch (fold-11b on fold-11's PR, queue-42).
    Fails closed: an unreadable entry, or more than one PR that qualifies, adopts nothing."""
    id, owner = it["id"], REPOS[it["repo"]]["slug"].split("/")[0].lower()
    adopts = str(it.get("adopt") or "").partition("|")[2] == branch
    ok, why = [], []
    for p in listed:
        url = p.get("url") if isinstance(p, dict) else None
        if not (isinstance(url, str) and url.startswith("https://")): why.append("an entry without a URL"); continue
        ho = p.get("headRepositoryOwner"); head = str(ho.get("login") or "") if isinstance(ho, dict) else ""
        holders = pr_holders(url, id)
        if p.get("baseRefName") != base: why.append(f"{url} targets {p.get('baseRefName') or '?'}, not {base}")
        elif not head or not owner or head.lower() != owner: why.append(f"{url} comes from {head or '?'}, not owner {owner}")
        elif holders and not (adopts and all(sget(h, "branch") == branch for h in holders)):
            why.append(f"{url} is recorded by {','.join(holders[:3])}")
        else: ok.append(url)
    if len(ok) == 1: return ok[0], ""
    if ok: return None, f"{len(ok)} PRs on {branch} qualify ({','.join(ok[:3])})"
    return None, "; ".join(why)[:160] or f"no open PR on {branch}"

MONEY_RE = re.compile(r"bqueue\.py|bqlib/|guard/|templates/|settings\.json|models\.json|wallet|ledger|curve|execution|programs/|signing|authority|settlement|\bfees?\b|on-chain|\bauth|key|treasury|escrow|protected-changes|secret|\.gitignore|\borders?/|pumpswap|pumpfun|frontier-|packages/launch/|packages/rewards/|\bclaims?\b", re.I)  # owner 2026-12-08 19:10: these get Argon + Opus
def money_areas(it):
    """queue-03 (research-12 F2): the extra-review routing reads the item's declared areas only. The title is free text: finding
    ids in it (`money-curve-011`, `execution-017`) matched the keywords and sent OpenCode docs items to a Claude reviewer."""
    return bool(MONEY_RE.search(str(it.get("areas") or "")))
def review_override(it):
    """The runner entry named in the item's optional review_model column, or None (column absent, "-", or unknown: logged once;
    `bqueue add` refuses unknown keys, so an unknown one here was edited into the TSV by hand)."""
    k = str(it.get("review_model") or "-").strip()
    if k in ("", "-"): return None
    r = resolve_model(k)
    if not r and (it.get("id"), k) not in _RM_WARNED:
        _RM_WARNED.add((it.get("id"), k)); log(f"{it.get('id')}: review_model {k} is not a known model; using the default reviewer")
    return r
_RM_WARNED = set()
P4_RE = re.compile(r"wallet|ledger|curve|execution|programs/|signing|authority|settlement|\bfees?\b|on-chain|\bauth|treasury|escrow|\borders?/|pumpswap|pumpfun|packages/launch/|packages/rewards/|\bclaims?\b|keeper|oracle|reconcile|localnet|liquidity|txbuilder|signer|jupiter|\bswap|packages/solana/|frontier-solana|verify-chain|recovery|devnet|simulat|packages/quote/|packages/pnl/|money-"
                   r"|orderentry|packages/bags/|packages/embedded/|packages/venues/|packages/frontier-|review-tests/decoders/|config/programs\.json|program-drift"
                   r"|packages/cli/|packages/labels/|packages/market-intel/|packages/telemetry/"
                   r"|packages/server/|packages/rpc/|packages/frontier/|packages/api/src/views/[^/]+/quote\.ts|review-tests/server-api/", re.I)
# rev-bq-04 bq4-004 (+ quote/pnl and money review tests: bq5-001, owner 9 Dec M10): + txbuilder/signer, Jupiter swap, Solana ws/rpc, chain evidence, recovery, devnet.
# rev-bq-07 bq7-003: + the bark-recon trunk's order entry (signing guards), bags (swap programs), embedded wallets, venue adapters, every
# frontier-* package, the decoder review tests, the program IDs they trust and the program drift check; and every trunk package whose
# package.json description names orders, wallets, keys, fees, a curve, a ledger or settlement (cli, labels, market-intel, telemetry).
# tests/test_bqueue.py checks the trunk packages against this list, so a new money package fails the probes until it is classified.
# queue-37 (rf7-002, rev-bq-08 L3): + the HTTP server (API-key auth and scopes, launchpad idempotency keys, conditional-order and
# launchpad routes, lamport sums), the Solana JSON-RPC client the chain evidence is read with, the shared pending-frontier
# fail-closed denial contract, the quote and consent views of the API contract, and the server-api review tests.
# tests/test_p4_paths.py pins each one.
P4_SOURCE_EXT = r"(?i:[cm]?[jt]sx?|rs|py|sol|json|sh|bash|toml|ya?ml|go|c|h|cc|cpp|wasm|rb|java|kt|swift|ps1|sql|html?|css)"
P4_DOC_BASENAME_RE = re.compile(r"(?:LICENSE|NOTICE)(?:(?![^/]*\." + P4_SOURCE_EXT + r"$)[-_.][A-Za-z0-9._-]*)?|.+\.md")
# queue-37 (bq7-008): no licence text, notice text or Markdown file is money code, wherever it sits. LICENSE* and NOTICE*
# take any suffix after a - _ or . (LICENSE-MIT, NOTICE.txt, the trunk's LICENSE.raydium-docs-v1), unless the basename ends
# in a source extension in any case: LICENSE.ts, LICENSE_check.ts and NOTICE.JS still count, so the skip never hides code.
def p4_skip(path):
    """True for a path P4 never counts: docs/, or a basename that is a licence, notice or Markdown file (a folder never is)."""
    a = str(path or "").strip()
    return not a or a.startswith("docs/") or bool(P4_DOC_BASENAME_RE.fullmatch(a.rsplit("/", 1)[-1]))
def p4_money_paths(paths):
    """Owner 9 Dec P4: money, wallet, on-chain program or authority code among these paths (p4_skip leaves some out; gates
    and runner files are not on P4_RE)."""
    return any(P4_RE.search(a) for a in paths if not p4_skip(a))
def p4_money_areas(areas):
    """Owner 9 Dec P4: money, wallet, on-chain program or authority code (docs, licence texts, gates and runner files excluded)."""
    return p4_money_paths(str(areas or "").split(","))
def money_item(id, areas=None, head=None):
    """Owner 9 Dec M10: the item changes money, wallet, on-chain or authority code, or the tests and review tests for them,
    by its declared areas or by the files its PR really changes (a broad area can hide money paths).
    rev-bq-07 bq7-002 / bq6-003 / rf7-001: fails closed. When the PR's files cannot be read (gh error, timeout, list too long),
    the item counts as money, so it gets the Fable seat or the P4 hold, never less."""
    if areas is None: areas = next((x["areas"] for x in parse_tsv(QUEUE_TSV) if x["id"] == id), "")
    if p4_money_areas(areas): return True
    files = pr_changed_files(id, head)
    if files is None:
        log(f"{id}: P4: changed files unknown; treated as money (fail closed)"); return True
    return p4_money_paths(files)   # queue-37: each path as GitHub lists it (a comma in a file name no longer splits it)
def fable_pace_mode(pool=None):
    """Owner 9 Dec M11: 'priority' = Fable is ahead of its line to the reset or inside the ~15% reserve: only P4 re-reviews
    (fable_only) and money/wallet/on-chain/authority items use Fable. queue-21: the runner's pacer keeps the mode in
    state/usage-pace.json. A settings.fable_pace.mode that T3 wrote by hand (no `_by: pace`) overrides it; the one the retired
    hooks/pace.py left behind (`_by: pace`) is ignored while the runner paces."""
    # queue-60: each Claude pool has its own Fable allowance.
    # So the paced mode is the pool's (default: this thread's).
    fp = SETTINGS.get("fable_pace") or {}
    if fp.get("mode") and fp.get("_by") != "pace": return str(fp["mode"])
    if pace_cfg()["enabled"]:
        st = pace_state(pool)
        try: fr = float(st.get("fable_reset") or 0)
        except Exception: fr = 0
        if fr and time.time() >= fr: return "all"   # queue-38: the Fable weekly reset ends priority mode, also before the next step reads /usage
        return str(st.get("fable_mode") or "all")
    return str(fp.get("mode") or "all")
def fable_priority_any():
    """queue-60: the scheduler orders Fable work (fable_rank) while any Claude pool's Fable mode is priority (one pool: its mode)."""
    return any(fable_pace_mode(p) == "priority" for p in claude_pools())
def fable_mode(u, now, prev=None):
    """Owner M11 (9 Dec night): pace Fable to its own weekly reset with a ~15% reserve until the last day (hooks/pace.py rule).
    queue-38 (rf7-006): a 2-point hysteresis on the line. From `all` (or no `prev`), priority starts only above line + 5; from
    `priority` it ends only below line + 3, so a whole-percent reading on the edge does not flip the mode every step.
    (None, why) when the reading has no Fable line: the caller keeps the last mode and warns (pace_apply)."""
    if u.get("fable") is None or not u.get("fable_reset"): return None, "fable n/a"
    left = max((u["fable_reset"] - now) / 3600, 0)
    line = max(0.0, min(100.0, (168 - left) / 168 * 100))
    f = u["fable"]
    if boost_until() or pace_boost_until(now): return "all", f"fable {f}% (boost active: Fable not paced) -> all"   # owner 10 Dec t191u/t192u
    edge = FABLE_LEAVE if prev == "priority" else FABLE_AHEAD
    if f >= 100: mode = "all"                                    # at the limit the runner's Fable pause and P4 hold take over
    elif left > 24 and f >= 100 - FABLE_RESERVE: mode = "priority"
    elif (f >= line + edge) if prev == "priority" else (f > line + edge): mode = "priority"
    else: mode = "all"
    return mode, f"fable {f}% (line {line:.0f}%, {'stays until below' if prev == 'priority' else 'starts above'} line + {edge}, {left:.0f} h to its reset) -> {mode}"
def pr_files_cached(id):
    """queue-38 review: the item's PR files as far as the runner already knows them, never a gh call. [] when the item has no
    PR (or a dry run); the list pr_changed_files cached for the runner's last push; None when nothing is cached (unknown)."""
    url = sget(id, "pr")
    if not url or DRY: return []
    head = sget(id, "pushed-sha") or ""
    c = _pr_files_cache.get((url, head))
    if c and (head or time.time() - c[0] < SETTINGS["gh_poll_seconds"]): return list(c[1])
    return None
def fable_reserve_item(id, areas=None, head=None, fetch=True):
    """queue-38 (rf7-005, owner M11 order): a Fable row that keeps Fable in priority mode after the P4 re-reviews: money_item (by
    declared areas or the PR's real files, fail closed), or areas / PR files under settings.fable_paths (queue-32) when that list
    is set. Any other Fable row runs on Opus high while Fable is paced.
    fetch=False (the scheduler's sort, every loop): the PR files come only from the cache (pr_files_cached), so the sort makes no
    gh call outside the queue-02 gh budget; files not cached count as unknown, which fails closed (True). run_agent passes
    fetch=True and reads the PR's files when the row starts."""
    if areas is None: areas = next((x["areas"] for x in parse_tsv(QUEUE_TSV) if x["id"] == id), "")
    if p4_money_areas(areas): return True
    paths = [str(p) for p in (SETTINGS.get("fable_paths") or [])]
    if paths and any_overlap(areas_of({"areas": str(areas or "")}), paths): return True
    files = pr_changed_files(id, head) if fetch else pr_files_cached(id)
    if files is None:
        if fetch: log(f"{id}: P4: changed files unknown; treated as money (fail closed)")
        return True
    if p4_money_areas(",".join(files)): return True
    return bool(paths) and any(file_in_area(f, p) for f in files for p in paths)
def fable_rank(it):
    """queue-38 (rf7-005): the scheduler's Fable order in priority mode (owner M11: P4 re-reviews, then CRITICAL money items):
    0 = a fable_only row (P4 re-review), 1 = a Fable row that fable_reserve_item keeps on Fable, 2 = everything else. All 2 while
    the mode is `all`. It never calls gh (fetch=False): a row whose PR files are not cached yet ranks 1 (fail closed); run_agent
    still makes the full check when the row starts."""
    if not fable_priority_any(): return 2
    if fable_only(it["id"]): return 0
    if "fable" not in str((resolve_model(it.get("model", "")) or {}).get("model", it.get("model", ""))): return 2
    try: return 1 if fable_reserve_item(it["id"], it.get("areas"), fetch=False) else 2
    except Exception: return 1   # fail closed: an error reading the PR keeps the row in the reserve group
def critical_item(id, row=None):
    """CRITICAL (owner Q5 A): the item's declared areas match the P4 money paths (p4_money_areas: money, wallet, on-chain program,
    authority; docs, gates and runner files excluded), or its queue row runs on Fable. Returns the reason, or "" when not CRITICAL."""
    row = row or queue_row(id)
    if not row: return ""
    if p4_money_areas(row.get("areas", "")): return "CRITICAL money areas"
    if "fable" in str((resolve_model(row.get("model", "")) or {}).get("model", row.get("model", ""))): return "CRITICAL Fable item"
    return ""
def run_effort(id, eff):
    """(effort, reason) the runner grants one Claude agent call: ("xhigh", why) or (None, "") for the model's own effort (high).
    - T3's settings.boost with effort xhigh, or the pacer's last-day boost: every Claude run except Haiku and Fable.
    - CRITICAL money areas: always on Opus, also on the Opus stand-in for a Fable row.
    - queue-65 (owner 19 Dec 2026 17:27-17:28): Fable 5.2 and Astra 6.3 are capped at high, so a Fable run (and any codex run)
      never gets xhigh: not for a boost, the last-day boost, CRITICAL money areas or a Fable row (the old "CRITICAL Fable item"
      grant is gone). pace.critical_xhigh applies to Opus 5.5 only. The Opus stand-in for a Fable row (Fable limit, owner 8 Dec
      11:51 / 9 Dec 12:30) and the M11-paced Opus run run Opus high as those decisions say, unless the areas are CRITICAL money.
    Gates, docs and runner items stay high. settings pace.critical_xhigh = false turns off the CRITICAL part only."""
    if not eff or eff.get("runner") != "claude" or "haiku" in str(eff.get("model")): return None, ""
    if high_capped(eff.get("model"), eff.get("runner")): return None, ""
    key = eff.get("key")   # Master Scaling Plan (Charlie, 22 Dec 2026): a models.json route that itself says xhigh (C3 sonnet-xhigh,
    if key in MODELS and str((MODELS.get(key) or {}).get("effort") or "").lower() == "xhigh":   # the C4/C6 opus-xhigh reviewer)
        return "xhigh", f"route {key}"   # runs at xhigh; an ad-hoc claude:<model> row is not a route and gets nothing here
    if boost_effort(eff.get("model")) in ("xhigh", "max"): return "xhigh", "boost"   # max is never used: a max boost grants xhigh
    if pace_boost_until(): return "xhigh", "last-day boost"
    if not pace_cfg()["critical_xhigh"]: return None, ""
    why = critical_item(id)
    if why == "CRITICAL money areas": return "xhigh", why
    return None, ""
def fable_rereview_done(id, url):
    """A P4 re-review row (settings.fable_only, rev-fable-*) on this same PR has finished clean. For a Claude-built item, whatever
    model ran it: with review_same_model on, a rev-fable row the owner moved to Opus (9 Dec 23:26 R7) is not fable_only but
    still counts.
    queue-65 Gate B (round-2 B1): for an item a codex runner built, only a rev-fable row on Fable itself counts. With
    review_same_model on, a rev-fable row moved to Opus neither waits nor swaps (fable_only is False), so this check is the
    only thing that keeps Opus from clearing needs-fable-review. Gate B applies when the item itself runs on codex
    (item_runner, which reads its route record), or when gate_b_rereview finds a codex row behind that rev-fable row, the same
    test that holds the row for Fable. That second test fails closed: one codex row on the PR is enough. "On Fable" means the
    row's model resolves to a Claude runner whose model names Fable; an unknown model, or a "fable" name on another runner
    (codex:..., opencode:...), never counts."""
    row = queue_row(id)
    gate_b = bool(row) and provider_of(item_runner(row)) == "codex"
    def on_fable(x):
        r = resolve_model(x["model"]) or {}
        return provider_of(r) == "claude" and "fable" in str(r.get("model", ""))
    return any(p4_rereview(x["id"]) and sget(x["id"], "pr") == url and status(x["id"]) == "done"
               and (on_fable(x) or not (gate_b or gate_b_rereview(x["id"])))
               for x in parse_tsv(QUEUE_TSV) if x["id"] != id)
def review_same_model():
    """Owner 9 Dec 22:28 R2 (and 23:26 R7): settings.review_same_model = true turns M10's automatic extra Fable review off.
    Only that switch is read here; the rest of the R2 routing lives on its own branch. False (the default) = the M10 Fable seat
    is on and fails closed."""
    return bool(SETTINGS.get("review_same_model"))
def fable_standin():
    """Owner 9 Dec 21:45 / 23:26 R7: while the Fable allowance is out, an Opus 5.5 high run of a Fable seat counts as the
    Fable review. settings.opus_for_fable_while_out = true turns it on; it ends by itself when the Fable pause ends."""
    return bool(SETTINGS.get("opus_for_fable_while_out")) and time.time() < pause_until("fable")
def m10_seat_on():
    """The M10 Fable seat applies (owner 9 Dec M10), unless the owner turned it off (R2 review_same_model)."""
    return not review_same_model()
def reviewers_for(it, runner):
    """Fresh reviewers, in order. Claude items: the same Claude model. OpenCode items: Gemini Argon (go-review); if the item
    touches money/wallet/on-chain/auth paths, an extra Opus 5.5 high review as well (owner 2026-12-08 19:10: Argon PLUS Opus).
    second_review and the M10 Fable seat apply to every runner, OpenCode included (rev-bq-07 bq7-001).
    queue-03 (research-12 F2): MONEY_RE reads the declared areas only, never the title (finding ids such as `money-curve-011` in a
    title sent docs items to the Claude pool). The optional review_model column only adds a reviewer: it runs first unless its
    model already reviews the item, and never replaces or removes one (the default Argon / same-Claude-model reviewer, Argon plus
    Opus for money OpenCode items, the Haiku extra Opus, second_review, the M10 seat). A weaker model there cannot downgrade a
    review gate (queue-03 review round 0)."""
    over = review_override(it)
    if runner["runner"] == "opencode":
        argon = resolve_model(runner.get("review", "go-review")) or resolve_model("opus")
        revs = [argon]
        if it["model"] == "fable" or money_areas(it) or money_item(it["id"], it["areas"]):
            for need in (argon, resolve_model("opus")):   # owner 2026-12-08 19:10: Argon PLUS Opus, whatever review_model says
                if need and not any(r.get("model") == need.get("model") for r in revs): revs.append(need)
    else:
        revs = [resolve_model(runner.get("review", "opus")) or resolve_model("opus")]
        if runner.get("pool") == "haiku" and money_areas(it) and not any(r.get("model") == "opus" for r in revs):
            revs.append(resolve_model("opus"))   # Haiku items on money/wallet/on-chain/auth/runner paths: extra Opus review (same rule as OpenCode, 8 Dec 19:10)
    # CRITICAL items get a second, different-model reviewer (owner 6 Dec #17 B, 8 Dec G10/N5/R6): settings.second_review = {id glob: model key}
    for pat, key in SETTINGS.get("second_review", {}).items():
        if fnmatch.fnmatch(it["id"], pat):
            if review_same_model():
                revs.append(dict(revs[0]))   # owner 9 Dec 22:28: the second review is a fresh session of the implementing model
                break
            x = resolve_model(key)
            if x and x.get("model") == revs[0].get("model"): x = resolve_model("fable" if "opus" in str(x.get("model")) else "opus")
            if x: revs.append(x)
            break
    # queue-65 (astra_cross_review): an Opus row's own reviewer becomes Astra, after second_review read it (its copy of the
    # implementing model stays an Opus session). Only while the codex lane can run it now; otherwise the Opus default stays.
    cross = astra_cross_reviewer(it, runner)
    if cross and revs and revs[0].get("model") == runner.get("model"): revs[0] = cross
    # queue-03: the review_model override is added in front, after the owner rules above have read the default reviewer
    # (revs[0]), so second_review's "fresh session of the implementing model" copy is never the override model.
    if over and not any(r.get("model") == over.get("model") for r in revs): revs.insert(0, over)
    # queue-65 (Gate B: mandatory Fable 5.2 high review): an Astra item on money paths gets the Fable seat (or the P4 hold) even
    # while the owner's R2 switch (review_same_model) has the M10 seat off for every other runner.
    if ((m10_seat_on() or runner.get("runner") == "codex") and not any("fable" in str(r.get("model")) for r in revs)
            and (money_item(it["id"], it["areas"]) or runner.get("key") == "money-astra-c6")):   # C6 route: the Fable seat always (22 Dec 2026)
        if time.time() < pause_until("fable") and not fable_standin():   # Fable is out and no stand-in counts: hold for a rev-fable row instead
            if not sget(it["id"], "needs-fable-review"): sset(it["id"], "needs-fable-review", now_s())
        else:
            fx = resolve_model("fable")
            if fx: revs.append(fx)   # owner 9 Dec M10: a money/wallet/on-chain/authority PR gets one Fable review; R2 turns it off (rf7-004)
    # Master Scaling A3: 5-PR Opus 5.6 xhigh shadow review on C5 (money-astra) alongside mandatory Fable high
    if runner.get("key") == MONEY_ASTRA and c5_opus_shadow_active(it):
        ox = resolve_model(c5_opus_shadow_cfg()["model"])
        if ox and not any(r.get("model") == ox.get("model") and r.get("effort") == ox.get("effort") for r in revs):
            revs.append(ox)
    return [codex_review_overflow(it, r) for r in revs]
DEFAULT_C5_OPUS_SHADOW = {"enabled": False, "target": 5, "model": "opus-xhigh", "tracker": "/home/bark/bark-context/c5-opus-shadow-tracker.tsv"}
C5_SHADOW_HEADER = "slot\titem_id\tpr_url\tcompleted_at\tfable_verdict\topus_xhigh_verdict\tagreement\tnotes\n"
def c5_opus_shadow_cfg():
    c = dict(DEFAULT_C5_OPUS_SHADOW, **(SETTINGS.get("c5_opus_shadow_review") or {}))
    c["enabled"] = bool(c.get("enabled", False))
    try: c["target"] = max(0, int(c.get("target", 5)))
    except Exception: c["target"] = 5
    c["model"] = str(c.get("model") or "opus-xhigh")
    c["tracker"] = str(c.get("tracker") or DEFAULT_C5_OPUS_SHADOW["tracker"])
    return c
def c5_opus_shadow_entries(path=None):
    p = path or c5_opus_shadow_cfg()["tracker"]
    out = []
    if not p or not os.path.isfile(p): return out
    try:
        for line in open(p, encoding="utf-8", errors="replace"):
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("slot\t"): continue
            parts = s.split("\t")
            if len(parts) >= 2: out.append(parts)
    except OSError: pass
    return out
def c5_opus_shadow_active(it):
    """Master Scaling A3: while the 5-PR C5 Opus 5.6 xhigh shadow review cohort has < target completed entries
    (or this item is already part of the cohort), add Opus 5.6 xhigh as a shadow reviewer alongside Fable high."""
    c = c5_opus_shadow_cfg()
    if not c["enabled"] or c["target"] <= 0: return False
    rows = c5_opus_shadow_entries(c["tracker"])
    item_id = (it or {}).get("id", "")
    if any(r[1] == item_id for r in rows): return True
    return len(rows) < c["target"]
def c5_opus_shadow_record(it, pr, reviewed, rev_runners):
    """Record a completed C5 (money-astra) dual Fable + Opus xhigh shadow review row idempotently."""
    c = c5_opus_shadow_cfg()
    if not c["enabled"] or c["target"] <= 0: return False
    fable_v = opus_v = None
    for ri, v, _txt in reviewed:
        if ri >= len(rev_runners): continue
        rr = rev_runners[ri] or {}
        m = str(rr.get("model", ""))
        if "fable" in m: fable_v = v
        elif m == "opus" and str(rr.get("effort", "")) == "xhigh": opus_v = v
    if fable_v is None or opus_v is None: return False
    path = c["tracker"]
    rows = c5_opus_shadow_entries(path)
    item_id = (it or {}).get("id", "")
    if any(r[1] == item_id for r in rows) or len(rows) >= c["target"]: return False
    slot = f"{len(rows) + 1}/{c['target']}"
    fv = f"b={fable_v[0]},h={fable_v[1]},o={fable_v[2]}"
    ov = f"b={opus_v[0]},h={opus_v[1]},o={opus_v[2]}"
    agree = "match" if (fable_v[0] == 0 and fable_v[1] == 0) == (opus_v[0] == 0 and opus_v[1] == 0) else "differ"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    need_hdr = not os.path.isfile(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8") as f:
        if need_hdr: f.write(C5_SHADOW_HEADER)
        f.write(f"{slot}\t{item_id}\t{pr or '-'}\t{now_s()}\t{fv}\t{ov}\t{agree}\tC5 shadow review (Fable high + Opus 5.6 xhigh)\n")
    return True

def codex_usage_reading():
    """Master Scaling Plan (22 Dec 2026): the last ChatGPT Pro 100 weekly reading, state/codex-usage.json
    {"weekly_pct": N, "resets_at": epoch, "at": epoch} (bqueue codex-usage writes it), or None when missing or unreadable."""
    try:
        d = json.load(open(P("state", "codex-usage.json"), encoding="utf-8"))
        return {"weekly_pct": float(d["weekly_pct"]), "resets_at": float(d["resets_at"]), "at": float(d.get("at") or 0)}
    except Exception: return None
def codex_weekly_guard(now=None):
    """(on, why): True while the Pro 100 week is at codex_review_overflow.pct or more with more than min_hours_left to its reset,
    on a reading not older than max_age_h; or while the codex pool is paused (a usage limit or a lost login)."""
    c = dict(DEFAULT_CODEX_OVERFLOW, **(SETTINGS.get("codex_review_overflow") or {}))
    if c.get("enabled") is False: return False, ""
    now = now or time.time()
    if now < pause_until("codex"): return True, "codex pool paused"
    u = codex_usage_reading()
    if not u or now - u["at"] > float(c.get("max_age_h", 36)) * 3600: return False, ""
    if u["weekly_pct"] >= float(c.get("pct", 80)) and u["resets_at"] - now > float(c.get("min_hours_left", 24)) * 3600:
        return True, f"Pro 100 week at {u['weekly_pct']:.0f}% with {(u['resets_at'] - now) / 3600:.0f} h to the reset"
    return False, ""
DEFAULT_CODEX_OVERFLOW = {"enabled": True, "pct": 80, "min_hours_left": 24, "max_age_h": 36, "routes": ["astra-review"], "to": "opus-xhigh"}
def codex_review_overflow(it, r):
    """Master Scaling Plan guardrail: a reviewer on one of codex_review_overflow.routes (the C1/C2 primary review, astra-review)
    moves to route "to" (Opus xhigh) while codex_weekly_guard is on, or when the item's worktree is outside the bark-agent
    sandbox (codex runs nowhere else). C5/C6 rows (money-astra, Fable and Opus reviews) are never moved."""
    c = dict(DEFAULT_CODEX_OVERFLOW, **(SETTINGS.get("codex_review_overflow") or {}))
    if not r or r.get("key") not in (c.get("routes") or []): return r
    on, why = codex_weekly_guard()
    if not on and not DRY and not in_agent_root(sget(it["id"], "wt-started") or ""): on, why = True, "worktree outside the bark-agent sandbox"
    if not on: return r
    to = resolve_model(str(c.get("to") or "opus-xhigh"))
    if not to: return r
    return dict(to, overflow_from=r.get("key"), overflow_why=why)
REBIND_AUTO_NOTE_RE = re.compile(r"new commits since the (?:last review|review or approval)")
def rebind_candidates(include_blocked=True):
    """Master Scaling Plan (auto rebind): done (and, with include_blocked, done-blocked) rows with a PR whose note is the label step's "new commits since the
    last review" note (and no owner hold). The rebind itself still runs all four queue-40 checks and refuses anything else."""
    out = []
    for it in parse_tsv(QUEUE_TSV):
        id = it["id"]
        if status(id) not in (("done", "done-blocked") if include_blocked else ("done",)) or not sget(id, "pr"): continue
        note = sget(id, "note") or ""
        if REBIND_AUTO_NOTE_RE.search(note) and not OWNER_NOTE_RE.search(note): out.append(id)
    return out
REBIND_TRANSIENT_RE = re.compile(
    r"cannot read |Try again later|cannot be fetched|gave no head SHA|changed while the checks ran|origin/\S+:", re.I)
def rebind_transient(lines):
    """True when a rebind refusal is a transient gh/git/read error. Those must be retried, never kept as a one-shot skip."""
    return bool(REBIND_TRANSIENT_RE.search("\n".join(lines or [])))
def rebind_all(apply=False, who="", skip_tried=False, include_blocked=True):
    """[(id, rc, lines)] for every rebind candidate. skip_tried: skip a row whose last refused --apply attempt saw the same note
    (the note names the PR head, so a new head is tried again); state/<id>/rebind-auto-tried keeps that note.
    PR-BQ-C: a transient refusal (GitHub unreadable, fetch failed) is not marked tried, so the next pass retries it."""
    res = []
    for id in rebind_candidates(include_blocked):
        note = sget(id, "note") or ""
        if skip_tried and sget(id, "rebind-auto-tried") == note: continue
        rc, lines = rebind(id, apply=apply, who=who)
        if apply and rc and not rebind_transient(lines): sset(id, "rebind-auto-tried", note)
        res.append((id, rc, lines))
    return res
def astra_cross_reviewer(it, runner):
    """queue-65: the Astra runner entry that reviews this row instead of a fresh Opus session, or None. Only for a row that runs
    on Opus itself (not Fable, Haiku or OpenCode, and not a routed Astra row) while settings astra_cross_review names it, and only
    while the codex lane can run now: the codex pool is not paused, and the item's worktree is in the bark-agent sandbox (codex
    runs nowhere else). Otherwise None, and the Opus default reviews as before."""
    if not (runner and runner.get("runner") == "claude" and runner.get("model") == "opus" and astra_flag("astra_cross_review", it.get("id"))):
        return None
    if time.time() < pause_until("codex"): return None
    if not DRY and not in_agent_root(sget(it["id"], "wt-started") or ""): return None
    return resolve_model("astra")
def fable_seat_counts(eff):
    """The review an agent call really ran fills the M10 Fable seat: it ran on Fable, or on the Opus stand-in while the owner's
    stand-in rule is on (R7). A run moved to Opus by M11 pacing ('fable-pace') does not count."""
    if "fable" in str(eff.get("model")) and not eff.get("fallback"): return True
    return eff.get("fallback") == "fable" and fable_standin()
def fable_seat_reviewed(id, url, head):
    """rev-bq-07 bq7-005: a clean review that filled the Fable seat saw exactly this PR head (this item, or another item on the
    same PR such as its rev-fable row). state/<id>/fable-reviewed-sha is written by the review loop."""
    if not head: return False
    if sget(id, "fable-reviewed-sha") == head: return True
    return any(x["id"] != id and sget(x["id"], "pr") == url and sget(x["id"], "fable-reviewed-sha") == head for x in parse_tsv(QUEUE_TSV))
def reviewer_for(it, runner): return reviewers_for(it, runner)[0]
def review_order(rev_runners):
    """queue-03 (research-12 F2): the order the reviewers of one round run in. A reviewer whose pool is paused by a usage limit
    goes after the ones that can run now, so a Claude pause does not hold an OpenCode item's Argon review (and the reverse).
    Indexes stay the reviewer numbers (review files, saved verdicts and the PR comments keep them); the paused reviewer still
    runs, after the pause (wait_pause shows why in the status)."""
    # a Fable reviewer runs on Opus during a Fable pause (owner 8 Dec 11:51), so only the pool pause (claude / opencode) counts
    return sorted(range(len(rev_runners)), key=lambda i: 1 if time.time() < pause_until(provider_of(rev_runners[i])) else 0)
def ci_unexpected_failures(id, url, head, labels=None):
    """Failed CI gates on the PR head other than the trunk's known red ones (settings known_trunk_red_gates) and the gates the
    owner waived for this item (owner_waived_gates).
    [] = CI fine; None = no conclusive result yet (no checks, one pending, a gh error, no head, or the later gates still being verified).
    Cached per head commit (and waiver set) only when conclusive. 9 Dec 2026: #57 was labeled ready-to-merge while gate 11 failed on its commits.
    rev-bq-03 bq3-002: pending/empty/gh-error never count as green; a cancelled check needs attention (not cached).
    rev-bq-03 bq3-001: check-all stops at the first red gate, so a known red gate hides every later one; the later gates are
    then run locally at the same head (verify_later_gates) and must pass.
    queue-23 (owner t183u, 10 Dec 2026): a waived gate is masked the same way (so the later gates must still pass), but only on a
    plain job failure (state FAILURE) that names it; a job with no gate name, a cancel, a timeout or a runner error is never waived.
    queue-18 (rev-bq-04): no check at all is [] only for a repo with "ci": "none" in repos.json (bq4-001); a failed job's log is
    parsed once (ci_job_read, bq4-008); a later-gates answer that says nothing about the head is never cached here (bq4-006)."""
    if not head: return None   # queue-23: no head to read CI on is inconclusive, never green
    waived = owner_waived_gates(id)
    key = f"ci-{head[:12]}" + waiver_tag(waived) + ci_full_tag(id, head) + ("-fci" if labels and "full-ci" in labels else "")   # t265: a label change drops the cached answer; queue-30 t252 M1: a light-run answer never stands for the full run
    known_tag = known_red_tag()   # queue-17 (bq5-012): an answer worked out under other known-red lists is read again
    cached = sget(id, key)
    if cached is not None and sget(id, key + ".known") == known_tag: return [x for x in cached.split("|") if x]
    r = sh(["gh", "pr", "checks", url, "--json", "name,bucket,link,state,workflow"], timeout=60)
    if gh_no_checks(r):
        # queue-18 (bq4-001): never cached, so a check that shows up later is read
        repo = (item_row(id) or {}).get("repo")
        if repo_ci_none(repo):
            ci_say(id, head, f"no CI check on {head[:8]}; repos.json sets \"ci\": \"none\" for {repo}, so its clean review alone decides (queue-18, bq4-001)")
            return []
        ci_say(id, head, f"no CI check on {head[:8]} yet; the label waits for CI (a repo with no CI workflow gets \"ci\": \"none\" in repos.json, queue-18)")
        return None
    if r.returncode not in (0, 8): return None   # 8 = some checks failed or pending; anything else is a gh error
    try: checks = json.loads(r.stdout)
    except Exception: return None
    if not checks or any(c.get("bucket") == "pending" for c in checks): return None   # CI not finished: not ready yet
    # The same check name can come from two workflow runs (push and pull_request). GitHub's merge box blocks on ANY failing
    # required check, even when its twin passed (BLOOM #78, 9 Dec: a 2-second push-run failure blocked the merge while the
    # runner showed ready-to-merge). So every failure counts. A failure whose twin passed in another run looks like a runner
    # flake: re-run that run's failed jobs once per run id and wait for the result.
    def _run_id(c):
        m = re.search(r"/actions/runs/(\d+)", c.get("link") or ""); return m.group(1) if m else ""
    passed = {(c.get("name"), _run_id(c)) for c in checks if c.get("bucket") == "pass"}
    reran = False
    for c in checks:
        rid = _run_id(c)
        if c.get("bucket") == "fail" and rid and any(n == c.get("name") and r != rid for n, r in passed) and not sget(id, f"ci-rerun-{rid}"):
            m = re.search(r"github\.com/([^/]+/[^/]+)/actions/runs/", c.get("link") or "")
            if m and rerun_failed_once(id, rid, m.group(1), head, c.get("name")) is not False: reran = True   # queue-30: current head only, once per run
    if reran: return None
    known = set(SETTINGS.get("known_trunk_red_gates", []))
    bad, masked, transient, jobs = [], [], False, []
    for c in checks:
        if c.get("bucket") == "cancel":
            if cancel_superseded(c, checks): continue   # t265: replaced by a newer run of the same check on this head
            bad.append(f"{c['name']}: cancelled (re-run it)"); transient = True; continue
        if c.get("bucket") != "fail": continue
        link = c.get("link") or ""
        m = re.search(r"github\.com/([^/]+/[^/]+)/actions/runs/(\d+)/job/(\d+)", link)
        names, parsed = [], None
        if m:
            parsed = ci_job_read(id, m.group(1), m.group(2), m.group(3))   # queue-18 (bq4-008): downloaded once per job, not per sync
            if parsed is None: return None   # log not readable now: inconclusive, try again later
            names = list(parsed["names"])
        wv = waived if c.get("state") == "FAILURE" else set()   # queue-23: a timed-out, errored or startup-failed job is never waived
        unknown = [n for n in names if n not in known and n not in wv]
        newlines = [x for n in names if n in known and n not in wv for x in unknown_red_lines(n, "", parsed["lines"][n])] if m else []
        if newlines: bad += [f"{c['name']}: {x}" for x in newlines] + [f"{c['name']}: {n}" for n in unknown]; continue
        if names and not unknown: masked += names; jobs.append(sorted(set(names)))
        bad += [f"{c['name']}: {n}" for n in unknown] if names else [c["name"]]
    bad = sorted(set(bad))
    if not bad and masked:
        # queue-23: with waivers, failed jobs can stop at different masked gates; then each job's own stop counts (later_gates_from)
        later = verify_later_gates(id, head, sorted(set(masked)), jobs if len({tuple(j) for j in jobs}) > 1 else None)
        if later is None: return None
        bad = later
        if later_inconclusive(later): transient = True   # queue-18 (bq4-006): a host fault blocks now, never for good
    if not transient: sset(id, key, "|".join(bad)); sset(id, key + ".known", known_tag)
    return bad
_ci_said = set()
def ci_say(id, head, why):
    """Log why the CI read of a head gave what it gave, once per item, head and reason (the label resync asks every 10 minutes)."""
    if (id, head, why) not in _ci_said:
        _ci_said.add((id, head, why)); log(f"{id}: CI, head={(head or '')[:8]}: {why}")
# ---------- later gates in a fresh detached checkout (queue-17: bq4-003 (d), bq5-006) ----------
# The item worktree is never touched. Before queue-17 the run used it.
# A hand fix or a fix round could change it during a run.
# And an untracked file gave a "not verified" that was cached for good (bq5-006).
# Now each run gets its own detached checkout of the head.
# No agent sandbox can reach its folder. Both Node legs run there with the PR base.
# The run checks the checkout again afterwards, then removes it.
LATER_TRIES = 2   # runs of one head in this runner process that end with no result (a checkout fault, a wrong node, a changed tree)
LATER_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")
_later = {"tries": {}, "said": set()}
def later_say(id, head, why):
    """Log why the later gates of a head wait, once per item, head and reason (the label resync asks again every 10 minutes)."""
    if (id, head, why) not in _later["said"]:
        _later["said"].add((id, head, why)); log(f"{id}: later gates, head={head[:8]}: {why}")
def later_asked_tag(stopped_at, jobs=None):
    """The inputs that pick the first later gate (later_gates_from). A result for other inputs is not reused.
    Examples: T3 changed known_trunk_red_gates, or Charlie waived one more gate."""
    asked = [sorted(set(stopped_at)), sorted(sorted(j) for j in jobs) if jobs else None]
    return hashlib.sha256(json.dumps(asked).encode()).hexdigest()[:16]
# ---------- queue-18 (rev-bq-04 bq4-006, bq4-009, bq4-011): host faults, one start at a time, nothing left after a restart ----------
# bq4-006: a run that ends with no gate's answer (a timeout, or a non-zero exit with no `failed:` line: npm ci against a registry
# that is down, an OOM kill, a full disk) says nothing about the head. Its text is still kept in later-gates-<head12> (queue-17),
# with a count in later-gates-<head12>.env. The head waits in-progress and runs again after a backoff. After the last try the PR
# gets needs-attention with a note that starts LATER_INCONCLUSIVE. ci_unexpected_failures never caches such an answer in ci-<head12>, so a
# fixed host turns it green with no files to delete. `bqueue recheck <id>` (ci_recheck) clears an item's CI answers by hand.
# bq4-009: one thread at a time decides whether to start a run (_LATER_START). A run outside the sandbox carries
# BQ_LATER_RUN=<id>:<mark> in its environment. state/<id>/later-gates.run names its folder. On a restart, kill_leftover_agents stops that group and
# removes the folder (later_gates_leftovers, also bq4-011). A sandboxed run's unit bqv-later-<id> is stopped there as before.
LATER_INCONCLUSIVE = "later gates inconclusive"   # an answer about the host, not the head: blocks now, never cached in ci-<head12>
LATER_ENV_TRIES = 3          # settings later_gates_env_tries: host-fault runs of one head and stop before needs-attention
LATER_ENV_BACKOFF_S = 900    # settings later_gates_env_backoff_s: the wait after the first such run; it doubles after each
LATER_ENV_BACKOFF_MAX_S = 6 * 3600
LATER_ENV_RE = re.compile(r"(\d{1,3}) (\d{1,12})")
LATER_RUN_FILE = "later-gates.run"   # state/<id>/later-gates.run: the run in progress (folder, clone, process group, mark)
LATER_RUN_ENV = "BQ_LATER_RUN"       # <id>:<mark> in the environment of a run outside the sandbox and of every process it starts
CI_RECHECK_KEY = "ci-recheck"        # set by `bqueue recheck`; a new value lets the runner retry a head it gave up on
CI_ANSWER_RE = re.compile(r"(?:ci|later-gates)-[0-9a-f]{12}(?:[-.][A-Za-z0-9_.-]*)?|ci-job-\d{1,20}-\d{1,20}")
_LATER_START = threading.Lock()
def later_inconclusive(res):
    """True when a later-gates answer is about the host, not the head (LATER_INCONCLUSIVE)."""
    return any(str(x).startswith(LATER_INCONCLUSIVE) for x in (res or []))
def _later_int(name, default, lo, hi):
    v = SETTINGS.get(name, default)
    return v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else default
def later_env_tries_max(): return _later_int("later_gates_env_tries", LATER_ENV_TRIES, 1, 10)
def later_env_backoff(n):
    """Seconds to wait after the n-th host-fault run of a head: later_gates_env_backoff_s, doubled after each run, at most 6 h."""
    return min(_later_int("later_gates_env_backoff_s", LATER_ENV_BACKOFF_S, 0, 86400) * 2 ** max(0, min(n, 20) - 1), LATER_ENV_BACKOFF_MAX_S)
def later_gates_env_failure(o, rc):
    """True when a finished run failed with no gate's answer: a timeout (rc 124), or a non-zero exit with no `failed: <gates>`
    line of check-all. A `failed:` line is a gate's answer about the head and is kept for good, as before."""
    if rc == 0: return False
    if rc == 124: return True
    return not any(re.match(r"failed: \S", ln.strip()) for ln in (o or "").splitlines())
def later_env_record(id, head):
    """(runs, epoch of the last one) of the host-fault runs kept for this head, or None. A record that does not parse counts as the
    limit reached: the PR waits for T3 (needs-attention), never for green."""
    v = sget(id, f"later-gates-{head[:12]}.env")
    if v is None: return None
    m = LATER_ENV_RE.fullmatch(v)
    return (int(m.group(1)), int(m.group(2))) if m else (later_env_tries_max(), 0)
def _later_try_key(id, head): return (id, head, sget(id, CI_RECHECK_KEY) or "")
def later_run_note(id, **fields):
    """Merge `fields` into state/<id>/later-gates.run. It is written before the checkout exists, so a restart finds the folder."""
    try: rec = json.loads(sget(id, LATER_RUN_FILE) or "{}")
    except ValueError: rec = {}
    if not isinstance(rec, dict): rec = {}
    rec.update(fields); sset(id, LATER_RUN_FILE, json.dumps(rec, sort_keys=True))
def later_run_valid(id, rec):
    """A run record is acted on only when every field is what verify_later_gates writes: the folder is this item's own
    later-gates folder (agent_tmpdir("later-<id>") in the sandbox, else a bq-later-<id>-* folder in the temp dir, not a link),
    the clone is an absolute path, the mark is 16 hex digits. Anything else is left alone (fail closed: nothing removed). A clone
    that is gone by now (a pruned worktree) is fine: its git steps fail harmlessly and the folder is still removed."""
    if not LATER_ID_RE.fullmatch(id or "") or not isinstance(rec, dict): return False
    d, src, box, pid, mark = rec.get("dir"), rec.get("src"), rec.get("sandboxed"), rec.get("pid", 0), rec.get("mark")
    if not isinstance(box, bool) or not isinstance(d, str) or not isinstance(src, str) or not os.path.isabs(src): return False
    if not isinstance(pid, int) or isinstance(pid, bool) or pid < 0 or not (isinstance(mark, str) and re.fullmatch(r"[0-9a-f]{16}", mark)): return False
    if box: return d == agent_tmpdir(f"later-{id}")
    return (os.path.dirname(d) == tempfile.gettempdir() and os.path.basename(d).startswith(f"bq-later-{id}-")
            and "/" not in os.path.basename(d) and not os.path.islink(d))
def _proc_group_members(pgid):
    """Pids whose process group is `pgid`, read from /proc (a process that ends while it is read is skipped)."""
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit(): continue
        try: stat = open(f"/proc/{p}/stat", "rb").read().decode("utf-8", "replace")
        except OSError: continue
        f = stat.rsplit(")", 1)[-1].split()
        if len(f) > 2 and f[2] == str(pgid): out.append(int(p))
    return out
def later_kill_group(id, pid, mark):
    """Stop process group `pid` when one of its processes carries BQ_LATER_RUN=<id>:<mark>, which is the run's own marker. A group with no
    such process (the run ended, or the number now belongs to another group) is never signalled. True when it was stopped."""
    want = f"{LATER_RUN_ENV}={id}:{mark}".encode()
    for p in _proc_group_members(pid):
        try: env = open(f"/proc/{p}/environ", "rb").read().split(b"\0")
        except OSError: continue
        if want in env: kill_group(pid); return True
    return False
def later_gates_leftovers():
    """On runner start, after kill_leftover_agents stopped the bqv-* units: a later-gates run the previous runner left behind (its
    record state/<id>/later-gates.run) is stopped and its checkout and folder are removed, so the next run is the only one
    (bq4-009) and no folder stays (bq4-011). Returns the ids whose record was read."""
    seen = []
    for f in sorted(glob.glob(P("state", "*", LATER_RUN_FILE))):
        id = os.path.basename(os.path.dirname(f)); seen.append(id)
        try: rec = json.loads(open(f, encoding="utf-8").read())
        except (OSError, ValueError): rec = None
        if not later_run_valid(id, rec):
            log(f"{id}: later gates: the run record state/{id}/{LATER_RUN_FILE} is not one the runner wrote; nothing was stopped or removed (queue-18)")
        else:
            killed = bool(rec.get("pid")) and not rec["sandboxed"] and later_kill_group(id, rec["pid"], rec["mark"])
            try:
                later_gates_clear(rec["src"], rec["dir"], rec["dir"] + "/wt", rec["sandboxed"], whole=True)
                log(f"{id}: later gates: {'stopped the run the previous runner left and ' if killed else ''}removed its folder {rec['dir']} (queue-18)")
            except Exception as e:
                log(f"{id}: later gates: leftover folder {rec['dir']} not removed: {type(e).__name__}: {scrub(str(e)[:120])}"); continue
        try: os.remove(f)
        except OSError: pass
    return seen
def ci_recheck(id):
    """`bqueue recheck <id>` (bq4-006): remove the item's cached CI answers (state/<id>/ci-<head12>*, later-gates-<head12>*, the
    per-job log parses ci-job-*) and a CI attention reason, and write ci-recheck. The next label sync reads CI on the PR head
    again, and the runner runs the later gates again, also for a head it gave up on. Returns the removed names, or None when
    the item has no state folder. Nothing else in state/<id> changes (ci-full-*, ci-rerun-*, reviewed-sha, ready-sha stay)."""
    if not LATER_ID_RE.fullmatch(id or ""): raise ValueError(f"not an item id: {id!r}")
    d = P("state", id)
    if not os.path.isdir(d) or os.path.islink(d): return None
    gone = []
    for n in sorted(os.listdir(d)):
        if CI_ANSWER_RE.fullmatch(n) and not os.path.isdir(os.path.join(d, n)):
            os.remove(os.path.join(d, n)); gone.append(n)
    if re.fullmatch(r"ci-[0-9a-f]{40}(?:-w[0-9a-f]{8})?(?:-k[0-9a-f]{8})?", sget(id, "attention-reason") or ""):
        sdel(id, "attention-reason"); gone.append("attention-reason")   # the next red read writes its note and comment again
    sset(id, CI_RECHECK_KEY, f"{now_s()} #{time.time_ns()}")
    log(f"{id}: bqueue recheck: {len(gone)} cached CI answer file(s) removed; the next label sync reads CI on the head again (queue-18)")
    return gone
def later_gates_src(id):
    """(git folder, sandboxed) to make the checkout from, or None.
    While it exists, that is the item worktree. It serves only as `git -C` for `git worktree add`.
    Nothing in it is read or changed. Without it, the agent clone of the item's repo is used.
    Agent paths run in the bark-agent sandbox. Others run as the runner's user, as before.
    An example is an adopted worktree outside /srv/bark-work."""
    wt = sget(id, "wt-started") or next((x["adopt"].split("|", 1)[0] for x in parse_tsv(QUEUE_TSV) if x["id"] == id and x["adopt"] not in ("-", "")), "")
    if wt and os.path.isdir(wt): return wt, in_agent_root(wt)
    repo = (item_row(id) or {}).get("repo"); clone = agent_repo_path(repo) if repo in REPOS else ""
    if clone and os.path.isdir(os.path.join(clone, ".git")): return clone, in_agent_root(clone)
    return None
def later_gates_have(src, sha):
    """True when the clone holds the commit. A missing one is fetched once, by SHA.
    That fetch writes no ref and no FETCH_HEAD. So the `origin/<branch>` refs of other lanes stay put."""
    if git(src, "cat-file", "-e", sha + "^{commit}").returncode == 0: return True
    git(src, "fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin", sha)
    return git(src, "cat-file", "-e", sha + "^{commit}").returncode == 0
def _sudo_n(args):
    """A command through `sudo -n` (root, or bark-agent with `-u`). It never raises."""
    try: return subprocess.run(["sudo", "-n"] + args, cwd="/", capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e: return subprocess.CompletedProcess(args, 1, "", str(e))
def later_gates_dirs(id, sandboxed):
    """(folder, checkout) for one run.
    Sandboxed, the folder is agent_tmpdir("later-<id>"): owned by bark-agent, mode 700.
    Only unit bqv-later-<id> binds it, as /tmp. No agent sandbox sees it, the item's own included.
    The end of an item run does not delete it. run_item removes only agent_tmpdir(<id>).
    Otherwise: a new mkdtemp folder of the runner's user, mode 700.
    Its name is fresh, so no planted folder or link is in the way."""
    if sandboxed:
        d = agent_tmpdir(f"later-{id}")
        _sudo_n(["install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, d])
        return d, d + "/wt"
    d = tempfile.mkdtemp(prefix=f"bq-later-{id}-")
    return d, d + "/wt"
def later_gates_clear(src, d, co, sandboxed, whole=False):
    """Remove the checkout with `git worktree remove --force`. Then remove its folder (as bark-agent when sandboxed).
    Then run `git worktree prune` in the clone. `whole` also removes the run's folder `d`.
    That folder holds the event file and the run's temp files."""
    git(src, "worktree", "remove", "--force", co)
    gone = d if whole else co
    if sandboxed: _sudo_n(["-u", AGENT_USER, "rm", "-rf", "--", gone])
    else: shutil.rmtree(gone, ignore_errors=True)
    git(src, "worktree", "prune")
def later_gates_run(id, co, d, cmd, sandboxed, mark="", timeout=None):
    """Run `cmd` in the checkout. Returns (rc, output).
    Sandboxed, it runs in unit bqv-later-<id> as bark-agent, with the checkout at /tmp/wt.
    queue-20: a box unit, with no token and only the item's clone, read-only (github.py sandbox_cmd).
    Otherwise it runs in a process group of the runner's user. TMPDIR is the run's folder.
    After `timeout` seconds (default later_gates_timeout_s), the unit or the group is stopped: rc 124. queue-39's trial merge
    passes its own stale_base_timeout_s. P1: a silent run (no stdout and no checkout writes) is also stopped after
    later_gates_inactivity_min (default 20, falling back to agent_inactivity_min).
    queue-18 (bq4-009): outside the sandbox the group carries BQ_LATER_RUN=<id>:<mark> and its pid goes into the run record,
    so a restarted runner stops it (later_gates_leftovers) instead of running the gates a second time next to it."""
    if sandboxed:
        p = subprocess.Popen(sandbox_cmd(f"later-{id}", "/tmp" + co[len(d):], ["bash", "-c", "export CI=true; " + cmd], "bqv"), cwd="/",
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    else:
        env = dict(os.environ, TMPDIR=d, CI="true", **({LATER_RUN_ENV: f"{id}:{mark}"} if mark else {}))
        p = subprocess.Popen(["bash", "-c", cmd], cwd=co, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", start_new_session=True, env=env)
        if mark: later_run_note(id, pid=p.pid)
    return _wait_later_gates(p, id, co, sandboxed, timeout)
def _later_poll_s():
    try: return max(0.05, float(SETTINGS.get("agent_poll_seconds", 15)))
    except Exception: return 15.0
def _later_inactivity_s():
    raw = SETTINGS.get("later_gates_inactivity_min", SETTINGS.get("agent_inactivity_min", 20))
    try:
        m = float(raw)
        return m * 60 if m > 0 else 0.0
    except Exception:
        try: return max(0.0, float(SETTINGS.get("agent_inactivity_min", 20))) * 60
        except Exception: return 20.0 * 60
def _stop_later_gates(p, id, sandboxed):
    if sandboxed:
        try: stop_unit(f"bqv-later-{id}")
        except Exception: pass
    try: kill_group(p.pid)
    except Exception: pass
def _wait_later_gates(p, id, co, sandboxed, timeout):
    """Poll later_gates until exit, wall-clock timeout, or inactivity. FakePopen in tests has no stdout: use communicate."""
    wall = float(timeout or SETTINGS.get("later_gates_timeout_s", 5400) or 5400)
    idle = _later_inactivity_s(); poll = _later_poll_s(); started = time.time()
    stdout = getattr(p, "stdout", None)
    if stdout is None or not hasattr(stdout, "read"):
        try:
            o, _ = p.communicate(timeout=wall); return p.returncode, o or ""
        except subprocess.TimeoutExpired:
            _stop_later_gates(p, id, sandboxed)
            try: o, _ = p.communicate(timeout=60)
            except Exception: o = ""
            return 124, o or ""
    chunks = []; lock = threading.Lock()
    def _read():
        try:
            while True:
                data = stdout.read(4096)
                if not data: break
                with lock: chunks.append(data)
        except Exception: pass
    th = threading.Thread(target=_read, daemon=True); th.start()
    last_n, last_mt, last_activity, last_out = 0, latest_worktree_mtime(co), started, started
    scan_after = min(60.0, idle / 2) if idle else 60.0
    while th.is_alive():
        left = wall - (time.time() - started)
        th.join(min(poll, max(0.05, left if left > 0 else 0.05)))
        with lock: n = sum(len(c) for c in chunks)
        now = time.time()
        if n > last_n:
            last_n, last_activity, last_out = n, now, now
        elif now - last_out >= scan_after:
            mt = latest_worktree_mtime(co)
            if mt > last_mt:
                last_mt, last_activity = mt, now
        if now - started >= wall or (idle and now - last_activity >= idle):
            why = "wall-clock timeout" if now - started >= wall else f"inactivity ({idle / 60:g} min with no stdout or checkout writes)"
            log(f"{id}: later_gates {why}; stopping the run")
            _stop_later_gates(p, id, sandboxed)
            th.join(60)
            try: p.wait(timeout=60)
            except Exception: pass
            with lock: o = "".join(chunks)
            return 124, o or ""
    try: p.wait(timeout=60)
    except Exception: pass
    with lock: o = "".join(chunks)
    rc = p.returncode if p.returncode is not None else 1
    return rc, o or ""
def verify_later_gates(id, head, stopped_at, jobs=None):
    """CI stopped at a known red (or owner-waived) gate: run `check-all.mjs --from <next gate>` at the same head,
    one at a time, in the background. `jobs`: the masked names per failed job when they differ (later_gates_from).
    Returns None while running or not possible yet, else the list of failures ([] = all later gates pass)."""
    # queue-17 (bq4-003 (d)): never in the item worktree. Each run gets a fresh detached checkout of `head`.
    # The PR base is passed in. The gates run on Node 22, then on Node 24. A pass needs both.
    # The checkout is checked again after the run, then removed.
    # A result is kept per head and per stop (`later-gates-<head12>` and its `.at` tag).
    # Some runs end with no result. Causes: no checkout, a wrong node version, a changed checkout.
    # The next label sync then tries again, at most LATER_TRIES times per head and runner process.
    # Nothing about the item worktree is ever cached (bq5-006).
    # queue-18 (bq4-006): a run that ended in a host fault (later_gates_env_failure) is kept with a count. It runs again after a
    # backoff, up to later_env_tries_max() runs; then the answer is LATER_INCONCLUSIVE (needs-attention, never cached in ci-<head12>).
    key = f"later-gates-{head[:12]}"; asked = later_asked_tag(stopped_at, jobs)
    res = sget(id, key)
    if res is not None and sget(id, key + ".at") == asked:
        env = later_env_record(id, head)
        if env is None: return [x for x in res.split("|") if x]   # a gate's answer or a pass, kept for this head and this stop
        n, at = env; most = later_env_tries_max()
        if n >= most:
            why = "; ".join(x for x in res.split("|") if x)[:240] or "no output"
            return [f"{LATER_INCONCLUSIVE} after {n} run(s) that ended in a host fault ({why}); T3 fixes the host, then runs `bqueue recheck {id}`"]
        due = at + later_env_backoff(n)
        if time.time() < due:
            later_say(id, head, f"run {n} of {most} ended in a host fault; next run after {_utc(due)}"); return None
    if not _IS_RUNNER[0]: return None   # only the runner process runs it (not `bqueue labels`)
    if not _LATER_START.acquire(blocking=False): return None   # queue-18 (bq4-009): another thread is deciding to start a run now
    try: return _later_gates_start(id, head, stopped_at, jobs, key, asked)
    finally: _LATER_START.release()
def _later_gates_start(id, head, stopped_at, jobs, key, asked):
    """verify_later_gates after its kept answer, run under _LATER_START: check, then start one run in the background (None), or answer."""
    if any(t.is_alive() for t in _verify.values()): return None   # one run at a time
    if not re.fullmatch(r"[0-9a-f]{40}", head or "") or not LATER_ID_RE.fullmatch(id or ""): return None   # never a path or a ref from odd input
    if _later["tries"].get(_later_try_key(id, head), 0) >= LATER_TRIES:
        later_say(id, head, f"gave up after {LATER_TRIES} runs"); return None
    src = later_gates_src(id)
    if not src:   # queue-18 (bq4-006): the host's fault, asked again at every label sync, so a restored clone needs no file deleted
        return [f"{LATER_INCONCLUSIVE}: no worktree or clone for this item (restore the agent clone, or run check-all --from manually)"]
    src, sandboxed = src
    if not sandboxed and sandbox_required():   # queue-28 (Q8 A point 3): no later-gate run as bark either; the result is inconclusive, so the label waits
        later_say(id, head, f"waits for the sandbox: {src} is outside the bark-agent sandbox, so the gates would run as bark, and "
                            "agent_user.require_sandbox is on (queue-28, Q8)"); return None
    if not later_gates_have(src, head): later_say(id, head, "head not in the clone yet"); return None
    show = git(src, "show", f"{head}:scripts/check-all.mjs")
    if show.returncode != 0: return ["later gates not verified: scripts/check-all.mjs not readable"]
    order = re.findall(r'^\s*\["([^"]+)",\s*\[', show.stdout or "", re.M)   # the head's own gate order, not a working tree's
    nxt = later_gates_from(order, stopped_at, jobs)
    if nxt is None: return [f"later gates not verified: {', '.join(stopped_at)} not in check-all.mjs"]
    if not nxt: sset(id, key, ""); sset(id, key + ".at", asked); return []
    if not os.access(NODE24, os.X_OK):   # queue-17: a missing Node 24 is the host's fault: inconclusive, never a cached result
        later_say(id, head, f"node24 missing at {NODE24}"); return None
    url = sget(id, "pr") or ""
    try: br = sh(["gh", "pr", "view", url, "--json", "baseRefOid", "-q", ".baseRefOid"], timeout=60) if url else None
    except subprocess.TimeoutExpired: br = None
    base = (br.stdout.strip() if br and br.returncode == 0 else "")
    if not re.fullmatch(r"[0-9a-f]{40}", base): return None   # PR base unknown right now: inconclusive, try again later
    # rev-bq-06 bq4-003 guard (ii) / bq6-002: CI tests GitHub's merge of the head into its base, this run tests the head. They are the
    # same tree only when the head already contains its base; otherwise no local pass. Conclusive: the CI step keeps it for this
    # head, so the PR stays needs-attention until the branch is updated (a new head).
    if not later_gates_have(src, base): later_say(id, head, f"base={base[:8]} not fetched yet"); return None
    anc = git(src, "merge-base", "--is-ancestor", base, head).returncode
    if anc == 1: return [f"later gates not verified: head {head[:8]} does not contain its PR base {base[:8]}; update the branch (bq4-003)"]
    if anc != 0: return None   # ancestry not readable right now: inconclusive, try again later
    tkey = _later_try_key(id, head)
    def no_result(why, detail=""):
        n = _later["tries"][tkey] = _later["tries"].get(tkey, 0) + 1
        log(f"{id}: later gates, head={head[:8]}: {why}; nothing recorded, try={n}/{LATER_TRIES}")
        if detail: log(f"{id}: later gates, head={head[:8]}: {detail}")
    def work():
        d = co = None; mark = os.urandom(8).hex()
        try:
            d, co = later_gates_dirs(id, sandboxed)
            sset(id, LATER_RUN_FILE, json.dumps({"dir": d, "src": src, "sandboxed": sandboxed, "pid": 0, "mark": mark}, sort_keys=True))   # bq4-009/011
            later_gates_clear(src, d, co, sandboxed)   # a checkout that a killed runner left behind
            add = git(src, "worktree", "add", "-q", "--detach", co, head)
            if add.returncode != 0 or git(co, "rev-parse", "HEAD").stdout.strip() != head:
                err = scrub(" ".join((add.stderr or "").split())[:160]).rstrip(".") or f"HEAD is not {head[:8]}"
                no_result("no fresh checkout", err); return
            log(f"{id}: stopped at {','.join(stopped_at)}; later gates from {nxt}, head={head[:8]} base={base[:8]}")
            log(f"{id}: running on node22 and node24 in a fresh checkout{' in unit bqv-later-' + id if sandboxed else ''}")
            rc, o = later_gates_run(id, co, d, later_gates_cmd(nxt, base, os.path.dirname(NODE24)), sandboxed, mark)
            # rev-bq-06 bq4-003 guard (i): the checkout must still be exactly `head` after the run, with no tracked change and no untracked
            # file outside Python caches. Otherwise the result is about some other tree and is discarded.
            now_head = git(co, "rev-parse", "HEAD").stdout.strip(); left = stray_files(co)
            if now_head != head or left is None or left:
                why = f"HEAD now {now_head[:8] or 'unreadable'}" if now_head != head else "git status failed" if left is None else f"{len(left)} changed or untracked file(s), first {left[0][:80]}"
                no_result("the checkout changed", scrub(why)); return
            m = LATER_NODE_MISMATCH_RE.search(o) if rc == LATER_NODE_MISMATCH else None
            if m: no_result(f"wrong node for node{m.group(1)}", scrub(m.group(0)[:120])); return
            if rc == 124: out = f"local check-all --from {nxt}: timed out"
            else:
                out = scrub(later_gates_failures(o, rc, nxt))   # queue-08: these lines reach the item note and its PR comment
                lg = P("logs", id, f"later-gates-{head[:12]}.log")
                try: open(lg, "w").write((o or "")[-200000:])
                except Exception: pass
                if secret_sweep(id, [lg]): secret_block_if_hit(id)   # queue-08: this log is written after the item ended
            if later_gates_env_failure(o, rc):
                # queue-18 (bq4-006): the count first, then the text: a runner killed in between leaves a retry, never a kept red
                prev = later_env_record(id, head) if sget(id, key + ".at") == asked else None
                n = min((prev[0] if prev else 0) + 1, 999)
                sset(id, key + ".env", f"{n} {int(time.time())}"); sset(id, key, out); sset(id, key + ".at", asked)
                most = later_env_tries_max()
                log(f"{id}: later gates from {nxt}, head={head[:8]}: ended in a host fault, run {n} of {most}: {out[:200]}; "
                    + (f"runs again after {_utc(time.time() + later_env_backoff(n))}" if n < most else "needs-attention until `bqueue recheck`"))
                return
            sset(id, key, out); sset(id, key + ".at", asked); sdel(id, key + ".env")   # the text first: in between, a retry
            log(f"{id}: later gates from {nxt}, head={head[:8]}: " + ("pass on node22 and node24" if not out else "failed"))
            if out: log(f"{id}: later-gates failures: {out[:200]}")
        except Exception as e: no_result("the run failed", f"{type(e).__name__}: {scrub(str(e)[:160])}")
        finally:
            if co:
                try: later_gates_clear(src, d, co, sandboxed, whole=True); sdel(id, LATER_RUN_FILE)   # a failed cleanup keeps the record for the restart
                except Exception as e: log(f"{id}: later gates, head={head[:8]}: cleanup failed: {type(e).__name__}: {str(e)[:120]}")
    th = threading.Thread(target=work, daemon=True, name=f"later-gates-{id}"); _verify[id] = th; th.start()
    return None
LABEL_TIME_FILES = ("start", "end")   # queue-42: written by run_item at the start and the end of each run of the row
def label_key(id):
    """queue-42: how recently the row worked on its PR, as a sortable pair (started, time). time is the newest mtime of
    state/<id>/start and state/<id>/end (the files hold minutes only; the mtime orders two rows of the same minute). A row with
    neither never started: (False, 0.0), older than any row that has. A status change alone (T3's setstatus, secret-clear, the
    merged-PR step) writes neither, so it never makes a row the newest: it is not work on the PR."""
    ts = []
    for k in LABEL_TIME_FILES:
        try: ts.append(os.path.getmtime(P("state", id, k)))
        except OSError: pass
    return (True, max(ts)) if ts else (False, 0.0)
def label_owners(items):
    """queue-42: {PR url: id of the row that owns its merge-signal label}, over the given queue rows. A PR named by one row: that
    row (as before). A PR named by several (a continuation such as test-curve-01b-protected-row on BLOOM #104): the row that
    most recently worked on it (label_key); a tie goes to the later row in file order. Before queue-42 the later row in file
    order always won, so a continuation filed above its original lost the label to the original's done-blocked owner note at
    every resync."""
    best = {}
    for n, it in enumerate(items):
        url = sget(it["id"], "pr")
        if not url: continue
        key = label_key(it["id"]) + (n,)
        if url not in best or key > best[url][0]: best[url] = (key, it["id"])
    return {u: v[1] for u, v in best.items()}
def label_want(id, st, note, want=None, secret_hit=None):
    """The label the item's own state asks for, before the PR is read (moved out of sync_merge_label unchanged, cw-label-resync-bulk)."""
    if not want and st in ("done", "done-blocked"):
        # owner-approved lifts any blocked status (CI on the head is still read below, queue-23). cleared (T3's note) never lifts an item
        # that waits on Charlie's decision (rev-bq-01 bq1-001).
        if owner_ok(id) or (sget(id, "cleared") and not OWNER_NOTE_RE.search(note)): want = "ready-to-merge"
    want = want or merge_signal_for(st, note)
    if secret_hit is None: secret_hit = os.path.lexists(P("state", id, "secret-hit"))
    if secret_hit and want in ("ready-to-merge", "needs-owner-decision"):
        # queue-08: while a possible secret is recorded for the item, its PR is never offered for merge and never sent to Charlie as
        # a question; an owner approval or T3's `cleared` note does not lift it. T3 looks first: `bqueue secret-clear <id>`.
        want = "needs-attention"
    return want
def label_settled(id, url, pr):
    """cw-label-resync-bulk: the label the PR keeps when a full sync_merge_label would change nothing, else None (run the full sync).
    pr is the PR's row in this poll's bulk open list (listed_pr). It answers only for a draft PR that already carries exactly the
    held label its item asks for (needs-attention or needs-owner-decision), with the comment posted. It never answers for a PR that
    is, or could turn, ready-to-merge, and writes nothing: every label, draft or note change goes through sync_merge_label, which
    reads the PR again. A missing or odd field gives None."""
    if not isinstance(pr, dict) or pr.get("url") != url or pr.get("isDraft") is not True: return None
    head, labels = pr.get("headRefOid"), pr.get("labels")
    if not isinstance(head, str) or not SHA_RE.fullmatch(head) or not isinstance(labels, list): return None
    names = [l.get("name") if isinstance(l, dict) else None for l in labels]
    if not all(isinstance(n, str) for n in names): return None
    have = set(names)
    if "on-hold" in have or sget(id, "on-hold"): return None
    st = status(id); note = sget(id, "note") or ""
    if not st or note == MAIN_RED_NOTE: return None
    want = label_want(id, st, note)
    if want == "ready-to-merge" and not owner_ok(id):
        # the review binding of sync_merge_label: the head is not the reviewed one, and the note for this head is written already
        rv = sget(id, "reviewed-sha") or ""
        rs = rv or ("" if sget(id, "ready-sha") else sget(id, "pushed-sha")) or ""
        if rs and rs != head and sget(id, "attention-reason") == f"{'reviewed' if rv else 'pushed'}-{head}": want = "needs-attention"
    if want not in ("needs-attention", "needs-owner-decision") or not sget(id, "attention-commented"): return None
    return want if have & set(MERGE_LABELS) == {want} else None
_LABEL_KEYS = ("pr", "status", "note", "owner-approved", "cleared", "on-hold", "reviewed-sha", "ready-sha", "pushed-sha",
               "attention-reason", "attention-commented", "secret-hit", "needs-fable-review", "fable-reviewed-sha",
               "ci-policy-note", "ci-full-sha", "ci-full-at")
_label_seen = {}   # url -> (id, label, head, state, poll, token): the last full sync left this PR a held draft
def _label_token(id, new=False):
    """The token of the item's latest full label sync, kept on disk so that a sync by another process (bqueue labels) is seen."""
    path = P("state", "label-sync", id + ".tok")
    try:
        if new:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tok = os.urandom(8).hex()
            with open(path, "w") as f: f.write(tok)
            return tok
        with open(path) as f: return f.read() or None
    except OSError: return None
def _label_state(id): return tuple(sget(id, k) for k in _LABEL_KEYS) + (os.path.lexists(P("state", id, "secret-hit")),)
def label_unchanged(id, url, pr):
    """label_settled, but only when the last full sync of this PR in an earlier poll left it held with that label at that head,
    and none of the item's approval, binding or label state changed since. Any later full sync replaces or drops that record."""
    seen = _label_seen.get(url)
    if not seen or seen[0] != id or seen[4] >= _gh_poll_id[0] or not seen[5] or _label_token(id) != seen[5]: return None
    got = label_settled(id, url, pr)
    if got is None or got != seen[1] or pr.get("headRefOid") != seen[2] or _label_state(id) != seen[3]: return None
    return got
_NOT_OWNER_LOGGED = set()
def sync_merge_label(id, want=None):
    """Make the PR's merge-signal label (and draft state) match the item status. Never raises on gh errors; logs them.
    queue-42: a row whose PR another queue row worked on more recently (label_owners, label_key) changes nothing and returns
    None, so a status change of the older row cannot overwrite the label. On a tie of label_key (two rows that never started,
    or the same mtime) the row syncs as before queue-42; only the resync and `bqueue labels` need one owner and take the later row."""
    if DRY: return None
    url = sget(id, "pr")
    if not url: return None
    _label_seen.pop(url, None)
    token = _label_token(id, new=True)
    before = _label_state(id); poll = _gh_poll_id[0]
    rows = parse_tsv(QUEUE_TSV)
    owner_row = label_owners(rows).get(url)
    if owner_row and owner_row != id and label_key(owner_row) > label_key(id):
        if (id, owner_row) not in _NOT_OWNER_LOGGED:
            _NOT_OWNER_LOGGED.add((id, owner_row)); log(f"{id}: merge-label: {owner_row} worked on {url} more recently and owns its label; label left alone (queue-42)")
        return None
    if any(x["id"] == id and kind_of(x) == "research" for x in rows): return None  # research items never label a PR (bq1-015)
    st = status(id) or "queued"
    note = sget(id, "note") or ""
    secret_hit = os.path.lexists(P("state", id, "secret-hit"))
    want = label_want(id, st, note, want, secret_hit)
    info = pr_info(url)
    if info is None: log(f"{id}: merge-label: cannot read {url}"); return None
    secret_hit = secret_hit or os.path.lexists(P("state", id, "secret-hit"))
    if secret_hit and want in ("ready-to-merge", "needs-owner-decision"): want = "needs-attention"
    if info.get("state") != "OPEN":
        if info.get("state") == "MERGED" and st == "done-blocked" and not secret_hit:   # audit 9 Dec: 11 merged items still showed as stuck
            setstatus(id, "done", f"PR merged by Charlie (was done-blocked: {note[:120]})")
        return "closed"
    have = {l["name"] for l in info.get("labels", [])}
    pr_files_note_base(url, str(info.get("baseRefOid") or ""))   # queue-37 (rev-bq-08 L2): a retargeted PR's files are read again below
    if "on-hold" in have or sget(id, "on-hold"):  # a manual on-hold always wins; the runner never readies it (bq1-006)
        others = [l for l in MERGE_LABELS if l != "on-hold" and l in have]
        if others or "on-hold" not in have:
            cmd = ["gh", "pr", "edit", url] + ([] if "on-hold" in have else ["--add-label", "on-hold"])
            for l in others: cmd += ["--remove-label", l]
            r = sh(cmd, timeout=60)
            if r.returncode != 0: log(f"{id}: on-hold label edit failed on {url}: {r.stderr.strip()[:200]}")
            else: log(f"{id}: on-hold: other status labels removed on {url}")
        if not info.get("isDraft"):
            r = sh(["gh", "pr", "ready", url, "--undo"], timeout=60)
            if r.returncode == 0: log(f"{id}: on-hold: PR returned to draft {url}")
        return "on-hold"
    head = info.get("headRefOid") or ""
    row = item_row(id); policy = ci_policy_repo(row)   # queue-30: the CI-load rules apply to this PR (BLOOM by default)
    if policy: main_red_note_sync(id)
    owner = owner_ok(id)   # queue-23 (owner t183u, 10 Dec 2026): an approval lifts the review-binding check and the P4/M10 Fable hold below, never CI
    if want == "ready-to-merge" and head and not owner:
        # rev-bq-04 bq1-002 (c): the green label needs the PR head to be the commit the last clean review saw, checked before CI
        # (CI can turn green an hour after the review). Fallback before the label is bound: the runner's own last push.
        rv = sget(id, "reviewed-sha") or ""
        rs = rv or ("" if sget(id, "ready-sha") else sget(id, "pushed-sha")) or ""
        if rs and rs != head:
            want = "needs-attention"
            # queue-17 (rev-bq-05 bq5-005): the note names the file the check read.
            # It also gives the whole recipe (HOWTO.md, Review binding).
            # Deleting reviewed-sha alone falls back to pushed-sha. Then the note is written again.
            tag = f"{'reviewed' if rv else 'pushed'}-{head}"
            if sget(id, "attention-reason") != tag:
                if rs.startswith("dirty:"): why = "the last review saw uncommitted changes"
                elif rv: why = f"new commits since the last review (reviewed {rs[:8]}, now {head[:8]})"
                else: why = f"new commits since the runner's last push (state/{id}/pushed-sha {rs[:8]}, now {head[:8]})"
                sset(id, "attention-reason", tag)
                # queue-40 (rev-bq-08 L4): after a pure main merge into a reviewed branch the path is `bqueue rebind`, which proves the
                # merge and the unchanged PR diff before it moves the binding; the hand recipe stays for a hand fix T3 re-checked
                pure = (f"If only main was merged in, `bqueue rebind {id}` checks that the PR diff is unchanged and, with --apply, moves "
                        f"reviewed-sha, ready-sha and fable-reviewed-sha to the PR head (docs/howto.d/queue-40-rebind-check.md). Otherwise, after"
                        if rv and not rs.startswith("dirty:") else "After")
                sset(id, "note", f"{why}. It needs a fresh review before merge. "
                                 f"{pure} re-checking, T3 deletes state/{id}/reviewed-sha and state/{id}/ready-sha. "
                                 f"Then T3 writes the new head into state/{id}/pushed-sha (HOWTO.md, Review binding).")
                try: os.remove(os.path.join(sdir(id), "attention-commented"))
                except Exception: pass
    if want == "ready-to-merge" and sget(id, "needs-fable-review") and not owner and not fable_rereview_done(id, url):
        want = "in-progress"   # owner 9 Dec P4 / rev-bq-03 bq3-005: queue rev-fable-<id> (fable_only, adopts this PR) after the Fable reset
        if not str(note).startswith("P4:"): sset(id, "note", "P4: review clean on opus during the Fable fallback; waits for the extra Fable review after the reset (queue rev-fable-" + id[:38] + ")")
    if want == "ready-to-merge" and head and not owner and m10_seat_on() and money_item(id, head=head) and not fable_seat_reviewed(id, url, head):
        # rev-bq-07 bq7-005: M10 again at label time, by the files at this head (unknown files count as money): a money PR goes green
        # only after a clean review that filled the Fable seat saw this exact head. Re-checked on every label sync, so a fix push
        # that adds money files needs that review again (rf7-003).
        want = "in-progress"
        if not str(sget(id, "note") or "").startswith("P4/M10:"):
            sset(id, "note", f"P4/M10: money PR with no clean Fable-seat review at head {head[:8]}; waits for one (queue rev-fable-{id[:38]}, or a dated owner decision)")
    seen = sget(id, "ready-sha")
    if want == "ready-to-merge" and head and owner and not seen:
        # queue-23 review: an owner approval skips the reviewed-sha check, so it is bound to the PR head at the first label sync after it,
        # before CI is read (where the label used to be given at once). Otherwise a push made while CI at the approved head is pending or
        # red would go green unreviewed once its own CI passed. Non-owner items get ready-sha with the label, as before.
        sset(id, "ready-sha", head); seen = head
    if want == "ready-to-merge" and head and seen and seen != head:
        # the green label is bound to the commit it was given for; later pushes need a fresh look (bq1-002). T3 deletes state/<id>/ready-sha after re-checking.
        # queue-23: checked before CI is read and for owner-approved items too, so a push after the label or the approval needs a fresh look at once;
        # after T3's re-check, CI on the new head decides.
        want = "needs-attention"
        if sget(id, "attention-reason") != head:
            sset(id, "attention-reason", head); sset(id, "note", f"new commits since the review or approval (was {seen[:8]}, now {head[:8]}): needs a fresh review before merge")
            try: os.remove(os.path.join(sdir(id), "attention-commented"))
            except Exception: pass
    def _policy_note(pwant, pnote):
        if pnote and sget(id, "note") != pnote:
            if sget(id, "note") != sget(id, "ci-policy-note"): sset(id, "note-before-ci-policy", sget(id, "note") or "")
            sset(id, "note", pnote); sset(id, "ci-policy-note", pnote)
            if pwant == "needs-attention":
                sset(id, "attention-reason", f"ci-policy-{head}")
                try: os.remove(os.path.join(sdir(id), "attention-commented"))
                except Exception: pass
        elif not pnote and pwant == "ready-to-merge" and sget(id, "ci-policy-note") and sget(id, "note") == sget(id, "ci-policy-note"):
            sset(id, "note", sget(id, "note-before-ci-policy") or ""); sdel(id, "ci-policy-note"); sdel(id, "note-before-ci-policy")   # its own hold note goes
    if want == "ready-to-merge" and head and policy:
        # queue-30: MAIN-RED, the full-CI request (once per reviewed head) and the plan-A job rule, before the usual CI read
        pwant, pnote = ci_policy_gate(id, row, url, head, have)
        _policy_note(pwant, pnote)
        want = pwant
    if want == "ready-to-merge":
        # queue-23 (owner t183u, 10 Dec 2026; bark-recon #67 was merged on this label while its gates jobs had failed at its head): CI on the
        # current head is read for every item, owner-approved or not. An approval waives review findings or the gates it names, never CI.
        bad = ci_unexpected_failures(id, url, head, have)
        if bad is None: want = "in-progress"
        elif bad:
            want = "needs-attention"
            waived = owner_waived_gates(id)
            legacy = f"ci-{head}" + waiver_tag(waived)
            reason = legacy + "-" + known_red_tag()   # queue-37 (rev-bq-08 N1): new known-red lists write the note again
            if sget(id, "attention-reason") == legacy:
                sset(id, "attention-reason", reason)   # a reason from before queue-37 takes the tag, with no new note or comment
            elif sget(id, "attention-reason") != reason:
                sset(id, "attention-reason", reason)
                why = "review clean but CI fails beyond the known trunk line"
                if later_inconclusive(bad): why = f"CI on {head[:8]} is not settled: the local later gates gave no answer (a host fault, not the PR)"   # queue-18 (bq4-006)
                elif owner: why = (f"owner-approved, but CI on {head[:8]} fails beyond the known trunk line"
                                 + (f" and the waived gates ({', '.join(sorted(waived))})" if waived else "") + " (an approval never stands in for CI)")
                sset(id, "note", f"{why}: {'; '.join(bad)[:200]}")
                try: os.remove(os.path.join(sdir(id), "attention-commented"))
                except Exception: pass
    sb_wait = False
    if want == "ready-to-merge" and head:
        # queue-39 (rev-fable-mig-14 H1): CI ran on the PR, not on the PR merged into today's main. When main moved since, a trial
        # merge with main (conflicts, then settings.stale_base_checks on the merged tree) decides before the label goes green and
        # before a trunk-mode full-CI request, so a head that conflicts never starts its full run
        want, snote, stag = stale_base_gate(id, row, head)
        stale_base_note(id, want, snote, stag)
        sb_wait = want == "in-progress"   # only a wait: the PR keeps its draft state below (leaving draft again would start a CI run, t240)
    pmode = ci_mode(row["repo"]) if policy and head else ""
    trunk = pmode == "trunk"
    # fix round 2: a manual-mode record is no trunk-mode request. fix1: at an unknown mode (main's ci.yml unreadable) a runner
    # request is treated like a trunk-mode one here: never back to draft and out again at that head (a second full run)
    trunk_asked = pmode in ("trunk", "unknown") and ci_runner_requested(id, head)
    def _secret_now():
        return os.path.lexists(P("state", id, "secret-hit"))
    if want in ("ready-to-merge", "needs-owner-decision") and (secret_hit or _secret_now()): want = "needs-attention"
    if want == "ready-to-merge" and trunk and not trunk_asked:
        # queue-30 (t240 trunk mode): this label step is the full-CI request. Out of draft only (t252 H1): leaving draft starts the
        # one full run; "ready-to-merge added to a draft" would start a second in the same group and cancel the first (t239).
        # t252 M1: the CI just read was the light run, so the label is not green yet: it stays in-progress until the run that
        # leaving draft started is 8/8 (ci_policy_gate -> ci_full_run_state). The later label on a PR out of draft is label-only.
        at = ci_request_time()
        if info.get("isDraft"):
            r = sh(["gh", "pr", "ready", url], timeout=60)
            if r.returncode != 0: log(f"{id}: gh pr ready failed on {url}: {r.stderr.strip()[:200]}"); return None
            info["isDraft"] = False; log(f"{id}: PR marked ready for review {url} (trunk mode: this starts the one full CI run of {head[:8]})")
        else: at = "any"   # out of draft already (by hand): a non-draft head always ran full, so any CI run on it counts
        sset(id, "ci-full-sha", head); sset(id, "ci-full-at", at); sdel(id, "ci-full-needed"); trunk_asked = True
        log(f"{id}: full CI requested on {url} head {head[:8]} by the ready-to-merge step (trunk mode; reviews clean on this head; queue-30)")
        want = "in-progress"
        _policy_note(want, f"full CI requested at {head[:8]} (out of draft); ready-to-merge waits for 8/8 from that run (t252 M1)")
    if want == "ready-to-merge" and trunk and info.get("isDraft"):
        # fix1: trunk mode, back in draft at a head whose one full run the runner already requested and that run is 8/8 (drafted
        # by hand, or a withdraw whose push failed). Out of draft would start a second full run on the same head, and
        # ready-to-merge added to a draft starts one too: neither is done. T3 decides; the label stays in-progress.
        want = "in-progress"
        _policy_note(want, f"trunk mode: back in draft at {head[:8]}, whose one full run was requested and is 8/8; the runner does not "
                           f"take it out of draft again (that starts a second full run on the same head). T3: take it out of draft by hand "
                           f"if a second run is acceptable; ready-to-merge then follows 8/8 of the newest run (queue-30)")
    if want == "ready-to-merge" and info.get("isDraft"):
        # t252 H1 on every path (fix round 2): out of draft before the label edit (plan A or manual mode: neither event starts a
        # run there; trunk mode is held above)
        r = sh(["gh", "pr", "ready", url], timeout=60)
        if r.returncode != 0: log(f"{id}: gh pr ready failed on {url}: {r.stderr.strip()[:200]}")
        else: info["isDraft"] = False; log(f"{id}: PR marked ready for review {url}")
    if want != "needs-attention" and not secret_hit and _secret_now():
        want = "needs-attention"   # recorded while the PR was taken out of draft: the draft step below puts it back
        trunk_asked = sb_wait = False; pmode = ""
    if want == "ready-to-merge" and head and not seen: sset(id, "ready-sha", head)   # non-owner items: bound only when the green label is really given
    cmd = ["gh", "pr", "edit", url]
    if want not in have: cmd += ["--add-label", want]
    for other in MERGE_LABELS:
        if other != want and other in have: cmd += ["--remove-label", other]
    ok = True
    if len(cmd) > 4:
        r = sh(cmd, timeout=60)
        ok = r.returncode == 0
        if r.returncode != 0: log(f"{id}: merge-label edit failed on {url}: {r.stderr.strip()[:200]}")
        else: log(f"{id}: merge label -> {want} on {url}")
    if want != "needs-attention" and not secret_hit and _secret_now():
        # A secret recorded during the readiness writes: take the readiness back at once.
        drop = [l for l in MERGE_LABELS if l != "needs-attention" and (l == want or l in have)]
        r = sh(["gh", "pr", "edit", url, "--add-label", "needs-attention"] + [x for l in drop for x in ("--remove-label", l)], timeout=60)
        ok = ok and r.returncode == 0
        if r.returncode != 0: log(f"{id}: merge-label edit failed on {url}: {r.stderr.strip()[:200]}")
        else: log(f"{id}: merge label -> needs-attention on {url} (a possible secret was recorded)")
        if want == "ready-to-merge" and head and not seen: sdel(id, "ready-sha")
        want = "needs-attention"; trunk_asked = sb_wait = False; pmode = ""
    # queue-18 (rev-bq-04 bq4-010): a PR out of draft under any other label goes back to draft too (made ready by hand, or a label
    # edit that failed after `gh pr ready`). Not where leaving draft starts a full CI run (trunk mode, or a mode not known yet):
    # there a PR out of draft by hand keeps its one full run (the trunk step above counts it), as before queue-18.
    draft_starts_ci = bool(policy and head) and pmode in ("trunk", "unknown")
    if want != "ready-to-merge" and not info.get("isDraft") and not trunk_asked and not sb_wait and ("ready-to-merge" in have or not draft_starts_ci):
        # queue-30: not at a head whose full run was requested in trunk mode: going back out of draft would request a second one.
        # queue-39: nor while the trial merge with a moved main has no answer yet: a green PR waits under in-progress, out of draft
        r = sh(["gh", "pr", "ready", url, "--undo"], timeout=60)   # rev-bq-03 bq3-003: no longer ready -> back to draft
        ok = ok and r.returncode == 0
        if r.returncode == 0: info["isDraft"] = True
        if r.returncode == 0: log(f"{id}: PR returned to draft ({want}) {url}" + ("" if "ready-to-merge" in have else " (it was out of draft without ready-to-merge, bq4-010)"))
    if want in ("needs-attention", "needs-owner-decision") and not sget(id, "attention-commented"):
        note = sget(id, "note") or st
        cf = P("state", id, "attention-comment.md")
        who = ("Charlie: the question(s) are under \"Needs Charlie's decision\" in the review comment on this PR. Answer in chat with T3; "
               "T3 then marks the PR `ready-to-merge` or queues the follow-up." if want == "needs-owner-decision"
               else "Nothing for Charlie to do: T3 or an agent fixes this and the label changes when it is resolved.")
        open(cf, "w").write(scrub(f"**Queue: {want}** (item `{id}`, status `{st}`).\n\nWhat blocks it: {note}\n\n{who}\n\n"
                                  "Do not merge this PR until the label is `ready-to-merge`.\n"))   # queue-08: the note can quote agent or CI text
        r = sh(["gh", "pr", "comment", url, "--body-file", cf], timeout=60)
        if r.returncode == 0: sset(id, "attention-commented", now_s())
        else: log(f"{id}: {want} comment failed on {url}: {r.stderr.strip()[:200]}")
    if ok and want in ("needs-attention", "needs-owner-decision") and info.get("isDraft") is True and head:
        after = _label_state(id)
        # Keep the record only if the approval and binding state is what this sync started from.
        if all(before[_LABEL_KEYS.index(k)] == after[_LABEL_KEYS.index(k)] for k in ("pr", "status", "owner-approved", "cleared", "on-hold", "reviewed-sha", "ready-sha", "pushed-sha", "secret-hit")):
            if token and _label_token(id) == token: _label_seen[url] = (id, want, head, after, poll, token)
    return want
def full_ci_item(id, it, head):
    """t247: money_item() (fails closed on unknown files), or the areas or the PR's changed files match settings.fable_paths or a
    gate / protected-changes path (CI_FULL_PATHS, settings.full_ci_paths). Unknown changed files count: more CI, never less."""
    if money_item(id, it.get("areas"), head=head): return True
    paths = [str(p) for p in list(SETTINGS.get("fable_paths") or []) + list(SETTINGS.get("full_ci_paths", CI_FULL_PATHS))]
    if any_overlap(areas_of(it), paths): return True
    files = pr_changed_files(id, head)
    if files is None: return True
    return any(file_in_area(f, p) for f in files for p in paths)
def ci_policy_gate(id, it, url, head, have):
    """queue-30: the CI-load rules for a PR whose label would turn ready-to-merge (reviewed-sha and ready-sha already checked).
    Returns (want, note): want stays "ready-to-merge" when the usual CI read decides next, "in-progress" holds the label,
    "needs-attention" when a required job failed. note is None to leave the item's note alone."""
    if main_red():   # t248: no ready-to-merge and no full CI request while main is red
        if sget(id, "note") != MAIN_RED_NOTE: sset(id, "note-before-main-red", sget(id, "note") or ""); sset(id, "note", MAIN_RED_NOTE)
        return "in-progress", None
    mode = ci_mode(it["repo"])
    if mode == "unknown":
        # fix1: main's ci.yml was never readable: never fall back to the light run for a PR the runner already requested (t252 M1)
        if ci_runner_requested(id, head):
            return "in-progress", f"full CI requested at {head[:8]}, but main's ci.yml is unreadable, so the CI mode is unknown; ready-to-merge waits until it is readable (T3 checks the runner's checkout; queue-30)"
        return "ready-to-merge", None   # no runner request: nothing to protect; no new request while the mode is unknown
    done = sget(id, "ci-full-sha") == head if mode == "manual" else ci_runner_requested(id, head)   # the record is tied to its mode
    if mode == "manual":
        if not done and ci_request_ok(id, head):
            sset(id, "ci-full-sha", head); sset(id, "ci-full-needed", head); sdel(id, "ci-full-at")   # no runner request: no full-run read
            log(f"{id}: full CI needed on {url} head {head[:8]} (reviews clean on this head); T3: dispatch ci.yml once by hand (state/{id}/ci-full-needed; queue-30, no runner dispatch)")
        return "ready-to-merge", None
    if mode == "trunk":
        # before the request: the light CI read decides, then the label step makes the request (out of draft) and holds in-progress;
        # after it: 8/8 from the run that leaving draft started (t252 M1), never the light-run answer
        if done: return stale_merge_gate(id, it, url, head, *ci_full_gate(id, url, head, "trunk mode", mode))
        if not ci_request_ok(id, head): return "in-progress", ci_request_block_note(id, head, mode)
        return "ready-to-merge", None
    # plan-a, and two-tier (queue-45, t296): the same rules; only the CI read of a two-tier run differs (per run, not per mode)
    if not full_ci_item(id, it, head):
        st = ci_ordinary_run_state(id, url, head)
        if st == "pass": return "ready-to-merge", None
        if isinstance(st, tuple): return "needs-attention", f"CI on {head[:8]}: {st[1]}"
        if isinstance(st, list):
            rule = ("an ordinary PR needs CI result plus build (22) and gates (22), or light on a PR the runner also classifies light, green on the reviewed head, t296"
                    if ci_read_layout(id, head) == "two-tier" else "an ordinary PR needs build (22) and gates (22) green on the reviewed head, t247")
            return "needs-attention", f"CI on {head[:8]} failed: {', '.join(st)} ({rule})"
        return "in-progress", None
    if "full-ci" not in have:
        if done and (sget(id, STALE_MERGE_KEY) or "").split(" ", 1)[0] == head:
            # queue-56: the runner took full-ci off for its own main merge at this head and the push failed (or GitHub still shows
            # this head): needs-attention with the same note as while the label was on; any other answer waits as below
            w, n = stale_merge_gate(id, it, url, head, *ci_full_gate(id, url, head, "t247", mode))
            if w == "needs-attention": return w, n
        if done: return "in-progress", f"full-ci was requested once on {head[:8]} and the label is gone; not requested twice (T3 looks; queue-30)"
        if not ci_request_ok(id, head): return "in-progress", ci_request_block_note(id, head, mode)
        light = ci_unexpected_failures(id, url, head)
        if light is None: return "in-progress", None   # the light run on this head is still going: never replace a run in progress (t239)
        if light: return "ready-to-merge", None          # red light run: the usual CI read marks it needs-attention; no full run for it
        at = ci_request_time()
        r = sh(["gh", "pr", "edit", url, "--add-label", "full-ci"], timeout=60)
        if r.returncode != 0: log(f"{id}: full-ci label failed on {url}: {r.stderr.strip()[:200]}"); return "in-progress", None
        sset(id, "ci-full-sha", head); sset(id, "ci-full-at", at); sdel(id, "ci-full-needed")
        log(f"{id}: full-ci label added on {url} at head {head[:8]} (money, protected or gate PR, reviews clean on this head); ready-to-merge waits for {ci_full_words(id, head, mode)} (t247)")
        if not ci_head_label_trigger(it["repo"], url, head):
            # t266: the label cannot start a run on this head. queue-30e: the runner dispatches ci.yml once on the PR branch after the
            # label time (ci_full_gate -> ci_dispatch_full_once), unless a run exists; when it cannot, the note asks T3
            sset(id, "ci-full-dispatch-needed", head); sset(id, "ci-full-dispatch-branch", "")
            try: b = sh(["gh", "pr", "view", url, "--json", "headRefName", "-q", ".headRefName"], timeout=60)
            except subprocess.TimeoutExpired: b = None   # review L6: the branch stays "" (the note says "see the PR"); the dispatch reads it again
            br = (b.stdout or "").strip() if b is not None and b.returncode == 0 else ""
            sset(id, "ci-full-dispatch-branch", br)
            log(f"{id}: the ci.yml at {head[:8]} predates plan A: the full-ci label starts no run; the runner dispatches ci.yml once on "
                f"{br or 'the PR branch'} after the label time ({at}) unless a CI run on the head exists by then (t266, queue-30e)")
            return stale_merge_gate(id, it, url, head, *ci_full_gate(id, url, head, "t247", mode))
        return "in-progress", f"full CI requested at {head[:8]}; ready-to-merge waits for {ci_full_words(id, head, mode)} from the run the request started (t247, t252 M1)"
    if not done:
        # the label came from an earlier head: the push of this head already ran the full layout; nothing to request. Any CI run on
        # the head counts: ci_full_run_state takes the newest whose jobs really ran, so a light run's idle legs never count
        sset(id, "ci-full-sha", head); sset(id, "ci-full-at", "any"); sdel(id, "ci-full-needed")
        log(f"{id}: {url} carries full-ci from an earlier head; the full run of {head[:8]} needs no new request (queue-30)")
    return stale_merge_gate(id, it, url, head, *ci_full_gate(id, url, head, "t247", mode))

# ---------- push by bundle (queue-28, Q8 A point 2) ----------
# Here, below agents.py, because two callers push an agent worktree: push() in agents.py and the queue-56 main merge below.
def agent_track(wt, branch):
    """After a push by bundle, the agent clone learns the new origin/<branch> and tracks it, as `git push -u` did (best effort:
    the next push() fetches again). Both run as bark-agent with its read-only token."""
    f = git(wt, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    if f.returncode == 0: git(wt, "branch", "-q", f"--set-upstream-to=origin/{branch}", branch)
def bundle_push(it, wt, branch):
    """queue-28 (owner Q8 A, point 2): push an agent worktree's branch without git ever running with the write token inside the
    agent's repository. Returns the pushed SHA, or None (logged, nothing pushed). The steps:
    (a) as bark-agent: HEAD, then `git bundle create` of origin/<branch>..<branch> (a new branch: from the agent's origin/<base>
        when the runner's mirror holds that commit, else the full branch) into the runner's hand-off file (agent_bundle);
    (b) as the runner, in its clean bare mirror of the repo (push_mirror): fetch the remote branch, `git bundle verify`, check the
        bundle names exactly refs/heads/<branch> at that HEAD, `git fetch <bundle>` into a private ref;
    (c) the fetched tip must be that HEAD (what push() and the review saw) and must descend from the remote tip: a fast-forward,
        never a force-push;
    (d) `git push <url> <tip>:refs/heads/<branch>` from the mirror, the write token only in that one process's environment
        (push_auth_env), never in a config file or on the command line; GitHub refuses a non-fast-forward as well.
    push() keeps its own checks before this one (the push repair with commit-tree and pushed-sha, the stale-tree refusal, the
    merge-main hold, the CI request withdrawal), all as bark-agent in the worktree, as before."""
    id, repo = it["id"], it.get("repo")
    def refuse(why):
        log(f"{id}: push refused: {why}; nothing was pushed (queue-28 push by bundle)"); return None
    if repo not in REPOS: return refuse(f"unknown repo {str(repo)[:40]}")
    if not push_branch_ok(branch): return refuse(f"branch name {str(branch)[:80]!r} is not a plain branch name")
    if branch in {"main", "master", str(REPOS[repo].get("trunk") or "main")}: return refuse(f"{branch} is the trunk; the runner never pushes to it")
    try: token = push_token()[0]
    except AgentTokenRefused as e: return refuse(f"the write token is not usable: {e}")
    inc, path, mirror = f"refs/bq-incoming/{branch}", None, None
    try:
        head = git(wt, "rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.strip()   # as bark-agent
        if not SHA_RE.fullmatch(head): return refuse("the worktree HEAD is unreadable")
        mirror, url = push_mirror(repo), push_remote_url(repo)
        remote, why = mirror_fetch(mirror, url, branch, f"refs/remotes/origin/{branch}")
        if remote is None: return refuse(f"origin/{branch} could not be read into the push mirror ({why})")
        if remote == head: return head   # already there (the old `git push` said "Everything up-to-date")
        if remote:
            if git(wt, "cat-file", "-e", f"{remote}^{{commit}}").returncode != 0:
                return refuse(f"not a fast-forward: the worktree does not hold origin/{branch} ({remote[:8]}); the runner never force-pushes")
            excl = [remote]
        else:   # new branch: only its own commits when the mirror holds the agent's base commit, or else the whole branch
            base = base_of(it); excl = []
            mine = git(wt, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{base}^{{commit}}").stdout.strip()
            btip = mirror_fetch(mirror, url, base, f"refs/remotes/origin/{base}")[0] if push_branch_ok(base) else None
            if (SHA_RE.fullmatch(mine) and btip and mirror_git(mirror, "cat-file", "-e", f"{mine}^{{commit}}").returncode == 0
                    and mirror_git(mirror, "merge-base", "--is-ancestor", mine, btip).returncode == 0): excl = [mine]
        fd, path = tempfile.mkstemp(prefix=f"{id[:60]}-", suffix=".bundle", dir=os.path.join(push_mirror_root(), "handoff")); os.close(fd)
        b = agent_bundle(wt, path, [f"refs/heads/{branch}"] + ["^" + x for x in excl])
        if b.returncode != 0:
            return refuse(f"git bundle create as {AGENT_USER} failed: {scrub(' '.join((b.stderr or b'').decode('utf-8', 'replace').split()))[:200] or 'rc ' + str(b.returncode)}")
        v = mirror_git(mirror, "bundle", "verify", "-q", path)
        if v.returncode != 0: return refuse(f"the bundle does not verify against the mirror: {scrub(' '.join(v.stderr.split()))[:200]}")
        heads = [tuple(x.split(None, 1)) for x in mirror_git(mirror, "bundle", "list-heads", path).stdout.splitlines() if x.strip()]
        if heads != [(head, f"refs/heads/{branch}")]:
            return refuse(f"the bundle must carry only refs/heads/{branch} at the worktree HEAD {head[:8]}; it carries "
                          + (", ".join(f"{r[:80]} {s[:8]}" for s, r in heads[:4]) or "nothing"))
        f = mirror_git(mirror, "fetch", "-q", "--no-tags", "--no-write-fetch-head", path, f"+refs/heads/{branch}:{inc}")
        if f.returncode != 0: return refuse(f"git fetch of the bundle failed: {scrub(' '.join(f.stderr.split()))[:200]}")
        tip = mirror_git(mirror, "rev-parse", "--verify", "-q", f"{inc}^{{commit}}").stdout.strip()
        if tip != head: return refuse(f"the fetched tip {tip[:8] or 'unreadable'} is not the worktree HEAD {head[:8]}")
        if remote and mirror_git(mirror, "merge-base", "--is-ancestor", remote, tip).returncode != 0:
            return refuse(f"not a fast-forward: {tip[:8]} does not descend from origin/{branch} {remote[:8]}; the runner never force-pushes")
        p = mirror_git(mirror, "push", "-q", "--no-verify", url, f"{tip}:refs/heads/{branch}", env_extra=push_auth_env(token))
        if p.returncode != 0:
            log(f"{id}: push failed (push by bundle, from the mirror): {redact_token(' '.join(p.stderr.split()), token)[:300]}"); return None
        mirror_git(mirror, "update-ref", f"refs/remotes/origin/{branch}", tip)
        log(f"{id}: pushed {tip[:8]} to {branch} by bundle from the runner's mirror " + (f"(on top of {remote[:8]})" if remote else "(new branch)"))
        return tip
    except (OSError, subprocess.SubprocessError) as e:
        return refuse(f"{type(e).__name__}: {redact_token(str(e), token)[:200]}")
    finally:
        try:
            if path: os.remove(path)
        except OSError: pass
        try:
            if mirror: mirror_git(mirror, "update-ref", "-d", inc, timeout=60)
        except (OSError, subprocess.SubprocessError): pass

# ---------- queue-56 (T3 16 Dec 2026 14:25; Charlie t261u): one plain main merge for a PR whose full CI failed only on stale aggregate registers ----------
# BLOOM #308: a PR branched from a main with stale aggregate registers fails its full run on gates (22)/(24) with only the
# staleness forms; once the refresh PR lands on main, a plain merge of main into the branch is then all such a PR needs. The runner now does
# that merge itself, at most once per reviewed head. It promotes nothing: the merge is a new head, so the label stays
# needs-attention by the reviewed-sha rule of sync_merge_label, and the new head needs a clean review and its own full run.
def _load_regstale():
    """hooks/regstale.py of this checkout (the classifier hooks/registers-stale.sh runs), or None when it cannot be loaded (the
    CI read then answers unknown, so the PR keeps today's needs-attention)."""
    try:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "regstale.py")
        spec = importlib.util.spec_from_file_location("bq_regstale", path)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        return mod if callable(getattr(mod, "verdict", None)) else None
    except Exception: return None
REGSTALE = _load_regstale()
STALE_MERGE_KEY = "stale-merge-main"            # "<reviewed head> <note suffix>": written before the first git change, so never twice at a head
STALE_VERDICT_KEY = "stale-merge-main-verdict"  # "<run id> <jobs fingerprint> <stale-only|not> <regstale note>": a finished run's verdict
STALE_WAIT_KEY = "stale-merge-main-wait"        # "<head> <why>": the last wait reason logged, so a wait logs one line, not one line per loop
def regstale_run_verdict(slug, rid):
    """("stale-only" | "not" | "unknown", note) for CI run `rid` of `slug`, as `python3 -I hooks/regstale.py <slug> <rid>`
    answers: the same two read-only `gh run view` calls with the same time-outs, then the same verdict(). A gh error, an
    unreadable jobs list, a classifier exception or a missing classifier is "unknown"."""
    if REGSTALE is None: return "unknown", "hooks/regstale.py could not be loaded"
    rid = str(rid)
    if not rid.isdigit(): return "unknown", "bad run id"
    try:
        j = sh(["gh", "run", "view", rid, "-R", slug, "--json", "jobs"], timeout=120)
        lg = sh(["gh", "run", "view", rid, "-R", slug, "--log-failed"], timeout=300)
    except (OSError, subprocess.SubprocessError) as e: return "unknown", "gh error: " + type(e).__name__
    if j.returncode or lg.returncode: return "unknown", "gh failed"
    try: jobs = json.loads(j.stdout).get("jobs")
    except Exception: return "unknown", "unreadable jobs"
    try: v, note = REGSTALE.verdict(jobs, lg.stdout or "")
    except Exception as e: return "unknown", "classifier error: " + type(e).__name__
    return ("stale-only" if v == "stale-only" else "not"), " ".join(str(note).split())[:300]
def stale_merge_run(id, url, head):
    """(run id, jobs fingerprint) of the run ci_full_run_state reads at `head` (the same request time, filter and _ci_pick_run
    choice), only when that run is finished and failed; None otherwise or on a gh error. The fingerprint changes when the run's
    jobs change (a re-run of failed jobs keeps the run id), so a cached verdict never applies to another attempt."""
    at = sget(id, "ci-full-at") or ""; since = None if at in ("", "any") else _ci_ts(at)
    if at not in ("", "any") and since is None: return None
    got = _ci_head_runs(url, head, since)
    if got is None: return None
    runs, run_jobs = got
    pick = _ci_pick_run(runs, run_jobs, lambda js: [n for n in ci_full_names(js) if n != CI_TIER_RESULT], lambda js: ci_run_full_pass(js))
    if not pick or pick[0] is None: return None
    x, jobs = pick
    if x.get("status") != "completed" or x.get("conclusion") != "failure" or not str(x.get("databaseId") or "").isdigit(): return None
    return str(x["databaseId"]), hashlib.sha256(json.dumps(jobs, sort_keys=True, default=str).encode()).hexdigest()[:16]
def _stale_wait(id, head, why):
    if sget(id, STALE_WAIT_KEY) != f"{head} {why}":
        sset(id, STALE_WAIT_KEY, f"{head} {why}"); log(f"{id}: queue-56: main merge for the stale-only full run on {head[:8]} waits: {why}")
def stale_merge_main_once(id, it, head, base, slug, rid):
    """The one plain merge of origin/<base> into the PR branch, in the item's own worktree (state files wt-started and branch). Returns
    (outcome, text): "wait" (nothing changed or recorded; tried again on a later loop), "refused" (nothing pushed; recorded,
    so never tried again at this head) or "pushed". Refused, with any merge aborted: the worktree is gone, on another branch,
    dirty, or not at the reviewed head; origin/<branch> is not the reviewed head; main is already in the branch; the merge
    conflicts, changes nothing, or changes anything under .github/; the commit or the push fails. Never a rebase, a rewrite
    of pushed work or a force-push; after a failed push the worktree is moved back to the reviewed head (git reset --keep)."""
    wt, branch = sget(id, "wt-started") or "", sget(id, "branch") or ""
    if wt and any(x["id"] != id and sget(x["id"], "wt-started") == wt and status(x["id"]) not in TERMINAL for x in parse_tsv(QUEUE_TSV)):
        return "wait", f"another unfinished item works in {wt}"
    busy = full_ci_in_progress(id, slug, head)
    if busy is None: return "wait", "gh cannot tell whether a full CI run is still going on the head"
    if busy: return "wait", f"full CI run {busy} is still going on the head"
    if not wt or not os.path.isdir(wt): return "refused", f"the item's worktree ({wt or 'none recorded'}) is gone"
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", branch) or ".." in branch: return "refused", f"no usable branch recorded ({branch or 'none'})"
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD")
    if cur.returncode or cur.stdout.strip() != branch:
        return "refused", f"the worktree has {cur.stdout.strip() or 'a detached HEAD'} checked out, not {branch}"
    st = git(wt, "status", "--porcelain")
    if st.returncode: return "refused", "git status failed in the worktree"
    if st.stdout.strip(): return "refused", "the worktree is dirty (uncommitted or untracked files)"
    f = git(wt, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}", f"+refs/heads/{base}:refs/remotes/origin/{base}")
    if f.returncode: return "wait", f"git fetch origin {branch} {base} failed ({' '.join(f.stderr.split())[:120] or 'rc ' + str(f.returncode)})"
    def rev(ref):
        r = git(wt, "rev-parse", "--verify", "-q", ref + "^{commit}")
        return r.stdout.strip() if r.returncode == 0 else ""
    local, remote, main_sha = rev("HEAD"), rev(f"refs/remotes/origin/{branch}"), rev(f"refs/remotes/origin/{base}")
    if not main_sha: return "refused", f"origin/{base} cannot be read in the worktree"
    if local != head or remote != head:
        return "refused", f"the worktree ({local[:8] or '?'}) or origin/{branch} ({remote[:8] or '?'}) is not at the reviewed head {head[:8]}"
    if git(wt, "merge-base", "--is-ancestor", main_sha, head).returncode == 0:
        return "refused", f"origin/{base} ({main_sha[:8]}) is already in the branch, so a merge would refresh nothing"
    sset(id, STALE_MERGE_KEY, f"{head} main merge of origin/{base} ({main_sha[:8]}) started {now_s()} and did not finish; "
                              "it is never tried twice at a head: T3 looks at the worktree (queue-56)")   # before any change
    def undo(why):
        a = git(wt, "merge", "--abort"); back = rev("HEAD") == head and not git(wt, "status", "--porcelain").stdout.strip()
        return "refused", f"{why}; merge aborted ({'worktree back at ' + head[:8] if a.returncode == 0 and back else 'the abort failed: T3 looks at ' + wt})"
    m = git(wt, "merge", "--no-ff", "--no-commit", "-q", f"origin/{base}")
    if m.returncode:
        first = next((l.strip() for l in (m.stdout + "\n" + m.stderr).splitlines() if l.strip()), f"rc {m.returncode}")
        return undo(f"merging origin/{base} ({main_sha[:8]}) conflicts ({first[:120]})")
    if rev("MERGE_HEAD") != main_sha: return undo(f"the merge did not take origin/{base} ({main_sha[:8]})")
    # --no-renames: a file moved out of .github/ is listed by its old path too; -z: raw paths, never C-quoted (core.quotePath).
    # A raw name that is not UTF-8 cannot be decoded: the list is unreadable then, and the merge is refused.
    try: ch = git(wt, "diff", "--cached", "--name-only", "--no-renames", "-z", "HEAD")
    except Exception as e: return undo(f"the merge's changed files cannot be listed ({type(e).__name__})")
    if ch.returncode: return undo("the merge's changed files cannot be listed")
    files = [x for x in ch.stdout.split("\0") if x]
    wf = [x for x in files if x == ".github" or x.startswith(".github/")]
    if wf: return undo(f"the merge changes {', '.join(wf[:3])}{' ...' if len(wf) > 3 else ''} under .github/")
    if not files: return undo(f"merging origin/{base} ({main_sha[:8]}) changes no file")
    c = git(wt, "commit", "-q", "--no-edit")
    if c.returncode: return undo(f"git commit of the merge failed ({' '.join((c.stderr or c.stdout).split())[:120]})")
    new = rev("HEAD")
    parents = git(wt, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    if not new or parents != [new, head, main_sha]:
        git(wt, "reset", "-q", "--keep", head)
        return "refused", f"the merge commit's parents are not exactly {head[:8]} and {main_sha[:8]}; it was dropped, and nothing was pushed to origin"
    try: ci_withdraw_before_push(id, it)   # as push() does: the new head runs the light layout, never a full run before its review
    except Exception as e:
        git(wt, "reset", "-q", "--keep", head)
        return "refused", f"the full-CI request could not be withdrawn before the push ({type(e).__name__}); the merge was dropped and nothing was pushed"
    if token_cfg()["on"] and in_agent_root(wt):   # queue-28 (Q8 A): bark-agent holds only the read-only token, so the runner pushes
        tip = bundle_push(it, wt, branch)
        perr = "" if tip == new else (f"the push by bundle sent {tip[:8]}, not the merge commit {new[:8]}" if tip
                                      else "the push by bundle failed (runner.log says why)")
        if not perr: agent_track(wt, branch)
    else:
        p = sh(["git", "-C", wt, "push", "origin", f"HEAD:refs/heads/{branch}"])
        perr = f"git push failed ({' '.join(p.stderr.split())[:120]})" if p.returncode else ""
    if perr:
        k = git(wt, "reset", "-q", "--keep", head)
        return "refused", (f"{perr}; "
                           + (f"the worktree is back at {head[:8]}" if k.returncode == 0 else f"the merge commit {new[:8]} stays unpushed in {wt}: T3 looks"))
    log(f"{id}: queue-56: full CI run {rid} on {head[:8]} failed only on the stale aggregate registers; merged origin/{base} ({main_sha[:8]}) "
        f"into {branch} once and pushed {new[:8]}; the new head needs a clean review and its own full CI run")
    return "pushed", (f"the runner merged origin/{base} ({main_sha[:8]}) into the PR branch once and pushed {new[:8]}: the new head needs "
                      f"a clean review and its own full CI run before ready-to-merge (queue-56)")
def stale_merge_gate(id, it, url, head, want, note):
    """queue-56: the full-CI answer (want, note) of ci_full_gate, passed on unchanged unless it is needs-attention for a BLOOM PR
    on the trunk whose reviews are clean on `head` (ci_request_ok) and whose failed full run hooks/regstale.py classifies
    stale-only. Unknown or any other verdict keeps today's needs-attention exactly. A stale-only PR stays needs-attention
    whatever happens: it waits while MAIN-RED or REGISTERS-STALE exists (the refresh PR has not landed), then
    stale_merge_main_once merges main at most once per reviewed head (state stale-merge-main). The new head is not reviewed,
    so the reviewed-sha rule, the full-CI rules and the required checks decide it as they would decide any push."""
    if want != "needs-attention" or DRY or not it or it.get("repo") != "BLOOM" or "BLOOM" not in REPOS: return want, note
    repo = REPOS["BLOOM"]; slug, base = str(repo.get("slug") or ""), base_of(it)
    if base != (repo.get("trunk") or "main") or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug): return want, note
    if not ci_request_ok(id, head): return want, note
    rec = (sget(id, STALE_MERGE_KEY) or "").split(" ", 1)
    if rec[0] == head: return want, f"{note}; {rec[1] if len(rec) > 1 else 'main merge already tried at this head (queue-56)'}"
    run = stale_merge_run(id, url, head)
    if run is None: return want, note
    rid, fp = run
    c = (sget(id, STALE_VERDICT_KEY) or "").split(" ", 3)
    if c[:2] == [rid, fp] and len(c) >= 3 and c[2] in ("stale-only", "not"): v, vnote = c[2], (c[3] if len(c) > 3 else "")
    else:
        v, vnote = regstale_run_verdict(slug, rid)
        if v != "unknown": sset(id, STALE_VERDICT_KEY, f"{rid} {fp} {v} {vnote}")   # a finished run's verdict; unknown is asked again
    if v != "stale-only": return want, note
    tag = f"full run {rid} failed only on stale aggregate registers (hooks/regstale.py: {vnote})"
    if main_red() or os.path.exists(P("REGISTERS-STALE")):
        why = "main is red (MAIN-RED)" if main_red() else "main's registers are stale (REGISTERS-STALE): the refresh PR has not landed"
        _stale_wait(id, head, why)
        return want, f"{note}; {tag}: the runner merges main into the branch once main is no longer red ({why}; queue-56)"
    if not _IS_RUNNER[0]:   # only the runner process merges or pushes, as with the CI dispatch and the later gates; never `bqueue labels` or a CLI setstatus
        return want, f"{note}; {tag}: the main merge waits for the runner's label sync (only the runner process merges; queue-56)"
    out, text = stale_merge_main_once(id, it, head, base, slug, rid)
    if out == "wait":
        _stale_wait(id, head, text)
        return want, f"{note}; {tag}: the main merge waits ({text}; queue-56)"
    sdel(id, STALE_WAIT_KEY)
    if out == "refused":
        log(f"{id}: queue-56: main merge for the stale-only full run {rid} on {head[:8]} refused: {text}; needs-attention kept, nothing pushed")
        suffix = f"{tag}, but the main merge was refused: {text}. T3 merges main by hand (queue-56)"
    else: suffix = f"{tag}: {text}"
    sset(id, STALE_MERGE_KEY, f"{head} {suffix}")
    return want, f"{note}; {suffix}"

# ---------- queue-39 (rev-fable-mig-14 H1; merge-pattern rule 4): a trial merge with current main before ready-to-merge ----------
# Two BLOOM PRs, each green alone, broke main's secret-scan gate together: CI runs on pull_request only, so the PR merged second
# still showed its old green run. Before a PR's label turns ready-to-merge (and before a trunk-mode full-CI request), the runner
# checks whether main moved since the PR's base. origin/<trunk> is fetched into the runner's own ref in the repo's agent clone
# (SB_REF; refs/remotes/ and FETCH_HEAD stay as they are, as with the trunk baseline), never in an item's worktree. When that main
# is no ancestor of the PR head, two steps follow:
#   1. `git merge-tree --write-tree <main> <head>`: a conflict is needs-attention, with the files;
#   2. a clean merge: its tree, as a commit with parents (head, main) that no ref names, is checked out in a fresh detached
#      worktree in the run's temp folder (the later gates' folder, unit and restart sweep: later_gates_dirs, later_gates_run,
#      later_gates_leftovers). settings.stale_base_setup runs there, then each of settings.stale_base_checks, with BARK_BASE_REF
#      and BARK_COMMIT_SCOPE_BASE pinned to main. The worktree is always removed. A failing check is needs-attention with its
#      first lines; a pass lets the label turn green as it did before.
# A conclusive answer is kept in state/<id>/stale-base per (head, main, commands): a new head, a new main or new commands run it
# again. An answer that says nothing about the PR (the fetch, the clone, the setup, a timeout, the load guard, a changed
# checkout, the sandbox) is inconclusive: in-progress with a `waiting:` note, never kept, tried again at a later resync. One run
# at a time (the later gates' slot, so the two never share the folder or the unit), at most one start per PR per resync, only in
# the runner process, never while the host load guard holds starts (SB_HOLD, which scheduler.py fills).
# It ships off: T3 turns it on with settings.stale_base_enabled (docs/howto.d/queue-39-stale-base-check.md says why and how).
SB_KEY = "stale-base"                                         # state/<id>/stale-base: JSON, the last conclusive answer
SB_NOTE_KEY, SB_NOTE_BEFORE = "stale-base-note", "note-before-stale-base"
SB_REF = "refs/bark-stale-base/"                              # + <trunk>: only this check fetches into it
SB_SETUP = "npm ci --no-audit --no-fund && npx --no-install tsc -b packages/support"   # secret-scan.mjs imports packages/support/dist
SB_CHECKS = ("node scripts/secret-scan.mjs --check",)
SB_TIMEOUT_S = 1800
SB_FETCH_TTL_S = 60          # one fetch of main serves every PR of one resync pass
SB_SETUP_RC, SB_CHECK_RC = 96, 95
SB_MARK = "=== stale-base:"
SB_RESULTS = ("pass", "conflict", "fail")
SB_HOLD = [None]             # scheduler.py: a callable that gives why the load guard holds starts now, or None
SB_UNBUILT_RE = re.compile(r"\bERR_MODULE_NOT_FOUND\b|Cannot find (?:module|package) ")   # node: an import the setup did not build
SB_SHA_RE = re.compile(r"[0-9a-f]{40}")
SB_TRUNK_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")
_sb = {"main": {}, "said": set(), "started": {}, "wait": {}}
def sb_cfg():
    """The queue-39 settings with their defaults: stale_base_enabled (off until T3 sets true, 1, "true", "on" or "yes"; see
    docs/howto.d/queue-39-stale-base-check.md for why it ships off),
    stale_base_repos (["BLOOM"]), stale_base_setup (a shell command, "" for none), stale_base_checks (a list of shell commands;
    [] checks conflicts only) and stale_base_timeout_s (60 to 86400). `bad` names a value of the wrong type: the PR then waits
    (fail closed) and the defaults stand in for the rest. `tag` changes with the commands, so new commands run again."""
    S, why = SETTINGS, []
    repos = S.get("stale_base_repos", ["BLOOM"])
    if not (isinstance(repos, list) and all(isinstance(r, str) for r in repos)): why.append("settings.stale_base_repos is not a list of repo names"); repos = ["BLOOM"]
    setup = S.get("stale_base_setup", SB_SETUP)
    if not isinstance(setup, str): why.append("settings.stale_base_setup is not a command"); setup = SB_SETUP
    checks = S.get("stale_base_checks", list(SB_CHECKS))
    if not (isinstance(checks, list) and all(isinstance(x, str) and x.strip() for x in checks)):
        why.append("settings.stale_base_checks is not a list of commands"); checks = list(SB_CHECKS)
    t = S.get("stale_base_timeout_s", SB_TIMEOUT_S)
    if not (isinstance(t, int) and not isinstance(t, bool) and 60 <= t <= 86400): why.append("settings.stale_base_timeout_s is not 60 to 86400"); t = SB_TIMEOUT_S
    setup, checks = setup.strip(), [x.strip() for x in checks]
    return {"enabled": S.get("stale_base_enabled", False) in (True, 1, "true", "on", "yes"), "repos": repos, "setup": setup,
            "checks": checks, "timeout_s": t, "bad": "; ".join(why),
            "tag": hashlib.sha256(json.dumps([setup, checks]).encode()).hexdigest()[:12]}
def sb_script(setup, checks, main):
    """The one bash script a run executes in the checkout. Each command runs in its own subshell with stdin closed; the script
    alone picks the exit code: 0 after the last check, SB_SETUP_RC when the setup failed, SB_CHECK_RC when a check failed (after
    a `check <n> failed` marker). A command cannot set that code itself; it can only end its own subshell."""
    out = [f"export CI=true BARK_BASE_REF={main} BARK_COMMIT_SCOPE_BASE={main}"]
    steps = ([("setup", setup, SB_SETUP_RC)] if setup else []) + [(f"check {n}", c, SB_CHECK_RC) for n, c in enumerate(checks, 1)]
    for name, cmd, code in steps:
        out.append(f"echo '{SB_MARK} {name} ==='\n(\n{cmd}\n) </dev/null || {{ rc=$?; echo \"{SB_MARK} {name} failed rc=$rc ===\"; exit {code}; }}")
    out.append(f"echo '{SB_MARK} all checks pass ==='")
    return "\n".join(out) + "\n"
def _sb_lines(lines, n=6, width=400):
    keep = [" ".join(x.split())[:200] for x in lines if x.strip()][:n]
    return scrub(" | ".join(keep))[:width] or "no output"
def sb_classify(rc, out, checks, timeout_s):
    """(kind, text) of a finished run, one of: ("pass", ""), ("fail", the failed command and its first lines) or ("inconclusive", why).
    Only the script's own exit codes are answers; anything else (a timeout, a unit that did not start, a killed shell) is
    inconclusive, as is a setup that failed (npm missing, the registry down) and a check that node could not load because an
    import was not built (BLOOM's secret-scan.mjs imports packages/support/dist: measured on BLOOM #570, 21 Dec 2026)."""
    lines = (out or "").splitlines()
    marks = [(i, l.strip()) for i, l in enumerate(lines) if l.strip().startswith(SB_MARK)]
    if rc == 0 and marks and marks[-1][1] == f"{SB_MARK} all checks pass ===": return "pass", ""
    if rc == 124: return "inconclusive", f"timed out after {timeout_s} s"
    if rc == SB_SETUP_RC and marks and re.fullmatch(re.escape(SB_MARK) + r" setup failed rc=\d+ ===", marks[-1][1]):
        start = max((i for i, l in marks if l == f"{SB_MARK} setup ==="), default=-1)
        return "inconclusive", f"the setup failed ({marks[-1][1][len(SB_MARK):].strip(' =')}): {_sb_lines(lines[start + 1:marks[-1][0]][-6:], 3, 240)}"
    m = re.fullmatch(re.escape(SB_MARK) + r" check (\d+) failed rc=(\d+) ===", marks[-1][1]) if marks else None
    if rc == SB_CHECK_RC and m and 1 <= int(m.group(1)) <= len(checks):
        n = int(m.group(1)); start = max((i for i, l in marks if l == f"{SB_MARK} check {n} ==="), default=-1)
        body = lines[start + 1:marks[-1][0]]
        hits = [x for x in body if SB_UNBUILT_RE.search(x)]
        if hits:   # the setup did not build what the check imports: the host is at fault, not the PR
            hits = [x for x in hits if "Cannot find" in x] or hits
            return "inconclusive", f"`{checks[n - 1][:120]}` could not load a module (the setup builds what it imports): {_sb_lines(hits, 1, 240)}"
        return "fail", f"`{checks[n - 1][:120]}` exits {m.group(2)}: {_sb_lines(body)}"
    return "inconclusive", f"the run ended with rc {rc} and no answer: {_sb_lines(lines[-3:], 3, 240)}"
def sb_main(repo, clone, trunk, now=None):
    """(main SHA, "") after fetching origin/<trunk> into SB_REF + trunk in the agent clone (no FETCH_HEAD, and `--refmap=` so
    refs/remotes/origin/<trunk>, which item starts fetch, is not moved), or ("", why). One fetch serves SB_FETCH_TTL_S seconds."""
    if not SB_TRUNK_RE.fullmatch(trunk) or ".." in trunk: return "", f"the trunk name {trunk[:40]!r} is not one the runner fetches"
    now = now or time.time(); got = _sb["main"].get((repo, clone))
    if got and 0 <= now - got[0] < SB_FETCH_TTL_S: return got[1], ""
    ref = SB_REF + trunk
    f = git(clone, "fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin", f"+refs/heads/{trunk}:{ref}")
    if f.returncode: return "", f"git fetch origin {trunk} failed ({scrub(' '.join((f.stderr or '').split())[:120]) or 'rc ' + str(f.returncode)})"
    sha = git(clone, "rev-parse", "--verify", "-q", ref + "^{commit}").stdout.strip()
    if not SB_SHA_RE.fullmatch(sha): return "", f"{ref} cannot be read after the fetch"
    _sb["main"][(repo, clone)] = (now, sha)
    return sha, ""
def sb_record(id, head, main, tag):
    """The kept answer for exactly (head, main, commands), or None."""
    try: rec = json.loads(sget(id, SB_KEY) or "null")
    except ValueError: return None
    if not isinstance(rec, dict) or rec.get("result") not in SB_RESULTS: return None
    return rec if (rec.get("head"), rec.get("main"), rec.get("tag")) == (head, main, tag) else None
def sb_answer(head, main, rec):
    """(want, note, attention tag) for a kept answer."""
    tag = f"stale-base-{head[:12]}-{main[:12]}-{rec['result']}"
    if rec["result"] == "pass": return "ready-to-merge", None, None
    if rec["result"] == "conflict":
        files = [str(f) for f in (rec.get("files") or []) if isinstance(f, str)]
        more = f" and {len(files) - 10} more" if len(files) > 10 else ""
        return "needs-attention", (f"conflicts with main {main[:8]}: merge main into the branch (trial merge of {head[:8]}; conflicting "
                                   f"files: {', '.join(files[:10]) or 'not listed'}{more}; queue-39)"), tag
    return "needs-attention", (f"the trial merge of {head[:8]} with main {main[:8]} is clean but fails a stale-base check: "
                               f"{rec.get('detail') or 'no output'}; merge main into the branch and fix it (queue-39)"), tag
def stale_base_gate(id, it, head):
    """queue-39: (want, note, tag) for a PR whose label would turn ready-to-merge at `head`. want is "ready-to-merge" (main is in
    the head, the kept trial merge passed, or the check does not apply: another repo, a PR on another base, turned off),
    "needs-attention" (a conflict or a failing check, kept for this head and main) or "in-progress" with a `waiting:` note
    (no answer yet: running, held, inconclusive, unreadable). note None leaves the item's note alone. Never raises."""
    ok = ("ready-to-merge", None, None)
    try:
        if DRY or not it: return ok
        c = sb_cfg(); repo = it.get("repo")
        if not c["enabled"] or repo not in c["repos"] or repo not in REPOS: return ok
        trunk = str(REPOS[repo].get("trunk") or "main")
        if base_of(it) != trunk: return ok   # merge-pattern rule 4 is about main; a PR on another branch is not merged into it
        def wait(why, main=""):
            what = f"trial merge of {head[:8]} with main {main[:8]}" if main else "trial merge with main"
            return "in-progress", f"waiting: {what}: {why}; ready-to-merge waits for it (queue-39)", None
        if c["bad"]: return wait(c["bad"] + " (T3 fixes settings.json)")
        if not SB_SHA_RE.fullmatch(head or "") or not LATER_ID_RE.fullmatch(id or ""): return wait("the head SHA or the item id is not one the runner checks")
        clone = agent_repo_path(repo)
        if not os.path.isdir(os.path.join(clone, ".git")): return wait(f"no agent clone of {repo} at {clone}")
        main, why = sb_main(repo, clone, trunk)
        if not main: return wait(why)
        if not later_gates_have(clone, head): return wait(f"the head is not in the agent clone yet", main)
        anc = git(clone, "merge-base", "--is-ancestor", main, head).returncode
        if anc == 0: return ok   # up to date with main: CI ran on this very tree (merge-pattern rule 4)
        if anc != 1: return wait("git cannot tell whether main is in the head", main)
        rec = sb_record(id, head, main, c["tag"])
        if rec: return sb_answer(head, main, rec)
        return wait(sb_start(id, clone, head, main, c), main)
    except Exception as e:
        return "in-progress", f"waiting: trial merge with main: the check itself failed ({type(e).__name__}); ready-to-merge waits for it (queue-39)", None
def sb_start(id, clone, head, main, c, now=None):
    """Start one run in the background when every rule lets it, and say why the label waits."""
    key = f"stale-base-{id}"; now = now or time.time()
    th = _verify.get(key)
    if th and th.is_alive(): return "running now in a fresh checkout"
    last = _sb["wait"].get(id)
    last_txt = f"the last run gave no answer ({last[2]}); " if last and last[:2] == (head, main) else ""
    if not _IS_RUNNER[0]: return last_txt + "it runs only in the runner process, at the runner's next label sync"
    hold = SB_HOLD[0]() if callable(SB_HOLD[0]) else "the load guard is not loaded in this process"
    if hold: return last_txt + f"the host load guard holds starts ({hold}); it runs once the guard lets starts through"
    gap = 0.8 * max(60, int(SETTINGS.get("label_resync_seconds", 600) or 600))
    if 0 <= now - _sb["started"].get(id, -1e18) < gap: return last_txt + "it runs again at the next resync (at most once per resync)"
    sandboxed = in_agent_root(clone)
    if not sandboxed and sandbox_required():
        return f"{clone} is outside the bark-agent sandbox and agent_user.require_sandbox is on, so it would run as bark (queue-28)"
    if not _LATER_START.acquire(blocking=False): return "another trial merge or later-gates run is starting now; one at a time"
    try:
        if any(t.is_alive() for t in _verify.values()): return last_txt + "another trial merge or later-gates run is going; one at a time"
        _sb["started"][id] = now
        th = threading.Thread(target=_sb_work, args=(id, clone, sandboxed, head, main, c), daemon=True, name=key)
        _verify[key] = th; th.start()
    finally: _LATER_START.release()
    return "running now in a fresh checkout"
def _sb_work(id, clone, sandboxed, head, main, c):
    """One run (a background thread): merge-tree, then the commands in a fresh detached checkout of the merged tree, then
    the checkout and its folder are removed. Keeps a conclusive answer in state/<id>/stale-base; an inconclusive one only in
    memory (_sb["wait"]), so the next resync tries again."""
    t0 = time.time(); d = co = None; mark = os.urandom(8).hex(); what = f"{id}: trial merge of {head[:8]} with main {main[:8]}"
    def none(why):
        _sb["wait"][id] = (head, main, why)
        if (id, head, main, why) not in _sb["said"]:
            _sb["said"].add((id, head, main, why)); log(f"{what}: no answer ({why}); nothing kept, tried again at a later resync (queue-39)")
    def keep(result, detail="", files=()):
        sset(id, SB_KEY, json.dumps({"head": head, "main": main, "tag": c["tag"], "result": result, "detail": detail, "files": list(files),
                                     "seconds": int(time.time() - t0), "at": now_s()}, sort_keys=True))
        _sb["wait"].pop(id, None)
        log(f"{what}: {result} in {int(time.time() - t0)} s" + (f": {detail[:200]}" if detail else "")
            + (f": {len(files)} conflicting file(s), first {files[0][:80]}" if files else "") + " (queue-39)")
    try:
        mt = git(clone, "merge-tree", "--write-tree", "--name-only", "-z", "--no-messages", main, head)
        parts = (mt.stdout or "").split("\0"); tree = parts[0].strip()
        if mt.returncode == 1 and SB_SHA_RE.fullmatch(tree):
            keep("conflict", files=[scrub(p)[:200] for p in parts[1:] if p][:50]); return
        if mt.returncode != 0 or not SB_SHA_RE.fullmatch(tree):
            none(f"git merge-tree rc {mt.returncode}: {scrub(' '.join((mt.stderr or '').split())[:120]) or 'no tree'}"); return
        if not c["setup"] and not c["checks"]: keep("pass"); return
        ct = git(clone, "-c", "user.name=bark-queue trial merge", "-c", "user.email=bark-queue@localhost", "commit-tree", tree,
                 "-p", head, "-p", main, "-m", f"bark-queue trial merge of {head} with main {main} (queue-39; never pushed)")
        merged = (ct.stdout or "").strip()
        if ct.returncode or not SB_SHA_RE.fullmatch(merged): none(f"git commit-tree rc {ct.returncode}"); return
        d, co = later_gates_dirs(id, sandboxed)
        sset(id, LATER_RUN_FILE, json.dumps({"dir": d, "src": clone, "sandboxed": sandboxed, "pid": 0, "mark": mark}, sort_keys=True))
        later_gates_clear(clone, d, co, sandboxed)   # a checkout that a killed runner left behind
        add = git(clone, "worktree", "add", "-q", "--detach", co, merged)
        if add.returncode or git(co, "rev-parse", "HEAD").stdout.strip() != merged:
            none(f"no fresh checkout of the merged tree ({scrub(' '.join((add.stderr or '').split())[:120]) or 'HEAD differs'})"); return
        log(f"{what}: clean merge; running the stale-base checks in a fresh checkout{' in unit bqv-later-' + id if sandboxed else ''} (queue-39)")
        rc, o = later_gates_run(id, co, d, sb_script(c["setup"], c["checks"], main), sandboxed, mark, timeout=c["timeout_s"])
        now_head = git(co, "rev-parse", "HEAD").stdout.strip(); left = stray_files(co)
        if now_head != merged or left is None or left:
            none("the checkout changed during the run: " + scrub(f"HEAD now {now_head[:8] or 'unreadable'}" if now_head != merged
                                                              else "git status failed" if left is None else f"{len(left)} changed or untracked file(s), first {left[0][:80]}"))
            return
        lg = P("logs", id, f"stale-base-{head[:12]}-{main[:12]}.log")
        try:
            os.makedirs(os.path.dirname(lg), exist_ok=True); open(lg, "w").write((o or "")[-200000:])
            if secret_sweep(id, [lg]): secret_block_if_hit(id)   # queue-08: the note quotes this output on the PR
        except OSError: pass
        kind, text = sb_classify(rc, o, c["checks"], c["timeout_s"])
        if kind == "inconclusive": none(text)
        else: keep(kind, text)
    except Exception as e: none(f"the run failed: {type(e).__name__}: {scrub(str(e)[:120])}")
    finally:
        if co:
            try: later_gates_clear(clone, d, co, sandboxed, whole=True); sdel(id, LATER_RUN_FILE)   # a failed cleanup keeps the record for the restart sweep
            except Exception as e: log(f"{what}: cleanup failed: {type(e).__name__}: {str(e)[:120]}")
def stale_base_note(id, want, note, tag):
    """The item's note for stale_base_gate's answer. A note of its own replaces the item's note (kept in note-before-stale-base);
    a needs-attention answer writes attention-reason `tag`, so the PR comment is posted once per head, main and result. No note
    (a pass) puts back the note it replaced, as the CI-policy hold note does."""
    cur, mine = sget(id, "note") or "", sget(id, SB_NOTE_KEY)
    note = scrub(note).strip() if note else note   # as sset stores a note, so the compare below sees the stored text
    if note:
        if cur != note:
            if cur != mine: sset(id, SB_NOTE_BEFORE, cur)
            sset(id, "note", note)
        if mine != note: sset(id, SB_NOTE_KEY, note)
        if want == "needs-attention" and tag and sget(id, "attention-reason") != tag:
            sset(id, "attention-reason", tag)
            try: os.remove(os.path.join(sdir(id), "attention-commented"))
            except Exception: pass
    elif mine is not None:
        if cur == mine: sset(id, "note", sget(id, SB_NOTE_BEFORE) or "")
        sdel(id, SB_NOTE_KEY); sdel(id, SB_NOTE_BEFORE)

# ---------- CLI ----------
def validate_rows(rows, existing_ids, src_dir, strict=True):
    errs, warns = [], []
    seen = set()
    for it in rows:
        id = it["id"]; loc = f"{id or '?'} (line {it['_line']})"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", id): errs.append(f"{loc}: bad id")
        if id in existing_ids or id in seen: errs.append(f"{loc}: duplicate id")
        seen.add(id)
        if it["repo"] not in REPOS: errs.append(f"{loc}: unknown repo {it['repo']} (known: {', '.join(REPOS)})")
        if not resolve_model(it["model"]): errs.append(f"{loc}: unknown model {it['model']} (known: {', '.join(MODELS)} or claude:<m> / opencode:<m> / codex:<m>)")
        if haiku_retired(it["model"]) or haiku_retired((MODELS.get(it["model"]) or {}).get("model", "")): errs.append(f"{loc}: Haiku is retired (owner 9 Dec 22:28); use opus")
        rm = str(it.get("review_model") or "-").strip()   # queue-03: optional 12th column
        if rm not in ("", "-"):
            if not resolve_model(rm): errs.append(f"{loc}: unknown review_model {rm} (known: {', '.join(MODELS)} or claude:<m> / opencode:<m> / codex:<m>)")
            if haiku_retired(rm) or haiku_retired((MODELS.get(rm) or {}).get("model", "")): errs.append(f"{loc}: review_model Haiku is retired (owner 9 Dec 22:28)")
        if not areas_of(it) and kind_of(it) != "research": errs.append(f"{loc}: areas required")
        if not find_prompt(src_dir, it["prompt_file"]): errs.append(f"{loc}: prompt file {it['prompt_file']} not found")
        if it["commit_subject"] == "-" and kind_of(it) != "research": errs.append(f"{loc}: commit_subject required")
        # bark-recon gate 11 classifies only these subjects (9 Dec 2026: docs(<id>) subjects failed #54, #55, #57);
        # once bark-recon is imported into BLOOM (setting bloom_imported), BLOOM main runs the same gate (import-04 F2)
        if it.get("repo") in gate11_repos() and it["commit_subject"] != "-" and not GATE11_SUBJECT_RE.match(it["commit_subject"]):
            errs.append(f"{loc}: {it['repo']} commit_subject must be fix(review-<id>), review(<id>) or ci(<id>) (gate 11 rejects others)")
        globs = glob_areas(it["areas"])   # queue-41: gate 11 rejects an areas row with * ? [ ] (t183u); refused there, warned elsewhere
        if globs: (errs if it.get("repo") in gate11_repos() else warns).append(glob_area_message(loc, it.get("repo"), globs))
        if it["adopt"] not in ("-", "") and "|" not in it["adopt"]: errs.append(f"{loc}: adopt must be worktree|branch or -")
    for d in [dd for it in rows for dd in deps_of(it)]:
        if d not in existing_ids and d not in seen: errs.append(f"depends on unknown id {d}")
    allrows = parse_tsv(QUEUE_TSV) + rows
    for i, a in enumerate(rows):
        for b in allrows:
            if a is b or b["id"] == a["id"] or a["repo"] != b["repo"]: continue
            if b["id"] in deps_of(a) or a["id"] in deps_of(b): continue
            ov = any_overlap(overlap_areas(a), overlap_areas(b))
            if ov: warns.append(f"{a['id']} and {b['id']} declare overlapping areas {ov[0][0]} / {ov[0][1]} (the runner will serialise them)")
    return errs, warns

# ---------- queue-40 (rev-fable-mig-14 L4, rev-bq-08 L4): `bqueue rebind <id>`, the review binding across a pure main merge ----------
# After T3 merges main into a reviewed PR branch, the PR head is no longer the reviewed commit, so the label step holds the PR
# (reviewed-sha and ready-sha, bq1-002; for a money PR also fable-reviewed-sha, M10 / bq7-005). T3 used to move those files by hand
# on a note ("PR diff checked unchanged", t230c). Now the runner proves it first, read-only, in the agent clone of the repo.
# R = state/<id>/reviewed-sha, H = the PR head on GitHub, M = origin/<base> fetched just now. Every check must pass:
#   ancestry           R is an ancestor of H, and H has at least one commit that neither R nor M has;
#   merges-only        every such commit is a merge of exactly two parents: the first is R or another such merge, the second is on
#                      M. No ordinary commit, no octopus merge, no merge of another branch. (Commits M has are main's own.)
#   no-hand-edits      each such merge has exactly the tree that git's own merge of its two parents gives (git merge-tree
#                      --write-tree, clean). A hand edit in the merge, or a conflict resolved by hand, fails here;
#   pr-diff-unchanged  git diff <merge-base M R> R equals git diff <merge-base M H> H byte for byte, with fixed options (full blob
#                      ids, binary patches, no renames, no textconv), so the PR's own files carry the same change. A PR file that
#                      main changed too fails here on purpose: its context and blob ids differ, so the text that merges is not
#                      the text the review read.
# Any unreadable answer fails its check (fail closed). Only `--apply`, with every check passing, moves the binding. The old values
# go to state/<id>/history/<stamp>.rebind, together with who, when, R, H, M and the checks.
REBIND_KEYS = ("reviewed-sha", "ready-sha", "fable-reviewed-sha")
REBIND_MAX_MERGES = 50
REBIND_DIFF = ("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--binary", "--full-index", "--no-renames",
               "--src-prefix=a/", "--dst-prefix=b/")
def rebind_git(clone, *a):
    """git in `clone` with byte output, since a PR file need not be UTF-8. It is routed as sh() routes it: in the agent root, as bark-agent.
    Never raises: an error comes back as returncode 1."""
    cmd, cwd = ["git", "-C", clone] + list(a), None
    if in_agent_root(clone): cmd, cwd = agent_git_cmd(cmd[1:]), "/"
    try: return subprocess.run(cmd, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
    except (OSError, subprocess.SubprocessError) as e: return subprocess.CompletedProcess(cmd, 1, b"", str(e).encode())
def rebind_names(raw, cap=10):
    """A short list of the NUL-separated file names in `raw` for a message: scrubbed, at most `cap` of them."""
    names = [scrub(n.decode("utf-8", "replace"))[:120] for n in raw.split(b"\0") if n]
    return (", ".join(names[:cap]) + (f" and {len(names) - cap} more" if len(names) > cap else "")) or "no file listed"
def rebind_diff_files(a, b, cap=10):
    """The files whose part of two `git diff` outputs differs, for the refusal message: in one output only, or with other bytes."""
    def parts(raw): return {p.split(b"\n", 1)[0]: p for p in re.split(rb"(?m)^(?=diff --git )", raw) if p}
    pa, pb = parts(a), parts(b)
    diff = sorted(k for k in set(pa) | set(pb) if pa.get(k) != pb.get(k))
    return rebind_names(b"\0".join(k[len(b"diff --git "):] for k in diff), cap)
def rebind_checks(clone, r, h, main):
    """(ok, [(check, passed, detail)]) for moving the review binding from `r` to `h` with `main` as origin/<base>, all commits
    already in `clone`. It stops at the first failing check, so the last entry names that check. Read-only: writes no ref and no file."""
    out = []
    def res(name, ok, detail): out.append((name, ok, detail)); return ok
    def txt(cp): return (cp.stdout or b"").decode("utf-8", "replace").strip()
    def anc(a, b): return rebind_git(clone, "merge-base", "--is-ancestor", a, b).returncode   # 0 yes, 1 no, else unknown
    if not all(SHA_RE.fullmatch(x or "") for x in (r, h, main)):
        return res("ancestry", False, "the reviewed head, the PR head or main is not a full commit SHA"), out
    gone = [x[:8] for x in (r, h, main) if rebind_git(clone, "cat-file", "-e", x + "^{commit}").returncode]
    if gone: return res("ancestry", False, f"commit(s) {', '.join(gone)} not in the agent clone {clone}"), out
    a = anc(r, h)
    if a: return res("ancestry", False, f"the reviewed head {r[:8]} is not in the PR head {h[:8]} (the branch was rewritten)" if a == 1
                     else f"git cannot tell whether {r[:8]} is in {h[:8]}"), out
    rl = rebind_git(clone, "rev-list", "--parents", h, "--not", r, main)
    if rl.returncode: return res("ancestry", False, f"git rev-list {r[:8]}..{h[:8]} failed"), out
    rows = [ln.split() for ln in txt(rl).splitlines() if ln.strip()]
    if not rows: return res("ancestry", False, f"the PR head {h[:8]} has no commit that neither {r[:8]} nor main {main[:8]} has"), out
    res("ancestry", True, f"{r[:8]} is in {h[:8]}; {len(rows)} commit(s) after it that main lacks")
    if len(rows) > REBIND_MAX_MERGES:
        return res("merges-only", False, f"{len(rows)} commits after the review, more than {REBIND_MAX_MERGES}; too many to check here"), out
    mine = {x[0] for x in rows}
    for c, *ps in rows:
        if len(ps) == 1: return res("merges-only", False, f"commit {c[:8]} is an ordinary commit after the review; it is not a merge of main"), out
        if len(ps) != 2: return res("merges-only", False, f"commit {c[:8]} has {len(ps)} parents; only a merge of two parents is checked"), out
        p1, p2 = ps
        if p1 != r and p1 not in mine:
            return res("merges-only", False, f"merge {c[:8]}: its first parent {p1[:8]} is neither the reviewed head nor a merge after it"), out
        a = anc(p2, main)
        if a: return res("merges-only", False, f"merge {c[:8]}: its second parent {p2[:8]} is not on main {main[:8]}" if a == 1
                         else f"merge {c[:8]}: git cannot tell whether {p2[:8]} is on main"), out
    res("merges-only", True, f"{len(rows)} merge(s), each of main into the branch")
    for c, p1, p2 in rows:
        mt = rebind_git(clone, "merge-tree", "--write-tree", "--name-only", "-z", "--no-messages", p1, p2)
        parts = (mt.stdout or b"").split(b"\0"); tree = parts[0].decode("ascii", "replace").strip()
        if mt.returncode == 1 and SHA_RE.fullmatch(tree):
            files = rebind_names(b"\0".join(parts[1:]))
            return res("no-hand-edits", False, f"merge {c[:8]}: git's own merge of its parents conflicts in {files}; the resolution was made by hand"), out
        if mt.returncode or not SHA_RE.fullmatch(tree): return res("no-hand-edits", False, f"merge {c[:8]}: git merge-tree rc {mt.returncode}"), out
        ct = txt(rebind_git(clone, "rev-parse", "--verify", "-q", c + "^{tree}"))
        if ct != tree:
            d = rebind_git(clone, "diff", "--name-only", "-z", "--no-renames", tree, c)
            return res("no-hand-edits", False, f"merge {c[:8]}: its tree is not git's own merge of its parents; it differs in "
                                               f"{rebind_names(d.stdout or b'') if d.returncode == 0 else 'files git cannot list'} (a hand edit)"), out
    res("no-hand-edits", True, "each merge's tree is git's own clean merge of its parents")
    bases = {}
    for x in (r, h):
        mb = rebind_git(clone, "merge-base", "--all", main, x); bs = txt(mb).split()
        if mb.returncode or len(bs) != 1 or not SHA_RE.fullmatch(bs[0]):
            return res("pr-diff-unchanged", False, f"main {main[:8]} and {x[:8]} have {len(bs)} merge bases; the PR's own diff has no single base"), out
        bases[x] = bs[0]
    dr, dh = rebind_git(clone, *REBIND_DIFF, bases[r], r), rebind_git(clone, *REBIND_DIFF, bases[h], h)
    if dr.returncode or dh.returncode: return res("pr-diff-unchanged", False, "git diff failed"), out
    span = f"git diff {bases[r][:8]}..{r[:8]} against {bases[h][:8]}..{h[:8]}"
    if dr.stdout != dh.stdout:
        return res("pr-diff-unchanged", False, f"the PR's own diff changed in {rebind_diff_files(dr.stdout, dh.stdout)} ({span})"), out
    n = len(re.findall(rb"(?m)^diff --git ", dr.stdout))
    return res("pr-diff-unchanged", True, f"{span}: equal byte for byte ({len(dr.stdout)} bytes, {n} file(s))"), out
def rebind_pr(url):
    """The PR's state, head SHA and base branch from GitHub (gh pr view, read-only), or None when gh fails or answers oddly."""
    r = sh(["gh", "pr", "view", url, "--json", "state,headRefOid,baseRefName"], timeout=60)
    if r.returncode != 0: return None
    try: d = json.loads(r.stdout)
    except ValueError: return None
    return d if isinstance(d, dict) else None
def rebind(id, apply=False, who=""):
    """queue-40: `bqueue rebind <id> [--apply]`. Returns (exit code, lines to print). Exit 0: the binding moved (--apply), would
    move (dry run) or is at the head already. Exit 1: refused, nothing changed. The dry run writes nothing in state/. It may fetch
    main and the two commits into the agent clone, as the trial merge does."""
    lines, who = [], scrub(" ".join(str(who or "").split()))[:80] or "unknown"
    def refuse(why, hint="T3 queues a fresh review of the PR head instead (docs/howto.d/queue-40-rebind-check.md)"):
        lines.append(f"{id}: refused: {why}"); lines.append(f"{id}: nothing changed. {hint}"); return 1, lines
    if not LATER_ID_RE.fullmatch(id or ""): return refuse("not an item id the runner reads", "Check the id.")
    it = item_row(id)
    if not it: return refuse("not in queue.tsv (held or unknown id)", "Check the id.")
    st = status(id)
    if st not in TERMINAL: return refuse(f"status is '{st or 'queued'}'; rebind only an item that has ended, so no review round writes "
                                         "the same files", "Run it again once the item has ended.")
    if st not in ("done", "done-blocked"):   # a failed or no-changes item has no green label left to win back; its note is its reason
        return refuse(f"status is '{st}'; only a done or done-blocked item carries a review binding", "Nothing to rebind.")
    note = sget(id, "note") or ""
    if OWNER_NOTE_RE.search(note):   # rev-bq-01 bq1-001, 8 Dec 23:10: the owner hold lives in the note; a rebind must not end it
        return refuse("the item waits on Charlie's decision (its note); a rebind would drop that hold", "Charlie decides first.")
    url = sget(id, "pr") or ""
    if not url: return refuse("the item has no PR", "Nothing to rebind.")
    owner = label_owners(parse_tsv(QUEUE_TSV)).get(url)
    if owner and owner != id and label_key(owner) > label_key(id):   # queue-42: the row that worked on the PR last owns its label
        return refuse(f"{owner} worked on {url} more recently and owns its label; moving {id}'s binding would not clear the hold",
                      f"Run `bqueue rebind {owner}` instead.")
    old = {k: sget(id, k) or "" for k in REBIND_KEYS}
    r = old["reviewed-sha"]
    if not SHA_RE.fullmatch(r): return refuse(f"state/{id}/reviewed-sha is {'missing' if not r else 'not a clean commit SHA (' + r[:14] + ')'}; "
                                              "there is no clean review to move")
    if old["ready-sha"] and old["ready-sha"] != r:
        return refuse(f"state/{id}/ready-sha {old['ready-sha'][:8]} is not the reviewed head {r[:8]}; the label is bound to another commit")
    pr = rebind_pr(url)
    if pr is None: return refuse(f"cannot read {url} from GitHub", "Try again later.")
    h, base = str(pr.get("headRefOid") or ""), base_of(it)
    if pr.get("state") != "OPEN": return refuse(f"{url} is {pr.get('state') or 'in an unknown state'}, not open", "Nothing to rebind.")
    if pr.get("baseRefName") != base: return refuse(f"{url} targets {pr.get('baseRefName') or '?'}, not the item's base {base}")
    if not SHA_RE.fullmatch(h): return refuse(f"GitHub gave no head SHA for {url}", "Try again later.")
    if h == r:
        lines.append(f"{id}: reviewed-sha is already the PR head {h[:8]}; nothing to rebind"); return 0, lines
    repo = it["repo"]; clone = agent_repo_path(repo)
    if repo not in REPOS or not os.path.isdir(os.path.join(clone, ".git")): return refuse(f"no agent clone of {repo} at {clone}", "T3 checks the clone.")
    main, why = sb_main(repo, clone, base)
    if not main: return refuse(f"origin/{base}: {why}", "Try again later.")
    gone = [x[:8] for x in (r, h) if not later_gates_have(clone, x)]
    if gone: return refuse(f"commit(s) {', '.join(gone)} cannot be fetched into {clone}", "Try again later.")
    ok, checks = rebind_checks(clone, r, h, main)
    lines.append(f"{id}: {url}: reviewed {r[:8]} -> head {h[:8]}, main {main[:8]}")
    lines += [f"  {'ok  ' if c_ok else 'FAIL'} {name}: {detail}" for name, c_ok, detail in checks]
    if not ok:
        return refuse(f"check {checks[-1][0]} failed: the head is not just main merged into the reviewed commit with the PR diff unchanged")
    sibs = [x["id"] for x in parse_tsv(QUEUE_TSV) if x["id"] != id and sget(x["id"], "pr") == url and sget(x["id"], "fable-reviewed-sha") == r]
    keys = [k for k in REBIND_KEYS if old[k] == r]
    moved = ", ".join(keys + [f"{s} fable-reviewed-sha" for s in sibs])
    if old["fable-reviewed-sha"] and old["fable-reviewed-sha"] != r:
        lines.append(f"{id}: fable-reviewed-sha {old['fable-reviewed-sha'][:8]} is not the reviewed head; it stays (a money PR still needs a "
                     "Fable-seat review of the head, M10)")
    if not apply:
        lines.append(f"{id}: dry run: every check passed; --apply sets {moved} from {r[:8]} to {h[:8]}. Nothing changed."); return 0, lines
    with LOCK:
        now = {k: sget(id, k) or "" for k in REBIND_KEYS}
        note = sget(id, "note") or ""
        if now != old or OWNER_NOTE_RE.search(note) or any(sget(s, "fable-reviewed-sha") != r for s in sibs):
            return refuse("the review binding changed while the checks ran (a review round?)", "Run it again.")
        rec = {"item": id, "by": who, "at": now_s(), "pr": url, "from": r, "to": h, "main": main, "old": old,
               "checks": [[name, detail] for name, _, detail in checks], "moved": keys, "also": sibs}
        for x in [id] + sibs:
            hd, stamp = history_stamp(x, ("rebind",))
            with open(os.path.join(hd, f"{stamp}.rebind"), "w", encoding="utf-8") as f: f.write(json.dumps(dict(rec, old={k: sget(x, k) or "" for k in REBIND_KEYS}), indent=1, sort_keys=True) + "\n")
            with open(os.path.join(hd, "rebinds.log"), "a", encoding="utf-8") as f: f.write("\t".join([now_s(), who, r, h, main, stamp, moved]) + "\n")
            for k in (keys if x == id else ["fable-reviewed-sha"]): sset(x, k, h)
            if x == id: own = stamp
        moved_note = (f"review binding moved from {r[:8]} to {h[:8]} by {who} with `bqueue rebind` (only main merged in, PR diff unchanged); "
                      "CI on the head decides (queue-40)")
        # only the label step's own "new commits" note for this head is replaced; any other note (a done-blocked reason) is kept
        sset(id, "note", moved_note if sget(id, "attention-reason") == f"reviewed-{h}" or not note.strip() else f"{note.rstrip()} | {moved_note}")
    log(f"{id}: rebind by {who}: {moved} {r[:8]} -> {h[:8]} (main {main[:8]}; checks passed: {', '.join(n for n, _, _ in checks)}); "
        f"old values in state/{id}/history/{own}.rebind (queue-40)")
    lines.append(f"{id}: set {moved} to {h[:8]}; old values in state/{id}/history/{own}.rebind. `bqueue labels` syncs the label now.")
    return 0, lines
