#!/usr/bin/env python3
"""Bark queue runner. Reads prompt items from queue.tsv, runs at most N at once, fresh-session
review, max 2 fix rounds, one DRAFT PR per item. Never merges, never pushes to trunk/main, never
generates new prompts. See HOWTO.md."""
import zlib, os, sys, json, re, time, subprocess, threading, fnmatch, shutil, datetime, fcntl, argparse, urllib.request, uuid, signal, glob
import unicodedata, stat, getpass
from zoneinfo import ZoneInfo

HOME = os.environ.get("BQ_HOME", "/home/bark/code/bark-queue")
DRY = os.environ.get("BQ_DRY") == "1"
P = lambda *a: os.path.join(HOME, *a)
QUEUE_TSV, HELD_TSV = P("queue.tsv"), P("queue-held.tsv")
PROMPTS, STATE, LOGS, REVIEWS = P("prompts"), P("state"), P("logs"), P("reviews")
STOPFILE, PAUSEFILE = P("STOP"), P("state", "pause-until")
QUEUE_MD = os.environ.get("BQ_QUEUE_MD", "/home/bark/bark-context/QUEUE.md")
COLS = ["id", "repo", "base", "model", "prompt_file", "areas", "depends", "commit_subject", "title", "adopt", "kind"]
# queue-03 (research-12 F2): optional columns after `kind`. A row may stop after `kind`; a missing optional column reads as "-".
# review_model = a models.json key (or claude:<m> / opencode:<m>) added as an extra, first reviewer; it never replaces one (reviewers_for; HOWTO step 3).
OPT_COLS = ["review_model"]
TERMINAL_OK = {"done", "done-blocked"}
TERMINAL = TERMINAL_OK | {"failed", "no-changes"}
MD_BEGIN, MD_END = "<!-- bqueue:begin -->", "<!-- bqueue:end -->"
LOCK = threading.RLock()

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
            "claude_slots": 3, "opencode_slots": 4, "max_load_per_cpu": 2.0,
            "fan_in_alert": 5, "fan_in_alert_minutes": 60, "fan_in_show": 5, "max_chain": 4,   # queue-26 (owner t193u, 10 Dec 2026)
            # queue-29 (T3 t242/t246, Charlie 12 Dec 03:09/03:40): planning gate. plan_max_fan_in = N of `bqueue plan-check`;
            # dir_area_reasons = {item id glob: {directory area: reason}}; merge_first_min = queued items a PR must hold before
            # its review/fix work goes ahead of new implementation; plan_gate_add = "refuse" (default, queue-29b, T3 t250) or "warn"
            # (see plan_gate: used by `bqueue add` and `bqueue release`).
            "plan_max_fan_in": 3, "dir_area_reasons": {}, "merge_first_min": 2, "plan_check_minutes": 60, "plan_gate_add": "refuse",
            "log_rotate_mb": 20, "log_keep": 5,   # queue-09: logs/runner.log rotates at 20 MB, 5 old files kept
            "worktree_keep": [],   # queue-09: item-id globs whose worktrees prune_worktrees never removes ("*" = none removed)
            "bloom_imported": False}   # true once bark-recon is imported into BLOOM main: BLOOM rows then need gate-11 subjects (import-04 F2)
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
    """The effort a Claude run uses: the boost effort while a boost is active (not for Haiku), else None (keep the model's)."""
    e = (SETTINGS.get("boost") or {}).get("effort")
    return e if e and boost_until() and "haiku" not in str(model) else None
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
    u = boost_until()
    if u: SETTINGS.update({k: v for k, v in SETTINGS["boost"].items() if k in BOOST_KEYS})
    if pace_cfg()["enabled"]: SETTINGS["claude_slots"] = pace_lanes(SETTINGS.get("claude_slots"))   # queue-21: lanes from state/
    if DRY or HOME != "/home/bark/code/bark-queue": return
    try:   # queue-21: xhigh is granted per agent run (write_effort_grant); the old global boost file let every process use xhigh
        if os.path.exists(EFFORT_BOOST_FILE): os.remove(EFFORT_BOOST_FILE); log(f"removed {EFFORT_BOOST_FILE}: effort is granted per agent run now (queue-21)")
    except Exception as e: log(f"effort boost file: {str(e)[:120]}")
SETTINGS.update(env_settings())
REPOS = load_json("repos.json", {})
MODELS = load_json("models.json", {})

def now_s(): return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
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

# ---------- items and state ----------
def parse_tsv(path):
    items = []
    if not os.path.exists(path): return items
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.rstrip("\n")
        if not line.strip() or line.startswith("#"): continue
        f = line.split("\t")
        f += ["-"] * (len(COLS) - len(f))
        it = dict(zip(COLS, f[:len(COLS)])); it["_line"] = n
        for k, c in enumerate(OPT_COLS): it[c] = (f[len(COLS) + k].strip() or "-") if len(f) > len(COLS) + k else "-"
        items.append(it)
    return items
def areas_of(it): return [a.strip() for a in it["areas"].split(",") if a.strip() and a.strip() != "-"]
def kind_of(it):
    k = (it.get("kind") or "-").strip().lower()
    return "research" if k in ("research", "audit") else "code"
def deps_of(it): return [a.strip() for a in it["depends"].split(",") if a.strip() and a.strip() != "-"]
def sdir(id): d = P("state", id); os.makedirs(d, exist_ok=True); return d
def sget(id, key, default=None):
    try: return open(os.path.join(P("state", id), key)).read().strip()
    except Exception: return default
def sset(id, key, val):
    if key == "note": val = scrub(val)   # queue-08: notes go to STATUS.md, QUEUE.md and the PR's attention comment
    with open(os.path.join(sdir(id), key), "w") as f: f.write(str(val) + "\n")
def status(id): return sget(id, "status")
def setstatus(id, st, note=None):
    if st in TERMINAL: st, note = secret_gate(id, st, note)   # queue-08: the item's files are scanned before it can end
    sset(id, "status", st)
    if note is not None: sset(id, "note", note)
    sync_md()
    try: sync_merge_label(id)
    except Exception as e: log(f"{id}: merge-label sync failed: {str(e)[:200]}")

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
                if SS_WORD_RUN.fullmatch(c) and len(c.split()) in SS_MNEMONIC_COUNTS: hits.append((s, s + len(c), "seed-words"))
        if nl < 0: break
        pos = nl + 1
    for q in SS_QUOTED.finditer(text):   # a word run in multi-line quoted text
        c = q.group(q.lastindex)
        if "\n" in c and SS_WORD_RUN.fullmatch(c) and len(c.split()) in SS_MNEMONIC_COUNTS: hits.append((q.start(q.lastindex), q.end(q.lastindex), "seed-words"))
    for m in SS_BYTE_ARRAY.finditer(text):
        if len(re.findall(r"[0-9]+", m.group(0))) == 32:
            pre = text[max(0, m.start() - 256):m.start()]
            if not (SS_SEED_ASSIGN.search(pre) or SS_SEED_CALL.search(pre)): continue
        hits.append((m.start(), m.end(), "byte-array"))
    for m in SS_HEX_KEY.finditer(text): hits.append((m.start(1), m.end(1), "hex-key"))
    skip = set(SETTINGS.get("secret_scan_skip_kinds") or [])   # a dated owner or T3 decision in settings.json; empty by default
    return [h for h in hits if h[2] not in skip]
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
def secret_hit_files(id):
    """The files (relative to the queue home) recorded in state/<id>/secret-hit."""
    try: return {l.split("\t")[1] for l in open(P("state", id, "secret-hit"), encoding="utf-8").read().splitlines() if l.count("\t") >= 2}
    except Exception: return set()
def secret_mark(id, path, kinds, why=None, block=True):
    """Record a hit for the item: one line (time, file, kinds) in state/<id>/secret-hit, and the log line. Never the value.
    block=False (settings secret_block_on_logs = false, for a file under logs/): recorded in state/<id>/secret-seen instead,
    which blocks nothing."""
    rel = relhome(path); tail = "" if block else "; not blocking (settings secret_block_on_logs = false)"
    with LOCK:
        with open(os.path.join(sdir(id), "secret-hit" if block else "secret-seen"), "a", encoding="utf-8") as f: f.write(f"{now_s()}\t{rel}\t{','.join(kinds)}\n")
    if why: log(f"{id}: secret scan could not check {rel} ({why}); " + ("counted as a possible secret (fail closed)" if block else "not blocking (settings secret_block_on_logs = false)"))
    else: log(f"{id}: secret redacted in {rel} (shape: {', '.join(kinds)}; the value is not logged{tail})")
def secret_scan_targets(id):
    """Requirement 4: the item's logs/<id>/, its review files and its report; plus the state files made from its transcripts."""
    out = [os.path.join(dp, f) for dp, _, fn in os.walk(P("logs", id)) for f in fn]
    out += glob.glob(P("reviews", glob.escape(id) + ".round*"))
    out += [p for p in glob.glob(P("reports", "*", glob.escape(id) + ".md")) if plain_under_home(p)]   # never through a folder link (run_research refuses those)
    out += [P("state", id, n) for n in ("implement-summary.md", "implement-summary-comment.md", "fix-pending.json", "attention-comment.md", "review-verdicts.json")]
    return sorted(p for p in set(out) if os.path.lexists(p))
def secret_sweep(id, paths=None):
    """Scan the given files (default: all of the item's, secret_scan_targets) and redact them in place. A file with a hit, or
    one that cannot be checked, is recorded with secret_mark. Returns the files that block the item.
    settings secret_block_on_logs = false: a hit in a file under logs/ (a transcript holds every tool output of an OpenCode run,
    so repository fixtures and lock files show up there) is still redacted and logged, but blocks nothing; a text made from
    the transcript is scanned itself before it is posted, and again when the item ends."""
    if not SETTINGS.get("secret_scan", True): return []   # rollback switch (HOWTO); on by default
    found = []
    for p in (secret_scan_targets(id) if paths is None else [x for x in paths if os.path.lexists(x)]):
        block = bool(SETTINGS.get("secret_block_on_logs", True)) or not path_inside(p, P("logs"))
        try: kinds = ss_scan_file(p)
        except Exception as e:
            secret_mark(id, p, ["unscanned"], why=f"{type(e).__name__}: {str(e)[:80]}", block=block); found += [p] if block else []; continue
        if kinds: secret_mark(id, p, kinds, block=block); found += [p] if block else []
    return found
def secret_gate(id, st, note):
    """Called when an item is about to end (setstatus with a terminal status): scan its files first. With a recorded hit the
    item ends `done-blocked` with the note "possible secret in transcript" (owner Q2). An item that had failed or made no changes
    ends `failed` with the same note, so it never counts as done for the items that depend on it. The outcome it would have
    had is kept in state/<id>/secret-outcome for `bqueue secret-clear`."""
    if not SETTINGS.get("secret_scan", True): return st, note
    try: secret_sweep(id)
    except Exception as e: secret_mark(id, P("logs", id), ["unscanned"], why=f"sweep failed, {type(e).__name__}: {str(e)[:80]}")
    files = sorted(secret_hit_files(id))
    if not files and not os.path.lexists(P("state", id, "secret-hit")): return st, note
    if not str(note or "").startswith(SECRET_NOTE):
        sset(id, "secret-outcome", json.dumps({"status": st, "note": note if note is not None else (sget(id, "note") or "")}))
    return ("done-blocked" if st in TERMINAL_OK else "failed"), (
        f"{SECRET_NOTE}: {len(files)} file(s) redacted or unchecked ({', '.join(files)[:200]}); none of them was posted to GitHub; "
        f"the item had ended '{st}'. T3: read them, then `bqueue secret-clear {id}` (HOWTO)")
def post_agent_text(id, url, path, sources=()):
    """The one way agent-written text (a review, the implementer's summary) reaches GitHub. The file is scanned first; it is
    not posted when it, or a transcript it was made from (`sources`), had a secret-shaped hit (queue-08). True when posted."""
    if SETTINGS.get("secret_scan", True):
        secret_sweep(id, [path])
        hit = secret_hit_files(id); bad = [relhome(p) for p in [path] + list(sources) if relhome(p) in hit]
        if bad:
            with open(os.path.join(sdir(id), "secret-unposted"), "a", encoding="utf-8") as f: f.write(f"{now_s()}\t{relhome(path)}\n")
            log(f"{id}: {relhome(path)} is not posted to GitHub: {SECRET_NOTE} ({', '.join(bad)})")
            return False
    if DRY and url:   # dry runs post nothing; tests read what would have been posted
        with open(os.path.join(sdir(id), "dry-posted"), "a", encoding="utf-8") as f: f.write(relhome(path) + "\n")
    pr_comment(url, path); return True
def secret_block_if_hit(id):
    """A hit found after the item ended (the later-gates log is written then): give the ended item its blocked status now."""
    st = status(id)
    if st in TERMINAL and os.path.lexists(P("state", id, "secret-hit")) and not str(sget(id, "note") or "").startswith(SECRET_NOTE):
        setstatus(id, st, sget(id, "note"))

# ---------- areas / overlap ----------
def is_glob(a): return any(c in a for c in "*?[")
def lit(a):
    m = re.search(r"[*?\[]", a)
    return a[:m.start()] if m else a
def area_overlap(a, b):
    if is_glob(a) or is_glob(b):
        x, y = lit(a), lit(b)
        return x.startswith(y) or y.startswith(x)
    x, y = a.rstrip("/"), b.rstrip("/")
    return x == y or x.startswith(y + "/") or y.startswith(x + "/")
def any_overlap(A, B): return [(a, b) for a in A for b in B if area_overlap(a, b)]
def file_in_area(f, a):
    if is_glob(a): return fnmatch.fnmatch(f, a) or f.startswith(lit(a).rstrip("/") + "/") and a.endswith("/")
    a = a.rstrip("/"); return f == a or f.startswith(a + "/")

# ---------- GitHub (cached) ----------
_prcache = {}
# ---------- bark-agent sandbox (owner pick B1, 9 Dec 2026) ----------
# Items in agent mode live under AGENT_ROOT, owned by the no-sudo user bark-agent. Every git command on them runs as
# bark-agent (its own fine-grained token), and every agent, setup or later-gate run is a transient systemd service as
# bark-agent: /home and /srv hidden except a read-only list of paths, the reports folder writable, no sudo
# (NoNewPrivileges), other processes invisible, private /tmp on disk. Rollback: settings agent_user.enabled = false.
AGENT_ROOT = "/srv/bark-work"
AGENT_USER = "bark-agent"
AGENT_GIT = "/usr/local/bin/bark-agent-git"
def in_agent_root(path): return bool(path) and str(path).startswith(AGENT_ROOT + "/")
def agent_repo_path(repo_name): return f"{AGENT_ROOT}/repos/{repo_name}"
def agent_git_cmd(args, env=None):
    return ["sudo", "-n", "-u", AGENT_USER, "-H"] + (["env"] + [f"{k}={v}" for k, v in (env or {}).items()] if env else []) + [AGENT_GIT] + list(args)
def agent_tmpdir(id): return f"{AGENT_ROOT}/tmp/{id}"
def sandbox_cmd(id, wt, cmd, prefix="bqa", etherscan=False):
    """cmd wrapped as a transient system service running as bark-agent (see above). Unit: <prefix>-<id>.service."""
    cfg = SETTINGS.get("agent_user", {})
    tdir = agent_tmpdir(id)
    subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, tdir], cwd="/", capture_output=True)
    ro = cfg.get("ro_paths", ["/home/bark/bark-context", "/home/bark/code/bark-queue", "/home/bark/code/BLOOM", "/home/bark/code/bark-recon",
                              "-/home/bark/code/claude-review", "/home/bark/.npm-global", "/home/bark/.local/bin/claude", "-/srv/bark-queue"])
    props = ["User=" + AGENT_USER, "Group=" + AGENT_USER, "WorkingDirectory=" + wt, "NoNewPrivileges=yes", "PrivateDevices=yes",
             "ProtectSystem=strict", "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes", "ProtectProc=invisible",
             "TemporaryFileSystem=/home /srv",
             f"BindPaths=/home/{AGENT_USER} {AGENT_ROOT}/repos {AGENT_ROOT}/wt {tdir}:/tmp {HOME}/reports",
             "BindReadOnlyPaths=" + " ".join(ro),
             f"TemporaryFileSystem={HOME}/state {HOME}/logs",
             f"Environment=HOME=/home/{AGENT_USER} USER={AGENT_USER} PATH=/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/tmp LANG=C.UTF-8 BQ_ITEM={id}",
             f"EnvironmentFile=/home/{AGENT_USER}/.config/{AGENT_USER}/claude.env", f"EnvironmentFile=/home/{AGENT_USER}/.config/{AGENT_USER}/github.env",
             "RuntimeMaxSec=" + str(SETTINGS["agent_timeout_min"] * 60 + 120)] + cfg.get("extra_properties", [])
    if etherscan and os.path.exists(ETHERSCAN_ENV): props.append("EnvironmentFile=" + ETHERSCAN_ENV)
    it_ = next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
    if cfg.get("programs_enabled") and it_ and cfg.get("exclude_areas_re") and re.search(cfg["exclude_areas_re"], it_.get("areas", "")):
        pt = cfg.get("programs_toolchain", {})   # Rust/Solana/Anchor read-only from bark's install; CARGO_HOME is per item (/tmp is the item's own folder)
        props += ["BindReadOnlyPaths=" + " ".join(pt.get("ro", ["/home/bark/.cargo", "/home/bark/.rustup", "/home/bark/.avm", "/home/bark/.local/share/solana", "/home/bark/.cache/solana"])),
                  "Environment=" + " ".join(pt.get("env", ["RUSTUP_HOME=/home/bark/.rustup", "CARGO_HOME=/tmp/cargo-home", "PATH=/home/bark/.cargo/bin:/home/bark/.local/share/solana/install/active_release/bin:/home/bark/.local/bin:/usr/local/bin:/usr/bin:/bin"]))]
    out = ["sudo", "-n", "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--service-type=exec", f"--unit={prefix}-{id}"]
    for pr in props: out += ["-p", pr]
    return out + ["--"] + list(cmd)
def stop_unit(unit):
    subprocess.run(["sudo", "-n", "systemctl", "stop", unit if unit.endswith(".service") else unit + ".service"], cwd="/", capture_output=True, timeout=120)
def agent_mode_for(it):
    """New items only: never an adopted worktree, only Claude-runner items, only those the rollout settings name."""
    cfg = SETTINGS.get("agent_user", {})
    if DRY or not cfg.get("enabled") or it.get("adopt") not in ("-", "", None): return False
    if (resolve_model(it["model"]) or {}).get("runner") != "claude": return False
    if any(fnmatch.fnmatch(it["id"], g) for g in cfg.get("exclude", [])): return False
    if cfg.get("exclude_areas_re") and not cfg.get("programs_enabled") and re.search(cfg["exclude_areas_re"], it.get("areas", "")): return False
    return kind_of(it) in cfg.get("kinds", []) or any(fnmatch.fnmatch(it["id"], g) for g in cfg.get("items", []))
GH_GLOBAL_ARG = ("-R", "--repo", "--hostname")
def gh_refused(cmd):
    """queue-30 (T3 t239/t240): the runner never cancels a workflow run and never dispatches one. True for `gh run cancel`,
    `gh workflow run` (also behind -R/--repo) and a `gh api` call on a run's cancel/force-cancel or a workflow's dispatches path."""
    if not cmd or os.path.basename(str(cmd[0])) != "gh": return False
    words, skip = [], False
    for w in map(str, cmd[1:]):
        if skip: skip = False; continue
        if w in GH_GLOBAL_ARG: skip = True; continue
        if w.startswith("-"): continue
        words.append(w)
    if words[:2] in (["run", "cancel"], ["workflow", "run"]): return True
    return words[:1] == ["api"] and any(re.search(r"/actions/(?:runs/\d+/(?:force-)?cancel|workflows/[^/\s]+/dispatches)\b", w) for w in words)
def sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if gh_refused(cmd):
        log(f"refused: {' '.join(map(str, cmd))[:160]} (queue-30: the runner never cancels or dispatches a workflow run)")
        return subprocess.CompletedProcess(cmd, 1, "", "refused by the queue-30 CI policy: the runner never cancels or dispatches a workflow run")
    if len(cmd) > 2 and cmd[0] == "git" and cmd[1] == "-C" and in_agent_root(cmd[2]):
        cmd = agent_git_cmd(cmd[1:]); cwd = "/"; env = None   # git on an agent worktree runs as bark-agent (B1)
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, input=input)
def fixture():
    p = os.environ.get("BQ_FIXTURE_PRS")
    return json.load(open(p)) if p else None
# queue-02 (research-12 F5/F6, owner Q2 8 Dec): the scheduler thread's gh calls are bounded. Each poll may make at most
# settings gh_calls_per_poll of them (open_prs and pr_merged), each with a gh_timeout_seconds timeout instead of sh()'s 300 s,
# so one hung call cannot stall every lane for minutes. A call the budget refuses, or one that fails or times out, is an
# unknown answer, and unknown never lets anything start: an unknown PR list starts nothing in its repo, an unknown merge
# state keeps the dependency waiting.
_gh_budget = {"left": None, "refused": 0}
_gh_note_at = {}
def gh_budget_reset():
    """Called at the start of every scheduler poll."""
    _gh_budget["left"] = int(SETTINGS.get("gh_calls_per_poll", 20)); _gh_budget["refused"] = 0
def gh_note(key, msg, every=60):
    """Log msg at most once per `every` seconds per key (the unknown-PR-list reason is logged once a minute)."""
    if time.time() - _gh_note_at.get(key, 0) >= every:
        _gh_note_at[key] = time.time(); log(msg)
def gh_sched(cmd):
    """A gh call made by the scheduler: counted against the poll's budget and given the short timeout. Returns the
    CompletedProcess (a timeout comes back as returncode 124), or None when the poll's budget is used up and gh was not
    called. Callers treat both None and a failure as unknown."""
    if _gh_budget["left"] is not None:
        if _gh_budget["left"] <= 0:
            _gh_budget["refused"] += 1; return None
        _gh_budget["left"] -= 1
    t = int(SETTINGS.get("gh_timeout_seconds", 60))
    try: return sh(cmd, timeout=t)
    except subprocess.TimeoutExpired:
        log(f"gh call timed out after {t} s: {' '.join(cmd[:3])} (counted as unknown)")
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out after {t} s")
def last_open_prs(repo):
    """The last PR list of repo that was read in full (any age), or None if none was. The brake counts with it while the
    repo's list is unknown; scheduling never does."""
    c = _prcache.get(repo)
    return c[1] if c else None
def open_prs(repo):
    """[{number,url,files}] for open PRs of repo. Cached SETTINGS['gh_poll_seconds']. None = unknown (gh failed, timed out,
    or the poll's gh budget ran out): callers start nothing in the repo. A stale list is not returned in its place (queue-02)."""
    fx = fixture()
    if fx is not None: return fx.get("prs", {}).get(repo, [])
    c = _prcache.get(repo)
    if c and time.time() - c[0] < SETTINGS["gh_poll_seconds"]: return c[1]
    slug = REPOS[repo]["slug"]
    r = gh_sched(["gh", "pr", "list", "-R", slug, "--state", "open", "--limit", "200", "--json", "number,url,headRefOid,baseRefName,headRefName,labels"])
    if r is None or r.returncode != 0:
        if r is not None: log(f"gh pr list failed for {repo}: {r.stderr.strip()[:200]}")
        return None  # None = unknown; callers must not start anything on unknown
    try: listed = json.loads(r.stdout)
    except ValueError:
        log(f"gh pr list for {repo} returned unreadable output (counted as unknown)"); return None
    out = []
    for pr in listed:
        key = (repo, pr["number"], pr["headRefOid"])
        if key not in _prcache:   # a failed files read is not cached, so the next poll tries again (it used to stay unknown for good)
            f = gh_sched(["gh", "api", f"repos/{slug}/pulls/{pr['number']}/files", "--paginate", "--jq", ".[].filename"])
            if f is None or f.returncode != 0: return None
            _prcache[key] = (0, f.stdout.split())
        files = _prcache[key][1]
        out.append({"number": pr["number"], "url": pr["url"], "base": pr["baseRefName"], "head": pr["headRefName"], "files": files,
                    "labels": [l.get("name") for l in (pr.get("labels") or [])]})
    _prcache[repo] = (time.time(), out)
    return out
def pr_merged(url):
    """True only when GitHub said MERGED. A merged PR stays merged, so True is kept; any other answer (open, closed, gh
    failure, timeout, budget used up) is kept for settings pr_merged_ttl_seconds (120 s) and counts as not merged, so the
    dependency keeps waiting (fail closed). audit 2026-12-08 / research-12 F6: one gh call per dependency per loop."""
    fx = fixture()
    if fx is not None: return fx.get("states", {}).get(url) == "MERGED"
    c = _merged.get(url)
    if c is True or (c and time.time() - c < int(SETTINGS.get("pr_merged_ttl_seconds", 120))): return c is True
    r = gh_sched(["gh", "pr", "view", url, "--json", "state", "--jq", ".state"])
    if r is None: return False   # budget used up, gh not asked: not merged for now, and nothing cached, so the next poll asks
    ok = r.returncode == 0 and r.stdout.strip() == "MERGED"
    _merged[url] = True if ok else time.time()
    return ok
_merged = {}

# ---------- QUEUE.md (shared claim list) ----------
def manual_claims():
    """Rows of the 'Claims' table in QUEUE.md written by other sessions: (item, status, who, areas)."""
    rows = []
    try: txt = open(QUEUE_MD).read()
    except Exception: return rows
    m = re.search(r"^## Claims.*?$(.*?)(?=^## |\Z)", txt, re.S | re.M)
    if not m: return rows
    for line in m.group(1).splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 4 and c[0] and not set(c[0]) <= set("-: ") and c[0].lower() not in ("item", "id"):
            rows.append((c[0], c[1].lower(), c[2], [a.strip() for a in c[3].split(",") if a.strip()]))
    return rows
# Only the production runner home publishes the CI copy: a test or dry run with its own BQ_HOME must never overwrite it
# (audit 9 Dec 2026 13:30: the probe tests rewrote the live file three times; the runner restored it as "tampering").
PUBLISHED_AREAS_FILE = os.environ.get("BQ_PUBLISHED_AREAS") or ("/srv/bark-queue/commit-scope-areas.tsv" if os.path.realpath(HOME) == "/home/bark/code/bark-queue" else "")
_areas_last = None
def write_areas_file():
    """state/commit-scope-areas.tsv: item id -> declared areas, for bark-recon gate 11 (owner pick A7, 8 Dec 2026 23:10).
    CI on this server reads it; a PR cannot edit it. Written atomically; contains ids and paths only."""
    try:
        waivers = SETTINGS.get("area_waivers", {})   # owner 9 Dec P3: each dated waiver's exact paths join that item's row
        def areas_row(it):
            extra = [w for w in waivers.get(it["id"], {}).get("paths", []) if w not in it["areas"].split(",")]
            return ",".join([a for a in it["areas"].split(",") if a and a != "-"] + extra) or it["areas"]
        rows = ["#id\tareas"] + [f"{it['id']}\t{areas_row(it)}" for it in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)]
        known = {r.split("\t", 1)[0] for r in rows}
        # owner 9 Dec P2: while #14 waits, its review(<lane>) commits get rows (lane id -> that lane's review tests + docs/review/)
        rows += [f"{lane}\t{areas}" for lane, areas in SETTINGS.get("extra_area_rows", {}).items() if lane not in known]
        os.makedirs(STATE, exist_ok=True); tmp = P("state", "commit-scope-areas.tsv.tmp")
        text = "\n".join(rows) + "\n"
        open(tmp, "w").write(text); os.replace(tmp, P("state", "commit-scope-areas.tsv"))
        # CI runs as user bark-ci (9 Dec 2026), which can read but not write this copy. The runner
        # services set BARK_COMMIT_SCOPE_AREAS_FILE to it. A copy that differs from what the runner
        # last wrote means someone else edited it: log it loudly, then restore it.
        pub = PUBLISHED_AREAS_FILE
        if pub and not DRY and os.path.isdir(os.path.dirname(pub)):
            global _areas_last
            try: cur = open(pub).read()
            except OSError: cur = None
            # bqueue add/release (other processes) rewrite it legitimately; only a copy that matches neither the
            # runner's last write nor the current queue is someone else's edit (false alarms 9 Dec 02:20-02:44)
            if cur is not None and _areas_last is not None and cur != _areas_last and cur != text:
                log(f"WARNING: {pub} was changed outside the runner; restoring it (agent or CI tampering?)")
                try: open(P("state", "areas-tamper.log"), "a").write(f"{now_s()} {pub} differed from the last written copy\n")
                except OSError: pass
            if cur != text:
                ptmp = pub + ".tmp"; open(ptmp, "w").write(text); os.chmod(ptmp, 0o644); os.replace(ptmp, pub)
            _areas_last = text
    except Exception as e: log(f"areas file not written: {e}")
def sync_md():
    write_areas_file()
    with LOCK:
        items = parse_tsv(QUEUE_TSV); held = parse_tsv(HELD_TSV)
        lines = [MD_BEGIN, "", f"_Generated by `bqueue` at {now_s()}. Do not edit inside this block; add manual claims in the Claims table above._", "",
                 "| ID | Status | Claimed by | Areas | PR | Task |", "|---|---|---|---|---|---|"]
        for it in items + held:
            id = it["id"]; st = status(id) or ("held" if it in held else "queued")
            w = sget(id, "waiting"); st_disp = st + (f" ({w})" if st == "queued" and w else "")
            who = sget(id, "claimed") or "-"
            who = f"claimed by {who}" if who != "-" else "-"
            if st in TERMINAL and who != "-": who = who.replace("claimed by", "done, claimed by", 1)
            lines.append(f"| {id} | {st_disp} | {who} | {it['areas']} | {sget(id,'pr') or '-'} | {it['title'][:110]} |")
        lines += ["", MD_END]
        block = "\n".join(lines)
        try: txt = open(QUEUE_MD).read()
        except Exception: txt = "# Pipeline queue\n"
        if MD_BEGIN in txt and MD_END in txt:
            txt = re.sub(re.escape(MD_BEGIN) + r".*?" + re.escape(MD_END), lambda m: block, txt, flags=re.S)
        else:
            txt = txt.rstrip("\n") + "\n\n## Bark queue (bark-recon / BLOOM backend, run by `bqueue`)\n\n" + block + "\n"
        tmp = QUEUE_MD + ".tmp"
        with open(tmp, "w") as f: f.write(txt)
        os.replace(tmp, QUEUE_MD)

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
    m = re.match(r"^(claude|opencode):(.+)$", spec)
    if m:
        r = {"runner": m.group(1), "model": m.group(2), "review": "opus"}
        if m.group(1) == "claude": r["effort"] = "xhigh"
        return dict(r, key=spec)
    return None
OC_MAX_VARIANT = {"kimi-k3.1-pro": "max", "qwen4-max": "xhigh", "minimax-m4": "max", "gemini-4-argon": "high"}   # highest variant each model offers (opencode api GET /api/model, 9 Dec 2026)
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

# ---------- rate limits ----------
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
def parse_reset(text):
    """Reset time from a limit message: 'resets 9:10pm (Europe/Stockholm)', 'resets Wed 7am (...)' or 'resets Dec 10, 7am (...)'."""
    m = re.search(r"limit reached\|(\d{10})\b", text)   # old form: "Claude AI usage limit reached|<epoch>"
    if m: return float(m.group(1))
    m = re.search(r"resets? in\s+(?:(\d+)\s*d(?:ays?)?,?\s*)?(?:(\d+)\s*h(?:ours?|rs?)?,?\s*)?(?:(\d+)\s*m(?:in(?:ute)?s?)?)?", text, re.I)
    if m and any(m.groups()):   # relative form: "resets in 1h 15m" (OpenCode Go)
        return time.time() + int(m.group(1) or 0) * 86400 + int(m.group(2) or 0) * 3600 + int(m.group(3) or 0) * 60
    m = re.search(r"resets? (?:at )?(?:(tomorrow) (?:at )?)?([01]?\d|2[0-3]):([0-5]\d)(?!\s*[ap]m)(?:\s*\(([^)]+)\))?", text, re.I)
    if m:   # 24-hour form: "resets at 07:00", "resets tomorrow at 07:00" (rev-bq-02 bq2-003)
        tmr, hh, mm, tz = m.groups()
        try: z = ZoneInfo(tz) if tz else datetime.datetime.now().astimezone().tzinfo
        except Exception: z = datetime.datetime.now().astimezone().tzinfo
        n = datetime.datetime.now(z); t = n.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        if tmr: t += datetime.timedelta(days=1)
        while t <= n: t += datetime.timedelta(days=1)
        return t.timestamp()
    tomorrow = bool(re.search(r"resets? tomorrow", text, re.I))
    text = re.sub(r"(resets?) tomorrow (?:at )?", r"\1 ", text, flags=re.I)
    m = re.search(r"resets? (?:at )?(?:(\w{3})\w* (?:(\d{1,2}),? (?:at )?)?)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)(?:\s*\(([^)]+)\))?", text, re.I)
    if not m: return None
    word, day, hh, mm, ap, tz = m.groups()
    try: z = ZoneInfo(tz)
    except Exception: z = datetime.datetime.now().astimezone().tzinfo
    h = int(hh) % 12 + (12 if ap.lower() == "pm" else 0)
    n = datetime.datetime.now(z)
    t = n.replace(hour=h, minute=int(mm or 0), second=0, microsecond=0)
    w = (word or "").lower()[:3]
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    try:
        if w in MONTHS and day:
            t = t.replace(month=MONTHS.index(w) + 1, day=int(day))
            if t <= n: t = t.replace(year=t.year + 1)
            return t.timestamp()
        if w in days:
            t += datetime.timedelta(days=(days.index(w) - t.weekday()) % 7)
            while t <= n: t += datetime.timedelta(days=7)
            return t.timestamp()
    except Exception: return None
    if word: return None  # an unknown word before the time: let the caller fall back to 30 minutes
    if tomorrow: t += datetime.timedelta(days=1)
    while t <= n: t += datetime.timedelta(days=1)
    return t.timestamp()
