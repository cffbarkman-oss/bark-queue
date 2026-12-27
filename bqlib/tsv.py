"""bqlib/tsv.py: queue.tsv and queue-held.tsv parsing, the QUEUE.md and areas mirrors, gate-11 subjects, row writing and retry.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, re, json, math, time, shutil, datetime, subprocess, threading
from bqlib.common import COLS, DRY, HELD_TSV, HOME, MD_BEGIN, MD_END, OPT_COLS, P, PROMPTS, QUEUE_MD, QUEUE_TSV, STATE, TERMINAL, now_s
from bqlib.settings import REPOS, SETTINGS, log, scrub
from bqlib.state import LOCK, RETRYABLE, RETRY_ARCHIVE, fix_rounds_used, sdir, sget, sset, state_reads_cached, status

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
def declared_areas(it):
    """The areas column as written in the row (queue.tsv / queue-held.tsv), without the fragment mapping."""
    return [a.strip() for a in str(it.get("areas") or "").split(",") if a.strip() and a.strip() != "-"]

# ---------- fragment areas (queue-31, T3 12 Dec 2026 19:50) ----------
# Shared append-only files serialised every item that named them (BLOOM docs/audit/protected-changes.md: 49 rows; bark-queue
# HOWTO.md). BLOOM #125: new protected-change rows go to docs/audit/protected-changes.d/<item-id>.md, one fragment per item, and
# BLOOM's gates read the shared file plus every fragment. settings.fragment_areas = {repo: [{"shared": path, "fragment": pattern
# with {id}, "active_when": path on the repo trunk}]}; optional "how" (a hint for the prompt line, {id} filled in) and "what"
# (the word for what goes in the file, default "Rows"). A mapping is active while active_when exists on origin/<trunk> of the
# repo checkout (git cat-file -e, cached FRAGMENT_TTL seconds). While it is active, areas_of() replaces the shared path by the
# item's own fragment path, so overlap, fan-in, the planning gate and never_parallel_files no longer serialise on the shared
# file; write_areas_file() adds the fragment to the item's gate-11 row; build_prompts tells the agents (bqlib/agents.py).
FRAGMENT_AREAS_DEFAULT = {
    "BLOOM": [{"shared": "docs/audit/protected-changes.md", "fragment": "docs/audit/protected-changes.d/{id}.md",
               "active_when": "docs/audit/protected-changes.d/README.md",
               "how": 'BLOOM: node scripts/register-self-row.mjs --id {id} <region> <sha256> "<reason>"'}],
    "bark-queue": [{"shared": "HOWTO.md", "fragment": "docs/howto.d/{id}.md", "active_when": "docs/howto.d/README.md",
                    "what": "Additions"}],
}
FRAGMENT_TTL = 300       # seconds an active_when answer is kept in memory
FRAGMENT_ERR_TTL = 60    # an unreadable checkout is asked again sooner (inactive meanwhile: items serialise as before)
_FRAG_CACHE = {}         # (repo checkout, ref, path) -> (checked at, exists)
FRAG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
def _norm_area(a): return a[2:] if a.startswith("./") else a
def fragment_cfg():
    """settings.fragment_areas when it is a JSON object, else the built-in default for BLOOM and bark-queue."""
    cfg = SETTINGS.get("fragment_areas")
    return cfg if isinstance(cfg, dict) else FRAGMENT_AREAS_DEFAULT
def _git_has(root, ref, path):
    """True / False: path exists at ref in the checkout root; None when git cannot answer (no checkout, git error)."""
    if not root or not os.path.isdir(root): return None
    try:
        r = subprocess.run(["git", "-C", root, "cat-file", "-e", f"{ref}:{path}"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError): return None
    if r.returncode == 0: return True
    # cat-file -e exits 128 with "Not a valid object name" / "path ... does not exist" for a missing path; other errors are unknown
    return False if re.search(r"does not exist|not a valid object name|invalid object name", r.stderr or "", re.I) else None
def trunk_has(repo, path, now=None):
    """Whether path exists on origin/<trunk> of the repo checkout (repos.json), cached in memory. Unknown counts as False."""
    r = REPOS.get(repo) or {}
    root, ref = r.get("path"), "origin/" + (r.get("trunk") or "main")
    key = (root, ref, path); now = time.time() if now is None else now
    hit = _FRAG_CACHE.get(key)
    if hit and now - hit[0] < (FRAGMENT_TTL if hit[1] is not None else FRAGMENT_ERR_TTL): return bool(hit[1])
    ans = _git_has(root, ref, path)
    _FRAG_CACHE[key] = (now, ans)
    return bool(ans)
def fragment_maps(repo):
    """The repo's well-formed mappings that are active now: [{"shared", "fragment", "how", "what"}]. A fragment pattern without
    {id}, or one equal to its shared path, is ignored (two items would share one file again)."""
    rows = fragment_cfg().get(repo) if repo else None
    out = []
    for m in rows if isinstance(rows, list) else []:
        if not isinstance(m, dict): continue
        shared, frag, when = (m.get(k) for k in ("shared", "fragment", "active_when"))
        if not all(isinstance(v, str) and v.strip() for v in (shared, frag, when)) or "{id}" not in frag or frag == shared: continue
        if not trunk_has(repo, when.strip()): continue
        out.append({"shared": _norm_area(shared.strip()), "fragment": frag.strip(), "how": m.get("how") if isinstance(m.get("how"), str) else "",
                    "what": m.get("what") if isinstance(m.get("what"), str) and m.get("what").strip() else "Rows"})
    return out
ADOPT_QUEUE_BRANCH_RE = re.compile(r"^queue/(.+)-\d{4}-\d{2}-\d{2}$")
def _plain_id(x): return bool(x) and bool(FRAG_ID_RE.match(x)) and ".." not in x
def fragment_id(it):
    """The id whose fragment the item writes: its own id, or, for a row that adopts a runner branch queue/<id>-YYYY-MM-DD (a fix or
    re-review row such as rev-fable-prot-01 on queue/prot-01-...), the id that branch is named after. That PR's rows already sit in
    that fragment, and BLOOM's register-self-row.mjs picks the same id from the branch name, so a fix updates the PR's own
    fragment instead of registering the region a second time in a new file (review round 1). "" when no plain file name fits."""
    adopt = str(it.get("adopt") or "")
    if adopt not in ("", "-") and "|" in adopt:
        m = ADOPT_QUEUE_BRANCH_RE.match(adopt.split("|", 1)[1].strip())
        if m and _plain_id(m.group(1)): return m.group(1)
    id = str(it.get("id") or "")
    return id if _plain_id(id) else ""
def item_fragments(it):
    """[(shared path, this item's fragment path, mapping)] for every active mapping of the item's repo; [] when there is none,
    or the row has no repo or no fragment id (fragment_id: an id that is not a plain file name)."""
    fid = fragment_id(it)
    if not it.get("repo") or not fid: return []
    return [(m["shared"], m["fragment"].replace("{id}", fid), m) for m in fragment_maps(it["repo"])]
def areas_of(it):
    """The item's areas (overlap, fan-in and the planning gate use overlap_areas(), which drops the generated registers; never_parallel_files uses these): the declared areas, with each shared
    path of an active fragment mapping replaced by the item's own fragment path (queue-31). Unchanged for a repo with no active
    mapping, and for a dict with no repo or id (money and fable-path checks pass {"areas": ...})."""
    A = declared_areas(it)
    if not A: return A
    sub = {s: f for s, f, _m in item_fragments(it)}
    if not sub: return A
    own = set(sub.values()); out = []
    for a in A:
        b = sub.get(_norm_area(a), a)
        if b in own and b in out: continue   # the fragment once, even if the row also declares it
        out.append(b)
    return out
def overlap_areas(it):
    """queue-50 (Charlie t253u, 16 Dec 2026): areas_of(it) without the repo's implicit areas (the generated registers of
    queue-49), for overlap, fan-in and the planning gate only. A row that also declares README.md or docs/review/attack-surface.md
    by hand no longer waits for every open PR that regenerated them (on 16 Dec 00:33 four BLOOM rows were each held by 25-27 PRs
    through those files alone): the item regenerates them after its rebase like every other item. The prompt scope
    (scope_areas), the gate-11 areas file and money/fable checks still use the declared areas unchanged."""
    A = areas_of(it)
    if not A or not it.get("repo"): return A
    imp = set(item_implicit_areas(it))
    out = [a for a in A if _norm_area(a) not in imp] if imp else A
    return out or A   # a row that declares only registers (a hand edit of README prose) keeps them: it still meets
def scope_areas(it):
    """The areas the implement, review and fix prompts name: areas_of(it) plus the item's fragment paths of every active mapping
    (an item of a mapped repo may always write its own fragment, never the shared file). The raw column when nothing is mapped."""
    frs = item_fragments(it)
    if not frs: return it.get("areas") or "-"
    A = areas_of(it)
    return ",".join(A + [f for _s, f, _m in frs if f not in A])
def kind_of(it):
    k = (it.get("kind") or "-").strip().lower()
    return "research" if k in ("research", "audit") else "code"

# ---------- implicit areas (queue-49, T3 t319, 14 Dec 2026) ----------
# BLOOM's index and counts gates ask an item to commit regenerated registers (README.md, docs/package-index.md, ...), but BLOOM's
# gate 11 allows them only for runner commits, so those items stopped for an owner decision. settings.implicit_areas = {repo:
# [exact paths]} (default in bqlib/settings.py DEFAULT_SETTINGS) joins every non-research item row of that repo in the gate-11
# areas file; build_prompts tells the agents they are generator output only. They never join it["areas"], areas_of() or
# scope_areas(), so overlap, fan-in and the planning gate never serialise items on README.md.
IMPLICIT_GLOB_RE = re.compile(r"[*?\[\]{}]")
def _exact_path(p):
    """An exact repo-relative file path: no directory (trailing /), glob, .. segment, absolute path, comma, tab or newline."""
    if not isinstance(p, str): return ""
    p = _norm_area(p.strip())
    if (not p or p in (".", "-") or p.endswith("/") or p.startswith("/") or IMPLICIT_GLOB_RE.search(p)
            or any(c in p for c in ",\t\n\r") or ".." in p.split("/") or "" in p.split("/")): return ""
    return p
def _git_blob(root, ref, path):
    """True: path is a file (blob) at ref in the checkout root; False: missing or not a file (a directory); None: git cannot answer."""
    if not root or not os.path.isdir(root): return None
    try:
        r = subprocess.run(["git", "-C", root, "cat-file", "-t", f"{ref}:{path}"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError): return None
    if r.returncode == 0: return r.stdout.strip() == "blob"
    return False if re.search(r"does not exist|not a valid object name|invalid object name", r.stderr or "", re.I) else None
def trunk_has_file(repo, path, now=None):
    """Whether path is a file on origin/<trunk> of the repo checkout (repos.json), cached like trunk_has. Unknown counts as False."""
    r = REPOS.get(repo) or {}
    root, ref = r.get("path"), "origin/" + (r.get("trunk") or "main")
    key = ("blob", root, ref, path); now = time.time() if now is None else now
    hit = _FRAG_CACHE.get(key)
    if hit and now - hit[0] < (FRAGMENT_TTL if hit[1] is not None else FRAGMENT_ERR_TTL): return bool(hit[1])
    ans = _git_blob(root, ref, path)
    _FRAG_CACHE[key] = (now, ans)
    return bool(ans)
def implicit_areas(repo):
    """The repo's implicit areas: settings.implicit_areas[repo] (the built-in default unless settings.json replaces the map; a
    value that is not a JSON object counts as {}), exact file paths only, each once, in order. [] for a repo with none.
    A path is kept only while it is a file on the repo's origin/<trunk> (trunk_has_file): never a directory, and an unreadable
    checkout gives [] (items then stop with AREAS-NEEDED as before, never a wider scope)."""
    cfg = SETTINGS.get("implicit_areas")
    paths = cfg.get(repo) if isinstance(cfg, dict) and repo else None
    out = []
    for p in paths if isinstance(paths, list) else []:
        q = _exact_path(p)
        if q and q not in out and trunk_has_file(repo, q): out.append(q)
    return out
def item_implicit_areas(it):
    """implicit_areas() of the row's repo for a code row; [] for a research row (it commits no registers)."""
    return implicit_areas(it.get("repo")) if kind_of(it) != "research" else []
