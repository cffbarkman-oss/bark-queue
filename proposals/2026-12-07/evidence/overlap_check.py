#!/usr/bin/env python3
"""Planner overlap check for the 2026-12-07 queue proposal (read-only).

Re-uses the bqueue.py area semantics (is_glob/lit/area_overlap/file_in_area, copied
verbatim) and the runner's open-PR rule (item_reason): only PRs whose base is the item's
trunk, or whose head is the trunk (#10), are considered; settings.json ignore lists apply.

Inputs (all read-only):
  ../../../queue.tsv, ../../../settings.json        current queue (six rf items) and runner settings
  ../queue-ready.tsv, ../queue-hold.tsv              this proposal
  pr10..pr14-files.txt, bloom-pr50/54-files.txt      open-PR file lists saved with `gh pr view --json files`
  git -C /home/bark/code/bark-recon show <trunk>:docs/audit/protected-regions.json, ls-tree <trunk>
Output: printed report (saved as overlap-check.txt).
"""
import fnmatch, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROP = os.path.dirname(HERE)
QROOT = os.path.dirname(os.path.dirname(PROP))
RECON = "/home/bark/code/bark-recon"
TRUNK = {"bark-recon": "origin/frontier/round3b-2026-12", "BLOOM": "origin/main"}
TRUNK_NAME = {"bark-recon": "frontier/round3b-2026-12", "BLOOM": "main"}
COLS = ["id", "repo", "base", "model", "prompt_file", "areas", "depends", "commit_subject", "title", "adopt"]

# --- copied from bqueue.py ---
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
# -----------------------------

def parse(path):
    rows = []
    with open(path) as f:
        lines = f.read().splitlines()
    for n, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"): continue
        parts = line.split("\t")
        if len(parts) != 10: sys.exit(f"{path}:{n}: {len(parts)} columns, expected 10")
        rows.append(dict(zip(COLS, parts), _src=os.path.basename(path)))
    return rows

def areas(it): return [a.strip() for a in it["areas"].split(",") if a.strip()]
def deps(it): return [d.strip() for d in it["depends"].split(",") if d.strip() and d.strip() != "-"]
def lines(name):
    p = os.path.join(HERE, name)
    return [l.strip() for l in open(p) if l.strip()] if os.path.exists(p) else []

current = parse(os.path.join(QROOT, "queue.tsv"))
ready = parse(os.path.join(PROP, "queue-ready.tsv"))
hold = parse(os.path.join(PROP, "queue-hold.tsv"))
new = ready + hold
everything = current + new
byid = {it["id"]: it for it in everything}
settings = json.load(open(os.path.join(QROOT, "settings.json")))
problems = []

print("# Overlap check, proposal 2026-12-07")
print(f"current queue items: {len(current)}; proposed READY: {len(ready)}; proposed HOLD: {len(hold)}")
print(f"settings: overlap_ignore_prs={settings.get('overlap_ignore_prs')} overlap_ignore_by_item={settings.get('overlap_ignore_by_item')}")

# 1. format
print("\n## 1. Format")
ids = set()
for it in new:
    i = it["id"]
    if not re.fullmatch(r"[a-z0-9-]+", i) or len(i) > 48: problems.append(f"bad id {i}")
    if not re.fullmatch(r"[a-z]+-\d\d-[a-z0-9-]+", i): problems.append(f"id not group-number-slug: {i}")
    if i in ids or i in {c['id'] for c in current}: problems.append(f"duplicate id {i}")
    ids.add(i)
    if it["repo"] not in ("bark-recon", "BLOOM"): problems.append(f"{i}: repo {it['repo']}")
    if it["base"] != "@trunk": problems.append(f"{i}: base {it['base']}")
    if it["model"] not in ("fable", "opus", "volume"): problems.append(f"{i}: model {it['model']}")
    if it["adopt"] != "-": problems.append(f"{i}: adopt must be -")
    if it["prompt_file"] != i + ".md" or not os.path.exists(os.path.join(PROP, "prompts", it["prompt_file"])):
        problems.append(f"{i}: prompt file missing")
    for d in deps(it):
        if d not in byid: problems.append(f"{i}: depends on unknown id {d}")
    is_hold = it["_src"] == "queue-hold.tsv"
    if is_hold != ("[HOLD:" in it["title"]): problems.append(f"{i}: HOLD bracket mismatch")
    if it["model"] == "volume" and "[HOLD: volume model not set up]" not in it["title"]:
        problems.append(f"{i}: volume item not held")
    subj = it["commit_subject"]
    if it["repo"] == "bark-recon" and not is_hold and not subj.startswith("fix(review-<id>): "):
        problems.append(f"{i}: READY bark-recon item without fix(review-<id>) subject")
print("format problems:", [p for p in problems] or "none")

# 2. intra-queue overlaps
print("\n## 2. Area overlaps between items (same repo)")
def reach(a, b, seen=None):
    seen = seen or set()
    for d in deps(byid[a]):
        if d == b: return True
        if d in byid and d not in seen:
            seen.add(d)
            if reach(d, b, seen): return True
    return False
