"""bqlib/overlap.py: areas, overlap_blocks, fan_in, blocker_first and the planning gate (plan-check, queue-29).

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, sys, json, re, time, fnmatch, datetime, getpass
from bqlib.common import HELD_TSV, P, PROMPTS, QUEUE_MD, QUEUE_TSV, TERMINAL, TERMINAL_OK, _IS_RUNNER
from bqlib.settings import REPOS, SETTINGS, log, relhome
from bqlib.state import sget, status
from bqlib.tsv import areas_of, deps_of, find_prompt, kind_of, overlap_areas, parse_tsv, supersedes_of
from bqlib.github import _gh_budget, fixture, gh_sched, merge_signal_for, open_prs, pr_listed_open, pr_merged, sh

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
# queue-41 (research-12 F15): QUEUE.md documents the manual claim statuses queued | running | draft-pr | blocked | done | held, and older
# rows say "claimed". The runner used to honour only claimed and running, so a draft-pr or blocked claim was invisible to it.
# Now every status except done holds the claim's own areas (DECISIONS 7 Dec 20:18: no two owners touch the same files). An unknown
# or empty status holds them too (fail closed) and is logged once a process, so T3 can fix the row.
CLAIM_STATUSES = frozenset({"queued", "running", "draft-pr", "blocked", "done", "held", "claimed"})
_claim_status_said = set()
def claim_holds(who, st):
    """True when a manual claim with status `st` keeps its areas from the queue: every status but done (case-insensitive)."""
    s = str(st or "").strip().lower()
    if s == "done": return False
    if s not in CLAIM_STATUSES and (who, s) not in _claim_status_said:
        _claim_status_said.add((who, s))
        log(f"QUEUE.md claim {who} has unknown status {s or '(empty)'!r}; it holds its areas until its status says done "
            f"(known: {', '.join(sorted(CLAIM_STATUSES))}; queue-41)")
    return True
def base_of(it):
    r = REPOS[it["repo"]]
    return r["trunk"] if it["base"] in ("@trunk", "-", "") else it["base"]
def item_key(id):
    """queue-26: the blocker key of an item: its PR once it has one (so a running item and its open PR count once), else item:<id>."""
    return sget(id, "pr") or "item:" + id
def dep_blocks(it, note=True):
    """The item's unmet dependencies, in item_reason's order: yields (dep id, blocker key, reason). item_reason takes the first.
    note is passed to dep_waits; fan_in sets it to False."""
    for d, key, why, _via in dep_waits(it, note): yield d, key, why

# ---------- dependencies follow a merged recreate or continuation (queue-53, T3 16 Dec 2026 13:40) ----------
# A dependency used to wait until its own PR merged. When that PR was closed unmerged because the work landed through a recreate
# or continuation item (#183-#186 -> #263-#267, #157 -> #176, #233 -> #274, #190 -> #268), its dependents waited for ever.
# Now dependency d is also met when d has ended (a terminal status), GitHub says d's PR is CLOSED, and a successor s is done
# (TERMINAL_OK) with a MERGED PR. s succeeds d when settings.superseded_by[d] == s, or when s's row is in d's repo and its title
# names d's PR (bqlib/tsv.py supersedes_of). A closed successor is followed the same way, at most SUCCESSOR_MAX_DEPTH hops,
# breadth-first and through each item once. A continuation that pushed to the closed PR itself is transparent; follow_successors
# says how. Every unknown answer (gh failure, timeout, budget, an unparsable URL) waits, as pr_merged does.
SUCCESSOR_MAX_DEPTH = 5
PR_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/pull/(\d+)/?$")
PR_STATES = ("OPEN", "CLOSED", "MERGED")
_pr_state = {}            # url -> (asked at, state or None); kept pr_merged_ttl_seconds like pr_merged's not-merged answers
_successor_logged = set() # (dependent, dependency): the "met through merged successor" line is logged once per process
def pr_ref_of(url):
    """(owner/repo, number) of a github.com pull request URL; None for anything else."""
    m = PR_URL_RE.match(url or "")
    return (m.group(1), int(m.group(2))) if m else None
def pr_state(url):
    """'OPEN', 'CLOSED' or 'MERGED' as GitHub says now; None when unknown (gh failure, timeout, the poll's gh budget used up, an
    answer that is none of the three). Fixture runs read fixture states. Answers are kept pr_merged_ttl_seconds (120 s); a
    budget refusal is not kept, so the next poll asks."""
    fx = fixture()
    if fx is not None:
        st = (fx.get("states") or {}).get(url)
        return st if st in PR_STATES else None
    hit = _pr_state.get(url)
    if hit and time.time() - hit[0] < int(SETTINGS.get("pr_merged_ttl_seconds", 120)): return hit[1]
    listed = pr_listed_open(url)
    if listed is True:
        _pr_state[url] = (time.time(), "OPEN"); return "OPEN"
    r = gh_sched(["gh", "pr", "view", url, "--json", "state", "--jq", ".state"])
    if r is None: return None
    st = r.stdout.strip() if r.returncode == 0 else ""
    st = st if st in PR_STATES else None
    _pr_state[url] = (time.time(), st)
    return st
def superseded_by():
    """settings.superseded_by as {dependency id: successor id}: only string pairs count, anything else is ignored."""
    cfg = SETTINGS.get("superseded_by")
    return {k: v.strip() for k, v in cfg.items() if isinstance(k, str) and isinstance(v, str) and v.strip()} if isinstance(cfg, dict) else {}
def repo_of_slug(slug):
    """The repos.json name whose slug is owner/repo (GitHub names ignore case), or None."""
    return next((n for n, r in REPOS.items() if isinstance(r, dict) and str(r.get("slug") or "").casefold() == slug.casefold()), None)
def successor_ids(d, url, rows, seen):
    """The items that succeed d, whose PR url was closed: settings.superseded_by[d] first, then every row of d's repo whose title
    names url's PR (a "Continuation on <repo> #N" only when <repo> is that repo), in file order, each once, none in seen."""
    out = []
    s = superseded_by().get(d)
    if s: out.append(s)
    ref = pr_ref_of(url)
    repo = repo_of_slug(ref[0]) if ref else None
    if repo:
        names = {repo.casefold(), ref[0].casefold(), ref[0].split("/", 1)[1].casefold()}
        for x in rows:
            if x.get("repo") != repo or x["id"] in out: continue
            if any(n == ref[1] and (r is None or r.casefold() in names) for r, n in supersedes_of(x)): out.append(x["id"])
    return [s for s in out if s not in seen]
