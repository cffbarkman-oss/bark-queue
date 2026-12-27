"""PR-BQ-B: the opt-in build cache (bqlib/build_cache.py): golden node_modules, a read-only npm cache, dist/ seeds.
Run: python3 -I tests/test_build_cache.py

Offline: a scratch store whose owner is the test user (BC_UID), a fake npm, and local git repos stand in for root, the registry and BLOOM;
sudo is replaced and the sandbox step runs in the worktree. Probes:
 (1) off (no setting, false, or an odd value): no plan, no git call, the same commands and unit arguments as before;
 (2) cache-refresh: builds from the runner's checkout, keyed by the lockfile's sha256 and node major, modes closed to group and others,
     nothing half-built left, a second run changes nothing, a changed workspace manifest is added after npm accepted it;
 (3) it refuses (runs stay cold): install scripts, a non-registry package, lifecycle scripts, a workspace's own node_modules, .npmrc;
 (4) golden use: mounted for bqv, copied for bqs; full npm ci when a package.json or the lockfile differs, the entry is missing, for another
     node, not root's alone or linked, a node_modules exists, the worktree is dirty, or the install command is another;
 (5) seeds: the trunk commit or an ancestor with only added and modified files; a deleted source, a changed tsconfig, another build command,
     a damaged tar and bqs on another commit stay cold; the tar takes only plain dist/ files and gets one old mtime;
 (6) vc_compute, tb_compute and prepare_wt: a failure on the cache, a changed tree or a write to the read-only mount runs once more, cold;
     a plain red check does not;
 (7) prune keeps the newest, the current and the ones in use; bark-agent's folders are never a store."""
import os, sys, tempfile, importlib.util, json, shutil, stat, subprocess, io, tarfile, hashlib, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = os.path.realpath(tempfile.mkdtemp(prefix="bqcache-")); home = os.path.join(T, "home")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates")); shutil.copy(os.path.join(ROOT, "models.json"), home)
STORE, AGROOT, RUN = os.path.join(T, "store"), os.path.join(T, "agent"), os.path.join(T, "runner", "vr")
INSTALL = "npm ci --no-audit --no-fund"
json.dump({"verified_cache": {"root": os.path.join(home, "verified"), "repos": {"vr": {"install": INSTALL, "build": "npm run build", "check": "npm run check", "summary": "dist/gate-summary.json"}}},
           "trunk_baseline": {"root": os.path.join(home, "baseline"), "repos": ["vr"]}}, open(os.path.join(home, "settings.json"), "w"))
json.dump({"vr": {"path": RUN, "slug": "o/vr", "trunk": "main", "check": "npm run check", "setup": "setup.sh"}}, open(os.path.join(home, "repos.json"), "w"))
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")
for k in ("BQ_DRY_LEAK", "BQ_POLL", "BQ_FIXTURE_PRS"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq); bq.reload_settings()
BC, AG = sys.modules["bqlib.build_cache"], sys.modules["bqlib.agents"]
fails = []
def check(name, cond):
    if not cond: fails.append(name)
LOG = []; bq.log = lambda m: LOG.append(m); bq.DRY = False; bq._IS_RUNNER[0] = True
def g(d, *a): return subprocess.run(["git", "-C", d] + list(a), capture_output=True, text=True, check=True).stdout.strip()
def write(root, files):
    for p, v in files.items():
        p = os.path.join(root, p); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f: f.write(v if isinstance(v, str) else json.dumps(v, indent=1) + "\n")

# ---- root, bark-agent, the sandbox and npm, without any of them ----
SUDO = []
def fake_sudo(*a):
    SUDO.append(a); a = list(a)
    if a[0] in ("chown", "sync"): return
    for o in ("-o", "-g"):
        if a[0] == "install" and o in a: i = a.index(o); del a[i:i + 2]
    r = subprocess.run(a, capture_output=True, text=True)
    if r.returncode: raise BC.BcRefused(f"{a[0]} failed: {r.stderr}")
bq.bc_sudo = fake_sudo; BC.BC_UID = os.getuid(); BC.BC_TOP = T; os.chmod(T, 0o755)
bq.AGENT_ROOT = AGROOT
for d in ("tmp", "wt", "repos"): os.makedirs(os.path.join(AGROOT, d))
GITS = []
def fake_agent_git(args, env=None): GITS.append(list(args)); return ["env"] + [f"{k}={v}" for k, v in (env or {}).items()] + ["git"] + list(args)
bq.agent_git_cmd = fake_agent_git
bq.as_agent = lambda args, timeout=30: subprocess.run([str(a) for a in args], capture_output=True)
UNITS = []
def fake_sandbox(id, wt, cmd, prefix="bqa", etherscan=False, **kw):
    UNITS.append((f"{prefix}-{id}", wt, list(cmd), kw))
    real = os.path.join(AGROOT, "tmp", id, "wt") if wt == "/tmp/wt" else wt
    nm = next((b.split(":")[0] for b in kw.get("ro_binds", ()) if b.endswith(":/tmp/wt/node_modules")), "")   # the mount: a link for the time of the step
    on, off = (f"rmdir node_modules && ln -s {nm} node_modules && ", "rm node_modules; mkdir node_modules;") if nm else ("", "")
    return ["env", f"PATH={BIN}:{os.environ['PATH']}", f"HOME={T}/unit-home"] + list(cmd[:-1]) + [f"cd {real} && {on}( {cmd[-1]}\n); rc=$?; {off} exit $rc"]
