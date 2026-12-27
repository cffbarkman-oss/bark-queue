"""bqlib/build_cache.py: the opt-in build cache of the box units (PR-BQ-B): golden node_modules, a read-only npm cache, dist/ seeds.

Off unless settings build_cache.enabled is true. Design, ownership rules and rollout: docs/howto.d/pr-bq-b-build-cache.md."""
import os, re, json, time, stat, fcntl, hashlib, subprocess, tarfile, threading, uuid, datetime, getpass
from bqlib.common import P
from bqlib.settings import REPOS, SETTINGS, log, scrub
from bqlib.state import path_inside
from bqlib.github import (AGENT_ROOT, AGENT_USER, BIND_PATH_RE, UNIT_REPO_RE, agent_git_cmd, agent_repo_path, agent_tmpdir, as_agent, git, in_agent_root,
    sandbox_cmd, sh, stop_unit)

# Store (every folder from / down is root:root and writable by root only, so bark-agent can neither write nor replace a part of it):
#   <root>/node_modules/<sha256 of package-lock.json>-node<major>/{node_modules/,npm-cache/,manifest.json}
#   <root>/seeds/<repo>/<trunk sha>/node<major>/{seed.tar,manifest.json}
# It is never under AGENT_ROOT: bark-agent owns folders there and could rename an entry's parent.
# Only `bqueue cache-refresh` writes it, from the trunk commit of the runner's own checkout. Every reader falls back to the cold
# commands (npm ci, npm run build) when an entry is missing, untrusted or does not fit the commit.
BC_ROOT = "/srv/bark-build-cache"
BC_UID = 0     # the only owner an entry may have
BC_TOP = "/"   # the folder chain is checked from here down
BC_INSTALL = "npm ci --no-audit --no-fund"   # golden node_modules stands in for exactly this command, no other
BC_REGISTRY = "https://registry.npmjs.org/"
BC_LIFECYCLE = ("preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare")
BC_SEED_MTIME = 946684800   # 1 Jan 2000: older than any checkout, so tsc compares every source with its recorded hash (see bc_seed_tar)
BC_TAR_MAX, BC_TAR_FILES = 2 << 30, 200000
BC_SHA_RE = re.compile(r"[0-9a-f]{40}")
BC_SEED_STOP_RE = re.compile(r"(?:.*[._-])?tsconfig.*\.json|package\.json|package-lock\.json|npm-shrinkwrap\.json|\.npmrc|\.gitignore|build\..*")
BC_RO_RE = re.compile(r"EROFS|read-only file system", re.I)
class BcRefused(RuntimeError):
    """An entry cannot be built or used. The text names paths and reasons only; the caller runs the cold commands."""

def bc_cfg():
    """settings.build_cache with its defaults. Off unless `enabled` is really true: an odd value keeps it off."""
    c = SETTINGS.get("build_cache")
    c = c if isinstance(c, dict) else {}
    def num(k, d):
        try: return max(1, int(c.get(k, d)))
        except Exception: return d
    return {"enabled": c.get("enabled") is True, "root": str(c.get("root") or BC_ROOT), "seed": c.get("seed", True) is True,
            "keep": num("keep", 3), "seed_keep": num("seed_keep", 24), "timeout_s": num("timeout_s", 1800),
            "repos": [r for r in (c.get("repos") if isinstance(c.get("repos"), list) else ["BLOOM"]) if isinstance(r, str)]}
