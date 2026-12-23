"""bqlib/auto_merge.py: opt-in fail-closed auto-merge and merge-loop throughput helpers (PR-BQ-C).

Off unless settings auto_merge.enabled is exactly true. While it is omitted or false, the runner never merges and
existing label, review and CI behaviour is unchanged. Design: docs/howto.d/pr-bq-c-auto-merge.md."""
import os, re, json, time, datetime, subprocess
from bqlib.common import DRY, P, QUEUE_TSV, _IS_RUNNER, now_s
from bqlib.settings import REPOS, SETTINGS, log, scrub
from bqlib.state import sget
from bqlib.tsv import parse_tsv
from bqlib.github import (SHA_RE, ci_full_run_state, ci_policy_repo, main_red, pr_renamed_from, sh,
    _pr_files_uncached)
from bqlib.models import (P4_RE, p4_skip, rebind, rebind_all, rebind_candidates, rebind_transient,
    stale_base_gate)
from bqlib.scheduler import emit_alert

AM_BLOCK_LABELS = ("needs-owner-decision", "do-not-merge", "experiment", "exp-deepseek-1214", "hold", "protected", "money-path")
AM_EXP_BRANCH_RE = re.compile(r"^exp/deepseek-1214(?:/|$)")
AM_EXP_TITLE_RE = re.compile(r"^\[EXP DeepSeek-1214\]")
AM_DENY_PREFIXES = (
    ".github/", "programs/",
    "packages/execution/", "packages/wallet/", "packages/solana/", "packages/launch/", "packages/rewards/",
    "packages/quote/", "packages/pnl/", "packages/server/", "packages/rpc/", "packages/cli/",
    "packages/embedded/", "packages/venues/", "packages/bags/", "packages/frontier-",
    "docs/audit/protected-changes", "scripts/check-",
)
AM_DENY_WORDS = re.compile(
    r"(?:^|/)(?:fees?|referrals?|custody|signing|signer|authority|legal|compliance|treasury|escrow|"
    r"money-path|money_path|wallet|ledger)(?:/|$|\.|-)", re.I)
AM_STATE = P("state", "auto-merge.json")
AM_REBIND_STATE = P("state", "auto-rebind.json")
AM_VIEW_JSON = "number,url,state,isDraft,labels,headRefOid,headRefName,baseRefName,mergeable,mergeStateStatus,title,changedFiles"
AM_MERGE_FLAGS = ("--merge",)   # never --squash, never --rebase, never --admin
AM_CHECK_OK = ("pass", "skipping", "success", "neutral")
AM_CHECK_PENDING = ("pending", "queued", "in_progress", "waiting", "requested")
AM_BACKOFF_S = (30, 60, 120, 300, 600)

def am_cfg():
    """settings.auto_merge with its defaults. Off unless `enabled` is really true: an odd value keeps it off."""
    c = SETTINGS.get("auto_merge")
    c = c if isinstance(c, dict) else {}
    def num(k, d, lo=0):
        try: return max(lo, int(c.get(k, d)))
        except Exception: return d
    repos = c.get("repos") if isinstance(c.get("repos"), list) else ["BLOOM"]
    return {"enabled": c.get("enabled") is True, "max_per_poll": num("max_per_poll", 1, 1),
            "max_per_day": num("max_per_day", 8, 1), "cooldown_sec": num("cooldown_sec", 300, 0),
            "repos": [r for r in repos if isinstance(r, str) and r]}

def am_deny(reason, detail=""):
    reason = str(reason or "UNKNOWN")
    return {"ok": False, "verdict": f"DENY({reason})", "reason": reason, "detail": str(detail or ""), "head": ""}

def am_allow(head):
    return {"ok": True, "verdict": "ELIGIBLE", "reason": "ELIGIBLE", "detail": "", "head": str(head or "")}

def am_label_names(info):
    labs = (info or {}).get("labels")
    if not isinstance(labs, list): return None
    out = []
    for x in labs:
        if isinstance(x, dict) and x.get("name"): out.append(str(x["name"]))
        elif isinstance(x, str) and x: out.append(x)
        else: return None
    return out