def pause_file(provider):
    return P("state", "pause-until") if provider == "claude" else P("state", f"pause-{provider}")
def pause_until(provider="claude"):
    if provider == "haiku": provider = "claude"   # Haiku shares the Claude account limits
    try: return float(open(pause_file(provider)).read().strip())
    except Exception: return 0.0
def set_pause(epoch, provider="claude"):
    with LOCK:
        os.makedirs(STATE, exist_ok=True)
        if epoch > pause_until(provider): open(pause_file(provider), "w").write(f"{epoch}\n")
def wait_pause(id=None, provider="claude", what=None):
    """Sleep while the provider's pool is paused. queue-03 (research-12 F2/F4): a running item that waits here shows why in
    state/<id>/waiting (STATUS.md and `bqueue status` show it for every non-terminal status), including the case where the
    reviewer's pool is paused while the item's implementer runs in the other pool; the reason is cleared when the wait ends."""
    shown = False; extra = None
    while time.time() < pause_until(provider):
        if id:
            if extra is None:
                ip = impl_pool_of(id)
                extra = (f" (the item's implementer is in the {ip} pool; only this {provider} step waits and resumes by itself at the reset)"
                         if ip and ip != pool_of_provider(provider) else "")
            msg = (f"{what}: " if what else "") + f"{provider} usage limit until " + \
                  datetime.datetime.fromtimestamp(pause_until(provider)).astimezone().strftime("%H:%M %Z") + extra
            if sget(id, "waiting") != msg: sset(id, "waiting", msg)
            shown = True
        time.sleep(min(30, max(1, pause_until(provider) - time.time())))
    if id and shown: sset(id, "waiting", "")
def pool_of_provider(provider): return "claude" if provider in ("claude", "fable", "haiku") else provider
def impl_pool_of(id):
    """The pool of the item's own model (the implementer), or None when the item is not in the queue file."""
    try: it = next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
    except Exception: return None
    return pool_of_provider(item_provider(it)) if it else None
def provider_of(runner): return "opencode" if runner and runner.get("runner") == "opencode" else "claude"
def p4_rereview(id):
    """A settings.fable_only row (rev-fable-*): the P4 extra review of a money PR. fable_rereview_done counts it whatever model ran it."""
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
    """A fable_only item has to wait for Fable: Fable is out and no Opus stand-in is allowed."""
    return fable_only(id) and time.time() < pause_until("fable") and not fable_standin()
def item_provider(it):
    """The lane pool an item runs in. Haiku items have their own pool (owner 9 Dec 2026), so they never take an Opus/Fable lane."""
    r = resolve_model(it["model"]) or {}
    return r.get("pool") or provider_of(r)
LIMIT_RE = re.compile(r"hit your [^\n]{0,40}limit|usage[_ ]limit|weekly limit|rate[ _-]?limit|quota|too many requests|\b429\b|limit (?:reached|exceeded)|insufficient (?:balance|credits?)|credits? (?:exhausted|depleted)", re.I)
STRICT_LIMIT_RE = re.compile(r"hit your [^\n]{0,40}limit|reached your [^\n]{0,30}limit|out of [^\n]{0,20}usage|usage limit reached|limit reached\s*[|\u00b7\u2219]|limit[^\n]{0,40}\bresets (?:in|at|tomorrow|\d|[A-Z][a-z]{2})|provider\.go-limit|UsageLimitError|rate_limit_error|usage_limit_reached", re.I)
def is_limit_error(d, text, err_text="", rc=0):
    """A usage limit counts only when the run failed. A successful answer that merely mentions limits (for example a review of
    rate-limit code) is not one (glitch 2026-12-08 22:54: such a review paused the Claude pool for 30 minutes; rev-bq-01 bq1-007)."""
    if not (d.get("is_error") or rc != 0):
        # ...but a "successful" run whose whole answer is a short limit message is one: otherwise the item would end as
        # no-changes and never be retried (audit 2026-12-08)
        t = str(text or "").strip()
        return len(t) < 400 and bool(STRICT_LIMIT_RE.search(t))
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

# ---------- agent invocation ----------
CLAUDE = os.path.expanduser("~/.local/bin/claude")
OPENCODE = os.path.expanduser("~/.opencode/bin/opencode")
TMUX = ["tmux", "-L", "bqueue"]   # own tmux server, so systemd-run --scope really holds it (rev-bq-03 bq3-007)
DENY_COMMON = ["Bash(gh pr merge:*)", "Bash(gh pr create:*)", "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh pr ready:*)", "Bash(gh pr close:*)",
               "Bash(gh pr review:*)", "Bash(gh pr reopen:*)", "Bash(gh api -X:*)", "Bash(gh api --method:*)", "Bash(gh repo:*)", "Bash(gh release:*)", "Bash(gh workflow run:*)", "Bash(gh run rerun:*)", "Bash(gh secret:*)",
               "Bash(git push:*)", "Bash(git reset --hard:*)", "WebFetch", "WebSearch"]
# ---------- agent guardrails (queue-08, owner Q2 8 Dec 2026; research-12 F11) ----------
# Denied for every role, on top of DENY_COMMON: gh api, gh auth, dumps of the environment, and reads of the credential folders
# and of *.env files, through the file tools (Read covers Read, Grep and Glob) and through the usual shell readers.
# These rules stop an agent that reaches for a secret by habit; they are not a sandbox (the bark-agent sandbox, B1, is).
CONTEXT_PACK = "/home/bark/bark-context"
SECRET_DIRS = (".config/bark", ".config/" + AGENT_USER, ".ssh", ".config/gh")   # bark's env files, the agent's own token files (B1), ssh keys, gh's token store
SECRET_HOMES = ("~", "//home/bark", "//home/" + AGENT_USER)
ENV_FILE_READERS = ("cat", "head", "tail", "less", "more", "nl", "tac", "strings", "xxd", "od", "hexdump", "base64", "source", ".", "cp")
DENY_SECRETS = (["Bash(gh api:*)", "Bash(gh auth:*)", "Bash(env)", "Bash(env:*)", "Bash(printenv)", "Bash(printenv:*)",
                 "Bash(export -p:*)", "Bash(declare -x:*)", "Bash(declare -p:*)", "Bash(set)", "Bash(*/proc/*/environ*)"]
                + [f"Read({h}/{d}/**)" for d in SECRET_DIRS for h in SECRET_HOMES] + ["Read(**/*.env)", "Read(//**/*.env)"]
                + ["Bash(*.config/bark*)", "Bash(*.config/gh*)", "Bash(*/.ssh*)", "Bash(* .ssh*)"]
                + [f"Bash({c} *.env)" for c in ENV_FILE_READERS] + [f"Bash({c} *.env *)" for c in ENV_FILE_READERS])
# The same commands in the forms that get past a rule on the first word (research-12 F11 named `/usr/bin/gh` and `command -p`;
# review round 1): with a path in front, behind `command`, `exec` or `eval`, or handed to a shell (`bash -c`, `/bin/sh -lc`:
# any word ending in `sh` before it). `env` only as the command itself (the word is in too many honest commands to match it
# anywhere): path-qualified at the start, behind `command` or `exec`, or first in a shell's -c text. Text patterns, not a
# sandbox: a script, another wrapper or an interpreter still gets past. opencode-permissions.json holds the same forms.
WRAPPED_CMDS = [r[5:-3] for r in DENY_COMMON if r.startswith("Bash(")] + ["gh api", "gh auth"]
def wrapped_forms(c): return [f"*/{c}*", f"command *{c}*", f"exec *{c}*", f"eval *{c}*", f"*sh *{c}*"]
ENV_WRAPPERS, ENV_SHELL_FLAGS = ("command", "command -p", "exec"), ("-c", "-lc")
DENY_WRAPPED = ([f"Bash({f})" for c in WRAPPED_CMDS for f in wrapped_forms(c)]
                + ["Bash(/*/env)", "Bash(/*/env *)"]
                + [f"Bash({w} {t}{tail})" for w in ENV_WRAPPERS for t in ("env", "/*/env") for tail in ("", " *")]
                + [f"Bash(*sh {fl} {q}{t}*)" for fl in ENV_SHELL_FLAGS for q in ("", "'", '"') for t in ("env", "/*/env")]
                + ["Bash(*printenv*)", "Bash(export)"])
def rule_path(p):
    """An absolute path in the form Claude permission rules use (`//abs`). Only plain path characters are accepted, so a path
    can never widen a rule or end it early; anything else stops the agent call (fail closed)."""
    p = os.path.abspath(str(p))
    if not re.fullmatch(r"/[A-Za-z0-9._/+@=-]*", p): raise RuntimeError("path not usable in a permission rule: " + p[:80])
    return "/" + p
def path_inside(p, root):
    p, root = os.path.abspath(str(p)), os.path.abspath(str(root))
    return p == root or p.startswith(root.rstrip("/") + "/")
def claude_perms(role, id, wt, report=None):
    """(allowedTools, disallowedTools, --add-dir folders) for one Claude agent call (queue-08, requirements 1 and 2).
    - Added folders: code roles get the context pack only; research gets only the folder of its report. Never the queue home.
    - Claude Code has no read-only --add-dir, and acceptEdits accepts edits in every added folder, so `Edit(<pack>/**)` is
      denied for every role (an Edit rule covers Edit, Write and NotebookEdit). Code roles are also denied edits in the queue home.
    - Edit and Write are no longer allowed by name. A bare allow lets the Write tool create files anywhere the user may write
      (checked 10 Dec 2026: a file outside the worktree and every added folder was written). Edits are allowed by scoped
      rules instead: the item's temp folder, the worktree for implement and fix, the report folder for research (acceptEdits
      accepts edits in the worktree and the added folders as well). Every other path needs a prompt, which a `-p` run refuses.
    - settings claude_guardrails = false gives the flags from before queue-08 (rollback switch, HOWTO)."""
    if not SETTINGS.get("claude_guardrails", True):
        return (["Read", "Grep", "Glob", "Bash"] + ([] if role == "review" else ["Edit", "Write"]),
                list(DENY_COMMON) + (["Edit", "Write"] if role == "review" else []), [HOME, CONTEXT_PACK])
    allow = ["Read", "Grep", "Glob", "Bash"]
    deny = list(DENY_COMMON) + list(DENY_SECRETS) + list(DENY_WRAPPED) + [f"Edit({rule_path(CONTEXT_PACK)}/**)"]
    if role == "review": deny += ["Edit", "Write", "NotebookEdit"]
    else: allow.append(f"Edit({rule_path('/tmp' if in_agent_root(wt) else item_tmpdir(id))}/**)")   # sandboxed agents have a private /tmp
    if role == "research":
        rdir = os.path.dirname(report) if report else report_dir()
        return allow + [f"Edit({rule_path(rdir)}/**)"], deny, [rdir]
    if role != "review":
        try: allow.append(f"Edit({rule_path(wt)}/**)")
        except RuntimeError: pass   # a worktree path no rule can name gets no allow rule (the safe side); acceptEdits still covers it
    if not path_inside(wt, HOME): deny.append(f"Edit({rule_path(HOME)}/**)")   # a dry-run worktree lives inside the scratch home
    return allow, deny, [CONTEXT_PACK]
def agent_cmd(id, role, runner, eff, wt, p, sid, resuming, report=None):
    """(argv, extra environment) of one agent call. Real runs start it; dry runs record it in state/<id>/dry-cmd-<tag>.json."""
    if runner["runner"] == "claude":
        allow, deny, dirs = claude_perms(role, id, wt, report)
        cmd = [CLAUDE, "-p", RESUME_PROMPT if resuming else p, "--model", eff["model"], "--effort", eff.get("effort", "high"),
               "--permission-mode", "acceptEdits", "--allowedTools"] + allow + ["--disallowedTools"] + deny
        for d in dirs: cmd += ["--add-dir", d]
        return cmd + ["--output-format", "json"] + (["--resume", sid] if resuming else ["--session-id", sid]), None
    # opencode volume runner. The rules are in the configuration install_opencode_config writes; the PATH shim (guard/) stays as
    # a second layer. OpenCode's shared background service does not get the caller's environment, so the shim only reaches the
    # tools of a private server: --standalone (settings opencode_standalone = false turns it off).
    cmd = [OPENCODE, "run"] + (["--standalone"] if SETTINGS.get("opencode_standalone", True) else []) + \
          ["--model", oc_model_arg(runner), "--auto", "--format", "json", "--archived", "--title", f"{id}", p]
    return cmd, {"PATH": P("guard") + ":" + os.environ["PATH"], "BQ_GUARD": "1"}
def gh_guard_missing():
    """guard/gh is a symlink to the root-owned installed v2 allowlist (/usr/local/libexec/bark-guard/gh). If the target is missing,
    PATH lookup skips the dangling link and runs the real gh, so OpenCode's second layer would be gone without a word: "" when it
    resolves to an executable file, else the reason (no OpenCode start then; live-reconcile review round 0)."""
    g = P("guard", "gh")
    if os.path.isfile(g) and os.access(g, os.X_OK): return ""
    return f"{g} does not resolve to an executable file (T3 installs /usr/local/libexec/bark-guard/gh from guard/gh.v2)"
OPENCODE_RULES, OPENCODE_CONFIG = "opencode-permissions.json", "opencode.jsonc"
OPENCODE_MARK = "// Bark queue guardrails (queue-08)"
def opencode_config_text():
    """The OpenCode configuration the runner installs: opencode-permissions.json without its notes, with {BQ_HOME} and
    {BQ_CONTEXT} filled in. Raises when the file is missing, not JSON, or not two non-empty rule lists."""
    raw = open(P(OPENCODE_RULES), encoding="utf-8").read()
    for k, v in (("{BQ_HOME}", HOME), ("{BQ_CONTEXT}", CONTEXT_PACK)): raw = raw.replace(k, rule_path(v)[1:])
    cfg = {k: v for k, v in json.loads(raw).items() if not k.startswith("//")}
    for sec in ("permissions", "policies"):
        rows = cfg.get(sec)
        if not (isinstance(rows, list) and rows and all(isinstance(r, dict) and set(r) == {"action", "resource", "effect"}
                                                         and all(isinstance(x, str) and x for x in r.values()) for r in rows)):
            raise RuntimeError(f"{OPENCODE_RULES}: '{sec}' must be a non-empty list of action/resource/effect rules")
    return (f"{OPENCODE_MARK}: written by bqueue from {OPENCODE_RULES} before every OpenCode run. Edit that file, not this one.\n"
            + json.dumps(cfg, indent=2) + "\n")
def opencode_config_roots():
    """The folders that may hold the runner's OpenCode configuration: the runner's own worktree folders, so the denies never
    land on a folder with someone's working checkouts. settings opencode_config_dirs adds more (an adopted worktree elsewhere)."""
    return [os.path.abspath(d) for d in ["/home/bark/code/wt", P("dry-wt")] + list(SETTINGS.get("opencode_config_dirs") or [])]
def install_opencode_config(wt):
    """Requirement 3. OpenCode reads opencode.json(c) from the session folder up to the filesystem root, and a policy in an
    outer folder cannot be lifted by a file further in (docs read 10 Dec 2026). So the rules are written one level above the
    item worktree: outside every repository, where no commit, PR or `git clean` reaches them.
    Returns "" when the file is in place, else the reason; the caller then does not start OpenCode (fail closed)."""
    if not SETTINGS.get("opencode_permissions", True): return ""   # rollback switch: the PATH shim alone, as before queue-08
    d = os.path.dirname(os.path.abspath(str(wt)).rstrip("/"))
    if d not in opencode_config_roots(): return f"{d} is not a runner worktree folder (settings opencode_config_dirs)"
    try:
        text = opencode_config_text()
        for other in ("opencode.json", os.path.join(".opencode", "opencode.json"), os.path.join(".opencode", "opencode.jsonc")):
            if os.path.lexists(os.path.join(d, other)): return f"{os.path.join(d, other)} exists and is not the runner's; merge it by hand"
        dest = os.path.join(d, OPENCODE_CONFIG)
        if os.path.lexists(dest):
            if os.path.islink(dest) or not os.path.isfile(dest): return f"{dest} is not a regular file"
            cur = open(dest, encoding="utf-8", errors="replace").read()
            if cur == text: return ""
            if not cur.startswith(OPENCODE_MARK): return f"{dest} was not written by the runner; merge it by hand"
        tmp = f"{dest}.tmp-{os.getpid()}-{threading.get_ident()}"
        with open(tmp, "w", encoding="utf-8") as f: f.write(text)
        os.chmod(tmp, 0o644); os.replace(tmp, dest)
        return ""
    except Exception as e: return f"{type(e).__name__}: {str(e)[:160]}"
def kill_group(pid):
    """Stop an agent and everything it started (test runs, builds): TERM, then KILL after 10 seconds."""
    try: os.killpg(pid, signal.SIGTERM)
    except Exception: return
    for _ in range(20):
        time.sleep(0.5)
        try: os.killpg(pid, 0)
        except Exception: return
    try: os.killpg(pid, signal.SIGKILL)
    except Exception: pass
def kill_leftover_agents():
    """On runner start: an agent the previous runner left behind (runner killed, crash) must not keep working next to the
    agent that resumes its item. Each agent runs in its own process group and records its pid in state/<id>/agent.pid."""
    if not DRY:
        r = subprocess.run(["systemctl", "list-units", "--plain", "--no-legend", "--all", "bqa-*", "bqv-*", "bqs-*"], capture_output=True, text=True, cwd="/")
        for line in r.stdout.splitlines():
            unit = line.split()[0] if line.split() else ""
            if unit.endswith(".service"):
                log(f"stopping the sandboxed agent left by the previous runner ({unit}); its item resumes"); stop_unit(unit)
    for f in glob.glob(P("state", "*", "agent.pid")):
        try:
            pid = int(open(f).read().strip())
            cmdline = open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
            if ("claude" in cmdline or "opencode" in cmdline) and os.getpgid(pid) == pid:
                log(f"{os.path.basename(os.path.dirname(f))}: stopping the agent left by the previous runner (pid {pid}); its session is resumed")
                kill_group(pid)
        except Exception: pass
        try: os.remove(f)
        except Exception: pass
def item_tmpdir(id): return f"/tmp/bq-{id}"
ETHERSCAN_ENV = os.path.expanduser("~/.config/bark/etherscan.env")
ETHERSCAN_NOTE = ("\n\nEtherscan (owner pick B3, 9 Dec): `ETHERSCAN_API_KEY` is set in your environment. Use it only read-only with the Etherscan "
                  "API v2 (`https://api.etherscan.io/v2/api?chainid=<id>&...&apikey=$ETHERSCAN_API_KEY`). On the free plan BNB Chain (56) and Base "
                  "(8453) answer only the contract source-code/ABI calls; other calls there return 'Free API access is not supported for this chain': "
                  "use free RPC or explorer sources instead, never a paid plan. Stay under 3 calls per second. Never print, log, commit or "
                  "quote the key or a URL that contains it (write `apikey=<redacted>` in reports).")
def etherscan_item(id):
    return bool(id) and os.path.exists(ETHERSCAN_ENV) and any(fnmatch.fnmatch(id, g) for g in SETTINGS.get("etherscan_items", []))
def agent_cpus(id):
    """CPU list for one agent lane (settings agent_cpus = how many CPUs, 0 = no limit). node --test and other tools size their
    worker pools from the affinity, so one lane's test burst no longer starts a process per CPU (audit 9 Dec: 15 per lane)."""
    k = int(SETTINGS.get("agent_cpus", 0) or 0); n = os.cpu_count() or 1
    if not id or k <= 0 or k >= n: return None
    start = zlib.crc32(id.encode()) % n   # any of the n CPUs: lanes spread over the whole machine (was 4 windows)
    return ",".join(str((start + i) % n) for i in range(k))
_swept = [0.0]
def sweep_tmp(items, now=None):
    """Owner pick D6 (9 Dec): /tmp is RAM-backed. Once an hour, remove an item's leftover temp folders (its /tmp/bq-<id> and the
    agent's Claude scratch /tmp/claude-<uid>/-home-bark-code-wt-bq-<id>) once the item finished and nothing in them changed for
    24 h. Running or unfinished items are never touched. Returns the removed paths."""
    now = now or time.time()
    if now - _swept[0] < 3600: return []
    _swept[0] = now
    known = {it["id"] for it in items}; gone = []
    cands = [(d, os.path.basename(d.rstrip("/"))[3:]) for d in glob.glob("/tmp/bq-*/")]
    cands += [(d, d.rstrip("/").split("-home-bark-code-wt-bq-", 1)[1]) for d in glob.glob(f"/tmp/claude-{os.getuid()}/-home-bark-code-wt-bq-*/")]
    for d, id in cands:
        if id not in known or status(id) not in TERMINAL: continue
        try:
            newest = max([os.path.getmtime(os.path.join(r, f)) for r, _, fs in os.walk(d) for f in fs] + [os.path.getmtime(d)])
        except Exception: continue
        if now - newest < 86400: continue
        shutil.rmtree(d, ignore_errors=True); gone.append(d)
    if gone: log(f"tmp sweep: removed {len(gone)} leftover temp folder(s) of finished items: {', '.join(os.path.basename(g.rstrip('/')) for g in gone)[:300]}")
    return gone
def feed_stdin(p, text):
    """Write `text` to the child's stdin and close it (a short line fits the pipe buffer, so this never blocks on the child)."""
    if not text or not p.stdin: return
    try: p.stdin.write(text.encode()); p.stdin.close()
    except Exception: pass
