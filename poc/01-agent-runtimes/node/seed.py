"""Creates the sample project, config and logs. Deterministic per node name."""
import os, random, subprocess, sys

node = sys.argv[1]
rnd = random.Random(node)

def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)

put("/srv/api/app/calc.py", "def total(items):\n    return sum(items)\n\n\ndef mean(items):\n    return total(items) / len(items)\n")
put("/srv/api/app/__init__.py", "")
put("/srv/api/test_calc.py",
    "import unittest\nfrom app.calc import mean, total\n\n\nclass T(unittest.TestCase):\n"
    "    def test_total(self):\n        self.assertEqual(total([1, 2]), 3)\n\n"
    "    def test_mean(self):\n        self.assertEqual(mean([2, 4]), 3)\n\n\n"
    "if __name__ == '__main__':\n    unittest.main()\n")
put("/srv/api/CLAUDE.md", f"# api on {node}\nMARKER-NESTED-CLAUDE-MD-{node}\n")
put("/srv/lb/lb.cfg", f"# {node}\nmaxconn {2000 if node == 'vm1' else 1000}\ntimeout connect 5s\n"
    f"timeout client {'30s' if node == 'vm1' else '60s'}\n")
levels = ["INFO"] * 20 + ["WARN"]
put("/srv/logs/app.log", "".join(
    f"2026-12-22T10:{i//60%60:02}:{i%60:02} {rnd.choice(levels)} req={rnd.randrange(10**6)}\n" for i in range(3000))
    + "2026-12-22T10:50:01 ERROR upstream timeout after 5s\n")
subprocess.run("cd /srv/api && git init -q && git add . && "
               "git -c user.name=poc -c user.email=poc@example.invalid commit -qm init", shell=True, check=True)
subprocess.run(["chown", "-R", "dev:dev", "/srv"], check=True)