def am_path_denied(path, protected=()):
    """The deny reason for one changed path, or "" when the path is allowed. Unknown/empty path fails closed."""
    p = str(path or "").strip().replace("\\", "/")
    if not p or p.startswith("/") or ".." in p.split("/"): return "PATH_UNKNOWN"
    low = p.lower()
    if any(low == pref.rstrip("/").lower() or low.startswith(pref.lower()) for pref in AM_DENY_PREFIXES):
        return "PROTECTED_PATH" if "protected-changes" in low or low.startswith(".github/") or low.startswith("programs/") else "MONEY_PATH"
    if AM_DENY_WORDS.search(p): return "MONEY_PATH"
    if not p4_skip(p) and P4_RE.search(p): return "MONEY_PATH"
    for n in protected or ():
        n = str(n or "").strip().replace("\\", "/")
        if n and (p == n or p.startswith(n.rstrip("/") + "/") or n.startswith(p.rstrip("/") + "/")): return "PROTECTED_PATH"
    return ""

def am_protected_needles(repo):
    """Paths named by the repo's protected-changes register, [] when the checkout is absent, None when it cannot be read."""
    root = str((REPOS.get(repo) or {}).get("path") or "")
    if not root or not os.path.isdir(root): return []
    files = []
    shared = os.path.join(root, "docs", "audit", "protected-changes.md")
    frag = os.path.join(root, "docs", "audit", "protected-changes.d")
    try:
        if os.path.isfile(shared): files.append(shared)
        if os.path.isdir(frag):
            files += [os.path.join(frag, n) for n in sorted(os.listdir(frag)) if n.endswith(".md")]
        needles = []
        for f in files:
            text = open(f, encoding="utf-8", errors="replace").read()
            for m in re.finditer(r"(?:whole:)?((?:packages|programs|apps|scripts|docs|\.github)/[A-Za-z0-9._@+/-]+)", text):
                needles.append(m.group(1).rstrip("/"))
        return needles
    except OSError:
        return None

def am_item_for_url(url):
    if not url: return None
    for it in parse_tsv(QUEUE_TSV):
        if sget(it["id"], "pr") == url: return it
    return None

def am_read_json(path, default):
    try:
        d = json.loads(open(path, encoding="utf-8").read())
        return d if isinstance(d, dict) else default
    except Exception:
        return default

def am_write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, path)

def am_day(now=None):
    return datetime.datetime.fromtimestamp(now or time.time(), datetime.timezone.utc).strftime("%Y-%m-%d")

def am_state(now=None):
    st = am_read_json(AM_STATE, {})
    day = am_day(now)
    if st.get("day") != day: st = {"day": day, "count": 0, "last": 0, "decisions": list(st.get("decisions") or [])[-40:]}
    st.setdefault("count", 0); st.setdefault("last", 0); st.setdefault("decisions", [])
    return st

def am_record(decision, now=None):
    now = now or time.time(); st = am_state(now)
    row = {"at": now_s(), "repo": decision.get("repo"), "pr": decision.get("pr"), "verdict": decision.get("verdict"),
           "reason": decision.get("reason"), "detail": (decision.get("detail") or "")[:160], "head": (decision.get("head") or "")[:12]}
    st["decisions"] = (list(st.get("decisions") or []) + [row])[-40:]
    am_write_json(AM_STATE, st)
    log(f"auto-merge {decision.get('repo')}#{decision.get('pr')}: {decision.get('verdict')}"
        + (f" {decision.get('detail')}" if decision.get("detail") else "")
        + (f" head={(decision.get('head') or '')[:8]}" if decision.get("head") else ""))
    return st

def am_caps_deny(cfg, poll_n, now=None):
    now = now or time.time(); st = am_state(now)
    if poll_n >= cfg["max_per_poll"]: return am_deny("CAP_POLL", f"max_per_poll {cfg['max_per_poll']}")
    if int(st.get("count") or 0) >= cfg["max_per_day"]: return am_deny("CAP_DAY", f"max_per_day {cfg['max_per_day']}")
    last = float(st.get("last") or 0)
    if cfg["cooldown_sec"] and last and now - last < cfg["cooldown_sec"]:
        return am_deny("COOLDOWN", f"cooldown_sec {cfg['cooldown_sec']}")
    return None