def run_cmd(cmd, wt, json_out, env_extra=None, use_token=False, id=None, stdin_text=None):
    """stdin_text (queue-21): one line written to the agent's stdin, then closed (the effort-grant nonce the claude wrapper reads)."""
    cpus = agent_cpus(id)
    if id and in_agent_root(wt):   # B1: the agent runs as bark-agent in its sandbox; tokens come from its own files
        cmd = sandbox_cmd(id, wt, cmd, "bqa", etherscan=etherscan_item(id))
        if cpus: cmd = cmd[:cmd.index("--")] + ["-p", f"CPUAffinity={cpus.replace(',', ' ')}"] + cmd[cmd.index("--"):]
        pf = P("state", id, "agent.pid")
        with open(json_out, "w") as out, open(json_out[:-5] + ".err", "w") as err:
            p = subprocess.Popen(cmd, cwd="/", stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            feed_stdin(p, stdin_text)
            open(pf, "w").write(f"{p.pid}\n")
            try: return p.wait(timeout=SETTINGS["agent_timeout_min"] * 60)
            except subprocess.TimeoutExpired:
                stop_unit(f"bqa-{id}")
                try: p.wait(timeout=60)
                except Exception: pass
                return 124
            finally:
                try: os.remove(pf)
                except Exception: pass
    env = dict(os.environ); env.update(env_extra or {})
    if id and P("guard") not in env.get("PATH", "").split(":"):   # read-only gh for every agent (9 Dec); OpenCode has guard/ (gh + git) instead
        if os.path.isfile(P("guard", "ro", "gh")): env["PATH"] = P("guard", "ro") + ":" + env.get("PATH", "")
        else: log(f"{id}: warning: {P('guard', 'ro', 'gh')} does not resolve (the installed v2 gh guard is missing); this agent has no PATH gh guard")
    if etherscan_item(id):
        try:
            for line in open(ETHERSCAN_ENV, encoding="utf-8"):
                if line.startswith("ETHERSCAN_API_KEY="): env["ETHERSCAN_API_KEY"] = line.split("=", 1)[1].strip()
        except Exception: pass
    if id:   # audit 2026-12-09: tests left ~40k temp folders a day in RAM-backed /tmp; each item gets its own, removed when it ends
        tdir = item_tmpdir(id); os.makedirs(tdir, exist_ok=True); env["TMPDIR"] = tdir
    if use_token:
        cmd = ["bash", "-c", 'set -a; [ -f "$HOME/.config/bark/claude.env" ] && . "$HOME/.config/bark/claude.env"; set +a; exec "$@"', "_"] + cmd
    if cpus: cmd = ["taskset", "-c", cpus] + cmd
    nv = int(SETTINGS.get("agent_nice", 0) or 0)
    if id and nv > 0 and shutil.which("nice"): cmd = ["nice", "-n", str(nv)] + (["ionice", "-c2", "-n", "6"] if shutil.which("ionice") else []) + cmd   # agents yield to CI and interactive work
    pf = P("state", id, "agent.pid") if id else None
    with open(json_out, "w") as out, open(json_out[:-5] + ".err", "w") as err:
        p = subprocess.Popen(cmd, cwd=wt, env=env, stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
        feed_stdin(p, stdin_text)
        if pf: open(pf, "w").write(f"{p.pid}\n")
        try: return p.wait(timeout=SETTINGS["agent_timeout_min"] * 60)
        except subprocess.TimeoutExpired:
            kill_group(p.pid); return 124
        finally:
            if pf:
                try: os.remove(pf)
                except Exception: pass
def read_result(json_out):
    try: raw = open(json_out, encoding="utf-8", errors="replace").read()
    except Exception: return {}
    try: d = json.loads(raw)
    except Exception:
        d = {}
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try: d = json.loads(line)
                except Exception: pass
        if not d: return {"result": raw[-4000:]}
    return d if isinstance(d, dict) else {"result": raw[-4000:]}
def read_opencode(json_out):
    """opencode --format json emits one JSON event per line; fold it into {result,is_error,usage}."""
    text, err, tok, retry = [], None, {}, None
    try: lines = open(json_out, encoding="utf-8", errors="replace").read().splitlines()
    except Exception: lines = []
    for l in lines:
        try: e = json.loads(l)
        except Exception: continue
        t = e.get("type"); part = e.get("part") or {}
        if t == "text": text.append(part.get("text", ""))
        elif t == "error":
            eo = e.get("error") or e
            err = json.dumps(eo)[:400]
            if isinstance(eo, dict) and eo.get("retryAfterMs"): retry = float(eo["retryAfterMs"]) / 1000.0
            m = re.search(r"resets in [^.)\\\"]{1,40}", json.dumps(eo))
            if m: err = err + " " + m.group(0)
        elif t == "step_finish":
            k = part.get("tokens") or {}
            tok["input_tokens"] = tok.get("input_tokens", 0) + k.get("input", 0); tok["output_tokens"] = tok.get("output_tokens", 0) + k.get("output", 0)
    d = {"result": "".join(text) or (err or ""), "usage": tok}
    if err: d["is_error"] = True
    if retry: d["__retry_after_s"] = retry   # audit 2026-12-08: the pool slept 30 minutes at a time although the error named the reset
    return d
# queue-03 (research-12 F7/F8): costs/all.tsv names the model and effort that really ran (the Fable->Opus fallback, the M11 pacing
# switch, an effort boost and the claude wrapper's xhigh->high clamp included) and the pool, and gets no row for a usage-limit
# error. effort and pool were added after cost_usd, so rows written before them still line up; the header is upgraded in place.
COST_COLS = ["time", "item", "phase", "model", "input", "output", "cache_read", "cost_usd", "effort", "pool"]
def effective_effort(eff):
    """The effort an agent call really runs at. OpenCode: the reasoning variant passed with the model (owner 9 Dec 21:04), or "-".
    Claude: the claude wrapper (hooks/claude-wrapper.sh) runs xhigh/max as high, and as xhigh only for a run the runner granted
    xhigh (queue-21: eff["effort_grant"], set by _run_agent from run_effort; a T3 xhigh boost grants every non-Haiku run)."""
    if not eff: return "-"
    if eff.get("runner") == "opencode":
        m = oc_model_arg(eff)
        return m.split("#", 1)[1] if "#" in m else "-"
    e = str(eff.get("effort") or "high")
    if e in ("xhigh", "max"):
        e = "xhigh" if eff.get("effort_grant") == "xhigh" or (boost_effort(eff.get("model")) in ("xhigh", "max") and "effort_grant" not in eff) else "high"
    return e
def eff_pool(eff): return (eff or {}).get("pool") or provider_of(eff)   # claude / opencode / haiku (Haiku's own lane pool)
def log_cost(id, phase, who, d, effort="", pool=""):
    u = d.get("usage") or {}
    os.makedirs(P("costs"), exist_ok=True)
    f = P("costs", "all.tsv"); head = "\t".join(COST_COLS) + "\n"
    with LOCK:
        if os.path.exists(f):
            with open(f) as fh: first = fh.readline()
            if first.startswith("time\t") and first != head:   # a ledger from before queue-03: upgrade the header line only
                rest = open(f).read()[len(first):]
                with open(f + ".tmp", "w") as fh: fh.write(head + rest)
                os.replace(f + ".tmp", f)
        new = not os.path.exists(f)
        with open(f, "a") as fh:
            if new: fh.write(head)
            fh.write("\t".join(str(x) for x in [now_s(), id, phase, who, u.get("input_tokens", ""), u.get("output_tokens", ""),
                     u.get("cache_read_input_tokens", ""), d.get("total_cost_usd", ""), effort, pool]) + "\n")
def dry_agent(id, role, json_out, attempt):
    time.sleep(float(os.environ.get("BQ_STUB_SECONDS", "2")))
    d = {"is_error": False, "total_cost_usd": 0, "usage": {}}
    # queue-08 tests: an id with the words `leak` and the role (leak-review-x) makes that role's stub output carry the text in
    # BQ_DRY_LEAK (a fake key shape the test builds at run time; no key-shaped text is kept in the repository)
    leak = os.environ.get("BQ_DRY_LEAK", "") if {"leak", role} <= set(id.split("-")) else ""
    if "rl" in id.split("-") and role == "implement" and attempt == 0:
        d.update(is_error=True, api_error="usage_limit_reached", result="You've hit your 5-hour limit · resets 9:10pm (Europe/Stockholm)",
                 __fake_reset_epoch=time.time() + float(os.environ.get("BQ_FAKE_RESET_SECONDS", "6")))
    elif role == "research":
        open(report_path(id), "w").write("# dry-run research report for " + id + "\n" + "x" * 300 + ("\n" + leak if leak else ""))
        d["result"] = f"REPORT {id}"
    elif role == "review":
        n = int(sget(id, "dry-reviews", "0")); sset(id, "dry-reviews", n + 1)
        blk = 1 if ("fix" in id.split("-") and n == 0) else 0
        d["result"] = f"# review (dry run)\n{leak + chr(10) if leak else ''}REVIEW {id} blocking={blk} residual-high=0 note=dry"
    else:
        d["result"] = (leak + "\n" if leak else "") + f"DONE {id}"
    json.dump(d, open(json_out, "w"))
    return 0
def phase_label(tag):
    """implement / fix round N / review round N, reviewer M (a `b` suffix is the retry for a missing verdict line)."""
    m = re.fullmatch(r"review(\d+)(?:-r(\d+))?(b?)", tag or "")
    if m: return f"review round {m.group(1)}, reviewer {m.group(2) or 1}" + (" (verdict retry)" if m.group(3) else "")
    m = re.fullmatch(r"fix(\d+)", tag or "")
    return f"fix round {m.group(1)}" if m else str(tag)
def phase_text(tag, eff):
    return f"{phase_label(tag)} on {eff.get('model')} ({effective_effort(eff)}, {eff_pool(eff)} pool)" + \
           ({"fable": ", Fable-limit fallback", "fable-pace": ", Fable paced (M11)"}.get(eff.get("fallback"), ""))
LAST_EFF = {}  # item id -> the runner entry its last agent call actually used (differs from the item's model during the Fable fallback)
RESUME_PROMPT = ("You were interrupted before you finished (a usage limit or a runner restart). Your instructions have not changed. "
                 "Run `git status` and `git diff` to see what is already in the worktree, then continue the task from where you stopped "
                 "and finish it. End with the same final line the original instructions ask for.")
def sdel(id, key):
    try: os.remove(os.path.join(P("state", id), key))
    except Exception: pass
def run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    """Returns (ok, result_text). Handles usage-limit pauses by waiting and retrying (not counted as a fix round).
    Claude phases keep their session: state/<id>/session-<tag> holds the session id while the phase is unfinished, so a retry
    after a usage limit, or after a runner restart, resumes the same conversation with its memory (audit 2026-12-08). If the
    session cannot be resumed, the phase starts fresh with the resume note; the worktree keeps the work either way.
    queue-08: the command comes from agent_cmd (least privilege per role; `report` is a research item's report file), and the
    transcript is scanned for secret shapes, and redacted in place, before anything is read from it."""
    sdir(id); os.makedirs(LOGS, exist_ok=True)
    try: return _run_agent(id, role, runner, wt, prompt, tag, resume_note, report)
    finally: sdel(id, "phase")   # queue-03: state/<id>/phase names only an agent call that is running or waiting
def _run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    json_out = P("logs", id, f"{tag}.json"); os.makedirs(P("logs", id), exist_ok=True)
    provider = provider_of(runner); skey = f"session-{tag}"; prev_st = None; unknown_n = 0; overload_n = 0
    for attempt in range(SETTINGS["rate_limit_max_retries"]):
        sset(id, "phase", phase_text(tag, runner))
        wait_pause(id, provider, phase_label(tag))
        if prev_st:  # back from a usage-limit pause: show the real phase again, not "rate-limited"
            setstatus(id, prev_st, "resumed after the usage-limit pause"); prev_st = None
        p = prompt if attempt == 0 else prompt + "\n\n" + resume_note
        if etherscan_item(id): p += ETHERSCAN_NOTE
        sid = sget(id, skey) if runner.get("runner") == "claude" else None
        resuming = bool(sid)
        if runner.get("runner") == "claude" and not sid:
            sid = str(uuid.uuid4()); sset(id, skey, sid)
        if resuming: log(f"{id}: resuming the interrupted {tag} session {sid[:8]} (it keeps its memory)")
        eff = runner
        if fable_only(id) and not fable_standin(): wait_pause(id, "fable", phase_label(tag))   # owner 9 Dec P4: no Opus fallback for these (unless the 9 Dec 21:45 stand-in is on)
        if runner.get("runner") == "claude" and "fable" in str(runner.get("model")) and time.time() < pause_until("fable") and (not fable_only(id) or fable_standin()):
            eff = dict(runner, model="opus", effort="high", fallback="fable")  # owner 2026-12-08 11:51: Fable limit -> same task on Opus 5.5 high
            log(f"{id}: Fable limit active; running {tag} on opus (high) instead")
        elif runner.get("runner") == "claude" and "fable" in str(runner.get("model")) and fable_pace_mode() == "priority" and \
             not fable_only(id) and not money_item(id):
            eff = dict(runner, model="opus", effort="high", fallback="fable-pace")   # owner 9 Dec M11: Fable kept for P4 re-reviews and money work
            log(f"{id}: Fable paced (M11 priority mode); running {tag} on opus (high) instead")
        grant = nonce = None
        if runner.get("runner") == "claude":
            # queue-21: the runner decides the effort of this run (high, or xhigh for CRITICAL work and boosts) and grants xhigh to
            # this session only; the claude wrapper honours nothing else. Header and cost rows name the effort that really ran.
            want, ewhy = run_effort(id, eff)
            if want == "xhigh":
                grant, nonce = write_effort_grant(sid, id)
                eff = dict(eff, effort="xhigh", effort_grant="xhigh", effort_why=ewhy) if grant else dict(eff, effort_grant=None)
                if grant and not resuming: log(f"{id}: {tag} runs at xhigh ({ewhy})")
            else:
                eff = dict(eff, effort_grant=None)
        sset(id, "phase", phase_text(tag, eff))
        cmd, env_extra = agent_cmd(id, role, runner, eff, wt, p, sid, resuming, report)
        if runner["runner"] == "claude" and not SETTINGS.get("claude_guardrails", True):
            log(f"{id}: {tag}: settings claude_guardrails is false: this agent runs with the flags from before queue-08 (queue home added, no secret denies)")
        if runner["runner"] == "opencode":
            why = install_opencode_config(wt)
            if why:   # no OpenCode run without its deny rules in place
                log(f"{id}: OpenCode not started for {tag}: its permission configuration is not in place ({why})")
                return False, f"OpenCode permission configuration not in place: {why}"
            why = gh_guard_missing()
            if why:   # no OpenCode run without the PATH gh guard (the second layer)
                log(f"{id}: OpenCode not started for {tag}: the gh guard is missing ({why})")
                return False, f"OpenCode gh guard missing: {why}"
        try:
            if DRY:
                with open(P("state", id, f"dry-cmd-{tag}.json"), "w") as f:
                    json.dump({"cmd": cmd, "env": env_extra, "cwd": wt, "effort_grant": " ".join(open(grant).read().split()[:3]) if grant else None}, f)
                rc = dry_agent(id, role, json_out, attempt)
            elif runner["runner"] == "claude":
                rc = run_cmd(cmd, wt, json_out, use_token=True, id=id, stdin_text=nonce + "\n" if nonce else None)
            else:
                rc = run_cmd(cmd, wt, json_out, env_extra=env_extra, id=id)
        finally: drop_effort_grant(grant)   # the grant lives exactly as long as this agent call
        # queue-08: scan and redact the transcript before the result, the error text or anything made from them is read, logged,
        # stored or posted. A hit is recorded in state/<id>/secret-hit; the item then ends blocked (secret_gate).
        secret_sweep(id, [json_out, json_out[:-5] + ".err"])
        d = read_opencode(json_out) if runner["runner"] == "opencode" and not DRY else read_result(json_out)
        denied = d.get("permission_denials") if isinstance(d, dict) else None
        if isinstance(denied, list) and denied:   # shows T3 that the deny rules fire, and what a legitimate task ran into
            names = sorted({str(x.get("tool_name") or "?") for x in denied if isinstance(x, dict)})
            log(f"{id}: {tag}: {len(denied)} tool call(s) refused by the permission rules ({', '.join(names)[:120]}); details in {relhome(json_out)}")
        LAST_EFF[id] = eff
        text = str(d.get("result", ""))
        try: err_text = open(json_out[:-5] + ".err", encoding="utf-8", errors="replace").read()[-3000:]
        except Exception: err_text = ""
        limited = is_limit_error(d, text, err_text, rc)
        if limited:   # queue-03 (research-12 F8): a usage-limit error is not booked as spend (0 tokens; the CLI still reports a cost)
            log(f"{id}: {tag}: usage-limit error; no cost row (the CLI reported cost_usd={d.get('total_cost_usd', '')!s:.12})")
        else:
            log_cost(id, tag, eff["model"] + ({"fable": " (fable fallback)", "fable-pace": " (fable paced, M11)"}.get(eff.get("fallback"), "")), d,
                     effective_effort(eff), eff_pool(eff))
        if not DRY and is_overload(d, err_text, rc):
            overload_n += 1
            if overload_n > SETTINGS.get("max_overload_retries", 8):
                sdel(id, skey); return False, f"API overloaded {overload_n} times in a row during {tag}; giving up"
            wait_s = min(60 * overload_n, 300)
            log(f"{id}: API overloaded during {tag} (transient, not a usage limit); retrying in {wait_s} s ({overload_n})")
            time.sleep(wait_s); continue   # the session id stays: the retry resumes it
        overload_n = 0
        if role == "review" and eff.get("fallback") == "fable" and not fable_standin() and not sget(id, "needs-fable-review") and money_item(id):
            # money_item fails closed: unknown changed files count as money (rev-bq-07 bq7-002)
            sset(id, "needs-fable-review", now_s())   # rev-bq-03 bq3-005: P4 hold until a Fable re-review is clean
            log(f"{id}: money-path review ran on opus while Fable is out; the PR stays in-progress until a Fable re-review (P4)")
        if limited:
            ep = d.get("__fake_reset_epoch") or (time.time() + d["__retry_after_s"] if d.get("__retry_after_s") else None) or parse_reset(text + " " + err_text)
            known = bool(ep)
            unknown_n = 0 if known else unknown_n + 1
            if unknown_n > SETTINGS.get("max_unknown_limit_retries", 6):
                sdel(id, skey); return False, f"usage-limit message without a reset time {unknown_n} times in a row; giving up: {(text or err_text)[:120]}"
            ep = (ep + 120) if ep and not d.get("__fake_reset_epoch") else (ep or time.time() + 1800)
            until = datetime.datetime.fromtimestamp(ep).astimezone().strftime('%F %H:%M %Z') + ("" if known else " (reset time not given; trying again in 30 minutes)")
            if provider == "claude" and "fable" in str(eff.get("model")):
                set_pause(ep, "fable")
                if fable_only(id) and not fable_standin(): log(f"{id}: Fable limit hit during {tag}; this item waits for Fable until {until}"); continue
                log(f"{id}: Fable limit hit during {tag}; switching Fable work to opus (high) until {until}")
                continue
            set_pause(ep, provider)
            log(f"{id}: {provider} usage limit hit during {tag}; pausing the {provider} pool until {until} ({(text or err_text)[:90]})")
            st0 = status(id)
            if st0 and st0 != "rate-limited": prev_st = st0
            setstatus(id, "rate-limited", f"{provider} usage limit until {until}; resumes automatically from where it stopped")
            continue   # the session id stays in state/<id>/session-<tag>: the next attempt resumes it
        if resuming and (rc != 0 or d.get("is_error")) and re.search(r"No conversation found|session .{0,40}not found|invalid session", err_text + " " + text, re.I):
            # the old session could not be resumed (missing or damaged transcript): start this phase fresh; the worktree keeps the work
            log(f"{id}: could not resume the {tag} session {sid[:8]} ({(err_text or text)[-120:].strip()}); starting the phase fresh from the worktree")
            sdel(id, skey); continue
        sdel(id, skey)   # phase over (finished or really failed)
        if rc != 0 or d.get("is_error"):
            return False, text or f"rc={rc}"
        return True, text if text else ""
    return False, "gave up after repeated usage limits"

# ---------- git helpers ----------
def git(wt, *a, check=False): 
    r = sh(["git", "-C", wt] + list(a))
    if check and r.returncode != 0: raise RuntimeError(f"git {' '.join(a)}: {r.stderr.strip()[:300]}")
    return r
def worktree_of_branch(repo_path, branch):
    r = git(repo_path, "worktree", "list", "--porcelain")
    cur = None
    for line in r.stdout.splitlines():
        if line.startswith("worktree "): cur = line[9:]
        elif line == f"branch refs/heads/{branch}" and cur and os.path.isdir(cur): return cur
    return None
def adopt_migratable(it, wt, branch):
    """An adopted bark-owned worktree can continue as bark-agent only when nothing would be lost: Claude runner, not a programs item
    (unless programs_enabled), setting agent_user.adopted on, the tree clean (no uncommitted or untracked files) and its HEAD equal to
    origin/<branch> on GitHub. Otherwise it keeps running as bark exactly as before."""
    cfg = SETTINGS.get("agent_user", {})
    try:
        if DRY or not cfg.get("enabled") or not cfg.get("adopted"): return False
        if (resolve_model(it["model"]) or {}).get("runner") != "claude": return False
        if cfg.get("exclude_areas_re") and not cfg.get("programs_enabled") and re.search(cfg["exclude_areas_re"], it.get("areas", "")): return False
        if not os.path.isdir(wt): return False
        if sget(it["id"], "wt-started") and in_agent_root(sget(it["id"], "wt-started")): return False
        if git(wt, "status", "--porcelain").stdout.strip(): return False
        head = git(wt, "rev-parse", "HEAD").stdout.strip()
        rem = git(wt, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
        return bool(head) and bool(rem) and rem[0] == head
    except Exception: return False
class StartAborted(RuntimeError):
    """prepare_wt refused to start an item in a reused worktree (queue-09); nothing in that worktree was changed."""
def sync_reused_wt(id, wt, branch, own=False):
    """queue-09 (T3 t232, 11 Dec 2026): a reused worktree starts from origin/<branch>, never from a stale tree. A continuation
    started in another item's worktree still at 31c443d while origin had T3's merge 1632c71, and push() re-committed the stale
    tree on top of origin, undoing the merge in the tree. Fails closed (StartAborted, nothing changed) when:
    - `git fetch origin <branch>` fails (the tree may be stale), or the worktree does not have <branch> checked out;
    - not own (another item's worktree, an adopted one, a worktree made from a local branch): there is any local commit not on
      origin/<branch>, any uncommitted tracked change or any untracked file that is not ignored, or <branch> is not on origin;
    - own (the item's own worktree of an interrupted earlier run, whose unpushed commits and edits are what the resume continues
      and are kept): the worktree and origin diverged, or it is behind with edits a fast-forward would overwrite.
    Otherwise a worktree behind origin is synced: `git reset --hard origin/<branch>` (nothing local to lose; a fast-forward
    merge for an own worktree with edits), and the old and new SHA are logged."""
    def abort(why):
        log(f"{id}: start aborted in {wt}: {why}; nothing in the worktree was changed (queue-09)"); raise StartAborted(why)
    def lines(r): return [x for x in r.stdout.splitlines() if x.strip()]
    def few(xs): return ", ".join(xs[:8]) + (f" (+{len(xs) - 8} more)" if len(xs) > 8 else "")
    cur = git(wt, "symbolic-ref", "-q", "--short", "HEAD").stdout.strip()
    if cur != branch: abort(f"the worktree has {cur or 'a detached HEAD'} checked out, not {branch}")
    f = git(wt, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    if f.returncode != 0:
        if git(wt, "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}").returncode != 2:   # 2: reachable, no such branch
            abort(f"git fetch origin {branch} failed ({' '.join(f.stderr.split())[:200] or 'rc ' + str(f.returncode)}); the tree may be stale")
        if not own: abort(f"{branch} is not on origin, so the worktree cannot be shown to be current")
        log(f"{id}: {branch} is not on origin yet; the item's own worktree is kept as it is"); return
    remote = git(wt, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}^{{commit}}").stdout.strip()
    head = git(wt, "rev-parse", "--verify", "-q", "HEAD^{commit}").stdout.strip()
    lc, bc = git(wt, "log", "--format=%h %s", f"{remote}..HEAD"), git(wt, "rev-list", "--count", f"HEAD..{remote}")
    st = git(wt, "status", "--porcelain")   # tracked changes, and untracked files that are not ignored ('??')
    if not remote or not head or lc.returncode or bc.returncode or st.returncode:
        abort(f"could not compare the worktree with origin/{branch} ({(lc.stderr or bc.stderr or st.stderr).strip()[:200]})")
    local, behind = lines(lc), int(bc.stdout.strip() or 0)
    tracked = [x[3:] for x in lines(st) if not x.startswith("??")]; untracked = [x[3:] for x in lines(st) if x.startswith("??")]
    if own:
        if not behind:
            if local: log(f"{id}: own worktree keeps {len(local)} unpushed commit(s) of its earlier run on top of origin/{branch} ({remote[:8]})")
            return
        if local: abort(f"{len(local)} local commit(s) not on origin/{branch} ({few(local)}) and origin has {behind} commit(s) "
                        f"the worktree lacks (diverged, {head[:8]} vs {remote[:8]}); needs a hand merge")
    else:
        if local: abort(f"{len(local)} local commit(s) not on origin/{branch} ({remote[:8]}): {few(local)}")
        if tracked: abort(f"uncommitted tracked changes: {few(tracked)}")
        if untracked: abort(f"untracked files that are not ignored: {few(untracked)}")
        if not behind: return
    if tracked or untracked:   # own worktree only: git refuses (and changes nothing) if an edit would be overwritten
        r = git(wt, "merge", "-q", "--ff-only", remote)
        if r.returncode != 0: abort(f"behind origin/{branch} by {behind} commit(s) with uncommitted edits a fast-forward would touch ({r.stderr.strip()[:200]})")
    else:
        r = git(wt, "reset", "-q", "--hard", remote)
        if r.returncode != 0: why = f"git reset --hard {remote[:8]} failed: {r.stderr.strip()[:200]}"; log(f"{id}: start aborted in {wt}: {why}"); raise StartAborted(why)
    new = git(wt, "rev-parse", "HEAD").stdout.strip()
    if new != remote: why = f"the worktree is at {new[:8]} after the sync, not origin/{branch} ({remote[:8]})"; log(f"{id}: start aborted in {wt}: {why}"); raise StartAborted(why)
    log(f"{id}: worktree {wt} synced to origin/{branch}: {head[:8]} -> {new[:8]} ({behind} commit(s) behind; nothing local was lost)")
def prepare_wt(it, base, resume):
    id, repo = it["id"], REPOS[it["repo"]]
    date = datetime.date.today().isoformat()
    if it["adopt"] not in ("-", ""):
        wt, branch = it["adopt"].split("|", 1)
        if not in_agent_root(wt) and adopt_migratable(it, wt, branch):
            log(f"{id}: adopted worktree {wt} is clean and fully pushed; continuing on {branch} as bark-agent in {AGENT_ROOT}/wt/bq-{id} (9 Dec: no agent as bark)")
            wt = f"{AGENT_ROOT}/wt/bq-{id}"
    elif sget(id, "branch"):  # adopted PR branch, or the branch an earlier run created (possibly on another day)
        branch = sget(id, "branch"); wt = sget(id, "wt-started") or f"/home/bark/code/wt/bq-{id}"
    else:
        wt, branch = (f"{AGENT_ROOT}/wt/bq-{id}" if agent_mode_for(it) else f"/home/bark/code/wt/bq-{id}"), f"queue/{id}-{date}"
    if DRY:
        os.makedirs(wt if wt.startswith(HOME) else P("dry-wt", id), exist_ok=True); return (wt if wt.startswith(HOME) else P("dry-wt", id)), branch
    rpath = repo["path"]
    if in_agent_root(wt):
        rpath = agent_repo_path(it["repo"])
        if not os.path.isdir(os.path.join(rpath, ".git")):
            r = sh(agent_git_cmd(["clone", "-q", f"https://github.com/{repo['slug']}.git", rpath]), cwd="/")
            if r.returncode != 0: raise RuntimeError("agent clone failed: " + r.stderr.strip()[-300:])
    git(rpath, "fetch", "-q", "origin", base, check=True)
    # queue-09 (T3 t232): every worktree or local branch that already existed is synced to origin/<branch> before the agent
    # starts (sync_reused_wt); only one made fresh from origin here needs nothing. own: the item's own worktree of an earlier run.
    own = lambda: bool(resume and sget(id, "wt-started")) and os.path.realpath(sget(id, "wt-started")) == os.path.realpath(wt)
    if os.path.isdir(wt):  # resume, or an adopted worktree: trust the branch that is really checked out there
        cur = git(wt, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if cur and cur != "HEAD": branch = cur
        sync_reused_wt(id, wt, branch, own())
    else:
        other = worktree_of_branch(rpath, branch)
        if other:   # another item's worktree (a continuation): the incident of 11 Dec 2026 started here on a stale tree
            wt = other; sync_reused_wt(id, wt, branch, own())
        elif git(rpath, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
            git(rpath, "worktree", "add", "-q", wt, branch, check=True)   # a local branch can be as stale as a worktree
            sync_reused_wt(id, wt, branch, own())
        elif git(rpath, "fetch", "-q", "origin", f"{branch}:refs/remotes/origin/{branch}").returncode == 0:
            git(rpath, "worktree", "add", "-q", "-b", branch, wt, f"origin/{branch}", check=True)
        else:
            git(rpath, "worktree", "add", "-q", "-b", branch, wt, f"origin/{base}", check=True)
    # queue-09: the commit this run starts from; push() re-commits a tree only for a rewrite made after it (see push)
    sset(id, "run-base", git(wt, "rev-parse", "HEAD", check=True).stdout.strip())
    sset(id, "branch", branch)
    if repo.get("setup") and in_agent_root(wt):   # B1: no hard links into bark's files; install as bark-agent in the sandbox
        if not os.path.isdir(os.path.join(wt, "node_modules")):
            r = subprocess.run(sandbox_cmd(id, wt, ["bash", "-c", "npm ci --no-audit --no-fund && mkdir -p dist"], "bqs"), cwd="/", capture_output=True, text=True, timeout=1800)
            if r.returncode != 0: raise RuntimeError("sandbox setup (npm ci) failed: " + (r.stderr or r.stdout)[-300:])
    elif repo.get("setup"):
        r = sh(["bash", P(repo["setup"]), wt]);
        if r.returncode != 0: raise RuntimeError("worktree setup failed: " + (r.stderr or r.stdout)[-300:])
    return wt, branch
def commits_ahead(wt, base):
    if DRY: return 1
    r = git(wt, "rev-list", "--count", f"origin/{base}..HEAD")
    return int(r.stdout.strip() or 0) if r.returncode == 0 else 0
def is_dirty(wt):
    if DRY: return False
    return bool(git(wt, "status", "--porcelain", "--untracked-files=no").stdout.strip())
def _amended_only(wt, remote):
    """True when every commit only on the remote has an amended counterpart in HEAD (same author email and author date):
    the agent rewrote the runner's own pushed commits, nobody else pushed (rev-bq-03 bq3-004)."""
    fmt = ["--format=%ae %ad", "--date=raw"]
    theirs = git(wt, "log", *fmt, f"HEAD..{remote}"); mine = git(wt, "log", *fmt, f"{remote}..HEAD")
    if theirs.returncode or mine.returncode: return False
    t = [x for x in theirs.stdout.splitlines() if x.strip()]; m = set(x for x in mine.stdout.splitlines() if x.strip())
    return bool(t) and all(x in m for x in t)
def push(it, wt, branch):
    if DRY: return True
    id = it["id"]
    # audit 2026-12-09: a fix agent amended an already-pushed commit, so the push was refused (never force-push).
    # Keep the agent's final commit TREE as one new commit on top of what GitHub has; nothing on the remote is rewritten.
    # rev-bq-03 bq3-004: only when the remote tip is the runner's own last push (or holds only commits the agent amended),
    # built with commit-tree (no index, no hooks, staged files never leak in), and never report success on a failed step.
    if sh(["git", "-C", wt, "fetch", "-q", "origin", branch]).returncode == 0 and \
       sh(["git", "-C", wt, "merge-base", "--is-ancestor", f"origin/{branch}", "HEAD"]).returncode != 0:
        remote = git(wt, "rev-parse", f"origin/{branch}").stdout.strip()
        mine = sget(id, "pushed-sha")
        if not ((mine and remote == mine) or (not mine and _amended_only(wt, f"origin/{branch}"))):
            log(f"{id}: push refused: origin/{branch} ({remote[:8]}) has commits the runner did not push and the worktree is not based on them; "
                "needs a hand merge (nothing was rewritten)")
            return False
        # queue-09 (T3 t232): the re-commit is only for an agent that rewrote its own commits in THIS run, i.e. this run started
        # (or last pushed) from a commit that holds the remote tip. A worktree that started on a tree older than origin (the
        # 11 Dec incident: 31c443d under T3's merge 1632c71) is stale, not rewritten: re-committing it would undo origin's work.
        start = sget(id, "run-base") or ""; head = git(wt, "rev-parse", "HEAD").stdout.strip()
        if not (re.fullmatch(r"[0-9a-f]{40}", start) and git(wt, "merge-base", "--is-ancestor", remote, start).returncode == 0):
            log(f"{id}: push refused: the worktree HEAD ({head[:8]}) is not a descendant of origin/{branch} ({remote[:8]}) and this run "
                f"did not start from it (run base {start[:8] or 'not recorded'}): a stale tree, not the agent's own rewrite; nothing "
                "was re-committed or pushed (queue-09)")
            return False
        tree = git(wt, "rev-parse", "HEAD^{tree}").stdout.strip()
        msg = git(wt, "log", "-1", "--format=%B", "HEAD").stdout
        a = git(wt, "log", "-1", "--format=%an%x00%ae%x00%ad", "--date=raw", "HEAD").stdout.strip().split("\x00")
        env = dict(os.environ, GIT_AUTHOR_NAME=a[0], GIT_AUTHOR_EMAIL=a[1], GIT_AUTHOR_DATE=a[2]) if len(a) == 3 else None
        ctc = ["git", "-C", wt, "commit-tree", tree, "-p", remote, "-F", "-"]
        if in_agent_root(wt): ct = subprocess.run(agent_git_cmd(ctc[1:], env={k: v for k, v in (env or {}).items() if k.startswith("GIT_")}), cwd="/", input=msg, text=True, capture_output=True)
        else: ct = subprocess.run(ctc, input=msg, text=True, capture_output=True, env=env)
        new = ct.stdout.strip()
        if ct.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", new):
            log(f"{id}: push repair failed (commit-tree rc={ct.returncode}: {ct.stderr.strip()[:200]}); nothing pushed"); return False
        old = git(wt, "rev-parse", "HEAD").stdout.strip()
        if git(wt, "reset", "-q", "--soft", new).returncode != 0:
            git(wt, "reset", "-q", "--soft", old); log(f"{id}: push repair could not move HEAD; restored {old[:8]}; nothing pushed"); return False
        log(f"{id}: the agent rewrote its own commits in this run (it started from {start[:8]}, which holds origin/{branch} {remote[:8]}); "
            f"its final tree was re-committed as {new[:8]} on top of origin/{branch} (no force-push; was {old[:8]})")
    # queue-30 (BLOOM CI load): a push that only merges the trunk waits while a full run is in progress on the PR head (task 4),
    # and a PR that carries a full-CI request has it withdrawn before a new head goes out (one full run per reviewed head)
    sdel(id, "merge-main-held")
    try:
        held = merge_main_hold(it, wt, branch, base_of(it)) if it.get("repo") in REPOS else None
        if held: log(f"{id}: {held}"); sset(id, "merge-main-held", held); return False
        if git(wt, "rev-list", "--count", f"origin/{branch}..HEAD").stdout.strip() not in ("", "0"): ci_withdraw_before_push(id, it)
    except Exception as e: log(f"{id}: CI-load check before the push failed (pushing anyway): {type(e).__name__}: {str(e)[:150]}")
    r = sh(["git", "-C", wt, "push", "-u", "origin", branch])
    if r.returncode != 0: log(f"{id}: push failed: {r.stderr.strip()[:300]}"); return False
    sset(id, "pushed-sha", git(wt, "rev-parse", "HEAD").stdout.strip())
    sset(id, "run-base", sget(id, "pushed-sha"))   # queue-09: the next session of this run continues from this push
    return True
_prn = [900]
def wants_full_ci(it):
    """t265 (queue-30c, plan A, BLOOM #144): a BLOOM PR whose declared areas are money code or a gate / protected path (the same
    test as full_ci_item, from the areas only: no PR exists yet to list files from) is created with the full-ci label, so the
    run is already the full 8/8 run and no label is added later, by the runner, over a light run it is waiting for (that cancels
    it, t239). gh pr create --label still fires opened (light) and then labeled (full) in one group, so the opened run is cancelled
    seconds later: cancel_superseded keeps that cancel from counting as a failure. Only while main's ci.yml is in plan-a mode (ci_mode) and settings.full_ci_at_creation is not false. The label does
    not outlive the first head: ci_withdraw_before_push drops it before a fix push, and the usual queue-30 request follows a
    clean review. Everything else keeps the queue-30 request after the light run."""
    if not SETTINGS.get("full_ci_at_creation", True) or not ci_policy_repo(it) or ci_mode(it["repo"]) != "plan-a": return False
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
        # the branch may already have an open PR (an adopted branch such as a fold item on #11/#12): use that PR
        e = sh(["gh", "pr", "list", "-R", REPOS[it["repo"]]["slug"], "--head", branch, "--state", "open", "--json", "url", "-q", ".[0].url"])
        if e.returncode == 0 and e.stdout.strip().startswith("https://"):
            log(f"{id}: branch {branch} already has open PR {e.stdout.strip()}; adopting it"); return e.stdout.strip()
        log(f"{id}: pr create failed: {r.stderr.strip()[:300]}"); return None
    return r.stdout.strip().splitlines()[-1]
def pr_comment(url, text_file):
    if DRY or not url: return
    r = sh(["gh", "pr", "comment", url, "--body-file", text_file])
    if r.returncode != 0: log(f"pr comment failed on {url}: {r.stderr.strip()[:200]}")

# ---------- prompts ----------
def tpl(name, **kw):
    s = open(P("templates", name), encoding="utf-8").read()
    for k, v in kw.items(): s = s.replace("{" + k + "}", str(v))
    return s
def build_prompts(it, base, wt, branch, runner):
    item_prompt = open(os.path.join(PROMPTS, it["prompt_file"]), encoding="utf-8").read()
    if bloom_imported() and it["repo"] == "BLOOM" and SETTINGS.get("recon_closed"):   # t226: items written for bark-recon now run in BLOOM
        item_prompt = ("Runner note (t226): BLOOM main is the single trunk; bark-recon was imported into it (99f9e652) and takes no new work. "
                       "Where the task text below says bark-recon or frontier/round3b-2026-12, read BLOOM and main: same tree, same gates (npm run check).\n\n" + item_prompt)
    if bloom_imported() and it["repo"] == "BLOOM" and kind_of(it) != "research":
        # import-04 F2 review: most BLOOM prompt files still name docs(<id>) in their own text; gate 11 rejects it on BLOOM main
        # and a fix round may not rewrite a commit, so the runner's subject is stated first and wins over the task text.
        subj = it['commit_subject'].replace('<id>', it['id'])
        if GATE11_SUBJECT_RE.match(it["commit_subject"]):
            item_prompt = (f"Runner note: commit subject `{subj}` (replace <summary>) overrides "
                           "any commit subject the task text below names, such as docs(...): BLOOM main runs bark-recon's gate 11 since "
                           "the import, and it rejects every other subject.\n\n" + item_prompt)
        else:   # the row's own subject would fail gate 11 too: never tell the implementer to use it as if it were right
            item_prompt = (f"Runner note: this row's commit subject `{subj}` fails gate 11, which BLOOM main runs since the import. "
                           "It needs T3 to set a fix(review-<id>), review(<id>) or ci(<id>) subject on the queue row; "
                           "report this in your final answer.\n\n" + item_prompt)
    kw = dict(id=it["id"], repo=it["repo"], base=base, areas=it["areas"], subject=it["commit_subject"].replace("<id>", it["id"]),
              wt=wt, branch=branch, title=it["title"], model=runner["key"], check=REPOS[it["repo"]].get("check", "see CLAUDE.md / AGENTS.md"))
    kw["reportdir"] = report_dir()
    kw["baseline"] = tb_cfg()["root"]   # queue-10: review.md point 4 reads <baseline>/<repo>/<sha>/ when its `done` exists
    return item_prompt, tpl("implement.md", **kw), tpl("review.md", **kw), tpl("fix.md", **kw), tpl("research.md", **kw)
def report_dir():
    d = P("reports", datetime.date.today().isoformat()); os.makedirs(d, exist_ok=True); return d
def report_path(id): return os.path.join(report_dir(), f"{id}.md")

REVIEW_RE = re.compile(r"REVIEW\s+\S+\s+blocking=(\d+)\s+residual-high=(\d+)(?:\s+owner-decision=(\d+))?")
def parse_review(text):
    m = REVIEW_RE.findall(text or "")
    return (int(m[-1][0]), int(m[-1][1]), int(m[-1][2] or 0)) if m else None

MONEY_RE = re.compile(r"bqueue\.py|guard/|templates/|settings\.json|models\.json|wallet|ledger|curve|execution|programs/|signing|authority|settlement|\bfees?\b|on-chain|\bauth|key|treasury|escrow|protected-changes|secret|\.gitignore|\borders?/|pumpswap|pumpfun|frontier-|packages/launch/|packages/rewards/|\bclaims?\b", re.I)  # owner 2026-12-08 19:10: these get Argon + Opus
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
                   r"|packages/cli/|packages/labels/|packages/market-intel/|packages/telemetry/", re.I)
# rev-bq-04 bq4-004 (+ quote/pnl and money review tests: bq5-001, owner 9 Dec M10): + txbuilder/signer, Jupiter swap, Solana ws/rpc, chain evidence, recovery, devnet.
# rev-bq-07 bq7-003: + the bark-recon trunk's order entry (signing guards), bags (swap programs), embedded wallets, venue adapters, every
# frontier-* package, the decoder review tests, the program IDs they trust and the program drift check; and every trunk package whose
# package.json description names orders, wallets, keys, fees, a curve, a ledger or settlement (cli, labels, market-intel, telemetry).
# tests/test_bqueue.py checks the trunk packages against this list, so a new money package fails the probes until it is classified.
def p4_money_areas(areas):
    """Owner 9 Dec P4: money, wallet, on-chain program or authority code (docs, gates and runner files excluded)."""
    return any(P4_RE.search(a) for a in str(areas or "").split(",") if a.strip() and not a.strip().startswith("docs/") and not a.strip().endswith(".md"))
OWNER_OK_RE = re.compile(r"^owner 20\d\d-\d\d-\d\d\b")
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
    return p4_money_areas(",".join(files))
def fable_pace_mode():
    """Owner 9 Dec M11: 'priority' = Fable is ahead of its line to the reset or inside the ~15% reserve: only P4 re-reviews
    (fable_only) and money/wallet/on-chain/authority items use Fable. queue-21: the runner's pacer keeps the mode in
    state/usage-pace.json. A settings.fable_pace.mode that T3 wrote by hand (no `_by: pace`) overrides it; the one the retired
    hooks/pace.py left behind (`_by: pace`) is ignored while the runner paces."""
    fp = SETTINGS.get("fable_pace") or {}
    if fp.get("mode") and fp.get("_by") != "pace": return str(fp["mode"])
    if pace_cfg()["enabled"]: return str(pace_state().get("fable_mode") or "all")
    return str(fp.get("mode") or "all")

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
            "critical_xhigh": c.get("critical_xhigh", True) is not False}
def pace_file(): return P("state", "usage-pace.json")
def pace_state():
    try:
        d = json.load(open(pace_file()))
        return d if isinstance(d, dict) else {}
    except Exception: return {}
def pace_save(st):
    os.makedirs(P("state"), exist_ok=True)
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
    with PACE_LOCK:
        st = pace_state()
        if pace_seed_boost(st):
            if _IS_RUNNER[0] and not DRY:
                pace_save(st); pace_log(f"pace: T3 boost claude_slots {SETTINGS['boost'].get('claude_slots')}: Claude lanes -> {st['lanes']}, paced from there")
    try: n = int(st.get("lanes", base if base is not None else SETTINGS.get("claude_slots", 3)))
    except Exception: n = int(base or 3)
    return max(c["min_slots"], min(c["max_slots"], n))
def pace_boost_until(now=None):
    """End (epoch) of the pacer's last-day boost, 0 when none is active. Only while pacing is on."""
    if not pace_cfg()["enabled"]: return 0
    try: u = float(pace_state().get("boost_until") or 0)
    except Exception: return 0
    return u if (now or time.time()) < u else 0
def pace_log(msg):
    log(msg)
    try:
        os.makedirs(LOGS, exist_ok=True)
        with open(os.path.join(LOGS, "pace.log"), "a", encoding="utf-8") as f: f.write(f"{now_s()} {msg}\n")
    except Exception: pass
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
def read_usage(now=None):
    """Run `claude --setting-sources user -p /usage` (user settings only, never a project's hooks) in pace_cwd. None on failure."""
    try: cwd, tmp = pace_cwd()
    except Exception as e:
        pace_log(f"pace: private working folder not usable ({e}); no claude run, no change"); return None
    cmd = ["bash", "-c", 'set -a; [ -f "$HOME/.config/bark/claude.env" ] && . "$HOME/.config/bark/claude.env"; set +a; exec "$@"', "_",
           CLAUDE, "--setting-sources", "user", "-p", "/usage"]   # the same token loading as an agent call (run_cmd use_token)
    try: r = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, TMPDIR=tmp), capture_output=True, text=True, timeout=120)
    except Exception as e:
        pace_log(f"pace: /usage call failed ({type(e).__name__}); no change"); return None
    return parse_usage(r.stdout + r.stderr, now)
def fable_mode(u, now):
    """Owner M11 (9 Dec night): pace Fable to its own weekly reset with a ~15% reserve until the last day (hooks/pace.py rule)."""
    if u.get("fable") is None or not u.get("fable_reset"): return None, "fable n/a"
    left = max((u["fable_reset"] - now) / 3600, 0)
    line = max(0.0, min(100.0, (168 - left) / 168 * 100))
    f = u["fable"]
    if boost_until() or pace_boost_until(now): return "all", f"fable {f}% (boost active: Fable not paced) -> all"   # owner 10 Dec t191u/t192u
    if f >= 100: mode = "all"                                    # at the limit the runner's Fable pause and P4 hold take over
    elif left > 24 and f >= 100 - FABLE_RESERVE: mode = "priority"
    elif f > line + FABLE_AHEAD: mode = "priority"
    else: mode = "all"
    return mode, f"fable {f}% (line {line:.0f}%, {left:.0f} h to its reset) -> {mode}"
def pace_apply(u, now=None, dry=False):
    """One pacing step on a /usage reading `u` (parse_usage). Updates state/usage-pace.json and returns it, with `why` and `changed`
    (dry=True: decides and returns, writes and logs nothing; `bqueue pace --dry`).
    The lane rule, the rounding error band and the last-day boost are those of hooks/pace.py (logs/pace.log keeps the line)."""
    now = now or time.time(); c = pace_cfg()
    with PACE_LOCK:
        st = pace_state()
        if not u or not u.get("reset"):
            if not dry: pace_log("pace: /usage unreadable; no change")
            return dict(st, why="unreadable", changed=False)
        samples = [s for s in st.get("samples", []) if isinstance(s, list) and len(s) >= 2 and now - s[0] < 6 * 3600]
        new_week = bool(samples and u["week"] < samples[-1][1] - 5) or \
                   bool(st.get("reset") and abs(float(st["reset"]) - u["reset"]) > 3600 and now >= float(st["reset"]) - 300)
        if new_week:   # a new week started: old samples measure the old week's burn, the last-day boost belongs to the old week
            samples = []; st.pop("last_change", None); st.pop("boost_until", None)
        samples.append([now, u["week"], u.get("session")])
        st["samples"] = samples[-16:]; st["reset"] = u["reset"]
        seeded = pace_seed_boost(st, now)   # a new T3 boost's claude_slots: the lanes start there, the burn is judged from now
        hours_left = max((u["reset"] - now) / 3600, 0.25)
        bu = boost_until()   # owner 10 Dec t179u/t189u: during T3's boost the target is the boost end, not the weekly reset
        if bu: hours_left = max(min(hours_left, (bu - now) / 3600), 0.25)
        need = max(100 - u["week"], 0) / hours_left
        # burn since the last lane change only (a cut is judged on the new lane count), over at least 60 minutes
        last = float(st.get("last_change") or 0)
        old = [x for x in samples if x[0] >= last and now - x[0] >= 3600]
        span_h = (now - old[0][0]) / 3600 if old else None
        rate = (u["week"] - old[0][1]) / span_h if old else None
        # /usage gives whole percents: each reading can be off by 1 point, so the burn is known to +-1/span_h %/h. Act only when it is
        # out of band even after that error (9 Dec 20:00: a 1-point rounding made the lanes swing 9 -> 6 -> 5 -> 8 -> 5)
        err = 1.0 / span_h if span_h else None
        too_fast = rate is not None and rate - err > PACE_FAST * need
        too_slow = rate is not None and rate + err < PACE_SLOW * need
        slots = max(c["min_slots"], min(c["max_slots"], int(st.get("lanes") or SETTINGS.get("claude_slots", 3))))
        new = slots
        session = u.get("session") or 0
        why = f"week {u['week']}%, 5h {u.get('session')}%, {hours_left:.1f} h to reset, need {need:.2f}%/h, burn " + \
              (f"{rate:.2f}+-{err:.2f}%/h" if rate is not None else "n/a (too few samples)") + (" (new week: samples cleared)" if new_week else "") + \
              (f"; T3 boost claude_slots: lanes set to {slots}" if seeded else "")
        if too_fast or too_slow:
            target = round(slots * need / max(rate, 0.25))   # proportional: lanes x needed / actual burn
            if target < slots: target = max(c["min_slots"], target, slots - PACE_STEP)
            else: target = min(c["max_slots"], slots + PACE_STEP, target)
            if target > slots and session >= PACE_SESSION_GUARD:
                target = slots; why += f"; 5-hour window at {session}%: no increase"
            new = target
        changed = new != slots or st.get("lanes") != new or seeded
        if new != slots: st["last_change"] = now
        st["lanes"] = new
        pb = float(st.get("boost_until") or 0) if float(st.get("boost_until") or 0) > now else 0
        # last day, allowance left, lanes already at the top, burn still below the needed rate: xhigh for every Claude run
        if too_slow and hours_left <= 24 and not pb and not bu and new >= c["max_slots"] and u["week"] < 95:
            st["boost_until"] = u["reset"] - 300; changed = True; why += "; last-day xhigh boost on"
        elif pb and rate is not None and rate - err > need * 1.3:
            st.pop("boost_until", None); changed = True; why += "; last-day boost off (burning too fast)"
        elif not pb: st.pop("boost_until", None)
        fmode, fwhy = fable_mode(u, now)
        why += "; " + fwhy
        if fmode and st.get("fable_mode") != fmode:
            st["fable_mode"] = fmode; st["fable_since"] = now_s(); changed = True
        st["last_tick"] = now; st["last_why"] = why
        line = f"pace: {why}; Claude lanes {slots} -> {new}" + ("" if changed else " (no change)")
        if dry: return dict(st, why=line, changed=changed)
        pace_save(st)
    pace_log(line)
    return dict(st, why=line, changed=changed)
def pace_status_note():
    """' (paced 3-10[, last-day xhigh boost])' for the STATUS.md slots line, '' while pacing is off."""
    c = pace_cfg()
    if not c["enabled"]: return ""
    return f" (paced {c['min_slots']}-{c['max_slots']}" + (", last-day xhigh boost" if pace_boost_until() else "") + ")"
_pace = {"thread": None, "last": 0.0}
def pace_tick(now=None):
    """Called every runner loop: once per pace.minutes, read /usage and take one pacing step in the background (the /usage call can
    take up to 2 minutes). Only the runner process, never a dry run. True when a step started."""
    now = now or time.time(); c = pace_cfg()
    if DRY or not c["enabled"] or not _IS_RUNNER[0]: return False
    if (_pace["thread"] and _pace["thread"].is_alive()): return False
    if not _pace["last"]:   # after a restart, keep the 30-minute rhythm from the last step in state
        try: _pace["last"] = float(pace_state().get("last_tick") or 0)
        except Exception: pass
    if now - _pace["last"] < c["minutes"] * 60: return False
    _pace["last"] = now
    def run():
        try: pace_apply(read_usage(), time.time())
        except Exception as e: pace_log(f"pace: step failed ({type(e).__name__}: {str(e)[:120]}); no change")
        try: sweep_effort_grants()
        except Exception: pass
    th = threading.Thread(target=run, daemon=True, name="usage-pace"); _pace["thread"] = th; th.start()
    return True

# ---------- per-run effort (queue-21; owner 8 Dec 10:30 high by default, 9 Dec late Q5 A xhigh for CRITICAL and the last day) ----------
# The claude wrapper (~/.local/bin/claude, copy hooks/claude-wrapper.sh) runs --effort xhigh/max as high unless the runner granted
# xhigh to that very agent run. A grant is two halves:
#  - a file named after the run's Claude session id in EFFORT_GRANT_DIR: `xhigh <until epoch> <item> <sha256 of a nonce>`, owned by
#    the runner's user, in a folder only that user can write (0711, so nobody else can list it);
#  - the nonce itself, a fresh random value per agent call, written once to the agent's stdin. The wrapper reads that one line
#    before it starts Claude, so neither Claude nor anything the agent starts sees it, and it is in no argv, environment or file.
# An agent cannot write a grant (it runs as bark-agent, or under deny rules), the wrapper reads no environment variable for it, and
# a session id read from `ps` or `systemctl show` is not enough without the nonce: an agent can raise neither its own effort nor
# use another run's grant. The grant is removed when the call ends and expires by itself after the agent timeout.
EFFORT_GRANT_DIR_LIVE = "/srv/bark-queue/effort-grants"
SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
def effort_grant_dir():
    return EFFORT_GRANT_DIR_LIVE if os.path.realpath(HOME) == "/home/bark/code/bark-queue" else P("state", "effort-grants")
def queue_row(id):
    return next((x for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV) if x["id"] == id), None)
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
    - T3's settings.boost with effort xhigh, or the pacer's last-day boost: every Claude run except Haiku.
    - CRITICAL money areas: always, on Fable or on the Opus stand-in.
    - CRITICAL because the row is a Fable row: while it really runs on Fable. The Opus stand-in for a Fable row (Fable limit, owner
      8 Dec 11:51 / 9 Dec 12:30) and the M11-paced Opus run (non-money work, 9 Dec night) run Opus high as those decisions say.
    Gates, docs and runner items stay high. settings pace.critical_xhigh = false turns off the CRITICAL part only."""
    if not eff or eff.get("runner") != "claude" or "haiku" in str(eff.get("model")): return None, ""
    if boost_effort(eff.get("model")) in ("xhigh", "max"): return "xhigh", "boost"   # max is never used: a max boost grants xhigh
    if pace_boost_until(): return "xhigh", "last-day boost"
    if not pace_cfg()["critical_xhigh"]: return None, ""
    why = critical_item(id)
    if why == "CRITICAL money areas": return "xhigh", why
    if why and "fable" in str(eff.get("model")) and not eff.get("fallback"): return "xhigh", why
    return None, ""
def write_effort_grant(sid, id, effort="xhigh"):
    """Grant `effort` to the Claude session `sid` (one agent call). Returns (grant path, nonce for the agent's stdin), or
    (None, None) when the session id is not a uuid or the folder is not usable (the run then stays at high)."""
    import hashlib, secrets
    if not sid or not SID_RE.match(str(sid)): return None, None
    d = effort_grant_dir()
    try:
        os.makedirs(d, mode=0o711, exist_ok=True)
        if os.path.islink(d) or os.lstat(d).st_uid != os.getuid(): raise RuntimeError(f"{d} is not a folder owned by the runner")
        os.chmod(d, 0o711)
        until = int(time.time() + SETTINGS["agent_timeout_min"] * 60 + 600)
        nonce = secrets.token_hex(16)
        path = os.path.join(d, sid); tmp = path + ".tmp"
        with open(tmp, "w") as f: f.write(f"{effort} {until} {id} {hashlib.sha256(nonce.encode()).hexdigest()}\n")
        os.chmod(tmp, 0o644); os.replace(tmp, path)
        return path, nonce
    except Exception as e:
        log(f"{id}: effort grant not written ({str(e)[:120]}); this run stays at high"); return None, None
def drop_effort_grant(path):
    if path:
        try: os.remove(path)
        except FileNotFoundError: pass
        except Exception as e: log(f"effort grant {os.path.basename(path)[:8]} not removed: {str(e)[:100]}")
def sweep_effort_grants(now=None):
    """Remove expired grants (a runner killed mid-run leaves its grant behind until it expires). Returns how many were removed."""
    d = effort_grant_dir(); now = now or time.time(); n = 0
    try: names = os.listdir(d)
    except Exception: return 0
    for name in names:
        p = os.path.join(d, name)
        try: until = int(open(p).read().split()[1])
        except Exception: until = 0
        if until <= now:
            try: os.remove(p); n += 1
            except Exception: pass
    return n
def owner_ok(id):
    """rev-bq-04 bq4-007: state/<id>/owner-approved counts only when it cites a dated owner decision (8 Dec 23:10 rule).
    queue-23 (owner t183u, 10 Dec 2026): it lifts the review-binding check and the P4/M10 Fable hold at label time, never CI."""
    return bool(OWNER_OK_RE.match((sget(id, "owner-approved") or "").strip()))
WAIVE_GATES_RE = re.compile(r"^[ \t]*waive-gates:[ \t]*(.*)$", re.M)
def owner_waived_gates(id):
    """queue-23 (owner t183u, 10 Dec 2026): the CI gates the owner waived for this item, from lines `waive-gates: <gate>[, <gate>]`
    in state/<id>/owner-approved. Only under a dated owner decision (owner_ok); exact gate names, as check-all names them in the log."""
    if not owner_ok(id): return set()
    return {g.strip() for line in WAIVE_GATES_RE.findall(sget(id, "owner-approved") or "") for g in line.split(",") if g.strip()}
def waiver_tag(waived):
    """State-key suffix for a CI result worked out under owner waivers, so adding or removing a waiver never reuses an old result."""
    return f"-w{zlib.crc32(','.join(sorted(waived)).encode()):08x}" if waived else ""
PR_FILES_API_MAX = 3000   # GitHub lists at most 3,000 files of a PR; a list that long may be cut, so it counts as unknown
_pr_files_cache = {}       # (pr url, head) -> (time, files); definite answers only
def _pr_files_uncached(url):
    """The PR's changed files, or None when unknown. `gh pr diff` refuses PRs over 300 files (HTTP 406); those are read from
    the paginated files API instead (rev-bq-07 bq7-002)."""
    try: r = sh(["gh", "pr", "diff", url, "--name-only"], timeout=120)
    except subprocess.TimeoutExpired: log(f"P4: gh pr diff timed out for {url}; changed files unknown"); return None
    if r.returncode == 0: return [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
    err = (r.stderr or "") + (r.stdout or "")
    if not re.search(r"HTTP 406|too_large|maximum number of files|diff exceeded", err, re.I):
        log(f"P4: gh pr diff failed for {url}: {err.strip()[:160]}; changed files unknown"); return None
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)", url)
    if not m: return None
    try: a = sh(["gh", "api", "--paginate", f"repos/{m.group(1)}/pulls/{m.group(2)}/files?per_page=100", "--jq", ".[].filename"], timeout=300)
    except subprocess.TimeoutExpired: log(f"P4: files API timed out for {url}; changed files unknown"); return None
    if a.returncode != 0: log(f"P4: files API failed for {url}: {(a.stderr or '').strip()[:160]}; changed files unknown"); return None
    files = [x.strip() for x in (a.stdout or "").splitlines() if x.strip()]
    if not files or len(files) >= PR_FILES_API_MAX:
        log(f"P4: files API gave {len(files)} files for {url}; changed files unknown"); return None
    return files
def pr_changed_files(id, head=None):
    """rev-bq-05 bq5-001: the files the item's PR really changes (a broad declared area can hide money paths).
    [] when the item has no PR yet; None when unknown (gh error, timeout, list too long, GitHub not at `head`). Every caller treats None as money
    (rev-bq-07 bq7-002, bq6-003, rf7-001: fail closed). A definite answer is cached for the run, per PR head: `head` (the
    label step passes the PR head), else the runner's last push, so a fix push makes the next call read the files again (rf7-003)."""
    url = sget(id, "pr")
    if not url or DRY: return []
    head = head or sget(id, "pushed-sha") or ""
    c = _pr_files_cache.get((url, head))
    if c and (head or time.time() - c[0] < SETTINGS["gh_poll_seconds"]): return list(c[1])
    if not head:
        files = _pr_files_uncached(url)
        if files is not None: _pr_files_cache[(url, head)] = (time.time(), files)
        return files
    # queue-22 review: `gh pr diff` lists the files at whatever head GitHub has for the PR right now, which can still be the old
    # head just after a push. The list counts (and is cached under `head`) only when GitHub reports `head` before and after the read.
    for n in range(PR_HEAD_TRIES):
        if n: time.sleep(PR_HEAD_WAIT)
        if _pr_head(url) != head: continue
        files = _pr_files_uncached(url)
        if files is None: return None
        if _pr_head(url) == head:
            _pr_files_cache[(url, head)] = (time.time(), files); return list(files)
    log(f"P4: {url} is not at head {head[:12]} on GitHub yet; changed files unknown"); return None
PR_HEAD_TRIES, PR_HEAD_WAIT = 3, 5   # GitHub usually shows a push within seconds
def _pr_head(url):
    """The PR's head commit as GitHub reports it, or "" when unknown."""
    try: return str((pr_info(url) or {}).get("headRefOid") or "")
    except subprocess.TimeoutExpired: return ""
def fable_rereview_done(id, url):
    """A P4 re-review row (settings.fable_only, rev-fable-*) on the same PR finished clean, whatever model ran it: with
    review_same_model on, a rev-fable row the owner moved to Opus (9 Dec 23:26 R7) is not fable_only but still counts."""
    return any(p4_rereview(x["id"]) and sget(x["id"], "pr") == url and status(x["id"]) == "done" for x in parse_tsv(QUEUE_TSV) if x["id"] != id)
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
    # queue-03: the review_model override is added in front, after the owner rules above have read the default reviewer
    # (revs[0]), so second_review's "fresh session of the implementing model" copy is never the override model.
    if over and not any(r.get("model") == over.get("model") for r in revs): revs.insert(0, over)
    if m10_seat_on() and not any("fable" in str(r.get("model")) for r in revs) and money_item(it["id"], it["areas"]):
        if time.time() < pause_until("fable") and not fable_standin():   # Fable is out and no stand-in counts: hold for a rev-fable row instead
            if not sget(it["id"], "needs-fable-review"): sset(it["id"], "needs-fable-review", now_s())
        else:
            fx = resolve_model("fable")
            if fx: revs.append(fx)   # owner 9 Dec M10: every money/wallet/on-chain/authority PR gets one Fable review, whatever its routing
    return revs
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

def run_research(it, base, wt, runner, item_prompt, research_t, resume):
    """Research/audit item: the model writes a Markdown report under reports/<date>/; nothing is committed, pushed or opened as a PR."""
    id = it["id"]; rp = report_path(id)
    setstatus(id, "researching"); log(f"{id}: research with {runner['key']} -> {rp}")
    prompt = research_t.replace("{report}", rp) + "\n\n---\n\n# ITEM PROMPT\n\n" + item_prompt
    # queue-08: the reports folder is writable by agents, and the folder of the report is the one folder a research agent is
    # given. A folder link planted there must never send an agent, or the runner, somewhere else: checked before and after the run.
    ok, text = run_agent(id, "research", runner, wt, prompt, "research", "", report=rp) if plain_under_home(rp) else (False, "")
    if not plain_under_home(rp):
        log(f"{id}: the folder of {relhome(rp)} is a symlink; nothing is read or written through it")
        setstatus(id, "failed", f"report folder {relhome(os.path.dirname(rp))} is a symlink, not a folder; remove the link and queue the item again"); return
    if os.path.islink(rp) or (os.path.lexists(rp) and not os.path.isfile(rp)):
        # queue-08: the reports folder is writable by agents. A link there must never make the runner read or write its target.
        log(f"{id}: {relhome(rp)} is not a regular file; removed (a report must be a plain file)")
        try: os.unlink(rp)
        except OSError: pass
    if os.path.exists(rp) and os.path.getsize(rp) > 200:
        setstatus(id, "done", f"report: {rp}"); log(f"{id}: report written {rp}")
    elif ok and len(text) > 400:  # fallback: the model put the report in its final answer
        open(rp, "w").write(text); setstatus(id, "done", f"report (from final answer): {rp}")
    else:
        setstatus(id, "failed", "no report produced" + ("" if ok else f": {text[:120]}"))

# ---------- the worker ----------
# ---------- review rounds kept across restarts (queue-02, research-12 F1, owner Q2 8 Dec) ----------
# A restart used to re-run the review from round 0: paid reviews were redone, reviews/<id>.round0.md was overwritten and posted
# again, and an item could get more than max_fix_rounds fix rounds (owner 7 Dec 20:18: at most 2). state/<id>/ now keeps
#   review-round          the round the item is in (rev-bq-01 bq1-012)
#   fix-rounds            how many fix rounds were started; never lowered, kept after the item ends; the loop never goes below it
#   review-verdicts.json  each reviewer's verdict, text and review file per round, with the head it reviewed
#   fix-pending.json      the review an interrupted fix round was working from
# On resume a reviewer whose verdict is recorded for this round and this head is not run again; a review file is never overwritten.
VERDICTS_FILE = "review-verdicts.json"
def load_verdicts(id):
    try: d = json.load(open(P("state", id, VERDICTS_FILE)))
    except Exception: return {}
    return d if isinstance(d, dict) else {}
def save_verdict(id, rnd, sha, ri, entry):
    """Record reviewer ri's result for round rnd at head sha (written whole and renamed, so a kill leaves the old file or the new)."""
    with LOCK:
        d = load_verdicts(id)
        r = d.get(str(rnd))
        if not isinstance(r, dict) or r.get("sha") != sha: r = {"sha": sha, "reviewers": {}}
        r.setdefault("reviewers", {})[str(ri)] = entry; d[str(rnd)] = r
        tmp = os.path.join(sdir(id), VERDICTS_FILE + ".tmp")
        with open(tmp, "w") as f: json.dump(d, f)
        os.replace(tmp, P("state", id, VERDICTS_FILE))
def saved_review(id, rnd, sha, ri, key):
    """Reviewer ri's recorded result for round rnd, if it reviewed this exact commit with the same reviewer; else None. A dirty
    or unknown head never matches, so such a review runs again."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""): return None
    r = load_verdicts(id).get(str(rnd))
    if not isinstance(r, dict) or r.get("sha") != sha: return None
    e = (r.get("reviewers") or {}).get(str(ri))
    if not isinstance(e, dict) or e.get("key") != key: return None
    v = e.get("verdict")
    if not (isinstance(v, list) and len(v) == 3 and all(type(x) is int and x >= 0 for x in v)): return None
    return e
def new_review_file(id, rnd, ri):
    """The first free name among reviews/<id>.roundN[.rK].md, then .run2.md, .run3.md, ...: an existing review is never overwritten."""
    base = f"{id}.round{rnd}" + ("" if ri == 0 else f".r{ri+1}")
    p = P("reviews", base + ".md"); n = 2
    while os.path.lexists(p): p = P("reviews", f"{base}.run{n}.md"); n += 1
    return p
def fix_rounds_used(id):
    try: return max(0, int(sget(id, "fix-rounds") or 0))
    except ValueError: return 0
FIX_BATCH_NOTE = ("Batched fix round (queue-30, BLOOM CI load): this one round addresses every blocking and high finding of every reviewer "
                  "of this review round below, all in one push; there is no separate round per reviewer, and every push costs a CI run. Do not "
                  "merge the trunk into the branch unless the PR is conflicting.")
def run_item(it):
    id = it["id"]
    try: _run_item(it)
    except Exception as e:
        log(f"{id}: worker crashed: {e}")
        setstatus(id, "failed", f"worker error: {str(e)[:200]}")
    finally:
        if status(id) in TERMINAL:   # progress markers only matter for an unfinished run
            shutil.rmtree(item_tmpdir(id), ignore_errors=True)
            if not DRY and os.path.isdir(agent_tmpdir(id)) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", id):
                subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", agent_tmpdir(id)], cwd="/", capture_output=True)
            sdel(id, "review-round"); sdel(id, "fix-pending.json"); sdel(id, VERDICTS_FILE)   # fix-rounds stays: the cap is per item (queue-02)
            for f in glob.glob(P("state", id, "session-*")):
                try: os.remove(f)
                except Exception: pass
        sset(id, "end", now_s()); sync_md()
def _run_item(it):
    id = it["id"]; repo = REPOS[it["repo"]]
    base = repo["trunk"] if it["base"] in ("@trunk", "-", "") else it["base"]
    runner = resolve_model(it["model"])
    resume = os.path.exists(P("state", id, "wt-started"))
    sdel(id, "phase"); sset(id, "waiting", "")   # queue-03: no phase or wait reason left from a run the runner lost (restart)
    setstatus(id, "preparing"); sset(id, "start", now_s())
    try: wt, branch = prepare_wt(it, base, resume)
    except StartAborted as e:   # queue-09: a reused worktree that is stale in a way the runner must not fix by itself
        setstatus(id, "failed", f"start aborted (reused worktree, nothing changed): {str(e)[:300]}"); return
    sset(id, "wt-started", wt)
    item_prompt, impl_t, rev_t, fix_t, research_t = build_prompts(it, base, wt, branch, runner)
    if kind_of(it) == "research":
        return run_research(it, base, wt, runner, item_prompt, research_t, resume)
    resume_note = ("NOTE: an earlier run of this item was interrupted (usage limit or restart). The worktree may already contain partial work: "
                   "run `git status` and `git diff` first and continue from it instead of starting over.")
    if resume: impl_t_full = impl_t + "\n\n" + resume_note + "\n\n" + item_prompt
    else: impl_t_full = impl_t + "\n\n---\n\n# ITEM PROMPT\n\n" + item_prompt
    # implement (skip if a previous run already left commits and a PR exists)
    pr = sget(id, "pr")
    if not (pr and commits_ahead(wt, base)):
        setstatus(id, "implementing"); log(f"{id}: implement with {runner['key']}")
        ok, text = run_agent(id, "implement", runner, wt, impl_t_full, "implement", resume_note)
        if ok and text.strip(): open(P("state", id, "implement-summary.md"), "w").write(text)
        if not ok and commits_ahead(wt, base) == 0:
            setstatus(id, "failed", f"implement failed: {text[:160]}"); return
    n = commits_ahead(wt, base)
    if n == 0:
        setstatus(id, "no-changes" if not is_dirty(wt) else "failed", "no commits made" + ("; uncommitted changes left in " + wt if is_dirty(wt) else "")); return
    if is_dirty(wt): sset(id, "warn", "worktree had uncommitted tracked changes after implement; only commits are pushed")
    if not push(it, wt, branch):
        setstatus(id, "done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or "push failed"); return
    pr = sget(id, "pr") or open_pr(it, wt, branch, base, runner["key"])
    if not pr: setstatus(id, "failed", "draft PR creation failed"); return
    sset(id, "pr", pr); sync_md(); log(f"{id}: draft PR {pr}")
    smf = P("state", id, "implement-summary.md")
    if os.path.exists(smf) and not sget(id, "summary-posted"):   # reviewers of fold-11b: the PR text was only the runner stub
        cf = P("state", id, "implement-summary-comment.md")
        open(cf, "w").write(f"**Implementer's summary** (item `{id}`, `{(LAST_EFF.get(id) or runner)['model']}`):\n\n" + open(smf).read()[-60000:])
        # queue-08: scanned first; not posted when it or the implement transcript had a secret-shaped hit. Marked either way, so a
        # resumed run does not try again (T3 posts it by hand after `bqueue secret-clear` if it was a false alarm).
        posted = post_agent_text(id, pr, cf, [smf, P("logs", id, "implement.json"), P("logs", id, "implement.err")])
        sset(id, "summary-posted", now_s() + ("" if posted else " (withheld: " + SECRET_NOTE + ")"))
    try: sync_merge_label(id)
    except Exception as e: log(f"{id}: merge-label sync failed: {str(e)[:200]}")
    # review + up to N fix rounds (fresh sessions; reviewer on claude per runner['review'])
    # rev-bq-07 rf7-003: the reviewer set (and the M10 money decision) is recomputed at every review round, so a fix push that adds
    # money files gets the Fable seat or the P4 hold on its re-review
    rev_runners = []
    rounds = SETTINGS["max_fix_rounds"]; verdict = None; last_review = ""
    # a restart continues at the round it was in instead of starting again at round 0 with fresh fix rounds (rev-bq-01 bq1-012).
    # queue-02: the recorded fix-round count is a floor for the round, also when review-round is gone (an item run again after it
    # ended, or a lost write), so the fix rounds of one item never add up to more than max_fix_rounds (owner 7 Dec 20:18).
    used = fix_rounds_used(id); rec_rnd = 0; pend = None
    if resume:
        try: rec_rnd = max(0, int(sget(id, "review-round") or 0))
        except ValueError: rec_rnd = 0
        try: pend = json.load(open(P("state", id, "fix-pending.json")))
        except Exception: pend = None
        if not isinstance(pend, dict): pend = None
    floor = used - 1 if pend and pend.get("round") == used else used   # fix round `used` was started and never pushed: finish it
    start_rnd = min(max(rec_rnd, floor), rounds)
    if pend and pend.get("round") != start_rnd + 1: pend = None   # a stale record (its fix was pushed before the restart)
    if start_rnd or pend: log(f"{id}: continuing at review round {start_rnd} ({used} of {rounds} fix round(s) used)" + (f"; fix round {pend.get('round')} was in progress" if pend else ""))
    for rnd in range(start_rnd, rounds + 1):
        sset(id, "review-round", rnd)
        before = None
        if pend and pend.get("round") == rnd + 1 and rnd < rounds:   # the review of this round was finished; its fix was interrupted
            text = pend.get("text", ""); verdict = tuple(pend.get("verdict", (1, 0, 0))); before = pend.get("before"); last_review = text
            blocking, high, owner_dec = verdict
        else:
            texts = []; verdicts = []; seat_ok = False
            rsha = ("dirty:" if is_dirty(wt) else "") + git(wt, "rev-parse", "HEAD").stdout.strip()
            sset(id, "reviewed-sha", rsha)   # rev-bq-04 bq1-002 (c)
            rev_runners = reviewers_for(it, runner)
            done_ri = []
            for ri in review_order(rev_runners):   # queue-03 F2: reviewers whose pool is not paused go first; a paused one waits last
                rev_runner = rev_runners[ri]; done_ri.append(ri)
                tag0 = f"review{rnd}" + ("" if ri == 0 else f"-r{ri+1}")
                saved = saved_review(id, rnd, rsha, ri, rev_runner["key"])
                if saved:   # queue-02: this reviewer already reviewed this head in this round before the restart: not paid twice
                    v = tuple(saved["verdict"]); text = str(saved.get("text", ""))
                    log(f"{id}: review round {rnd} reviewer {ri+1} ({rev_runner['key']}) kept from before the restart: {saved.get('file')}")
                    if saved.get("seat"): seat_ok = True
                    if not saved.get("posted"):   # the restart came between writing the file and posting it
                        rf = P(saved["file"]) if saved.get("file") else ""
                        if rf and os.path.isfile(rf):
                            posted = post_agent_text(id, pr, rf, [P("logs", id, t + x) for t in saved.get("tags", []) for x in (".json", ".err")])
                            save_verdict(id, rnd, rsha, ri, dict(saved, posted=True if posted else "withheld"))
                    texts.append(f"## Reviewer {ri+1}: {saved.get('model') or rev_runner['model']}\n\n{text}"); verdicts.append(v)
                    continue
                v = None; text = ""; rtags = []
                for attempt in range(2):  # one retry if the verdict line is missing
                    setstatus(id, ("reviewing" if rnd == 0 else f"re-review-{rnd}") + ("" if ri == 0 else f" ({rev_runner['key']})"))
                    prompt = rev_t + f"\n\nReview round: {rnd}.\n\n---\n\n# ITEM PROMPT (what was asked)\n\n" + item_prompt
                    rtags.append(tag0 + ("" if attempt == 0 else "b"))
                    ok, text = run_agent(id, "review", rev_runner, wt, prompt, rtags[-1], resume_note)
                    v = parse_review(text) if ok else None
                    if v: break
                seat = bool(v and fable_seat_counts(LAST_EFF.get(id) or {}))
                if seat: seat_ok = True   # bq7-005: this review filled the M10 Fable seat
                os.makedirs(REVIEWS, exist_ok=True)
                rf = new_review_file(id, rnd, ri)   # queue-02: never overwrites an earlier reviews/<id>.roundN*.md
                hdr = (f"**Fresh-session review, round {rnd}" + ("" if len(rev_runners) == 1 else f", reviewer {ri+1} of {len(rev_runners)}") +
                       f"** by `{(LAST_EFF.get(id) or rev_runner)['model']}` ({effective_effort(LAST_EFF.get(id) or rev_runner)})" +   # queue-03 F7: the effort that ran
                       ({"fable": " **running as the Fable-limit fallback (owner 8 Dec 11:51)**", "fable-pace": " **running on Opus because Fable is paced (owner 9 Dec M11)**"}.get((LAST_EFF.get(id) or {}).get("fallback"), "")) +
                       f" of an item implemented by `{runner['key']}`. "
                       "Same-model or cross-model AI review is not an independent or human audit.\n\n")
                with open(rf, "x") as f: f.write(hdr + (text if v else (text or "(no review output)") + "\n\nREVIEW OUTPUT UNPARSABLE"))
                entry = {"key": rev_runner["key"], "model": rev_runner["model"], "verdict": list(v) if v else None, "text": text,
                         "file": relhome(rf), "tags": rtags, "seat": seat, "posted": False, "at": now_s()}
                if v: save_verdict(id, rnd, rsha, ri, entry)   # recorded before posting, so a restart neither re-runs nor re-writes it
                # queue-08: a review whose file or transcript had a secret-shaped hit is never posted to GitHub
                posted = post_agent_text(id, pr, rf, [P("logs", id, t + x) for t in rtags for x in (".json", ".err")])
                if v: save_verdict(id, rnd, rsha, ri, dict(entry, posted=True if posted else "withheld"))
                texts.append(f"## Reviewer {ri+1}: {rev_runner['model']}\n\n{text}"); verdicts.append(v)
            texts = [t for _, t in sorted(zip(done_ri, texts))]   # back in reviewer order for the fix prompt
            text = "\n\n".join(texts) if len(texts) > 1 else (texts[0].split("\n\n", 1)[1] if texts else ""); last_review = text
            if any(v is None for v in verdicts):
                setstatus(id, "done-blocked", "review output unparsable; PR left draft for a human"); return
            verdict = tuple(sum(v[k] for v in verdicts) for k in range(3))  # combined: every reviewer must be clean
            blocking, high, owner_dec = verdict
            if blocking == 0 and high == 0 and owner_dec == 0:
                if seat_ok and re.fullmatch(r"[0-9a-f]{40}", rsha): sset(id, "fable-reviewed-sha", rsha)   # read by the label step (bq7-005)
                setstatus(id, "done", f"clean after review round {rnd}"); return
            if blocking == 0 and owner_dec > 0:  # only Charlie can clear these; a fix round cannot (glitch 2026-12-08: rf-venue-quotes burned 2 rounds)
                setstatus(id, "done-blocked", f"needs Charlie's decision on {owner_dec} item(s) (scope/gate/waiver; see the round-{rnd} review comment); no fix round run"
                          + (f"; residual-high={high}" if high else "")); return
            if rnd == rounds: break
        pend = None
        if rnd + 1 > rounds or fix_rounds_used(id) > rnd + 1:   # queue-02: never past the per-item cap (cannot happen after the floor above; fail closed)
            setstatus(id, "done-blocked", f"fix-round cap reached ({fix_rounds_used(id)} of {rounds} used); review still blocking (blocking={blocking} high={high} owner-decision={owner_dec}); PR left draft"); return
        setstatus(id, f"fix-{rnd+1}"); log(f"{id}: fix round {rnd+1} of {rounds} (blocking={blocking} high={high})")
        fprompt = fix_t + f"\n\nFix round {rnd+1} of {rounds}.\n\n{FIX_BATCH_NOTE}\n\n# REVIEW FINDINGS TO FIX\n\n{text}\n\n---\n\n# ITEM PROMPT\n\n{item_prompt}"
        if before is None: before = commits_ahead(wt, base)
        # fix-pending first, then the count: a restart in between finds the record and finishes this same fix round
        tmp = P("state", id, "fix-pending.json.tmp")
        with open(tmp, "w") as f: json.dump({"round": rnd + 1, "verdict": list(verdict), "before": before, "text": text}, f)
        os.replace(tmp, P("state", id, "fix-pending.json"))
        if fix_rounds_used(id) < rnd + 1: sset(id, "fix-rounds", rnd + 1)
        ok, ftext = run_agent(id, "fix", runner, wt, fprompt, f"fix{rnd+1}", resume_note)
        if not ok and commits_ahead(wt, base) == before:
            setstatus(id, "done-blocked", f"fix round {rnd+1} failed: {ftext[:120]}"); return
        if not push(it, wt, branch):
            setstatus(id, "done-blocked" if sget(id, "merge-main-held") else "failed", sget(id, "merge-main-held") or "push failed after fix"); return
        sset(id, "review-round", rnd + 1); sdel(id, "fix-pending.json")   # round first: a restart in between re-reviews, it does not re-fix
    setstatus(id, "done-blocked", f"review still blocking after {rounds} fix rounds (blocking={verdict[0]} high={verdict[1]} owner-decision={verdict[2]}); PR left draft")

# ---------- merge signals (labels + ready) for Charlie (owner 2026-12-08 10:35) ----------
# ready-to-merge (green): item status done (clean review) -> PR marked ready + label
# needs-attention (red): done-blocked / failed with a PR -> label + one short PR comment
# in-progress (grey): item has a PR and is still working (or queued again after an interruption)
MERGE_LABELS = {
    "ready-to-merge": ("0E8A16", "Charlie: merge this (clean review, or approved by an owner decision)"),
    "needs-owner-decision": ("B60205", "Charlie: answer the question in the queue comment. Do not merge yet"),
    "in-progress": ("FBCA04", "Agents are working on it. Nothing for Charlie to do"),
    "needs-attention": ("D93F0B", "Blocked or failed: T3 or an agent must fix it. Nothing for Charlie to do; do not merge"),
    "on-hold": ("6E7781", "Parked on purpose (waits on another PR, or kept for history). Do not merge"),
}
OWNER_NOTE_RE = re.compile(r"needs Charlie's decision|owner-decision=[1-9]")  # any open owner item, also after fix rounds (rev-bq-02 bq1-001)
def merge_signal_for(st, note=""):
    if st == "done": return "ready-to-merge"
    if st == "done-blocked" and OWNER_NOTE_RE.search(note or ""): return "needs-owner-decision"
    if st in ("done-blocked", "failed"): return "needs-attention"
    return "in-progress"
def pr_info(url):
    r = sh(["gh", "pr", "view", url, "--json", "state,isDraft,labels,headRefOid"], timeout=60)
    if r.returncode != 0: return None
    try: return json.loads(r.stdout)
    except Exception: return None
GATE_FAILED_RE = re.compile(r"^\S+Z failed: (.+)$", re.M)
PROT_FAIL_RE = re.compile(r"protected regions check failed: (.*)")
def gate_error_lines(text):
    """The protected-regions gate's error lines in a CI job log (one error per line, timestamps stripped)."""
    out, on = [], False
    for raw in (text or "").splitlines():
        ln = re.sub(r"^\S+Z ", "", raw).rstrip()
        m = PROT_FAIL_RE.search(ln)
        if m: on = True; ln = m.group(1)
        elif not on: continue
        if not ln.strip() or ln.startswith("##["): on = False; continue
        out.append(ln.strip())
    return sorted(set(out))
def unknown_red_lines(gate, text):
    """Owner 9 Dec P12 / rev-bq-04 bq4-002: a PR whose protected-regions output shows a line the trunk does not is blocking.
    settings.known_trunk_red_lines = {gate: [exact trunk lines]}. No list, or no readable line, fails closed."""
    if gate != "protected-regions": return []
    known = set(SETTINGS.get("known_trunk_red_lines", {}).get(gate, []))
    lines = gate_error_lines(text)
    if not lines: return [f"{gate}: no error lines found in the log to compare with the trunk"]
    return [f"{gate}: new red line not on the trunk: {l[:160]}" for l in lines if l not in known]
def check_run_id(c):
    m = re.search(r"/actions/runs/(\d+)", c.get("link") or ""); return m.group(1) if m else ""
def cancel_superseded(c, checks):
    """t265: a cancelled check that a NEWER run of the same workflow replaced on the same head: another check of the same name
    and workflow whose run id is higher (GitHub run ids grow with time) and whose result is pass or fail (a full-ci run replacing
    the light run its label cancelled, or the run of a push that superseded a pending one). Not a twin: an older run, a skipped or
    pending check, another workflow (rev-bq-pr17 B1: an older pass, or a light run's idle leg, must never hide a newer cancel or a
    job that hit its time limit). A cancel with no such twin, or with no run id to tell the runs apart, is still a cancel. A
    pending twin leaves the whole read inconclusive before this is asked (ci_unexpected_failures)."""
    rid = check_run_id(c)
    if c.get("bucket") != "cancel" or not rid: return False
    for o in checks:
        oid = check_run_id(o)
        if (o is not c and o.get("name") == c.get("name") and o.get("workflow") == c.get("workflow") and o.get("bucket") in ("pass", "fail")
                and oid and int(oid) > int(rid)): return True
    return False
def ci_unexpected_failures(id, url, head, labels=None):
    """Failed CI gates on the PR head other than the trunk's known red ones (settings known_trunk_red_gates) and the gates the
    owner waived for this item (owner_waived_gates).
    [] = CI fine; None = no conclusive result yet (no checks, one pending, a gh error, no head, or the later gates still being verified).
    Cached per head commit (and waiver set) only when conclusive. 9 Dec 2026: #57 was labeled ready-to-merge while gate 11 failed on its commits.
    rev-bq-03 bq3-002: pending/empty/gh-error never count as green; a cancelled check needs attention (not cached).
    rev-bq-03 bq3-001: check-all stops at the first red gate, so a known red gate hides every later one; the later gates are
    then run locally at the same head (verify_later_gates) and must pass.
    queue-23 (owner t183u, 10 Dec 2026): a waived gate is masked the same way (so the later gates must still pass), but only on a
    plain job failure (state FAILURE) that names it; a job with no gate name, a cancel, a timeout or a runner error is never waived."""
    if not head: return None   # queue-23: no head to read CI on is inconclusive, never green
    waived = owner_waived_gates(id)
    key = f"ci-{head[:12]}" + waiver_tag(waived) + ci_full_tag(id, head) + ("-fci" if labels and "full-ci" in labels else "")   # t265: a label change drops the cached answer; queue-30 t252 M1: a light-run answer never stands for the full run
    cached = sget(id, key)
    if cached is not None: return [x for x in cached.split("|") if x]
    r = sh(["gh", "pr", "checks", url, "--json", "name,bucket,link,state,workflow"], timeout=60)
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
        m = re.search(r"github\.com/([^/]+/[^/]+)/actions/runs/\d+/job/(\d+)", link)
        names = []
        if m:
            lg = sh(["gh", "api", "--allow-escape-sequences", f"repos/{m.group(1)}/actions/jobs/{m.group(2)}/logs"], timeout=120)
            if lg.returncode != 0: return None   # log not readable now: inconclusive, try again later
            names = [n.strip() for x in GATE_FAILED_RE.findall(lg.stdout or "") for n in x.split(",") if n.strip()]
        wv = waived if c.get("state") == "FAILURE" else set()   # queue-23: a timed-out, errored or startup-failed job is never waived
        unknown = [n for n in names if n not in known and n not in wv]
        newlines = [x for n in names if n in known and n not in wv for x in unknown_red_lines(n, lg.stdout)] if m else []
        if newlines: bad += [f"{c['name']}: {x}" for x in newlines] + [f"{c['name']}: {n}" for n in unknown]; continue
        if names and not unknown: masked += names; jobs.append(sorted(set(names)))
        bad += [f"{c['name']}: {n}" for n in unknown] if names else [c["name"]]
    bad = sorted(set(bad))
    if not bad and masked:
        # queue-23: with waivers, failed jobs can stop at different masked gates; then each job's own stop counts (later_gates_from)
        later = verify_later_gates(id, head, sorted(set(masked)), jobs if len({tuple(j) for j in jobs}) > 1 else None)
        if later is None: return None
        bad = later
    if not transient: sset(id, key, "|".join(bad))
    return bad
def rerun_failed_once(id, rid, slug, head, name=""):
    """queue-30 task 3: `gh run rerun --failed` only for a run on the current PR head (its headSha read with `gh run view`, never
    gh api), at most once per run id (state/<id>/ci-rerun-<run id>), never for a superseded head. True when a re-run was started,
    False when the run is not re-run (already re-run once, or a superseded head), None when the run's head is unknown right now
    (inconclusive: the CI read waits and asks again at the next label sync)."""
    if sget(id, f"ci-rerun-{rid}"): return False
    v = sh(["gh", "run", "view", rid, "-R", slug, "--json", "headSha,status"], timeout=60)
    try: run_head = json.loads(v.stdout or "{}").get("headSha") or "" if v.returncode == 0 else ""
    except Exception: run_head = ""
    if not run_head: return None   # unknown head: not re-run now, not counted as red either
    if run_head != head:
        sset(id, f"ci-rerun-{rid}", f"not re-run: run is on {run_head[:8]}, the PR head is {head[:8]} (superseded head) {now_s()}")
        log(f"{id}: CI run {rid} failed on the superseded head {run_head[:8]} (PR head {head[:8]}); not re-run (queue-30)"); return False
    rr = sh(["gh", "run", "rerun", rid, "--failed", "-R", slug], timeout=60)
    sset(id, f"ci-rerun-{rid}", now_s())
    log(f"{id}: CI check '{name}' failed in run {rid} but passed in another run; re-ran the failed jobs once on head {head[:8]} ({'ok' if rr.returncode == 0 else 'rerun failed'})")
    return True
_verify = {}
NODE24 = "/usr/local/lib/bark-node24/bin/node"   # copy of CI's Node 24 tool (bark-recon CI runs Node 22 and 24); /srv is hidden in the sandbox
def later_gates_cmd(nxt, base, node24_dir):
    """rev-bq-05 / bq4-003 (b)(c): the later gates as CI would run them: the PR base as BARK_COMMIT_SCOPE_BASE and a pull_request
    event file (openapi.mjs compares the whole PR range), on Node 22 and then Node 24. Each leg prints a marker line first."""
    q = json.dumps(nxt)
    return (f'ev="${{TMPDIR:-/tmp}}/bq-later-event.json"; printf \'{{"pull_request":{{"base":{{"sha":"%s"}}}}}}\' {base} > "$ev" && '
            f'export GITHUB_EVENT_PATH="$ev" BARK_COMMIT_SCOPE_BASE={base} CI=true && '
            f'(git cat-file -e {base}^{{commit}} 2>/dev/null || git fetch -q origin) && '
            f'node scripts/lockfile-check.mjs && npm ci --no-audit --no-fund && npm run build && '
            f'echo "=== later gates on node 22 ===" && node scripts/check-all.mjs --from {q} && '
            f'echo "=== later gates on node 24 ===" && PATH={node24_dir}:$PATH node scripts/check-all.mjs --from {q}')
def later_gates_failures(o, rc, nxt):
    """Failures per Node leg from the later-gates output (marker lines split the legs)."""
    if rc == 0: return ""
    leg, out = "setup", []
    for ln in (o or "").splitlines():
        m = re.match(r"^=== later gates on node (\d+) ===$", ln.strip())
        if m: leg = f"node {m.group(1)}"; continue
        f = re.match(r"^failed: (.+)$", ln.strip())
        if f: out.append(f"local check-all --from {nxt} ({leg}): {f.group(1)}")
    return "|".join(out) or f"local check-all --from {nxt} ({leg}): setup or run failed rc={rc}"
def later_gates_from(order, stopped_at, jobs=None):
    """The gate the local later-gates run starts at: "" when no gate follows, None when the stop cannot be placed in `order`.
    check-all stops at its first red gate, so on a failed job every gate after its stop is unverified. One failed job, or jobs that
    all stopped at the same gates: after the last masked gate (bq3-001). queue-23: owner waivers can make failed jobs stop at
    different masked gates (`jobs`, one name list per job); then the run starts after the earliest job's stop, so no job's
    unverified gates are skipped, even if that re-runs a masked gate (a failure there blocks: fail closed)."""
    idx = [order.index(g) for g in stopped_at if g in order]
    if not idx: return None
    stop = max(idx)
    for j in jobs or []:
        ji = [order.index(g) for g in j if g in order]
        if not ji: return None
        stop = min(stop, max(ji))
    return order[stop + 1] if stop + 1 < len(order) else ""
def verify_later_gates(id, head, stopped_at, jobs=None):
    """CI stopped at a known red (or owner-waived) gate: run `check-all.mjs --from <next gate>` in the item worktree at the same head,
    one at a time, in the background. `jobs`: the masked names per failed job when they differ (later_gates_from).
    Returns None while running or not possible yet, else the list of failures ([] = all later gates pass)."""
    key = f"later-gates-{head[:12]}"
    res = sget(id, key)
    if res is not None: return [x for x in res.split("|") if x]
    if not _IS_RUNNER[0] or any(t.is_alive() for t in _verify.values()): return None   # only the runner process runs it (not `bqueue labels`)
    wt = sget(id, "wt-started") or next((x["adopt"].split("|", 1)[0] for x in parse_tsv(QUEUE_TSV) if x["id"] == id and x["adopt"] not in ("-", "")), "")
    if not wt or not os.path.isdir(wt): return ["later gates not verified: no worktree for this item (run check-all --from by hand)"]
    if git(wt, "rev-parse", "HEAD").stdout.strip() != head or is_dirty(wt): return None
    untracked = git(wt, "status", "--porcelain", "--untracked-files=normal").stdout.strip()
    if untracked: return [f"later gates not verified: untracked files in the item worktree ({untracked.splitlines()[0][3:80]}); CI would not see them (bq4-003)"]
    try: order = re.findall(r'^\s*\["([^"]+)",\s*\[', open(os.path.join(wt, "scripts", "check-all.mjs"), encoding="utf-8").read(), re.M)
    except Exception: return ["later gates not verified: scripts/check-all.mjs not readable"]
    nxt = later_gates_from(order, stopped_at, jobs)
    if nxt is None: return [f"later gates not verified: {', '.join(stopped_at)} not in check-all.mjs"]
    if not nxt: sset(id, key, ""); return []
    if not os.access(NODE24, os.X_OK): return [f"later gates not verified: Node 24 not found at {NODE24} (bq4-003)"]
    url = sget(id, "pr") or ""
    br = sh(["gh", "pr", "view", url, "--json", "baseRefOid", "-q", ".baseRefOid"], timeout=60) if url else None
    base = (br.stdout.strip() if br and br.returncode == 0 else "")
    if not re.fullmatch(r"[0-9a-f]{40}", base): return None   # PR base unknown right now: inconclusive, try again later
    # rev-bq-06 bq4-003 guard (ii) / bq6-002: CI tests GitHub's merge of the head into its base, this run tests the head. They are the
    # same tree only when the head already contains its base; otherwise no local pass. Conclusive: the CI step keeps it for this
    # head, so the PR stays needs-attention until the branch is updated (a new head).
    if git(wt, "cat-file", "-e", base + "^{commit}").returncode != 0: git(wt, "fetch", "-q", "origin")
    anc = git(wt, "merge-base", "--is-ancestor", base, head).returncode
    if anc == 1: return [f"later gates not verified: head {head[:8]} does not contain its PR base {base[:8]}; update the branch (bq4-003)"]
    if anc != 0: return None   # base commit not readable here yet: inconclusive, try again later
    def work():
        log(f"{id}: CI stopped at the known red gate ({', '.join(stopped_at)}); running the later gates locally from '{nxt}' at {head[:8]} on Node 22 and 24 with PR base {base[:8]} (bq3-001, bq4-003)")
        tmp = f"/tmp/bq-{id}"; os.makedirs(tmp, exist_ok=True)
        cmd = later_gates_cmd(nxt, base, os.path.dirname(NODE24))
        out = ""
        try:
            sandboxed = in_agent_root(wt)
            if sandboxed: pr = subprocess.Popen(sandbox_cmd(id, wt, ["bash", "-c", "export CI=true; " + cmd], "bqv"), cwd="/", stdin=subprocess.DEVNULL,
                                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            else: pr = subprocess.Popen(["bash", "-c", cmd], cwd=wt, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        start_new_session=True, env=dict(os.environ, TMPDIR=tmp, CI="true"))
            try: o, _ = pr.communicate(timeout=SETTINGS.get("later_gates_timeout_s", 5400))
            except subprocess.TimeoutExpired:
                if sandboxed: stop_unit(f"bqv-{id}")
                else: kill_group(pr.pid)
                pr.communicate(); out = f"local check-all --from {nxt}: timed out"
            else:
                out = scrub(later_gates_failures(o, pr.returncode, nxt))   # queue-08: these lines reach the item note and its PR comment
                lg = P("logs", id, f"later-gates-{head[:12]}.log")
                try: open(lg, "w").write((o or "")[-200000:])
                except Exception: pass
                if secret_sweep(id, [lg]): secret_block_if_hit(id)   # queue-08: this log is written after the item ended
        except Exception as e: out = f"local check-all --from {nxt}: {e}"
        # rev-bq-06 bq4-003 guard (i): the worktree must still be exactly `head`, clean, with no untracked files, after the run;
        # otherwise the result is about some other tree and is discarded (the next label sync checks again)
        now_head = git(wt, "rev-parse", "HEAD").stdout.strip()
        changed = now_head != head or is_dirty(wt) or bool(git(wt, "status", "--porcelain", "--untracked-files=normal").stdout.strip())
        if changed:
            log(f"{id}: later gates at {head[:8]}: the worktree changed during the run (HEAD now {now_head[:8]}, or files changed); result discarded (bq4-003)")
            return
        sset(id, key, out)
        log(f"{id}: later gates from '{nxt}' at {head[:8]}: {'all pass' if not out else out[:200]}")
    th = threading.Thread(target=work, daemon=True); _verify[id] = th; th.start()
    return None

# ---------- trunk baseline (queue-10, T3 server audit 9 Dec 2026 15:15: CPU is the queue's limit) ----------
# Every bark-recon reviewer used to run the protected-regions check and `check-all --from audit-status` on origin/<base> in a
# throwaway clone, and every one got the same result for the same trunk commit. The runner now runs them once per trunk SHA,
# in the bark-agent sandbox (unit bqv-baseline-<repo>, one at a time), and publishes the output read-only for agents under
# <root>/<repo>/<sha>/: protected.txt, check-from-audit-status.txt, exit-codes.json, and `done` written last. A folder without
# `done` is never complete. templates/review.md point 4 reads it when `done` exists and otherwise falls back to the old way.
# Off switch: settings trunk_baseline.enabled = false (HOWTO "Trunk baseline").
# Default repo: BLOOM (t226, 11 Dec 2026: BLOOM main is the single trunk; bark-recon is read-only and takes no new items).
TB_ROOT = "/srv/bark-queue/baseline"
TB_SETUP = "npm ci --no-audit --no-fund && npm run build"
TB_CHECKS = (("protected", "protected.txt", "node scripts/check-protected.mjs"),
             ("check-from-audit-status", "check-from-audit-status.txt", "node scripts/check-all.mjs --from audit-status"))
TB_SHA_RE = re.compile(r"[0-9a-f]{40}")
def tb_pinned(cmd, sha):
    """queue-10b (review finding round 2 r2 of queue-10): every baseline step runs with BARK_BASE_REF and BARK_COMMIT_SCOPE_BASE
    pinned to the trunk SHA itself. Without them check-protected.mjs and base-ref.mjs fall back to origin/main, a ref in the shared
    agent clone that the baseline no longer fetches (tb_ref) and that every agent sandbox can move. The reviewer's fallback clones
    origin/<base> fresh, so there origin/main is exactly that SHA: pinning to the SHA computes the cached result the same way."""
    if not TB_SHA_RE.fullmatch(str(sha)): raise ValueError(f"bad trunk baseline SHA {sha!r}")
    return f"export BARK_BASE_REF={sha} BARK_COMMIT_SCOPE_BASE={sha}; {cmd}"
TB_REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
def tb_cfg():
    """settings.trunk_baseline with its defaults. Only false (or 0, "false", "off", "no") switches it off."""
    c = SETTINGS.get("trunk_baseline")
    c = c if isinstance(c, dict) else {}
    def num(k, d):
        try: return max(1, int(c.get(k, d)))
        except Exception: return d
    return {"enabled": c.get("enabled", True) not in (False, 0, "false", "off", "no"),
            "repos": [r for r in (c.get("repos") if isinstance(c.get("repos"), list) else ["BLOOM"]) if isinstance(r, str)],
            "root": str(c.get("root") or TB_ROOT), "keep": num("keep", 20), "poll_seconds": num("poll_seconds", SETTINGS.get("gh_poll_seconds", 120)),
            "timeout_s": num("timeout_s", SETTINGS.get("later_gates_timeout_s", 5400)), "max_attempts": num("max_attempts", 2),
            "setup": str(c.get("setup") or TB_SETUP)}
def tb_dir(repo, sha, root=None):
    """<root>/<repo>/<sha>. Refuses anything that is not a plain repo name and a full 40-hex SHA, so no path can leave the root."""
    if not TB_REPO_RE.fullmatch(str(repo)) or not TB_SHA_RE.fullmatch(str(sha)): raise ValueError(f"bad trunk baseline key {repo!r} {sha!r}")
    return os.path.join(root or tb_cfg()["root"], repo, sha)
def tb_ready(repo, sha, root=None):
    try: return os.path.isfile(os.path.join(tb_dir(repo, sha, root), "done"))
    except ValueError: return False
def tb_repo_path(repo):
    """The bark-agent clone the baseline worktree is made from (the same one items use); cloned like prepare_wt when missing."""
    rpath = agent_repo_path(repo)
    if not os.path.isdir(os.path.join(rpath, ".git")):
        r = sh(agent_git_cmd(["clone", "-q", f"https://github.com/{REPOS[repo]['slug']}.git", rpath]), cwd="/")
        if r.returncode != 0: raise RuntimeError("agent clone failed: " + r.stderr.strip()[-300:])
    return rpath
def tb_worktree(repo):
    """Inside the baseline unit's own private tmp (bark-agent, mode 700; bound as /tmp only into bqv-baseline-<repo>), never under
    the shared wt/ that every agent sandbox mounts read-write, so no other lane can change the trunk tree during the run. The refs
    live in the shared clone; the base the checks compare against is pinned to the SHA by environment variable (tb_pinned)."""
    return f"{agent_tmpdir('baseline-' + repo)}/wt"
def tb_sandbox_path(repo, wt):
    """The path the sandbox sees for a host path inside the unit's tmp (its tmp is mounted at /tmp)."""
    tdir = agent_tmpdir(f"baseline-{repo}")
    return "/tmp" + wt[len(tdir):] if wt == tdir or wt.startswith(tdir + "/") else wt
def tb_ref(trunk):
    """The ref only the baseline fetches into. Review finding (round 1): fetching into refs/remotes/origin/<trunk> raced the
    `git fetch origin <base>` every item start runs in the same clone (prepare_wt; "cannot lock ref" failed the item) and moved
    origin/<trunk> under live reviewers; nothing else in the runner writes refs/bark-baseline/."""
    return f"refs/bark-baseline/{trunk}"
def tb_trunk_sha(repo):
    """Fetch the repo's trunk into the agent clone's private baseline ref (tb_ref; refs/remotes/ and FETCH_HEAD are left alone)
    and return its SHA ("" when it cannot be read; raises when the fetch fails). `--refmap=` is needed as well: without it git also
    updates refs/remotes/origin/<trunk> through the configured fetch refspec (the "opportunistic" update), and the race stays."""
    trunk = REPOS[repo]["trunk"]; rpath = tb_repo_path(repo)
    f = git(rpath, "fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin", f"+refs/heads/{trunk}:{tb_ref(trunk)}")
    if f.returncode != 0: raise RuntimeError(f"git fetch origin {trunk} failed: {' '.join(f.stderr.split())[:200] or 'rc ' + str(f.returncode)}")
    sha = git(rpath, "rev-parse", "--verify", "-q", f"{tb_ref(trunk)}^{{commit}}").stdout.strip()
    return sha if TB_SHA_RE.fullmatch(sha) else ""
def _tb_write(d, name, text):
    """One published file: written beside, then renamed in, mode 0644 (agents read it; only the runner can write it)."""
    tmp = os.path.join(d, f".{name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f: f.write(text)
    os.chmod(tmp, 0o644); os.replace(tmp, os.path.join(d, name))
def tb_publish(repo, sha, outputs, codes, root=None):
    """Publish one baseline: any leftover folder for this SHA (an interrupted run; it has no `done`) is removed first, then the
    output files and exit-codes.json are written, and `done` last, so a reader that sees `done` sees every other file complete."""
    d = tb_dir(repo, sha, root); parent = os.path.dirname(d)
    os.makedirs(parent, exist_ok=True); os.chmod(parent, 0o755)
    if os.path.islink(d): os.unlink(d)
    elif os.path.lexists(d): shutil.rmtree(d)
    os.makedirs(d); os.chmod(d, 0o755)
    for name, text in outputs.items(): _tb_write(d, name, text)
    _tb_write(d, "exit-codes.json", json.dumps(codes, indent=2, sort_keys=True) + "\n")
    _tb_write(d, "done", f"{sha}\n{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}\n")
    return d
def tb_prune(repo, root=None, keep=None):
    """Keep the newest `keep` (settings trunk_baseline.keep, 20) SHA folders of the repo, newest by the time of `done` (the folder's
    own time when it has none); remove the rest. Only 40-hex folder names are ever removed. Returns the removed SHAs."""
    base = os.path.join(root or tb_cfg()["root"], repo)
    keep = keep or tb_cfg()["keep"]
    if not TB_REPO_RE.fullmatch(str(repo)) or not os.path.isdir(base) or os.path.islink(base): return []
    def when(s):
        try: return os.path.getmtime(os.path.join(base, s, "done"))
        except OSError:
            try: return os.lstat(os.path.join(base, s)).st_mtime
            except OSError: return 0
    shas = sorted((s for s in os.listdir(base) if TB_SHA_RE.fullmatch(s)), key=lambda s: (when(s), s), reverse=True)
    gone = []
    for s in shas[keep:]:
        p = os.path.join(base, s)
        try:
            if os.path.islink(p) or not os.path.isdir(p): os.unlink(p)
            else: shutil.rmtree(p)
            gone.append(s)
        except OSError as e: log(f"trunk baseline {repo}: could not remove {s[:12]}: {str(e)[:120]}")
    return gone
def tb_run_step(repo, wt, cmd, timeout):
    """One command in the baseline worktree as bark-agent in the sandbox (like verify_later_gates' bqv unit). (rc, stdout, stderr);
    rc 124 on a timeout."""
    id = f"baseline-{repo}"
    full = sandbox_cmd(id, tb_sandbox_path(repo, wt), ["bash", "-c", cmd], "bqv")
    cpus = agent_cpus(id)
    if cpus: full = full[:full.index("--")] + ["-p", f"CPUAffinity={cpus.replace(',', ' ')}"] + full[full.index("--"):]
    p = subprocess.Popen(full, cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    try: o, e = p.communicate(timeout=timeout); return p.returncode, o or "", e or ""
    except subprocess.TimeoutExpired:
        stop_unit(f"bqv-{id}")
        try: o, e = p.communicate(timeout=60)
        except Exception: o, e = "", ""
        return 124, o or "", (e or "") + f"\n(timed out after {timeout} s)\n"
def tb_output(repo, sha, cmd, rc, out, err):
    return (f"# bark-queue trunk baseline (queue-10): {repo} at {sha}\n# command: {cmd}\n# base: BARK_BASE_REF={sha} BARK_COMMIT_SCOPE_BASE={sha}\n# exit code: {rc}\n"
            f"# --- stdout ---\n{out}{'' if not out or out.endswith(chr(10)) else chr(10)}# --- stderr ---\n{err}")
def tb_compute(repo, sha):
    """Make a fresh worktree at `sha`, run the setup and the two trunk checks in it, and publish. Returns "published",
    "setup-failed", "timeout", "moved" (HEAD changed during the run) or "withheld" (a secret-shaped span in the output: nothing is
    published, the reviewers fall back to running the trunk checks themselves), or "changed" (a tracked or untracked, not ignored,
    file differs from the commit after the run: nothing is published, like verify_later_gates' bq4-003 guard (i))."""
    c = tb_cfg(); rpath = tb_repo_path(repo); wt = tb_worktree(repo); tdir = agent_tmpdir(f"baseline-{repo}")
    private = wt.startswith(tdir + "/")
    if private:   # the unit's own tmp (bark-agent, 700): the runner (bark) cannot look inside, so everything there runs as bark-agent
        subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, tdir], cwd="/", capture_output=True)
    git(rpath, "worktree", "remove", "--force", wt)   # the previous SHA's worktree (rc ignored when there is none)
    if private: subprocess.run(["sudo", "-n", "-u", AGENT_USER, "rm", "-rf", "--", wt], cwd="/", capture_output=True)   # a leftover git does not know
    elif os.path.lexists(wt): raise RuntimeError(f"could not remove the old baseline worktree {wt}")
    git(rpath, "worktree", "prune")
    git(rpath, "worktree", "add", "-q", "--detach", wt, sha, check=True)   # refuses a folder that is still there and not empty
    if git(wt, "rev-parse", "HEAD").stdout.strip() != sha: raise RuntimeError(f"baseline worktree {wt} is not at {sha[:12]}")
    started = time.time()
    log(f"trunk baseline {repo}: running the trunk checks once at {sha[:12]} (setup, check-protected, check-all --from audit-status; queue-10)")
    codes = {"repo": repo, "sha": sha, "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
             "commands": {"setup": c["setup"], **{k: cmd for k, _, cmd in TB_CHECKS}},
             "base": {"BARK_BASE_REF": sha, "BARK_COMMIT_SCOPE_BASE": sha}}
    rc, o, e = tb_run_step(repo, wt, tb_pinned(c["setup"], sha), c["timeout_s"])
    codes["setup"] = rc
    if rc != 0:
        log(f"trunk baseline {repo} at {sha[:12]}: setup failed rc={rc}: {scrub(' '.join((e or o).split())[-300:])}; reviewers fall back to running the trunk checks")
        return "timeout" if rc == 124 else "setup-failed"
    outputs = {}
    for key, fname, cmd in TB_CHECKS:
        rc, o, e = tb_run_step(repo, wt, tb_pinned(cmd, sha), c["timeout_s"])
        if rc == 124:
            log(f"trunk baseline {repo} at {sha[:12]}: {cmd} timed out; nothing published"); return "timeout"
        codes[key] = rc; outputs[fname] = tb_output(repo, sha, cmd, rc, o, e)
    if git(wt, "rev-parse", "HEAD").stdout.strip() != sha:
        log(f"trunk baseline {repo}: the worktree left {sha[:12]} during the run; result discarded"); return "moved"
    st = git(wt, "status", "--porcelain", "--untracked-files=normal")
    changed = [x[3:] for x in st.stdout.splitlines() if x.strip()]
    if st.returncode != 0 or changed:   # review finding (round 0): a result from a tree that is not the trunk commit is never published
        why = f"git status rc={st.returncode}" if st.returncode != 0 else f"{len(changed)} changed or untracked file(s), first {changed[0][:80]}"
        log(f"trunk baseline {repo} at {sha[:12]}: the tree changed during the run ({scrub(why)}); nothing published, reviewers fall back"); return "changed"
    codes["finished"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    codes["seconds"] = int(time.time() - started)
    # queue-08: agents read these files; a secret-shaped span (a false hit included) means nothing is published for this SHA
    kinds = sorted({k for t in outputs.values() for k in ss_redact(t)[1]})
    if kinds:
        log(f"trunk baseline {repo} at {sha[:12]}: secret-shaped output ({', '.join(kinds)}; the value is not logged); not published, reviewers fall back"); return "withheld"
    tb_publish(repo, sha, outputs, codes)
    log(f"trunk baseline {repo} at {sha[:12]}: published (protected rc={codes['protected']}, check-all --from audit-status rc={codes['check-from-audit-status']}, {codes['seconds']} s)")
    return "published"
_tb = {"thread": None, "last": 0.0, "tries": {}, "err": {}}
def trunk_baseline_pass():
    """One pass over the configured repos: fetch the trunk, compute the baseline for a SHA not done yet (at most max_attempts runs
    per SHA per runner process), prune old SHAs. Runs in the single baseline thread, never in parallel with itself."""
    c = tb_cfg()
    for repo in c["repos"]:
        if repo not in REPOS or not TB_REPO_RE.fullmatch(repo): continue
        try:
            sha = tb_trunk_sha(repo)
            _tb["err"].pop(repo, None)
            if sha and not tb_ready(repo, sha) and _tb["tries"].get((repo, sha), 0) < c["max_attempts"]:
                _tb["tries"][(repo, sha)] = _tb["tries"].get((repo, sha), 0) + 1
                if tb_compute(repo, sha) == "withheld": _tb["tries"][(repo, sha)] = c["max_attempts"]
            tb_prune(repo)
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:200]}"
            if _tb["err"].get(repo) != msg: log(f"trunk baseline {repo}: {msg} (tries again in {c['poll_seconds']} s)")
            _tb["err"][repo] = msg
def trunk_baseline_tick(now=None):
    """Called every runner loop: start a baseline pass when none is running and poll_seconds passed since the last start, so a
    new trunk SHA is picked up within one poll and is usually ready before the first review on it. True when a pass started."""
    c = tb_cfg(); now = now or time.time()
    if DRY or not c["enabled"] or not _IS_RUNNER[0]: return False
    if (_tb["thread"] and _tb["thread"].is_alive()) or now - _tb["last"] < c["poll_seconds"]: return False
    _tb["last"] = now
    th = threading.Thread(target=trunk_baseline_pass, daemon=True, name="trunk-baseline"); _tb["thread"] = th; th.start()
    return True
def sync_merge_label(id, want=None):
    """Make the PR's merge-signal label (and draft state) match the item status. Never raises on gh errors; logs them."""
    if DRY: return None
    url = sget(id, "pr")
    if not url: return None
    if any(x["id"] == id and kind_of(x) == "research" for x in parse_tsv(QUEUE_TSV)): return None  # research items never label a PR (bq1-015)
    st = status(id) or "queued"
    note = sget(id, "note") or ""
    if not want and st in ("done", "done-blocked"):
        # owner-approved lifts any blocked status (CI on the head is still read below, queue-23). cleared (T3's note) never lifts an item
        # that waits on Charlie's decision (rev-bq-01 bq1-001).
        if owner_ok(id) or (sget(id, "cleared") and not OWNER_NOTE_RE.search(note)): want = "ready-to-merge"
    want = want or merge_signal_for(st, note)
    secret_hit = os.path.lexists(P("state", id, "secret-hit"))
    if secret_hit and want in ("ready-to-merge", "needs-owner-decision"):
        # queue-08: while a possible secret is recorded for the item, its PR is never offered for merge and never sent to Charlie as
        # a question; an owner approval or T3's `cleared` note does not lift it. T3 looks first: `bqueue secret-clear <id>`.
        want = "needs-attention"
    info = pr_info(url)
    if info is None: log(f"{id}: merge-label: cannot read {url}"); return None
    if info.get("state") != "OPEN":
        if info.get("state") == "MERGED" and st == "done-blocked" and not secret_hit:   # audit 9 Dec: 11 merged items still showed as stuck
            setstatus(id, "done", f"PR merged by Charlie (was done-blocked: {note[:120]})")
        return "closed"
    have = {l["name"] for l in info.get("labels", [])}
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
        rs = sget(id, "reviewed-sha") or ("" if sget(id, "ready-sha") else sget(id, "pushed-sha")) or ""
        if rs and rs != head:
            want = "needs-attention"
            if sget(id, "attention-reason") != f"reviewed-{head}":
                why = "the last review saw uncommitted changes" if rs.startswith("dirty:") else f"new commits since the last review (reviewed {rs[:8]}, now {head[:8]})"
                sset(id, "attention-reason", f"reviewed-{head}"); sset(id, "note", f"{why}: needs a fresh review before merge (T3 deletes state/{id}/reviewed-sha after re-checking)")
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
            if sget(id, "attention-reason") != f"ci-{head}" + waiver_tag(waived):
                sset(id, "attention-reason", f"ci-{head}" + waiver_tag(waived))
                why = "review clean but CI fails beyond the known trunk line"
                if owner: why = (f"owner-approved, but CI on {head[:8]} fails beyond the known trunk line"
                                 + (f" and the waived gates ({', '.join(sorted(waived))})" if waived else "") + " (an approval never stands in for CI)")
                sset(id, "note", f"{why}: {'; '.join(bad)[:200]}")
                try: os.remove(os.path.join(sdir(id), "attention-commented"))
                except Exception: pass
    pmode = ci_mode(row["repo"]) if policy and head else ""
    trunk = pmode == "trunk"
    # fix round 2: a manual-mode record is no trunk-mode request. fix1: at an unknown mode (main's ci.yml unreadable) a runner
    # request is treated like a trunk-mode one here: never back to draft and out again at that head (a second full run)
    trunk_asked = pmode in ("trunk", "unknown") and ci_runner_requested(id, head)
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
    if want == "ready-to-merge" and head and not seen: sset(id, "ready-sha", head)   # non-owner items: bound only when the green label is really given
    cmd = ["gh", "pr", "edit", url]
    if want not in have: cmd += ["--add-label", want]
    for other in MERGE_LABELS:
        if other != want and other in have: cmd += ["--remove-label", other]
    if len(cmd) > 4:
        r = sh(cmd, timeout=60)
        if r.returncode != 0: log(f"{id}: merge-label edit failed on {url}: {r.stderr.strip()[:200]}")
        else: log(f"{id}: merge label -> {want} on {url}")
    if want != "ready-to-merge" and not info.get("isDraft") and "ready-to-merge" in have and not trunk_asked:
        # queue-30: not at a head whose full run was requested in trunk mode: going back out of draft would request a second one
        r = sh(["gh", "pr", "ready", url, "--undo"], timeout=60)   # rev-bq-03 bq3-003: no longer ready -> back to draft
        if r.returncode == 0: log(f"{id}: PR returned to draft ({want}) {url}")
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
    return want
def ensure_merge_labels():
    """Create or update the five status labels in every repo (owner 2026-12-08 22:18: every open PR carries one)."""
    for repo, r in REPOS.items():
        slug = r["slug"]
        for name, (color, desc) in list(MERGE_LABELS.items()) + list(CI_LABELS.items()):   # queue-30 t247: + full-ci
            c = sh(["gh", "label", "create", name, "-R", slug, "--color", color, "--description", desc, "--force"], timeout=60)
            if c.returncode != 0: log(f"label {name} on {slug}: create failed: {c.stderr.strip()[:150]}")
def unlabeled_prs():
    """Open PRs in any repo that carry none of the status labels (T3 labels these by hand)."""
    out = []
    for repo, r in REPOS.items():
        q = sh(["gh", "pr", "list", "-R", r["slug"], "--state", "open", "--limit", "200", "--json", "url,labels,title"], timeout=60)
        try: prs = json.loads(q.stdout or "[]")
        except Exception: prs = []
        for p in prs:
            if not ({l["name"] for l in p.get("labels", [])} & set(MERGE_LABELS)): out.append((p["url"], p.get("title", "")[:70]))
    return out

# ---------- CI load policy (queue-30; T3 t239, t240, t247, t248, 12 Dec 2026) ----------
# BLOOM has 2 self-hosted runners and each extra full CI run is 8 jobs of 40-70 minutes. For a PR in settings.ci_policy_repos
# (default BLOOM) the runner:
# - asks for full CI only from the label step, only when every review is clean on the exact PR head (reviewed-sha == head) and
#   no fix round is pending, and at most once per head (state/<id>/ci-full-sha);
# - picks the way to ask by origin/<trunk>'s .github/workflows/ci.yml (ci_mode): "plan-a" (it contains full-ci, t247): only a
#   money, protected-region or gate PR gets the label full-ci and needs 8/8; every other PR needs build (22) and gates (22) green
#   on the reviewed head. "trunk" (it contains the ready-to-merge trunk-mode rule, t240): the ready-to-merge label step is the
#   request. "manual" (neither, or unreadable): state/<id>/ci-full-needed holds the head and one log line asks T3 to dispatch once;
# - never dispatches (`gh workflow run`) and never cancels (`gh run cancel`) a workflow run: sh() refuses both (gh_refused);
# - re-runs failed jobs only for a run on the current PR head, once per run (rerun_failed_once);
# - holds a push that only merges the trunk while a full run is in progress on the current head, unless the PR is DIRTY;
# - while MAIN-RED exists (hooks/main-watch.sh, t248) gives no PR ready-to-merge and asks for no full CI.
CI_LABELS = {"full-ci": ("5319E7", "full CI before merge: money, protected or gate change")}
CI_FULL_JOBS = ["build (22)", "build (24)", "unit (22)", "unit (24)", "system (22)", "system (24)", "gates (22)", "gates (24)"]
CI_LIGHT_JOBS = ["build (22)", "gates (22)"]
CI_FULL_PATHS = [".github/", "scripts/check-*", "docs/audit/protected-changes*"]   # gate and protected-changes files (plus settings.fable_paths)
CI_RUNNING = ("queued", "in_progress", "waiting", "pending", "requested")
MAIN_RED_FILE = P("MAIN-RED")
MAIN_RED_NOTE = "main is red (MAIN-RED): no ready-to-merge until main is green again; the label comes back by itself (t248)"
def item_row(id): return next((x for x in parse_tsv(QUEUE_TSV) if x["id"] == id), None)
def ci_policy_repo(it): return bool(it) and it.get("repo") in (SETTINGS.get("ci_policy_repos") or ["BLOOM"])
_CI_YML = {}
_CI_MODE_LAST = {}
def ci_main_yml(repo):
    """origin/<trunk>:.github/workflows/ci.yml in the runner's checkout of `repo` (read-only git show), or None when unreadable.
    Read at most every settings.ci_yml_refresh_s (600) seconds. The fetch is best effort: when it fails or times out, git show
    of the local ref (the last fetched main) still runs (fix1). A failed read is not cached, so the next call tries again."""
    c = _CI_YML.get(repo)
    if c and time.time() - c[0] < SETTINGS.get("ci_yml_refresh_s", 600): return c[1]
    r = REPOS.get(repo) or {}; path, trunk = r.get("path"), r.get("trunk") or "main"; text = None
    if path and os.path.isdir(path):
        try: sh(["git", "-C", path, "fetch", "-q", "origin", trunk], timeout=120)
        except subprocess.TimeoutExpired: log(f"ci.yml of {repo}: git fetch timed out; reading the local origin/{trunk} (queue-30)")
        try:
            s = sh(["git", "-C", path, "show", f"origin/{trunk}:.github/workflows/ci.yml"], timeout=60)
            if s.returncode == 0: text = s.stdout
        except subprocess.TimeoutExpired: text = None
    if text is not None: _CI_YML[repo] = (time.time(), text)
    return text
def _ci_mode_file(repo): return P("state", f"ci-mode-{re.sub(r'[^A-Za-z0-9_.-]', '_', str(repo))}")
def ci_mode(repo):
    """plan-a (t247 patch on main: ci.yml names full-ci), trunk (t240 patch: ci.yml names ready-to-merge), else manual.
    fix1: a failed read never downgrades the mode. The last mode read from a readable ci.yml is kept (in memory and in
    state/ci-mode-<repo>, so a runner restart keeps it); "unknown" only when no read ever worked. ci_policy_gate holds a PR
    the runner already requested at "unknown" (in-progress), so a light run can never stand in for the full run."""
    t = ci_main_yml(repo)
    if t is None:
        last = _CI_MODE_LAST.get(repo)
        if not last:
            try: last = open(_ci_mode_file(repo)).read().strip()
            except OSError: last = ""
            if last in ("plan-a", "trunk", "manual"): _CI_MODE_LAST[repo] = last
            else: last = ""
        return last or "unknown"
    mode = "plan-a" if "full-ci" in t else "trunk" if "ready-to-merge" in t else "manual"
    if _CI_MODE_LAST.get(repo) != mode:
        _CI_MODE_LAST[repo] = mode
        try:
            with open(_ci_mode_file(repo), "w") as f: f.write(mode + "\n")
        except OSError as e: log(f"ci mode of {repo}: cannot write {relhome(_ci_mode_file(repo))}: {e}")
    return mode
def full_ci_item(id, it, head):
    """t247: money_item() (fails closed on unknown files), or the areas or the PR's changed files match settings.fable_paths or a
    gate / protected-changes path (CI_FULL_PATHS, settings.full_ci_paths). Unknown changed files count: more CI, never less."""
    if money_item(id, it.get("areas"), head=head): return True
    paths = [str(p) for p in list(SETTINGS.get("fable_paths") or []) + list(SETTINGS.get("full_ci_paths", CI_FULL_PATHS))]
    if any_overlap(areas_of(it), paths): return True
    files = pr_changed_files(id, head)
    if files is None: return True
    return any(file_in_area(f, p) for f in files for p in paths)
def ci_jobs_state(url, names):
    """The named jobs of the CI workflow (settings.ci_workflow_name, default CI) on the PR head, from gh pr checks: "pass" when
    each has a passing check, "pending" while one is queued or running or has not reported, a list of the names that failed or
    were cancelled, or None on a gh error. Only for the light jobs (build (22), gates (22)), which really run in a light run:
    gh pr checks cannot tell a light run's step-skipped "success" from a real one, so 8/8 is read with ci_full_run_state."""
    r = sh(["gh", "pr", "checks", url, "--json", "name,bucket,state,link,workflow"], timeout=60)
    if r.returncode not in (0, 8): return None
    try: checks = json.loads(r.stdout or "[]")
    except Exception: return None
    wf = SETTINGS.get("ci_workflow_name", "CI"); bad, pending = [], False
    for n in names:
        cs = [c for c in checks if c.get("name") == n and c.get("workflow") in (None, "", wf)]
        b = {c.get("bucket") for c in cs if not cancel_superseded(c, cs)}   # t265: a cancel replaced by a newer run of the same job is not a failure
        if "pending" in b: pending = True
        elif b & {"fail", "cancel"}: bad.append(n)
        elif "pass" not in b: pending = True
    return bad or ("pending" if pending else "pass")
CI_SETUP_STEPS = ("Set up job", "Complete job")
CI_REQUEST_SLACK_S = 60   # clock skew allowance: the light run of the head was created long before (it had finished)
def ci_request_time():
    """The time recorded with a full-CI request (state/<id>/ci-full-at, UTC), a little before the gh call that makes it."""
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=CI_REQUEST_SLACK_S)).strftime("%Y-%m-%dT%H:%M:%SZ")
def _ci_ts(s):
    try: return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception: return None
