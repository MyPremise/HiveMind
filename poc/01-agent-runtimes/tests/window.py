#!/usr/bin/env python3
"""How often does an edit on the node lose a line that another program appends at that moment?
Runs on a node, about 20 s: python3 - < tests/window.py. Calls the node helper's own save code."""
import re, subprocess, sys, time
src = open("/usr/local/bin/hm-node").read()
sys.argv = ["x"]
env = {}
exec(src[:src.index("\nreq = json.loads")], env)
P, SECS = "/tmp/window.txt", 8
def go(checked):
    open(P, "w").write("head=0\n")
    w = subprocess.Popen([sys.executable, "-c", f"""
import time
end, i = time.time() + {SECS}, 0
while time.time() < end:
    open("{P}", "a").write(f"line{{i}}\\n"); i += 1; time.sleep(0.002)
print(i)"""], stdout=subprocess.PIPE, text=True)
    n = again = 0
    while w.poll() is None:
        data, st = env["read"](P)
        new = data.replace(b"head=%d\n" % n, b"head=%d\n" % (n + 1))
        if checked:
            try:
                env["save"](P, new, st)
            except env["Changed"]:
                again += 1
                continue
        else:  # as before 2026-12-22 evening: no second look before the rename
            real_same, env["same"] = env["same"], lambda *a: True
            env["save"](P, new, st)
            env["same"] = real_same
        n += 1
        time.sleep(0.003)
    wrote = int(w.stdout.read())
    lost = wrote - len(set(re.findall(r"^line\d+$", open(P).read(), re.M)))
    print(f"{'with' if checked else 'without'} a second look: {n} edits, {wrote} lines appended, {lost} lost, {again} edits redone")
go(False); go(True)
