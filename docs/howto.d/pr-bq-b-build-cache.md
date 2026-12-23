# PR-BQ-B: build cache for the setup and gate units (23 Dec 2026)

`npm ci` and `npm run build` ran from nothing in every `bqs-`, `bqv-verify-` and `bqv-baseline-` unit. With
`build_cache.enabled` true these units may take both from a store that only root can write. Code: `bqlib/build_cache.py`.
**It is off by default.** While it is off or missing, every command and every unit is the one from before. GitHub CI never reads it.

## What is stored

| Path under `/srv/bark-build-cache` | Key | Content |
|---|---|---|
| `node_modules/<lock sha256>-node<major>/` | sha256 of `package-lock.json`, node major | `node_modules/`, `npm-cache/`, `manifest.json` |
| `seeds/<repo>/<trunk sha>/node<major>/` | repo, trunk commit, node major | `seed.tar` (`dist/` and `*.tsbuildinfo`), `manifest.json` |

Only `bqueue cache-refresh` fills it, for the trunk tip of the runner's own checkout. There is no build on a miss: a miss is a cold run.
The refresh works while the setting is off, so the store can be warm first.

- `node_modules`: `npm ci --ignore-scripts` over the manifests alone, as the runner, in a private staging folder. It is refused when
  the lockfile or a workspace has an install or lifecycle script, a package from outside the npm registry, or a workspace with its own `node_modules`.
- seed: a cold build of the trunk commit in unit `bqv-seed-<repo>`, as `bark-agent`. The runner copies the unit's tar member by
  member: plain files in `dist/` or named `*.tsbuildinfo` only.
- Each entry is sealed, checked file by file, flushed and renamed into place. A reader sees all of it or nothing.

## Ownership and modes

| What | Owner | Mode |
|---|---|---|
| `/`, `/srv`, `/srv/bark-build-cache` and every folder down to an entry | `root:root` | no group or other write |
| Folders in an entry | `root:root` | `755` |
| Files in an entry | `root:root` | `644`, or `755` when executable |
| `.stage-*` during a refresh | the runner's user, then `root:root` | `700` |

`chown -hR root:root`, then `chmod -R a-st,u=rwX,go=rX`. root keeps its write bit, so a `cp -a` copy stays writable by its new
owner; the owner is what keeps `bark-agent` out. The store must not be under `/srv/bark-work`: `bark-agent` owns folders there and
could rename a parent. Each use checks the folder chain and `manifest.json` again, and a seed's sha256. An entry that fails is not used.

## What a unit gets

| Unit | `node_modules` | Seed |
|---|---|---|
| `bqv-verify-`, `bqv-baseline-` | mounted read-only at `/tmp/wt/node_modules` (`BindReadOnlyPaths`) | unpacked with `tar` into the worktree |
| `bqs-` | plain `cp -a` copy, because the item's agent writes there later | only when HEAD is the seed's commit |
| `bqa-`, `bqv-later-`, the stale-base trial | nothing | nothing |

- Workspace links (`node_modules/@bark/x -> ../../packages/x`) are relative, so under the mount they resolve to the unit's own
  `packages/`, not to the store.
- A write under the mount, `node_modules/.cache` included, fails with "Read-only file system".
- No hard link, reflink or tmpfs is used.

## When it falls back

- `npm ci` as before: a `package.json` or `package-lock.json` differs from the trunk's, a new workspace, no entry for the lockfile
  and node major, a tracked `node_modules`, `.npmrc` or `npm-shrinkwrap.json`, an entry that fails its checks. npm then
  starts from a private copy of the store's npm cache.
- `npm run build` from nothing: no seed of an ancestor trunk commit, or since that commit a file was deleted or renamed, or a
  `tsconfig*.json`, `package.json`, lockfile, `.gitignore` or `build.*` file changed. tsc never removes output of a deleted source.
- One cold run after a warm one, when install or build failed, the tree changed, or a step reported a read-only file system.
  Any other red check stands as it is.

The seed's files have a fixed old time. `tsc -b` then compares each source with its recorded hash. With real times it could skip a changed file.

`inputs.json` (runner check) and `exit-codes.json` (baseline) record under `build_cache` what was used and why anything was cold.

## Reuse by history

`vc_key` still has the commit in it. When a commit has no check of its own, `vc_history_key` may find a green one of another commit
id. All of these must be equal: repo, tree, base, node major, command, version, and for each commit of base..HEAD the message with its
trailers, author and committer, tree, parents, changed paths, modes and blob SHAs. Only commit ids and dates may differ.

- A changed subject or trailer, another commit order, a squash, or a secret added and then removed is a miss.
- A red result is never reused. Neither is any result when a message or a changed line names a commit of the range.
- Parents outside the range must be the same, so a rebase onto another trunk commit is normally a miss.
- The review note and `bqueue verified` name the commit the check ran on.
- `verified_cache.history_reuse` is true or false. Without it, reuse is on only while `build_cache.enabled` is true.

## Rollout on Netcup

1. Deploy with `build_cache.enabled` false. Nothing changes.
2. As `bark`, in the queue home: `python3 bqueue.py cache-refresh --repo BLOOM`. It must exit 0 and print the two entries.
3. Check the owner and modes. This must print nothing:
   `sudo find /srv/bark-build-cache \( ! -user root -o ! -group root -o \( ! -type l -perm /022 \) \) -print`
4. This must fail: `sudo -u bark-agent touch /srv/bark-build-cache/node_modules/x`
5. Set `build_cache.enabled` to true. `settings.json` is read again each loop; no restart is needed once the new code runs.
6. Look for `build cache BLOOM: node_modules golden ..., build seed ...` in the runner log, and `build_cache` in the next `inputs.json`.
7. Run `cache-refresh` from a timer as `bark`, for example every 15 minutes. With nothing new it does no build. Without it the seed
   grows old and a new lockfile stays cold.

Roll back: `build_cache.enabled` false. The next unit is cold. The store can stay, or be removed once no unit runs:
`sudo rm -rf /srv/bark-build-cache`. To drop results already published, raise `verified_cache.version`.