# ---------- settled rows (queue-62, T3 18 Dec 2026 10:50; rule fixed after review round 0) ----------
# BLOOM's checker refuses an areas file over 1 MiB (scripts/check-commit-scope.mjs). The implicit registers (queue-49, about 70
# docs/registers.d files) on every code row pushed it to 1,052,265 bytes on 17 Dec 23:14, and every CI run failed commit scope.
# CI checks a PR's own commits and a push's commits: the push run of a merge checks every commit of the merged PR (base
# event.before), it can wait in the main concurrency group, and any run can be re-run later. So write_areas_file leaves a row's
# implicit registers out (never its declared areas, waivers or fragment) only while the row is settled (settled_rows):
#  - alone (settled_alone): its status is terminal and it ended more than settings.implicit_areas_settled_days ago (default 3),
#    and it has no PR, or its PR closed more than that long ago. The close time is the later of GitHub's closedAt, which
#    prune_worktrees records in state/<id>/pr-closed-at, and the last time a saved open-PR list showed the PR open (a PR that
#    was reopened and closed again). A PR in the last saved list of any repo, at any age, keeps the row.
#  - and no row that is not settled can carry its commits into a run: none has the same PR, names its PR as superseded in its
#    title (supersedes_of, as in "Continuation on BLOOM #190"), or works on its queue/<id>-<date> branch (adopt or state branch).
#    The branch link runs both ways: a row that worked on the queue branch of a row that is not settled (or of an id with no
#    row) keeps them too, PR or not. Example: gates-04e failed its push with no PR, and its commit reached #234 by hand.
# Every unknown keeps the registers: no pr-closed-at, one older than the pr file (it may be an earlier PR's), an unparseable
# time. A missing, old or unreadable saved list only loses the open evidence: a row whose PR closed long ago settles anyway
# (review round 0: an hour-old list used to bring back every BLOOM row's registers, 1,057,935 bytes). Setting 0 turns it off.
SEEN_KEEP_DAYS = 30   # how long a saved list keeps the last-seen-open time of a URL that left it (at least twice the window)
AREAS_WARN_BYTES = 900_000
def settled_days():
    """settings.implicit_areas_settled_days as a float (3 when it is missing or not a number). Zero, a negative value or NaN
    turns settling off; infinity never settles a row."""
    try: return float(SETTINGS.get("implicit_areas_settled_days", 3))
    except (TypeError, ValueError, OverflowError): return 3.0
