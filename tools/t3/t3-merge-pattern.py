#!/usr/bin/env python3
"""T3 merge pattern for one BLOOM PR (Charlie t253u). Usage: t3-merge-pattern.py <pr> [--merge]. Read-only unless --merge.
Checks: out of draft, ready-to-merge + full-ci labels, latest CI run on head has 8/8 jobs success with every step run,
3 required checks pass, a queue review with blocking=0 recorded on this exact head (state/<item>/reviewed-sha), no
needs-fable-review hold, mergeStateStatus CLEAN, clean merge-tree, MAIN-RED absent, check-protected on main and on a
trial merge. Merges with gh pr merge --merge --match-head-commit (never --auto).
cw-merge-loop-backoff (25 Dec 2026), only for a PR that is not going to merge: the git and node checks are skipped once a condition
failed that they cannot change, and with --merge the last answer is repeated for BACKOFF_S while everything it rests on is the same
(--fresh turns that off). check-protected on main itself is remembered per main commit. A merge always follows the full pattern."""
import hashlib, json, os, glob, subprocess, sys, re, time
REPO = "cffbarkman-oss/BLOOM"; Q = os.path.expanduser("~/code/bark-queue"); MC = os.environ.get("T3_MERGECHECK", "/home/bark/code/bloom-mergecheck")
CACHE = os.path.expanduser("~/.cache/bark/t3-merge"); BACKOFF_S = 900
REQ = {"Bark workflow contract and handoff", "Bark accepted runtime contracts", "Static artifact integrity"}
def sh(*a, cwd=None, check=False):
    r = subprocess.run(list(a), cwd=cwd, capture_output=True, text=True)
    if check and r.returncode: raise SystemExit(f"FAIL {' '.join(a[:4])}: {r.stderr.strip()[:300]}")
    return r
def gj(*a): return json.loads(sh("gh", *a, check=True).stdout or "null")
def remembered(name):
    try: d = json.load(open(f"{CACHE}/{name}.json")); return d if isinstance(d, dict) else {}
    except Exception: return {}
def remember(name, d):
    try:
        os.makedirs(CACHE, exist_ok=True); t = f"{CACHE}/{name}.{os.getpid()}.tmp"
        with open(t, "w") as f: json.dump(d, f)
        os.replace(t, f"{CACHE}/{name}.json")
    except OSError: pass   # nothing remembered: the next call checks everything again
def text(p):
    try: return open(p, errors="replace").read()
    except OSError: return ""
def stamp(p):
    try: st = os.stat(p); return [p, st.st_mtime_ns, st.st_size]
    except OSError: return [p]
n = sys.argv[1]; do_merge = "--merge" in sys.argv
pr = gj("pr", "view", n, "--repo", REPO, "--json", "number,url,isDraft,labels,headRefOid,headRefName,mergeStateStatus,state,title")
H = pr["headRefOid"]; labels = {l["name"] for l in pr["labels"]}; bad = []
if pr["state"] != "OPEN": bad.append("not open")
if pr["isDraft"]: bad.append("draft")
if "ready-to-merge" not in labels: bad.append("no ready-to-merge")
need_full = "full-ci" in labels
runs = gj("run", "list", "--repo", REPO, "--commit", H, "--workflow", "CI", "--limit", "200", "--json", "databaseId,status,conclusion,createdAt")   # T3 18 Dec: 20 was too few; label-only skipped runs pushed the real run out
items = []
for d in glob.glob(Q + "/state/*/pr"):
    try:
        if open(d).read().strip() == pr["url"]: items.append(os.path.dirname(d))
    except Exception: pass
# Everything the reasons in HARD below are read from. While none of it changed, the full pattern would give the same reasons again.
key = hashlib.sha256(json.dumps([H, pr["state"], pr["isDraft"], sorted(labels), pr["mergeStateStatus"], pr["title"], sorted(sys.argv[2:]),
    [[r["databaseId"], r["status"], r["conclusion"]] for r in runs], text(Q + "/MAIN-RED"), os.path.exists(Q + "/MAIN-RED"),
    [[d, text(d + "/reviewed-sha"), text(d + "/status"), os.path.exists(d + "/needs-fable-review")] + [stamp(f) for f in sorted(glob.glob(f"{Q}/reviews/{os.path.basename(d)}.r*.md"))] for d in sorted(items)],
    [stamp(f) for f in sorted(glob.glob(f"{Q}/reports/*/t3rev-{n}-{H[:8]}.md") + glob.glob(f"{Q}/reports/*/t3dec-{n}-{H[:8]}.md"))]]).encode()).hexdigest()