bq.sandbox_cmd = fake_sandbox
BIN = os.path.join(T, "bin"); os.makedirs(BIN); os.makedirs(os.path.join(T, "unit-home"))
def script(name, text): p = os.path.join(BIN, name); open(p, "w").write("#!/bin/bash\n" + text); os.chmod(p, 0o755)
script("node", "echo v22.4.1\n")
# npm ci: one folder per registry package, a link per workspace; npm run build: src/*.ts -> dist/, like tsc
script("npm", f"""echo "$* HOME=$HOME EXTRA=$SECRET_THING" >> {T}/npm.log
[ -e {T}/npm-fails ] && {{ echo boom >&2; exit 1; }}
[ "$1" = run ] && [ -e {T}/build-fails ] && {{ echo "x.ts(1,1): error TS2304: no name"; echo "npm notice" >&2; exit 2; }}
if [ "$1" = ci ]; then
  rm -rf node_modules; mkdir -p node_modules/lib node_modules/@w; echo lib > node_modules/lib/i.js; echo '{{}}' > node_modules/.package-lock.json
  for w in packages/*/; do w=${{w%/}}; ln -s ../../$w node_modules/@w/$(basename $w); done
  if [ -n "$npm_config_cache" ]; then mkdir -p "$npm_config_cache/_cacache/x" "$npm_config_cache/_logs"; echo tgz > "$npm_config_cache/_cacache/x/1"; fi
else
  [ -e node_modules/lib/i.js ] || exit 1
  for f in packages/*/src/*.ts; do d=$(dirname $(dirname $f))/dist; mkdir -p $d; cp $f $d/$(basename $f .ts).js; echo b > $d/.tsbuildinfo; done
fi
""")
AG.vc_node_major = lambda cfg=None: 22
def npm_calls(): return len(open(os.path.join(T, "npm.log")).read().splitlines()) if os.path.exists(os.path.join(T, "npm.log")) else 0

# ---- the origin, the runner's checkout and the agent clone ----
ORG = os.path.join(T, "origin")
LOCK = {"lockfileVersion": 3, "packages": {"": {"workspaces": ["packages/*"]}, "node_modules/lib": {"version": "1.0.0", "resolved": "https://registry.npmjs.org/lib/-/lib-1.0.0.tgz", "integrity": "sha512-x"},
                                           "node_modules/@w/a": {"resolved": "packages/a", "link": True}, "packages/a": {"version": "1.0.0"}}}
write(ORG, {"package.json": {"name": "r", "workspaces": ["packages/*"], "scripts": {"build": "tsc -b"}}, "package-lock.json": LOCK, "packages/a/package.json": {"name": "@w/a", "bin": "./dist/x.js"},
            "packages/a/src/x.ts": "one\n", "packages/a/tsconfig.json": {}, ".gitignore": "node_modules/\ndist/\n*.tsbuildinfo\n"})
subprocess.run(["git", "init", "-q", "-b", "main", ORG], check=True); g(ORG, "add", "-A"); g(ORG, "commit", "-q", "-m", "one")
def main_commit(files, msg="m", rm=()):
    write(ORG, files); [g(ORG, "rm", "-q", p) for p in rm]; g(ORG, "add", "-A"); g(ORG, "commit", "-q", "-m", msg); return g(ORG, "rev-parse", "HEAD")
M1 = g(ORG, "rev-parse", "HEAD"); CLONE = os.path.join(AGROOT, "repos", "vr")
for d in (RUN, CLONE): subprocess.run(["git", "clone", "-q", ORG, d], check=True, capture_output=True)
def setting(**kw): bq.SETTINGS["build_cache"] = dict({"enabled": True, "root": STORE, "repos": ["vr"]}, **kw)
def worktree(name, files=None, rm=(), at="origin/main"):
    """A fresh worktree of the agent clone with one commit on top of `at`."""
    wt = os.path.join(AGROOT, "wt", name); g(CLONE, "fetch", "-q", "origin"); g(CLONE, "worktree", "add", "-q", "--detach", wt, at)
    if files or rm: write(wt, files or {}); [g(wt, "rm", "-q", p) for p in rm]; g(wt, "add", "-Af"); g(wt, "commit", "-q", "-m", "c")
    return wt
def plan(wt, **kw):
    a = dict(node=22, install=INSTALL, build="npm run build"); a.update(kw); p = BC.bc_plan("vr", wt, a.pop("node"), a.pop("install"), a.pop("build"), **a); p.close(); return p