def git_raw(wt, *a):
    """git output as bytes, without replace refs: what a hash is made of (sh decodes, and turns \\r\\n into \\n)."""
    env = {"GIT_NO_REPLACE_OBJECTS": "1"}
    if in_agent_root(wt): return subprocess.run(agent_git_cmd(["-C", wt] + list(a), env), cwd="/", capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    return subprocess.run(["git", "-C", wt] + list(a), env=dict(os.environ, **env), capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
def _bc_out(wt, *a):
    r = git_raw(wt, *a)
    if r.returncode != 0: raise BcRefused(f"git {a[0]} failed")
    return r.stdout

# ---------- trust ----------
def _bc_closed(st, kind): return kind(st.st_mode) and st.st_uid == BC_UID and not st.st_mode & 0o022
def bc_path_fault(p):
    """Why the folder `p` is not root's alone, or "": every folder from BC_TOP down to it is a real folder (no link), owned by root
    and writable by nobody else, and it is outside AGENT_ROOT."""
    if not BIND_PATH_RE.fullmatch(p) or os.path.normpath(p) != p: return f"{p[:120]!r} is not a plain absolute path"
    if path_inside(p, AGENT_ROOT): return f"{p} is under {AGENT_ROOT}"
    if not path_inside(p, BC_TOP): return f"{p} is not under {BC_TOP}"
    cur = BC_TOP; parts = [cur]
    for x in os.path.relpath(p, BC_TOP).split(os.sep): cur = os.path.join(cur, x); parts.append(cur)
    for x in parts:
        try: st = os.lstat(x)
        except OSError: return f"{x} is missing"
        if not _bc_closed(st, stat.S_ISDIR): return f"{x} is not a root-owned folder that only root can write"
    return ""
def bc_manifest(d, **want):
    """The entry's manifest.json, or raises BcRefused: missing, not root's alone, or not for these inputs."""
    why = bc_path_fault(d)
    if why: raise BcRefused(why)
    p = os.path.join(d, "manifest.json")
    try:
        if not _bc_closed(os.lstat(p), stat.S_ISREG): raise BcRefused(f"{p} is not a root-owned file that only root can write")
        m = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError): raise BcRefused(f"{p} is missing or unreadable") from None
    if not isinstance(m, dict) or any(m.get(k) != v for k, v in want.items()): raise BcRefused(f"{p} is for other inputs")
    return m
def bc_walk_fault(top, links=(), sealed=True):
    """Why a tree is not safe to publish, or "": anything but folders, plain files and relative links that stay in `top` or point
    exactly at one of `links` (workspace folders, relative to top's parent); with `sealed` also a foreign owner or a group or other
    write bit."""
    base = os.path.dirname(top); links = set(links)
    for cur, dirs, files in os.walk(top, onerror=_bc_raise):
        for n in dirs + files + ([""] if cur == top else []):
            p = os.path.join(cur, n) if n else cur; st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                t = os.readlink(p); rel = os.path.relpath(os.path.normpath(os.path.join(os.path.dirname(p), t)), base)
                if os.path.isabs(t) or not (rel in links or path_inside(os.path.join(base, rel), top)): return f"{p} links to {t[:120]}"
                if sealed and st.st_uid != BC_UID: return f"{p} is not root's"
            elif not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)): return f"{p} is neither a file nor a folder"
            elif sealed and (st.st_uid != BC_UID or st.st_mode & 0o022): return f"{p} is not root's alone"
    return ""
