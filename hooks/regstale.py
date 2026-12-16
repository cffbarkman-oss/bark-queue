"""queue-51 (Charlie t253u, 16 Dec 2026): register staleness on BLOOM main is not a red main.

After BLOOM #283 (docs-registers-conflict-free: per-package register fragments) a pull request commits only its packages'
fragments (docs/registers.d/<pkg>.json). On main the index and counts gates still require the five aggregate registers to equal
the rendering of the fragments, so every merge that adds tests leaves main's CI failing exactly those two gates until a
ci(docs-registers-refresh) pull request lands. hooks/main-watch.sh asks this module (and then hooks/registers-stale.sh, which
re-renders the aggregates at that commit and re-runs both gates in main mode) whether a red CI run on main is exactly that.

Fails closed: any other failed job, any other failed gate, no readable "failed: ..." line from check-all, or a gh error is "not".
"""
import json, re, subprocess, sys

STALE_GATES = frozenset({"index", "counts"})
ALLOWED_FAILED_JOB_RE = re.compile(r"^(gates \((22|24)\)|CI result)$")
FAILED_LINE_RE = re.compile(r"(?:^|\s)failed: (.+?)\s*$")
OK_CONCLUSIONS = ("success", "skipped", "neutral")


SKIP_OK_JOBS = frozenset({"light"})   # the light tier job skips at job level on every push to main (ci-07)


def failed_jobs_reason(jobs):
    """'' when every job passed except failed gates (22)/(24) (and CI result, which fails with them), and only the light job
    skipped (a skipped job that needs gates would hide work that never ran); else why not."""
    if not isinstance(jobs, list) or not jobs: return "no jobs readable"
    failed = [j.get("name", "?") for j in jobs if j.get("conclusion") == "failure"]
    if not failed: return "no failed job"
    other = [n for n in failed if not ALLOWED_FAILED_JOB_RE.match(n)]
    if other: return "other failed jobs: " + ", ".join(sorted(other))
    bad = [j.get("name", "?") for j in jobs if j.get("conclusion") not in ("success", "failure")
           and not (j.get("conclusion") == "skipped" and j.get("name") in SKIP_OK_JOBS)]
    if bad: return "jobs neither passed nor failed: " + ", ".join(sorted(bad))
    if not any(n.startswith("gates (") for n in failed): return "no failed gates job"
    return ""


def failed_gates(log_text, job=None):
    """Every gate named on check-all's final 'failed: a, b' stderr lines in a --log-failed text (timestamps tolerated). With job,
    only lines of that job (gh prefixes each --log-failed line with '<job name>\t<step>\t')."""
    out = set()
    for raw in (log_text or "").splitlines():
        if job is not None and not raw.startswith(job + "\t"): continue
        m = FAILED_LINE_RE.search(raw.rstrip())
        if not m: continue
        out.update(g.strip() for g in m.group(1).split(",") if g.strip())
    return out


def verdict(jobs, log_text):
    """('stale-only', note) when only the gates jobs failed and only on the index and counts gates; else ('not', why)."""
    why = failed_jobs_reason(jobs)
    if why: return "not", why
    allg = set()
    for name in sorted(j.get("name", "") for j in jobs if j.get("conclusion") == "failure" and j.get("name", "").startswith("gates (")):
        gates = failed_gates(log_text, job=name)   # each failed gates job must itself name only index / counts
        if not gates: return "not", name + ": no check-all 'failed:' line (it failed before or outside check-all)"
        extra = sorted(gates - STALE_GATES)
        if extra: return "not", name + ": other failed gates: " + ", ".join(extra)
        allg |= gates
    return "stale-only", "failed gates: " + ", ".join(sorted(allg))


def main(argv):
    if len(argv) != 3: print("not usage: regstale <repo> <run-id>"); return 2
    repo, rid = argv[1], argv[2]
    if not rid.isdigit(): print("not bad run id"); return 2
    try:
        j = subprocess.run(["gh", "run", "view", rid, "-R", repo, "--json", "jobs"], capture_output=True, text=True, timeout=120)
        lg = subprocess.run(["gh", "run", "view", rid, "-R", repo, "--log-failed"], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        print("unknown gh error: " + type(e).__name__); return 1
    if j.returncode or lg.returncode: print("unknown gh failed"); return 1
    try: jobs = json.loads(j.stdout).get("jobs")
    except Exception: print("unknown unreadable jobs"); return 1
    v, note = verdict(jobs, lg.stdout)
    print(v + " " + note)
    return 0 if v == "stale-only" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