def am_main_green(repo):
    """(ok, reason, detail). MAIN-RED denies. An unreadable trunk check denies (fail closed)."""
    if main_red(): return False, "MAIN_RED", "MAIN-RED is present"
    r = REPOS.get(repo) or {}
    slug, trunk = r.get("slug"), r.get("trunk") or "main"
    if not slug: return False, "API_ERROR", f"unknown repo {repo}"
    try:
        q = sh(["gh", "run", "list", "-R", slug, "--branch", trunk, "--event", "push", "-L", "8",
                "--json", "workflowName,status,conclusion,headSha"], timeout=60)
    except subprocess.TimeoutExpired:
        return False, "MAIN_UNKNOWN", "gh run list on trunk timed out"
    if q.returncode != 0:
        return False, "MAIN_UNKNOWN", f"gh run list on trunk failed ({(q.stderr or q.stdout or '')[:80]})"
    try: runs = json.loads(q.stdout or "[]")
    except Exception: return False, "MAIN_UNKNOWN", "trunk run list unreadable"
    if not isinstance(runs, list): return False, "MAIN_UNKNOWN", "trunk run list is not a list"
    seen = {}
    for x in runs:
        if not isinstance(x, dict): return False, "MAIN_UNKNOWN", "trunk run entry unreadable"
        name = str(x.get("workflowName") or "")
        if not name or name in seen: continue
        if (x.get("status") or "") != "completed": continue
        seen[name] = str(x.get("conclusion") or "")
    if not seen: return False, "MAIN_UNKNOWN", "no finished trunk push run"
    bad = [f"{n}:{c or '?'}" for n, c in seen.items() if c != "success"]
    if bad: return False, "MAIN_RED", "trunk checks not green: " + ", ".join(bad[:4])
    return True, "", ""

def am_checks_ok(slug, number, head, item=None):
    """(ok, reason, detail) for required / full-ci checks on `head`. Unknown fails closed."""
    try:
        q = sh(["gh", "pr", "checks", str(number), "-R", slug, "--json", "name,state,bucket"], timeout=60)
    except subprocess.TimeoutExpired:
        return False, "CI_UNKNOWN", "gh pr checks timed out"
    if q.returncode not in (0, 8):
        return False, "CI_UNKNOWN", f"gh pr checks failed ({(q.stderr or q.stdout or '')[:80]})"
    try: checks = json.loads(q.stdout or "[]")
    except Exception: return False, "CI_UNKNOWN", "gh pr checks unreadable"
    if not isinstance(checks, list) or not checks: return False, "CI_UNKNOWN", "no checks on the head"
    pending, bad = [], []
    for c in checks:
        if not isinstance(c, dict) or not c.get("name"): return False, "CI_UNKNOWN", "a check entry is unreadable"
        bucket = str(c.get("bucket") or c.get("state") or "").lower()
        if bucket in AM_CHECK_PENDING or not bucket: pending.append(c["name"])
        elif bucket not in AM_CHECK_OK: bad.append(f"{c['name']}:{bucket}")
    if pending: return False, "CI_PENDING", ", ".join(pending[:6])
    if bad: return False, "CI_FAILED", ", ".join(bad[:6])
    if item and ci_policy_repo(item):
        url = sget(item["id"], "pr") or ""
        st = ci_full_run_state(item["id"], url, head)
        if st is None: return False, "CI_UNKNOWN", "full-ci run state unknown"
        if st == "pending": return False, "CI_PENDING", "full-ci still pending"
        if st != "pass": return False, "CI_FAILED", "full-ci not pass: " + ",".join(st if isinstance(st, list) else [str(st)])
    return True, "", ""

def am_stale_ok(repo, info, item):
    """(ok, reason, detail). Behind or conflicted denies. Unknown fails closed."""
    mergeable = (info or {}).get("mergeable")
    state = str((info or {}).get("mergeStateStatus") or (info or {}).get("mergeableState") or "").upper()
    if mergeable is not True: return False, "NOT_MERGEABLE", f"mergeable={mergeable!r}"
    if not state: return False, "STALE_BASE", "mergeStateStatus missing"
    if state in ("DIRTY", "CONFLICTING"): return False, "STALE_BASE", f"mergeStateStatus {state}"
    if state in ("BEHIND",): return False, "STALE_BASE", "PR is behind main"
    if state not in ("CLEAN", "HAS_HOOKS"): return False, "STALE_BASE", f"mergeStateStatus {state}"
    if item:
        head = str(info.get("headRefOid") or "")
        want, note, _ = stale_base_gate(item["id"], item, head)
        if want != "ready-to-merge":
            return False, "STALE_BASE", (note or want or "stale_base_gate not clean")[:160]
    return True, "", ""

