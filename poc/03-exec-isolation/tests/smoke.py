from world import *
prepare_state(); project(); mkdir(D); put(H + "/.bash_history", "x")
print(json.dumps(info()))
for v in ("L1", "L2", "W1", "W2"):
    a, who = argv(v, "true"); i = a.index("--", 5); print(v, "missing:", subprocess.run(a[:i] + ["-probe"], cwd=P, capture_output=True, text=True).stdout.strip())
for v in ("L1", "L2", "W1", "W2"):
    t = time.time(); print(v, run(v, "id -un; curl -s -m 8 -o /dev/null -w '%{http_code}\\n' https://example.com; python3 -c 'import socket;socket.socket(socket.AF_UNIX)' 2>&1 | tail -1", timeout=15), round(time.time() - t, 2))
    t = time.time(); run(v, "true"); print("   true:", round(time.time() - t, 3))