def ci_full_tag(id, head):
    """t252 M1: the part of the CI cache key that ties a cached answer to the full-CI request of this head ("" before any request,
    and in manual mode). An answer cached from the light run before the request is never read after it."""
    at = sget(id, "ci-full-at") if sget(id, "ci-full-sha") == head else None
    return "" if at is None else "-full-" + (re.sub(r"\D", "", at)[:14] or "any")
def ci_job_really_ran(j):
    """A light run's six idle legs skip every step and still report success under the real job names (BLOOM docs/ci.md; t252
    M1). A job counts as run only when one of its own steps (not GitHub's "Set up job", "Complete job" or a "Post ..." step)
    succeeded. Fails closed: a job with no step list does not count."""
    return any(s.get("conclusion") == "success" and s.get("name") not in CI_SETUP_STEPS and not str(s.get("name", "")).startswith("Post ")
               for s in j.get("steps") or [])
def ci_full_run_state(id, url, head, names=None):
    """t252 M1: the named jobs (default the 8 of CI_FULL_JOBS) of the full CI run the runner requested at `head`, read from the
    run itself (gh run list --commit, then gh run view --json jobs), never from gh pr checks (one check per name, and a light
    run's idle legs report success under the same names) and never from the light-run answer cached before the request.
    The run: the newest CI run on `head` created at or after state/<id>/ci-full-at (the request time; "any" = every run on the
    head, used when the head was out of draft already and so ran full) whose jobs carry the names; label-only runs (bare job
    names, all skipped) do not count. "pass" when each job succeeded and really ran (ci_job_really_ran); "pending" while there
    is no such run yet (the window right after the request), it or a job is still going, or a job is only a light run's idle
    leg; a list of the names that failed, were cancelled or skipped, or are missing from the finished run; None on a gh error."""
    names = names or CI_FULL_JOBS
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url or "")
    if not m or not head: return None
    slug, wf = m.group(1), SETTINGS.get("ci_workflow_name", "CI")
    at = sget(id, "ci-full-at") or ""; since = None if at in ("", "any") else _ci_ts(at)
    if at not in ("", "any") and since is None: return None
    r = sh(["gh", "run", "list", "-R", slug, "--commit", head, "--limit", "50", "--json", "databaseId,createdAt,status,conclusion,workflowName,headSha,event"], timeout=60)
    if r.returncode != 0: return None
    try: runs = json.loads(r.stdout or "[]")
    except Exception: return None
    runs = [x for x in runs if x.get("workflowName") == wf and x.get("headSha", head) == head and x.get("conclusion") != "skipped"
            and (since is None or (_ci_ts(x.get("createdAt")) or 0) >= since)]
    runs.sort(key=lambda x: _ci_ts(x.get("createdAt")) or 0, reverse=True)
    for k, x in enumerate(runs[:6]):
        if k and x.get("conclusion") == "cancelled": continue   # t265 L1: the light run a later run replaced (full-ci label at creation) is not the run to read
        v = sh(["gh", "run", "view", str(x.get("databaseId")), "-R", slug, "--json", "jobs,status,conclusion"], timeout=60)
        if v.returncode != 0: return None
        try: jobs = json.loads(v.stdout or "{}").get("jobs") or []
        except Exception: return None
        if not any(j.get("name") in names for j in jobs): continue   # a label-only run, or a queued run with no jobs yet
        done = (x.get("status") or "") not in CI_RUNNING
        bad, pending = [], False
        for n in names:
            js = [j for j in jobs if j.get("name") == n]
            if not js:
                if done: bad.append(f"{n} (not in run {x.get('databaseId')})")
                else: pending = True
                continue
            j = js[-1]
            if j.get("status") != "completed": pending = True
            elif j.get("conclusion") == "success":
                if not ci_job_really_ran(j): pending = True   # a light run's idle leg: the full run is still to come
            else: bad.append(n)
        return bad or ("pending" if pending else "pass")
    return "pending"