def _num(url):
    ref = pr_ref_of(url)
    return f"#{ref[1]}" if ref else (url or "?")
def follow_successors(d, url, rows, seen):
    """d's PR url is closed unmerged. A breadth-first walk of d's successors that takes each item once, nearest first, then
    in successor_ids order. Returns ("met", s, s's PR, via) for the first successor that is done with a merged PR, else
    ("wait", s, why, via) for the first live one that is not followed further, else for the first one followed, else for
    the first dead one, else None. A successor that ended with a CLOSED PR and has successors off its own path is followed
    to them, up to SUCCESSOR_MAX_DEPTH hops in all. It is named only when no successor further on can be (a cycle, or
    only transparent or dead ones beyond). A dead successor is not followed and, as it stands, can never meet d. It ended
    failed or no-changes, or ended done without a PR. It is named only when no other successor is left, so the wait and
    the fan-in key go to a successor that can still clear d (queue-53b). Which successor meets d is unchanged. A
    successor whose PR is the closed PR it succeeds (a continuation that pushed to that same PR) is transparent. Its marker
    successors are that PR's own and already in the walk, so it is never met, never the wait, never a hop and never in via.
    Only its superseded_by successor joins, at its depth. via: the followed successors on the way to s. seen: the dependent
    and d, never a successor (review round 2)."""
    root, seen = set(seen), set(seen)
    level = [(s, url, (), ()) for s in successor_ids(d, url, rows, seen)]   # (item, the closed PR it succeeds, via, path)
    seen.update(x[0] for x in level)
    first, held, dead, depth = None, None, None, 1
    while level:
        nxt, i = [], 0
        while i < len(level):   # a transparent item adds its own successors to the level it is on
            s, purl, via, path = level[i]; i += 1
            st, su = status(s), sget(s, "pr")
            if su == purl:
                new = successor_ids(s, su, rows, seen); seen.update(new)
                level += [(x, purl, via, path + (s,)) for x in new]; continue
            if st in TERMINAL_OK and su and pr_merged(su): return ("met", s, su, list(via))
            why = (f"successor {s} not done" if st not in TERMINAL else f"successor {s} ended {st}" if st not in TERMINAL_OK
                   else f"successor {s} done without a PR" if not su else f"successor {s} {_num(su)} not merged yet")
            kids = successor_ids(s, su, rows, root | set(path) | {s}) if st in TERMINAL and su and depth < SUCCESSOR_MAX_DEPTH else []
            if kids and pr_state(su) == "CLOSED":
                new = [x for x in kids if x not in seen]; seen.update(new)
                nxt += [(x, su, via + (s,), path + (s,)) for x in new]
                held = held or ("wait", s, why, list(via)); continue
            # queue-53b: a dead successor (ended failed or no-changes, or done without a PR) is named last
            if st in TERMINAL and (st not in TERMINAL_OK or not su): dead = dead or ("wait", s, why, list(via)); continue
            first = first or ("wait", s, why, list(via))
        level, depth = nxt, depth + 1
    return first or held or dead   # then the nearest followed successor, then the nearest dead one