uncovered = 0
for x in range(len(everything)):
    for y in range(x + 1, len(everything)):
        a, b = everything[x], everything[y]
        if a["repo"] != b["repo"]: continue
        if a["_src"] == "queue.tsv" and b["_src"] == "queue.tsv": continue
        ov = any_overlap(areas(a), areas(b))
        if not ov: continue
        if b["id"] in deps(a) or a["id"] in deps(b): how = "direct depends"
        elif reach(a["id"], b["id"]) or reach(b["id"], a["id"]): how = "transitive depends (runner warns, still serialised)"
        else: how = "UNCOVERED"; uncovered += 1
        print(f"- {a['id']} x {b['id']}: {ov[0][0]} / {ov[0][1]} -> {how}")
print(f"uncovered overlaps: {uncovered}")
if uncovered: problems.append(f"{uncovered} uncovered overlaps")

# 3. open PRs (runner rule)
print("\n## 3. Open PRs that would block each item (runner item_reason rule)")
recon_prs = {10: ("frontier/astra-2026-12-r2", "frontier/round3b-2026-12")}
for n in (11, 12, 13, 14): recon_prs[n] = ("frontier/round3b-2026-12", None)
bloom_prs = {54: ("main", "docs/effort-routing-2026-12-07"), 50: ("workstreams/ps04-integration-2026-10-26", "feat/ch03-dst")}
prfiles = {("bark-recon", n): lines(f"pr{n}-files.txt") for n in recon_prs}
prfiles.update({("BLOOM", n): lines(f"bloom-pr{n}-files.txt") for n in bloom_prs})
def blockers(it, extra_ignore=()):
    ign = set(settings.get("overlap_ignore_prs", [])) | set(extra_ignore)
    for pat, nums in settings.get("overlap_ignore_by_item", {}).items():
        if fnmatch.fnmatch(it["id"], pat): ign |= set(nums)
    prs = recon_prs if it["repo"] == "bark-recon" else bloom_prs
    out = []
    for n, (base, head) in prs.items():
        if n in ign: continue
        if base != TRUNK_NAME[it["repo"]] and head != TRUNK_NAME[it["repo"]]: continue
        hits = [f for f in prfiles[(it["repo"], n)] if any(file_in_area(f, a) for a in areas(it))]
        if hits: out.append(f"#{n} ({len(hits)} files, e.g. {hits[0]})")
    return out
for it in everything:
    now = blockers(it)
    after = blockers(it, extra_ignore=(10,))
    tag = "READY" if it["_src"] == "queue-ready.tsv" else ("HOLD" if it["_src"] == "queue-hold.tsv" else "current")
    print(f"- [{tag}] {it['id']}: now={now or 'none'} | if #10 ignored={after or 'none'}")
    if tag == "READY" and after: problems.append(f"{it['id']}: blocked by {after} even with #10 ignored")

# 4. forbidden files and protected paths
print("\n## 4. Do-not-touch files and protected paths")
forbidden = [".github/workflows/ci.yml", ".github/workflows/ci-optional.yml", "package.json", "docs/handoff/INDEX.md",
             "docs/package-index.md", "docs/frontier/owner/decisions.json", "docs/audit/commit-scope.json",
             "docs/audit/protected-changes.md"]
reg = json.loads(subprocess.run(["git", "-C", RECON, "show", TRUNK["bark-recon"] + ":docs/audit/protected-regions.json"],
                                capture_output=True, text=True, check=True).stdout)
whole = [w["path"] for w in reg["wholePaths"]]
regionfiles = sorted({r["file"] for r in reg["regions"]})
for it in new:
    if it["repo"] != "bark-recon": continue
    A = areas(it)
    fb = [f for f in forbidden if any(file_in_area(f, a) for a in A)]
    wp = sorted({w for w in whole for a in A if area_overlap(a, w)})
    rf = [f for f in regionfiles if any(file_in_area(f, a) for a in A)]
    tag = "READY" if it["_src"] == "queue-ready.tsv" else "HOLD"
    if fb or wp or rf:
        print(f"- [{tag}] {it['id']}: do-not-touch={fb or '-'} whole-path={wp or '-'} region-files={rf or '-'}")
    if tag == "READY" and (fb or wp): problems.append(f"{it['id']}: READY item touches {fb + wp}")

# 5. existence of exact-file areas
print("\n## 5. Exact-file areas missing at trunk (expected only for files the item creates)")
for repo in ("bark-recon", "BLOOM"):
    cwd = RECON if repo == "bark-recon" else "/home/bark/code/BLOOM"
    tree = set(subprocess.run(["git", "-C", cwd, "ls-tree", "-r", "--name-only", TRUNK[repo]],
                              capture_output=True, text=True, check=True).stdout.split("\n"))
    for it in new:
        if it["repo"] != repo: continue
        for a in areas(it):
            if a.endswith("/") or is_glob(a): continue
            if a not in tree: print(f"- {it['id']}: {a} (new file or created by a dependency)")

# 6. pinned generated-doc lines touched (informational)
print("\n## 6. Files in areas with pinned lines in generated docs (prompts carry the line rules)")
env = set(lines("attack-surface-env-files.txt")); todo = set(lines("frontier-todos-files.txt"))
for it in ready:
    if it["repo"] != "bark-recon": continue
    hits = [a for a in areas(it) if a in env or a in todo]
    if hits: print(f"- {it['id']}: " + ", ".join(f"{h} ({'env' if h in env else ''}{'+' if h in env and h in todo else ''}{'todo' if h in todo else ''})" for h in hits))

print("\n## Result")
print("problems:", problems or "none")
print(f"totals: ready={len(ready)} hold={len(hold)}")