def refresh(build="npm run build"): return BC.bc_refresh("vr", 22, f"{BIN}:{os.environ['PATH']}", build, ("dist/gate-summary.json",))

# (1) off
for v in ({}, {"enabled": False}, {"enabled": "true"}, {"enabled": 1}, "x", None):
    if v is None: bq.SETTINGS.pop("build_cache", None)
    else: bq.SETTINGS["build_cache"] = v
    GITS.clear(); LOG.clear(); p = BC.bc_plan("vr", CLONE, 22, INSTALL, "npm run build")
    check(f"off ({v!r}): empty plan, same commands, no unit argument, no git, no log", not p.enabled and not p.warm and p.kw() == {} and p.install("I") == "I" and p.build("B") == "B" and p.setup("I") == "I" and not GITS and not LOG)
check("settings.json ships with the cache off", json.load(open(os.path.join(ROOT, "settings.json")))["build_cache"]["enabled"] is False)

# (2) cache-refresh, while off
bq.SETTINGS["build_cache"] = {"root": STORE, "repos": ["vr"]}; os.environ["SECRET_THING"] = "leak"
ok, lines = refresh(); LSHA = hashlib.sha256(open(os.path.join(ORG, "package-lock.json"), "rb").read()).hexdigest()
G1 = os.path.join(STORE, "node_modules", f"{LSHA}-node22"); S1 = os.path.join(STORE, "seeds", "vr", M1, "node22")
check(f"refresh works while the cache is off and says so {lines}", ok and any("not true" in x for x in lines))
check("golden: keyed by sha256(package-lock.json) and node major", os.path.isfile(f"{G1}/node_modules/lib/i.js") and os.path.isfile(f"{G1}/npm-cache/_cacache/x/1") and not os.path.exists(f"{G1}/npm-cache/_logs"))
m = json.load(open(f"{G1}/manifest.json")); check("golden: manifest names lockfile, node, trunk", m["lock_sha256"] == LSHA and m["node"] == 22 and m["trunk"] == M1 and len(m["manifests"]) == 1)
check("golden: workspace links are kept relative", os.readlink(f"{G1}/node_modules/@w/a") == "../../packages/a")
modes = [os.path.join(c, n) for c, ds, fs in os.walk(STORE) for n in ds + fs if not os.path.islink(os.path.join(c, n))]
check("store: nothing is writable by group or others, everything is readable", modes and all(not os.stat(p).st_mode & 0o7022 and os.stat(p).st_mode & 0o044 == 0o044 for p in modes))
check("store: chown root:root before the rename into place", [a[0] for a in SUDO if a[0] in ("chown", "mv")] == ["chown", "mv"] * 2 and all(a[1:3] == ("-hR", "root:root") for a in SUDO if a[0] == "chown"))
check("store: no staging folder is left", not [n for c, ds, _ in os.walk(STORE) for n in ds if n.startswith(".stage")])
nl = open(os.path.join(T, "npm.log")).read().splitlines()
check("golden: npm ran without scripts, in a clean environment", nl[0].startswith("ci --no-audit --no-fund --ignore-scripts HOME=" + STORE) and nl[0].endswith("EXTRA="))
check("seed: built in unit bqv-seed-<repo>, never by the runner", {u[0] for u in UNITS} == {"bqv-seed-vr"} and os.path.isfile(f"{S1}/seed.tar") and not any("ro_binds" in u[3] for u in UNITS))
with tarfile.open(f"{S1}/seed.tar") as t: mem = t.getmembers()
check("seed: only build output, plain files, owner 0, one old mtime", sorted(x.name for x in mem) == ["packages/a/dist/.tsbuildinfo", "packages/a/dist/x.js"] and all(x.isreg() and x.uid == 0 and x.mtime == 946684800 and x.mode == 0o644 for x in mem))
check("seed: its worktree is gone", not os.path.exists(os.path.join(AGROOT, "tmp", "seed-vr", "wt")))
n = npm_calls(); before = os.stat(f"{G1}/node_modules").st_ino; ok, lines = refresh()
check("a second refresh builds nothing", ok and npm_calls() == n and os.stat(f"{G1}/node_modules").st_ino == before and sum("current" in x for x in lines) == 2)
setting()

# (4) golden use
def cold(name, wt, word, **kw):
    p = plan(wt, **kw)
    check(f"cold: {name} ({p.why})", p.enabled and p.golden is None and any(word in w for w in p.why) and p.install(INSTALL).endswith(INSTALL) and not os.path.lexists(os.path.join(wt, "node_modules")))
    return p
