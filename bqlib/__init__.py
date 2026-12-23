"""The Bark queue runner, split by concern (queue-33). bqueue.py is the entry point; docs/bqueue-modules.md maps the modules.

Imports point downward only, in this layer order: common, settings, state, tsv, github, build_cache, overlap, models, refill, mainred, claude_cloud, agents, scheduler, auto_merge, status and cli."""
ORDER = ("common", "settings", "state", "tsv", "github", "build_cache", "overlap", "models", "refill", "mainred", "claude_cloud", "agents", "scheduler", "auto_merge", "status", "cli")
