#!/usr/bin/env python3
"""T3 merge pattern for one BLOOM PR (Charlie t253u). Usage: t3-merge-pattern.py <pr> [--merge]. Read-only unless --merge.
Checks: out of draft, ready-to-merge + full-ci labels, latest CI run on head has 8/8 jobs success with every step run,
3 required checks pass, a queue review with blocking=0 recorded on this exact head (state/<item>/reviewed-sha), no
needs-fable-review hold, mergeStateStatus CLEAN, clean merge-tree, MAIN-RED absent, check-protected on main and on a
trial merge. Merges with gh pr merge --merge --match-head-commit (never --auto)."""
import json, os, glob, subprocess, sys, re
REPO = "cffbarkman-oss/BLOOM"; Q = os.path.expanduser("~/code/bark-queue"); MC = "/home/bark/code/bloom-mergecheck"
REQ = {"Bark workflow contract and handoff", "Bark accepted runtime contracts", "Static artifact integrity"}
def sh(*a, cwd=None, check=False):
    r = subprocess.run(list(a), cwd=cwd, capture_output=True, text=True)
    if check and r.returncode: raise SystemExit(f"FAIL {' '.join(a[:4])}: {r.stderr.strip()[:300]}")
    return r
def gj(*a): return json.loads(sh("gh", *a, check=True).stdout or "null")
n = sys.argv[1]; do_merge = "--merge" in sys.argv
pr = gj("pr", "view", n, "--repo", REPO, "--json", "number,url,isDraft,labels,headRefOid,headRefName,mergeStateStatus,state,title")
H = pr["headRefOid"]; labels = {l["name"] for l in pr["labels"]}; bad = []
if pr["state"] != "OPEN": bad.append("not open")
if pr["isDraft"]: bad.append("draft")
if "ready-to-merge" not in labels: bad.append("no ready-to-merge")
need_full = "full-ci" in labels
runs = gj("run", "list", "--repo", REPO, "--commit", H, "--workflow", "CI", "--limit", "200", "--json", "databaseId,status,conclusion,createdAt")   # T3 18 Dec: 20 was too few; label-only skipped runs pushed the real run out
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
items = []
for d in glob.glob(Q + "/state/*/pr"):
    try:
        if open(d).read().strip() == pr["url"]: items.append(os.path.dirname(d))
    except Exception: pass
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
sh("git", "fetch", "-q", "origin", cwd=MC); sh("git", "fetch", "-q", "origin", pr["headRefName"], cwd=MC)
if sh("git", "merge-tree", "--write-tree", "origin/main", H, cwd=MC).returncode: bad.append("merge-tree conflict")
# BLOOM #283 (per-package register fragments): once main has docs/registers.d, a PR branch that predates it carries no fragments,
# and merging it would leave main's fragments stale (a real red, not queue-51 staleness). It needs a merge-main and a new CI run.
if sh("git", "cat-file", "-e", "origin/main:docs/registers.d/README.md", cwd=MC).returncode == 0 and    sh("git", "cat-file", "-e", H + ":docs/registers.d/README.md", cwd=MC).returncode != 0:
    bad.append("branch predates the register fragments (#283): run ~/bin/t3-merge-main.sh, then full CI and a review")
sh("git", "checkout", "-q", "--detach", "origin/main", cwd=MC)
p1 = sh("node", "scripts/check-protected.mjs", "--base", "origin/main", cwd=MC)
if p1.returncode: bad.append("check-protected on main failed")
if not bad:
    m = sh("git", "-c", "user.name=t3", "-c", "user.email=t3@local", "merge", "-q", "--no-ff", "--no-edit", H, cwd=MC)
    p2 = sh("node", "scripts/check-protected.mjs", "--base", "origin/main", cwd=MC) if not m.returncode else m
    if p2.returncode: bad.append("check-protected on trial merge failed: " + (p2.stdout + p2.stderr).strip()[-200:])
    sh("git", "merge", "--abort", cwd=MC); sh("git", "reset", "-q", "--hard", "origin/main", cwd=MC); sh("git", "checkout", "-q", "--detach", "origin/main", cwd=MC)
print(f"#{n} head {H[:8]} ci={real} review={why}")
if bad: print("  NOT MERGING: " + "; ".join(bad)); sys.exit(2)
if not do_merge: print("  PASS (dry)"); sys.exit(0)
r = sh("gh", "pr", "merge", n, "--repo", REPO, "--merge", "--match-head-commit", H)
v = gj("pr", "view", n, "--repo", REPO, "--json", "state,mergeCommit,mergedAt")
print(f"  merge: {v['state']} {(v.get('mergeCommit') or {}).get('oid')} {v.get('mergedAt')} {r.stderr.strip()[:200]}")
sys.exit(0 if v["state"] == "MERGED" else 3)