w1 = worktree("hit", {"packages/a/src/y.ts": "new\n", "packages/a/src/x.ts": "two\n"}); p1 = plan(w1)
check("hit: golden is mounted read-only at the unit's checkout, seed bound at its own path", p1.golden == G1 and p1.seed == S1 and p1.kw() == {"ro_binds": [f"{G1}/node_modules:/tmp/wt/node_modules", f"{S1}/seed.tar"]})
check("hit: no npm ci, the seed before the same build", p1.install(INSTALL) == "test -f node_modules/.package-lock.json" and p1.build("npm run build") == f"tar -xf {S1}/seed.tar --no-same-owner --no-same-permissions && npm run build")
check("hit: the mount point is an empty folder that git ignores", os.listdir(os.path.join(w1, "node_modules")) == [] and g(w1, "status", "--porcelain") == "")
p = plan(w1); check("cold: node_modules is there already (a real folder)", p.golden is None and any("exists in the worktree" in x for x in p.why))
wl = worktree("linked"); os.symlink("/etc", os.path.join(wl, "node_modules")); p = plan(wl)
check("cold: node_modules is a link", p.golden is None and not p.kw().get("ro_binds", [""])[0].endswith("/tmp/wt/node_modules"))
wa = worktree("wsman", {"packages/a/package.json": {"name": "@w/a", "version": "2"}}); p = cold("(a) a workspace package.json differs", wa, "not the trunk's")
check("cold with the same lockfile: the read-only npm cache is offered, copied before use", p.npm == G1 and p.kw()["ro_binds"][0] == f"{G1}/npm-cache" and f"cp -a -- {G1}/npm-cache/_cacache" in p.install(INSTALL))
cold("(a) the root package.json differs", worktree("rootman", {"package.json": {"name": "r"}}), "not the trunk's")
cold("(a) a new workspace, lockfile unchanged", worktree("newws", {"packages/b/package.json": {"name": "@w/b"}}), "not the trunk's")
L2 = json.loads(json.dumps(LOCK)); L2["packages"]["node_modules/lib"]["version"] = "1.0.1"
cold("(a)/(b) the lockfile differs, so no entry", worktree("lock", {"package-lock.json": L2}), "missing")
cold("(b) no entry for this node major", worktree("node"), "missing", node=24)
cold("(c) a tracked packages/a/node_modules", worktree("wsnm", {"packages/a/node_modules/z/i.js": "z\n"}), "tracks packages/a/node_modules")
cold("a tracked .npmrc", worktree("npmrc", {".npmrc": "ignore-scripts=false\n"}), ".npmrc")
cold("another install command", worktree("cmd"), "install command", install="npm ci")
cold("node unknown", worktree("nonode"), "node version", node=None)
wd = worktree("dirty"); write(wd, {"packages/a/package.json": {"name": "edited"}}); cold("a dirty worktree", wd, "not clean")
def broken(name, do, undo, word):
    do(); wt = worktree("trust-" + name.replace(" ", "-")); cold("trust: " + name, wt, word); undo()
broken("group-writable entry", lambda: os.chmod(G1, 0o775), lambda: os.chmod(G1, 0o755), "only root can write")
broken("world-writable store", lambda: os.chmod(STORE, 0o757), lambda: os.chmod(STORE, 0o755), "only root can write")
broken("writable manifest", lambda: os.chmod(f"{G1}/manifest.json", 0o664), lambda: os.chmod(f"{G1}/manifest.json", 0o644), "only root can write")
broken("writable node_modules", lambda: os.chmod(f"{G1}/node_modules", 0o775), lambda: os.chmod(f"{G1}/node_modules", 0o755), "only root can write")
broken("linked entry", lambda: (os.rename(G1, G1 + ".x"), os.symlink(G1 + ".x", G1)), lambda: (os.remove(G1), os.rename(G1 + ".x", G1)), "only root can write")
broken("linked store", lambda: (os.rename(STORE, STORE + ".x"), os.symlink(STORE + ".x", STORE)), lambda: (os.remove(STORE), os.rename(STORE + ".x", STORE)), "only root can write")
broken("another owner", lambda: setattr(BC, "BC_UID", os.getuid() + 1), lambda: setattr(BC, "BC_UID", os.getuid()), "root-owned")
setting(root=os.path.join(AGROOT, "wt", "store")); check("(7) a store under AGENT_ROOT is never used or made", plan(worktree("inside")).golden is None and refresh()[0] is False); setting()

# (4b) bqs: a plain, writable copy that is the agent's own
wb = worktree("bqs"); p = plan(wb, build=None, mount=False)
check("bqs: bound at its own path, nothing made in the worktree", p.golden == G1 and p.seed == S1 and p.kw() == {"ro_binds": [f"{G1}/node_modules", f"{S1}/seed.tar"]} and not os.path.lexists(os.path.join(wb, "node_modules")))
n = npm_calls(); r = subprocess.run(fake_sandbox("x", wb, ["bash", "-c", p.setup(INSTALL) + " && mkdir -p dist"], "bqs"), capture_output=True, text=True)
c = os.path.join(wb, "node_modules/lib/i.js")
check(f"bqs: node_modules and dist/ are copies, not hard links, and writable {r.stderr}", r.returncode == 0 and npm_calls() == n and os.stat(c).st_ino != os.stat(f"{G1}/node_modules/lib/i.js").st_ino and os.stat(c).st_nlink == 1
      and os.stat(c).st_mode & 0o200 and open(os.path.join(wb, "packages/a/dist/x.js")).read() == "one\n" and int(os.stat(os.path.join(wb, "packages/a/dist/x.js")).st_mtime) == 946684800)