def am_decide(ctx):
    """Pure eligibility decision from a filled context. Missing/unknown fields deny."""
    if not isinstance(ctx, dict): return am_deny("API_ERROR", "no context")
    info = ctx.get("info")
    if not isinstance(info, dict): return am_deny("API_ERROR", "PR view missing")
    if info.get("state") != "OPEN": return am_deny("NOT_OPEN", str(info.get("state") or "unknown"))
    if info.get("isDraft") is not False: return am_deny("DRAFT", "PR is draft or draft flag unknown")
    labels = am_label_names(info)
    if labels is None: return am_deny("API_ERROR", "labels unreadable")
    if "ready-to-merge" not in labels: return am_deny("NO_READY_LABEL", "ready-to-merge missing")
    hit = [x for x in AM_BLOCK_LABELS if x in labels]
    if hit: return am_deny("BLOCKING_LABEL", ",".join(hit))
    branch = str(info.get("headRefName") or "")
    title = str(info.get("title") or "")
    if not branch: return am_deny("API_ERROR", "head branch missing")
    if AM_EXP_BRANCH_RE.search(branch): return am_deny("EXP_BRANCH", branch)
    if AM_EXP_TITLE_RE.search(title): return am_deny("EXP_TITLE", title[:80])
    head = str(info.get("headRefOid") or "")
    if not SHA_RE.fullmatch(head): return am_deny("API_ERROR", "head SHA missing")
    if ctx.get("main_ok") is not True:
        return am_deny(ctx.get("main_reason") or "MAIN_UNKNOWN", ctx.get("main_detail") or "main is not confirmed green")
    if ctx.get("checks_ok") is not True:
        return am_deny(ctx.get("checks_reason") or "CI_UNKNOWN", ctx.get("checks_detail") or "checks not confirmed green")
    if ctx.get("stale_ok") is not True:
        return am_deny(ctx.get("stale_reason") or "STALE_BASE", ctx.get("stale_detail") or "stale-base not confirmed clean")
    files = ctx.get("files")
    if files is None: return am_deny("FILES_UNKNOWN", "changed files unknown")
    if not isinstance(files, list): return am_deny("FILES_UNKNOWN", "changed files unreadable")
    protected = ctx.get("protected")
    if protected is None: return am_deny("PROTECTED_PATH", "protected-regions manifest unreadable")
    for f in files:
        why = am_path_denied(f, protected)
        if why: return am_deny(why, str(f)[:120])
    return am_allow(head)

def am_pr_view(slug, number):
    try:
        q = sh(["gh", "pr", "view", str(number), "-R", slug, "--json", AM_VIEW_JSON], timeout=60)
    except subprocess.TimeoutExpired:
        return None
    if q.returncode != 0: return None
    try: d = json.loads(q.stdout or "{}")
    except Exception: return None
    return d if isinstance(d, dict) else None

def am_pr_files(url, head, info):
    files = _pr_files_uncached(url, info)
    if files is None: return None
    old = pr_renamed_from(url, head)
    if old is None: return None
    return list(files) + [p for p in old if p not in files]

def am_evaluate(repo, number, info=None):
    """Fetch and decide one PR. Never merges. Fail closed on any API error."""
    r = REPOS.get(repo) or {}
    slug = r.get("slug")
    if not slug: return dict(am_deny("API_ERROR", f"unknown repo {repo}"), repo=repo, pr=number)
    info = info if isinstance(info, dict) else am_pr_view(slug, number)
    if not isinstance(info, dict):
        return dict(am_deny("API_ERROR", "gh pr view failed"), repo=repo, pr=number)
    url = str(info.get("url") or f"https://github.com/{slug}/pull/{number}")
    head = str(info.get("headRefOid") or "")
    item = am_item_for_url(url)
    main_ok, main_reason, main_detail = am_main_green(repo)
    checks_ok, checks_reason, checks_detail = (False, "API_ERROR", "no head") if not SHA_RE.fullmatch(head) \
        else am_checks_ok(slug, number, head, item)
    stale_ok, stale_reason, stale_detail = am_stale_ok(repo, info, item)
    files = am_pr_files(url, head, info) if SHA_RE.fullmatch(head) else None
    protected = am_protected_needles(repo)
    d = am_decide({"info": info, "main_ok": main_ok, "main_reason": main_reason, "main_detail": main_detail,
                   "checks_ok": checks_ok, "checks_reason": checks_reason, "checks_detail": checks_detail,
                   "stale_ok": stale_ok, "stale_reason": stale_reason, "stale_detail": stale_detail,
                   "files": files, "protected": protected})
    d.update(repo=repo, pr=number, url=url, item=(item or {}).get("id"))
    return d

