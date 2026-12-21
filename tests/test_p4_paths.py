"""Probe tests for queue-37-p4-path-list (rf7-002, rev-bq-08 L1-L3 and N1, bq7-008).
Run: python3 -I tests/test_p4_paths.py (no network, no gh, scratch BQ_HOME, never the live queue). Probes:
 (1) P4_RE: every new money path counts, and its plain neighbours stay out (only quote.ts of the API views);
 (2) bq7-008: LICENSE*, NOTICE* and *.md basenames never count, anywhere; a source file named like one still counts;
 (3) the queue-37 rows of tests/p4_trunk_packages.tsv are all money;
 (4) L1: an exit-0 empty `gh pr diff` list is unknown (money, nothing cached) unless GitHub reports changedFiles 0;
 (5) L2: a retargeted PR (new baseRefOid) reads its files again, at the poll interval and at once at the label step;
 (6) N1: new known-red lists read CI again and write the needs-attention note again; recheck clears the new reason."""
import os, sys, tempfile, importlib.util, json, time, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tempfile.tempdir = None   # a removed TMPDIR from another probe is skipped (see tests/test_ci_state.py)
home = tempfile.mkdtemp(prefix="bqp4paths-")
os.makedirs(os.path.join(home, "state"))
json.dump({}, open(os.path.join(home, "settings.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"))
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []
bq.log = lambda m: LOG.append(m)

# ---- (1) the new money paths (BLOOM main, read 2026-12-21) ----
NEW = ["packages/server/src/server.ts", "packages/server/src/routes/r2/conditional.ts", "packages/server/src/routes/launchpad/idempotency.ts",
       "packages/server/sql/0001_launchpad_idempotency.sql", "packages/server/", "packages/rpc/src/failover.ts", "packages/rpc/test/fetcher.test.ts",
       "packages/rpc/", "packages/frontier/src/gate.ts", "packages/frontier/test/gate.test.ts", "packages/frontier/",
       "packages/api/src/views/r1/quote.ts", "packages/api/src/views/r2/quote.ts", "review-tests/server-api/CLAUDE-server-api-001.review.test.mjs",
       "review-tests/server-api/"]
for a in NEW:
    check("1 money: " + a, bq.p4_money_areas(a))
    check("1 money as a PR file: " + a, bq.p4_money_paths([a]))
for a in ["packages/api/src/views/r1/listing.ts", "packages/api/src/views/r1/common.ts", "packages/api/src/views/quote.ts",
          "packages/api/src/views/r1/deep/quote.ts", "packages/api/src/routes.ts", "packages/servers/x.ts", "packages/rpcx/x.ts",
          "review-tests/server-apis/x.mjs", "packages/frontierx/src/a.ts", "docs/packages/server/notes.txt"]:
    check("1 not money: " + a, not bq.p4_money_areas(a))
check("1 a mixed area list with one new path is money", bq.p4_money_areas("scripts/x.mjs, packages/rpc/src/index.ts"))
check("1 upper-case path still matches (re.I as before)", bq.p4_money_areas("PACKAGES/SERVER/src/x.ts"))

# ---- (2) bq7-008: licence, notice and Markdown files never count ----
SKIP = ["packages/wallet/LICENSE", "packages/wallet/LICENSE.md", "packages/wallet/LICENSE.txt", "packages/wallet/LICENSE-MIT",
        "packages/wallet/LICENSE-APACHE-2.0.txt", "packages/server/NOTICE", "packages/rpc/NOTICE.txt", "packages/frontier/README.md",
        "programs/vault/LICENSE", "LICENSE", "NOTICE", "packages/execution/docs/flow.md", "review-tests/server-api/README.md",
        "packages/frontier-solana/LICENSE.raydium-docs-v1", "packages/venues/idl/LICENSE.raydium-docs-v1", "packages/bags/idl/LICENSE",
        "packages/wallet/LICENSE.Apache-2.0", "packages/rpc/NOTICE_thirdparty"]
for a in SKIP:
    check("2 skipped: " + a, not bq.p4_money_areas(a) and not bq.p4_money_paths([a]) and bq.p4_skip(a))
for a in ["packages/wallet/LICENSE.ts", "packages/wallet/src/LICENSE_check.ts", "packages/wallet/src/license.ts", "packages/wallet/LICENSES/x.ts",
          "packages/wallet/NOTICE.mjs", "packages/wallet/LICENSE/", "packages/wallet/src/md.ts", "packages/wallet/x.md.ts",
          "packages/wallet/NOTICE.JS", "packages/wallet/LICENSE.MJS", "packages/wallet/LICENSE-gen.sh", "packages/wallet/LICENSE.v1.json"]:
    check("2 code named like a licence still counts: " + a, bq.p4_money_areas(a) and not bq.p4_skip(a))
check("2 a licence plus a money file is money", bq.p4_money_paths(["packages/wallet/LICENSE", "packages/wallet/src/pay.ts"]))
check("2 only licence and docs files is not money", not bq.p4_money_paths(["packages/wallet/LICENSE", "packages/rpc/NOTICE", "docs/x.ts", "a/b.md"]))
check("2 empty and blank entries never count", not bq.p4_money_areas("") and not bq.p4_money_areas(" , ,") and not bq.p4_money_areas(None))

# ---- (3) the queue-37 rows of the snapshot ----
rows, on = [], False
for ln in open(os.path.join(ROOT, "tests", "p4_trunk_packages.tsv"), encoding="utf-8"):
    if ln.startswith("# queue-37"): on = True; continue
    if on and ln.strip() and not ln.startswith("#"): rows.append(ln.rstrip("\n").split("\t", 1))
check("3 the snapshot lists the five queue-37 paths", sorted(r[0] for r in rows) == sorted(
    ["packages/server", "packages/rpc", "packages/frontier", "packages/api/src/views/r1/quote.ts", "review-tests/server-api"]))
check("3 each queue-37 row has a reason", all(len(r) == 2 and len(r[1].split()) >= 4 for r in rows))
for p, why in rows:
    check("3 snapshot row is money: " + p, bq.p4_money_areas(p if p.endswith(".ts") else p + "/src/index.ts"))

# ---- fakes for (4)-(6): GitHub as a dict, every gh command recorded, nothing reaches the network ----
class RR:
    def __init__(self, rc=0, out="", err=""): self.returncode, self.stdout, self.stderr = rc, out, err
URL, H = "https://github.com/o/r/pull/37", "a" * 40
B1, B2 = "1" * 40, "2" * 40
GH = {"head": H, "base": B1, "changed": 1, "diff": RR(0, "scripts/x.mjs\n"), "info_ok": True, "checks": []}
CALLS = []
def fake_pr_info(url):
    CALLS.append("view")
    if not GH["info_ok"]: return None
    b = GH["base"].pop(0) if isinstance(GH["base"], list) and len(GH["base"]) > 1 else GH["base"]
    if isinstance(b, list): b = b[0]
    i = {"state": "OPEN", "isDraft": True, "labels": [], "headRefOid": GH["head"], "baseRefOid": b}
    if GH["changed"] is not None: i["changedFiles"] = GH["changed"]
    return i
def fake_sh(cmd, cwd=None, env=None, timeout=300, input=None):
    if cmd[:1] != ["gh"]: raise AssertionError(f"unexpected command {cmd}")
    CALLS.append(" ".join(cmd[1:3]))
    if cmd[:3] == ["gh", "pr", "diff"]: return GH["diff"]
    if cmd[:3] == ["gh", "pr", "checks"]: return RR(0, json.dumps(GH["checks"]))
    if cmd[:3] in (["gh", "pr", "edit"], ["gh", "pr", "ready"], ["gh", "pr", "comment"]): return RR(0)
    return RR(1, "", "not faked")
CUF = bq.ci_unexpected_failures   # the real one, for (6); the label probes stub it
bq.pr_info, bq.sh = fake_pr_info, fake_sh
bq.time.sleep = lambda s: None
bq.PR_HEAD_WAIT = 0
bq.DRY = False
ID = "p4p-a"
def item(id, areas): return {"id": id, "repo": "r", "areas": areas, "kind": "code", "prompt_file": "p.md", "model": "opus", "depends": "-", "base": "@trunk"}
bq.parse_tsv = lambda f: [item(ID, "scripts/")]
bq.sset(ID, "pr", URL); bq.sset(ID, "pushed-sha", H)
def fresh(**k):
    bq._pr_files_cache.clear(); CALLS.clear(); LOG.clear()
    GH.update(head=H, base=B1, changed=1, diff=RR(0, "scripts/x.mjs\n"), info_ok=True); GH.update(**k)
def diffs(): return CALLS.count("pr diff")
def age_cache():
    for k, v in list(bq._pr_files_cache.items()): bq._pr_files_cache[k] = (v[0] - bq.SETTINGS["gh_poll_seconds"] - 1,) + tuple(v[1:])

# ---- (4) L1: exit-0 empty list ----
fresh(diff=RR(0, ""), changed=3)
check("4 empty list, GitHub says 3 files: unknown", bq.pr_changed_files(ID, H) is None)
check("4 empty list, 3 files: nothing cached", not bq._pr_files_cache)
check("4 empty list, 3 files: money_item fails closed", bq.money_item(ID, "docs/x.md", head=H))
check("4 empty list, 3 files: the log names the count", any("GitHub reports 3 changed files" in m for m in LOG))
n0 = diffs(); bq.pr_changed_files(ID, H)
check("4 unknown is asked again on the next call", diffs() == n0 + 1)
fresh(diff=RR(0, "\n  \n"), changed=0)
check("4 empty list, GitHub says 0 files: a definite []", bq.pr_changed_files(ID, H) == [] and bq._pr_files_cache.get((URL, H), (0, None))[1] == [])
check("4 an empty PR is not money", not bq.money_item(ID, "docs/x.md", head=H))
for why, kw in [("count not a number", dict(changed="0")), ("count a boolean", dict(changed=False)), ("count negative", dict(changed=-1))]:
    fresh(diff=RR(0, ""), **kw)
    check(f"4 empty list, {why}: unknown, nothing cached", bq.pr_changed_files(ID, H) is None and not bq._pr_files_cache)
fresh(diff=RR(0, ""), changed=None)   # no changedFiles field in a readable answer: the reading before queue-37 (test_bqueue.py pins it)
check("4 empty list, a readable answer with no count field: [] as before", bq.pr_changed_files(ID, H) == [])
fresh(diff=RR(0, ""))
bq.sset(ID, "pushed-sha", "")   # no head: the no-head path reads pr_info itself for the count
GH["info_ok"] = False
check("4 no head, empty list, pr_info unreadable: unknown", bq.pr_changed_files(ID) is None and not bq._pr_files_cache)
check("4 an empty answer object counts as unreadable", sys.modules["bqlib.github"]._pr_files_uncached(URL, {}) is None)
GH.update(info_ok=True, changed=0)
check("4 no head, empty list, GitHub says 0: []", bq.pr_changed_files(ID) == [])
bq.sset(ID, "pushed-sha", H)
fresh(diff=RR(0, "packages/rpc/src/index.ts\n"), changed=1)
check("4 a non-empty list never asks for the count again", bq.pr_changed_files(ID, H) == ["packages/rpc/src/index.ts"] and CALLS.count("view") == 2)

# ---- (5) L2: the PR base is part of each cached answer ----
fresh()
check("5 first read caches the base", bq.pr_changed_files(ID, H) == ["scripts/x.mjs"] and bq._pr_files_cache[(URL, H)][2] == B1)
GH.update(base=B2, diff=RR(0, "scripts/x.mjs\npackages/server/src/server.ts\n")); n0 = diffs(); CALLS.clear()
check("5 inside the poll interval the cache answers and makes no gh call", bq.pr_changed_files(ID, H) == ["scripts/x.mjs"] and CALLS == [])
age_cache(); n0 = diffs()
check("5 after the interval a retargeted PR is read again", bq.pr_changed_files(ID, H) == ["scripts/x.mjs", "packages/server/src/server.ts"]
      and diffs() == n0 + 1 and bq._pr_files_cache[(URL, H)][2] == B2)
check("5 the retarget is logged", any("files read again" in m for m in LOG))
age_cache(); CALLS.clear()
check("5 after the interval the same base keeps the list with one pr_info read", bq.money_item(ID, "docs/x.md", head=H)
      and CALLS == ["view"] and time.time() - bq._pr_files_cache[(URL, H)][0] < 5)
age_cache(); GH["info_ok"] = False; CALLS.clear()
check("5 after the interval an unreadable base gives unknown (money)", bq.pr_changed_files(ID, H) is None and bq.money_item(ID, "docs/x.md", head=H)
      and "pr diff" not in CALLS and (URL, H) not in bq._pr_files_cache)
fresh(base=[B1, B2] * 3 + [B1])   # the base moves during every read
check("5 base moved during the read: unknown, nothing cached", bq.pr_changed_files(ID, H) is None and not bq._pr_files_cache)
fresh(base=[B1, B2, B2, B2])   # the base moved once, then held: the retry reads again against the new base
check("5 base moved once: the retry caches the list under the new base", bq.pr_changed_files(ID, H) == ["scripts/x.mjs"]
      and bq._pr_files_cache[(URL, H)][2] == B2)
fresh(); bq._pr_files_cache[(URL, H)] = (time.time() - 10 ** 6, ["scripts/x.mjs"])   # an entry written with no base (two fields)
check("5 an old entry with no base field is never taken as checked", bq.pr_changed_files(ID, H) == ["scripts/x.mjs"] and diffs() == 1)
# pr_files_note_base, and the label step that calls it
fresh(); bq.pr_changed_files(ID, H)
bq._pr_files_cache[("https://github.com/o/r/pull/99", H)] = (time.time(), ["x"], B1)
bq.pr_files_note_base(URL, B2)
check("5 note_base drops this PR's list read against another base", (URL, H) not in bq._pr_files_cache)
check("5 note_base leaves other PRs alone", ("https://github.com/o/r/pull/99", H) in bq._pr_files_cache)
fresh(); bq.pr_changed_files(ID, H); age_cache(); bq.pr_files_note_base(URL, B1); CALLS.clear()
check("5 note_base with the same base marks the list checked (no gh call)", bq.pr_changed_files(ID, H) == ["scripts/x.mjs"] and CALLS == [])
fresh(); bq.pr_changed_files(ID, H); bq.pr_files_note_base(URL, ""); bq.pr_files_note_base("", B2)
check("5 note_base with no base or no PR changes nothing", (URL, H) in bq._pr_files_cache)
# end to end: the M10 label step on a PR that is retargeted inside the poll interval
bq.status = lambda i: "done"
bq.ci_unexpected_failures = lambda id, url, head, labels=None: []
bq.m10_seat_on = lambda: True
bq.sset(ID, "reviewed-sha", H)
fresh(); bq.sdel(ID, "note")
check("5 label: a non-money PR goes green", bq.sync_merge_label(ID) == "ready-to-merge")
GH.update(base=B2, diff=RR(0, "scripts/x.mjs\npackages/frontier/src/gate.ts\n"))   # retargeted onto a branch where the diff has a money file
check("5 label: retargeted, the money file holds the label at once for the Fable seat review", bq.sync_merge_label(ID) == "in-progress"
      and (bq.sget(ID, "note") or "").startswith("P4/M10:"))

# ---- (6) N1: the known-red lists are part of every ci-<head> answer ----
bq.SETTINGS["known_trunk_red_gates"] = ["protected-regions"]; bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["a"]}
bq.ci_unexpected_failures = lambda id, url, head, labels=None: ["ci: gate-x"]
fresh(); bq.sdel(ID, "attention-reason")
check("6 red CI: needs-attention", bq.sync_merge_label(ID) == "needs-attention")
r1 = bq.sget(ID, "attention-reason") or ""
check("6 the reason carries the known-red tag", r1 == f"ci-{H}-{bq.known_red_tag()}")
bq.sset(ID, "note", "older note")
bq.sync_merge_label(ID)
check("6 same lists: the note is not written again", bq.sget(ID, "note") == "older note")
bq.SETTINGS["known_trunk_red_lines"] = {"protected-regions": ["a", "b"]}
bq.sync_merge_label(ID)
check("6 new known-red lines: the reason changes and the note is written again", bq.sget(ID, "attention-reason") != r1
      and (bq.sget(ID, "note") or "").startswith("review clean but CI fails"))