def open_list_path(repo): return os.path.join(STATE, f"open-prs-{repo}.json")
def save_open_pr_list(repo, urls, at=None):
    """Called by bqlib.github.open_prs after each full read of the open PRs of a repo. Writes state/open-prs-<repo>.json as {"at": the
    read time, "urls": the open PRs, "seen": {url: the last read time it was open}}; seen keeps the earlier entries of the copy
    for SEEN_KEEP_DAYS (or twice the settled window, when that is longer). Written under a name of this process and thread,
    then renamed, so a runner and a bqueue command never mix their writes."""
    at = time.time() if at is None else at
    path = open_list_path(repo)
    try: old = json.load(open(path, encoding="utf-8")).get("seen")
    except (OSError, ValueError, AttributeError, RecursionError): old = None
    keep = max(SEEN_KEEP_DAYS, 2 * settled_days()) * 86400
    if not math.isfinite(keep): keep = SEEN_KEEP_DAYS * 86400
    seen = {u: t for u, t in (old.items() if isinstance(old, dict) else ())
            if isinstance(u, str) and isinstance(t, (int, float)) and math.isfinite(t) and at - t < keep}
    urls = sorted({u for u in urls if isinstance(u, str)})
    seen.update((u, at) for u in urls)
    os.makedirs(STATE, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f: json.dump({"at": at, "urls": urls, "seen": seen}, f)
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            try: os.remove(tmp)
            except OSError: pass
def open_pr_lists(repos):
    """The saved open-PR lists of the repos, at any age: ({every URL that was open at its repo's last read}, {url: the last
    read time it was open}). A missing or unreadable copy adds nothing. These only keep rows, never settle one."""
    urls, seen = set(), {}
    for r in sorted({x for x in repos if x}):
        try: saved = json.load(open(open_list_path(r), encoding="utf-8"))
        except (OSError, ValueError, RecursionError): continue
        if not isinstance(saved, dict): continue
        if isinstance(saved.get("urls"), list): urls |= {u for u in saved["urls"] if isinstance(u, str)}
        s = saved.get("seen")
        for u, t in (s.items() if isinstance(s, dict) else ()):
            if isinstance(u, str) and isinstance(t, (int, float)) and math.isfinite(t): seen[u] = max(t, seen.get(u, t))
    return urls, seen
def pr_closed_at(id):
    """GitHub's closedAt of the row's PR as prune_worktrees recorded it (state/<id>/pr-closed-at), in epoch seconds. None when it
    is missing or unparseable, or older than state/<id>/pr: then it may be the close time of an earlier PR of the row."""
    f = P("state", id, "pr-closed-at")
    try:
        t = datetime.datetime.fromisoformat(open(f, encoding="utf-8").read().strip().replace("Z", "+00:00")).timestamp()
        if os.path.getmtime(f) < os.path.getmtime(P("state", id, "pr")): return None
    except (OSError, ValueError, OverflowError): return None
    return t if math.isfinite(t) else None
def settled_alone(it, open_urls, seen, now=None):
    """The row's own half of settled (the queue-62 note above): terminal, it ended more than the window ago, and it has no PR
    or its PR closed more than the window ago and is not in a saved open-PR list. Every unknown answer is False."""
    win = settled_days() * 86400
    if not win > 0: return False   # 0 or negative turns it off; NaN never compares true, so it is off too
    now = time.time() if now is None else now
    id = it["id"]
    if status(id) not in TERMINAL: return False
    try: ended = os.path.getmtime(P("state", id, "end"))
    except OSError: return False
    if not now - ended > win: return False
    pr = (sget(id, "pr") or "").strip()
    if not pr: return True
    if pr in open_urls: return False
    closed = pr_closed_at(id)
    if closed is None: return False
    return now - max(closed, seen.get(pr, closed)) > win
PR_KEY_RE = re.compile(r"^https://github\.com/[A-Za-z0-9._-]+/([A-Za-z0-9._-]+)/pull/(\d+)/?$")
def _settled_pr_key(url):
    """(repo name, PR number) of a github.com pull request URL, the name case-folded; None for anything else."""
    m = PR_KEY_RE.match((url or "").strip())
    return (m.group(1).casefold(), int(m.group(2))) if m else None
def _repo_name(repo):
    """The GitHub name of a repos.json repo (the last part of its slug), or of a name or owner/name written in a title."""
    r = REPOS.get(repo) if isinstance(repo, str) else None
    slug = r.get("slug") if isinstance(r, dict) else None
    return str(slug or repo or "").rsplit("/", 1)[-1].casefold()
def _carried_ids(it):
    """The other rows whose queue/<id>-<date> branch this row works on: its adopt branch and its state/<id>/branch."""
    adopt = str(it.get("adopt") or "")
    out = set()
    for b in (adopt.split("|", 1)[1] if "|" in adopt else "", sget(it["id"], "branch") or ""):
        m = ADOPT_QUEUE_BRANCH_RE.match(b.strip())
        if m and m.group(1) != it["id"]: out.add(m.group(1))
    return out
def settled_rows(rows, now=None):
    """The ids of the rows whose implicit areas write_areas_file leaves out (see the queue-62 note above). Each one is settled
    alone, and no row outside the set has its PR, names its PR as superseded, or works on its queue branch. Nor does it work
    on the queue branch of a row outside the set, or of an id with no row. Repeated until nothing changes, so every row of a
    chain of continuations keeps its registers while one is live."""
    now = time.time() if now is None else now
    open_urls, seen = open_pr_lists({it.get("repo") for it in rows})
    cand = {it["id"] for it in rows if settled_alone(it, open_urls, seen, now)}
    if not cand: return cand
    prk = {it["id"]: _settled_pr_key(sget(it["id"], "pr")) for it in rows}
    carries = {}
    for it in rows:
        keys = {(_repo_name(r if r is not None else it.get("repo")), n) for r, n in supersedes_of(it)}
        if prk.get(it["id"]): keys.add(prk[it["id"]])
        carries[it["id"]] = (keys, _carried_ids(it))
    while True:
        live_prs, live_ids = set(), set()
        for i, (keys, ids) in carries.items():
            if i not in cand: live_prs |= keys; live_ids |= ids
        # kept: a live row works on its branch, it works on the branch of a live row (or of an id with no row), or its PR is live
        drop = {i for i in cand if i in live_ids or carries[i][1] - cand or (prk.get(i) is not None and prk[i] in live_prs)}
        if not drop: return cand
        cand -= drop
def deps_of(it): return [a.strip() for a in it["depends"].split(",") if a.strip() and a.strip() != "-"]
# ---------- superseded-PR markers in the title (queue-53, T3 16 Dec 2026 13:40) ----------
# A recreate or continuation row names the closed PR it replaces in its title, so an item that depends on the replaced item can
# follow it (bqlib/overlap.py dep_waits). Three spellings, keyword case ignored: "Recreate #N", "supersedes #N" (the PR of the
# row's own repo) and "Continuation on <repo> #N" (<repo> must be that same repo; overlap.py checks it). One number per marker:
# "Recreate #183-#186" names #183 only, so a range never matches a PR that its row does not spell out.
SUPERSEDES_RE = re.compile(r"(?<![\w-])(?:recreate|supersedes)\s+#(\d+)(?!\w)"
                           r"|(?<![\w-])continuation\s+on\s+([A-Za-z0-9][A-Za-z0-9._/-]*)\s+#(\d+)(?!\w)", re.I)
def supersedes_of(it):
    """[(repo or None, PR number)] the row's title names as superseded, in title order: None for "Recreate #N" / "supersedes #N"
    (the row's own repo), the name as written for "Continuation on <repo> #N". [] for a title with no marker."""
    out = []
    for m in SUPERSEDES_RE.finditer(str(it.get("title") or "")):
        ref = (None, int(m.group(1))) if m.group(1) else (m.group(2), int(m.group(3)))
        if ref not in out: out.append(ref)
    return out
# Only the production runner home publishes the CI copy: a test or dry run with its own BQ_HOME must never overwrite it
# (audit 9 Dec 2026 13:30: the probe tests rewrote the live file three times; the runner restored it as "tampering").
PUBLISHED_AREAS_FILE = os.environ.get("BQ_PUBLISHED_AREAS") or ("/srv/bark-queue/commit-scope-areas.tsv" if os.path.realpath(HOME) == "/home/bark/code/bark-queue" else "")
_areas_last = None
_areas_glob_said = set()   # queue-41: (row id, areas) pairs already logged as glob rows by this process
@state_reads_cached()
def write_areas_file():
    """state/commit-scope-areas.tsv: item id -> declared areas, for bark-recon gate 11 (owner pick A7, 8 Dec 2026 23:10).
    CI on this server reads it; a PR cannot edit it. Written atomically; contains ids and paths only."""
    try:
        waivers = SETTINGS.get("area_waivers", {})   # owner 9 Dec P3: each dated waiver's exact paths join that item's row
        def areas_row(it):
            extra = [w for w in waivers.get(it["id"], {}).get("paths", []) if w not in it["areas"].split(",")]
            # queue-31: while a fragment mapping is active, the item's own fragment is in scope too (never another item's; for a row
            # that adopts a queue/<id>-<date> branch, the fragment of that branch's PR, which is the PR the row continues)
            extra += [f for _s, f, _m in item_fragments(it) if f not in it["areas"].split(",") and f not in extra]
            # queue-49: the repo's generated registers, last, for every code row of that repo (this file only, never it["areas"])
            declared = {_norm_area(a.strip()) for a in it["areas"].split(",")}
            if it["id"] not in settled:   # queue-62: CI can no longer check a settled row's commits
                extra += [p for p in item_implicit_areas(it) if p not in declared and p not in extra]
            return ",".join([a for a in it["areas"].split(",") if a and a != "-"] + extra) or it["areas"]
        all_rows = parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)
        settled = settled_rows(all_rows)
        rows = ["#id\tareas"] + [f"{it['id']}\t{areas_row(it)}" for it in all_rows]
        known = {r.split("\t", 1)[0] for r in rows}
        # owner 9 Dec P2: while #14 waits, its review(<lane>) commits get rows (lane id -> that lane's review tests + docs/review/)
        rows += [f"{lane}\t{areas}" for lane, areas in SETTINGS.get("extra_area_rows", {}).items() if lane not in known]
        for r in rows[1:]:   # queue-41: a glob row gate 11 rejects is logged once per process; the row is written as it stands
            rid, _t, ra = r.partition("\t")
            g = glob_areas(ra)
            if g and (rid, ra) not in _areas_glob_said:
                _areas_glob_said.add((rid, ra))
                log(f"WARNING: commit-scope-areas.tsv row {rid} has area {', '.join(g)} with *, ?, [ or ]; gate 11 rejects such a row as "
                    f"malformed, so T3 rewrites it as an explicit list (the runner never rewrites a row; queue-41)")
        os.makedirs(STATE, exist_ok=True); tmp = P("state", "commit-scope-areas.tsv.tmp")
        text = "\n".join(rows) + "\n"
        # queue-62: BLOOM's checker refuses a file over 1 MiB; warn well before that (one line per write while it lasts)
        if len(text.encode()) > AREAS_WARN_BYTES:
            log(f"WARNING: commit-scope-areas.tsv is {len(text.encode())} bytes; BLOOM's commit-scope gate refuses over 1048576 (queue-62)")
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
@state_reads_cached()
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
def queue_row(id):
    return next((x for x in parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV) if x["id"] == id), None)

