#!/usr/bin/env python3
"""python check.py [-v] [FILE.py]        every router on the hand-written cases (default cases.py)
   python check.py --logs DIR|FILE...    every router on Bash commands from Claude Code transcripts; counts only
   ... --logs --show                     also the refused commands and why (they can contain private data)"""
import collections, json, pathlib, re, runpy, statistics, sys
sys.dont_write_bytecode = True
sys.stdout.reconfigure(encoding="utf-8")
from routers import MICROS, ROUTERS, WHY

def verdict(expected, got):
    return "right" if got == expected else "refused" if got == "refuse" else "WRONG"

def table(CASES, verbose):
    groups = list(dict.fromkeys(c[0] for c in CASES))
    print(f"{len(CASES)} cases. right / refused although a place was clear / WRONG place\n")
    print("| Router | " + " | ".join(groups) + " | all |\n" + "|---" * (len(groups) + 2) + "|")
    for name, f in ROUTERS.items():
        res = list(zip(CASES, f([(c[2], c[1]) for c in CASES])))
        cell = lambda g: " / ".join(str(sum(verdict(c[3], r) == v for c, r in res if g in (None, c[0]))) for v in ("right", "refused", "WRONG"))
        print(f"| {name} | " + " | ".join(map(cell, groups + [None])) + " |")
        if name == "parsed" or verbose:
            for (g, cwd, cmd, want), got in res:
                if got != want:
                    print(f"    want {want:6} got {got:6} [{cwd}] {cmd!r} {WHY.get((cmd, cwd), '') if name == 'parsed' else ''}")

def commands(paths):
    for f in (f for d in map(pathlib.Path, paths) for f in ([d] if d.is_file() else d.rglob("*.jsonl"))):
        cwd = "/home/dev/work"
        for line in f.open(encoding="utf-8", errors="replace"):
            try: m = json.loads(line)
            except ValueError: continue
            if not isinstance(m, dict): continue
            cwd = m.get("cwd") or cwd
            content = (m.get("message") or {}).get("content") if m.get("type") == "assistant" else None
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_use" and b.get("name") == "Bash" and b["input"].get("command"):
                    yield b["input"]["command"], cwd

def logs(paths, show):
    pairs = list(commands(paths))
    print(len(pairs), "commands")
    for r, f in ROUTERS.items():
        out = f(pairs)
        print(f"{r}: {dict(collections.Counter(out))}")
        if show and r == "parsed":
            for p, o in zip(pairs, out):
                if o in ("refuse", "split"): print(f"  {o}: {WHY[p]}\n    {p[0][:600]!r}")

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("-")]
    if "--logs" in sys.argv: logs(a, "--show" in sys.argv)
    else: table(runpy.run_path(a[0] if a else "cases.py")["CASES"], "-v" in sys.argv)
    if MICROS: print(f"parsed: median {statistics.median(MICROS)} µs, slowest {max(MICROS)} µs per command")
