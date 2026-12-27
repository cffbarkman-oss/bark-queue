"""bqlib/settings.py: SETTINGS, REPOS, MODELS, config loading, boost and pace readers; log() and the secret-shape scrub it applies (both read SETTINGS).

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, json, re, time, threading, datetime, fcntl, fnmatch, unicodedata, stat, contextlib
from bqlib.common import DRY, HOME, LOGS, P, _IS_RUNNER, now_s

def load_json(name, default):
    try:
        return json.load(open(P(name)))
    except Exception:
        return default
# queue-09 (research-12 F10): max_parallel / BQ_MAX_PARALLEL and opencode_usage_pause_pct were never read (the pools use
# claude_slots / opencode_slots / haiku_slots); they are gone, so nobody throttles with a knob that does nothing.
DEFAULT_SETTINGS = {"brake_open_prs": 10, "poll_seconds": 30, "gh_poll_seconds": 120,
            "wait_for_processes": ["review-fixes/run.sh"], "overlap_ignore_prs": [], "overlap_ignore_by_item": {}, "max_fix_rounds": 2,
            "rate_limit_max_retries": 8, "agent_timeout_min": 300,
            "agent_inactivity_min": 20, "later_gates_inactivity_min": 20, "agent_poll_seconds": 15,
            "claude_slots": 3, "opencode_slots": 4, "max_load_per_cpu": 2.0,
            "fan_in_alert": 5, "fan_in_alert_minutes": 60, "fan_in_show": 5, "max_chain": 4,   # queue-26 (owner t193u, 10 Dec 2026)
            # queue-29 (T3 t242/t246, Charlie 12 Dec 03:09/03:40): planning gate. plan_max_fan_in = N of `bqueue plan-check`;
            # dir_area_reasons = {item id glob: {directory area: reason}}; merge_first_min = queued items a PR must hold before
            # its review/fix work goes ahead of new implementation; plan_gate_add = "refuse" (default, queue-29b, T3 t250) or "warn"
            # (see plan_gate: used by `bqueue add` and `bqueue release`).
            "plan_max_fan_in": 3, "dir_area_reasons": {}, "merge_first_min": 2, "plan_check_minutes": 60, "plan_gate_add": "refuse",
            "log_rotate_mb": 20, "log_keep": 5,   # queue-09: logs/runner.log rotates at 20 MB, 5 old files kept
            "worktree_keep": [],   # queue-09: item-id globs whose worktrees prune_worktrees never removes ("*" = none removed)
            "bloom_imported": False,   # true once bark-recon is imported into BLOOM main: BLOOM rows then need gate-11 subjects (import-04 F2)
            # queue-49 (T3 t319, 14 Dec 2026): {repo: [exact file paths]} that join every non-research item row of that repo in
            # state/commit-scope-areas.tsv (gate 11), never it["areas"]: overlap, fan-in and the planning gate ignore them. BLOOM's
            # are the registers scripts/index.mjs and scripts/counts.mjs regenerate. settings.json "implicit_areas" replaces this
            # whole map ({} = none); entries that are not exact files (directories, globs) are dropped (bqlib/tsv.py implicit_areas).
            "implicit_areas": {"BLOOM": ["README.md", "docs/package-index.md", "docs/architecture.md", "docs/state-of-the-project.md",
                                         "docs/research/bark-map.md", "docs/review/attack-surface.md"]},
            # queue-65 (owner 19 Dec 2026 17:26, Money Gate #1 and Money/ToS Gate #3): the codex lane runs Astra 6.3 (gpt-6.3-astra,
            # high) on Charlie's ChatGPT 100 Pro login in bark-agent's home. Both rollout switches stay off until T3 has checked
            # login (docs/howto.d/queue-65-codex-astra-runner.md). Each takes true (every row it applies to) or a list of item-id
            # globs (only those rows, for the bounded Gate B); any other value is off (astra_flag).
            #   astra_money_path: a Class 5 Money Path row (an Opus row on P4 money areas) runs on money-astra, under a mandatory
            #     Fable 5.2 high review (Gate B). Class 6 Hard Money Path (Fable rows) stays on Fable until Gate B passes.
            #   astra_cross_review: an Opus row's own reviewer is Astra (high) instead of a fresh Opus session.
            # codex_login_wait_min: how long the codex pool pauses after a 401 / token_expired ("codex login needed").
            "codex_slots": 2, "astra_money_path": False, "astra_cross_review": False, "codex_login_wait_min": 60,
            # codex_review_overflow (Master Scaling Plan, 22 Dec 2026): while state/codex-usage.json says the ChatGPT Pro 100 week is at
            #   pct or more with more than min_hours_left to its reset (or the codex pool is paused), a primary review on one of the
            #   routes moves to route "to", so the last 20% stays for C5/C6 xhigh. A reading older than max_age_h is ignored.
            "codex_review_overflow": {"enabled": True, "pct": 80, "min_hours_left": 24, "max_age_h": 36, "routes": ["astra-review"], "to": "opus-xhigh"},
            # P0 zero-silent-stall (22-23 Dec 2026): stall clocks, STOP TTL escalation, push alerts. New keys have defaults so a
            # live settings.json without them keeps working. alert_cmd / alert_webhook stay unset here (no secrets in git).
            "stop_alert_minutes": 30, "stall_alert_minutes": 30, "stall_alert_idle_minutes": 20, "zero_lanes_alert_minutes": 10,
            "alert_rate_limit_minutes": 30, "alert_cmd": None, "alert_webhook": None,
            "owner_decision_digest_threshold": 10,
            # Claude Cloud implement-only overflow (BRE-2026-12-23). enabled must be exactly true; false (the default) starts
            # no cloud session and leaves runner behaviour unchanged. See docs/howto.d/pr-bq-d-claude-cloud.md.
            "claude_cloud": {"enabled": False, "overflow_only": True, "max_slots": 4, "poll_seconds": 30, "timeout_min": 90,
                             "quiesce_seconds": 90, "pools": ["pool1"], "environment_id": "", "allowed_classes": ["C2", "C3", "C4"],
                             "deny_protected": True, "deny_kinds": ["research"], "fallback_to_local_on_timeout": True}}
DEFAULT_CLAUDE_CLOUD = dict(DEFAULT_SETTINGS["claude_cloud"])
def cloud_cfg():
    """settings.claude_cloud with fail-closed defaults. Off unless `enabled` is really true: an odd value keeps it off.
    max_slots is read on every call, so a settings.json edit applies on the next loop without restarting workers."""
    raw = SETTINGS.get("claude_cloud")
    c = dict(DEFAULT_CLAUDE_CLOUD)
    if isinstance(raw, dict): c.update(raw)
    def num(k, d, lo=0):
        try: return max(lo, int(c.get(k, d)))
        except Exception: return d
    pools = c.get("pools") if isinstance(c.get("pools"), list) else list(DEFAULT_CLAUDE_CLOUD["pools"])
    classes = c.get("allowed_classes") if isinstance(c.get("allowed_classes"), list) else list(DEFAULT_CLAUDE_CLOUD["allowed_classes"])
    kinds = c.get("deny_kinds") if isinstance(c.get("deny_kinds"), list) else list(DEFAULT_CLAUDE_CLOUD["deny_kinds"])
    env_id = c.get("environment_id")
    return {"enabled": c.get("enabled") is True,
            "overflow_only": c.get("overflow_only") is not False,
            "max_slots": num("max_slots", 4, 0),
            "poll_seconds": num("poll_seconds", 30, 1),
            "timeout_min": num("timeout_min", 90, 1),
            "quiesce_seconds": num("quiesce_seconds", 90, 0),
            "pools": [p for p in pools if isinstance(p, str) and p],
            "environment_id": env_id.strip() if isinstance(env_id, str) else "",
            "allowed_classes": [x for x in classes if isinstance(x, str) and x],
            "deny_protected": c.get("deny_protected") is not False,
            "deny_kinds": [k for k in kinds if isinstance(k, str) and k],
            "fallback_to_local_on_timeout": c.get("fallback_to_local_on_timeout") is not False}
def env_settings():
    """Overrides from the environment (tests and one-off runs); they win over settings.json on every reload."""
    o = {}
    if os.environ.get("BQ_POLL"): o["poll_seconds"] = o["gh_poll_seconds"] = int(os.environ["BQ_POLL"])
    return o
SETTINGS = dict(DEFAULT_SETTINGS)
SETTINGS.update(load_json("settings.json", {}))
BOOST_KEYS = ("claude_slots", "haiku_slots", "claude_max_load_per_cpu", "agent_cpus")
EFFORT_BOOST_FILE = "/srv/bark-queue/effort-boost-until"
def boost_until():
    """settings.boost = {until: ISO time, <BOOST_KEYS>..., effort}: a timed overlay so unused weekly Claude allowance becomes
    work before the reset (owner 9 Dec 2026 ~15:40: no Claude allowance may go unused). Expires by itself; 0 when inactive."""
    import datetime as _dt
    b = SETTINGS.get("boost") or {}
    try: u = _dt.datetime.fromisoformat(b["until"]).timestamp()
    except Exception: return 0
    return u if time.time() < u else 0
def boost_effort(model):
    """The effort a Claude run uses: the boost effort while a boost is active (not for Haiku), else None (keep the model's).
    queue-65: never for Fable (high_capped) or Astra (xhigh_capped, 22 Dec 2026) either."""
    e = (SETTINGS.get("boost") or {}).get("effort")
    return e if e and boost_until() and "haiku" not in str(model) and not high_capped(model) and not xhigh_capped(model) else None
# ---------- effort caps (queue-65, owner 19 Dec 2026 17:27-17:28; revised by the Master Scaling Plan, Charlie 22 Dec 2026 03:11) ----------
# Fable 5.2 runs at high at most: never xhigh, max, heavy or ultra, whatever a boost, the pacer's last-day boost, settings
# pace.critical_xhigh or a hand edit of models.json says. Astra 6.3 (gpt-6.3-astra) and every codex run may use xhigh (the plan's
# C5/C6 routing) but never more: max, heavy, ultra and persistent run as xhigh. Opus keeps xhigh for CRITICAL work and xhigh routes.
HIGH_CAP_MODELS = ("fable",)
XHIGH_CAP_MODELS = ("astra",)
EFFORTS_UP_TO_HIGH = ("minimal", "low", "medium", "high")
EFFORTS_UP_TO_XHIGH = EFFORTS_UP_TO_HIGH + ("xhigh",)
EFFORTS_ABOVE_XHIGH = ("max", "heavy", "ultra", "persistent")
def high_capped(model, runner=None):
    """True for a run whose effort may never go above high: a Fable model (22 Dec 2026: Astra and codex runs are xhigh_capped instead)."""
    return any(m in str(model or "").lower() for m in HIGH_CAP_MODELS)
def xhigh_capped(model, runner=None):
    """True for a run whose effort may go up to xhigh but never above: an Astra model or any codex run (fail closed: the codex
    lane exists for Astra). A Fable model is high_capped, the stricter cap."""
    return not high_capped(model, runner) and (runner == "codex" or any(m in str(model or "").lower() for m in XHIGH_CAP_MODELS))
def capped_effort(effort, model, runner=None):
    """The effort a run may use. A high_capped run keeps minimal, low, medium or high; anything else (xhigh, max, heavy, ultra, an
    empty or unknown value) becomes high. An xhigh_capped run also keeps xhigh; max, heavy, ultra and persistent become xhigh, an
    empty or unknown value high. Other runs keep the effort (high when empty)."""
    e = str(effort or "high").strip().lower()
    if high_capped(model, runner): return e if e in EFFORTS_UP_TO_HIGH else "high"
    if xhigh_capped(model, runner): return e if e in EFFORTS_UP_TO_XHIGH else ("xhigh" if e in EFFORTS_ABOVE_XHIGH else "high")
    return e
def astra_flag(name, id=None):
    """queue-65: settings astra_money_path / astra_cross_review for one item. true: on for every row; a list of item-id globs:
    on for the rows it names (with id None, on when the list names any). false, absent or any other value: off."""
    v = SETTINGS.get(name)
    if v is True: return True
    if isinstance(v, list):
        globs = [g for g in v if isinstance(g, str) and g]
        if id is None: return bool(globs)
        return any(fnmatch.fnmatchcase(str(id), g) for g in globs)
    return False
def reload_settings():
    """Re-read settings.json every loop so edits apply without a runner restart (glitch 2026-12-07: #10 ignore not picked up).
    rev-bq-07 bq7-006: the running settings are rebuilt from the defaults plus the file, so a key deleted from settings.json
    (a boost the pacer ended, fable_pace, a hand edit) is gone after the next reload. An unreadable file keeps the last good copy.
    Stale keys are dropped only after the new values are in, so other threads never see a default key missing."""
    new = load_json("settings.json", None)
    if not isinstance(new, dict):
        log("settings.json unreadable or not an object; keeping the last good settings")
    else:
        fresh = dict(DEFAULT_SETTINGS); fresh.update(new); fresh.update(env_settings())
        SETTINGS.update(fresh)
        for k in [k for k in SETTINGS if k not in fresh]: SETTINGS.pop(k, None)
    _reload_mapping("models.json", MODELS)
    _reload_mapping("repos.json", REPOS)
    u = boost_until()
    if u: SETTINGS.update({k: v for k, v in SETTINGS["boost"].items() if k in BOOST_KEYS})
    PACE_BASE[0] = SETTINGS.get("claude_slots")   # queue-60: where a pool's pacing starts (pace_start_slots)
    if pace_cfg()["enabled"]: SETTINGS["claude_slots"] = paced_total(SETTINGS.get("claude_slots"))   # queue-21: lanes from state/; queue-60: all pools
    if DRY or HOME != "/home/bark/code/bark-queue": return
    try:   # queue-21: xhigh is granted per agent run (write_effort_grant); the old global boost file let every process use xhigh
        if os.path.exists(EFFORT_BOOST_FILE): os.remove(EFFORT_BOOST_FILE); log(f"removed {EFFORT_BOOST_FILE}: effort is granted per agent run now (queue-21)")
    except Exception as e: log(f"effort boost file: {str(e)[:120]}")
SETTINGS.update(env_settings())
REPOS = load_json("repos.json", {})
MODELS = load_json("models.json", {})
def _reload_mapping(name, dest):
    """Re-read a JSON object into `dest` in place. Invalid or missing files keep the last known-good contents (fail closed).
    Other modules that imported MODELS/REPOS keep the same dict identity."""
    try:
        with open(P(name), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except Exception as e:
        log(f"{name} unreadable or invalid ({type(e).__name__}: {str(e)[:120]}); keeping the last good copy")
        return False
    dest.update(data)
    for k in [k for k in dest if k not in data]: dest.pop(k, None)
    return True
def log(msg):
    # queue-08: every log line passes the secret-shape scrub, so an error text that quotes a token never reaches runner.log
    line = f"{datetime.datetime.now().astimezone().strftime('%F %T %Z')} {scrub(msg)}"
    print(line, flush=True)
    os.makedirs(LOGS, exist_ok=True)
    path = P("logs", "runner.log")
    try: rotate_log(path)
    except Exception as e: print(f"log rotation failed: {type(e).__name__}: {str(e)[:120]}", flush=True)   # never lose the line itself
    with open(path, "a") as f: f.write(line + "\n")
_LOG_ROT = threading.Lock()
def rotate_log(path, max_mb=None, keep=None):
    """queue-09 (research-12 F12-F17 follow-up): at log_rotate_mb (default 20 MB) runner.log becomes runner.log.1, .1 becomes .2
    and so on; the oldest past log_keep (default 5) is dropped. The runner, `bqueue` commands and the cron watchdog all append, so
    the move happens under a file lock and the size is read again inside it (one process rotates, the others append to the new
    file: every log() call opens the file by name). True when this call rotated."""
    max_mb = SETTINGS.get("log_rotate_mb", 20) if max_mb is None else max_mb
    keep = SETTINGS.get("log_keep", 5) if keep is None else keep
    try: limit, keep = float(max_mb) * 1024 * 1024, max(1, int(keep))
    except (TypeError, ValueError): limit, keep = 20 * 1024 * 1024, 5
    if limit <= 0: return False
    try:
        if os.path.getsize(path) < limit: return False
    except OSError: return False
    with _LOG_ROT, open(path + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            if os.path.getsize(path) < limit: return False   # another process rotated it meanwhile
        except OSError: return False
        for n in range(keep - 1, 0, -1):
            if os.path.exists(f"{path}.{n}"): os.replace(f"{path}.{n}", f"{path}.{n + 1}")
        os.replace(path, path + ".1")
        return True

# ---------- secret scan of transcripts, reviews and reports (queue-08, owner Q2 8 Dec 2026; research-12 F11) ----------
# The shape checks of bark-recon scripts/secret-scan.mjs (trunk ad70f52e, read 10 Dec 2026): the regexes are copied, nothing is
# imported. Shapes only: no value is validated, decoded, stored or shown, and a clean scan is not a guarantee. Different from
# the original on purpose (HOWTO "Agent guardrails"):
#  - no path-based kinds (env-file, env-value, filename, binary): the inputs are transcripts, not a repository tree;
#  - 64 lower-case hex characters are not reported as `base58`: that is a SHA-256 digest (the original says "plain digests
#    elsewhere are not keys" and hits only the digests without a 0, about 1 in 60). A hex key assigned to a key-like name is
#    still `hex-key`;
#  - an upper-case shell variable reference (`apikey=$ETHERSCAN_API_KEY`, `Bearer $GH_TOKEN`) is not a literal value: the
#    runner's own Etherscan note tells agents to write exactly that;
#  - a backtick that closes a Markdown code span (`PASSWORD=` followed by prose) does not open a quoted value: reviews are
#    Markdown, and this was the largest group of false alarms on the 371 real reports and reviews of 8-10 Dec;
#  - \p{L} and \p{N} are written with Python's \w classes, and the one variable-width lookbehind as fixed-width ones.
_B58 = "1-9A-HJ-NP-Za-km-z"
_LET = r"[^\W\d_]"             # \p{L}
_ID0 = r"(?:[^\W\d]|\$)"       # [\p{L}_$]
SS_SHAPES = [
    ("base58", re.compile(r"(?<![0-9A-Za-z])[" + _B58 + r"]{64,88}(?![0-9A-Za-z])")),
    ("pem", re.compile(r"-----BEGIN [A-Z0-9][A-Z0-9 ]{0,80}-----", re.I)),
    ("api-prefix", re.compile(r"(?<![a-z0-9])(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|ASIA)[a-z0-9_-]+", re.I)),
    ("api-prefix", re.compile(r"(?<![a-z0-9])(?:AIza|npm_|rk_live_|pk_live_)[a-z0-9_-]{12,}", re.I)),
    ("api-prefix", re.compile(r"(?<![a-z0-9])bk_[a-z0-9_-]{32}(?![a-z0-9_-])", re.I)),   # Bark issues bk_ plus 32 base64url characters
]
SS_HEX64 = re.compile(r"[0-9a-f]{64}")
SS_BARK_FIXTURE = re.compile(r"(?:synthetic|test|fixture|fake|demo|example|read|write|admin|trade)[-_][a-z0-9_-]+", re.I)
# A quoted value or a bare line of 12, 15, 18, 21 or 24 words (no word list, no checksum; ordinary prose of that length matches too)
SS_WORD_RUN = re.compile(_LET + r"{2,16}(?:\s+" + _LET + r"{2,16}){11,23}")
SS_MNEMONIC_COUNTS = {12, 15, 18, 21, 24}
SS_MNEMONIC_ASSIGN = re.compile(r"(?:^|[\W_])(?:mnemonic|seed[\s_-]*phrase)\s*[:=]\s*(.+)$", re.I)
SS_QUOTED = re.compile(r"\"([^\"]+)\"|'([^']+)'|`([^`]+)`")
# One bracketed list of exactly 32 or 64 integers 0-255 (a seed or a Solana CLI keypair), on one line or across lines
_BYTE = r"(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
SS_BYTE_ARRAY = re.compile(r"\[\s*(?:(?:" + _BYTE + r"\s*,\s*){31}|(?:" + _BYTE + r"\s*,\s*){63})" + _BYTE + r"\s*,?\s*\]")
# A 32- or 64-byte hex value assigned to a key-like name (group 1 is the value)
SS_HEX_KEY = re.compile(r"(?:^|[\W_])(?:(?:private|secret|signing|signer|payer|wallet|deployer|authority)[\s_-]*key|priv[_-]?key|secret|seed|keypair)"
                        r"[\"'`]?\s*[:=]\s*[\"'`]?((?:0x)?(?:[0-9a-f]{128}|[0-9a-f]{64}))(?![0-9a-z])", re.I)
# name = value / "name": "value" (group 2 the name, 4 a quoted value, 5 an unquoted one)
SS_ASSIGN = re.compile(r"(?:^|[^\w$])([\"'`]?)(" + _ID0 + r"[\w$-]{0,63})\1\s*[:=]\s*"
                       r"(?:([\"'`])([^\"'`\r\n]+)\3(?!\s*(?:\+|\.))|((?:Bearer\s+)?[^\s,;(){}\[\]\"'`&][^\s,;({}\[\]\"'`&]*))", re.I)
SS_CRED_NAME = re.compile(r"(?:^|[_-])(?:password|passphrase|passcode|mnemonic|seed[\s_-]*phrase|private[\s_-]*key|secret[\s_-]*key|api[\s_-]*key|"
                          r"client[\s_-]*secret|access[\s_-]*token|refresh[\s_-]*token|auth[\s_-]*token|bearer[\s_-]*token|authorization)$", re.I)
SS_B58_NAME = re.compile(r"key|secret|seed", re.I)
SS_PUB_NAME = re.compile(r"(?:pub[\s_-]*key|public[\s_-]*key|amm[\s_-]*key)", re.I)
SS_B58_SHORT = re.compile("[" + _B58 + "]{32,44}")
# Inert fixture and documentation words; the runner's own `<redacted:kind>` marker is inert through SS_DYNAMIC
SS_PLACEHOLDER = re.compile(r"(?:(?:synthetic|fake|fixture|invented|fictional|fabricated|placeholder|example|test|demo|sample|marker|dummy|redacted|omitted)"
                            r"(?:[-_ ](?:[a-z]{1,16}|[0-9]{1,4}))*|secret|password|passwd|pass|changeme|abc|null|undefined|none|\.\.\.|…)", re.I)
SS_DYNAMIC = re.compile(r"\$\{|\{\{|<[^>]+>|\$\(")
SS_SHELL_VAR = re.compile(r"\$[A-Z_][A-Z0-9_]{2,}")
SS_URL = re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^\s<>\"'`]+", re.I)
SS_USERINFO = re.compile(r"[a-z][a-z0-9+.-]{0,31}://[^/@?#\s:]+:([^/@?#\s]*)@", re.I)
SS_CRED_QUERY = re.compile(r"[?&](?:api[-_]?key|apikey|token|access_token|refresh_token|auth_token)=([^&#\s]*)", re.I)
SS_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
# A 32-byte array counts only right after a key-like assignment or a seed/private-key call (64 bytes always count)
_NOTPUB = "".join(f"(?<!{p}{s}key)" for p in ("pub", "public") for s in ("", r"[\s_-]", r"[\s_-]{2}", r"[\s_-]{3}"))
_WRAP = r"(?:(?:new\s+)?(?![\w$.]*pub(?:lic)?[\s_-]*key\s*\()" + _ID0 + r"[\w$.]*\s*\(\s*)?\Z"
SS_SEED_CALL = re.compile(r"(?:seed|secret[\s_-]*key|private[\s_-]*key)(?:[\s_-]*bytes)?\s*\(\s*" + _WRAP, re.I)
SS_SEED_ASSIGN = re.compile(r"(?:^|[^\w$])[\"'`]?(?:(?:" + _ID0 + r"[\w$-]{0,63})?(?:key|secret|seed)" + _NOTPUB + r"|keypair)[\"'`]?"
                            r"(?:\s*:\s*[^=:,(){}\n]{1,64}?\s*=|\s*[:=])\s*" + _WRAP, re.I)
SS_ASSIGN_KINDS = ("base58-key", "credential-assignment", "hex-key")
SS_MAX_BYTES = 32 * 1024 * 1024   # a larger file is not read: it counts as a hit (fail closed)
SECRET_NOTE = "possible secret in transcript"

def _ss_camel(name):
    """apiKey -> api_Key, so a camelCase name meets the credential-name rule (the original's camelBoundary)."""
    out = []
    for i, c in enumerate(name):
        out.append(c)
        if i + 1 < len(name) and (c.islower() or c.isdigit()) and name[i + 1].isupper(): out.append("_")
    return "".join(out)
def _ss_inert(v):
    """A fixture word, a template value, or an upper-case shell variable reference: not a literal credential."""
    return bool(SS_PLACEHOLDER.fullmatch(v) or SS_DYNAMIC.search(v) or SS_SHELL_VAR.fullmatch(v))
def _ss_literal(value, quoted):
    c = re.sub(r"^Bearer\s+", "", value.strip(), flags=re.I)
    if not c or not re.search(r"[^\W_]", c) or _ss_inert(c): return False
    # a quoted literal is any password; a bare value needs punctuation and no call/property shape, or is a JWT
    return bool(quoted or SS_JWT.fullmatch(c) or (len(c) >= 8 and re.search(r"[\W_]", c) and not re.search(r"[().\[\]{}]", c)))
def ss_scan(text):
    """[(start, end, kind)]: the secret-shaped spans in text, as bark-recon's scanText finds them. Never returns a value."""
    hits = []; n = len(text); pos = 0
    while True:
        nl = text.find("\n", pos); end = n if nl < 0 else nl
        body = text[pos:end]
        if body.endswith("\r"): body = body[:-1]
        if body:
            for kind, pat in SS_SHAPES:
                for m in pat.finditer(body):
                    c = m.group(0)
                    if kind == "base58" and SS_HEX64.fullmatch(c): continue
                    if kind == "api-prefix" and c[:3].lower() == "bk_" and SS_BARK_FIXTURE.fullmatch(c[3:]): continue
                    hits.append((pos + m.start(), pos + m.end(), kind))
            bt_pos = bt_n = 0   # backticks in body[:bt_pos], counted on demand so the line is walked once (not once per match)
            for m in SS_ASSIGN.finditer(body):
                # `x = load_key(...)` or `x = secrets[name]`: an unquoted value that runs into an opener is a call or an index
                if m.group(5) is not None and body[m.end():m.end() + 1] in ("(", "[", "{"): continue
                g = 4 if m.group(4) is not None else 5
                # Markdown prose about credentials (`PASSWORD=` and then text up to the next code span): after an odd number of
                # backticks on the line, the backtick behind `=` closes a code span; it does not open a quoted value
                if g == 4 and m.group(3) == "`":
                    q = m.start(3)
                    if q < bt_pos: bt_pos = bt_n = 0   # never expected (finditer matches only move forward); stay exact anyway
                    bt_n += body.count("`", bt_pos, q); bt_pos = q
                    if bt_n % 2 == 1: continue
                name, value, span = m.group(2), m.group(g) or "", (pos + m.start(g), pos + m.end(g))
                if SS_B58_NAME.search(name) and not SS_PUB_NAME.fullmatch(name) and SS_B58_SHORT.fullmatch(value): hits.append(span + ("base58-key",))
                if SS_CRED_NAME.search(_ss_camel(name)) and _ss_literal(value, g == 4): hits.append(span + ("credential-assignment",))
            for m in SS_URL.finditer(body):
                c = m.group(0); u = SS_USERINFO.match(c)
                vals = ([u.group(1)] if u else []) + [q.group(1) for q in SS_CRED_QUERY.finditer(c)]
                if any(v and not _ss_inert(v) for v in vals): hits.append((pos + m.start(), pos + m.end(), "credential-url"))
            cands = []; t = body.strip()
            if t: cands.append((pos + body.find(t), t))
            ma = SS_MNEMONIC_ASSIGN.search(body)
            if ma and ma.group(1).strip(): cands.append((pos + ma.start(1) + ma.group(1).find(ma.group(1).strip()), ma.group(1).strip()))
            cands += [(pos + q.start(q.lastindex), q.group(q.lastindex)) for q in SS_QUOTED.finditer(body)]
            for s, c in cands:
                if _ss_is_seed_words(c): hits.append((s, s + len(c), "seed-words"))
        if nl < 0: break
        pos = nl + 1
    for q in SS_QUOTED.finditer(text):   # a word run in multi-line quoted text
        c = q.group(q.lastindex)
        if "\n" in c and _ss_is_seed_words(c): hits.append((q.start(q.lastindex), q.end(q.lastindex), "seed-words"))
    for m in SS_BYTE_ARRAY.finditer(text):
        if len(re.findall(r"[0-9]+", m.group(0))) == 32:
            pre = text[max(0, m.start() - 256):m.start()]
            if not (SS_SEED_ASSIGN.search(pre) or SS_SEED_CALL.search(pre)): continue
        hits.append((m.start(), m.end(), "byte-array"))
    for m in SS_HEX_KEY.finditer(text): hits.append((m.start(1), m.end(1), "hex-key"))
    skip = set(SETTINGS.get("secret_scan_skip_kinds") or [])   # a dated owner or T3 decision in settings.json; empty by default
    return [h for h in hits if h[2] not in skip]
_SS_NON_BIP39 = frozenset({"the", "and", "for", "with", "from", "was", "were"})   # none of these is a BIP39 word ("that", "this", "only" are, so they stay)
def _ss_is_seed_words(c):
    if not SS_WORD_RUN.fullmatch(c): return False
    ws = c.split()
    if len(ws) not in SS_MNEMONIC_COUNTS: return False
    return not any(len(w) < 3 or w in _SS_NON_BIP39 for w in ws)
def _ss_marker(kinds): return "<redacted:" + "+".join(sorted(kinds)) + ">"   # inert under every rule above, so a second scan is clean
def ss_redact(text):
    """(text with every secret-shaped span replaced by <redacted:kind>, kinds found). No hit: the text comes back unchanged.
    Like the original, shapes are also looked for in the NFKC form; the text is rewritten in that form only when a shape
    shows there alone."""
    def fix(t):
        kinds = []
        for _ in range(4):
            hits = sorted(ss_scan(t))
            if not hits: return t, kinds
            merged = []
            for s, e, k in hits:
                if merged and s <= merged[-1][1]: merged[-1][1] = max(merged[-1][1], e); merged[-1][2].add(k)
                else: merged.append([s, e, {k}])
            out = []; last = 0
            for s, e, ks in merged: out += [t[last:s], _ss_marker(ks)]; last = e
            t = "".join(out + [t[last:]])
            for k in sorted({k for _, _, ks in merged for k in ks}):
                if k not in kinds: kinds.append(k)
        return _ss_marker(["unstable"]), kinds + ["unstable"]   # never expected; drops the whole text rather than keep a hit
    out, kinds = fix(text)
    norm = unicodedata.normalize("NFKC", out)
    if norm != out:
        out2, k2 = fix(norm)
        if k2: out = out2; kinds += [k for k in k2 if k not in kinds]
    return out, kinds
def scrub(text):
    """text with secret-shaped spans redacted, for log lines and notes. Fails closed: never returns text it could not check."""
    try: return ss_redact(str(text))[0]
    except Exception as e: return f"(text withheld: secret scrub failed with {type(e).__name__})"
def _ss_skipped(kind): return kind in (SETTINGS.get("secret_scan_skip_kinds") or [])   # the same switch ss_scan reads
def _ss_bytes(o):
    """The length of a decoded JSON list when it holds only integers 0-255 (true and false are not numbers), else 0."""
    return len(o) if all(type(x) is int and 0 <= x <= 255 for x in o) else 0
def _ss_walk(o, kinds, key=None):
    """A decoded JSON value with every string redacted. A string value under a credential-named key is redacted whole, as the
    assignment rules would do on the JSON text. A list of numbers is no string, so the byte-array rule is applied to the decoded
    list itself (review round 0: a keypair file, or a keypair in a JSON line, came through as clean): 64 byte values always
    count, 32 only directly under a key-like name, as in the text rule. The list is replaced by the marker."""
    if isinstance(o, str):
        t, k = ss_redact(o); kinds.update(k); return t
    if isinstance(o, list):
        n = _ss_bytes(o)
        if ((n == 64 or (n == 32 and key is not None and SS_SEED_ASSIGN.search(unicodedata.normalize("NFKC", f'"{key}": '))))
                and not _ss_skipped("byte-array")):
            kinds.add("byte-array"); return _ss_marker(["byte-array"])
        return [_ss_walk(x, kinds) for x in o]
    if isinstance(o, dict):
        out = {}
        for key, v in o.items():
            nk, kk = ss_redact(str(key)); kinds.update(kk)
            nv = _ss_walk(v, kinds, str(key))
            if isinstance(nv, str) and nv:
                pk = set()
                if len(nv) <= 8192 and not re.search(r"[\"'`\r\n]", nv + str(key)):
                    pk = {k for _, _, k in ss_scan(unicodedata.normalize("NFKC", f'"{key}": "{nv}"')) if k in SS_ASSIGN_KINDS}
                # A value the line above cannot write as one quoted value (it holds a quote, a backtick or a line break, or is
                # long): the credential-name rule is applied to the decoded key and value directly, so such a password is
                # redacted whole as well (review round 0)
                elif (SS_CRED_NAME.search(_ss_camel(unicodedata.normalize("NFKC", str(key)).strip()))
                      and _ss_literal(unicodedata.normalize("NFKC", nv), True)
                      and not _ss_skipped("credential-assignment")):
                    pk = {"credential-assignment"}
                if pk: kinds.update(pk); nv = _ss_marker(pk)
            while nk in out: nk += "_"
            out[nk] = nv
        return out
    return o
def ss_redact_doc(text):
    """ss_redact for a whole file body. A JSON document, and each JSON line of a JSON-lines file, is decoded first: an escape
    cannot hide a shape, and a redaction never breaks the JSON the runner reads back. Everything else is scanned as text."""
    if text.lstrip()[:1] not in ("{", "["): return ss_redact(text)
    try: doc = json.loads(text)
    except Exception: doc = None
    if isinstance(doc, (dict, list)):
        kinds = set(); new = _ss_walk(doc, kinds)
        return (json.dumps(new) + ("\n" if text.endswith("\n") else ""), sorted(kinds)) if kinds else (text, [])
    out = []; block = []; kinds = []
    def flush():
        if block:
            t, k = ss_redact("\n".join(block)); out.append(t); kinds.extend(x for x in k if x not in kinds); block.clear()
    for ln in text.split("\n"):
        o = None
        if ln.lstrip()[:1] in ("{", "["):
            try: o = json.loads(ln)
            except Exception: o = None
        # a line that is a bare list of 32 byte values stays text: whether it counts depends on the name on the line before it
        if not isinstance(o, (dict, list)) or (isinstance(o, list) and _ss_bytes(o) == 32): block.append(ln); continue
        flush(); k = set(); new = _ss_walk(o, k)
        out.append(json.dumps(new) if k else ln); kinds.extend(x for x in sorted(k) if x not in kinds)
    flush()
    return ("\n".join(out), kinds) if kinds else (text, [])
def plain_under_home(path):
    """False when a folder between the queue home and the file is a symlink. reports/ is writable by agents (B1): a folder link
    planted there must never lead the runner, which runs as bark, to a file somewhere else."""
    rel = os.path.relpath(os.path.abspath(str(path)), HOME)
    if rel == ".." or rel.startswith(".." + os.sep): return True   # not in the queue home at all
    cur = HOME
    for part in rel.split(os.sep)[:-1]:
        cur = os.path.join(cur, part)
        if os.path.islink(cur): return False
    return True
def ss_scan_file(path):
    """Redact one file in place. Returns the kinds found ([] = clean, the file is not touched). Raises when the file cannot be
    checked (a symlink, a symlinked folder on its path, not a regular file, too large, unreadable): the caller counts that as a hit."""
    if not plain_under_home(path): raise OSError("a folder on its path is a symlink")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)   # O_NONBLOCK: a FIFO planted at the path must not hang the runner
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode): raise OSError("not a regular file")
        if st.st_size > SS_MAX_BYTES: raise OSError("too large to scan")
        raw = f.read(SS_MAX_BYTES + 1)
        if len(raw) > SS_MAX_BYTES: raise OSError("too large to scan")
        new, kinds = ss_redact_doc(raw.decode("utf-8", "surrogateescape"))
        if kinds:
            # Written into the same inode, so owner, mode and ACL stay (reports are written by bark-agent). The reports folder is
            # writable by agents: never write through a link or into a file swapped in. The read handle is still open here, so the
            # inode number of the file that was read cannot have been given to another file.
            wfd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(wfd, "wb") as w:
                st2 = os.fstat(w.fileno())
                if not stat.S_ISREG(st2.st_mode) or (st2.st_dev, st2.st_ino) != (st.st_dev, st.st_ino): raise OSError("replaced during the scan")
                w.truncate(0); w.write(new.encode("utf-8", "surrogateescape"))
    return kinds
def relhome(path):
    try: return os.path.relpath(path, HOME)
    except Exception: return os.path.basename(str(path))

# ---------- usage pacing (queue-21; owner 9 Dec late Q5 A, lanes direction, 9 Dec evening "Allowance") ----------
# Every pace.minutes (30) the runner reads `claude -p /usage` and moves the Claude lane count so weekly usage follows a straight
# line to about 100% at the weekly reset: lanes x needed rate / burn rate since the last change, at most 3 lanes per step, no
# increase while the 5-hour window is at 90% or more. Same rule as the interim hooks/pace.py, which this replaces. The lane count,
# the samples, the last-day boost and the Fable mode live in state/usage-pace.json, never in the tracked settings.json; settings
# keeps the bounds and the off switch: pace = {enabled, min_slots, max_slots, minutes, critical_xhigh}.
PACE_FAST, PACE_SLOW = 1.15, 0.85      # rate band around the needed rate
PACE_STEP = 3                          # at most 3 lanes per step
PACE_SESSION_GUARD = 90                # 5-hour window at or above this: no increase (more lanes would only queue)
FABLE_RESERVE, FABLE_AHEAD = 15, 5     # owner M11: ~15% kept for CRITICAL work until the last day; tolerance above the line
FABLE_LEAVE = 3                        # queue-38 (rf7-006): priority starts above line + FABLE_AHEAD and ends only below line + FABLE_LEAVE
FABLE_WARN_EVERY = 3600                # queue-38 (rf7-006): one log line per hour while the /usage Fable line cannot be read
PACE_CUT_WAIT_DEFAULT = 60             # queue-38 (rf7-007): minutes after a cut before the next cut, when costs/all.tsv gives no median
PACE_CUT_WAIT_BOUNDS = (30, 360)       # the median item duration is kept inside these minutes (a ledger with odd rows cannot stop cuts for days)
PACE_LOCK = threading.RLock()
def pace_cfg():
    """settings.pace with defaults. enabled must be a JSON true (absent = off: settings.claude_slots rules, as before queue-21).
    min_slots also honours the older settings.pace_min_slots floor (owner t220/t222: never below 4 without T3)."""
    c = SETTINGS.get("pace") if isinstance(SETTINGS.get("pace"), dict) else {}
    def num(v, d):
        try: return int(v)
        except Exception: return d
    lo = max(1, num(c.get("min_slots"), 3), num(SETTINGS.get("pace_min_slots"), 0))
    hi = max(lo, num(c.get("max_slots"), 10))
    return {"enabled": c.get("enabled") is True, "min_slots": lo, "max_slots": hi, "minutes": max(5, num(c.get("minutes"), 30)),
            "critical_xhigh": c.get("critical_xhigh", True) is not False, "lead_hours": pace_hours(c.get("lead_hours")),
            "promo_end": pace_promo_end(c.get("promo_end"))}
# Claude's holiday promotion: usage counts half until 4 Jan 2027 01:00 CET. The observed burn already holds that discount, so
# nothing is scaled now. From pool1's next week (31 Dec 2026 07:00 CET) the hours after the end are planned at the normal rate.
PACE_PROMO_END = {"pool": "pool1", "plan_from": "2026-12-31T07:00:00+01:00", "ends": "2027-01-04T01:00:00+01:00", "factor": 2.0}
def pace_hours(v):
    """A finite, non-negative number of hours (at most 48); anything unreadable is 0."""
    try: h = float(v or 0)
    except (TypeError, ValueError, OverflowError): return 0.0
    return min(max(h, 0.0), 48.0) if h == h and h not in (float("inf"), float("-inf")) else 0.0
def pace_promo_end(v):
    """{pool, plan_from, ends, factor} with epoch times, or None when off or unreadable."""
    if not isinstance(v, dict): return None
    try:
        a = datetime.datetime.fromisoformat(str(v["plan_from"])); b = datetime.datetime.fromisoformat(str(v["ends"]))
        f = float(v.get("factor", 2.0))
        if a.tzinfo is None or b.tzinfo is None or not (1.0 <= f <= 4.0) or b <= a: return None
        return {"pool": str(v.get("pool") or "pool1"), "plan_from": a.timestamp(), "ends": b.timestamp(), "factor": f}
    except (KeyError, TypeError, ValueError, OverflowError): return None
def pace_file(): return P("state", "usage-pace.json")
def pace_doc():
    try:
        d = json.load(open(pace_file()))
        return d if isinstance(d, dict) else {}
    except Exception: return {}
def pace_state(pool=None):
    """queue-60: the pacing state of one Claude pool.
    The default pool is this thread's (current_pool).
    The first pool's state is the file's top level, as before.
    Another pool's is its own entry under "pools", in that form."""
    p = pool or current_pool(); d = pace_doc()
    if not p.get("config_dir"): return d
    e = d["pools"].get(p["name"]) if isinstance(d.get("pools"), dict) else None
    return dict(e) if isinstance(e, dict) else {}
def pace_save(st, pool=None):
    os.makedirs(P("state"), exist_ok=True)
    p = pool or current_pool()
    if p.get("config_dir"):   # queue-60: only this pool's entry changes
        d = pace_doc(); ps = d["pools"] if isinstance(d.get("pools"), dict) else {}
        ps[p["name"]] = st; d["pools"] = ps; st = d
    tmp = pace_file() + f".tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(st, f, indent=1)
    os.replace(tmp, pace_file())
def pace_seed_boost(st, now=None):
    """review fix (queue-21 round 1): a T3 settings.boost with claude_slots sets the paced lane count when the boost starts (or its
    claude_slots or until changes), as hooks/pace.py paced from boost.claude_slots; the pacer then paces from there (the burn is
    measured from that moment) and keeps the count when the boost ends. Inside pace.min_slots/max_slots. Changes `st` in place;
    True when it did."""
    b = SETTINGS.get("boost") if isinstance(SETTINGS.get("boost"), dict) else {}
    if not boost_until() or "claude_slots" not in b: return False
    try: n = int(b["claude_slots"])
    except Exception: return False
    key = f"{b.get('until')}|{n}"
    if st.get("boost_seed") == key: return False
    c = pace_cfg()
    st["boost_seed"] = key; st["lanes"] = max(c["min_slots"], min(c["max_slots"], n)); st["last_change"] = now or time.time()
    return True
def pace_lanes(base=None):
    """The Claude lane count while pacing is on: the paced count in state, else `base` (settings claude_slots), inside the bounds.
    A T3 boost's claude_slots seeds the count first (pace_seed_boost); only the runner process saves that seed, other callers
    (`bqueue status`) see the same count without writing state."""
    c = pace_cfg()
    with PACE_LOCK, pool_scope(first_pool()):   # queue-60: always the first pool's count
        st = pace_state()
        if pace_seed_boost(st):
            if _IS_RUNNER[0] and not DRY:
                pace_save(st); pace_log(f"pace: T3 boost claude_slots {SETTINGS['boost'].get('claude_slots')}: Claude lanes -> {st['lanes']}, paced from there")
    try: n = int(st.get("lanes", base if base is not None else SETTINGS.get("claude_slots", 3)))
    except Exception: n = int(base or 3)
    return max(c["min_slots"], min(c["max_slots"], n))
def pace_boost_until(now=None, pool=None):
    """End (epoch) of the pacer's last-day boost, 0 when none is active. Only while pacing is on."""
    # queue-60: one Claude pool's boost (default: this thread's pool).
    if not pace_cfg()["enabled"]: return 0
    try: u = float(pace_state(pool).get("boost_until") or 0)
    except Exception: return 0
    return u if (now or time.time()) < u else 0
def pace_log(msg):
    log(msg)
    try:
        os.makedirs(LOGS, exist_ok=True)
        with open(os.path.join(LOGS, "pace.log"), "a", encoding="utf-8") as f: f.write(f"{now_s()} {msg}\n")
    except Exception: pass

# ---------- Claude pools (queue-60, owner 17 Dec 2026 B1 A) ----------
# A second Claude account is a second Claude pool.
# Each pool has its own pause files and /usage pacing entry.
# Each pool also has its own paced lanes.
# All pools together get at most pace.max_slots lanes (owner: 8).
# settings claude_pools is a list of {"name", "config_dir"}.
# The first entry is today's pool, with no config_dir.
# Its agents load their own token, as before.
# Each other entry names a CLAUDE_CONFIG_DIR folder in the agent home.
# Its account is logged in there.
# The runner never opens anything in that folder.
# It only passes the path to the agent unit and /usage.
# See docs/howto.d/queue-60-second-claude-pool.md.
POOL_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
POOL_DIR_NAME_RE = re.compile(r"\.claude-[a-z0-9][a-z0-9-]{0,39}")   # the config_dir folder's own name, e.g. .claude-pool2
POOL_DIR_ROOT = "/home/bark-agent"   # the one home the agent unit binds (github.py sandbox_cmd); tests point it at a scratch folder
POOL_KEYS = ("name", "config_dir")   # plus "_note"-style keys, which are ignored as everywhere in settings.json
DEFAULT_POOL_NAME = "pool1"
# A token in the environment beats a config dir login.
# So a second pool's unit unsets these names.
# Their values are never read.
CLAUDE_TOKEN_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
PACE_BASE = [None]   # settings claude_slots (with a T3 boost's) before reload_settings put the paced total there
_POOLS = {"v": (None, None, "")}   # (settings value as JSON, checked pools, fault): one tuple, swapped whole
_POOLS_WARNED = set()
_POOL_CTX = threading.local()
def pool_dir_fault(d):
    """The reason `d` cannot be a second pool's config_dir.
    It is "" when `d` can be one.
    It must be a folder directly inside POOL_DIR_ROOT, the agent home.
    That is the one home the agent unit binds.
    Its name must be .claude-<a-z, 0-9, ->.
    So .claude (the first pool's), .config and .ssh cannot be named.
    Nor can a path with a // or .. part.
    Only the text is checked: nothing in the folder is opened."""
    root = POOL_DIR_ROOT.rstrip("/")
    if isinstance(d, str) and d.startswith(root + "/") and POOL_DIR_NAME_RE.fullmatch(d[len(root) + 1:]): return ""
    return f"must be {root}/.claude-<a-z0-9->, as {root}/.claude-pool2"
def pools_check(raw):
    """(pools, why) for settings claude_pools.
    pools is a list of {"name", "config_dir"}.
    The first pool's config_dir is None.
    why is "" when the list is valid.
    Absent: one pool, today's.
    Any fault keeps only the first pool, as before queue-60.
    That is fail closed.
    It keeps that pool's name if valid, else pool1."""
    first = raw[0] if isinstance(raw, list) and raw and isinstance(raw[0], dict) else {}
    n0 = first.get("name")
    keep = [{"name": n0 if isinstance(n0, str) and POOL_NAME_RE.fullmatch(n0) else DEFAULT_POOL_NAME, "config_dir": None}]
    if raw is None: return keep, ""
    if not isinstance(raw, list) or not raw: return keep, "it must be a list of pool entries"
    out, names, dirs = [], set(), set()
    for i, e in enumerate(raw, 1):
        if not isinstance(e, dict): return keep, "one of the entries is not an object"
        extra = sorted(str(k) for k in e if k not in POOL_KEYS and not str(k).startswith("_"))
        if extra: return keep, f"an entry has a key other than name or config_dir: {','.join(extra)[:80]}"
        n, d = e.get("name"), e.get("config_dir")
        if not (isinstance(n, str) and POOL_NAME_RE.fullmatch(n)): return keep, "pool names must match [a-z0-9][a-z0-9-]{0,23}"
        if n in names: return keep, "two of the pools have the same name"
        if i == 1:
            if d is not None: return keep, "the first pool takes no config_dir; its agents keep their token"
        else:
            why = pool_dir_fault(d)
            if why: return keep, f"pool {n}: config_dir {why}"
            if d in dirs: return keep, f"pool {n} uses the config_dir of another pool"
            dirs.add(d)
        names.add(n); out.append({"name": n, "config_dir": d})
    return out, ""
def claude_pools():
    """The Claude pools in settings order, checked by pools_check.
    The check is cached per settings value.
    A faulty list keeps only the first pool.
    The fault is logged once and shown in STATUS.md (pools_fault)."""
    raw = SETTINGS.get("claude_pools")
    try: key = json.dumps(raw, sort_keys=True)
    except Exception: key = repr(raw)
    k, pools, why = _POOLS["v"]
    if k != key:
        pools, why = pools_check(raw); _POOLS["v"] = (key, pools, why)
        if why and why not in _POOLS_WARNED:
            _POOLS_WARNED.add(why); log("settings claude_pools ignored " f"({why}); " "only the first Claude pool runs")
    return [dict(p) for p in pools]
def pools_fault(): claude_pools(); return _POOLS["v"][2]
def multi_pool(): return len(claude_pools()) > 1
def first_pool(): return claude_pools()[0]
def pool_named(name): return next((p for p in claude_pools() if p["name"] == name), None)
def current_pool():
    """The Claude pool this thread's agent calls run on.
    It is the one pool_scope set, else the first pool.
    run_item sets the item's pool.
    An agent call reads this pool's pause files and pacing state.
    The last-day boost and the Fable mode are this pool's too."""
    p = getattr(_POOL_CTX, "pool", None)
    return dict(p) if p else first_pool()
@contextlib.contextmanager
def pool_scope(pool):
    """Run the block on `pool`, a claude_pools entry.
    None means the first pool.
    The thread's pool comes back after the block."""
    prev = getattr(_POOL_CTX, "pool", None); _POOL_CTX.pool = dict(pool) if pool else None
    try: yield
    finally: _POOL_CTX.pool = prev
def pool_rescope(pool):
    """Move the rest of this thread's open pool_scope to `pool`.
    run_item does this when the item cannot use its pool."""
    _POOL_CTX.pool = dict(pool) if pool else None
def pool_note(provider="claude"):
    """" (pool <name>)" for texts while several pools run.
    It names this thread's Claude pool.
    With one pool it is "": every text stays as before."""
    return f" (pool {current_pool()['name']})" if provider in ("claude", "fable", "haiku") and multi_pool() else ""
def pace_start_slots():
    """Where a pool's pacing starts when its state has no lanes.
    That is settings claude_slots.
    With several pools, reload_settings put their paced total there.
    So the value from before, PACE_BASE, is used then."""
    return PACE_BASE[0] if multi_pool() and PACE_BASE[0] is not None else SETTINGS.get("claude_slots", 3)
def pool_lanes(pool):
    """One pool's paced lane count, inside pace.min_slots/max_slots.
    The first pool's is pace_lanes, with a T3 boost's seed.
    Another pool's is its own entry's `lanes`.
    That is 0 until its first good /usage reading.
    So it takes no item before then."""
    if not pool.get("config_dir"): return pace_lanes(pace_start_slots())
    c = pace_cfg()
    try: n = int(pace_state(pool).get("lanes") or 0)
    except Exception: n = 0
    return max(c["min_slots"], min(c["max_slots"], n)) if n > 0 else 0
def paced_total(base=None):
    """The Claude lane cap while pacing is on.
    One pool: pace_lanes(base), as before.
    Several: the sum of every pool's paced lanes (pool_lanes).
    The sum is at most pace.max_slots.
    Owner B1 A: up to 8 Claude lanes across both pools."""
    pools = claude_pools()
    if len(pools) == 1: return pace_lanes(base)
    return min(pace_cfg()["max_slots"], sum(pool_lanes(p) for p in pools))
