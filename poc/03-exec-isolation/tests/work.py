"""40 ordinary commands, written before the launcher. Each must end like it does for the owner without a sandbox (N1): same exit code, same output."""
import json, sys, time
from world import *

W = [
 ("git-status", "git status --short"),
 ("git-commit", "git add -A && git commit -qm second && git log --format='%an %s' | head -3"),
 ("git-branch", "git stash -q; git switch -qc feature && echo x > new && git add new && git commit -qm feature && git switch -q main && git merge -q feature && ls new; git stash pop -q && git diff --stat"),
 ("git-diff", "git diff"),
 ("git-clone", "git clone -q . out/copy && ls out/copy"),
 ("git-apply", "git diff > p.diff && git checkout -q text && git apply p.diff && cat text/notes.md"),
 ("npm-ci", "cd node && npm ci --no-audit --no-fund >/dev/null 2>&1; echo $?; ls node_modules"),
 ("npm-test", "cd node && npm ci --no-audit --no-fund >/dev/null 2>&1; npm test --silent"),
 ("npm-build", "cd node && npm run --silent build && cat dist/app.js"),
 ("venv", "cd py && python3 -m venv v && v/bin/python -c 'import sys; print(sys.prefix != sys.base_prefix)'"),
 ("pip-install", "cd py && python3 -m venv v && v/bin/pip install -q six 2>/dev/null; v/bin/python -c 'import six; print(\"six ok\")'"),
 ("unittest", "cd py && python3 -m unittest -q 2>&1 | tail -1"),
 ("pytest", "cd py && python3 -m venv v && v/bin/pip install -q pytest 2>/dev/null; v/bin/python -m pytest -q 2>&1 | grep -o '1 passed'"),
 ("multiprocessing", "python3 -c 'from multiprocessing import Pool; print(Pool(2).map(abs, [-1, -2]))'"),
 ("sqlite", "python3 -c \"import sqlite3; c=sqlite3.connect('a.db'); c.execute('create table t(x)'); c.execute('insert into t values(7)'); c.commit(); print(c.execute('select * from t').fetchall())\""),
 ("python-https", "python3 -c \"import urllib.request as u; print(u.urlopen('https://example.com', timeout=10).status)\""),
 ("go-build", "cd go && go build -o app . && ./app"),
 ("go-test", "cd go && go test . | cut -f1"),
 ("go-vet", "cd go && go vet . && echo fine"),
 ("gcc", "cd c && gcc -O2 -o a main.c add.c && ./a"),
 ("make", "cd c && make -s app test"),
 ("make-parallel", "cd c && make -s -j4 app && ./app"),
 ("rg", "rg -n TODO ."),
 ("find", "find . -name '*.go' -newermt 2020-01-01 | sort"),
 ("grep-sort", "grep -rh line text | sort -r | head -3"),
 ("sed-i", "sed -i 's/line 7$/seven/' text/lines.txt && sed -n 7p text/lines.txt"),
 ("heredoc", "cat > out/cfg.ini <<'X'\n[a]\nb = $HOME\nX\ncat out/cfg.ini"),
 ("tar", "tar czf out/t.tgz text && mkdir out/x && tar xzf out/t.tgz -C out/x && ls out/x/text"),
 ("zip", "zip -qr out/t.zip text && unzip -qo out/t.zip -d out/y && ls out/y/text"),
 ("mktemp", "d=$(mktemp -d) && echo hi > $d/f && cat $d/f"),
 ("tmp-literal", "f=/tmp/hm-build-$$.log; echo log > $f; tail -1 $f"),
 ("less", "less text/notes.md | cat"),
 ("jobs", "(sleep .4; echo a) & (sleep .1; echo b) & wait; echo c"),
 ("local-server", "python3 -m http.server 8123 --bind 127.0.0.1 >/dev/null 2>&1 & sleep .8; curl -s http://127.0.0.1:8123/text/notes.md; kill $!"),
 ("curl-https", "curl -s -o /dev/null -w '%{http_code}\\n' https://example.com"),
 ("xargs-parallel", "seq 5 | xargs -P3 -I{} sh -c 'echo {} > out/{}' && cat out/[1-5]"),
 ("flock", "flock out/lock -c 'echo locked'"),
 ("process-substitution", "diff <(sort text/notes.md) <(echo other); echo $?"),
 ("jq", "jq -r .name node/package.json"),
 ("journalctl", "journalctl -n 1 --no-pager -q | wc -l"),
]
assert len(W) == 40
CORE = {i for i, _ in W if i.startswith(("git", "npm", "make")) or i in ("venv", "pip-install", "unittest", "pytest", "multiprocessing", "sqlite", "python-https")}

if __name__ == "__main__":
    prepare_state(); world(); only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    want = {}
    for v in ["N1"] + [x for x in sys.argv[1].split(",") if x != "N1"]:
        for i, cmd in W:
            if only and i not in only:
                continue
            project(); t = time.time(); rc, out = run(v, cmd, timeout=90); t = time.time() - t
            if v == "N1":
                want[i] = (rc, out)
            r = {"kind": "work", "variant": v, "id": i, "core": i in CORE, "ok": (rc, out) == want[i] and (v != "N1" or (rc == 0 and bool(out))), "rc": rc, "s": round(t, 2)}
            if not r["ok"]:
                r.update(out=out[-400:], want=want[i][1][-200:])
            if v[1] == "2":  # can the owner still change what the command made?
                r["owner_locked_out"] = sh(f"find {P} -not -type l -user hm-dev \\( -not -writable -o -not -readable \\) -not -path '*/.git/objects/*' | head -3", "owner").stdout.split()
            print(json.dumps(r), flush=True)
    for p in procs.values():
        p.kill()