bq.sset(ID, "attention-reason", f"ci-{H}"); bq.sset(ID, "note", "older note"); bq.sset(ID, "attention-commented", "x")
bq.sync_merge_label(ID)
check("6 a reason from before queue-37 takes the tag quietly", bq.sget(ID, "attention-reason") == f"ci-{H}-{bq.known_red_tag()}"
      and bq.sget(ID, "note") == "older note" and bq.sget(ID, "attention-commented") == "x")
check("6 bqueue recheck clears the tagged reason", "attention-reason" in (bq.ci_recheck(ID) or []) and bq.sget(ID, "attention-reason") is None)
bq.sset(ID, "attention-reason", f"ci-{H}-w0badf00d-k12345678"); bq.ci_recheck(ID)
check("6 recheck clears a reason with waivers and the known-red tag", bq.sget(ID, "attention-reason") is None)
bq.sset(ID, "attention-reason", f"reviewed-{H}"); bq.ci_recheck(ID)
check("6 recheck keeps a review-binding reason", bq.sget(ID, "attention-reason") == f"reviewed-{H}")
# the cached CI answer itself (queue-17 bq5-012, which this item relies on for the ci-<head> cache)
GH["checks"] = [{"name": "ci", "bucket": "pass", "link": "https://github.com/o/r/actions/runs/1/job/2", "state": "SUCCESS", "workflow": "ci"}]
for f in os.listdir(bq.sdir(ID)):
    if f.startswith("ci-"): os.remove(os.path.join(bq.sdir(ID), f))
CALLS.clear()
check("6 green CI is read and cached", CUF(ID, URL, H) == [] and CALLS.count("pr checks") == 1)
CUF(ID, URL, H)
check("6 same lists: the cached answer stands", CALLS.count("pr checks") == 1)
bq.SETTINGS["known_trunk_red_gates"] = []
CUF(ID, URL, H)
check("6 new known-red gates: CI is read again", CALLS.count("pr checks") == 2)

bq.DRY = True
if fails:
    print("FAIL:\n  " + "\n  ".join(fails)); sys.exit(1)
print("all probes pass")