def ci_yml_runs_on_label(t):
    """t266: whether a ci.yml starts a run when a label is added to a pull request, i.e. its pull_request trigger lists "labeled"
    (plan A, #144). A PR branch cut before #144 carries the old ci.yml: pull_request without "labeled", so the label starts nothing."""
    m = re.search(r"^[ \t]+pull_request:([^\n]*)\n((?:[ \t]{4,}[^\n]*\n|[ \t]*\n)*)", (t or "") + "\n", re.M)
    return bool(m) and re.search(r"\blabeled\b", m.group(1) + m.group(2)) is not None
def ci_head_label_trigger(repo, url, head):
    """t266: does the ci.yml AT THE PR HEAD run on a label? GitHub reads a pull_request workflow's triggers from the PR's own
    files, not from main, so a head that predates plan A never starts the full run the label asks for (12 Dec 16:41: #141, #125,
    #120 held in-progress with no run). True when unknown (no fetch, no file, another head): the old behaviour. Read-only git."""
    m = re.match(r"https://github\.com/[^/\s]+/[^/\s]+/pull/(\d+)", url or ""); path = (REPOS.get(repo) or {}).get("path")
    if not m or not head or not path or not os.path.isdir(path): return True
    try:
        f = sh(["git", "-C", path, "fetch", "-q", "origin", f"pull/{m.group(1)}/head"], timeout=120)
        if f.returncode != 0: return True
        rp = sh(["git", "-C", path, "rev-parse", "FETCH_HEAD"], timeout=30)
        if rp.returncode != 0 or rp.stdout.strip() != head: return True
        y = sh(["git", "-C", path, "show", f"{head}:.github/workflows/ci.yml"], timeout=60)
    except subprocess.TimeoutExpired: return True
    return True if y.returncode != 0 else ci_yml_runs_on_label(y.stdout)