wo = worktree("bqs-old"); write(wo, {"packages/a/dist/x.js": "mine\n"}); p = plan(wo, build=None, mount=False); subprocess.run(fake_sandbox("x", wo, ["bash", "-c", p.setup(INSTALL)], "bqs"))
check("bqs: the seed never touches a worktree that has build output", open(os.path.join(wo, "packages/a/dist/x.js")).read() == "mine\n" and not os.path.exists(os.path.join(wo, "packages/a/dist/.tsbuildinfo")))
check("bqs: no seed for a commit other than its own", plan(worktree("bqs-ahead", {"f": "1\n"}), build=None, mount=False).seed is None)
wn = worktree("bqs-nm"); os.makedirs(os.path.join(wn, "packages/a/node_modules/q")); p = plan(wn, build=None, mount=False); n = npm_calls()
subprocess.run(fake_sandbox("x", wn, ["bash", "-c", p.setup(INSTALL)], "bqs")); check("bqs: (c) a packages/a/node_modules on disk means npm ci", npm_calls() == n + 1)

# (5) seeds
def noseed(name, wt, word, **kw): p = plan(wt, **kw); check(f"seed cold: {name} ({p.why})", p.seed is None and any(word in w for w in p.why) and p.build("B") == "B")
noseed("a deleted source (its old output would stay)", worktree("s-del", rm=["packages/a/src/x.ts"], files={"packages/a/src/z.ts": "z\n"}), "deleted")
noseed("a changed tsconfig", worktree("s-ts", {"packages/a/tsconfig.json": {"x": 1}}), "tsconfig.json changed")
noseed("another build command", worktree("s-cmd"), "other inputs", build="npm run build2")
g(CLONE, "checkout", "-q", "--orphan", "alone"); g(CLONE, "commit", "-q", "-m", "alone"); ALONE = g(CLONE, "rev-parse", "HEAD"); g(CLONE, "checkout", "-q", "main")
noseed("not an ancestor", worktree("s-orphan", at=ALONE), "ancestor")
raw = open(f"{S1}/seed.tar", "rb").read(); open(f"{S1}/seed.tar", "ab").write(b"x"); noseed("a tar that is not the published one", worktree("s-bad"), "not the published"); open(f"{S1}/seed.tar", "wb").write(raw)
setting(seed=False); check("seed switch off: node_modules only", (lambda p: p.golden and not p.seed)(plan(worktree("s-off")))); setting()
def tar_of(*ms):
    p = os.path.join(T, "raw.tar")
    with tarfile.open(p, "w") as t:
        for name, kind in ms:
            i = tarfile.TarInfo(name); i.type = kind; i.linkname = "/etc/passwd" if kind != tarfile.REGTYPE else ""; i.size = 1 if kind == tarfile.REGTYPE else 0; i.mode = 0o6777; t.addfile(i, io.BytesIO(b"x"))
    return p
for bad in ("/dist/x", "../dist/x", "a/../dist/x", "packages/a/src/x.ts", "node_modules/a/dist/x", ".git/dist/x", "dist", "a/dist/x\ny"):
    try: BC.bc_seed_tar(tar_of((bad, tarfile.REGTYPE)), os.path.join(T, "o.tar")); ok = False
    except BC.BcRefused: ok = True
    check(f"seed tar refuses the member {bad!r}", ok)
for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE):
    try: BC.bc_seed_tar(tar_of(("dist/x", kind)), os.path.join(T, "o.tar")); ok = False
    except BC.BcRefused: ok = True
    check(f"seed tar refuses member type {kind!r}", ok)
try: BC.bc_seed_tar(tar_of(("dist/x", tarfile.REGTYPE), ("dist/x", tarfile.REGTYPE)), os.path.join(T, "o.tar")); ok = False
except BC.BcRefused: ok = True
check("seed tar refuses a duplicate", ok)
BC.bc_seed_tar(tar_of(("dist/gate-summary.json", tarfile.REGTYPE), ("a/dist/b", tarfile.REGTYPE)), os.path.join(T, "o.tar"), ("dist/gate-summary.json",))
with tarfile.open(os.path.join(T, "o.tar")) as t: check("seed tar leaves out the gate summary and drops setuid bits", [(x.name, x.mode) for x in t] == [("a/dist/b", 0o755)])

# (3) what a refresh refuses
def refused(name, word, files, rm=()):
    h = g(ORG, "rev-parse", "HEAD"); main_commit(files, name, rm); n = npm_calls(); had = set(os.listdir(os.path.join(STORE, "node_modules"))); ok, lines = refresh(None)
    check(f"refresh refuses {name} {lines}", not ok and any(word in x for x in lines) and npm_calls() == n and set(os.listdir(os.path.join(STORE, "node_modules"))) == had)
    g(ORG, "reset", "-q", "--hard", h)
