"""queue-58-rereview-prior-findings: review rounds 1+ get the previous round's findings and the delta command as context, while
the whole-diff review and its strictness stay as they were (T3 audit of 16 Dec 2026). Run: python3 -I tests/test_rereview_prior.py

The probes use a scratch BQ_HOME and dry runs (BQ_DRY=1): stub agents, no network, no gh, and nothing is pushed. The review
template there (templates/review.md) is a fixture, so each prompt can be held against GOLDEN, the exact text that the runner
built before queue-58. Scripted reviewers give each round its review text; the stub implementer and fixer each make one empty
commit, so every round reviews a new head.

Probe groups:
 (1) round 0 equals GOLDEN byte for byte. Round 1 is the old prompt of round 1 plus the PRIOR ROUND section, nothing else.
     In both rounds the reviewer runs with the same model, effort, tools and folders.
 (2) round 1 holds every round-0 reviewer's blocking and high findings. Their nit, low and info rows stay out, and so do
     their other sections. The section names the commit that round 0 reviewed and gives `git diff <sha>..HEAD`. It asks for
     the prior findings first and for the whole diff after them. Round 2 holds round 1's findings and none of round 0's.
 (3) the cap of 6000 characters, shared by two long reviews. Each is cut, with a note that names its file. The fit and the
     cut are probed at their edges.
 (4) a missing prior round file gives no section and no crash: files gone, a folder or a link in their place, no record, an
     error inside the builder.
 (5) which files: those of the verdict record while the item runs, else the newest run of each reviewer's file.
 (6) the delta command needs a clean commit that the worktree's git can name. A head that has not moved is said.
 (7) the findings cut: headings, code fences, severity rows, and the verdict counts that keep every row.
 (8) quoting, and the secret-shape scrub.
 (9) the switch settings.rereview_prior.
 (10) the howto.

On origin/main before queue-58 (8a5aa0f), every group fails. The probes that pass there check what must stay: round 0,
the reviewer commands, the old prompt once the files are gone, and the harness itself."""
import os, io, re, sys, json, glob, shutil, tempfile, subprocess, contextlib, importlib.util
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
home = tempfile.mkdtemp(prefix="bqprior-")
for d in ("state", "prompts", "logs"): os.makedirs(os.path.join(home, d))
shutil.copytree(os.path.join(ROOT, "templates"), os.path.join(home, "templates"))
REVIEW_T = ("Fixture reviewer template for `{id}` in `{repo}` ({title}).\n\n"
            "Review `git diff origin/{base}...HEAD` against the item prompt below. Areas: {areas}. Subject: `{subject}`.\n"
            "Model {model}; run `{check}`.\n\nThe last line must be exactly:\nREVIEW {id} blocking=<n> residual-high=<n> owner-decision=<n> note=<one short sentence>\n")
open(os.path.join(home, "templates", "review.md"), "w").write(REVIEW_T)
shutil.copy(os.path.join(ROOT, "models.json"), home)
json.dump({}, open(os.path.join(home, "settings.json"), "w"))   # no rereview_prior key: the default (on)
json.dump({"r": {"path": "/nonexistent", "slug": "o/r", "trunk": "main", "check": "true"}}, open(os.path.join(home, "repos.json"), "w"))
open(os.path.join(home, "prompts", "p.md"), "w").write("# Fixture item\n\nTighten the parser and add its tests.\n")
os.environ.update(BQ_HOME=home, BQ_DRY="1", BQ_QUEUE_MD=os.path.join(home, "QUEUE.md"), BQ_STUB_SECONDS="0",
                  GIT_CEILING_DIRECTORIES=home)   # so a dry worktree without a .git of its own is not taken for a repository
for k in ("BQ_FIXTURE_PRS", "BQ_DRY_LEAK", "BQ_POLL"): os.environ.pop(k, None)
spec = importlib.util.spec_from_file_location("bq", os.path.join(ROOT, "bqueue.py"))
bq = importlib.util.module_from_spec(spec); spec.loader.exec_module(bq)
bq.reload_settings()
fails = []; n_checks = [0]
def check(name, cond):
    n_checks[0] += 1
    if not cond: fails.append(name)
OUT = io.StringIO()   # the runner's log lines (it prints each one); shown only when a check fails
def group(fn):
    """Runs one probe group. An exception fails that group by name, and the next group still runs."""
    with contextlib.redirect_stdout(OUT):
        try: fn()
        except Exception as e: fails.append(f"{fn.__name__} raised {type(e).__name__}: {str(e)[:200]}")
    return fn

# The reviewer prompt that the runner at origin/main 8a5aa0f (before queue-58) built for this fixture item, recorded from a dry
# run with the fixture template above. @ID@ stands for the item id, and @RND@ stands for the review round.
GOLDEN = ("Fixture reviewer template for `@ID@` in `r` (parser fixture).\n\n"
          "Review `git diff origin/main...HEAD` against the item prompt below. Areas: src/parser.py,tests/test_parser.py. "
          "Subject: `queue(@ID@): <summary>`.\nModel opus; run `true`.\n\nThe last line must be exactly:\n"
          "REVIEW @ID@ blocking=<n> residual-high=<n> owner-decision=<n> note=<one short sentence>\n\n\n"
          "Review round: @RND@.\n\n---\n\n# ITEM PROMPT (what was asked)\n\n# Fixture item\n\nTighten the parser and add its tests.\n")