def ci_dispatch_note(head, branch):
    return (f"full CI requested at {head[:8]}, but this head's own ci.yml predates plan A, so the full-ci label starts no run; "
            f"T3: dispatch ci.yml once on the PR branch ({branch or 'see the PR'}); ready-to-merge follows 8/8 of that run (t266)")
def ci_full_gate(id, url, head, why):
    """ready-to-merge only at 8/8 of the requested full run (ci_full_run_state); in-progress while it is pending."""
    st = ci_full_run_state(id, url, head)
    if st == "pass": return "ready-to-merge", None
    if isinstance(st, list): return "needs-attention", f"full CI on {head[:8]} is not 8/8: {', '.join(st)} failed or cancelled ({why})"
    if st == "pending" and sget(id, "ci-full-dispatch-needed") == head: return "in-progress", ci_dispatch_note(head, sget(id, "ci-full-dispatch-branch"))
    return "in-progress", f"full CI requested at {head[:8]}; ready-to-merge waits for 8/8 from the run the request started ({why}, t252 M1)"
def main_red(): return os.path.exists(MAIN_RED_FILE)
_MAIN_RED = {"logged": 0.0}
def main_red_note_sync(id):
    """t248: the item's note says "main is red" while MAIN-RED holds its label; the earlier note comes back when the file is gone."""
    if main_red() or sget(id, "note") != MAIN_RED_NOTE: return
    sset(id, "note", sget(id, "note-before-main-red") or ""); sdel(id, "note-before-main-red")
def ci_request_ok(id, head):
    """Task 1: both (every) reviews clean on the exact PR head and no fix round pending."""
    return bool(head) and sget(id, "reviewed-sha") == head and status(id) == "done" and not os.path.exists(P("state", id, "fix-pending.json"))
def ci_request_block_note(id, head, mode):
    """fix1: why full CI is not requested at `head`, with the real reason (an owner approval or T3's cleared note is not a clean
    review; the reviews saw another commit; a fix round is pending) and, for an approved or cleared item, the T3 step of the mode."""
    rs = sget(id, "reviewed-sha") or ""; st = status(id) or "queued"
    if os.path.exists(P("state", id, "fix-pending.json")): why = "a fix round is pending"
    elif rs != head: why = f"the last clean review saw {rs[:8] or 'no commit'}, not the PR head {head[:8]}"
    elif st != "done": why = f"the item is {st}, not done (not every reviewer is clean)"
    else: why = "the reviews are not clean on this head"
    who = "owner-approved" if owner_ok(id) else "cleared by T3" if sget(id, "cleared") else ""
    if not who: return f"full CI not requested: {why} (queue-30)"
    step = (f"add the full-ci label by hand once the light run on {head[:8]} has finished; the label then waits for 8/8 of that run" if mode == "plan-a"
            else f"write the full head SHA ({head[:8]}...) into state/{id}/ci-full-sha and the UTC time (or any, if the PR is already out of draft) into state/{id}/ci-full-at, then take the PR out of draft; the label then waits for 8/8 of that run")
    return (f"{who} (kept), but the runner asks full CI only on a clean review of the exact head: {why}. "
            f"An approval never stands in for CI (queue-23). T3: {step} (queue-30, docs/ci-policy.md)")
def ci_runner_requested(id, head):
    """A full-CI request the runner itself made at `head` (trunk or plan-a: ci-full-sha with ci-full-at). A manual-mode record
    (ci-full-sha and ci-full-needed, no ci-full-at: the runner started nothing) is not one, so when the trunk-mode or plan-A
    patch lands, a PR whose reviews were clean before the switch gets its request at the same head (fix round 2)."""
    return bool(head) and sget(id, "ci-full-sha") == head and bool(sget(id, "ci-full-at"))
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
        if done: return ci_full_gate(id, url, head, "trunk mode")
        if not ci_request_ok(id, head): return "in-progress", ci_request_block_note(id, head, mode)
        return "ready-to-merge", None
    # plan-a
    if not full_ci_item(id, it, head):
        st = ci_jobs_state(url, CI_LIGHT_JOBS)
        if st == "pass": return "ready-to-merge", None
        if isinstance(st, list): return "needs-attention", f"CI on {head[:8]} failed: {', '.join(st)} (an ordinary PR needs build (22) and gates (22) green on the reviewed head, t247)"
        return "in-progress", None
    if "full-ci" not in have:
        if done: return "in-progress", f"full-ci was requested once on {head[:8]} and the label is gone; not requested twice (T3 looks; queue-30)"
        if not ci_request_ok(id, head): return "in-progress", ci_request_block_note(id, head, mode)
        light = ci_unexpected_failures(id, url, head)
        if light is None: return "in-progress", None   # the light run on this head is still going: never replace a run in progress (t239)
        if light: return "ready-to-merge", None          # red light run: the usual CI read marks it needs-attention; no full run for it
        at = ci_request_time()
        r = sh(["gh", "pr", "edit", url, "--add-label", "full-ci"], timeout=60)
        if r.returncode != 0: log(f"{id}: full-ci label failed on {url}: {r.stderr.strip()[:200]}"); return "in-progress", None
        sset(id, "ci-full-sha", head); sset(id, "ci-full-at", at); sdel(id, "ci-full-needed")
        log(f"{id}: full-ci label added on {url} at head {head[:8]} (money, protected or gate PR, reviews clean on this head); ready-to-merge waits for 8/8 (t247)")
        if not ci_head_label_trigger(it["repo"], url, head):   # t266: the label cannot start a run on this head: T3 dispatches ci.yml once
            b = sh(["gh", "pr", "view", url, "--json", "headRefName", "-q", ".headRefName"], timeout=60)
            br = (b.stdout or "").strip() if b.returncode == 0 else ""
            sset(id, "ci-full-dispatch-needed", head); sset(id, "ci-full-dispatch-branch", br)
            log(f"{id}: the ci.yml at {head[:8]} predates plan A: the full-ci label starts no run; T3 dispatches ci.yml on {br or 'the PR branch'} (t266)")
            return "in-progress", ci_dispatch_note(head, br)
        return "in-progress", f"full CI requested at {head[:8]}; ready-to-merge waits for 8/8 from the run the request started (t247, t252 M1)"
    if not done:
        # the label came from an earlier head: the push of this head already ran the full layout; nothing to request. Any CI run on
        # the head counts: ci_full_run_state takes the newest whose jobs really ran, so a light run's idle legs never count
        sset(id, "ci-full-sha", head); sset(id, "ci-full-at", "any"); sdel(id, "ci-full-needed")
        log(f"{id}: {url} carries full-ci from an earlier head; the full run of {head[:8]} needs no new request (queue-30)")
    return ci_full_gate(id, url, head, "t247")
def ci_withdraw_before_push(id, it):
    """Before the runner pushes a new head to a PR that carries a full-CI request, the request is withdrawn first, so the push runs
    the light layout and the new head gets its own request once its reviews are clean (one full run per reviewed head):
    plan-a: the full-ci label is removed; trunk: ready-to-merge is removed and the PR goes back to draft. Neither is a CI trigger."""
    url = sget(id, "pr")
    if not url or not ci_policy_repo(it): return
    mode = ci_mode(it["repo"])
    if mode == "manual": return
    if mode == "unknown" and not sget(id, "ci-full-at"): return   # fix1: no runner request was ever made: nothing to withdraw
    info = pr_info(url)
    if not info or info.get("state") != "OPEN": return
    have = {l["name"] for l in info.get("labels", [])}
    # fix1: mode unknown (main's ci.yml unreadable) with a runner request on record: withdraw both ways (neither is a CI trigger)
    want_drop = ["full-ci"] if mode == "plan-a" else ["ready-to-merge"] if mode == "trunk" else ["full-ci", "ready-to-merge"]
    drop = [l for l in want_drop if l in have]
    if drop:
        r = sh(["gh", "pr", "edit", url] + [x for l in drop for x in ("--remove-label", l)], timeout=60)
        log(f"{id}: before the push: removed {', '.join(drop)} on {url} ({'ok' if r.returncode == 0 else 'failed: ' + r.stderr.strip()[:120]}; queue-30)")
    if mode in ("trunk", "unknown") and not info.get("isDraft"):
        r = sh(["gh", "pr", "ready", url, "--undo"], timeout=60)
        log(f"{id}: before the push: {url} back to draft so the new head runs light CI ({'ok' if r.returncode == 0 else 'failed'}; queue-30)")
def full_ci_in_progress(id, slug, head):
    """A CI workflow run on `head` that is not finished and is a full run: dispatched, a push run, or on a head the runner asked
    full CI for itself (ci_runner_requested: ci-full-sha with ci-full-at). The run id, "" when none, None when gh cannot tell."""
    r = sh(["gh", "run", "list", "-R", slug, "--commit", head, "--limit", "50", "--json", "databaseId,status,workflowName,event,headSha"], timeout=60)
    if r.returncode != 0: return None
    try: runs = json.loads(r.stdout or "[]")
    except Exception: return None
    wf = SETTINGS.get("ci_workflow_name", "CI"); asked = ci_runner_requested(id, head)   # fix1: a manual-mode record started no run
    for x in runs:
        if x.get("workflowName") == wf and x.get("status") in CI_RUNNING and x.get("headSha", head) == head and (asked or x.get("event") in ("workflow_dispatch", "push")):
            return str(x.get("databaseId") or "?")
    return ""
