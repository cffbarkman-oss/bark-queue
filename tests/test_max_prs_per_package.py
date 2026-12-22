#!/usr/bin/env python3
"""Probes for P1 max_open_prs_per_package enforcement in bqlib/overlap.py."""
import os, sys, tempfile
HOME = tempfile.mkdtemp(prefix="bq-max-pkg-")
os.environ["BQ_HOME"] = HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bqueue as bq
bq.REPOS["BLOOM"] = {"path": HOME, "trunk": "main", "slug": "cffbarkman-oss/BLOOM"}

fails = []
def check(name, cond, detail=""):
    if not cond: fails.append(f"{name}: {detail}")

check("package_of_path extracts packages/<pkg>", bq.package_of_path("packages/solana/src/foo.ts") == "packages/solana")
check("package_of_path ignores non-package paths", bq.package_of_path("docs/registers.d/solana.json") is None)
check("package_of_path ignores root packages/", bq.package_of_path("packages/") is None)

IT = {"id": "w10-sol-b", "repo": "BLOOM", "base": "main", "areas": "packages/solana/src/b.ts", "kind": "code", "depends": "-", "adopt": "-"}
PR_SAME_PKG = {"number": 700, "url": "https://github.com/cffbarkman-oss/BLOOM/pull/700", "base": "main", "head": "queue/w10-sol-a", "files": ["packages/solana/src/a.ts"]}
PR_OTHER_PKG = {"number": 701, "url": "https://github.com/cffbarkman-oss/BLOOM/pull/701", "base": "main", "head": "queue/w10-exec-a", "files": ["packages/execution/src/a.ts"]}
RUN_SAME_PKG = {"w10-sol-run": {"id": "w10-sol-run", "repo": "BLOOM", "base": "main", "areas": "packages/solana/src/c.ts", "kind": "code"}}

saved = bq.SETTINGS.get("max_open_prs_per_package")
try:
    bq.SETTINGS["max_open_prs_per_package"] = 0
    check("disabled (0) allows disjoint files in same package", list(bq.overlap_blocks(IT, {}, [PR_SAME_PKG], claims=[])) == [])

    bq.SETTINGS["max_open_prs_per_package"] = 1
    blocks_same = list(bq.overlap_blocks(IT, {}, [PR_SAME_PKG], claims=[]))
    check("enabled (1) blocks second open PR in same package", len(blocks_same) == 1 and "packages/solana" in blocks_same[0][1], str(blocks_same))

    blocks_other = list(bq.overlap_blocks(IT, {}, [PR_OTHER_PKG], claims=[]))
    check("enabled (1) allows open PR in different package", blocks_other == [], str(blocks_other))

    blocks_run = list(bq.overlap_blocks(IT, RUN_SAME_PKG, [], claims=[]))
    check("enabled (1) blocks second running item in same package", len(blocks_run) == 1 and "packages/solana" in blocks_run[0][1], str(blocks_run))
finally:
    if saved is None: bq.SETTINGS.pop("max_open_prs_per_package", None)
    else: bq.SETTINGS["max_open_prs_per_package"] = saved

if fails:
    print("FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("all probes passed")