HARD = re.compile(r"not open|draft|no ready-to-merge|CI run \d+ failed|no completed CI run|review: |MAIN-RED present|mergeStateStatus |.*: needs-fable-review hold")
last = remembered(f"pr-{n}"); age = time.time() - last.get("at", 0)
if do_merge and "--fresh" not in sys.argv and last.get("key") == key and 0 <= age < BACKOFF_S and any(HARD.match(b) for b in last.get("bad", [])):
    print(f"#{n} head {H[:8]} backoff: nothing changed since the full check {int(age)} s ago"); print("  NOT MERGING: " + "; ".join(last["bad"])); sys.exit(2)
real = None
for r in runs:
    if r["status"] != "completed" or r["conclusion"] in ("skipped", "cancelled"): continue   # a cancelled duplicate is no evidence; the next run on the same head is
    jobs = gj("run", "view", str(r["databaseId"]), "--repo", REPO, "--json", "jobs")["jobs"]
    full = [j for j in jobs if re.match(r"^(build|unit|system|gates) \((22|24)\)$", j["name"])]
    if need_full:
        # ci-07 two tiers (#235, docs/ci.md): on pull_request/push full runs the unit legs and system's test:system step run only on the
        # nightly schedule / manual dispatch, because gates' npm run check already runs npm test and test:system. Only those skips are allowed.
        def step_ok(j, s_):
            if s_["conclusion"] == "success": return True
            if s_["conclusion"] != "skipped": return False
            return j["name"].startswith("unit (") or (j["name"].startswith("system (") and "test:system" in s_["name"])
        gates_ran = all(any(s_["conclusion"] == "success" and "check" in s_["name"] for s_ in j["steps"]) for j in full if j["name"].startswith("gates ("))
        ok = len(full) == 8 and gates_ran and all(j["conclusion"] == "success" and all(step_ok(j, s_) for s_ in j["steps"]) for j in full)
        real = (r["databaseId"], ok, f"full {len(full)}/8"); break
    else:
        # Two-tier CI (21 Dec 2026): low-risk C1-C3 non-money PRs without full-ci pass on heavy Node 22 (build (22) + gates (22) + CI result) or light (light + CI result).
        by_name = {j["name"]: j for j in jobs}
        ci_res = by_name.get("CI result")
        b22, g22, lgt = by_name.get("build (22)"), by_name.get("gates (22)"), by_name.get("light")
        heavy_ok = bool(b22 and g22 and b22["conclusion"] == "success" and g22["conclusion"] == "success" and any(s_["conclusion"] == "success" and "check" in s_["name"] for s_ in g22["steps"]))
        light_ok = bool(lgt and lgt["conclusion"] == "success" and any(s_["conclusion"] == "success" and "check" in s_["name"] for s_ in lgt["steps"]))
        ok = bool(ci_res and ci_res["conclusion"] == "success" and (heavy_ok or light_ok))
        real = (r["databaseId"], ok, "heavy/light"); break
if not real: bad.append("no completed CI run on head")
elif not real[1]: bad.append(f"CI run {real[0]} failed {real[2]} check")
chk = sh("gh", "pr", "checks", n, "--repo", REPO).stdout
for name in REQ:
    if not re.search(re.escape(name) + r"\tpass", chk): bad.append("required check not pass: " + name)
rev_ok = False; why = "no queue review on head"
for d in items:
    item = os.path.basename(d)
    if os.path.exists(d + "/needs-fable-review"): bad.append(f"{item}: needs-fable-review hold")
    try: rs = open(d + "/reviewed-sha").read().strip()
    except Exception: continue
    if rs != H: continue
    files = sorted(glob.glob(f"{Q}/reviews/{item}.round*.md") + glob.glob(f"{Q}/reviews/{item}.r*.md"), key=os.path.getmtime)
    lines = [l for f in files[-1:] for l in open(f, errors="replace") if l.startswith("REVIEW ")]
    if lines and re.search(r"blocking=0\b", lines[-1]) and re.search(r"owner-decision=0\b", lines[-1]): rev_ok = True; why = f"{item}: {lines[-1].strip()[:120]}"
    elif lines: why = f"{item}: {lines[-1].strip()[:160]}"
if not rev_ok:   # T3's own fresh-session sandboxed review of this exact head (bin/t3-review.sh)
    for f in sorted(glob.glob(f"{Q}/reports/*/t3rev-{n}-{H[:8]}.md")):
        lines = [l for l in open(f, errors="replace") if l.startswith("REVIEW ")]
        if lines and re.search(r"blocking=0\b", lines[-1]) and re.search(r"owner-decision=0\b", lines[-1]): rev_ok = True; why = "t3: " + lines[-1].strip()[:120]
        elif lines: why = "t3: " + lines[-1].strip()[:160]
if not rev_ok:   # owner-decision>0 accepted only with a T3 decision record for this exact head (Charlie t253u delegation)
    for f in glob.glob(f"{Q}/reports/*/t3dec-{n}-{H[:8]}.md"):
        if f"OWNER-DECISION {n} {H} decided-by=T3" in open(f).read() and re.search(r"blocking=0\b", why) and re.search(r"residual-high=0\b", why):
            rev_ok = True; why += " + " + f