def dep_waits(it, note=True):
    """dep_blocks with the successor each wait names: yields (dep id, blocker key, reason, successor id or None). A dependency
    whose closed PR has a waiting successor is held by that successor (its PR, or item:<id> before it has one), and the reason
    names it first so STATUS.md's 120-character note shows it; with no successor, the reason and key stay exactly as they
    were before. note: log the met-through-successor line, once per dependent and process. Only the loop's item_reason
    leaves it on. fan_in and plan_check pass note=False, since `bqueue plan-check` and the add and release gate run them
    too. Those must not print or log it, because plan-check is read-only and its --json output must stay valid JSON."""
    rows = None
    for d in deps_of(it):
        st, u = status(d), sget(d, "pr")
        if st in TERMINAL_OK and (not u or pr_merged(u)): continue
        old = (d, item_key(d), f"depends on {d} (not done)", None) if st not in TERMINAL_OK else (d, u, f"depends on {d}: PR not merged yet", None)
        if st not in TERMINAL or not u: yield old; continue
        if rows is None: rows = parse_tsv(QUEUE_TSV) + parse_tsv(HELD_TSV)
        seen = {it.get("id"), d}
        # GitHub is asked about d's PR only when it has a successor at all, so a dependency without one costs no extra gh call
        if not successor_ids(d, u, rows, seen) or pr_state(u) != "CLOSED": yield old; continue
        r = follow_successors(d, u, rows, seen)
        if r is None: yield old; continue
        if r[0] == "met":
            if note and (it.get("id"), d) not in _successor_logged:
                _successor_logged.add((it.get("id"), d))
                log(f"{it.get('id')}: dependency {d} met through merged successor {r[1]} ({_num(r[2])})")
            continue
        via = f"via {', '.join(r[3])}; " if r[3] else ""
        yield d, item_key(r[1]), f"depends on {d}: {r[2]} ({via}{_num(u)} closed unmerged)", r[1]
# ---------- repo-scoped overlap ignores (queue-34, rev-bq-01 bq1-008) ----------
# overlap_ignore_prs, the values of overlap_ignore_by_item and the keys of overlap_ignore_files name a PR as "<repo>#<n>" (the
# repos.json key, e.g. "bark-queue#14"), or "*" (every PR; not a key of overlap_ignore_files). A bare number is the old form: every
# value was written for bark-recon, so it means bark-recon#<n>, is logged once per settings key as deprecated, and never matches a
# PR of another repo. Before queue-34 the live [14, 10] meant bark-recon #14/#10 but also hid bark-queue #14 from every bark-queue
# item. An entry that is neither (a float, a bool, "#14", "bark-queue#x") ignores nothing and is logged once: it fails closed,
# since a dropped ignore makes an item wait, never run beside a PR it overlaps.
LEGACY_IGNORE_REPO = "bark-recon"
IGNORE_REF_RE = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]*)#([1-9][0-9]*)")
_IGNORE_NOTED = set()
def _ignore_note(key, msg):
    """Log an ignore-setting note once per process and key. Only the runner logs it to runner.log; other commands (plan-check
    --json, add, status) print it to stderr, so their stdout is unchanged."""
    if key in _IGNORE_NOTED: return
    _IGNORE_NOTED.add(key)
    if _IS_RUNNER[0]: log(msg)
    else: print(msg, file=sys.stderr)