def lock_with(**kw): d = json.loads(json.dumps(LOCK)); d["packages"].update(kw.pop("packages", {})); d.update(kw); return {"package-lock.json": d}
refused("a package with an install script", "install script", lock_with(packages={"node_modules/native": dict(LOCK["packages"]["node_modules/lib"], hasInstallScript=True)}))
refused("a git dependency", "not a registry package", lock_with(packages={"node_modules/gd": {"resolved": "git+ssh://git@github.com/x/y.git#1"}}))
refused("a workspace with its own node_modules", "own node_modules", lock_with(packages={"packages/a/node_modules/lib": LOCK["packages"]["node_modules/lib"]}))
refused("a link out of the repo", "links to", lock_with(packages={"node_modules/out": {"resolved": "../x", "link": True}}))
refused("an old lockfile", "version 2 or 3", lock_with(lockfileVersion=1))
refused("a prepare script", "prepare script", {"packages/a/package.json": {"name": "@w/a", "scripts": {"prepare": "x"}}})
refused("a tracked bin", "tracked bin", {"packages/a/package.json": {"name": "@w/a", "bin": {"x": "src/x.ts"}}})
refused("an .npmrc", ".npmrc", {".npmrc": "registry=http://x\n"})
open(os.path.join(T, "npm-fails"), "w").close(); h = g(ORG, "rev-parse", "HEAD"); main_commit(lock_with(packages={"node_modules/l2": LOCK["packages"]["node_modules/lib"]})); ok, lines = refresh(None)
check("a failed npm ci publishes nothing and leaves no staging folder", not ok and any("rc=1" in x for x in lines) and os.listdir(os.path.join(STORE, "node_modules")) == [os.path.basename(G1)])
os.remove(os.path.join(T, "npm-fails")); g(ORG, "reset", "-q", "--hard", h)
# a workspace manifest changes on the trunk, the lockfile does not
M2 = main_commit({"packages/a/package.json": {"name": "@w/a", "version": "2", "bin": "./dist/x.js"}}, "manifest"); before = os.stat(f"{G1}/node_modules").st_ino; ok, lines = refresh()
check(f"(2) npm accepts the new manifest: its digest is added, the mounted tree stays {lines}", ok and any("manifests added" in x for x in lines) and os.stat(f"{G1}/node_modules").st_ino == before and len(json.load(open(f"{G1}/manifest.json"))["manifests"]) == 2)
check("(2) both trunk states now use it", plan(worktree("new-man")).golden == G1 and plan(worktree("old-man", at=M1)).golden == G1)

# (6) the real callers
bq.agent_repo_path = lambda r: os.path.join(AGROOT, "repos", r)
real_popen_step = AG.vc_run_step; STEPS = []; BAD = {}
def step(id, wt, cmd, timeout, cancel=None, **kw):
    raw = cmd.split("; ", 1)[1]; STEPS.append((raw, kw)); k = "warm" if kw else "cold"
    if raw == "node --version": return 0, "v22.4.1\n", ""
    if raw.startswith("cat -- "): return 0, "{}\n", ""
    for word, how in BAD.get(k, {}).items():
        if word in raw:
            if how == "dirty": open(os.path.join(wt, "planted"), "w").close(); return 0, "ok\n", ""
            return how
    return 0, "ok\n", ""
def vc(name, bad, files=None, **kw):
    BAD.clear(); BAD.update(bad); STEPS.clear(); LOG.clear(); wt = worktree(name, files or {"n": name + "\n"})
    inp, why = bq.vc_inputs("vr", wt, "main"); r = AG.vc_compute(name, inp); d = bq.vc_dir("vr", inp["key"]); f = os.path.join(d, "inputs.json")
    return r, json.load(open(f)) if os.path.exists(f) else {}, open(os.path.join(d, "exit-code")).read() if os.path.exists(f) else "", inp
bq.vc_run_step = step; ok, _ = refresh(); COLD = ["node --version", INSTALL, "npm run build", "npm run check", "cat -- dist/gate-summary.json"]
r, meta, rc, _ = vc("vc-warm", {})
check(f"vc warm: published once on the cache, with its provenance {STEPS}", r == "published" and len(STEPS) == 5 and all(k["ro_binds"][0].endswith(":/tmp/wt/node_modules") for _, k in STEPS) and meta["build_cache"]["golden"] == os.path.basename(G1)
      and meta["build_cache"]["seed"] == M2 and STEPS[2][0].startswith("tar -xf ") and STEPS[3][0] == "npm run check")
check("vc warm: the key and the named command are the ones of a cold run", meta["command"] == f"{INSTALL} && npm run build && npm run check" and meta["key"] == bq.vc_key("vr", meta["head"], meta["tree"], meta["base"], 22, meta["command"], "1"))
for name, word, how in (("install", "test -f", (1, "", "")), ("build", "tar -xf", (2, "error TS2304", "")), ("mount", "npm run check", (1, "", "Error: EROFS: read-only file system, open 'node_modules/.cache/x'")), ("dirty", "npm run check", "dirty")):
    r, meta, rc, _ = vc("vc-" + name, {"warm": {word: how}})
    check(f"vc: {name} trouble on the cache runs once more, cold, and that result counts", r == "published" and rc == "0\n" and [s for s, k in STEPS if not k] == COLD and "build_cache" not in meta and any("again without it" in x for x in LOG))