if not rev_ok: bad.append("review: " + why)
if os.path.exists(Q + "/MAIN-RED"):
    # --main-fix (t248 P0 fix-forward): MAIN-RED may stand only for the PR that fixes it: its title names the red main sha (8+ hex)
    # that MAIN-RED lists, and every other gate of the pattern still holds.
    red = open(Q + "/MAIN-RED").read(); shas = set(re.findall(r"^CI ([0-9a-f]{8})", red, re.M))
    if not ("--main-fix" in sys.argv and any(x in pr.get("title", "") for x in shas)): bad.append("MAIN-RED present")
if pr["mergeStateStatus"] != "CLEAN": bad.append("mergeStateStatus " + pr["mergeStateStatus"])
def git_checks():
    """merge-tree and the register fragments: git only, and the merge loop acts on "merge-tree conflict"."""
    sh("git", "fetch", "-q", "origin", cwd=MC); sh("git", "fetch", "-q", "origin", pr["headRefName"], cwd=MC)
    if sh("git", "merge-tree", "--write-tree", "origin/main", H, cwd=MC).returncode: bad.append("merge-tree conflict")
    # BLOOM #283 (per-package register fragments): once main has docs/registers.d, a PR branch that predates it carries no fragments,
    # and merging it would leave main's fragments stale (a real red, not queue-51 staleness). It needs a merge-main and a new CI run.
    if sh("git", "cat-file", "-e", "origin/main:docs/registers.d/README.md", cwd=MC).returncode == 0 and \
       sh("git", "cat-file", "-e", H + ":docs/registers.d/README.md", cwd=MC).returncode != 0:
        bad.append("branch predates the register fragments (#283): run ~/bin/t3-merge-main.sh, then full CI and a review")
def main_protected():
    """check-protected of origin/main itself. A pass is remembered for exactly this main commit (which holds the script and all it reads),
    this node and these installed packages, and used only when the checkout is clean at that commit. A failure is never remembered."""
    sha = sh("git", "rev-parse", "origin/main", cwd=MC).stdout.strip()
    k = [sha, sh("git", "rev-parse", "origin/main:scripts/check-protected.mjs", cwd=MC).stdout.strip(), sh("node", "--version", cwd=MC).stdout.strip(), stamp(MC + "/node_modules/.package-lock.json")]
    st = sh("git", "status", "--porcelain", cwd=MC)
    here = sh("git", "rev-parse", "HEAD", cwd=MC).stdout.strip() == sha and st.returncode == 0 and not st.stdout.strip()
    if all(k) and here and remembered("main-protected").get("key") == k: return True
    if sh("node", "scripts/check-protected.mjs", "--base", "origin/main", cwd=MC).returncode: return False
    if all(k) and here: remember("main-protected", {"key": k, "at": time.time()})
    return True
# GitHub reports a conflict as DIRTY, so a PR that already fails and that GitHub calls CLEAN or UNSTABLE needs no local git work.
if not bad or pr["mergeStateStatus"] not in ("CLEAN", "UNSTABLE"): git_checks()
if not bad:
    sh("git", "checkout", "-q", "--detach", "origin/main", cwd=MC)
    if not main_protected(): bad.append("check-protected on main failed")
if not bad:
    m = sh("git", "-c", "user.name=t3", "-c", "user.email=t3@local", "merge", "-q", "--no-ff", "--no-edit", H, cwd=MC)
    p2 = sh("node", "scripts/check-protected.mjs", "--base", "origin/main", cwd=MC) if not m.returncode else m
    if p2.returncode: bad.append("check-protected on trial merge failed: " + (p2.stdout + p2.stderr).strip()[-200:])
    sh("git", "merge", "--abort", cwd=MC); sh("git", "reset", "-q", "--hard", "origin/main", cwd=MC); sh("git", "checkout", "-q", "--detach", "origin/main", cwd=MC)
print(f"#{n} head {H[:8]} ci={real} review={why}")
if bad: remember(f"pr-{n}", {"key": key, "bad": bad, "at": time.time()}); print("  NOT MERGING: " + "; ".join(bad)); sys.exit(2)
if not do_merge: print("  PASS (dry)"); sys.exit(0)
r = sh("gh", "pr", "merge", n, "--repo", REPO, "--merge", "--match-head-commit", H)
v = gj("pr", "view", n, "--repo", REPO, "--json", "state,mergeCommit,mergedAt")
print(f"  merge: {v['state']} {(v.get('mergeCommit') or {}).get('oid')} {v.get('mergedAt')} {r.stderr.strip()[:200]}")
sys.exit(0 if v["state"] == "MERGED" else 3)