def merge_main_hold(it, wt, branch, base):
    """Task 4: a push whose new commits only merge origin/<base> (no commit of its own) waits while a full CI run is in progress on
    the PR's current head, unless the PR is conflicting (mergeStateStatus DIRTY). The reason, or None to push."""
    id = it["id"]; url = sget(id, "pr")
    if not url or not ci_policy_repo(it): return None
    new = git(wt, "rev-list", f"origin/{branch}..HEAD")
    if new.returncode != 0 or not new.stdout.strip(): return None
    own = git(wt, "rev-list", "--no-merges", f"origin/{branch}..HEAD", f"^origin/{base}")
    if own.returncode != 0 or own.stdout.strip(): return None   # the push carries real work (fixes): it goes out
    v = sh(["gh", "pr", "view", url, "--json", "headRefOid,mergeStateStatus"], timeout=60)
    try: pv = json.loads(v.stdout or "{}") if v.returncode == 0 else {}
    except Exception: pv = {}
    head = pv.get("headRefOid") or ""
    if not head or pv.get("mergeStateStatus") == "DIRTY": return None
    m = re.match(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/\d+", url)
    rid = full_ci_in_progress(id, m.group(1), head) if m else None
    if not rid: return None
    return f"merge-main update not pushed: full CI run {rid} is in progress on the PR head {head[:8]} and the PR is not conflicting (queue-30 task 4); the merge commit stays unpushed in the worktree and nothing pushes it by itself: T3 pushes it, or runs `bqueue retry {id}`, after run {rid} ends"
MAIN_RED_LINE_RE = re.compile(r"^(.+?) ([0-9a-f]{7,40}) (\S+) (https://\S+)\s*$")
def main_red_runs():
    """The failing runs listed in MAIN-RED: (workflow, sha, conclusion, url)."""
    try: text = open(MAIN_RED_FILE, encoding="utf-8", errors="replace").read()
    except OSError: return []
    return [m.groups() for m in (MAIN_RED_LINE_RE.match(l.strip()) for l in text.splitlines()) if m]
def main_red_report(repo="BLOOM"):
    """t248: reports/<date>/main-red-<sha>.md, written once per failing main commit: the failing run URLs and the files the merge
    that broke main changed (first-parent diff; read-only git in the runner's checkout, one fetch if the commit is not there)."""
    runs = main_red_runs()
    if not runs: return None
    sha = runs[0][1]
    if glob.glob(P("reports", "*", f"main-red-{sha}.md")): return None
    path = (REPOS.get(repo) or {}).get("path") or ""; files, subject = [], ""
    if path and os.path.isdir(path):
        if git(path, "cat-file", "-e", sha + "^{commit}").returncode != 0: git(path, "fetch", "-q", "origin", (REPOS.get(repo) or {}).get("trunk") or "main")
        lg = git(path, "log", "-1", "--format=%H %s", sha)
        if lg.returncode == 0: subject = lg.stdout.strip()
        d = git(path, "diff", "--name-only", f"{sha}^1", sha)
        if d.returncode == 0: files = [x for x in d.stdout.splitlines() if x.strip()]
    out = os.path.join(report_dir(), f"main-red-{sha}.md")
    L = [f"# P0: main red at {sha} ({repo})", "", f"- Seen: {now_s()} (MAIN-RED, hooks/main-watch.sh)",
         "- Rule (t248): every push to main must be fully green; a red main is a P0 fix-forward. No PR gets ready-to-merge and no",
         "  full CI is requested until MAIN-RED is gone. The runner does not queue the fix: T3 decides the areas and the model.", "",
         "## Failing runs", ""] + [f"- {w} {s} {c}: {u}" for w, s, c, u in runs] + ["", "## The merge that broke it", "",
         f"- Commit: {subject or sha + ' (not readable in the local checkout)'}", ""] + ([f"- {f}" for f in files] or ["- (changed files not readable)"])
    open(out, "w").write(scrub("\n".join(L) + "\n"))
    log(f"P0: main red at {sha}: wrote {relhome(out)} ({len(runs)} failing run(s), {len(files)} changed file(s))")
    return out
def main_red_tick(now=None):
    """Every loop: one log line per hour while MAIN-RED exists, and its report once per failing commit."""
    if not main_red(): _MAIN_RED["logged"] = 0.0; return None
    now = now or time.time()
    if now - _MAIN_RED["logged"] >= 3600:
        _MAIN_RED["logged"] = now
        log("MAIN-RED: main is red; no BLOOM PR gets ready-to-merge and no full CI is requested until it is gone (t248)")
    return main_red_report()
def main_red_status_line():
    if not main_red(): return None
    runs = main_red_runs()
    first = f" First failing: {runs[0][0]} at {runs[0][1]} ({runs[0][2]}) {runs[0][3]}." if runs else ""
    rep = (glob.glob(P("reports", "*", f"main-red-{runs[0][1]}.md")) if runs else []) or [""]
    return (f"**P0: main red** - every push to main must be fully green; fix forward. No ready-to-merge, no full CI request.{first}"
            + (f" Report: {relhome(rep[0])}" if rep[0] else ""))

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

def ready_items(items):
    out = []
    for it in items:
        id = it["id"]; url = sget(id, "pr")
        if url and status(id) == "done" and kind_of(it) != "research" and url not in _final_prs:
            info = pr_info(url)
            if info is not None and info.get("state") in ("MERGED", "CLOSED"): _final_prs.add(url)   # audit 2026-12-08: 30 gh calls per loop
            if info is not None and info.get("state") == "OPEN":
                labels = {l["name"] for l in info.get("labels", [])}
                seen = sget(id, "ready-sha")
                if "on-hold" in labels or sget(id, "on-hold"): continue
                if "ready-to-merge" not in labels or info.get("isDraft"): continue   # rev-bq-03 bq3-003: Merge now follows the label
                if seen and info.get("headRefOid") and info["headRefOid"] != seen: continue   # pushed after the review (bq1-002)
                out.append((id, url, info))
    return out
_final_prs = set()

# ---------- scheduler ----------
def gate_reason():
    for pat in SETTINGS["wait_for_processes"]:
        if not DRY and subprocess.run(["pgrep", "-f", pat], capture_output=True).returncode == 0:
            return f"waiting for {pat} to finish"
        if DRY and os.environ.get("BQ_GATE_BLOCK") == "1": return f"waiting for {pat} to finish (dry)"
    return None
def queue_pr_urls(items): return {sget(i["id"], "pr") for i in items if sget(i["id"], "pr")}
def global_reason(items):
    if os.path.exists(STOPFILE): return "STOP file present"
    g = gate_reason()
    if g: return g
    return None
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
HOST_DEFAULTS = {"enabled": True,
                 "claude_psi_hold": 85.0, "claude_psi_release": 60.0, "claude_busy_hold": 97.0, "claude_busy_release": 90.0,
                 "opencode_psi_hold": 65.0, "opencode_psi_release": 40.0, "opencode_busy_hold": 95.0, "opencode_busy_release": 85.0,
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
    for pool in ("claude", "opencode"):
        hold, rel = cfg[f"{pool}_psi_hold"], cfg[f"{pool}_psi_release"]; bh, br = cfg[f"{pool}_busy_hold"], cfg[f"{pool}_busy_release"]
        cur = _HOST["hold"][pool]
        if psi60 is None or busy is None: flip(pool, False, "no pressure data"); continue
        if not cur and psi60 >= hold and busy >= bh: flip(pool, True, f"CPU saturated: pressure {psi60:.0f}%, busy {busy:.0f}%")
        elif cur and (psi10 is not None and psi10 <= rel or busy <= br): flip(pool, False, f"CPU headroom back: pressure {psi10}%, busy {busy:.0f}%")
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
    p = "claude" if pool in ("claude", "haiku") else pool
    if (snap.get("mem_avail_mb") or 10**9) < cfg["mem_hard_mb"]: return "host memory critically low: new starts stopped until memory frees up"
    if not (hd.get(p) or hd["mem"]): return None
    if now - _HOST["trickle"].get(p, 0) >= cfg["trickle_minutes"] * 60: return None
    return "host busy (CPU, memory or disk pressure): starts throttled to one every few minutes until it eases"
def host_note_start(pool, now=None):
    p = "claude" if pool in ("claude", "haiku") else pool
    _HOST["trickle"][p] = now or time.time()   # recorded for every start, so a hold that begins right after one still spaces the next
def host_line():
    h = _HOST["snap"]; hd = _HOST["hold"]
    f = lambda v, u="": "n/a" if v is None else f"{v:.0f}{u}"
    held = [k for k in ("claude", "opencode", "mem") if hd.get(k)]
    return (f"CPU busy {f(h.get('busy'), '%')} (2-min average), CPU pressure {f(h.get('psi_cpu60'), '%')} (1 min) / {f(h.get('psi_cpu10'), '%')} (10 s), "
            f"memory free {f(h.get('mem_avail_mb'), ' MB')}, I/O stall {f(h.get('psi_io_full60'), '%')}, load average {f(h.get('load1'))} on {os.cpu_count()} CPUs, "
            f"runnable {h.get('runnable', 'n/a')}, in disk wait {h.get('d_state', 'n/a')}; start guard: "
            + ("THROTTLING " + "/".join(held) + " (one start per few minutes)" if held else "open"))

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
OWNER_WAIT_LABELS = ("ready-to-merge", "needs-owner-decision")
def brake_count(items, openurls):
    return len([u for u in queue_pr_urls(items) if u in openurls])
def owner_wait_count(items, prs_by_repo):
    """Queue PRs that wait on Charlie (merge or decision). Brake audit 9 Dec: Charlie's review load is the
    real limit, so the main brake counts only these; agent-owned PRs (in-progress, needs-attention) count
    only toward the higher safety cap `brake_total_prs`."""
    q = queue_pr_urls(items)
    return len([p for ps in prs_by_repo.values() if ps for p in ps
                if p["url"] in q and any(l in OWNER_WAIT_LABELS for l in p.get("labels") or [])])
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
def base_of(it):
    r = REPOS[it["repo"]]
    return r["trunk"] if it["base"] in ("@trunk", "-", "") else it["base"]
def item_reason(it, items, running, openprs_by_repo):
    id = it["id"]
    if not os.path.exists(os.path.join(PROMPTS, it["prompt_file"])): return "prompt file missing"
    if it["repo"] not in REPOS: return f"unknown repo {it['repo']}"
    rn = resolve_model(it["model"])
    if not rn: return f"unknown model {it['model']}"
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
def item_key(id):
    """queue-26: the blocker key of an item: its PR once it has one (so a running item and its open PR count once), else item:<id>."""
    return sget(id, "pr") or "item:" + id
def dep_blocks(it):
    """The item's unmet dependencies, in item_reason's order: yields (dep id, blocker key, reason). item_reason takes the first."""
    for d in deps_of(it):
        if status(d) not in TERMINAL_OK: yield d, item_key(d), f"depends on {d} (not done)"; continue
        u = sget(d, "pr")
        if u and not pr_merged(u): yield d, u, f"depends on {d}: PR not merged yet"
def overlap_blocks(it, running, prs, claims=None):
    """Everything the item's areas collide with, in the order item_reason has always checked it: open PRs, then running items (O1
    before plain overlap), then manual claims in QUEUE.md. Yields (blocker key, reason), at most one per PR, running item or claim.
    item_reason stops at the first; the fan-in count (queue-26) takes all. The rules are the ones from before queue-26: ignore
    lists, PRs on other bases, skipped files, O1 (never_parallel_files) and the one-way fold rule. Nothing here is loosened."""
    id = it["id"]; A = areas_of(it)
    own = sget(id, "pr")
    ignore = set(SETTINGS["overlap_ignore_prs"])
    for pat, nums in SETTINGS.get("overlap_ignore_by_item", {}).items():
        if fnmatch.fnmatch(id, pat): ignore |= set(nums)
    for pr in prs:
        if pr["url"] == own or pr["number"] in ignore or "*" in ignore: continue
        # skip PRs that neither target the item's base nor propose merging the item's base elsewhere (PR #10's head is round3b)
        if pr.get("base") and pr["base"] != base_of(it) and pr.get("head") != base_of(it): continue  # PRs on other bases (old stacks) cannot conflict with a PR into this base
        skip_files = set(SETTINGS.get("overlap_ignore_files", {}).get(str(pr["number"]), []))  # e.g. #12's own protected-changes rows (owner 2026-12-08 N6/N8)
        for f in pr["files"]:
            if f in skip_files: continue
            if any(file_in_area(f, a) for a in A): yield pr["url"], f"areas overlap open PR #{pr['number']} ({f})"; break
    solo = any(fnmatch.fnmatch(id, p) for p in SETTINGS.get("overlap_ignore_running", []))
    exclusive = SETTINGS.get("never_parallel_files", ["docs/audit/protected-changes.md"])
    for rid, rit in running.items():
        if rit["repo"] != it["repo"] or kind_of(rit) == "research": continue   # research writes nothing in the repo (audit 2026-12-09)
        B = areas_of(rit)
        # owner pick O1 (9 Dec): never two items on the protected-changes register at once, folds included (rev-bq-02 bq2-001)
        o1 = next((f for f in exclusive if any(file_in_area(f, a) for a in A) and any(file_in_area(f, b) for b in B)), None)
        if o1: yield item_key(rid), f"both edit {o1}: waits for running item {rid} (O1)"; continue
        # a trunk-merge (fold) item touches almost everything, so it does not wait for other running items (audit 2026-12-08);
        # the others still wait for a running fold (one-way, rev-bq-02 bq2-001)
        if solo: continue
        if any_overlap(A, B): yield item_key(rid), f"areas overlap running item {rid}"
    for who, st, by, areas in (manual_claims() if claims is None else claims):
        if st in ("claimed", "running") and any_overlap(A, areas): yield "claim:" + who, f"areas overlap manual claim {who} ({by}) in QUEUE.md"

# ---------- blocker fan-in (queue-26, owner t193u 10 Dec 2026) ----------
# "we don't have these problems where lots and lots of tasks are waiting on one PR". On 10 Dec 12:40, 12 items waited on fold-12b,
# 6 on the fold-12 PR, 6 on bark-queue #1, 4 on bark-recon #72 and 10 on a linear prot-* chain. Each loop the runner counts, per
# blocker (an open PR, a running item, a queued item others depend on, a manual claim), the queued items it holds; STATUS.md shows
# the top ones, a free lane goes first to an item that clears the biggest one, and a blocker that holds fan_in_alert items for
# over fan_in_alert_minutes goes to "Waiting for Charlie / T3". The counts use the overlap rules unchanged (overlap_blocks).
FAN_IN_FILE = "fan-in.json"   # under state/: the last loop's counts and alert times; `bqueue add` reads it (admission check)
FIX_ID_RE = re.compile(r"(.+?)-fix(?:\d+[a-z]?)?(?:-|$)")
def fan_in_alert(): return int(SETTINGS.get("fan_in_alert", 5))
def pr_ref(url):
    m = re.search(r"/([^/]+)/pull/(\d+)/?$", url or "")
    return f"{m.group(1)}#{m.group(2)}" if m else (url or "?")
def blocker_label(key):
    if key.startswith("item:"): return "item " + key[5:]
    if key.startswith("claim:"): return "manual claim " + key[6:]
    return pr_ref(key)
def fan_ctx(items, prs_by_repo):
    """State read once per loop for item_targets: each item's PR, and the PR recorded for each (repo, branch)."""
    pr = {x["id"]: sget(x["id"], "pr") for x in items}
    branch_pr = {}
    for x in items:
        b = sget(x["id"], "branch")
        if b and pr[x["id"]]: branch_pr[(x["repo"], b)] = pr[x["id"]]
    return {"pr": pr, "branch_pr": branch_pr, "prs": prs_by_repo, "items": items}
def item_targets(it, ctx):
    """queue-26: the blocker keys this item clears when it runs: item:<id> (items that depend on it), its own PR, the open PR on its
    own queue branch or on the branch it adopts (a continuation or *-fix* row), and, for a *-fix* or rev-fable-* row that adopts
    nothing, the PR of the item its id names when exactly one PR fits."""
    id = it["id"]; out = {"item:" + id}
    if ctx["pr"].get(id): out.add(ctx["pr"][id])
    heads = {it["adopt"].split("|", 1)[1]} if it.get("adopt") not in ("-", "", None) and "|" in it["adopt"] else set()
    if sget(id, "branch"): heads.add(sget(id, "branch"))
    for h in heads:
        if ctx["branch_pr"].get((it["repo"], h)): out.add(ctx["branch_pr"][(it["repo"], h)])
    for pr in ctx["prs"].get(it["repo"]) or []:
        h = pr.get("head") or ""
        if h in heads or re.fullmatch(rf"queue/{re.escape(id)}-\d{{4}}-\d{{2}}-\d{{2}}", h): out.add(pr["url"])
    if not heads:
        m = FIX_ID_RE.match(id); stem = id[len("rev-fable-"):] if id.startswith("rev-fable-") else (m.group(1) if m else None)
        if stem:
            cand = {ctx["pr"][x["id"]] for x in ctx["items"] if x["id"] != id and x["repo"] == it["repo"] and ctx["pr"].get(x["id"])
                    and (x["id"] == stem or x["id"].startswith(stem + "-") or (id.startswith("rev-fable-") and x["id"].startswith(stem)))}
            if len(cand) == 1: out |= cand
    return out
def fan_in(items, running, prs_by_repo, ctx=None):
    """queue-26 fan-in: {blocker key: sorted ids of the queued items it holds}. An item is held by its unmet dependencies and by
    whatever its areas overlap (overlap_blocks, the scheduler's own rules), and, transitively, by whatever holds a queued item it
    depends on (a linear chain counts on its root). A blocker the item itself clears (its own PR, the PR it continues) is not
    counted for it. Research items are held only by dependencies. A repo whose PR list is unknown adds no PR overlaps."""
    ctx = ctx or fan_ctx(items, prs_by_repo)
    by_id = {x["id"]: x for x in items}
    claims = manual_claims()
    queued = lambda i: i in by_id and i not in running and status(i) is None
    memo = {}
    def held(x, path):
        if x["id"] in memo: return memo[x["id"]]
        out = {key for _d, key, _w in dep_blocks(x)}
        if kind_of(x) != "research" and x["repo"] in REPOS:
            out |= {key for key, _w in overlap_blocks(x, running, prs_by_repo.get(x["repo"]) or [], claims)}
        for d in deps_of(x):
            if queued(d) and d not in path: out |= held(by_id[d], path | {x["id"]})
        out -= item_targets(x, ctx)
        memo[x["id"]] = out
        return out
    fan = {}
    for x in items:
        if not queued(x["id"]): continue
        for key in held(x, frozenset()): fan.setdefault(key, []).append(x["id"])
    return {k: sorted(v) for k, v in fan.items()}
def blocker_first(it, fan, ctx):
    """(n, key): the largest number of queued items held by one blocker this item clears; (0, None) for an ordinary item."""
    best = (0, None)
    for k in sorted(item_targets(it, ctx)):
        n = len(fan.get(k, ()))
        if n > best[0]: best = (n, k)
    return best
def blocker_reason(key, items, running, prs_by_repo, ctx=None):
    """Why a blocker still holds, for T3: needs-owner-decision, ready-to-merge (waits for the merge), lane (running / lane wait),
    CI red, review blocking, needs-attention, in-progress. Read from the PR's labels and the owning item's state; no gh call."""
    cut = lambda s: (s or "")[:160]
    if key.startswith("claim:"): return "manual claim in QUEUE.md: the session that claimed it finishes or releases it"
    if key.startswith("item:"):
        i = key[5:]; st = status(i)
        if i in running or (st and st not in TERMINAL): return f"lane: item {i} is running ({st or 'claimed'})"
        if st is None:
            w = sget(i, "waiting") or "not started yet"
            return ("lane wait: " if w.startswith("ready: waiting for a free") else "queued, waiting: ") + cut(w)
        return f"item {i} ended {st}: {cut(sget(i, 'note'))}"
    ctx = ctx or fan_ctx(items, prs_by_repo)
    labels = set()
    for ps in prs_by_repo.values():
        for p in ps or []:
            if p["url"] == key: labels = set(p.get("labels") or [])
    owners = [x["id"] for x in items if ctx["pr"].get(x["id"]) == key]
    live = [i for i in owners if i in running or (status(i) and status(i) not in TERMINAL)]
    if live: return f"lane: item {live[-1]} is working on it ({status(live[-1]) or 'claimed'})"
    owner = owners[-1] if owners else None   # a PR shared by several items: the latest one labels it, as in the loop
    note = sget(owner, "note") or "" if owner else ""
    if "needs-owner-decision" in labels or (owner and merge_signal_for(status(owner) or "queued", note) == "needs-owner-decision"):
        return "needs-owner-decision: Charlie answers the question in the PR's review comment"
    if "ready-to-merge" in labels: return "ready-to-merge: waits for Charlie's merge"
    if "on-hold" in labels: return "on-hold: parked on purpose; T3 decides whether the held items should wait for it"
    clearers = [x["id"] for x in items if x["id"] not in running and status(x["id"]) is None and key in item_targets(x, ctx)]
    if clearers:
        w = sget(clearers[0], "waiting") or "not started yet"
        return ("lane wait: " if w.startswith("ready: waiting for a free") else "continuation waiting: ") + f"{clearers[0]} ({cut(w)})"
    if not owner: return "not a queue PR (hand-made): T3 checks it" + (f" (labels: {', '.join(sorted(labels))})" if labels else "")
    if (sget(owner, "attention-reason") or "").startswith("ci-") or re.search(r"\bCI\b|gates?: ", note): return "CI red: " + cut(note)
    if re.search(r"review still blocking|blocking=[1-9]", note): return "review blocking: " + cut(note)
    if "needs-attention" in labels or status(owner) in ("done-blocked", "failed"): return "needs-attention: " + cut(note or status(owner))
    return "in-progress (CI pending, P4 hold or label not synced yet): " + cut(note)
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
def admission_warnings(rows, now=None):
    """queue-26 admission check for `bqueue add` (warnings only, nothing is refused): (a) a new code row whose areas overlap an open
    PR that already holds >= fan_in_alert queued items (from the runner's last count, state/fan-in.json; the PR's files are read
    for that PR only, with the scheduler's overlap rules); (b) the add makes a dependency chain longer than max_chain items."""
    warns = []; now = now or time.time(); limit = fan_in_alert()
    try: snap = json.load(open(P("state", FAN_IN_FILE)))
    except Exception: snap = {}
    hot = {k: v for k, v in (snap.get("blockers") or {}).items() if not k.startswith(("item:", "claim:")) and v.get("count", 0) >= limit and v.get("number")}
    age = f"runner count of {datetime.datetime.fromtimestamp(snap['updated']).astimezone().strftime('%d %b %H:%M')}" if snap.get("updated") else "runner count"
    code = [r for r in rows if kind_of(r) != "research" and r["repo"] in REPOS]
    for repo in sorted({r["repo"] for r in code}):
        prs = []
        for url, v in sorted(hot.items()):
            if f"/{REPOS[repo]['slug']}/pull/" not in url: continue
            files = pr_files_for(repo, v["number"])
            if files is None: warns.append(f"could not read the files of {pr_ref(url)} (holds {v['count']} items) to check overlap with the new rows"); continue
            prs.append({"number": v["number"], "url": url, "base": v.get("base"), "head": v.get("head"), "files": files})
        for r in [r for r in code if r["repo"] == repo]:
            for key, why in overlap_blocks(r, {}, prs, claims=[]):
                warns.append(f"{r['id']}: {why}, and that PR already holds {hot[key]['count']} queued items ({age}; fan_in_alert {limit}). "
                             "This row would wait behind it too: narrow its areas, split it, or queue it after the PR merges")
    warns += chain_warnings(rows)
    return warns
def pr_files_for(repo, number):
    """Changed files of one PR (the admission check reads only the PRs that hold many items), or None when unreadable."""
    fx = fixture()
    if fx is not None: return next((p["files"] for p in fx.get("prs", {}).get(repo, []) if p["number"] == number), None)
    f = sh(["gh", "api", f"repos/{REPOS[repo]['slug']}/pulls/{number}/files", "--paginate", "--jq", ".[].filename"], timeout=120)
    return f.stdout.split() if f.returncode == 0 else None
def chain_warnings(rows):
    """Dependency chains through a new row that are longer than max_chain (default 4) items. Every item in the chain counts while it
    can still hold the next: queued, held, running, failed, or done with a PR the runner has not yet seen merged or closed."""
    mx = int(SETTINGS.get("max_chain", 4))
    allrows = {x["id"]: x for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)}
    allrows.update({r["id"]: r for r in rows})
    def holds(i):
        if i in {r["id"] for r in rows}: return True
        return not (status(i) in TERMINAL_OK and (not sget(i, "pr") or sget(i, "pr-closed-at")))
    kids = {}
    for x in allrows.values():
        for d in deps_of(x): kids.setdefault(d, []).append(x["id"])
    def longest(i, nxt, path):
        best = [i]
        for j in nxt(i):
            if j in allrows and holds(j) and j not in path:
                p = longest(j, nxt, path | {j})
                if len(p) + 1 > len(best): best = [i] + p
        return best
    out, seen = [], set()
    for r in rows:
        up = longest(r["id"], lambda i: deps_of(allrows[i]), {r["id"]})[::-1]
        down = longest(r["id"], lambda i: kids.get(i, []), {r["id"]} | set(up))
        chain = tuple(up[:-1] + down)
        if len(chain) > mx and chain not in seen:
            seen.add(chain)
            out.append(f"dependency chain of {len(chain)} items (max_chain {mx}): {' -> '.join(chain)}. Each step waits for the one before it to "
                       "be done and merged, so everything after the first waits on one PR at a time: split the work or make the steps independent "
                       "(areas that do not overlap, no depends)")
    return out

# ---------- planning gate (queue-29, T3 t242 + t246, Charlie 12 Dec 2026 03:09 / 03:40) ----------
# Lanes idled because one PR held many others (a hub) and items overlapped: 36 BLOOM items declared protected-changes.md, six
# bark-queue items HOWTO.md and tests/, 49 areas were whole directories. `bqueue plan-check` turns the queue-26 fan-in count into
# a gate. Violations: (a) a blocker holds more than N queued items (fan_in, unchanged); (b) two runnable items of one repo whose
# areas overlap while neither depends on the other; (c) a whole-directory area with no reason in settings dir_area_reasons;
# (d) a depends edge that the prompt or title says exists only because of a shared append-only file (t246). The check only
# reads: it changes no scheduling rule and never the model column. docs/planning-rules.md has the rules.
PLAN_SHARED_RE = re.compile(r"protected-changes|HOWTO\.md|howto\.d|\bledgers?\b|package-index|\bindex(?:\.md| file| page| table)\b|"
                            r"append[- ]only|\bappends? (?:\w+ )?to\b|\bshared (?:\w+ )?(?:file|log|register|ledger|index|document)s?\b", re.I)
PLAN_ONLY_RE = re.compile(r"\bonly (?:because|for|to|so)\b|\bexists? only\b|\bsolely\b|\bpurely\b|\bjust because\b|\bone[\s-]at[\s-]a[\s-]time\b", re.I)
# queue-29b: case-insensitive ("Owns", "Imports"), except API: a lower-case "api" is a path word (docs/api-changelog.md), and
# counting it as a code reason would hide a shared-file-only edge (fail open).
PLAN_CODE_RE = re.compile(r"\b(?:owns?|owned|imports?|exports?|builds? on|extends|calls|(?-i:API)|schema)\b", re.I)
PLAN_THIS_DEP_RE = re.compile(r"\b(?:this|that|the (?:first|second|third|last|other)) (?:dependency|depends|edge)\b", re.I)
def plan_max_fan_in(): return int(SETTINGS.get("plan_max_fan_in", 3))
def live_running(items):
    """Items a runner works on now (a status that is not terminal); `bqueue plan-check` and `bqueue add` run outside the loop."""
    return {x["id"]: x for x in items if status(x["id"]) and status(x["id"]) not in TERMINAL}
def dir_area_reason(id, area):
    """The reason settings dir_area_reasons gives for a whole-directory area of item id ({item id glob: {path: reason}}), or None."""
    cfg = SETTINGS.get("dir_area_reasons") or {}
    if not isinstance(cfg, dict): return None
    for pat, paths in sorted(cfg.items()):
        if not isinstance(paths, dict) or not fnmatch.fnmatch(id, pat): continue
        why = paths.get(area, paths.get(area.rstrip("/")))
        if isinstance(why, str) and why.strip(): return why.strip()
    return None
def prompt_of(it):
    p = os.path.join(PROMPTS, it.get("prompt_file") or "")
    return p if os.path.isfile(p) else None
PLAN_ID_TOKEN_RE = re.compile(r"(?<![\w./-])[a-z0-9]+(?:-[a-z0-9]+)+(?![\w-])")
def shared_file_depends(it, deps, prompt_path=None, ids=()):
    """t246: {dep id: (where, line no, line)} for the depends edges of it that its title or prompt justifies only by a shared
    append-only file (protected-changes.md, HOWTO.md, a ledger or index). A line counts for a dependency when the text after the
    dependency's id, up to the next item id named on the line (a dependency or any id in `ids`: a removed dependency's reason
    must not spill onto the one before it), names a shared file and says "only because", "only for", "one at a time" or the
    like, and gives no code reason (owns, imports, builds on, API, schema). A line that names no item counts for the last
    dependency named in the same paragraph when it says "this dependency" or "the second dependency"."""
    deps = [d for d in deps if d]
    if not deps: return {}
    known = set(ids) | set(deps)
    lines = [("title", 0, it.get("title") or "")]
    path = prompt_path if prompt_path is not None else prompt_of(it)
    if path:
        try: lines += [(path, n, l) for n, l in enumerate(open(path, encoding="utf-8", errors="replace").read().splitlines(), 1)]
        except OSError: pass
    out, last = {}, None
    for where, n, line in lines:
        if where == "title" or not line.strip(): last = None
        if not line.strip(): continue
        hits = [(m.start(), m.group(0)) for m in PLAN_ID_TOKEN_RE.finditer(line) if m.group(0) in known]
        segs = [(d, line[p + len(d):(hits[k + 1][0] if k + 1 < len(hits) else len(line))]) for k, (p, d) in enumerate(hits) if d in deps]
        if not hits and last and PLAN_THIS_DEP_RE.search(line): segs = [(last, line)]
        for d, seg in segs:
            if d not in out and PLAN_SHARED_RE.search(seg) and PLAN_ONLY_RE.search(seg) and not PLAN_CODE_RE.search(seg):
                out[d] = (where, n, line.strip())
        if hits: last = hits[-1][1] if hits[-1][1] in deps else None
    return out
def plan_snapshot_hubs(repos, n):
    """For repos whose open-PR list is unknown here (gh failed, or --offline): the PR blockers of the runner's last count
    (state/fan-in.json) that held more than n items, as [(key, ids, note)]."""
    try: snap = json.load(open(P("state", FAN_IN_FILE)))
    except Exception: return []
    at = datetime.datetime.fromtimestamp(snap["updated"]).astimezone().strftime("%d %b %H:%M") if snap.get("updated") else "?"
    slugs = [REPOS[r]["slug"] for r in repos if r in REPOS]
    return [(k, list(v.get("items") or []), f"runner count of {at}") for k, v in sorted((snap.get("blockers") or {}).items())
            if any(f"/{s}/pull/" in k for s in slugs) and len(v.get("items") or []) > n]
def plan_check(items, running, prs_by_repo, n=None, fan=None, ctx=None, prompt_path=None, focus=None):
    """The planning gate (queue-29). Returns {n, hubs: [(key, ids, note)], overlaps: [(a, b, area_a, area_b)], dirs: [(id, area)],
    chains: [(id, dep, where, line_no, line)], unknown: [repos], queued, runnable}. fan defaults to fan_in(items, running,
    prs_by_repo) (the loop passes its own count). A repo whose list is None adds no PR overlaps (and is listed in unknown).
    focus (a set of ids, `bqueue add`): keep only the violations that involve one of them."""
    n = plan_max_fan_in() if n is None else int(n)
    ctx = ctx or fan_ctx(items, prs_by_repo)
    fan = fan_in(items, running, prs_by_repo, ctx) if fan is None else fan
    pp = prompt_path or prompt_of
    queued = [x for x in items if x["id"] not in running and status(x["id"]) is None]
    unknown = sorted(r for r, v in prs_by_repo.items() if v is None)
    hubs = [(k, list(v), "") for k, v in sorted(fan.items(), key=lambda kv: (-len(kv[1]), kv[0])) if len(v) > n]
    seen = {k for k, _v, _w in hubs}
    hubs += [h for h in plan_snapshot_hubs(unknown, n) if h[0] not in seen]
    code = [x for x in queued if kind_of(x) != "research" and x["repo"] in REPOS]
    runnable = [x for x in code if not any(True for _ in dep_blocks(x))]
    overlaps = []
    for i, a in enumerate(runnable):
        for b in runnable[i + 1:]:
            if a["repo"] != b["repo"] or b["id"] in deps_of(a) or a["id"] in deps_of(b): continue
            ov = any_overlap(areas_of(a), areas_of(b))
            if ov: overlaps.append((a["id"], b["id"], ov[0][0], ov[0][1]))
    dirs = [(x["id"], ar) for x in code for ar in areas_of(x) if ar.endswith("/") and not dir_area_reason(x["id"], ar)]
    chains, ids = [], {x["id"] for x in items} | {x["id"] for x in parse_tsv(HELD_TSV)}
    for x in queued:
        open_deps = [d for d, _k, _w in dep_blocks(x)]
        for d, (where, ln, line) in sorted(shared_file_depends(x, open_deps, pp(x), ids).items()):
            chains.append((x["id"], d, relhome(where) if where != "title" else "title", ln, line))
    if focus is not None:
        f = set(focus)
        hubs = [h for h in hubs if h[0][5:] in f and h[0].startswith("item:") or f & set(h[1])]
        overlaps = [o for o in overlaps if o[0] in f or o[1] in f]
        dirs = [d for d in dirs if d[0] in f]
        chains = [c for c in chains if c[0] in f]
    return {"n": n, "hubs": hubs, "overlaps": overlaps, "dirs": dirs, "chains": chains, "unknown": unknown,
            "queued": len(queued), "runnable": len(runnable)}
def plan_total(r): return len(r["hubs"]) + len(r["overlaps"]) + len(r["dirs"]) + len(r["chains"])
def plan_counts(r):
    return (f"{len(r['hubs'])} blocker(s) holding more than {r['n']}, {len(r['overlaps'])} runnable overlap pair(s), "
            f"{len(r['dirs'])} directory area(s) without a reason, {len(r['chains'])} depends edge(s) with no code reason")
def plan_table(r):
    """The plan-check table: blockers (count, held ids), overlapping runnable pairs (shared path), directory areas without a
    reason, depends edges justified only by a shared file (with the prompt line)."""
    L = [f"plan-check: N={r['n']}; {r['queued']} queued, {r['runnable']} runnable"]
    if r["unknown"]:
        L.append(f"note: open-PR list unknown for {', '.join(r['unknown'])}: PR overlaps there are not counted live; PR blockers "
                 "from the runner's last count (state/fan-in.json) are listed instead")
    L += ["", f"## a. blockers holding more than {r['n']} queued items: {len(r['hubs'])}"]
    if r["hubs"]: L.append("blocker\tcount\theld")
    for k, ids, note in r["hubs"]:
        L.append(f"{blocker_label(k)}\t{len(ids)}\t{', '.join(ids)}" + (f"\t({note})" if note else ""))
    L += ["", f"## b. runnable items whose areas overlap (same repo, neither depends on the other): {len(r['overlaps'])}"]
    if r["overlaps"]: L.append("item\titem\tshared path")
    for a, b, x, y in r["overlaps"]: L.append(f"{a}\t{b}\t{x if x == y else x + ' / ' + y}")
    L += ["", f"## c. whole-directory areas without a reason in settings dir_area_reasons: {len(r['dirs'])}"]
    for id, ar in r["dirs"]: L.append(f"{id}\t{ar}")
    L += ["", f"## d. depends edges with no code reason (only a shared file, t246): {len(r['chains'])}"]
    for id, d, where, ln, line in r["chains"]: L.append(f"{id} -> {d}\t{where}" + (f":{ln}" if ln else "") + f"\t{line[:300]}")
    L += ["", f"summary: {plan_counts(r)}; {plan_total(r)} violation(s)"]
    return "\n".join(L)
def plan_json(r):
    return {"n": r["n"], "queued": r["queued"], "runnable": r["runnable"], "unknown_repos": r["unknown"], "violations": plan_total(r),
            "hubs": [{"blocker": k, "label": blocker_label(k), "count": len(ids), "held": ids, "note": note} for k, ids, note in r["hubs"]],
            "overlaps": [{"a": a, "b": b, "area_a": x, "area_b": y} for a, b, x, y in r["overlaps"]],
            "dirs": [{"id": i, "area": ar} for i, ar in r["dirs"]],
            "chains": [{"id": i, "depends": d, "where": w, "line_no": ln, "line": line} for i, d, w, ln, line in r["chains"]]}
def plan_prs(items, offline=False, repos=None):
    """Open-PR lists for plan-check: the repos of queued items (or `repos`). offline: none read (all unknown), and no gh call is
    made for merge states either (the gh budget is set to 0, so an unread merge counts as not merged, as in the loop)."""
    repos = sorted(repos if repos is not None else {x["repo"] for x in items if status(x["id"]) is None and x["repo"] in REPOS})
    if offline:
        _gh_budget["left"] = 0
        return {r: None for r in repos}
    return {r: open_prs(r) for r in repos}
def cmd_plan_check(a):
    """`bqueue plan-check [--n N] [--json] [--offline]`: read-only. Exit 1 with violations, 2 when none were found but a PR list
    was unknown (the check is incomplete), else 0."""
    items = parse_tsv(QUEUE_TSV)
    r = plan_check(items, live_running(items), plan_prs(items, offline=a.offline), n=a.n)
    print(json.dumps(plan_json(r), indent=1) if a.json else plan_table(r))
    sys.exit(1 if plan_total(r) else 2 if r["unknown"] else 0)
def merge_first(it, fan, ctx):
    """queue-29 merge-first: (n, PR) for the biggest open PR this item continues (reviews, fixes, adopts: item_targets) that holds
    >= merge_first_min (default 2) queued items; (0, None) otherwise. The loop sorts these before any new implementation."""
    lim = int(SETTINGS.get("merge_first_min", 2)); best = (0, None)
    for k in sorted(item_targets(it, ctx)):
        if k.startswith(("item:", "claim:")): continue
        c = len(fan.get(k, ()))
        if c >= lim and c > best[0]: best = (c, k)
    return best
_PLAN = {"at": 0.0, "line": ""}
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
def plan_add_check(rows, src_dir):
    """`bqueue add`: the planning gate on the incoming rows against the live queue. Returns (report, why-incomplete or None)."""
    live = parse_tsv(QUEUE_TSV); new = {r["id"] for r in rows}
    allitems = live + [dict(r) for r in rows]
    by_id = {x["id"]: x for x in allitems}
    repos, todo, seen = set(), list(new), set()
    while todo:   # the new rows' repos and those of every queued item they depend on (transitive holds come through there)
        i = todo.pop()
        if i in seen or i not in by_id: continue
        seen.add(i); x = by_id[i]
        if x["repo"] in REPOS: repos.add(x["repo"])
        todo += [d for d in deps_of(x) if d in by_id and (d in new or status(d) is None)]
    prs = plan_prs(allitems, repos=repos)
    pp = lambda it: find_prompt(src_dir, it["prompt_file"]) if it["id"] in new else prompt_of(it)
    r = plan_check(allitems, live_running(live), prs, prompt_path=pp, focus=new)
    return r, (f"open-PR list unknown for {', '.join(r['unknown'])}" if r["unknown"] else None)

def adopt_own_pr(it, prs):
    """If an open PR's head is this item's own queue branch (queue/<id>-...), e.g. a manual session did the item,
    adopt it: the runner reviews and labels that PR instead of waiting on it forever."""
    id = it["id"]
    if sget(id, "pr") or not prs: return
    for pr in prs:
        if re.fullmatch(rf"queue/{re.escape(id)}-\d{{4}}-\d{{2}}-\d{{2}}", pr.get("head") or ""):
            sset(id, "pr", pr["url"]); sset(id, "branch", pr["head"])
            log(f"{id}: adopted existing PR {pr['url']} on its own branch {pr['head']}; it will be reviewed, not re-implemented")
            return
def acquire_runner_lock():
    os.makedirs(STATE, exist_ok=True)
    fh = open(P("state", "runner.lock"), "w")
    try: fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: print("bqueue runner already running"); sys.exit(0)
    fh.write(str(os.getpid())); fh.flush(); _IS_RUNNER[0] = True; return fh
_IS_RUNNER = [False]

def model_label(it):
    rn = resolve_model(it["model"]) or {}
    k = " [research]" if kind_of(it) == "research" else ""
    return (it["model"] if rn.get("model", it["model"]) == it["model"] else f"{it['model']} ({rn['model'].split('/')[-1]})") + k
STALL_STATE = {"alert": "", "logged": 0.0}
HEARTBEAT_FILE = P("state", "loop-heartbeat")
def write_heartbeat():
    open(HEARTBEAT_FILE, "w").write(f"{int(time.time())}\n")
def check_stall(items, ready_free, held_by_host, global_reason_text):
    """Start watchdog (owner 9 Dec: a stall must be visible, never silent). Alert when nothing has started for stall_alert_minutes
    while runnable items wait for a free lane that exists, or the runner is held by a global reason (STOP, wait-for-process).
    Shown at the top of STATUS.md / `bqueue status`, written to state/stall-alert and logged every 15 minutes."""
    cfg = host_cfg(); idle_s = time.time() - last_start_ts(); msg = ""
    if idle_s > cfg["stall_alert_minutes"] * 60:
        if ready_free:
            why = (f"{len(held_by_host)} held by the host guard" if held_by_host else "lanes free but not claimed (see the log)")
            msg = f"STALL: nothing has started for {int(idle_s // 60)} min while {len(ready_free)} runnable item(s) wait ({why}): {', '.join(ready_free[:4])}"
        elif global_reason_text:
            msg = f"STALL: nothing has started for {int(idle_s // 60)} min; global hold: {global_reason_text}"
    STALL_STATE["alert"] = msg
    try:
        if msg: open(P("state", "stall-alert"), "w").write(msg + "\n")
        elif os.path.exists(P("state", "stall-alert")): os.remove(P("state", "stall-alert"))
    except Exception: pass
    if msg and time.time() - STALL_STATE["logged"] > 900: STALL_STATE["logged"] = time.time(); log(msg)
def status_note(id, st):
    """The STATUS.md Note. queued: the waiting reason; terminal: the outcome note. queue-03 (research-12 F4): every other status
    (claimed, preparing, implementing, reviewing, re-review-N, fix-N, rate-limited, researching ...) shows the current phase and
    reviewer (state/<id>/phase, written by run_agent), the waiting reason (state/<id>/waiting, written by wait_pause) and the note."""
    if st == "queued": return sget(id, "waiting") or ""
    if st in TERMINAL: return sget(id, "note") or ""
    w = sget(id, "waiting"); n = sget(id, "note")
    parts = ["phase: " + (sget(id, "phase") or f"{st} (no agent running)")]
    if w: parts.append("WAITING: " + w)
    if n: parts.append(n)
    return "; ".join(parts)
def render_status(items, reason, workers, brake, fan_lines=None, plan_line=None):
    """fan_lines (queue-26): (the "- Blockers:" header line, the "Waiting for Charlie / T3" fan-in alert section lines).
    plan_line (queue-29): the hourly plan-check counts line."""
    try: red = main_red_status_line()   # queue-30 (t248): a red main is the first thing in STATUS.md
    except Exception as e: red = f"**P0: main red** (details unavailable: {str(e)[:80]})"
    L = ["# Bark queue status", ""] + ([red, ""] if red else []) + [f"- Updated: {now_s()}", f"- Runner: pid {os.getpid()}; slots: Claude {SETTINGS['claude_slots']}{pace_status_note()}, OpenCode {SETTINGS['opencode_slots']}; fix rounds max {SETTINGS['max_fix_rounds']}",
         "- Pool pauses: " + "; ".join(f"{p} until " + datetime.datetime.fromtimestamp(pause_until(p)).astimezone().strftime("%a %d %b %H:%M %Z") for p in ("claude", "opencode") if pause_until(p) > time.time()) if any(pause_until(p) > time.time() for p in ("claude", "opencode")) else "- Pool pauses: none",
         f"- Global: {reason or 'running'}",
         f"- Host: {host_line()}",
         f"- Last start: {max(0, int((time.time() - last_start_ts()) // 60))} min ago" + (f"; **{STALL_STATE['alert']}**" if STALL_STATE.get("alert") else ""),
         "- Waiting on: " + ("; ".join(f"{n} {k}" for k, n in sorted(blocker_summary(items).items(), key=lambda kv: -kv[1])) or "nothing queued"),
         f"- Brake: {brake[0]} of {brake[1]} queue PRs wait on Charlie (ready-to-merge or needs-owner-decision); {brake[2]} of {brake[3]} queue PRs open in total (no new code starts at either limit)"]
    if fan_lines: L.append(fan_lines[0])
    if plan_line: L.append(plan_line)
    L += [f"- STOP file: `touch {STOPFILE}` stops new starts; `rm` it to resume.", ""]
    if fan_lines and fan_lines[1]: L += fan_lines[1]
    try:
        ready = ready_items(items)
        if ready:
            L += ["## Merge now (clean review: out of draft, labeled `ready-to-merge`)", ""] + \
                 [f"- {id}: {url}" + (" (still draft: run `bqueue labels`)" if info and info.get("isDraft") else "") for id, url, info in ready] + [""]
        L += ["Only merge PRs that are out of draft and labeled `ready-to-merge`. On bark-recon the `gates` check shows the trunk's known red line (`whole:packages/execution/`) until #52 merges and records its digest; the runner labels `ready-to-merge` only when every other gate is green.", ""]
    except Exception as e:
        L += [f"(merge-now list unavailable: {str(e)[:120]})", ""]
    owner_of = {sget(it["id"], "pr"): it["id"] for it in items if sget(it["id"], "pr")}
    ask = [(it["id"], sget(it["id"], "pr")) for it in items if sget(it["id"], "pr") and owner_of.get(sget(it["id"], "pr")) == it["id"] and not sget(it["id"], "owner-approved") and not sget(it["id"], "cleared")
           and merge_signal_for(status(it["id"]) or "queued", sget(it["id"], "note") or "") == "needs-owner-decision"]
    if ask: L += ["## Waiting for Charlie's decision (labeled `needs-owner-decision`; the question is in the PR's review comment)", ""] + [f"- {i}: {u}" for i, u in ask] + [""]
    L += ["| ID | Status | Model | PR | Note |", "|---|---|---|---|---|"]
    for it in items:
        id = it["id"]; st = status(id) or "queued"
        note = status_note(id, st); lim = 120 if st in TERMINAL or st == "queued" else 320
        if sget(id, "owner-approved"): note = "owner-approved: " + (sget(id, "owner-approved") or "").splitlines()[0][:90]
        elif sget(id, "cleared") and st == "done-blocked": note = "blocker cleared: " + (sget(id, "cleared") or "").splitlines()[0][:90]
        L.append(f"| {id} | {st} | {model_label(it)} | {sget(id,'pr') or '-'} | {(note or '').replace('|', '/')[:lim]} |")
    open(P("STATUS.md.tmp"), "w").write("\n".join(L) + "\n"); os.replace(P("STATUS.md.tmp"), P("STATUS.md"))

def requeue_interrupted(items):
    """Items left mid-run by a dead runner resume from their worktree: only the status goes; the round state in state/<id>/
    (review-round, fix-rounds, review-verdicts.json, fix-pending.json) stays, so _run_item continues at the recorded round."""
    for it in items:
        st = status(it["id"])
        if st and st not in TERMINAL:
            rnd = sget(it["id"], "review-round"); fx = sget(it["id"], "fix-rounds")
            log(f"{it['id']}: was '{st}' when the runner stopped; will resume" + (f" (review round {rnd}, {fx or 0} fix round(s) used)" if rnd or fx else ""))
            os.remove(P("state", it["id"], "status"))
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
_last_prune = 0
WT_ENDED = ("done", "done-blocked", "no-changes", "failed")
def worktree_kept(id):
    """queue-09: settings worktree_keep = item-id globs (fnmatch) whose worktrees are never pruned; ["*"] turns pruning off."""
    g = SETTINGS.get("worktree_keep") or []
    return any(fnmatch.fnmatch(id, x) for x in ([g] if isinstance(g, str) else g))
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
                if DRY: add("wait", "PR state not read in a dry run (no pr-closed-at recorded)"); continue
                r = sh(["gh", "pr", "view", sget(id, "pr"), "--json", "state,closedAt"], timeout=60)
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
        r = git(agent_repo_path(it["repo"]) if in_agent_root(wt) else REPOS[it["repo"]]["path"], "worktree", "remove", "--force", wt)   # --force only drops ignored files (node_modules, dist): the tree is clean
        if r.returncode == 0:
            sset(id, "wt-removed", now_s()); log(f"{id}: worktree {wt} removed ({days} days after the item ended; owner B2)"); add("removed", f"ended more than {days} days ago")
        else: log(f"{id}: worktree remove failed: {r.stderr.strip()[:150]}"); add("failed", r.stderr.strip()[:150])
    return plan
def _loop_once(workers, running):
    if True:
        reload_settings()
        for id in [i for i, t in workers.items() if not t.is_alive()]: workers.pop(id); running.pop(id, None)
        items = parse_tsv(QUEUE_TSV)
        try: prune_worktrees(items)
        except Exception as e: log(f"worktree prune failed: {str(e)[:150]}")
        try: sweep_tmp(items)
        except Exception as e: log(f"tmp sweep failed: {str(e)[:150]}")
        try: trunk_baseline_tick()   # queue-10: one trunk-check run per new trunk SHA, in the background
        except Exception as e: log(f"trunk baseline start failed: {str(e)[:150]}")
        try: main_red_tick()   # queue-30 (t248): MAIN-RED log line per hour and its report once per failing main commit
        except Exception as e: log(f"main-red check failed: {str(e)[:150]}")
        try: pace_tick()   # queue-21: usage pacing every pace.minutes, in the background
        except Exception as e: log(f"pace step start failed: {str(e)[:150]}")
        pending = [it for it in items if status(it["id"]) is None]
        if not pending and not workers:
            log("queue empty; stopping. No new prompts are generated automatically."); sync_md()
            render_status(items, "finished (list empty)", workers, (0, SETTINGS["brake_open_prs"], 0, SETTINGS.get("brake_total_prs", SETTINGS["brake_open_prs"]))); return True
        reason = global_reason(items)   # STOP file / wait-for-process gate only (applies to every pool)
        gh_budget_reset()   # queue-02: at most gh_calls_per_poll scheduler gh calls in this poll
        prs_by_repo = {r: open_prs(r) for r in sorted({it["repo"] for it in pending if it["repo"] in REPOS})}
        unknown = unknown_repo_reasons(prs_by_repo)
        for r, why in unknown.items(): gh_note("unknown-prs:" + r, f"{r}: {why}")
        if _gh_budget["refused"]: gh_note("gh-budget", f"gh call budget for this poll used up ({SETTINGS.get('gh_calls_per_poll', 20)} calls, {_gh_budget['refused']} refused); the rest waits for the next poll")
        ow, bc, brake_unknown = brake_counts(items, prs_by_repo)
        bc += len([i for i in workers if not sget(i, "pr") and kind_of(running[i]) != "research"])  # running code items will open a PR
        total_cap = SETTINGS.get("brake_total_prs", SETTINGS["brake_open_prs"])
        brake = bool(brake_unknown) or ow >= SETTINGS["brake_open_prs"] or bc >= total_cap
        brake_why = (f"brake: open-PR list of {', '.join(brake_unknown)} never read, so the queue PR count is unknown (fail closed, queue-02)" if brake_unknown
                     else f"brake: {ow} queue PRs wait on Charlie (limit {SETTINGS['brake_open_prs']})" if ow >= SETTINGS["brake_open_prs"]
                     else f"brake: {bc} queue PRs open in total (safety cap {total_cap})")
        pool_used = {"claude": 0, "opencode": 0, "haiku": 0}
        for i in workers: pool_used[item_provider(running[i])] += 1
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
            fctx = fan_ctx(items, prs_by_repo)
            fan = fan_in(items, running, prs_by_repo, fctx)
            alerts = fan_in_track(fan, items, running, prs_by_repo, complete=all(v is not None for v in prs_by_repo.values()), ctx=fctx)
            first = {it["id"]: blocker_first(it, fan, fctx) for it in pending}
            mfirst = {it["id"]: merge_first(it, fan, fctx) for it in pending}   # queue-29: review/fix work on a PR that holds >= 2 items
        except Exception as e: log(f"fan-in count failed (scheduling in file order): {type(e).__name__}: {str(e)[:150]}")
        # queue-29 merge-first fast lane: the review/fix work (continuations, rev-fable-*, an item's own PR) of a PR that holds
        # merge_first_min or more queued items sorts before any new implementation, so the first free lane of the loop (one start
        # per pool per loop) goes to it; within each group blocker-first (queue-26) orders as before; file order breaks ties
        pending.sort(key=lambda x: (0 if mfirst.get(x["id"], (0, None))[0] else 1,
                                    -first.get(x["id"], (0, None))[0],   # blocker-first; stable sort, so file order breaks ties
                                    0 if item_provider(x) in ("claude", "haiku") else tier_rank.get((resolve_model(x["model"]) or {}).get("tier"), 2)))
        if not reason:
            opencode_usage_note()
            started = set()
            for it in pending:
                pool = item_provider(it)
                cap = SETTINGS.get(f"{pool}_slots", SETTINGS["claude_slots"])
                full = pool_used[pool] >= cap or pool in started   # one start per pool per loop, so the load reading stays true (bq2-006)
                if time.time() < pause_until(pool):
                    r = f"{pool} usage-limit pause until " + datetime.datetime.fromtimestamp(pause_until(pool)).astimezone().strftime("%H:%M %Z")
                elif pool == "opencode" and load_high:
                    r = f"server load high ({load_per_cpu():.1f} per CPU); holding OpenCode starts so Claude work keeps its speed"
                elif pool in ("claude", "haiku") and claude_load_high:
                    r = f"server load very high ({load_per_cpu():.1f} per CPU); holding Claude starts"
                elif it["repo"] in unknown:   # queue-02: nothing starts in a repo whose open-PR list is unknown, research included
                    r = unknown[it["repo"]]
                elif brake and kind_of(it) != "research":
                    r = brake_why
                else:
                    if not full: adopt_own_pr(it, prs_by_repo.get(it["repo"]))
                    r = item_reason(it, items, running, prs_by_repo)
                if not r and full: r = f"ready: waiting for a free {pool} lane ({cap} in use)"   # audit 2026-12-08: stale reasons stayed in the status
                if not r:
                    ready_free.append(it["id"])
                    r = host_hold_reason(pool)   # load guard v2: only an item that is otherwise ready can be held, and only as a throttle
                    if r: held_by_host.append(it["id"])
                if r:
                    if sget(it["id"], "waiting") != r: sset(it["id"], "waiting", r); log(f"{it['id']}: waiting - {r}")
                    continue
                sset(it["id"], "waiting", ""); sset(it["id"], "claimed", f"queue-runner {now_s()}")
                bf = first.get(it["id"], (0, None)); mf = mfirst.get(it["id"], (0, None))
                setstatus(it["id"], "claimed"); log(f"{it['id']}: claimed and started ({pool} pool)"
                                                    + (f"; blocker-first: clears {blocker_label(bf[1])}, which holds {bf[0]} queued item(s)" if bf[0] else "")
                                                    + (f"; merge-first: works on {blocker_label(mf[1])}, which holds {mf[0]} queued item(s)" if mf[0] else ""))
                t = threading.Thread(target=run_item, args=(it,), daemon=True); workers[it["id"]] = t; running[it["id"]] = it; t.start()
                pool_used[pool] += 1; started.add(pool); note_start(); host_note_start(pool)
                time.sleep(2)
        if time.time() - _resync[0] > SETTINGS.get("label_resync_seconds", 600):
            _resync[0] = time.time()
            owner_of = {}   # a PR shared by several items (fold-11 then fold-11b on #11): only the latest item labels it (audit 2026-12-09)
            for it in items:
                if sget(it["id"], "pr"): owner_of[sget(it["id"], "pr")] = it["id"]
            for it in items:
                i = it["id"]; u = sget(i, "pr")
                if u and owner_of.get(u) == i and u not in _final_prs and status(i) in TERMINAL_OK and kind_of(it) != "research":
                    try:
                        if sync_merge_label(i) == "closed": _final_prs.add(u)
                    except Exception as e: log(f"{i}: label resync failed: {str(e)[:150]}")
        try: write_heartbeat(); check_stall(items, ready_free if not reason else [], held_by_host, reason)
        except Exception as e: log(f"stall check failed: {type(e).__name__}: {str(e)[:100]}")
        try: fan_lines = fan_in_status_lines(fan, alerts, items, running, prs_by_repo, fctx)
        except Exception as e: fan_lines = (f"- Blockers: (unavailable: {str(e)[:120]})", [])
        try: plan_line = plan_status_tick(items, running, prs_by_repo, fan, fctx) if fctx else None   # queue-29: hourly, counts only
        except Exception as e: plan_line = f"- Plan check: (unavailable: {type(e).__name__}: {str(e)[:120]})"
        render_status(items, reason, workers, (ow, SETTINGS["brake_open_prs"], bc, total_cap), fan_lines, plan_line); sync_md()
        return False
_resync = [0.0]

# ---------- gate-11 commit subjects (bark-recon, and BLOOM after the import) ----------
# bark-recon scripts/check-commit-scope.mjs:110,116-136 @ 41f1fabd classifies only these runner subjects (plus Sol, Astra and
# runner-branch subjects the queue never writes). The push run on main checks event.before..HEAD, so one other subject turns it red.
GATE11_SUBJECT_RE = re.compile(r"^(fix\(review-<id>\)|review\(<id>\)|ci\(<id>\)): ")
def bloom_imported():
    """settings.bloom_imported: only a JSON true turns it on (a typo or a string keeps the pre-import behaviour)."""
    return SETTINGS.get("bloom_imported") is True
def gate11_repos(): return {"bark-recon"} | ({"BLOOM"} if bloom_imported() else set())
def subject_needs_gate11(it):
    """A BLOOM code row whose subject gate 11 would reject, once the import is on main. Never true while bloom_imported is off."""
    return (bloom_imported() and it.get("repo") == "BLOOM" and kind_of(it) != "research"
            and it.get("commit_subject", "-") not in ("-", "") and not GATE11_SUBJECT_RE.match(it["commit_subject"]))
def bloom_subject_new(subject):
    """docs(<id>): <summary> -> ci(<id>): <summary>; the text after the first 'type(scope): ' is kept.
    None when the subject has no 'type(scope): ' prefix: its text would be lost, so the row is flagged for T3, never rewritten."""
    m = re.match(r"^[A-Za-z][\w-]*(?:\([^)]*\))?!?: (.+)$", subject)
    return "ci(<id>): " + m.group(1) if m else None
STARTED_STATE_KEYS = ("status", "pr", "branch", "pushed-sha")
def bloom_row_started(it):
    """Why a row counts as started ([] if it has not): any of state/<id>/status, pr, branch, pushed-sha exists, or the row
    adopts an existing branch. A runner restart can leave pr and branch with no status, so status alone is not enough."""
    why = []
    st = status(it["id"])
    if st: why.append(f"status {st}")
    else:   # no status: the other state files still prove the row ran (an empty status file counts too)
        keys = [k for k in STARTED_STATE_KEYS if os.path.exists(os.path.join(P("state", it["id"]), k))]
        if keys: why.append("state " + ", ".join(keys))
    if it.get("adopt") not in ("-", "", None): why.append("adopts " + it["adopt"].split("|", 1)[-1])
    return why
PROMPT_SUBJECT_RE = re.compile(r"\b([a-z]+)\(([^()\s`]*)\)!?: ")
def prompt_bad_subjects(it):
    """Commit subjects the row's prompt file names in its own text that gate 11 would reject (the row's id counts as <id>).
    build_prompts tells the implementer the runner's subject wins; this list is for T3 to read, prompts are never rewritten."""
    try: text = open(os.path.join(PROMPTS, it["prompt_file"]), encoding="utf-8").read()
    except OSError: return []
    bad = []
    for typ, scope in PROMPT_SUBJECT_RE.findall(text):
        s = f"{typ}({scope.replace(it['id'], '<id>')})"
        if not GATE11_SUBJECT_RE.match(s + ": ") and s not in bad: bad.append(s)
    return bad
def bloom_subject_plan():
    """(path, changes, skipped, unparsed, prompts) per queue file. changes: [(line_no, id, old, new)] for BLOOM rows not yet
    started (bloom_row_started); skipped: [(id, why, pr)] for BLOOM rows that need the change but have started, including rows
    that adopt an existing branch (their history is left alone and checked by hand); unparsed: [(line_no, id, subject)] for
    rows not started whose subject has no 'type(scope): ' prefix (flagged, never rewritten, so their text is not lost);
    prompts: [(line_no, id, prompt_file, [subjects])] for pending BLOOM code rows whose prompt text names a rejected subject."""
    plan = []
    for path in (QUEUE_TSV, HELD_TSV):
        changes, skipped, unparsed, prompts = [], [], [], []
        for it in parse_tsv(path):
            if it.get("repo") != "BLOOM" or kind_of(it) == "research": continue
            started = bloom_row_started(it)
            if not started:
                bad = prompt_bad_subjects(it)
                if bad: prompts.append((it["_line"], it["id"], it["prompt_file"], bad))
            if not subject_needs_gate11(it): continue
            if started: skipped.append((it["id"], "; ".join(started), sget(it["id"], "pr") or "-")); continue
            new = bloom_subject_new(it["commit_subject"])
            if new is None: unparsed.append((it["_line"], it["id"], it["commit_subject"])); continue
            changes.append((it["_line"], it["id"], it["commit_subject"], new))
        plan.append((path, changes, skipped, unparsed, prompts))
    return plan
def rewrite_subjects(path, changes):
    """Rewrite only column 8 (commit_subject) of the given lines; every other byte of the file stays as it was.
    A timestamped backup is written first. Returns the backup path. Refuses if the file changed since it was planned."""
    rd = lambda q: open(q, encoding="utf-8", newline="").read()   # exact bytes: no newline translation
    old = rd(path)
    lines = old.split("\n")
    ci = COLS.index("commit_subject")
    for n, id, was, new in changes:
        f = lines[n - 1].split("\t")
        if f[0] != id or len(f) <= ci or f[ci] != was:
            raise SystemExit(f"{os.path.basename(path)} line {n} is not {id} with subject {was} any more; nothing written")
        f[ci] = new; lines[n - 1] = "\t".join(f)
    bak = path + ".bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-bloom-subjects"
    k = 1
    while os.path.exists(bak): bak = bak.rsplit("~", 1)[0] + f"~{k}"; k += 1
    shutil.copy2(path, bak)
    if rd(bak) != old: raise SystemExit(f"backup {bak} does not match {path}; nothing written")
    if rd(path) != old: raise SystemExit(f"{path} changed while it was being rewritten; nothing written (backup {bak})")
    write_rows(path, "\n".join(lines))
    return bak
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
        if not resolve_model(it["model"]): errs.append(f"{loc}: unknown model {it['model']} (known: {', '.join(MODELS)} or claude:<m> / opencode:<m>)")
        if it["model"] == "sonnet" or it["model"].endswith(":sonnet"): errs.append(f"{loc}: sonnet is not used (owner decision 7 Dec 20:24)")
        if haiku_retired(it["model"]) or haiku_retired((MODELS.get(it["model"]) or {}).get("model", "")): errs.append(f"{loc}: Haiku is retired (owner 9 Dec 22:28); use opus")
        rm = str(it.get("review_model") or "-").strip()   # queue-03: optional 12th column
        if rm not in ("", "-"):
            if not resolve_model(rm): errs.append(f"{loc}: unknown review_model {rm} (known: {', '.join(MODELS)} or claude:<m> / opencode:<m>)")
            if rm == "sonnet" or rm.endswith(":sonnet"): errs.append(f"{loc}: review_model sonnet is not used (owner decision 7 Dec 20:24)")
            if haiku_retired(rm) or haiku_retired((MODELS.get(rm) or {}).get("model", "")): errs.append(f"{loc}: review_model Haiku is retired (owner 9 Dec 22:28)")
        if not areas_of(it) and kind_of(it) != "research": errs.append(f"{loc}: areas required")
        if not find_prompt(src_dir, it["prompt_file"]): errs.append(f"{loc}: prompt file {it['prompt_file']} not found")
        if it["commit_subject"] == "-" and kind_of(it) != "research": errs.append(f"{loc}: commit_subject required")
        # bark-recon gate 11 classifies only these subjects (9 Dec 2026: docs(<id>) subjects failed #54, #55, #57);
        # once bark-recon is imported into BLOOM (setting bloom_imported), BLOOM main runs the same gate (import-04 F2)
        if it.get("repo") in gate11_repos() and it["commit_subject"] != "-" and not GATE11_SUBJECT_RE.match(it["commit_subject"]):
            errs.append(f"{loc}: {it['repo']} commit_subject must be fix(review-<id>), review(<id>) or ci(<id>) (gate 11 rejects others)")
        if it["adopt"] not in ("-", "") and "|" not in it["adopt"]: errs.append(f"{loc}: adopt must be worktree|branch or -")
    for d in [dd for it in rows for dd in deps_of(it)]:
        if d not in existing_ids and d not in seen: errs.append(f"depends on unknown id {d}")
    allrows = parse_tsv(QUEUE_TSV) + rows
    for i, a in enumerate(rows):
        for b in allrows:
            if a is b or b["id"] == a["id"] or a["repo"] != b["repo"]: continue
            if b["id"] in deps_of(a) or a["id"] in deps_of(b): continue
            ov = any_overlap(areas_of(a), areas_of(b))
            if ov: warns.append(f"{a['id']} and {b['id']} declare overlapping areas {ov[0][0]} / {ov[0][1]} (the runner will serialise them)")
    return errs, warns
def find_prompt(sd, name):
    for d in (sd, os.path.join(sd, "prompts"), PROMPTS):
        if os.path.exists(os.path.join(d, name)): return os.path.join(d, name)
    return None
def write_rows(path, rows_text):
    with open(path + ".tmp", "w") as f: f.write(rows_text)
    os.replace(path + ".tmp", path)
HEADER = "#" + "\t".join(COLS) + "\n"
def plan_gate(rows, src_dir, override=None, verb="add"):
    """queue-29 item 2: the plan-check rules on the incoming rows against the live queue. Every violation the rows take part in
    is printed. settings plan_gate_add "refuse" (the default since queue-29b, T3 t250; a missing key refuses too): the add or
    release is refused (exit 2, nothing written) unless --plan-override "<reason>" is given; the override and its reason go to
    logs/runner.log. A check that cannot finish (an unknown PR list, an error) refuses too (fail closed). "warn": the
    violations are printed as warnings and the rows are added."""
    override = " ".join(str(override or "").split())
    refuse = str(SETTINGS.get("plan_gate_add", "refuse")).lower() != "warn"
    try: r, incomplete = plan_add_check(rows, src_dir)
    except Exception as e: r, incomplete = None, f"plan-check failed ({type(e).__name__}: {str(e)[:120]})"
    lines = []
    if r is not None and plan_total(r):
        lines += [ln for ln in plan_table(r).splitlines()[1:] if ln and not ln.startswith(("note:", "summary:"))]
    if incomplete: lines.append(f"incomplete: {incomplete}")
    if not lines: return
    tag = "plan-check" if refuse else "warn (plan-check)"
    for ln in lines: print(f"{tag}: {ln}")
    if not refuse: return
    what = plan_counts(r) if r is not None else incomplete
    if not override:
        print(f"refused by the planning gate (queue-29): {what}" + (f"; {incomplete}" if incomplete and r is not None else "") +
              ". Narrow the areas, split the rows, add a dir_area_reasons entry, or give --plan-override \"<reason>\" (logged). "
              "Rules: docs/planning-rules.md. " + ("Nothing added" if verb == "add" else "Nothing released"))
        sys.exit(2)
    who = os.environ.get("SUDO_USER") or getpass.getuser()
    log(f"plan-check override on {verb} of {', '.join(x['id'] for x in rows)} by {who}: {override[:300]} (violations: {what}"
        + (f"; {incomplete}" if incomplete and r is not None else "") + ")")
    print(f"plan-check: override accepted and logged: {override[:300]}")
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
RETRYABLE = ("failed", "no-changes")
RETRY_ARCHIVE = ("note", "end", "status")   # status last: the item reads as queued only once its old note is put away
def retry_item(id, who, why=""):
    """Owner Q3 (8 Dec 2026, research-12 F13): `bqueue retry <id>` for a transient failure (push failed, PR creation failed, an
    agent that died); there are no automatic retries. Only a `failed` or `no-changes` item: its status, note and end time move
    to state/<id>/history/<stamp>.<file>, a line goes to state/<id>/history/retries.log and to runner.log (who, when, the old
    outcome), and the item is queued again. Everything else stays (branch, pr, wt-started, pushed-sha, fix-rounds), so the
    next run resumes: an item with a PR and commits skips implement and goes on at review round `fix-rounds` (the per-item cap
    of owner 7 Dec 20:18 stays; deleting state/<id>/fix-rounds is still T3's written decision). Returns (ok, message)."""
    if not any(it["id"] == id for it in parse_tsv(QUEUE_TSV)):
        return False, f"{id}: not in queue.tsv (held or unknown id); nothing changed"
    st = status(id)
    if st not in RETRYABLE:
        return False, f"{id}: status is '{st or 'queued'}'; retry is only for {' or '.join(RETRYABLE)} (owner Q3, 8 Dec 2026); nothing changed"
    if os.path.lexists(P("state", id, "secret-hit")):
        return False, f"{id}: blocked by a possible secret in its files; T3 reads them and runs `bqueue secret-clear {id}` first (HOWTO); nothing changed"
    d = sdir(id); sf, ef = os.path.join(d, "status"), os.path.join(d, "end")
    if time.time() - os.path.getmtime(sf) < 120 and (not os.path.exists(ef) or os.path.getmtime(ef) < os.path.getmtime(sf)):
        return False, f"{id}: ended moments ago and its worker may still be cleaning up; try again in two minutes; nothing changed"
    hd = os.path.join(d, "history"); os.makedirs(hd, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S"); stamp, n = ts, 2
    while any(os.path.lexists(os.path.join(hd, f"{stamp}.{k}")) for k in RETRY_ARCHIVE): stamp, n = f"{ts}-{n}", n + 1
    note = sget(id, "note") or ""
    why = scrub(" ".join(str(why or "").split()))[:300]
    with LOCK:
        for k in RETRY_ARCHIVE:
            if os.path.lexists(os.path.join(d, k)): os.replace(os.path.join(d, k), os.path.join(hd, f"{stamp}.{k}"))
        with open(os.path.join(hd, "retries.log"), "a", encoding="utf-8") as f:
            f.write("\t".join([now_s(), scrub(who), st, stamp, why or "-", scrub(note)[:300] or "-"]) + "\n")
    sset(id, "waiting", "")
    log(f"{id}: retry by {scrub(who)} at {now_s()}: '{st}' ({note[:120] or 'no note'}) archived to state/{id}/history/{stamp}.*; "
        f"queued again, branch/PR/worktree kept" + (f"; why: {why}" if why else ""))
    sync_md()
    return True, (f"{id}: '{st}' archived to state/{id}/history/{stamp}.*; queued again (branch, PR, worktree and "
                  f"{fix_rounds_used(id)} used fix round(s) kept, so it resumes)")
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
    live = [(it["id"], status(it["id"])) for it in items if status(it["id"]) and status(it["id"]) not in TERMINAL]
    if live:   # queue-03: read from state/ now, so it is current even between two runner passes (or with no runner)
        print("## In progress now (phase, reviewer, waiting reason)\n")
        for id, st in live: print(f"- {id} [{st}]: {status_note(id, st)}")
        print()
    print(open(P("STATUS.md")).read() if os.path.exists(P("STATUS.md")) else "(runner has not written STATUS.md yet)")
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
    owner_of = {sget(it["id"], "pr"): it["id"] for it in items if sget(it["id"], "pr")}   # shared PR: only the latest item labels it, as in the loop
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
    s = sp.add_parser("secret-clear"); s.add_argument("id"); s.add_argument("--note", default=""); s.set_defaults(f=cmd_secret_clear)
    s = sp.add_parser("agent-flags"); s.add_argument("role", choices=["implement", "review", "fix", "research"])
    s.add_argument("--id", default="probe"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_agent_flags)
    s = sp.add_parser("opencode-config"); s.add_argument("--wt", default="/home/bark/code/wt/bq-probe"); s.set_defaults(f=cmd_opencode_config)
    a = ap.parse_args(); a.f(a)
if __name__ == "__main__": main()