def ignore_ref(v, where):
    """One ignore entry of the settings key `where` -> "*", (repo, number), or None (unreadable: ignores nothing, logged once)."""
    if isinstance(v, str): v = v.strip()
    if v == "*": return "*"
    if (type(v) is int and v > 0) or (isinstance(v, str) and re.fullmatch(r"[1-9][0-9]*", v)):
        _ignore_note(("bare", where), f'settings {where}: bare PR number(s) such as {v} are read as {LEGACY_IGNORE_REPO}#<n> and match '
                     f'no other repo (deprecated since queue-34: write "<repo>#<n>", e.g. "{LEGACY_IGNORE_REPO}#{v}")')
        return (LEGACY_IGNORE_REPO, int(v))
    m = IGNORE_REF_RE.fullmatch(v) if isinstance(v, str) else None
    if m: return (m.group(1), int(m.group(2)))
    _ignore_note(("bad", where, repr(v)), f'settings {where}: entry {v!r} is not "<repo>#<n>" or "*", so it ignores nothing')
    return None
def _ignore_list(vals, where):
    if isinstance(vals, list): return [r for r in (ignore_ref(v, where) for v in vals) if r is not None]
    _ignore_note(("bad", where, "list"), f"settings {where} is not a list; it ignores nothing")
    return []
def ignore_by_item(id):
    """[(pattern, [refs])] of the overlap_ignore_by_item entries whose pattern matches the item id ("_..." notes are skipped)."""
    m = SETTINGS.get("overlap_ignore_by_item") or {}
    return [(pat, _ignore_list(vals, f"overlap_ignore_by_item[{pat}]")) for pat, vals in (m.items() if isinstance(m, dict) else [])
            if not str(pat).startswith("_") and fnmatch.fnmatch(id, pat)]
def overlap_ignores(id):
    """The PR refs an item skips: overlap_ignore_prs plus its overlap_ignore_by_item entries, as a set of "*" and (repo, n)."""
    out = set(_ignore_list(SETTINGS.get("overlap_ignore_prs", []), "overlap_ignore_prs"))
    for _pat, refs in ignore_by_item(id): out |= set(refs)
    return out
def ignore_files_of(repo, number):
    """overlap_ignore_files for one PR: the files of the keys that name (repo, number). "*" is no key here (it was never one)."""
    m = SETTINGS.get("overlap_ignore_files") or {}
    out = set()
    for k, files in (m.items() if isinstance(m, dict) else []):
        if str(k).startswith("_"): continue
        if ignore_ref(k, f"overlap_ignore_files[{k}]") == (repo, number) and isinstance(files, list): out |= set(files)
    return out
def pr_repo(pr, default):
    """The repos.json key of a PR, by the slug in its URL; `default` (the item's repo, whose PR list it is) when no slug matches."""
    m = re.search(r"github\.com/([^/]+/[^/]+)/pull/\d+", str(pr.get("url") or ""))
    if m:
        for name, r in REPOS.items():
            if str(r.get("slug") or "").lower() == m.group(1).lower(): return name
    return default
def ignore_key_warnings(rows):
    """`bqueue add` (queue-34): an overlap_ignore_by_item entry that matches a new row but names another repo (a bare number
    names bark-recon) never applies to that row; one that names no repos.json repo never applies anywhere. Warnings only."""
    warns = []
    for r in rows:
        for pat, refs in ignore_by_item(r["id"]):
            for ref in refs:
                if ref == "*" or ref[0] == r["repo"]: continue
                where = "a repo not in repos.json" if ref[0] not in REPOS else f"repo {ref[0]}"
                warns.append(f"{r['id']}: settings overlap_ignore_by_item[{pat}] entry {ref[0]}#{ref[1]} names {where}, but the row is in "
                             f"{r['repo']}: it never applies to this row (write \"{r['repo']}#{ref[1]}\" if that PR was meant)")
    return warns
def package_of_path(path):
    """P1 Master Scaling (22 Dec 2026): return 'packages/<pkg>' for a path under packages/<pkg>/..., else None."""
    p = str(path or "").strip().lstrip("./")
    if not p.startswith("packages/"): return None
    parts = p.split("/")
    return f"packages/{parts[1]}" if len(parts) >= 2 and parts[1] else None

