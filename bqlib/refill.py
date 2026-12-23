"""bqlib/refill.py: the auto-refill from T3-approved plan files (queue-61).

Owner decision: 17 Dec 2026, Q2 A.
It also holds the row checks and append of `bqueue add`.
The module map and layers: docs/bqueue-modules.md.
T3's steps: docs/howto.d/queue-61-auto-refill.md."""
import os, re, sys, json, glob, stat, time, errno, shutil, hashlib, datetime, tempfile, contextlib
from zoneinfo import ZoneInfo
from bqlib.common import HELD_TSV, HOME, P, PROMPTS, QUEUE_TSV, STATE
from bqlib.settings import SETTINGS, log, plain_under_home, relhome
from bqlib.state import LOCK, path_inside
from bqlib.tsv import HEADER, declared_areas, find_prompt, parse_tsv, sync_md, write_rows
from bqlib.overlap import area_overlap, is_glob, plan_gate
from bqlib.models import MONEY_RE, P4_RE, item_provider, p4_money_areas, resolve_model, validate_rows

# ---------- `bqueue add` checks and append, shared with the refill ----------
def add_check(rows, src_dir):
    """The row checks of `bqueue add`, as (errors, warnings); writes nothing.

    validate_rows runs against every id in queue.tsv and queue-held.tsv.
    Then the recon_closed rule (t226) refuses bark-recon rows.
    The refill runs exactly this on each of its rows."""
    existing = {i["id"] for i in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)}
    errs, warns = validate_rows(rows, existing, src_dir)
    if SETTINGS.get("recon_closed"):   # t226: bark-recon is closed; BLOOM main is the single trunk
        errs += [f"{r['id']}: repo bark-recon is closed for new items since t226; " "use repo BLOOM (base @trunk = main)" for r in rows if r.get("repo") == "bark-recon"]
    return errs, warns