def _bc_raise(e): raise e
def bc_hold(name, exclusive=False):
    """A file lock on one entry: shared while a run uses it, exclusive (never waited for) to remove it. The fd, or None when it is
    in use. 256 files at most; two names that share one only delay a removal."""
    d = P("state", "build-cache-locks"); os.makedirs(d, exist_ok=True)
    fd = os.open(os.path.join(d, hashlib.sha256(name.encode()).hexdigest()[:2] + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB if exclusive else fcntl.LOCK_SH); return fd
    except OSError: os.close(fd); return None

# ---------- what a commit's install depends on ----------
def bc_tree(wt, commit):
    """{lock (bytes), lock_sha256, manifests, paths} of a commit, read from git objects. manifests is a sha256 over the mode, blob and
    path of package-lock.json and of every package.json in the repo: a changed one, or a new workspace, is another digest. Raises BcRefused
    for a commit npm would treat specially: a tracked node_modules, .npmrc or npm-shrinkwrap.json, or a linked manifest."""
    paths = {}
    for rec in _bc_out(wt, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if rec:
            meta, _, path = rec.partition(b"\t"); mode, _, blob = meta.split(b" ")
            paths[os.fsdecode(path)] = (mode.decode(), blob.decode())
    h = hashlib.sha256()
    for p in sorted(paths):
        name = p.rsplit("/", 1)[-1]
        if "node_modules" in p.split("/"): raise BcRefused(f"the commit tracks {p[:120]}")
        if name in (".npmrc", "npm-shrinkwrap.json"): raise BcRefused(f"the commit has {p[:120]}")
        if p != "package-lock.json" and name != "package.json": continue
        if paths[p][0] not in ("100644", "100755"): raise BcRefused(f"{p[:120]} is not a plain file")
        h.update(f"{paths[p][0]} {paths[p][1]} ".encode() + os.fsencode(p) + b"\0")
    if "package-lock.json" not in paths or "package.json" not in paths: raise BcRefused("the commit has no package.json and package-lock.json at its root")
    lock = _bc_out(wt, "cat-file", "blob", paths["package-lock.json"][1])
    return {"lock": lock, "lock_sha256": hashlib.sha256(lock).hexdigest(), "manifests": h.hexdigest(), "paths": paths}
def bc_workspaces(wt, tree):
    """({workspace folder: package.json bytes}, root included as ""), or raises BcRefused when a golden tree could differ from what
    `npm ci` installs in a full checkout: install scripts, packages not from the registry, a workspace with its own node_modules."""
    try: lock = json.loads(tree["lock"]); pk = lock["packages"]; items = sorted(pk.items())
    except (ValueError, KeyError, TypeError, AttributeError): raise BcRefused("package-lock.json is not readable") from None
    if lock.get("lockfileVersion") not in (2, 3): raise BcRefused("package-lock.json is not version 2 or 3")
    ws = {""}
    for k, v in items:
        parts = k.split("/")
        if v.get("hasInstallScript"): raise BcRefused(f"{k[:120]} has an install script")
        if "node_modules" not in parts: continue   # the root and the workspaces' own entries
        if parts[0] != "node_modules": raise BcRefused(f"a workspace has its own node_modules ({k[:120]})")
        if v.get("link"):
            r = str(v.get("resolved") or "")
            if os.path.normpath(r) != r or r.startswith(("/", "..")) or f"{r}/package.json" not in tree["paths"]: raise BcRefused(f"{k[:120]} links to {r[:120]!r}")
            ws.add(r)
        elif not v.get("inBundle") and not (str(v.get("resolved")).startswith(BC_REGISTRY) and v.get("integrity")): raise BcRefused(f"{k[:120]} is not a registry package with an integrity")
    out = {}
    for w in sorted(ws):
        raw = _bc_out(wt, "cat-file", "blob", tree["paths"][f"{w}/package.json" if w else "package.json"][1])
        try: m = json.loads(raw); scripts = m.get("scripts") or {}; bins = m.get("bin") or {}; bins = [bins] if isinstance(bins, str) else list(bins.values())
        except (ValueError, AttributeError): raise BcRefused(f"{w or '.'}/package.json is not readable") from None
        hit = [s for s in BC_LIFECYCLE if s in scripts]
        if hit: raise BcRefused(f"{w or '.'}/package.json has a {hit[0]} script")
        if w and any(os.path.normpath(os.path.join(w, str(b))) in tree["paths"] for b in bins): raise BcRefused(f"{w} has a tracked bin, which npm ci links and changes")
        out[w] = raw
    return out

# ---------- use ----------
def bc_golden_key(lock_sha256, node): return f"{lock_sha256}-node{int(node)}"
def _bc_children(d, rx):
    try: return sorted(n for n in os.listdir(d) if rx.fullmatch(n))
    except OSError: return []
class BcPlan:
    """What one run takes from the store. The empty plan changes no command and no unit. `mount`: golden node_modules is mounted
    read-only at <wt>/node_modules in the unit (bqv); otherwise it is copied into the worktree, where the item's agent needs to write
    (bqs). close() lets go of the entries."""
    def __init__(self, enabled=False, mount=True):
        self.enabled, self.mount, self.golden, self.seed, self.npm, self.why, self.fds = enabled, mount, None, None, None, [], []
    @property
    def warm(self): return bool(self.golden or self.seed or self.npm)
    def close(self):
        for fd in self.fds: os.close(fd)
        self.fds = []
    def kw(self):
        """sandbox_cmd's ro_binds, only when there is one: the call is otherwise the one from before."""
        b = [f"{self.golden}/node_modules" + (":/tmp/wt/node_modules" if self.mount else "")] if self.golden else []
        b += [f"{self.seed}/seed.tar"] if self.seed else []
        b += [f"{self.npm}/npm-cache"] if self.npm else []
        return {"ro_binds": b} if b else {}
    def install(self, cmd):
        if self.golden and self.mount: return "test -f node_modules/.package-lock.json"
        if self.golden:
            return (f"if [ -z \"$(find . -path ./.git -prune -o -name node_modules -print -prune)\" ] && cp -a -- {self.golden}/node_modules ./node_modules; "
                    f"then :; else rm -rf node_modules; {cmd}; fi")
        if self.npm:
            return (f"{{ [ -e \"$HOME/.npm\" ] || {{ mkdir \"$HOME/.npm\" && cp -a -- {self.npm}/npm-cache/_cacache \"$HOME/.npm/\"; }} || rm -rf \"$HOME/.npm\"; }}; {cmd}")
        return cmd
    def build(self, cmd): return f"tar -xf {self.seed}/seed.tar --no-same-owner --no-same-permissions && {cmd}" if self.seed else cmd
    def setup(self, cmd):
        """bqs: the seed first (only into a worktree without any ignored file, and taken out again when it does not unpack), then the
        install. Only a seed of exactly this commit is used here (bc_plan with build None): the agent setup never builds, so it never
        starts from an earlier commit's dist/."""
        if not self.seed: return self.install(cmd)
        t = f"{self.seed}/seed.tar"
        return (f"if out=$(git ls-files -o -i --exclude-standard) && [ -z \"$out\" ]; then tar -xf {t} --no-same-owner --no-same-permissions || "
                f"tar -tf {t} --quoting-style=literal | tr '\\n' '\\0' | xargs -0 rm -f --; fi; {self.install(cmd)}")
    def record(self):
        return {"golden": os.path.basename(self.golden) if self.golden else None, "mounted": bool(self.golden and self.mount),
                "seed": os.path.basename(os.path.dirname(self.seed)) if self.seed else None, "npm_cache": os.path.basename(self.npm) if self.npm else None,
                "cold_because": self.why}
BC_OUTPUT = r"git ls-files -z -o -i --exclude-standard | grep -zE '(^|/)dist/|\.tsbuildinfo$' | grep -zvE '(^|/)node_modules/'"   # ignored build output, never node_modules
def _bc_take(plan, d, **want):
    """Hold the entry, then check it, so it cannot be removed in between."""
    fd = bc_hold(d)
    try: m = bc_manifest(d, schema=1, **want)
    except BaseException:
        if fd is not None: os.close(fd)
        raise
    if fd is None: raise BcRefused(f"{d} is being removed")
    plan.fds.append(fd); return m
def bc_seed_fits(wt, head, sha):
    """Why a seed of trunk commit `sha` is not for `head`, or "". It must be an ancestor with only added and modified files since:
    tsc rebuilds those from their hashes, but never removes the output of a deleted or renamed source. A changed tsconfig,
    package.json, lockfile or build script means a cold build."""
    if sha == head: return ""
    if git_raw(wt, "merge-base", "--is-ancestor", sha, head).returncode != 0: return "not an ancestor"
    f = [x for x in _bc_out(wt, "diff", "--name-status", "--no-renames", "-z", sha, head).split(b"\0") if x]
    for st, p in zip(f[::2], f[1::2]):
        p = os.fsdecode(p)
        if st not in (b"A", b"M"): return f"{p[:120]} was deleted or changed type"
        if BC_SEED_STOP_RE.fullmatch(p.rsplit("/", 1)[-1]): return f"{p[:120]} changed"
    return ""
def bc_seed_tracked_hit(wt, tar_path):
    """Why unpacking the ancestor seed `tar_path` would overwrite a path tracked in the checkout `wt`, or "". A member collides when it
    is a tracked file, lies below a tracked file, or is a folder on the way to a tracked file. Fails closed when either list cannot be read."""
    try: r = git_raw(wt, "ls-files", "-z")
    except (OSError, subprocess.SubprocessError): return "the tracked files cannot be listed"
    if r.returncode != 0: return "the tracked files cannot be listed"
    tracked = {os.fsdecode(x) for x in r.stdout.split(b"\0") if x}
    try:
        with tarfile.open(tar_path) as t: members = [m.name for m in t.getmembers()]
    except (OSError, tarfile.TarError) as e: return f"seed.tar cannot be listed ({type(e).__name__})"
    for name in members:
        p = name[2:] if name.startswith("./") else name
        p = p.rstrip("/")
        if not p or p == ".": continue
        if p.startswith("/") or ".." in p.split("/"): return f"seed.tar names {p[:120]}, which is not a relative path"
        parts = p.split("/")
        if any("/".join(parts[:i]) in tracked for i in range(1, len(parts) + 1)): return f"seed.tar would overwrite the tracked path {p[:120]}"
        if any(x.startswith(p + "/") for x in tracked): return f"seed.tar would replace the folder of tracked files {p[:120]}"
    return ""
def bc_file_sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
def bc_plan(repo, wt, node, install, build=None, mount=True, seed=True, who=""):
    """The plan for the commit checked out in `wt`. Never raises: whatever does not fit is left out and the reason logged and kept
    in plan.why. `build` None: the seed is only for exactly this commit (bqs; the agent may run dist/ before it builds)."""
    c = bc_cfg()
    if not c["enabled"]: return BcPlan()
    plan = BcPlan(True, mount)
    try:
        if node is None: raise BcRefused("node version not readable")
        if install != BC_INSTALL: raise BcRefused("the install command is not " + BC_INSTALL)
        head = _bc_out(wt, "rev-parse", "--verify", "-q", "HEAD^{commit}").decode().strip()
        if _bc_out(wt, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all").strip(): raise BcRefused("the worktree is not clean")
        tree = bc_tree(wt, head); key = bc_golden_key(tree["lock_sha256"], node); store = os.path.join(c["root"], "node_modules")
        try:
            d = os.path.join(store, key)
            m = _bc_take(plan, d, lock_sha256=tree["lock_sha256"], node=node)
            if tree["manifests"] not in (m.get("manifests") or []): raise BcRefused("a package.json or package-lock.json is not the trunk's")
            why = bc_path_fault(f"{d}/node_modules")
            if why: raise BcRefused(why)
            if mount and not bc_mountpoint(f"{wt}/node_modules"): raise BcRefused("node_modules exists in the worktree or cannot be made")
            plan.golden = d
        except BcRefused as e: plan.why.append(f"node_modules: {e}")
        if not plan.golden:
            for k in sorted(_bc_children(store, re.compile(rf"[0-9a-f]{{64}}-node{int(node)}")), key=lambda k: _bc_mtime(f"{store}/{k}/manifest.json"), reverse=True)[:1]:
                try:
                    _bc_take(plan, f"{store}/{k}", node=node); why = bc_path_fault(f"{store}/{k}/npm-cache/_cacache")
                    if not why: plan.npm = f"{store}/{k}"
                except BcRefused: pass
        if seed and c["seed"]: plan.seed = _bc_seed_pick(plan, c["root"], repo, wt, head, node, tree["lock_sha256"], build)
    except (BcRefused, OSError, ValueError, subprocess.SubprocessError) as e: plan.why.append(scrub(str(e)[:200]))
    log(f"build cache {repo}: node_modules {'golden ' + os.path.basename(plan.golden)[:12] if plan.golden else 'npm ci'}, "
        f"build {'seed ' + plan.record()['seed'][:12] if plan.seed else 'cold'}" + (f" ({'; '.join(plan.why)})" if plan.why else "") + (f" [{who}]" if who else ""))
    return plan
def _bc_mtime(p):
    try: return os.lstat(p).st_mtime
    except OSError: return 0
def _bc_seed_pick(plan, root, repo, wt, head, node, lock_sha256, build):
    if not UNIT_REPO_RE.fullmatch(str(repo)): return None
    top = os.path.join(root, "seeds", repo); whys = []
    try: shas = [n for n in os.listdir(top) if BC_SHA_RE.fullmatch(n)]
    except OSError as e: shas = []; whys.append(f"{top} is missing" if isinstance(e, FileNotFoundError) else f"{top} cannot be read ({type(e).__name__})")
    shas.sort(key=lambda s: (s == head, _bc_mtime(f"{top}/{s}/node{node}/manifest.json")), reverse=True)   # HEAD's own first, then the newest
    if not shas: whys.append(f"no seed of {repo} was published")
    elif build is None and head not in shas: whys.append(f"{len(shas)} seed(s), none of this commit {head[:12]}, and this setup takes no other because it does not build")
    for sha in shas:
        d = f"{top}/{sha}/node{node}"
        if build is None and sha != head: continue
        try:
            why = bc_seed_fits(wt, head, sha)
            if why: whys.append(f"{sha[:12]} {why}"); continue
            m = _bc_take(plan, d, repo=repo, sha=sha, node=node, lock_sha256=lock_sha256, **({"build": build} if build is not None else {}))
            if not _bc_closed(os.lstat(f"{d}/seed.tar"), stat.S_ISREG) or bc_file_sha256(f"{d}/seed.tar") != m.get("tar_sha256"): raise BcRefused("seed.tar is not the published one")
            if sha != head:
                hit = bc_seed_tracked_hit(wt, f"{d}/seed.tar")
                if hit: whys.append(f"{sha[:12]} {hit}"); continue
            return d
        except (BcRefused, OSError) as e: whys.append(str(e))
    plan.why.append(f"seed: {', '.join(whys[:2])}" + (f", and {len(whys) - 2} more" if len(whys) > 2 else "")); return None
def bc_mountpoint(p):
    """An empty folder for the mount, made as bark-agent in its own worktree; False when anything is there already."""
    if in_agent_root(p): return as_agent(["mkdir", "-m", "755", "--", p]).returncode == 0
    try: os.mkdir(p, 0o755); return True
    except OSError: return False

# ---------- bqueue cache-refresh ----------
def bc_sudo(*args):
    r = subprocess.run(["sudo", "-n"] + list(args), cwd="/", capture_output=True, text=True, timeout=600)
    if r.returncode != 0: raise BcRefused(f"{args[0]} failed: {' '.join((r.stderr or '').split())[-200:]}")
def bc_seal(p):
    """root:root, no setuid, setgid or sticky bit, group and others read-only. root keeps its write bit: a copy made with `cp -a`
    must stay writable by whoever made it, and what keeps bark-agent out is the owner, not that bit."""
    bc_sudo("chown", "-hR", "root:root", "--", p); bc_sudo("chmod", "-R", "a-st,u=rwX,go=rX", "--", p)
def _bc_stage(parent):
    s = f"{parent}/.stage-{uuid.uuid4().hex}"; me = getpass.getuser()
    bc_sudo("install", "-d", "-m", "700", "-o", me, "--", s); return s
def _bc_json(p, d):
    with open(p, "w", encoding="utf-8") as f: json.dump(d, f, indent=1, sort_keys=True); f.write("\n")
def _bc_publish(entry, final, links=()):
    """Seal the finished entry, check every file in it, flush it to disk and rename it into place: a reader sees all of it or nothing."""
    bc_seal(entry); why = next((w for w in (bc_walk_fault(os.path.join(entry, n), links) for n in sorted(os.listdir(entry)) if os.path.isdir(os.path.join(entry, n))) if w), "")
    if why: raise BcRefused(why)
    bc_sudo("sync", "-f", "--", entry)
    if os.path.lexists(final): bc_sudo("rm", "-rf", "--", final)   # only ever an entry that failed its checks
    bc_sudo("mv", "-T", "--", entry, final)
def _bc_now(): return datetime.datetime.now().astimezone().isoformat(timespec="seconds")
def bc_build_golden(root, path, repo, sha, tree, node, node_path, timeout):
    """The entry for the trunk commit's lockfile: `npm ci --ignore-scripts` over the manifests alone (no package has an install
    script, bc_workspaces), as the runner, in a private staging folder, with a clean environment and an empty npm config. When the entry
    exists and only a package.json changed, npm checks the new manifests against the lockfile and their digest is added."""
    store = f"{root}/node_modules"; key = bc_golden_key(tree["lock_sha256"], node); final = f"{store}/{key}"; links = []
    try:
        old = bc_manifest(final, schema=1, lock_sha256=tree["lock_sha256"], node=node); links = old.get("links") or []
        why = bc_walk_fault(f"{final}/node_modules", links) or bc_walk_fault(f"{final}/npm-cache")
        if why: raise BcRefused(why)
    except (BcRefused, OSError) as e:
        old = None
        if os.path.lexists(final): log(f"build cache {repo}: {key[:12]} is rebuilt: {e}")
    if old and tree["manifests"] in old.get("manifests", []):
        bc_sudo("touch", "--", f"{final}/manifest.json"); return "current", final
    ws = bc_workspaces(path, tree); links = sorted(w for w in ws if w)
    stage = _bc_stage(store)
    try:
        work, entry, home = f"{stage}/work", f"{stage}/entry", f"{stage}/home"
        for d in (work, entry, home): os.mkdir(d, 0o755)
        for w, raw in ws.items():
            os.makedirs(os.path.join(work, w), exist_ok=True)
            with open(os.path.join(work, w, "package.json"), "wb") as f: f.write(raw)
        with open(f"{work}/package-lock.json", "wb") as f: f.write(tree["lock"])
        env = {"HOME": home, "PATH": node_path, "LANG": "C.UTF-8", "npm_config_cache": f"{home}/npm-cache", "npm_config_userconfig": "/dev/null",
               "npm_config_globalconfig": f"{home}/none", "npm_config_registry": BC_REGISTRY, "npm_config_update_notifier": "false"}
        def run(*cmd): return subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        v = run("node", "--version").stdout.strip()
        if not v.startswith(f"v{node}."): raise BcRefused(f"node is {v[:40]}, not major {node}")
        r = run(*BC_INSTALL.split(), "--ignore-scripts")
        if r.returncode != 0: raise BcRefused(f"npm ci failed rc={r.returncode}: {scrub(' '.join((r.stderr or r.stdout).split())[-300:])}")
        if open(f"{work}/package-lock.json", "rb").read() != tree["lock"] or not os.path.isfile(f"{work}/node_modules/.package-lock.json"): raise BcRefused("npm ci left no usable node_modules")
        if old:
            _bc_json(f"{stage}/manifest.json", dict(old, manifests=(old["manifests"] + [tree["manifests"]])[-50:], links=sorted(set(links) | set(old.get("links") or [])), trunk=sha))
            bc_seal(f"{stage}/manifest.json"); bc_sudo("mv", "-T", "--", f"{stage}/manifest.json", f"{final}/manifest.json"); return "manifests added", final
        os.rename(f"{work}/node_modules", f"{entry}/node_modules"); os.mkdir(f"{entry}/npm-cache", 0o755)
        if os.path.isdir(f"{home}/npm-cache/_cacache"): os.rename(f"{home}/npm-cache/_cacache", f"{entry}/npm-cache/_cacache")
        _bc_json(f"{entry}/manifest.json", {"schema": 1, "repo": repo, "trunk": sha, "lock_sha256": tree["lock_sha256"], "node": node, "node_version": v,
                                            "manifests": [tree["manifests"]], "links": links, "command": BC_INSTALL + " --ignore-scripts", "built": _bc_now()})
        _bc_publish(entry, final, links); return "built", final
    finally: bc_sudo("rm", "-rf", "--", stage)
def bc_seed_tar(src, dst, skip=()):
    """Copy the unit's tar member by member into a new one, so nothing the unit wrote is stored as it came: only plain files with a
    clean relative path in a dist/ folder or named *.tsbuildinfo, no duplicates, no links, owner 0, one old mtime. The mtime
    matters: `tsc -b` skips the hash of a source that is older than the build info, so with the real times it could miss a change.
    Returns the number of files."""
    seen = set(); total = 0
    with tarfile.open(src, "r|") as a, tarfile.open(dst, "w", format=tarfile.GNU_FORMAT) as b:
        for m in a:
            parts = m.name.split("/")
            if not m.isreg() or any(x in ("", ".", "..", ".git", "node_modules") for x in parts) or not m.name.isprintable() or m.name in seen \
               or not ("dist" in parts[:-1] or parts[-1].endswith(".tsbuildinfo")): raise BcRefused(f"the build output has {m.name[:120]!r}")
            seen.add(m.name); total += m.size
            if len(seen) > BC_TAR_FILES or total > BC_TAR_MAX: raise BcRefused("the build output is too large")
            if m.name in skip: continue
            t = tarfile.TarInfo(m.name); t.size, t.mtime, t.mode = m.size, BC_SEED_MTIME, 0o755 if m.mode & 0o100 else 0o644
            b.addfile(t, a.extractfile(m))
    if not seen: raise BcRefused("the build left no dist/ and no .tsbuildinfo")
    return len(seen)
BC_SEED_PACK = f"set -o pipefail; {BC_OUTPUT} | tar --null --no-recursion -T - -cf -"
def bc_run_step(uid, cmd, timeout, out=None, **kw):
    """One command in the seed worktree as bark-agent (unit bqv-<uid>). With `out`, stdout goes to that file, cut at BC_TAR_MAX."""
    p = subprocess.Popen(sandbox_cmd(uid, "/tmp/wt", ["bash", "-c", cmd], "bqv", **kw), cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    err = []; rd = threading.Thread(target=lambda: err.append(p.stderr.read()[-4000:]), daemon=True); rd.start()
    late = threading.Timer(timeout, stop_unit, [f"bqv-{uid}"]); late.daemon = True; late.start(); n = 0; tail = b""
    try:
        with open(out or os.devnull, "wb") as f:
            for b in iter(lambda: p.stdout.read1(1 << 20), b""):
                n += len(b); tail = (tail + b)[-4000:]
                if n > BC_TAR_MAX: stop_unit(f"bqv-{uid}"); break
                f.write(b)
        p.stdout.close(); rc = p.wait(120); rd.join(30)
    finally: late.cancel()
    return (1 if n > BC_TAR_MAX else rc), "" if out else tail.decode("utf-8", "replace"), b"".join(err).decode("utf-8", "replace")
def bc_build_seed(root, repo, trunk, sha, tree, node, build, timeout, skip=()):
    """The dist/ and *.tsbuildinfo of one cold build of the trunk commit, made as bark-agent in unit bqv-seed-<repo> (trunk code never
    runs as bark or root). The unit only hands a tar to the runner, which rebuilds it (bc_seed_tar) and publishes it as root's."""
    final = f"{root}/seeds/{repo}/{sha}/node{node}"
    try:
        m = bc_manifest(final, schema=1, repo=repo, sha=sha, node=node, build=build, lock_sha256=tree["lock_sha256"])
        if bc_file_sha256(f"{final}/seed.tar") == m.get("tar_sha256"): return "current", final
    except (BcRefused, OSError): pass
    rpath = agent_repo_path(repo); uid = f"seed-{repo}"; tdir = agent_tmpdir(uid); wt = f"{tdir}/wt"
    if not os.path.isdir(f"{rpath}/.git"): raise BcRefused(f"no agent clone {rpath}")
    # a ref of its own, like the baseline's tb_ref: a fetch never moves origin/<trunk> under a live item
    f = git(rpath, "fetch", "-q", "--no-write-fetch-head", "--refmap=", "origin", f"+refs/heads/{trunk}:refs/bark-build-cache/{trunk}")
    if git(rpath, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0: raise BcRefused(f"the agent clone has no {sha[:12]} (fetch rc={f.returncode})")
    def clear(): git(rpath, "worktree", "remove", "--force", wt); as_agent(["rm", "-rf", "--", wt], 300); git(rpath, "worktree", "prune")
    bc_sudo("install", "-d", "-m", "700", "-o", AGENT_USER, "-g", AGENT_USER, "--", tdir)
    clear(); plan = BcPlan(); stage = None
    try:
        git(rpath, "worktree", "add", "-q", "--detach", wt, sha, check=True)
        if bc_cfg()["enabled"]: plan = bc_plan(repo, wt, node, BC_INSTALL, build, seed=False)
        for cmd in (plan.install(BC_INSTALL), build):
            rc, o, e = bc_run_step(uid, cmd, timeout, **plan.kw())
            if rc != 0: raise BcRefused(f"`{cmd[:80]}` failed rc={rc}: {scrub(' '.join((e + ' ' + o).split())[-300:])}")   # tsc writes its errors to stdout, npm its notices to stderr
        for d in (f"{root}/seeds/{repo}", f"{root}/seeds/{repo}/{sha}"): bc_sudo("install", "-d", "-m", "755", "-o", "root", "-g", "root", "--", d)
        stage = _bc_stage(f"{root}/seeds/{repo}"); entry = f"{stage}/entry"; os.mkdir(entry, 0o755)
        rc, _, e = bc_run_step(uid, BC_SEED_PACK, timeout, out=f"{stage}/raw.tar", **plan.kw())
        if rc != 0: raise BcRefused(f"packing the build output failed rc={rc}: {scrub(' '.join(e.split())[-300:])}")
        st = git(wt, "status", "--porcelain", "--untracked-files=normal")
        if st.returncode != 0 or st.stdout.strip() or git(wt, "rev-parse", "HEAD").stdout.strip() != sha: raise BcRefused("the build changed the tree")
        try: n = bc_seed_tar(f"{stage}/raw.tar", f"{entry}/seed.tar", skip)
        except tarfile.TarError as e: raise BcRefused(f"the build output is no tar: {str(e)[:120]}") from None
        _bc_json(f"{entry}/manifest.json", {"schema": 1, "repo": repo, "sha": sha, "node": node, "lock_sha256": tree["lock_sha256"], "build": build,
                                            "tar_sha256": bc_file_sha256(f"{entry}/seed.tar"), "files": n, "built": _bc_now()})
        _bc_publish(entry, final); return "built", final
    finally:
        plan.close(); clear()
        if stage: bc_sudo("rm", "-rf", "--", stage)
def bc_prune(root, repo, keep, seed_keep, current):
    """Remove all but the newest `keep` golden entries and `seed_keep` seeds of the repo (newest by manifest.json, which a refresh touches while
    the trunk uses it). Never one in `current`, never one a run is using. Returns the removed paths."""
    gone = []
    for top, rx, seeds, keep in ((f"{root}/node_modules", re.compile(r"[0-9a-f]{64}-node\d{1,3}"), False, keep), (f"{root}/seeds/{repo}", BC_SHA_RE, True, seed_keep)):
        def entries(n): return [f"{top}/{n}/{s}" for s in _bc_children(f"{top}/{n}", re.compile(r"node\d{1,3}"))] if seeds else [f"{top}/{n}"]
        def when(n): return max([_bc_mtime(f"{e}/manifest.json") for e in entries(n)] or [0])
        for n in sorted(_bc_children(top, rx), key=lambda n: (when(n), n), reverse=True)[keep:]:
            d = f"{top}/{n}"; used = entries(n)
            if any(path_inside(x, d) for x in current): continue
            fds = {}
            for u in used: fds.setdefault(hashlib.sha256(u.encode()).hexdigest()[:2], u)
            fds = [bc_hold(u, exclusive=True) for u in fds.values()]
            try:
                if None not in fds: bc_sudo("rm", "-rf", "--", d); gone.append(d)
            finally:
                for fd in fds:
                    if fd is not None: os.close(fd)
    return gone
def bc_refresh(repo, node, node_path, build=None, skip=()):
    """Bring the store up to date with the repo's trunk tip, as the runner's own checkout sees it (never the clone bark-agent can
    write). Works while build_cache.enabled is false, so the store can be warm before anything reads it. Returns (ok, lines)."""
    c = bc_cfg(); r = REPOS.get(repo) or {}; path, trunk, root = r.get("path"), r.get("trunk") or "main", c["root"]; out = []; ok = True; current = []
    if not path or not UNIT_REPO_RE.fullmatch(repo): return False, [f"{repo}: not a repo of repos.json"]
    if node is None: return False, [f"{repo}: node version not readable"]
    os.makedirs(P("state"), exist_ok=True); lock = open(P("state", "build-cache-refresh.lock"), "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: lock.close(); return True, [f"{repo}: another cache-refresh is running"]
    try:
        f = sh(["git", "-C", path, "fetch", "-q", "origin", f"+refs/heads/{trunk}:refs/remotes/origin/{trunk}"], timeout=300)
        if f.returncode != 0: raise BcRefused(f"git fetch origin {trunk} failed in {path}")
        sha = _bc_out(path, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{trunk}^{{commit}}").decode().strip()
        fault = bc_path_fault(os.path.dirname(root)) if os.path.isabs(root) else f"{root!r} is not an absolute path"
        if fault: raise BcRefused(fault)
        for d in (root, f"{root}/node_modules", f"{root}/seeds"): bc_sudo("install", "-d", "-m", "755", "-o", "root", "-g", "root", "--", d)
        fault = bc_path_fault(f"{root}/node_modules") or bc_path_fault(f"{root}/seeds")
        if fault: raise BcRefused(fault)
        for top in (f"{root}/node_modules", f"{root}/seeds/{repo}"):   # left by a refresh that died; this one holds the lock
            for n in _bc_children(top, re.compile(r"\.stage-[0-9a-f]{32}")): bc_sudo("rm", "-rf", "--", f"{top}/{n}")
        tree = bc_tree(path, sha); out.append(f"{repo}: trunk {sha}, package-lock.json sha256 {tree['lock_sha256']}, node {node}")
        jobs = [("node_modules", lambda: bc_build_golden(root, path, repo, sha, tree, node, node_path, c["timeout_s"]))]
        if c["seed"] and build: jobs.append(("seed", lambda: bc_build_seed(root, repo, trunk, sha, tree, node, build, c["timeout_s"], skip)))
        else: out.append("seed: not built: " + ("build_cache.seed is off" if build else f"verified_cache.repos has no build command for {repo}"))
        for what, job in jobs:
            t = time.time()
            try: how, d = job(); current.append(d); out.append(f"{what}: {how} in {time.time() - t:.0f} s: {d}")
            except (RuntimeError, OSError, subprocess.SubprocessError) as e: ok = False; out.append(f"{what}: not built, runs stay cold: {scrub(str(e)[:400])}")
        gone = bc_prune(root, repo, c["keep"], c["seed_keep"], current)
        if gone: out.append(f"removed {len(gone)} old: " + " ".join(gone))
    except (BcRefused, OSError, subprocess.SubprocessError) as e: ok = False; out.append(f"{repo}: {scrub(str(e)[:400])}")
    finally: lock.close()
    if not c["enabled"]: out.append("settings build_cache.enabled is not true: no unit reads the store yet")
    for x in out: log(f"cache-refresh: {x}")
    return ok, out