def overlap_blocks(it, running, prs, claims=None):
    """Everything the item's areas collide with, in the order item_reason has always checked it: open PRs, then running items (O1
    before plain overlap), then manual claims in QUEUE.md. Yields (blocker key, reason), at most one per PR, running item or claim.
    item_reason stops at the first; the fan-in count (queue-26) takes all. The rules are the ones from before queue-26: ignore
    lists, PRs on other bases, skipped files, O1 (never_parallel_files) and the one-way fold rule. queue-50 (t253u): areas come from
    overlap_areas(), so a repo's generated registers alone never make an overlap; O1 still reads the declared areas.
    queue-34: an ignore names "<repo>#<n>" and skips only that repo's PR (overlap_ignores, ignore_files_of)."""
    id = it["id"]; A = overlap_areas(it)
    own = sget(id, "pr")
    ignore = overlap_ignores(id)
    max_pkg = int(SETTINGS.get("max_open_prs_per_package", 0) or 0)
    item_pkgs = ({package_of_path(a) for a in A} - {None}) if max_pkg > 0 else set()
    yielded_prs = set()
    pkg_open_prs = {}
    for pr in prs:
        if pr["url"] == own or "*" in ignore: continue
        repo = pr_repo(pr, it["repo"])
        if (repo, pr["number"]) in ignore: continue
        # skip PRs that neither target the item's base nor propose merging the item's base elsewhere (PR #10's head is round3b)
        if pr.get("base") and pr["base"] != base_of(it) and pr.get("head") != base_of(it): continue  # PRs on other bases (old stacks) cannot conflict with a PR into this base
        skip_files = ignore_files_of(repo, pr["number"])  # e.g. bark-recon #12's own protected-changes rows (owner 2026-12-08 N6/N8)
        pr_pkgs = set()
        for f in pr["files"]:
            if f in skip_files: continue
            if item_pkgs:
                pk = package_of_path(f)
                if pk in item_pkgs: pr_pkgs.add(pk)
            if any(file_in_area(f, a) for a in A):
                yielded_prs.add(pr["url"])
                yield pr["url"], f"areas overlap open PR #{pr['number']} ({f})"
                break
        for pk in pr_pkgs:
            pkg_open_prs.setdefault(pk, []).append(pr)
    if max_pkg > 0 and item_pkgs:
        for pk in sorted(item_pkgs):
            hits = pkg_open_prs.get(pk, [])
            if len(hits) >= max_pkg and hits[0]["url"] not in yielded_prs:
                yielded_prs.add(hits[0]["url"])
                yield hits[0]["url"], f"max {max_pkg} open PR per package: {pk} already has open PR #{hits[0]['number']}"
    solo = any(fnmatch.fnmatch(id, p) for p in SETTINGS.get("overlap_ignore_running", []))
    exclusive = SETTINGS.get("never_parallel_files", ["docs/audit/protected-changes.md"])
    for rid, rit in running.items():
        if rit["repo"] != it["repo"] or kind_of(rit) == "research": continue   # research writes nothing in the repo (audit 2026-12-09)
        B = overlap_areas(rit)
        A1, B1 = areas_of(it), areas_of(rit)   # O1 reads the declared areas: queue-50 drops registers from overlap only
        # owner pick O1 (9 Dec): never two items on the protected-changes register at once, folds included (rev-bq-02 bq2-001).
        # queue-31: while a fragment mapping is active, areas_of() carries the item's own fragment instead of the shared file, so
        # two mapped items no longer meet here; an area that still covers the file (a directory such as docs/audit/) still does.
        o1 = next((f for f in exclusive if any(file_in_area(f, a) for a in A1) and any(file_in_area(f, b) for b in B1)), None)
        if o1: yield item_key(rid), f"both edit {o1}: waits for running item {rid} (O1)"; continue
        # a trunk-merge (fold) item touches almost everything, so it does not wait for other running items (audit 2026-12-08);
        # the others still wait for a running fold (one-way, rev-bq-02 bq2-001)
        if solo: continue
        if any_overlap(A, B): yield item_key(rid), f"areas overlap running item {rid}"
        elif max_pkg > 0 and item_pkgs:
            r_pkgs = {package_of_path(b) for b in B} - {None}
            shared = sorted(item_pkgs & r_pkgs)
            if shared: yield item_key(rid), f"max {max_pkg} open PR per package: {shared[0]} already has running item {rid}"
    for who, st, by, areas in (manual_claims() if claims is None else claims):
        if claim_holds(who, st) and any_overlap(A, areas): yield "claim:" + who, f"areas overlap manual claim {who} ({by}) in QUEUE.md"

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
        out = {key for _d, key, _w in dep_blocks(x, note=False)}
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
# queue-31: (b) uses areas_of(), so two items of a repo whose fragment mapping is active no longer form a pair on the shared file
# (each carries its own fragment). (d) reads prompt text and is unchanged: a depends edge that only a shared file justifies is
# still reported, because with fragments that edge serialises the items for nothing.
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