r, meta, rc, _ = vc("vc-red", {"warm": {"npm run check": (1, "", "failed: commit scope\n")}})
check("vc: a plain red check is the verdict, not run again", r == "published" and rc == "1\n" and all(k for _, k in STEPS))
r, meta, rc, _ = vc("vc-coldred", {"warm": {"tar -xf": (2, "", "")}, "cold": {"npm run build": (2, "", "")}})
check("vc: a build that also fails cold is setup-failed, after one cold run", r == "setup-failed" and sum(s == "npm run build" for s, _ in STEPS) == 1)
r, meta, rc, _ = vc("vc-pkg", {}, {"packages/a/package.json": {"name": "@w/a", "version": "9"}})
check("vc: a branch that changes a package.json runs npm ci and a cold build", r == "published" and STEPS[1][0].endswith(INSTALL) and STEPS[2][0] == "npm run build" and meta["build_cache"]["golden"] is None)
bq.SETTINGS["build_cache"]["enabled"] = False; r, meta, rc, _ = vc("vc-off", {})
check("vc off: the commands, unit arguments and inputs.json of before", r == "published" and [s for s, _ in STEPS] == COLD and not any(k for _, k in STEPS) and "build_cache" not in meta); setting()

def tstep(repo, wt, cmd, timeout, **kw): return step(repo, wt, cmd, timeout, **kw)
bq.tb_run_step = tstep
def tb(bad): BAD.clear(); BAD.update(bad); STEPS.clear(); shutil.rmtree(os.path.join(home, "baseline"), ignore_errors=True); r = AG.tb_compute("vr", M2); return r, json.load(open(os.path.join(bq.tb_dir("vr", M2), "exit-codes.json"))) if bq.tb_ready("vr", M2) else {}
r, codes = tb({}); check("tb warm: published on the cache", r == "published" and codes["build_cache"]["seed"] == M2 and len(STEPS) == 3 and "test -f node_modules" in STEPS[0][0] and all(k for _, k in STEPS))
for name, bad in (("setup", {"warm": {"tar -xf": (1, "", "")}}), ("mount", {"warm": {"check-all": (1, "", "EROFS")}}), ("dirty", {"warm": {"check-all": "dirty"}})):
    r, codes = tb(bad); check(f"tb: {name} trouble on the cache runs once more, cold", r == "published" and "build_cache" not in codes and [s for s, k in STEPS if not k][0] == AG.TB_SETUP and codes["check-from-audit-status"] == 0)
bq.SETTINGS["build_cache"]["enabled"] = False; r, codes = tb({}); check("tb off: as before", r == "published" and codes["commands"]["setup"] == AG.TB_SETUP and "build_cache" not in codes and not any(k for _, k in STEPS)); setting()

AG.agent_mode_for = lambda it: True
def prep(id): UNITS.clear(); LOG.clear(); return AG.prepare_wt({"id": id, "repo": "vr", "adopt": "-", "base": "@trunk"}, "main", False)[0]
n = npm_calls(); wt = prep("p-warm")
check("prepare_wt: node_modules copied from the store in unit bqs-<id>, no npm ci", UNITS[0][0] == "bqs-p-warm" and len(UNITS) == 1 and npm_calls() == n and os.path.isfile(os.path.join(wt, "node_modules/lib/i.js")) and os.path.isdir(os.path.join(wt, "dist")) and os.path.isfile(os.path.join(wt, "packages/a/dist/x.js")))
_setup = BC.BcPlan.setup; BC.BcPlan.setup = lambda self, cmd, build=None: "exit 3" if self.warm else cmd; n = npm_calls(); wt = prep("p-fail"); BC.BcPlan.setup = _setup
check("prepare_wt: a failed setup on the cache runs npm ci", len(UNITS) == 2 and UNITS[1][2][-1] == INSTALL + " && mkdir -p dist" and UNITS[1][3] == {} and npm_calls() == n + 1 and os.path.isfile(os.path.join(wt, "node_modules/lib/i.js")))
bq.SETTINGS["build_cache"]["enabled"] = False; prep("p-off"); check("prepare_wt off: the unit of before", [u[2:] for u in UNITS] == [(["bash", "-c", "npm ci --no-audit --no-fund && mkdir -p dist"], {})]); setting()