def append_rows(rows, lines, src_dir, dest, via="add"):
    """The append of `bqueue add`; the refill uses it too (queue-61).

    Each row's prompt file is copied into prompts/ (find_prompt).
    Then dest is backed up as dest.bak-<epoch>.
    A second append in the same second keeps the first backup.
    The lines are appended unchanged, and sync_md() writes QUEUE.md.
    Read and write hold LOCK, as worker rewrites do (queue-55).
    A row added to queue.tsv logs "<id>: queued by bqueue <via>".
    `bqueue stages` starts the row's lane wait there (queue-57)."""
    os.makedirs(PROMPTS, exist_ok=True)
    for it in rows:
        s = find_prompt(src_dir, it["prompt_file"])
        if s and os.path.abspath(s) != os.path.abspath(os.path.join(PROMPTS, it["prompt_file"])): shutil.copy(s, os.path.join(PROMPTS, it["prompt_file"]))
    with LOCK:
        old = open(dest).read() if os.path.exists(dest) else HEADER
        bak = dest + f".bak-{int(time.time())}"
        if os.path.exists(dest) and not os.path.exists(bak): shutil.copy(dest, bak)
        write_rows(dest, old.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
    sync_md()
    if dest == QUEUE_TSV:   # queue-57: the queue-add time; for a held row, its release
        for r in rows: log(f"{r['id']}: queued by bqueue {via}")

# ---------- the auto-refill (queue-61) ----------
# Why: on 17 Dec the lanes ran dry, 21:09 to 22:37.
# Nobody added rows in that time (SUPPLY-LOW, queue-54).
# The queue still never invents work (owner 7 Dec 20:18).
# It adds only rows that T3 drafted and approved in a plan file.
# It does so only while the Claude pool shows SUPPLY-LOW.
# Each row passes the checks and planning gate of `bqueue add`.
# It never uses an override.
# Trust: every sandboxed agent can write in reports/ (B1 ACL).
# That holds for each file T3 writes there, too.
# So only an approval file of the runner's own user counts.
# Nobody else may be able to write it.
# A file made in reports/ stays agent-writable until T3's chmod.
# An fd opened before then can still write later (r1 review).
# Every file made in reports/ gets the folder's ACL.
# So an approval file with an ACL is refused.
# T3 makes it in a private folder and moves it in (the howto).
# The refill parses and appends the very bytes it hashed.
# A prompt changed after the approval voids the plan.
# T3 then approves it again.
# An agent can also rename an approval file: reports/ has no sticky bit.
# So the approval lists the sha256 of each prompt too.
# A row runs only the prompt bytes that T3 approved.
# Plans are read in path order, and rows in file order.
REFILL_DEFAULTS = {"enabled": False, "max_per_day": 120, "per_pass": 12, "plan_glob": "reports/*/plan-*-rows.tsv"}   # off until T3 turns it on
REFILL_MAX_DAY = 120       # P1: 12-lane scale; settings auto_refill.max_per_day may be 0..REFILL_MAX_DAY
REFILL_PER_PASS = 12       # and 12 in one runner pass (settings auto_refill.per_pass)
REFILL_TZ = "Europe/Stockholm"   # the day the cap counts in
REFILL_STATE = "auto-refill.json"   # under state/: rows added (plan file, sha256) and refused, per day
REFILL_KEEP_DAYS = 14
REFILL_MAX_BYTES = 4 * 1024 * 1024   # a plan file or prompt larger than this is not read
REFILL_APPROVAL_MAX = 1024 * 1024    # an approval file: the plan's sha256, then one line per prompt
# Hard refusals (Q2 A: never rows touching money, fees, custody, mainnet, legal or workflows): text the row's own line names
REFILL_NAMES_RE = re.compile(r"\bfees?\b|custod|mainnet|\blegal|docs/bark/legal|\.github/|\bci\.ya?ml\b", re.I)
# Q2 A: workflow and legal files, which no added row's area may cover.
# An area covers files by prefix or glob (bqlib/overlap.py file_in_area).
# So parent and glob areas cover them too (.github, docs/bark, .github*).
REFILL_NEVER_AREAS = (".github/workflows/", "docs/bark/legal/", "docs/bark/recon-import/LEGAL-BRIEF.md", "LICENSE")
# r1 review: the fixed paths named in MONEY_RE and P4 (packages/solana/).
# A parent area such as packages covers them (refill_money).
REFILL_MONEY_PATHS = tuple(sorted({p.lower() for rx in (MONEY_RE, P4_RE) for p in (a.replace("\\b", "").replace("\\.", ".") for a in rx.pattern.split("|"))
                                   if "/" in p and not re.search(r"[\\?*+()\[\]{}^$]", p)}))
REFILL_LINE_BAD = re.compile(r"[\x00-\x08\x0a-\x1f\x7f\x85\u2028\u2029]")   # one row, one line: tabs only
REFILL_HASH_RE = re.compile(r"[0-9a-f]{64}")
REFILL_SUM_RE = re.compile(r"([0-9a-fA-F]{64}) [ *]([^/\\]+)")   # a sha256sum line of one prompt: <sha256>  <id>.md
_REFILL_SAID = {}
def _refill_note(key, msg):
    """Log msg once while it stays the same for key.

    A state that lasts many passes gives one log line."""
    if _REFILL_SAID.get(key) != msg:
        _REFILL_SAID[key] = msg; log(msg)
def refill_cfg():
    """settings auto_refill over REFILL_DEFAULTS, as (config, None).

    (None, why) for a malformed value: the refill is off then.
    enabled must be true or false.
    max_per_day is a whole number from 0 to 120 (owner's cap).
    per_pass is a whole number from 1 to REFILL_PER_PASS (default 12).
    plan_glob is a relative pattern in the queue home.
    It must end in -rows.tsv.
    Unknown keys are malformed; keys starting with _ are notes."""
    s = SETTINGS.get("auto_refill", REFILL_DEFAULTS)
    if not isinstance(s, dict): return None, "settings auto_refill is not a JSON object"
    extra = sorted(k for k in s if k not in REFILL_DEFAULTS and not str(k).startswith("_"))
    if extra: return None, f"settings auto_refill has unknown keys: {','.join(map(str, extra))}"
    c = dict(REFILL_DEFAULTS); c.update(s)
    if not isinstance(c["enabled"], bool): return None, "auto_refill.enabled is not true or false"
    n = c["max_per_day"]
    if type(n) is not int or not 0 <= n <= REFILL_MAX_DAY: return None, f"auto_refill.max_per_day is not a whole number 0-{REFILL_MAX_DAY}"
    pp = c.get("per_pass", REFILL_PER_PASS)
    if type(pp) is not int or not 1 <= pp <= REFILL_PER_PASS: return None, f"auto_refill.per_pass is not a whole number 1-{REFILL_PER_PASS}"
    c["per_pass"] = pp
    g = c["plan_glob"]
    if (not isinstance(g, str) or g != g.strip() or os.path.isabs(g) or ".." in g.split("/") or "\\" in g
            or not g.endswith("-rows.tsv")):
        return None, "auto_refill.plan_glob is not a relative *-rows.tsv pattern"
    return c, None
def refill_raised(rec):
    """True when this pass should refill. A held pass (STOP, a usage-limit pause, the legacy load guard) never adds a row.
    P1: refill also starts when runnable < 1.5 * cap (18 for 12 lanes), not only after the SUPPLY-LOW alert."""
    if not (isinstance(rec, dict) and not rec.get("held") and "lanes" in rec): return False
    if rec.get("alerted") is True: return True
    try:
        runnable, cap = float(rec.get("runnable")), float(rec.get("cap"))
    except (TypeError, ValueError):
        return False
    return cap > 0 and runnable < 1.5 * cap
def refill_day(now):
    return datetime.datetime.fromtimestamp(now, ZoneInfo(REFILL_TZ)).date().isoformat()
def refill_load():
    """(state, None) from state/auto-refill.json; a missing file is a fresh one.

    The shape: {"days": {day: {"added": [entries], "refused": {id: why}}}}.
    (None, why) when it is unreadable or has another shape.
    The day's count is unknown then, so nothing is added."""
    p = P("state", REFILL_STATE)
    try:
        with open(p, encoding="utf-8") as f: raw = json.load(f)
    except FileNotFoundError: return {"days": {}}, None
    except (OSError, ValueError) as e: return None, f"{relhome(p)} is unreadable ({type(e).__name__})"
    days = raw.get("days") if isinstance(raw, dict) else None
    ok = isinstance(days, dict) and all(
        isinstance(v, dict) and isinstance(v.get("added"), list) and isinstance(v.get("refused"), dict)
        and all(isinstance(a, dict) and isinstance(a.get("id"), str) for a in v["added"]) for v in days.values())
    return ({"days": days}, None) if ok else (None, f"{relhome(p)} is malformed")
def refill_save(st, day):
    """Write the state whole: a temp file, then a rename.

    It keeps the last REFILL_KEEP_DAYS days, and always `day`."""
    keep = set(sorted(st["days"])[-REFILL_KEEP_DAYS:]) | {day}
    st["days"] = {k: v for k, v in st["days"].items() if k in keep}
    os.makedirs(STATE, exist_ok=True)
    p = P("state", REFILL_STATE); tmp = f"{p}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f: f.write(json.dumps(st, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)
def _oserr(e):
    """A short reason for an OSError: symlink, its errno name, or our own text."""
    if e.errno == errno.ELOOP: return "symlink"
    return errno.errorcode.get(e.errno, str(e.errno)) if e.errno else str(e)
def _refill_acl(fd):
    """True when the open file has a POSIX ACL. ENOTSUP (no xattrs) means none."""
    try: return "system.posix_acl_access" in os.listxattr(fd)
    except OSError as e:
        if e.errno in (errno.ENOTSUP, errno.EOPNOTSUPP): return False
        raise
def _refill_read(path, limit=REFILL_MAX_BYTES, no_acl=False):
    """(bytes, stat before, stat after) of a plain file, never through a symlink and never blocking on a FIFO.

    no_acl (the approval file): a file with a POSIX ACL is refused (r1 review)."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode): raise OSError("not a plain file")
        if st.st_size > limit: raise OSError(f"larger than {limit} bytes")
        if no_acl and _refill_acl(f.fileno()): raise OSError("it has an ACL; T3 approves a private copy")
        data = f.read(limit + 1)
        return data, st, os.fstat(f.fileno())
def refill_plans(cfg):
    """The plan files plan_glob matches, in path order."""
    return sorted(glob.glob(os.path.join(glob.escape(HOME), cfg["plan_glob"])))
def refill_plan(path):
    """One plan file as the refill may read it: (plan, None).

    (None, why) when it is not read; why is None for a draft.
    A draft is a plan with no approval file.
    plan = {path, sha256, data, approved_ns, approved, prompts, files, sums}.
    data holds the exact bytes that were hashed.
    files maps each name in the prompt folder to its lstat.
    sums maps each prompt name in the approval to its sha256.
    Line 1 of the approval file is the plan's bare sha256.
    Every other line is a sha256sum line of one prompt.
    An approval file with an ACL is not read (_refill_read)."""
    if not path.endswith("-rows.tsv"): return None, "its name does not end in -rows.tsv"
    if not path_inside(path, HOME) or not plain_under_home(path): return None, "a folder on its path is a symlink or leaves the queue home"
    ap = path + ".approved"
    if not os.path.lexists(ap): return None, None
    try: araw, ast, _a2 = _refill_read(ap, REFILL_APPROVAL_MAX, no_acl=True)
    except OSError as e: return None, f"approval file not readable ({_oserr(e)})"
    if ast.st_uid != os.geteuid(): return None, f"approval file owner uid {ast.st_uid} is not runner uid {os.geteuid()}"
    if ast.st_mode & 0o022:   # with an ACL these bits are its mask, so a named write entry (bark-agent's) shows here too
        return None, "approval file is writable by others (group, other or an ACL): chmod 644 it"
    if ast.st_mtime_ns > (time.time() + 60) * 1e9: return None, "approval file is dated in the future"   # file times: the real clock
    alines = araw.decode("utf-8", "replace").split("\n")
    want = alines[0].strip().lower()
    if not REFILL_HASH_RE.fullmatch(want): return None, "the approval file does not start with a sha256 line"
    sums = {}
    for n, ln in enumerate(alines[1:], 2):
        if not ln.strip(): continue
        m = REFILL_SUM_RE.fullmatch(ln.rstrip("\r"))
        if not m: return None, f"approval line {n} is no prompt sha256sum line"
        sums[m.group(2)] = m.group(1).lower()
    if not sums: return None, "the approval file lists no prompt sha256 lines"
    try: data, _st, _s2 = _refill_read(path)
    except OSError as e: return None, f"plan file not readable ({_oserr(e)})"
    sha = hashlib.sha256(data).hexdigest()
    if sha != want: return None, f"plan file sha256 {sha[:16]} now differs from the approved {want[:16]}"
    try: data.decode("utf-8")
    except UnicodeDecodeError: return None, "the plan file is not UTF-8 text"
    pdir = path[:-len("-rows.tsv")] + "-prompts"
    try: dst = os.lstat(pdir)
    except OSError: return None, f"no prompt folder {os.path.basename(pdir)}"
    if not stat.S_ISDIR(dst.st_mode): return None, f"{os.path.basename(pdir)} is not a folder"
    if dst.st_ctime_ns > ast.st_mtime_ns: return None, f"{os.path.basename(pdir)} changed after the approval: T3 approves the plan again"
    files = {}
    for name in sorted(os.listdir(pdir)):
        fst = os.lstat(os.path.join(pdir, name)); rel = os.path.join(os.path.basename(pdir), name)
        if not stat.S_ISREG(fst.st_mode):
            kind = "symlink" if stat.S_ISLNK(fst.st_mode) else "folder" if stat.S_ISDIR(fst.st_mode) else "other"
            return None, f"{rel} is not a plain file ({kind})"
        if fst.st_ctime_ns > ast.st_mtime_ns: return None, f"{rel} changed after the approval: T3 approves the plan again"
        files[name] = fst
    approved = datetime.datetime.fromtimestamp(ast.st_mtime_ns / 1e9).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    return {"path": path, "sha256": sha, "data": data, "approved_ns": ast.st_mtime_ns, "approved": approved, "prompts": pdir, "files": files,
            "sums": sums}, None
def _refill_fold(a):
    """An area read loosely: ./, .., // and backslashes folded, in lower case."""
    return os.path.normpath("/" + a.replace("\\", "/")).lstrip("/").lower()
def refill_covers(it):
    """(area, path) for a declared area that covers a REFILL_NEVER_AREAS path, else None.

    Each area is read as written and also loosely.
    Loosely means ./, .., // and backslashes folded, in any case.
    An area that folds to the repo root (., /) covers every path."""
    for a in declared_areas(it):
        n = _refill_fold(a)
        for w in REFILL_NEVER_AREAS:
            if not n or area_overlap(a, w) or area_overlap(n, w.lower()): return a, w
    return None
def refill_money(it):
    """Why a declared area covers money or runner code, else None (r1 review).

    MONEY_RE and P4 name folders with a slash: bqlib/, programs/.
    A bare bqlib area covers that folder too (file_in_area).
    So each area is folded as in refill_covers.
    A folded area with no dot in its last part gets a slash.
    A parent of a path in REFILL_MONEY_PATHS covers it too.
    A glob may cover any file, so it is refused."""
    for a in declared_areas(it):
        if is_glob(a): return f"its area {a} is a glob, which may cover any file"
        n = _refill_fold(a)
        f = n if "." in os.path.basename(n) else n + "/"
        if MONEY_RE.search(f) or p4_money_areas(f) or any(p.startswith(n + "/") for p in REFILL_MONEY_PATHS):
            return f"its area {a} covers money or runner code"
    return None
def refill_refusal(it, line):
    """Why the refill never adds this row, or None.

    This check runs first; such rows stay for T3 to add by hand.
    Refused:
    - a kind other than code or research;
    - a Fable or hard-tier model, in model or review_model;
    - areas that MONEY_RE matches;
    - money areas by the owner's P4 list (M10 gives those a Fable seat);
    - a line naming fees, custody, mainnet, legal or workflows;
    - an area that covers a workflow or legal file (refill_covers);
    - a glob area or a money or runner area (refill_money);
    - another pool than Claude, whose low supply set this off;
    - a line with a control character;
    - a prompt_file other than <id>.md."""
    kind = str(it.get("kind") or "-").strip().lower()
    if kind not in ("code", "research"): return f"its kind {kind} is not code or research"
    for col in ("model", "review_model"):
        k = str(it.get(col) or "-").strip()
        if col == "review_model" and k in ("", "-"): continue
        r = resolve_model(k) or {}
        if k in ("fable", "hard") or r.get("tier") == "hard" or "fable" in str(r.get("model") or "").lower():
            return f"{col} {k} is a Fable or hard-tier model"
    areas = str(it.get("areas") or "")
    if MONEY_RE.search(areas): return "its areas match MONEY_RE (money, keys, runner)"
    if p4_money_areas(areas): return "its areas are money code by the owner's P4 list"
    m = REFILL_NAMES_RE.search(line)
    if m: return f"it names {m.group(0)} (fees, custody, mainnet, legal, workflows)"
    hit = refill_covers(it)
    if hit: return f"its area {hit[0]} covers {hit[1]}"
    why = refill_money(it)
    if why: return why
    pool = item_provider(it)
    if pool != "claude": return f"it runs in the {pool} pool, and only the Claude pool is low now"
    if REFILL_LINE_BAD.search(line): return "the row's line holds a control character"
    if it.get("prompt_file") != f"{it['id']}.md": return f"its prompt_file is not {it['id']}.md"
    return None
def refill_prompt(plan, it):
    """(bytes, None): the row's prompt from the plan's prompt folder.

    It is read once and checked unchanged since the approval.
    (None, why) when there is no such prompt (a refused row).
    Also when the approval file lists no sha256 for it, or another one.
    Also when prompts/ already holds other text under its name.
    Raises OSError when the file changed while it was read.
    The plan is then left for this pass."""
    name = f"{it['id']}.md"; src = os.path.join(plan["prompts"], name); rel = os.path.join(os.path.basename(plan["prompts"]), name)
    known = plan["files"].get(name)
    if known is None: return None, f"no prompt file {rel}"
    data, st, st2 = _refill_read(src)
    if (st.st_dev, st.st_ino) != (known.st_dev, known.st_ino) or max(st.st_ctime_ns, st2.st_ctime_ns) > plan["approved_ns"]:
        raise OSError(f"{rel} changed after the approval")
    want = plan["sums"].get(name)
    if want is None: return None, f"the approval lists no sha256 for {name}"
    if hashlib.sha256(data).hexdigest() != want: return None, f"{rel} does not match its approved sha256"
    try:
        with open(os.path.join(PROMPTS, name), "rb") as f: cur = f.read()
    except FileNotFoundError: cur = None
    if cur is not None and cur != data: return None, f"prompts/{name} already holds other text (another row may use it)"
    return data, None
class _RefillTee:
    """sys.stdout while plan_gate runs in the runner.

    Every write still reaches the real stdout; worker threads print too.
    A copy is kept, so the refill reads the gate's verdict."""
    def __init__(self, out): self.out, self.parts = out, []
    def write(self, s):
        self.parts.append(s)
        if self.out is not None: self.out.write(s)
        return len(s)
    def flush(self):
        if self.out is not None: self.out.flush()
def refill_gate(it, src_dir):
    """plan_gate on one row, exactly as `bqueue add` runs it, with no override.

    Returns ("ok", the warnings it printed in warn mode).
    Or ("refused", the gate's reason).
    Or ("unknown", why) when the gate could not finish.
    That happens on an unknown open-PR list or an error in the check.
    That says nothing about the row: the next pass retries it."""
    tee = _RefillTee(sys.stdout)
    def rows(tag):   # lines with the gate's own tag (other threads' prints are skipped), without headings
        out = [ln[len(tag):] for ln in "".join(tee.parts).splitlines() if ln.startswith(tag)]
        return [ln.replace("\t", " ") for ln in out if not ln.startswith("## ") and ln not in ("blocker\tcount\theld", "item\titem\tshared path")]
    try:
        with contextlib.redirect_stdout(tee): plan_gate([it], src_dir, None)
    except SystemExit:
        head = next((ln for ln in "".join(tee.parts).splitlines() if ln.startswith("refused by the planning gate")), "")
        gate = rows("plan-check: ")
        if not head: return "unknown", "the planning gate stopped without its reason"
        if gate and all(ln.startswith("incomplete: ") for ln in gate): return "unknown", "; ".join(gate)
        return "refused", "; ".join([head.split(". Narrow the areas", 1)[0]] + gate)[:400]
    except Exception as e: return "unknown", f"planning gate error ({type(e).__name__})"
    return "ok", "; ".join(rows("warn (plan-check): "))[:300]
def refill_tick(rec, now=None):
    """queue-61: run once per pass, at the end of supply_low_tick (bqlib/scheduler.py).

    rec is this pass's record of the Claude pool.
    While auto_refill is on and its SUPPLY-LOW alert is up, add plan rows.
    At most per_pass (12) this pass, and max_per_day (120) this local day.
    Returns the ids added.
    Never raises: an error is logged once, and the pass adds no more."""
    now = time.time() if now is None else now
    try:
        cfg, bad = refill_cfg()
        if bad:
            _refill_note("cfg", f"auto-refill: off ({bad}) (queue-61)"); return []
        _REFILL_SAID.pop("cfg", None)
        if not cfg["enabled"] or not refill_raised(rec): return []
        return _refill_pass(cfg, now)
    except Exception as e:
        _refill_note("error", f"auto-refill: error {type(e).__name__}: this pass adds no more rows (queue-61)")
        return []
def _refill_pass(cfg, now):
    day = refill_day(now)
    st, bad = refill_load()
    if bad:
        _refill_note("state", f"auto-refill: {bad} and so the day's count is unknown; nothing is added until T3 checks it (queue-61)"); return []
    today = st["days"].setdefault(day, {"added": [], "refused": {}})
    left = min(int(cfg.get("per_pass", REFILL_PER_PASS)), cfg["max_per_day"] - len(today["added"]))
    if left <= 0:
        _refill_note("cap", f"auto-refill: {len(today['added'])} of max_per_day {cfg['max_per_day']} rows added on {day}; none more today (queue-61)")
        return []
    have = {i["id"] for i in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)} | {a["id"] for a in today["added"]}
    added, stop = [], None
    for path in refill_plans(cfg):
        plan, why = refill_plan(path)
        if plan is None:
            if why: _refill_note("plan:" + path, f"auto-refill: {relhome(path)} is not read: {why} (queue-61)")
            continue
        _REFILL_SAID.pop("plan:" + path, None)
        stop = _refill_from(plan, cfg, day, st, today, have, added, left)
        if stop: break
    if not added and not stop: _refill_note("idle", "auto-refill: SUPPLY-LOW is up, but approved plans have no rows left to add (queue-61)")
    elif added: _REFILL_SAID.pop("idle", None)
    return added