# ---------- Zero-Waste B3: prompt path verification against origin/<trunk> & declared areas ----------
_PROMPT_PATH_ROOTS = ("packages/", "apps/", "scripts/", "docs/", "bqlib/", "hooks/", "tests/", ".github/", "config/", "programs/", "src/", "test/")
_PROMPT_PATH_EXTS = (".ts", ".tsx", ".js", ".mjs", ".cjs", ".py", ".rs", ".sh", ".json", ".md", ".yml", ".yaml", ".toml", ".sql", ".tsv", ".css", ".html")
_PROMPT_BACKTICK_RE = re.compile(r"\x60([^\x60\s]+)\x60")
_PROMPT_SKIP_SECTION_RE = re.compile(r"\b(?:out[- ]of[- ]scope|do\s+not\s+touch|exact\s+verification|verification\s+command|non[- ]goals)\b", re.I)
_PROMPT_NEG_LINE_RE = re.compile(r"\b(?:do\s+\*{0,2}not\*{0,2}|never|untouched|must\s+not|don't|out\s+of\s+scope)\b", re.I)
_PROMPT_CREATE_RE = re.compile(r"\b(?:files?\s+to\s+create|create\s+new|new\s+files?|create\s+\x60|add\s+new\s+file)\b", re.I)
_PROMPT_READONLY_RE = re.compile(r"\b(?:read[- ]only|existing\s+source|verified\s+on|for\s+reference|inspect\s+existing|read\s+existing)\b", re.I)
_PROMPT_EDIT_RE = re.compile(r"\b(?:files?\s+to\s+(?:edit|modify|update|change)|edit\s+\x60|modify\s+\x60|update\s+\x60|patch\s+\x60|target\s+files?|declared\s+area)\b", re.I)
_AUTO_FRAGMENT_PREFIXES = ("docs/registers.d/", "docs/audit/protected-changes.d/")