# (8) the agent setup and an earlier trunk commit's seed: what the log says, and build_cache.agent_build
SEEDS = os.path.join(STORE, "seeds", "vr"); DIST = "packages/a/dist/x.js"
def whyof(wt, **kw): return " ".join(plan(wt, **dict(dict(build=None, mount=False), **kw)).why)
M4 = main_commit({"packages/a/src/x.ts": "four\n"}, "four"); wt = worktree("why"); w = whyof(wt)
check(f"(8) bqs one merge later: the reason counts the seeds and names the rule, not 'no seed' {w}", f"2 seed(s), none of this commit {M4[:12]}" in w and "does not build" in w and "earlier trunk commit" not in w)
check("(8) the same commit with a build takes the earlier seed", plan(wt, mount=False).seed == os.path.join(SEEDS, M2, "node22"))
os.rename(SEEDS, SEEDS + ".x"); w = whyof(wt); check(f"(8) no seed folder is told apart {w}", "seeds/vr is missing" in w and "no seed of vr was published" in w); os.rename(SEEDS + ".x", SEEDS)
os.chmod(SEEDS, 0); w = whyof(wt); check(f"(8) an unreadable seed folder is told apart {w}", os.getuid() == 0 or "cannot be read" in w); os.chmod(SEEDS, 0o755)
wt = worktree("why-new", rm=["packages/a/src/x.ts"]); w = whyof(wt, build="npm run build"); check(f"(8) the newest seed's reason comes first {w}", 0 <= w.find(M2[:12]) < w.find(M1[:12]))
LOG.clear(); prep("p-off2"); check("(8) agent_build off: no seed, no build, and the log names the caller", "tar -xf" not in UNITS[0][2][-1] and "run build" not in UNITS[0][2][-1] and any(x.endswith("[agent setup p-off2]") for x in LOG))
setting(agent_build=True); n = npm_calls(); wt = prep("p-anc")
check(f"(8) agent_build: the earlier seed, then a build, so dist/ is HEAD's {UNITS[0][2][-1][:80]}", len(UNITS) == 1 and npm_calls() == n + 1 and open(os.path.join(wt, DIST)).read() == "four\n" and g(wt, "status", "--porcelain") == "")
open(os.path.join(T, "build-fails"), "w").close(); wt = prep("p-bad")
check("(8) agent_build: a failed build leaves no output of the earlier commit, and node_modules stays", len(UNITS) == 1 and not os.path.exists(os.path.join(wt, DIST)) and not os.path.exists(os.path.join(wt, "packages/a/dist/.tsbuildinfo")) and os.path.isfile(os.path.join(wt, "node_modules/lib/i.js")))
M5 = main_commit({"packages/a/src/x.ts": "five\n"}, "five"); ok, lines = refresh(); check(f"(8) a failed seed build shows the compiler's error {lines}", not ok and any("error TS2304" in x for x in lines))
os.remove(os.path.join(T, "build-fails")); real = BC.BcPlan.install; BC.BcPlan.install = lambda self, cmd: "exit 3" if self.golden else cmd; wt = prep("p-inst"); BC.BcPlan.install = real
check("(8) agent_build: a failed install takes the seed out before the cold setup", len(UNITS) == 2 and UNITS[1][3] == {} and not os.path.exists(os.path.join(wt, DIST)) and os.path.isfile(os.path.join(wt, "node_modules/lib/i.js")))
ok, _ = refresh(); wt = prep("p-exact"); check("(8) agent_build: HEAD's own seed needs no build", ok and "run build" not in UNITS[0][2][-1] and open(os.path.join(wt, DIST)).read() == "five\n")
ok, lines = refresh(None); check(f"(8) a refresh without a build command says that no seed is made {lines}", any("no build command for vr" in x for x in lines)); setting()

# (7) prune
setting(keep=1, seed_keep=1); wt = worktree("hold", at=M1); held = BC.bc_plan("vr", wt, 22, INSTALL, "npm run build"); check("(7) an older commit's run holds the older seed", held.seed == S1)
M3 = main_commit(dict(lock_with(packages={"node_modules/l3": LOCK["packages"]["node_modules/lib"]}), **{"packages/a/src/q.ts": "q\n"}), "three"); ok, lines = refresh()
G3 = [d for d in os.listdir(os.path.join(STORE, "node_modules")) if d != os.path.basename(G1)]
check(f"(7) prune keeps what a run is using {lines}", ok and os.path.isdir(G1) and os.path.isdir(S1) and len(G3) == 1 and not os.path.exists(os.path.join(STORE, "seeds", "vr", M2)))
held.close(); ok, lines = refresh()
check(f"(7) then keeps the newest and the current only {lines}", ok and not os.path.exists(G1) and not os.path.exists(os.path.dirname(S1)) and os.listdir(os.path.join(STORE, "node_modules")) == G3 and os.listdir(os.path.join(STORE, "seeds", "vr")) == [M3])
os.makedirs(os.path.join(STORE, "node_modules", ".stage-" + "a" * 32)); refresh(); check("(7) a dead refresh's staging folder is removed", os.listdir(os.path.join(STORE, "node_modules")) == G3)
check("an unknown repo is refused", BC.bc_refresh("nope", 22, BIN)[0] is False)

subprocess.run(["chmod", "-R", "u+rwX", T]); shutil.rmtree(T, ignore_errors=True)
print("FAIL:\n  " + "\n  ".join(fails) if fails else "test_build_cache: all probes pass"); sys.exit(1 if fails else 0)