def am_list_open(repo):
    r = REPOS.get(repo) or {}
    slug = r.get("slug")
    if not slug: return None
    try:
        q = sh(["gh", "pr", "list", "-R", slug, "--state", "open", "--limit", "200",
                "--json", "number,url,title,isDraft,labels,headRefOid,headRefName"], timeout=60)
    except subprocess.TimeoutExpired:
        return None
    if q.returncode != 0: return None
    try: listed = json.loads(q.stdout or "[]")
    except Exception: return None
    return listed if isinstance(listed, list) else None

def am_merge_cmd(slug, number, head):
    """The only merge command auto-merge may send: merge method merge, head SHA pinned."""
    return ["gh", "pr", "merge", str(number), "-R", slug, "--merge", "--match-head-commit", head]

def am_merge_ok(cmd):
    c = [str(x) for x in (cmd or [])]
    if len(c) != 9 or c[0] != "gh" or c[1:3] != ["pr", "merge"] or c[4] != "-R": return False
    if c[6] != "--merge" or c[7] != "--match-head-commit": return False
    if any(x in ("--squash", "--rebase", "--admin") for x in c): return False
    return bool(re.fullmatch(r"[0-9]+", c[3]) and SHA_RE.fullmatch(c[8])
                and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", c[5]))

def am_merge(repo, number, head):
    """Merge one eligible PR. Re-reads the head first; a moved head is HEAD_RACE. Never squash/rebase/force."""
    r = REPOS.get(repo) or {}
    slug = r.get("slug")
    if not slug or not SHA_RE.fullmatch(head or ""): return False, "API_ERROR", "repo or head missing"
    info = am_pr_view(slug, number)
    if not isinstance(info, dict): return False, "API_ERROR", "re-read before merge failed"
    now_head = str(info.get("headRefOid") or "")
    if now_head != head: return False, "HEAD_RACE", f"head moved {head[:8]} -> {now_head[:8] or '?'}"
    cmd = am_merge_cmd(slug, number, head)
    if not am_merge_ok(cmd): return False, "API_ERROR", "merge command refused"
    if DRY: return False, "DRY", "dry run: merge not sent"
    try: q = sh(cmd, timeout=120)
    except subprocess.TimeoutExpired: return False, "API_ERROR", "gh pr merge timed out"
    if q.returncode != 0:
        return False, "API_ERROR", f"gh pr merge failed ({(q.stderr or q.stdout or '')[:120]})"
    return True, "MERGED", f"merged with merge_method=merge at {head[:8]}"

def am_check_report(repo):
    """[(pr, verdict line)] for every open PR of repo. Never merges."""
    listed = am_list_open(repo)
    if listed is None: return None
    out = []
    for p in listed:
        if not isinstance(p, dict) or not p.get("number"): continue
        d = am_evaluate(repo, int(p["number"]))
        line = f"{repo}#{p['number']}\t{d['verdict']}" + (f"\t{d['detail']}" if d.get("detail") else "")
        out.append((int(p["number"]), d, line))
        am_record(d)
    return out

def am_tick(now=None):
    """Runner pass: when auto_merge.enabled is true, merge eligible PRs under the caps. Off: no gh call, no merge."""
    cfg = am_cfg()
    if not cfg["enabled"]: return []
    if not _IS_RUNNER[0]:
        log("auto-merge: waits for the runner process (only the runner merges; PR-BQ-C)")
        return []
    now = now or time.time(); done = []; poll_n = 0
    for repo in cfg["repos"]:
        listed = am_list_open(repo)
        if listed is None:
            d = dict(am_deny("API_ERROR", f"open PR list for {repo} unknown"), repo=repo, pr="-")
            am_record(d, now); continue
        for p in listed:
            if not isinstance(p, dict) or not p.get("number"): continue
            cap = am_caps_deny(cfg, poll_n, now)
            d = am_evaluate(repo, int(p["number"]))
            if d["ok"] and cap:
                d = dict(cap, repo=repo, pr=int(p["number"]), url=d.get("url"), head=d.get("head"))
            am_record(d, now)
            if not d["ok"]: continue
            ok, reason, detail = am_merge(repo, int(p["number"]), d["head"])
            rec = {"repo": repo, "pr": int(p["number"]), "verdict": "MERGED" if ok else f"DENY({reason})",
                   "reason": reason, "detail": detail, "head": d["head"]}
            am_record(rec, now)
            if ok:
                st = am_state(now); st["count"] = int(st.get("count") or 0) + 1; st["last"] = now
                am_write_json(AM_STATE, st); poll_n += 1; done.append(rec)
            elif reason == "HEAD_RACE":
                emit_alert("auto-merge-head-race", f"{repo}#{p['number']}: {detail}", severity="P1")
    return done

def am_rebind_state():
    return am_read_json(AM_REBIND_STATE, {})

def am_rebind_tick(now=None):
    """Carry reviewed-sha across a clean merge-main. Transient failures retry with backoff; they are never marked tried forever."""
    if not _IS_RUNNER[0]: return []
    now = now or time.time(); st = am_rebind_state(); out = []
    for id in rebind_candidates(include_blocked=False):
        note = sget(id, "note") or ""
        rec = st.get(id) if isinstance(st.get(id), dict) else {}
        if rec.get("note") == note and now < float(rec.get("next") or 0): continue
        rc, lines = rebind(id, apply=True, who="auto-rebind")
        text = "\n".join(lines)
        if rc == 0:
            st.pop(id, None); out.append((id, 0, lines))
            log(f"{id}: auto-rebind carried the review binding across a clean merge-main (PR-BQ-C)")
            continue
        tries = int(rec.get("tries") or 0) + 1 if rec.get("note") == note else 1
        if rebind_transient(lines):
            wait = AM_BACKOFF_S[min(tries - 1, len(AM_BACKOFF_S) - 1)]
            st[id] = {"note": note, "tries": tries, "next": now + wait, "kind": "transient", "why": text[-160:]}
            log(f"{id}: auto-rebind transient failure ({tries}); retry in {wait}s: {scrub(text.splitlines()[0] if text else '')[:120]}")
            if tries >= 3:
                emit_alert("auto-rebind-retry", f"{id}: auto-rebind still failing after {tries} tries: {text.splitlines()[0][:120]}",
                           severity="P1")
        else:
            st[id] = {"note": note, "tries": tries, "next": now + 86400, "kind": "permanent", "why": text[-160:]}
            log(f"{id}: auto-rebind refused (needs a fresh review): {scrub(text.splitlines()[0] if text else '')[:140]}")
        out.append((id, rc, lines))
    am_write_json(AM_REBIND_STATE, st)
    return out

def am_status_line():
    cfg = am_cfg(); st = am_state()
    if not cfg["enabled"]:
        return "- Auto-merge: off (settings auto_merge.enabled is not true; PR-BQ-C). `bqueue auto-merge-check --repo BLOOM` inspects without merging."
    last = (st.get("decisions") or [])[-3:]
    bits = [f"{x.get('repo')}#{x.get('pr')} {x.get('verdict')}" for x in last]
    return (f"- Auto-merge: on; today {int(st.get('count') or 0)} of {cfg['max_per_day']}; "
            f"max {cfg['max_per_poll']} per poll; cooldown {cfg['cooldown_sec']}s"
            + (f"; recent: {'; '.join(bits)}" if bits else "; no decision yet"))

def am_loop_retry(apply_rebind=True):
    """One merge-loop pass used by hooks/t3-merge-loop.sh: auto-rebind with retry, then inspect. Never a one-shot stall."""
    rebinds = rebind_all(apply=apply_rebind, who="merge-loop", skip_tried=True, include_blocked=False)
    return rebinds
