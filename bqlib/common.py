"""bqlib/common.py: paths, queue columns and terminal states, and the flags every module shares.

Moved out of bqueue.py unchanged (queue-33); the module map and the layering rule are in docs/bqueue-modules.md."""
import os, datetime

HOME = os.environ.get("BQ_HOME", "/home/bark/code/bark-queue")
DRY = os.environ.get("BQ_DRY") == "1"
P = lambda *a: os.path.join(HOME, *a)
QUEUE_TSV, HELD_TSV = P("queue.tsv"), P("queue-held.tsv")
PROMPTS, STATE, LOGS, REVIEWS = P("prompts"), P("state"), P("logs"), P("reviews")
STOPFILE, PAUSEFILE = P("STOP"), P("state", "pause-until")
DRAINFILE = P("state", "drain-restart")   # P0: drain-then-restart sentinel; never the STOP file
def drain_requested():
    """True while state/drain-restart exists. Lives here so models.wait_pause can read it without importing scheduler."""
    return os.path.exists(DRAINFILE)
QUEUE_MD = os.environ.get("BQ_QUEUE_MD", "/home/bark/bark-context/QUEUE.md")
COLS = ["id", "repo", "base", "model", "prompt_file", "areas", "depends", "commit_subject", "title", "adopt", "kind"]
# queue-03 (research-12 F2): optional columns after `kind`. A row may stop after `kind`; a missing optional column reads as "-".
# review_model = a models.json key (or claude:<m> / opencode:<m>) added as an extra, first reviewer; it never replaces one (reviewers_for; HOWTO step 3).
OPT_COLS = ["review_model"]
TERMINAL_OK = {"done", "done-blocked"}
TERMINAL = TERMINAL_OK | {"failed", "no-changes"}
MD_BEGIN, MD_END = "<!-- bqueue:begin -->", "<!-- bqueue:end -->"

def now_s(): return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
ETHERSCAN_ENV = os.path.expanduser("~/.config/bark/etherscan.env")
_IS_RUNNER = [False]