# ---------- gate-11 commit subjects (bark-recon, and BLOOM after the import) ----------
# bark-recon scripts/check-commit-scope.mjs:110,116-136 @ 41f1fabd classifies only these runner subjects (plus Sol, Astra and
# runner-branch subjects the queue never writes). The push run on main checks event.before..HEAD, so one other subject turns it red.
GATE11_SUBJECT_RE = re.compile(r"^(fix\(review-<id>\)|review\(<id>\)|ci\(<id>\)): ")
def bloom_imported():
    """settings.bloom_imported: only a JSON true turns it on (a typo or a string keeps the pre-import behaviour)."""
    return SETTINGS.get("bloom_imported") is True
def gate11_repos(): return {"bark-recon"} | ({"BLOOM"} if bloom_imported() else set())
# queue-41 (rev-fable-mig-14 decision 1, t183u 06:31): gate 11 (BLOOM scripts/check-commit-scope.mjs line 140) calls an areas row
# malformed when one area holds any of these characters, so a glob row turns that item's PR head red. T3 rewrote #14's glob row as an
# explicit list. `bqueue add` now refuses such a row for gate11_repos() and warns for the others (validate_rows); write_areas_file
# logs each such row once a process and never rewrites it. overlap.is_glob is a different test (it needs no "]"): keep both.
GATE11_GLOB_CHARS = "*?[]"
def glob_areas(areas):
    """The areas in a comma-separated string (or a list) that hold *, ?, [ or ], in order; [] when there is none."""
    parts = areas.split(",") if isinstance(areas, str) else list(areas or [])
    return [a.strip() for a in parts if any(c in a for c in GATE11_GLOB_CHARS)]
def glob_area_message(loc, repo, globs):
    """The `bqueue add` line for a row with a glob area: one wording for the refusal and the warning."""
    return (f"{loc}: area {', '.join(globs)} holds *, ?, [ or ]; gate 11 rejects such an areas row as malformed (t183u): "
            f"list every path explicitly (a file, or a folder ending in /)" + ("" if repo in gate11_repos() else
            f"; it is only a warning here, as repo {repo} has no gate 11"))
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
def find_prompt(sd, name):
    for d in (sd, os.path.join(sd, "prompts"), PROMPTS):
        if os.path.exists(os.path.join(d, name)): return os.path.join(d, name)
    return None
def write_rows(path, rows_text):
    with open(path + ".tmp", "w") as f: f.write(rows_text)
    os.replace(path + ".tmp", path)
HEADER = "#" + "\t".join(COLS) + "\n"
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