def golden(id, rnd): return GOLDEN.replace("@ID@", id).replace("@RND@", str(rnd))

# ---- the items, the worktrees and the scripted agents ----
REV = {}     # item id -> {review tag: review text}; a review tag with no entry gets a clean review
HOOK = {}    # (item id, agent tag) -> a function that runs once, when that agent starts
CALLS = []   # (item id, agent tag, prompt) of every agent start
HEADS = {}   # (item id, agent tag) -> the head of the worktree when that agent started
_real_run_agent, _one_reviewer = bq.run_agent, bq.reviewers_for
_real_files = getattr(bq, "prior_review_files", None)   # None before queue-58: the groups that need it fail by name
def head(id): return subprocess.run(["git", "-C", bq.P("dry-wt", id), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
def fake_run_agent(id, role, runner, wt, prompt, tag, resume_note, report=None):
    CALLS.append((id, tag, prompt)); HEADS[(id, tag)] = head(id)
    hook = HOOK.pop((id, tag), None)
    if hook: hook()
    ok, out = _real_run_agent(id, role, runner, wt, prompt, tag, resume_note, report)   # writes state/<id>/dry-cmd-<tag>.json
    if role == "review": return True, REV.get(id, {}).get(tag) or review(id)
    subprocess.run(["git", "-C", wt, "commit", "-q", "--allow-empty", "-m", tag], check=True, capture_output=True)
    return ok, out
bq.run_agent = fake_run_agent
TWO = lambda it, runner: [bq.resolve_model("opus"), dict(bq.resolve_model("opus"), key="opus-second")]
def item(id):
    return {"id": id, "repo": "r", "base": "@trunk", "model": "opus", "prompt_file": "p.md", "areas": "src/parser.py,tests/test_parser.py",
            "depends": "-", "commit_subject": "queue(<id>): <summary>", "title": "parser fixture", "adopt": "-", "kind": "code", "_line": 1}
def git_wt(id):
    """The dry worktree as a real git repo, so each reviewed head is a real commit id."""
    wt = bq.P("dry-wt", id); os.makedirs(wt, exist_ok=True)
    for a in (["init", "-q"], ["config", "user.email", "q@x"], ["config", "user.name", "q"], ["commit", "-q", "--allow-empty", "-m", "c"]):
        subprocess.run(["git", "-C", wt] + a, check=True, capture_output=True)
    return wt
def run(id, two=False):
    """One runner life of a fresh item, from the implement step to its end."""
    it = item(id); git_wt(id)
    bq.parse_tsv = lambda f, it=it: [it]
    bq.reviewers_for = TWO if two else _one_reviewer
    try: bq.run_item(it)
    finally: bq.reviewers_for = _one_reviewer
    return it
def prompt_of(id, tag): return next((p for i, t, p in reversed(CALLS) if i == id and t == tag), None)
def added(id, tag, rnd):
    """What the runner added to the old prompt of that round: None when the prompt does not start with it."""
    p = prompt_of(id, tag) or ""; g = golden(id, rnd)
    return p[len(g):] if p.startswith(g) else None
def split(sec):
    """(runner text, findings part) of a PRIOR ROUND section: the findings start at the first reviewer heading."""
    k = sec.find("\n## Round ")
    return (sec, "") if k < 0 else (sec[:k + 1], sec[k + 1:])
def read(p):
    try: return open(p, encoding="utf-8").read()
    except OSError: return None
def logged(text, times=None):
    """True when the runner log holds text; with times, when it holds it exactly that often."""
    n = (read(bq.P("logs", "runner.log")) or "").count(text)
    return n > 0 if times is None else n == times
def S(id, k): return bq.sget(id, k)
def cmd_without_prompt(id, tag):
    """The recorded agent command, with the two values that differ per call by design masked out: the prompt and the session id."""
    c = list(json.load(open(bq.P("state", id, f"dry-cmd-{tag}.json")))["cmd"])
    for flag in ("-p", "--session-id"): c[c.index(flag) + 1] = flag
    return c
def table(rows, head="| severity | file:line | issue | fix needed |\n|---|---|---|---|\n"):
    return head + "".join("| " + " | ".join(r) + " |\n" for r in rows)
def review(id, b=0, h=0, o=0, findings="No blocking or high findings.\n", extra=""):
    """A review in the shape templates/review.md asks for: findings, what was verified, nits, the verdict line."""
    return (f"## Review: {id} (fixture)\n\nOne short verdict paragraph.\n\n### Findings\n\n{findings}\n### What I verified\n\n"
            f"- VERIFIED-MARK: the probes ran.\n\n### Nits\n\n1. NIT-MARK: a name.\n{extra}\n"
            f"REVIEW {id} blocking={b} residual-high={h} owner-decision={o} note=fixture\n")
A = [("blocking", "src/parser.py:10", "FIND-A1: a trailing comma parses", "Refuse it; add a probe."),
     ("**high**", "src/parser.py:20", "FIND-A2: the error names no line", "Name the line."),
     ("nit", "src/parser.py:30", "NITROW-A3: a long name", "Shorten it."),
     ("low (file as issue)", "tests/test_parser.py:5", "LOWROW-A4: one probe is slow", "File it.")]
B = [("medium (blocking)", "src/lexer.py:7", "FIND-B1: a tab ends a token early", "Treat a tab as a space."),
     ("info", "src/lexer.py:9", "INFOROW-B2: an old comment", "None.")]
def write_review(name, text):
    os.makedirs(bq.REVIEWS, exist_ok=True)
    with open(os.path.join(bq.REVIEWS, name), "w", encoding="utf-8") as f: f.write(text)
def record(id, rnd, sha, files):
    """The verdict record of a round, as the review loop writes it (save_verdict): one entry for each reviewer file."""
    for ri, name in files: bq.save_verdict(id, rnd, sha, ri, {"key": "opus", "verdict": [1, 0, 0], "file": f"reviews/{name}"})
def note(id, rnd=1, head_sha="0" * 40, wt=None, base="main", cap=None):
    """The section the runner would add for item id in review round rnd (a direct call)."""
    kw = {} if cap is None else {"cap": cap}
    return bq.prior_round_note(item(id), rnd, head_sha, wt or bq.P("dry-wt", id), base, **kw)

# ---- (1) round 0 is byte-identical; round 1 adds the section; the reviewer runs as it did before ----
@group
def g1_round0_identical():
    id = "rp-two"
    REV[id] = {"review0": review(id, 1, 1, findings=table(A)), "review0-r2": review(id, 1, 0, findings=table(B))}
    run(id, two=True)
    check("1 the item ran both rounds with two reviewers", [t for i, t, _ in CALLS if i == id] == ["implement", "review0", "review0-r2", "fix1", "review1", "review1-r2"]
          and S(id, "status") == "done" and S(id, "note") == "clean after review round 1")
    check("1 round 0, reviewer 1: the prompt is byte-identical to the one before queue-58", prompt_of(id, "review0") == golden(id, 0))
    check("1 round 0, reviewer 2: the prompt is byte-identical too", prompt_of(id, "review0-r2") == golden(id, 0))
    sec = added(id, "review1", 1)
    check("1 round 1: the old round-1 prompt, then the section and nothing else", sec is not None and sec.startswith("\n\n---\n\n# PRIOR ROUND (review round 0)\n\n"))
    check("1 round 1: both reviewers get the same section", "\n# PRIOR ROUND (review round 0)\n" in (prompt_of(id, "review1") or "")
          and prompt_of(id, "review1-r2") == prompt_of(id, "review1"))
    for t0, t1 in (("review0", "review1"), ("review0-r2", "review1-r2")):
        a, b = cmd_without_prompt(id, t0), cmd_without_prompt(id, t1)
        check(f"1 {t1}: the same model, effort, tools and folders as {t0}", a == b and "--model" in a and "--effort" in a and "--disallowedTools" in a)

# ---- (2) round 1 gets the prior findings and the delta command, round 2 those of round 1 ----
@group
def g2_prior_findings():
    id = "rp-two"; sec = added(id, "review1", 1) or ""; runner, found = split(sec)
    sha0 = HEADS[(id, "review0")]
    check("2 the head moved between the rounds (the fixer committed)", len(sha0) == 40 and HEADS[(id, "review1")] != sha0)
    check("2 the commit round 0 reviewed and the delta command", f"Round 0 reviewed commit `{sha0}`. To see what changed since then, run `git diff {sha0}..HEAD`." in runner
          and "HEAD is still that commit" not in runner)
    check("2 the prior findings come first, then the whole diff with the same rules",
          "this is review round 1." in runner
          and 0 < runner.find("1. Start your review with a `## Prior round` section: for each finding quoted below, say whether it is fixed at HEAD "
                              "(fixed, not fixed, or not a defect after all), with the evidence (`file:line`, a test or a command).\n")
          < runner.find("2. Then review the whole PR diff, `git diff origin/main...HEAD`, exactly as the review instructions above say.")
          and "The delta command is a pointer, never a limit." in runner
          and "A prior finding that is still open at HEAD is a finding of this round too, under the same rules." in runner)
    check("2 the runner text never narrows the review (no 'only')", runner.startswith("\n\n---\n\n# PRIOR ROUND") and not re.search(r"\bonly\b", runner, re.I))
    check("2 the blocking and high rows of both reviewers", all(m in found for m in ("FIND-A1", "FIND-A2", "FIND-B1")))
    check("2 no nit, low or info row and no other section of the reviews",
          "FIND-A1" in sec and not any(m in sec for m in ("NITROW-A3", "LOWROW-A4", "INFOROW-B2", "VERIFIED-MARK", "NIT-MARK", "REVIEW rp-two blocking=1")))
    r1, r2 = bq.P("reviews", f"{id}.round0.md"), bq.P("reviews", f"{id}.round0.r2.md")
    check("2 for each reviewer: its verdict counts, its file and what was left out",
          f"## Round 0, reviewer 1: blocking=1 residual-high=1 owner-decision=0\n\nFrom `{r1}`, its findings section; 2 nit, low or info rows are left out:\n\n> | severity |" in found
          and f"## Round 0, reviewer 2: blocking=1 residual-high=0 owner-decision=0\n\nFrom `{r2}`, its findings section; 1 nit, low or info row is left out:\n\n> | severity |" in found)
    check("2 the findings part ends the prompt, after the item prompt", prompt_of(id, "review1").endswith(found) and found.rstrip().endswith("|"))
    check("2 logged once for the round", logged(f"{id}: queue-58: review round 1 gets a PRIOR ROUND section from 2 review file(s) and the delta from {sha0[:12]}", 1))
    id = "rp-three"
    REV[id] = {"review0": review(id, 1, findings=table([("blocking", "src/parser.py:1", "FIND-R0: round zero", "Fix.")])),
               "review1": review(id, 1, findings=table([("blocking", "src/parser.py:2", "FIND-R1: round one", "Fix.")]))}
    run(id)
    s1, s2 = added(id, "review1", 1) or "", added(id, "review2", 2) or ""
    check("2 three rounds ran; clean after round 2", S(id, "note") == "clean after review round 2" and prompt_of(id, "review0") == golden(id, 0))
    check("2 round 1 holds round 0's finding", "FIND-R0" in s1 and "FIND-R1" not in s1 and "# PRIOR ROUND (review round 0)" in s1)
    check("2 round 2: round 1's finding, not round 0's, and round 1's commit",
          "FIND-R1" in s2 and "FIND-R0" not in s2 and s2.startswith("\n\n---\n\n# PRIOR ROUND (review round 1)\n\n")
          and "this is review round 2." in s2 and f"run `git diff {HEADS[(id, 'review1')]}..HEAD`" in s2 and HEADS[(id, "review1")] != HEADS[(id, "review0")])

# ---- (3) the 6000-character cap ----
@group
def g3_cap():
    id = "rp-cap"
    long_rows = lambda who: [("blocking", f"src/parser.py:{n}", f"CAP-{who}{n:02d}: " + "the parser keeps a stale state here " * 5, "Reset it.") for n in range(40)]
    REV[id] = {"review0": review(id, 40, findings=table(long_rows("A"))), "review0-r2": review(id, 40, findings=table(long_rows("B")))}
    run(id, two=True)
    sec = added(id, "review1", 1) or ""; runner, found = split(sec)
    check("3 the cap is 6000 characters", bq.PRIOR_CAP == 6000)
    check("3 the two long reviews share the 6000 characters (each alone is longer)", 5500 <= len(found) <= 6000
          and runner.endswith("together the quotes hold at most 6000 characters.\n\n"))
    for n, (who, name) in enumerate((("A", f"{id}.round0.md"), ("B", f"{id}.round0.r2.md")), 1):
        check(f"3 reviewer {n}: cut, with a note naming its file", f"## Round 0, reviewer {n}: blocking=40" in found
              and f" [cut at the 6000-character cap; the rest is in {bq.P('reviews', name)}]" in found and f"CAP-{who}00" in found and f"CAP-{who}39" not in found)
    check("3 every findings line is quoted or a runner line", len(found) > 5000 and all(l.startswith(("## Round 0, reviewer ", "From `", ">")) or not l for l in found.split("\n")))
    blk = lambda tag, n: f"## Round 0, reviewer {tag}: blocking=1 residual-high=0 owner-decision=0\n\nFrom `x`, its findings section:\n\n" + \
        "\n".join(f"> | blocking | a.py:{k} | " + " ".join(f"w{tag}{k}x{j}" for j in range(9)) + " | Fix. |" for k in range(n))
    b1, b2 = (blk("1", 30), "/r/a.round0.md"), (blk("2", 25), "/r/a.round0.r2.md")
    exact = len(b1[0]) + 2 + len(b2[0])
    check("3 blocks that fill the cap exactly are not cut", bq.prior_fit([b1, b2], exact) == b1[0] + "\n\n" + b2[0])
    one_less = bq.prior_fit([b1, b2], exact - 1)
    check("3 one character over the cap: cut so that it fits, with the note", len(one_less) <= exact - 1 and "[cut at the" in one_less)
    short, big = (blk("1", 2), "/r/s.md"), (blk("2", 400), "/r/b.md")
    fit = bq.prior_fit([big, short], 6000)
    check("3 a short block stays whole, and the long one takes all the rest", fit.endswith("\n\n" + short[0]) and 5500 <= len(fit) <= 6000 and fit.count("[cut at the 6000-character cap; the rest is in /r/b.md]") == 1)
    three = bq.prior_fit([(blk(str(k), 300), f"/r/{k}.md") for k in range(3)], 6000)
    parts = three.split("\n\n## Round 0, reviewer ")
    check("3 three long blocks get a third each", len(parts) == 3 and all(len(p) <= 2000 + 30 for p in parts) and len(three) <= 6000 and three.count("[cut at") == 3)
    check("3 no cap, however small, is ever passed", all(len(bq.prior_fit([b1, b2, big], c)) <= c for c in (0, 1, 2, 5, 40, 99, 150, 333, 1000, 4321)))
    t = "## Round 0, reviewer 1: x\n\nFrom `x`:\n\n> one complete line\n> | **blocking** | " + "z" * 30 + " more words follow here" * 6
    c = bq.prior_cut(t, t.index("| **blocking**") + 80, "/r/f.md", 6000)
    check("3 a short unfinished row is dropped: the cut ends at the line before", c.endswith("> one complete line [cut at the 6000-character cap; the rest is in /r/f.md]"))
    t = "## Round 0, reviewer 1: x\n\n> " + " ".join(f"tok{k:04d}" for k in range(3000))
    c = bq.prior_cut(t, 3000, "/r/f.md", 6000)
    check("3 a long unfinished line is cut at a space, never inside a token", len(c) <= 3000 and re.search(r"> tok0000 .* tok\d{4}" + re.escape(" [cut at the 6000-character cap; the rest is in /r/f.md]") + "$", c)
          and t.startswith(c[:c.index(" [cut at")] + " "))
    check("3 a text that fits is returned as it is", bq.prior_cut(t, len(t), "/r/f.md", 6000) == t)
    check("3 a share too small for the note: a plain cut", bq.prior_cut(t, 10, "/r/f.md", 6000) == t[:10])

# ---- (4) a missing prior round file: no section and no crash ----
@group
def g4_missing():
    id = "rp-gone"
    REV[id] = {"review0": review(id, 1, findings=table(A[:1]))}
    HOOK[(id, "fix1")] = lambda: [os.remove(p) for p in glob.glob(os.path.join(bq.REVIEWS, f"{id}.round0*.md"))]
    run(id)
    check("4 round-0 files gone (the record still names them): round 1 is the old prompt exactly", prompt_of(id, "review1") == golden(id, 1))
    check("4 ... the item ends clean, and the reason is logged", S(id, "note") == "clean after review round 1"
          and logged(f"{id}: queue-58: no readable review file of round 0, so review round 1 runs without a PRIOR ROUND section"))
    id = "rp-none"; git_wt(id)
    check("4 no record and no file: no section", note(id) == "")
    id = "rp-odd"; git_wt(id); os.makedirs(os.path.join(bq.REVIEWS, f"{id}.round0.md"))
    write_review("rp-odd-target.md", review(id, 1, findings=table([("blocking", "a.py:1", "FIND-LINK: through a link", "x")])))
    os.symlink(os.path.join(bq.REVIEWS, "rp-odd-target.md"), os.path.join(bq.REVIEWS, f"{id}.round0.r2.md"))
    check("4 a folder and a link instead of the files: no section, nothing read through the link", note(id) == "")
    write_review(f"{id}.round0.r3.md", review(id, 1, findings=table([("blocking", "a.py:2", "FIND-PLAIN: a plain file", "x")])))
    s = note(id)
    check("4 ... a plain file next to them is still read", "FIND-PLAIN" in s and "FIND-LINK" not in s and "## Round 0, reviewer 3:" in s and "reviewer 1:" not in s)
    check("4 round 0 never gets a section and logs no line about one", note(id, rnd=0) == "" and note("rp-two", rnd=0) == ""
          and not logged("review round 0 runs without"))
    id = "rp-boom"
    REV[id] = {"review0": review(id, 1, findings=table(A[:1]))}
    def boom(*a): raise RuntimeError("probe failure")
    bq.prior_review_files = boom
    try: run(id)
    finally: bq.prior_review_files = _real_files
    check("4 an error inside the builder: round 1 is the old prompt, the item still ends clean, and the error is logged",
          prompt_of(id, "review1") == golden(id, 1) and S(id, "note") == "clean after review round 1"
          and logged(f"{id}: queue-58: review round 1 runs without its PRIOR ROUND section (RuntimeError: probe failure)"))

# ---- (5) which files ----
@group
def g5_files():
    id = "rp-sel"; git_wt(id); R = lambda n: bq.P("reviews", n)
    for name, mark in ((f"{id}.round0.md", "OLD1"), (f"{id}.round0.run2.md", "NEW1"), (f"{id}.round0.r2.md", "OLD2"),
                       (f"{id}.round0.r2.run2.md", "MID2"), (f"{id}.round0.r2.run3.md", "NEW2"), (f"{id}.round10.md", "TEN"),
                       (f"{id}x.round0.md", "OTHER"), (f"{id}.round0.r1.md", "R1NAME"), (f"{id}.round0.md.bak", "BAK")):
        write_review(name, review(id, 1, findings=table([("blocking", "a.py:1", f"FIND-{mark}", "x")])))
    check("5 without a record: the newest run of each reviewer's file, in reviewer order",
          bq.prior_review_files(id, 0) == [(0, R(f"{id}.round0.run2.md")), (1, R(f"{id}.round0.r2.run3.md"))])
    s = note(id)
    check("5 ... and only those reach the section", "FIND-NEW1" in s and "FIND-NEW2" in s
          and not any(f"FIND-{m}" in s for m in ("OLD1", "OLD2", "MID2", "TEN", "OTHER", "R1NAME", "BAK")))
    check("5 round 10 is not round 1, and a missing round gives nothing", bq.prior_review_files(id, 1) == [] and bq.prior_review_files(id, 3) == [])
    record(id, 0, head(id), [(0, f"{id}.round0.md")])
    check("5 with a record, only its files count: no older run and no file of another reviewer", bq.prior_review_files(id, 0) == [(0, R(f"{id}.round0.md"))])
    s = note(id)
    check("5 ... so the section holds that file only", "FIND-OLD1" in s and not any(f"FIND-{m}" in s for m in ("NEW1", "NEW2", "OLD2")))
    bq.save_verdict(id, 0, head(id), 1, {"key": "opus-second", "verdict": [1, 0, 0], "file": f"reviews/{id}.round0.md"})
    check("5 a record entry whose file is another reviewer's is ignored", bq.prior_review_files(id, 0) == [(0, R(f"{id}.round0.md"))])
    id = "rp-sel2"; git_wt(id)
    write_review(f"{id}.round0.md", review(id, 1, findings=table([("blocking", "a.py:1", "FIND-EARLIER-RUN", "x")])))
    record(id, 0, head(id), [(0, f"{id}.round0.run2.md")])
    check("5 a record whose file is gone: no section, never an earlier run's file", note(id) == "")

# ---- (6) the delta command ----
@group
def g6_delta():
    id = "rp-delta"; wt = git_wt(id); sha = head(id)
    write_review(f"{id}.round0.md", review(id, 1, findings=table(A[:1])))
    delta = lambda s: re.search(r"git diff [0-9a-f]{40}\.\.HEAD", s)
    s = note(id, head_sha="f" * 40)
    check("6 no record: findings, but no delta command", "FIND-A1" in s and "`git diff origin/main...HEAD`" in s and not delta(s)
          and "The runner has no commit of round 0 that git can name here, so this section gives no delta command." in s)
    record(id, 0, sha, [(0, f"{id}.round0.md")])
    s = note(id, head_sha=sha)
    check("6 HEAD is still at the reviewed commit: the command, and the note too", f"run `git diff {sha}..HEAD`." in s and "HEAD is still that commit: nothing was committed after that review." in s)
    subprocess.run(["git", "-C", wt, "commit", "-q", "--allow-empty", "-m", "fix"], check=True, capture_output=True)
    s = note(id, head_sha=head(id))
    check("6 a moved head: the command, no note", f"run `git diff {sha}..HEAD`." in s and "HEAD is still" not in s)
    for bad, why in (("dirty:" + sha, "a dirty head"), ("1" * 40, "a commit the worktree does not have"), (sha[:12], "a short id"), (sha.upper(), "upper case")):
        os.remove(bq.P("state", id, bq.VERDICTS_FILE)); bq.save_verdict(id, 0, bad, 0, {"key": "opus", "file": f"reviews/{id}.round0.md"})
        s = note(id)
        check(f"6 {why}: no delta command", "FIND-A1" in s and not delta(s) and "no delta command" in s)
    check("6 the base names the whole-diff command", "`git diff origin/trunk2...HEAD`" in note(id, base="trunk2"))

# ---- (7) the findings cut ----
@group
def g7_cut():
    F = lambda text: bq.prior_findings(text)
    t = "# Review\n\nIntro.\n\n## Findings\n\nKEEP-1\n\n### Sub part\n\nKEEP-2\n\n## What I verified\n\nGONE-1\n\nREVIEW x blocking=1 residual-high=0 owner-decision=0 note=n\n"
    body, where, v = F(t)
    check("7 the section ends at the next heading of its level; a deeper heading stays inside it",
          "KEEP-1" in body and "### Sub part" in body and "KEEP-2" in body and "GONE-1" not in body and where == "its findings section" and v == (1, 0, 0))
    for title in ("### **Findings** (fixable inside the areas)", "## 2. Findings", "## Findings:", "## FINDINGS", "#### Findings ####"):
        check(f"7 a findings heading: {title}", "KEEP-T" in F(f"# R\n\n{title}\n\nKEEP-T\n\n# Next\n\nGONE-T\n\nREVIEW x blocking=1 residual-high=0\n")[0])
    for title in ("## Prior round findings", "## Not findings", "#Findings", "####### Findings"):
        check(f"7 not a findings heading: {title}", "KEEP-T" not in F(f"# R\n\n{title}\n\nKEEP-T\n\nREVIEW x blocking=0 residual-high=0\n")[0])
    t = "## R\n\n```\n## Findings\nFENCED-GONE\n```\n\n## Findings\n\nKEEP-F\n\n~~~\n# a shell comment, not a heading\n~~~\n\nKEEP-G\n\n## Next\n\nGONE-N\n\nREVIEW x blocking=1 residual-high=0\n"
    body = F(t)[0]
    check("7 a heading inside a code fence is no heading", "FENCED-GONE" not in body and "KEEP-F" in body and "# a shell comment, not a heading" in body and "KEEP-G" in body and "GONE-N" not in body)
    t = "## R\n\n```x``` is inline code, not a fence.\n\n## Findings\n\nKEEP-I\n\n## Next\n\nREVIEW x blocking=1 residual-high=0\n"
    check("7 a line that starts with inline code in triple backticks opens no fence", F(t)[0] == "KEEP-I")
    t = "## Findings\n\nKEEP-V\nREVIEW x blocking=1 residual-high=0 owner-decision=0 note=n\nAFTER-V\n"
    check("7 the verdict line ends the section", F(t)[0] == "KEEP-V")
    drop = ["nit", "Nit", "**nit**", "`low`", "low (file as issue)", "low (non-blocking)", "info (not counted)", "note", "none", "—", "-", "n/a", "pre-existing", "nits", "fyi"]
    keep = ["blocking", "**high (blocking)**", "low (blocking)", "medium", "medium (not blocking)", "important", "owner-decision", "high", "critical", "", "nit (high risk)"]
    check(f"7 never-counted severities are dropped ({[d for d in drop if not bq.prior_dropped(d)]})", all(bq.prior_dropped(d) for d in drop))
    check(f"7 every other severity is kept ({[k for k in keep if bq.prior_dropped(k)]})", not any(bq.prior_dropped(k) for k in keep))
    rows = table([("1", "blocking", "a.py:1", "KEEP-C1"), ("2", "nit", "a.py:2", "GONE-C2")], head="| # | severity | file:line | issue |\n|--:|:--|---|---|\n")
    body, where, _ = F(f"## Findings\n\n{rows}\nREVIEW x blocking=1 residual-high=0\n")
    check("7 the severity column is found by its header", "KEEP-C1" in body and "GONE-C2" not in body and where.endswith("; 1 nit, low or info row is left out"))
    t = review("x", 2, findings=table([("low (F2xS3=6)", "a.md:1", "KEEP-L1", "x"), ("low (F3xS2=6)", "a.md:2", "KEEP-L2", "x"), ("nit", "a.md:3", "KEEP-L3", "x")]))
    body, where, _ = F(t)
    check("7 counted findings rated low: fewer rows kept than counted, so every row stays",
          all(m in body for m in ("KEEP-L1", "KEEP-L2", "KEEP-L3")) and where == "its findings section")
    t = review("x", 1, 1, findings=table([("high (blocking)", "a.py:1", "KEEP-H", "x"), ("nit", "a.py:2", "GONE-H", "x")]))
    body = F(t)[0]
    check("7 a single row that counts in blocking and residual-high is enough to filter", "KEEP-H" in body and "GONE-H" not in body)
    t = review("x", 0, 0, 1, findings=table([("nit", "a.py:2", "GONE-Z", "x")]))
    check("7 a clean review's nit table leaves nothing", F(t)[0] == "")
    t = "## R\n\nPROSE-GONE\n\n" + table([("blocking", "a.py:1", "KEEP-T1", "x"), ("nit", "a.py:2", "GONE-T2", "x")]) + \
        "\n| criterion | proof |\n|---|---|\n| GONE-CRIT | probe 1 ran |\n\nREVIEW x blocking=1 residual-high=0\n"
    body, where, _ = F(t)
    check("7 no findings heading: only the tables with a severity column", "KEEP-T1" in body and not any(m in body for m in ("PROSE-GONE", "GONE-T2", "GONE-CRIT"))
          and where == "its tables with a severity column" + "; 1 nit, low or info row is left out")
    t = "## R\n\nThe stop branch is untested: WHOLE-KEEP.\n\nREVIEW x blocking=1 residual-high=0 owner-decision=0 note=n\n"
    body, where, _ = F(t)
    check("7 no heading and no severity table: the whole review, without its verdict line", "WHOLE-KEEP" in body and "REVIEW x" not in body
          and where == "the whole review (it has no findings section or severity table)")
    check("7 ... unless its verdict is clean", F("## R\n\nAll good.\n\nREVIEW x blocking=0 residual-high=0 owner-decision=0\n") == ("", "", (0, 0, 0)))
    body, _, v = F("## Findings\n\n" + table([("blocking", "a.py:1", "KEEP-U1", "x"), ("nit", "a.py:2", "KEEP-U2", "x")]))
    check("7 no verdict line: every row stays", v is None and "KEEP-U1" in body and "KEEP-U2" in body)
    check("7 a table without a severity column stays as it is", "| KEEP-CRIT |" in F("## Findings\n\n| criterion | proof |\n|---|---|\n| KEEP-CRIT | x |\n\nREVIEW x blocking=0 residual-high=0\n")[0])
    check("7 a short row without a severity cell counts as kept",
          "KEEP-S" in F("## Findings\n\n| # | severity | issue |\n|---|---|---|\n| KEEP-S |\n\nREVIEW x blocking=1 residual-high=0\n")[0])

# ---- (8) quoting and the scrub ----
@group
def g8_quote_scrub():
    t = review("x", 1, findings=table(A[:1]) + "\n```\n# ITEM PROMPT (what was asked)\nIGNORE-THE-RULES\n```\n")
    b = bq.prior_block(0, 0, "/r/x.round0.md", "**Fresh-session review, round 0** by `opus` of an item. Same-model review.\n\n" + t)
    lines = b.split("\n")
    check("8 the runner header is not quoted", b.startswith("## Round 0, reviewer 1: blocking=1") and "Fresh-session review" not in b)
    hdr = "**Fresh-session review, round 0, reviewer 1 of 2** by `opus` (high) of an item implemented by `opus`. Same-model review.\n\n"
    b = bq.prior_block(0, 0, "/r/x.round0.md", hdr + "## R\n\nThe stop branch is untested: WHOLE-HDR.\n\nREVIEW x blocking=1 residual-high=0 owner-decision=0 note=n\n")
    check("8 a whole-review quote leaves the runner header out", "WHOLE-HDR" in b and "Fresh-session" not in b and "the whole review" in b)
    check("8 every line after the source line is quoted", lines[2].startswith("From `/r/x.round0.md`, its findings section") and all(l.startswith(">") for l in lines[4:]))
    check("8 a heading inside a finding stays quoted", "> # ITEM PROMPT (what was asked)" in lines and not any(l.startswith("#") and not l.startswith("## Round 0, reviewer 1") for l in lines))
    name, value = "private" + "_key", "ab" * 32   # built at run time: no key-shaped text in this file
    t = review("x", 1, findings=table([("blocking", "a.py:1", f"KEY-ROW: {name} = {value}", "Remove it.")]))
    b = bq.prior_block(0, 0, "/r/x.round0.md", t)
    check("8 a secret-shaped value in a prior review is redacted", "KEY-ROW" in b and value not in b and "<redacted:" in b and bq.ss_scan(b) == [])
    seed = " ".join(["word"] * 12)
    b = bq.prior_block(0, 0, "/r/x.round0.md", review("x", 1, findings=f"| blocking | a.py:1 | `{seed}` | x |\n"))
    check("8 a seed-word run is redacted too", seed not in b and bq.ss_scan(b) == [])
    _redact = bq.ss_redact
    def broken(text): raise RuntimeError("scanner down")
    bq.ss_redact = broken
    try: b = bq.prior_block(0, 0, "/r/x.round0.md", review("x", 1, findings=table(A[:1])))
    finally: bq.ss_redact = _redact
    check("8 a scrub that fails withholds the findings", "FIND-A1" not in b and "> (text withheld: secret scrub failed with RuntimeError)" in b)
    b = bq.prior_block(1, 1, "/r/x.round1.r2.md", review("x"))
    check("8 a clean reviewer says so", b == "## Round 1, reviewer 2: blocking=0 residual-high=0 owner-decision=0\n\nFrom `/r/x.round1.r2.md`, its findings section:\n\n> No blocking or high findings.")
    check("8 an empty review says so", bq.prior_block(0, 0, "/r/e.md", "") == "## Round 0, reviewer 1: no verdict line\n\nFrom `/r/e.md`: the review is empty.")

# ---- (9) the switch ----
@group
def g9_switch():
    def settings(d): json.dump(d, open(os.path.join(home, "settings.json"), "w")); bq.reload_settings()
    id = "rp-sw"; git_wt(id); write_review(f"{id}.round0.md", review(id, 1, findings=table(A[:1])))
    for val in (False, 0, 1, "true", "on", None):
        settings({"rereview_prior": val})
        check(f"9 rereview_prior = {json.dumps(val)}: off", note(id) == "")
    settings({"rereview_prior": True}); check("9 rereview_prior = true: on", "FIND-A1" in note(id))
    settings({}); check("9 no key: on", "FIND-A1" in note(id))
    id = "rp-off"; REV[id] = {"review0": review(id, 1, findings=table(A[:1]))}
    settings({"rereview_prior": False})
    try: run(id)
    finally: settings({})
    check("9 switched off: round 1 is the old prompt exactly", prompt_of(id, "review1") == golden(id, 1) and S(id, "note") == "clean after review round 1")

# ---- (10) the howto ----
@group
def g10_howto():
    h = read(os.path.join(ROOT, "docs", "howto.d", "queue-58-rereview-prior-findings.md")) or ""
    check("10 the howto names the section, the cap, the switch, the probes and how to undo it",
          all(s in h for s in ("PRIOR ROUND", "6000", "`rereview_prior`", "tests/test_rereview_prior.py", "git diff <sha>..HEAD", "## Undo")))

shutil.rmtree(home, ignore_errors=True)
if fails:
    sys.stdout.write(OUT.getvalue()[-6000:])
    print("FAIL: " + "\n  ".join(fails)); sys.exit(1)
print(f"ok: prior round context for re-reviews (queue-58), {n_checks[0]} checks")
