#!/usr/bin/env python3
"""Bark queue runner. Reads prompt items from queue.tsv, runs at most N at once, fresh-session
review, max 2 fix rounds, one DRAFT PR per item. Never merges, never pushes to trunk/main, never
generates new prompts. See HOWTO.md.

queue-33: this file is the entry point only. The code lives in the package bqlib/, one module per concern
(docs/bqueue-modules.md). A new runner item declares the bqlib/ module files it touches, not this file.

Pointers for the source checks in tests/ that still read this file (written before the split; tests/test_modules.py runs the same
checks on bqlib/*.py, where the code is):
- tests/test_bqueue.py: the runner loop, bqlib/status.py def _loop_once, calls trunk_baseline_tick() on every pass;
- tests/test_usage_pacing.py: bqlib/agents.py gives a Claude agent its nonce on stdin (run_cmd(..., stdin_text=nonce ...)), never in argv.

Every name of bqlib reads and writes through this module as it did when the runner was one file: `bqueue.sh = fake` (as the
tests do) rebinds sh in every bqlib module that uses it, and `bqueue.sh` reads the current binding."""
import os, sys, types, gc, importlib

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path: sys.path.insert(0, _HERE)   # python3 -I bqueue.py (the tests) leaves the script folder off sys.path
# Each load of this file gets its own fresh bqlib modules, as each load of the one-file runner got its own globals (a test that
# loads it twice compares the two).
for _k in [k for k in sys.modules if k == "bqlib" or k.startswith("bqlib.")]: del sys.modules[_k]
import bqlib
_MODS = tuple(importlib.import_module("bqlib." + m) for m in bqlib.ORDER)

class _Runner(types.ModuleType):
    """The module object of this file: reads fall through to bqlib, writes rebind the name in every bqlib module that has it."""
    def __getattr__(self, name):
        for m in _MODS:   # lowest module first: the one that defines the name
            if name in m.__dict__: return m.__dict__[name]
        raise AttributeError(f"module {self.__name__!r} has no attribute {name!r}")
    def __setattr__(self, name, value):
        hit = False
        for m in _MODS:
            if name in m.__dict__: setattr(m, name, value); hit = True
        if not hit: super().__setattr__(name, value)
    def __delattr__(self, name):
        hit = False
        for m in _MODS:
            if name in m.__dict__: delattr(m, name); hit = True
        if not hit: super().__delattr__(name)

def _this_module():
    m = sys.modules.get(__name__)
    if m is not None and m.__dict__ is globals(): return m
    # loaded with importlib.util.module_from_spec (the tests): the module is not in sys.modules, so find it by its globals
    return next(o for o in gc.get_referrers(globals()) if isinstance(o, types.ModuleType) and o.__dict__ is globals())
_this_module().__class__ = _Runner

if __name__ == "__main__": _MODS[-1].main()   # bqlib.cli.main