def _is_repo_file_candidate(tok):
    t = tok.strip().strip(",.;:()[]{}")
    if not t or "/" not in t or "://" in t: return None
    if t.startswith(("/", "~", "./", "../", "-")): return None
    if any(ch in t for ch in ("*", "?", "<", ">", "{", "}", "$", "|", " ")): return None
    if "/dist/" in t or t.startswith("dist/") or t.endswith("/"): return None
    if t.startswith(_PROMPT_PATH_ROOTS): return t
    if t.lower().endswith(_PROMPT_PATH_EXTS) and re.fullmatch(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+", t):
        return t
    return None

def parse_prompt_paths(prompt_path):
    """Parse repo file paths referenced in prompts/<id>.md into {readonly, edit, create} lists."""
    out = {"readonly": [], "edit": [], "create": []}
    if not prompt_path or not os.path.isfile(prompt_path): return out
    try: lines = open(prompt_path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError: return out
    in_fence = False
    skip_section = False
    ctx_mode = None
    seen = {k: set() for k in out}
    for raw in lines:
        s = raw.strip()
        if s.startswith("\x60\x60\x60") or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence: continue
        if s.startswith("#"):
            skip_section = bool(_PROMPT_SKIP_SECTION_RE.search(s))
            ctx_mode = None
            continue
        if skip_section or not s: continue
        is_indented = raw.startswith(("  ", "\t"))
        if not is_indented:
            if _PROMPT_CREATE_RE.search(s) and not _PROMPT_NEG_LINE_RE.search(s): ctx_mode = "create"
            elif _PROMPT_READONLY_RE.search(s): ctx_mode = "readonly"
            elif _PROMPT_EDIT_RE.search(s) and not _PROMPT_NEG_LINE_RE.search(s): ctx_mode = "edit"
            elif s.startswith("- **") or s.startswith("* **"): ctx_mode = None
        if _PROMPT_NEG_LINE_RE.search(s): continue
        mode = ctx_mode
        if _PROMPT_CREATE_RE.search(s): mode = "create"
        elif _PROMPT_READONLY_RE.search(s): mode = "readonly"
        elif _PROMPT_EDIT_RE.search(s): mode = "edit"
        if mode is None: continue
        for m in _PROMPT_BACKTICK_RE.finditer(s):
            cand = _is_repo_file_candidate(m.group(1))
            if cand and cand not in seen[mode]:
                seen[mode].add(cand)
                out[mode].append(cand)
    return out

def repo_main_files(repo_name, cache=None):
    """Return set of tracked file paths on origin/<trunk> for repo_name, or None if unavailable."""
    if cache is not None and repo_name in cache: return cache[repo_name]
    repo = REPOS.get(repo_name) or {}
    d = repo.get("dir")
    trunk = repo.get("trunk") or "main"
    res = None
    if d and os.path.isdir(d):
        try:
            r = subprocess.run(["git", "-C", d, "ls-tree", "-r", "--name-only", f"origin/{trunk}"],
                               capture_output=True, text=True, timeout=15)
            if r.returncode == 0 and r.stdout.strip():
                res = set(r.stdout.splitlines())
        except Exception:
            res = None
    if cache is not None: cache[repo_name] = res
    return res

def _area_covers_path(areas, path):
    p = path.strip().lstrip("./")
    for ar in areas:
        a = str(ar).strip().lstrip("./")
        if not a: continue
        if a == p: return True
        if a.endswith("/") and p.startswith(a): return True
    return False

def prompt_path_violations(items, prompt_path=None, repo_files=None):
    """Zero-Waste B3: verify paths referenced in prompts/<id>.md against origin/<trunk> and row areas.
    Returns [(id, path, kind, reason)] where kind in ('missing', 'existing_new', 'uncovered')."""
    pp = prompt_path or prompt_of
    cache = dict(repo_files) if isinstance(repo_files, dict) else {}
    out = []
    for it in items:
        if kind_of(it) == "research" or it.get("repo") not in REPOS: continue
        pf = pp(it)
        if not pf: continue
        parsed = parse_prompt_paths(pf)
        if not (parsed["readonly"] or parsed["edit"] or parsed["create"]): continue
        trunk = (REPOS.get(it["repo"]) or {}).get("trunk") or "main"
        main_set = repo_main_files(it["repo"], cache)
        areas = areas_of(it)
        seen_v = set()
        if main_set is not None:
            for p in parsed["readonly"] + parsed["edit"]:
                if p not in main_set and (p, "missing") not in seen_v:
                    seen_v.add((p, "missing"))
                    out.append((it["id"], p, "missing", f"referenced in prompt but not on origin/{trunk}"))
            for p in parsed["create"]:
                if p in main_set and (p, "existing_new") not in seen_v:
                    seen_v.add((p, "existing_new"))
                    out.append((it["id"], p, "existing_new", f"prompt says create new file, but already exists on origin/{trunk}"))
        for p in parsed["edit"] + parsed["create"]:
            if p.startswith(_AUTO_FRAGMENT_PREFIXES): continue
            if not _area_covers_path(areas, p) and (p, "uncovered") not in seen_v:
                seen_v.add((p, "uncovered"))
                out.append((it["id"], p, "uncovered", "target path in prompt is not covered by row areas"))
    return out

def plan_check(items, running, prs_by_repo, n=None, fan=None, ctx=None, prompt_path=None, focus=None, repo_files=None):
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
    waits = {x["id"]: list(dep_waits(x, note=False)) for x in queued}   # read once: the same answers for runnable, chains and successors
    runnable = [x for x in code if not waits[x["id"]]]
    # queue-53: dependencies that wait for an unmerged recreate or continuation, shown as notes and never as a violation
    successors = [(x["id"], d, why) for x in queued for d, _k, why, via in waits[x["id"]] if via]
    overlaps = []
    for i, a in enumerate(runnable):
        for b in runnable[i + 1:]:
            if a["repo"] != b["repo"] or b["id"] in deps_of(a) or a["id"] in deps_of(b): continue
            ov = any_overlap(overlap_areas(a), overlap_areas(b))
            if ov: overlaps.append((a["id"], b["id"], ov[0][0], ov[0][1]))
    dirs = [(x["id"], ar) for x in code for ar in areas_of(x) if ar.endswith("/") and not dir_area_reason(x["id"], ar)]
    chains, ids = [], {x["id"] for x in items} | {x["id"] for x in parse_tsv(HELD_TSV)}
    for x in queued:
        open_deps = [d for d, _k, _w, _v in waits[x["id"]]]
        for d, (where, ln, line) in sorted(shared_file_depends(x, open_deps, pp(x), ids).items()):
            chains.append((x["id"], d, relhome(where) if where != "title" else "title", ln, line))
    prompt_paths = prompt_path_violations([x for x in code if focus is None or x["id"] in focus], prompt_path=pp, repo_files=repo_files)
    if focus is not None:
        f = set(focus)
        hubs = [h for h in hubs if h[0][5:] in f and h[0].startswith("item:") or f & set(h[1])]
        overlaps = [o for o in overlaps if o[0] in f or o[1] in f]
        dirs = [d for d in dirs if d[0] in f]
        chains = [c for c in chains if c[0] in f]
        successors = [s for s in successors if s[0] in f]
        prompt_paths = [p for p in prompt_paths if p[0] in f]
    return {"n": n, "hubs": hubs, "overlaps": overlaps, "dirs": dirs, "chains": chains, "prompt_paths": prompt_paths, "unknown": unknown,
            "queued": len(queued), "runnable": len(runnable), "successors": successors}
def plan_total(r): return len(r["hubs"]) + len(r["overlaps"]) + len(r["dirs"]) + len(r["chains"]) + len(r.get("prompt_paths") or [])
def plan_counts(r):
    pp = len(r.get("prompt_paths") or [])
    base = (f"{len(r['hubs'])} blocker(s) holding more than {r['n']}, {len(r['overlaps'])} runnable overlap pair(s), "
            f"{len(r['dirs'])} directory area(s) without a reason, {len(r['chains'])} depends edge(s) with no code reason")
    return base + (f", {pp} prompt-path violation(s)" if pp else "")
def plan_table(r):
    """The plan-check table: blockers (count, held ids), overlapping runnable pairs (shared path), directory areas without a
    reason, depends edges justified only by a shared file (with the prompt line)."""
    L = [f"plan-check: N={r['n']}; {r['queued']} queued, {r['runnable']} runnable"]
    if r["unknown"]:
        L.append(f"note: open-PR list unknown for {', '.join(r['unknown'])}: PR overlaps there are not counted live; PR blockers "
                 "from the runner's last count (state/fan-in.json) are listed instead")
    # queue-53: "note:" lines are information only; plan_gate leaves them out of an add or release refusal
    L += [f"note: {id} waits for a successor: {why}" for id, _d, why in r.get("successors") or []]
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
    pp = r.get("prompt_paths") or []
    if pp:
        L += ["", f"## e. prompt path violations (origin/main & areas, Zero-Waste B3): {len(pp)}"]
        for id, path, kind, why in pp: L.append(f"{id}\t{kind}\t{path}\t{why}")
    L += ["", f"summary: {plan_counts(r)}; {plan_total(r)} violation(s)"]
    return "\n".join(L)
def plan_json(r):
    return {"n": r["n"], "queued": r["queued"], "runnable": r["runnable"], "unknown_repos": r["unknown"], "violations": plan_total(r),
            "hubs": [{"blocker": k, "label": blocker_label(k), "count": len(ids), "held": ids, "note": note} for k, ids, note in r["hubs"]],
            "overlaps": [{"a": a, "b": b, "area_a": x, "area_b": y} for a, b, x, y in r["overlaps"]],
            "dirs": [{"id": i, "area": ar} for i, ar in r["dirs"]],
            "chains": [{"id": i, "depends": d, "where": w, "line_no": ln, "line": line} for i, d, w, ln, line in r["chains"]],
            "prompt_paths": [{"id": i, "path": p, "kind": k, "reason": why} for i, p, k, why in r.get("prompt_paths") or []],
            "successor_waits": [{"id": i, "depends": d, "reason": why} for i, d, why in r.get("successors") or []]}
def plan_prs(items, offline=False, repos=None):
    """Open-PR lists for plan-check: the repos of queued items (or `repos`). offline: none read (all unknown), and no gh call is
    made for merge states either (the gh budget is set to 0, so an unread merge counts as not merged, as in the loop)."""
    repos = sorted(repos if repos is not None else {x["repo"] for x in items if status(x["id"]) is None and x["repo"] in REPOS})
    if offline:
        _gh_budget["left"] = 0
        return {r: None for r in repos}
    return {r: open_prs(r) for r in repos}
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