def _refill_from(plan, cfg, day, st, today, have, added, left):
    """The rows of one verified plan, in file order.

    Returns None to go on with the next plan, or why the pass ends:
    "cap" (this pass added its rows), "gate" (gate unfinished),
    "changed" (the plan changed while read), "append" (the append failed)."""
    rel = relhome(plan["path"])
    def refuse(id, why):
        today["refused"][id] = why[:400]; refill_save(st, day)
        log(f"auto-refill: {id} from {rel} refused: {why[:400]}; not retried today (queue-61)")
    with tempfile.TemporaryDirectory(prefix="bq-refill-") as stage:
        tsv = os.path.join(stage, "rows.tsv")
        with open(tsv, "wb") as f: f.write(plan["data"])
        with open(tsv, encoding="utf-8") as f: raw = {n: ln.rstrip("\n") for n, ln in enumerate(f, 1)}   # as parse_tsv reads it
        for it in parse_tsv(tsv):
            id = it["id"]; line = raw[it["_line"]]
            if id in have or id in today["refused"] or os.path.isdir(P("state", id)): continue   # known to the runner: never again
            why = refill_refusal(it, line)
            if not why:
                try: text, why = refill_prompt(plan, it)
                except OSError as e:
                    _refill_note("plan:" + plan["path"], f"auto-refill: {rel} skipped for now: {_oserr(e)} (queue-61)"); return "changed"
            if not why:
                with open(os.path.join(stage, f"{id}.md"), "wb") as f: f.write(text)
                errs, warns = add_check([it], stage)
                why = "; ".join(errs)
            if why: refuse(id, why); continue
            verdict, note = refill_gate(it, stage)
            if verdict == "unknown":
                _refill_note("gate", f"auto-refill: the planning gate could not finish, {id} waits (queue-61): {note[:200]}")
                return "gate"
            _REFILL_SAID.pop("gate", None)
            if verdict == "refused": refuse(id, note); continue
            entry = {"id": id, "plan": rel, "sha256": plan["sha256"], "approved": plan["approved"],
                     "at": datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")}
            today["added"].append(entry); refill_save(st, day)   # counted first: a failed append never lets the cap be passed
            have.add(id)
            try: append_rows([it], [line], stage, QUEUE_TSV, via="auto-refill")
            except Exception as e:
                entry["error"] = f"{type(e).__name__}: {str(e)[:200]}"; refill_save(st, day)
                log(f"auto-refill: {id} counted but not added; T3 checks queue.tsv (queue-61): append error {type(e).__name__}")
                return "append"
            added.append(id)
            more = "; ".join(x for x in ("; ".join(warns), note) if x)
            msg = f"auto-refill: {id} added from {rel} as row {len(today['added'])} of max_per_day {cfg['max_per_day']} on {day} with sha256 {plan['sha256']} (queue-61)"
            log(msg + (f"; warnings: {more[:300]}" if more else ""))
            if len(added) >= left: return "cap"
    return None
def refill_report(now=None):
    """`bqueue auto-refill`, read-only: the settings, the day's count, and each plan file with what the refill would do with
    each row up to the planning gate. The gate needs GitHub's PR lists, so it runs only in the runner, at add time."""
    now = time.time() if now is None else now
    cfg, bad = refill_cfg()
    if bad: return [f"auto-refill: off ({bad})"]
    day = refill_day(now); st, sbad = refill_load()
    today = (st or {"days": {}})["days"].get(day) or {"added": [], "refused": {}}
    out = [f"auto-refill: {'on' if cfg['enabled'] else 'off'}, plans {cfg['plan_glob']}",
           f"caps: {cfg['max_per_day']} rows a day, {cfg.get('per_pass', REFILL_PER_PASS)} a pass; the day is in {REFILL_TZ}",
           "it adds rows only while the Claude pool shows SUPPLY-LOW",
           f"{day}: {sbad}" if sbad else f"{day}: {len(today['added'])} added, {len(today['refused'])} refused"]
    have = {i["id"] for i in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)}
    for path in refill_plans(cfg):
        plan, why = refill_plan(path)
        if plan is None:
            out.append(f"{relhome(path)}: not read: {why or 'not approved (no .approved file)'}"); continue
        out.append(f"{relhome(path)}: approved {plan['approved']} (sha256 {plan['sha256'][:16]}...)")
        with tempfile.TemporaryDirectory(prefix="bq-refill-") as stage:
            tsv = os.path.join(stage, "rows.tsv")
            with open(tsv, "wb") as f: f.write(plan["data"])
            with open(tsv, encoding="utf-8") as f: raw = {n: ln.rstrip("\n") for n, ln in enumerate(f, 1)}
            for it in parse_tsv(tsv):
                id = it["id"]
                if id in have or os.path.isdir(P("state", id)): s = "in the queue already (or known to the runner)"
                elif id in today["refused"]: s = f"refused today: {today['refused'][id]}"
                else:
                    why = refill_refusal(it, raw[it["_line"]])
                    if not why:   # the prompt checks of the tick; they only read files
                        try: why = refill_prompt(plan, it)[1]
                        except OSError as e: why = _oserr(e)
                    if not why: why = "; ".join(add_check([it], plan["prompts"])[0])
                    s = f"left for T3 by hand: {why}" if why else "candidate: the planning gate decides at add time"
                out.append(f"  {id}\t{s}")
    return out
