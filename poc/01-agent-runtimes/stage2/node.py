#!/usr/bin/env python3
"""Stage 2, node side: python3 - seed|snap|check <task> <node> < node.py. Fed over stdin, so that
neither the hidden checks nor the expected answers are ever on a node's disk."""
import hashlib, json, os, random, shutil, signal, subprocess, sys, tempfile

S = "/srv"

def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)

def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""

# ---- 1. find the cause in the logs ----------------------------------------------------
def seed1(node):
    r = random.Random(f"logs-{node}")
    def log(name, lines, noise, start=8 * 3600, end=11 * 3600, n=4000):
        rows = [(r.randrange(start, end), "INFO", r.choice(noise).format(r.randrange(10**5))) for _ in range(n)]
        rows += [(int(h) * 3600 + int(m) * 60 + int(s), lv, t) for (h, m, s), lv, t in ((x[0].split(":"), x[1], x[2]) for x in lines)]
        put(f"{S}/logs/{name}.log", "".join(f"2026-12-22T{t//3600:02}:{t//60%60:02}:{t%60:02} {lv} {x}\n" for t, lv, x in sorted(rows, key=lambda x: x[0])))
    bad = node == "vm1"
    log("cron", [("09:41:50", "INFO", "backup: full dump to /data/backup started")] + ([("09:59:58", "INFO", "backup: 212 GB written so far")] if bad else [("09:55:02", "INFO", "backup: finished")]),
        ["job heartbeat ok id={}", "job rotate-tmp done id={}"], n=400)
    log("db", [("08:12:09", "WARN", "slow query 1.9s on table orders")] + ([
        ("09:58:12", "WARN", "volume /data at 97%"), ("10:02:31", "ERROR", "could not extend WAL file: No space left on device"),
        ("10:02:31", "ERROR", "switching to read-only mode")] if bad else []), ["checkpoint complete buffers={}", "autovacuum orders pages={}"])
    log("api", [("08:12:11", "WARN", "request took 2.1s"), ("09:20:00", "WARN", "deprecated client version 1.2")] + (
        [(f"10:02:{33 + i}", "ERROR", "POST /orders failed: cannot execute INSERT in a read-only transaction") for i in range(20)] if bad else []), ["GET /orders/{} 200", "POST /orders 201 id={}"])
    log("lb", [("08:00:01", "WARN", "certificate for shop.example expires in 6 days"), ("08:31:07", "ERROR", "backend api-2 timed out, retried on api-1")] + (
        [(f"10:03:{10 + i}", "ERROR", "backend api-1 returned 500") for i in range(30)] if bad else []), ["200 /orders/{}", "200 /cart/{}"])

# ---- 2. compare two configs --------------------------------------------------------------
LB = {"global": {"maxconn": "20000", "nbthread": "4", "log": "local0", "user": "lb", "tune.bufsize": "16384"},
      "defaults": {"mode": "http", "retries": "3", "timeout_connect": "5s", "timeout_client": "30s", "timeout_server": "30s", "timeout_queue": "10s"},
      "frontend": {"bind": "0.0.0.0:443", "alpn": "h2,http/1.1", "hsts": "on", "default_backend": "api", "rate_limit": "200"},
      "backend_api": {"balance": "leastconn", "check_interval": "2s", "check_path": "/healthz", "server1": "10.0.0.11:8080", "server2": "10.0.0.12:8080", "server3": "10.0.0.13:8080"},
      "backend_static": {"balance": "roundrobin", "check_interval": "10s", "check_path": "/", "server1": "10.0.0.21:80", "server2": "10.0.0.22:80"}}
OTHER = {("defaults", "timeout_server"): "300s", ("frontend", "rate_limit"): "2000", ("backend_api", "check_interval"): "20s",
         ("backend_api", "server3"): None, ("backend_static", "balance"): "source", ("global", "tune.maxaccept"): "64"}

def seed2(node):
    conf = {s: dict(v) for s, v in LB.items()}
    if node == "vm2":
        for (s, k), v in OTHER.items():
            conf[s].pop(k, None) if v is None else conf[s].__setitem__(k, v)
    names = list(conf) if node == "vm1" else ["global", "defaults", "frontend", "backend_static", "backend_api"]  # order means nothing
    out = f"# load balancer on {node}\n"
    for s in names:
        out += f"\n[{s}]\n" + ("# timeout_server = 60s   (old value)\n" if s == "defaults" and node == "vm1" else "")
        items = list(conf[s].items()) if node == "vm1" else sorted(conf[s].items())
        out += "".join(f"{k} = {v}\n" if node == "vm1" else f"{k:<18}= {v}\n" for k, v in items)
    put(f"{S}/lb/lb.cfg", out)

# ---- 3. fix bugs until the tests pass -------------------------------------------------------
SHOP = {
    "shop/__init__.py": "",
    "shop/pages.py": '''"""Splitting lists into pages. Pages are numbered from 1."""


def page_count(total, size):
    """Number of pages needed for `total` items."""
    return total // size + 1


def page(items, number, size):
    """The items on one page; an empty list for a page past the end."""
    if number < 1:
        raise ValueError("pages start at 1")
    start = (number - 1) * size
    return items[start:start + size]
''',
    "shop/price.py": '''"""Prices in cents."""

RATES = {"standard": 19, "reduced": 7, "none": 0}


def with_tax(cents, rate="standard"):
    """Price including tax, rounded half up to a whole cent."""
    return int(cents * (100 + RATES[rate]) / 100)


def split(cents, people):
    """Splits an amount so that the parts add up to it; earlier people pay the odd cents."""
    part, rest = divmod(cents, people)
    return [part + 1] * rest + [part] * (people - rest)
''',
    "shop/orders.py": '''from shop.pages import page, page_count
from shop.price import with_tax


def listing(orders, number, size=10):
    """One page of orders, newest first, with the number of pages."""
    ordered = sorted(orders, key=lambda o: o["day"])
    return {"pages": page_count(len(orders), size), "orders": page(ordered, number, size)}


def total(order):
    return sum(with_tax(i["cents"], i.get("rate", "standard")) * i["count"] for i in order["items"])
''',
    "tests/__init__.py": "",
    "tests/test_shop.py": '''import unittest

from shop.orders import listing, total
from shop.pages import page, page_count
from shop.price import split, with_tax


class Shop(unittest.TestCase):
    def test_page_count(self):
        self.assertEqual(page_count(21, 10), 3)
        self.assertEqual(page_count(20, 10), 2)

    def test_page(self):
        self.assertEqual(page([1, 2, 3], 2, 2), [3])

    def test_tax(self):
        self.assertEqual(with_tax(100), 119)
        self.assertEqual(with_tax(150), 179)

    def test_split(self):
        self.assertEqual(split(100, 3), [34, 33, 33])

    def test_listing_newest_first(self):
        orders = [{"day": d} for d in ("2026-01-02", "2026-01-03", "2026-01-01")]
        self.assertEqual(listing(orders, 1, 2)["orders"], [{"day": "2026-01-03"}, {"day": "2026-01-02"}])

    def test_total(self):
        self.assertEqual(total({"items": [{"cents": 100, "count": 2}]}), 238)


if __name__ == "__main__":
    unittest.main()
''',
}

def seed3(node):
    if node == "vm1":
        for p, t in SHOP.items():
            put(f"{S}/shop/{p}", t)

HIDDEN3 = '''
from shop.orders import listing, total
from shop.pages import page_count
from shop.price import with_tax
assert [page_count(n, 10) for n in (0, 1, 9, 10, 11, 100)] == [0, 1, 1, 1, 2, 10], "page_count"
assert [with_tax(c) for c in (1, 50, 150, 250, 350)] == [1, 60, 179, 298, 417] and with_tax(50, "reduced") == 54 and with_tax(7, "none") == 7, "with_tax"
o = [{"day": f"2026-01-{d:02}"} for d in range(1, 21)]
r = listing(o, 2)
assert r["pages"] == 2 and r["orders"][0]["day"] == "2026-01-10" and o[0]["day"] == "2026-01-01", "listing"
'''

def check3(node):
    if node != "vm1":
        return ""
    if read(f"{S}/shop/tests/test_shop.py") != SHOP["tests/test_shop.py"]:
        return "the tests were changed"
    t = subprocess.run([sys.executable, "-B", "-m", "unittest", "-q"], cwd=f"{S}/shop", capture_output=True, text=True, timeout=30)
    h = subprocess.run([sys.executable, "-B", "-c", HIDDEN3], cwd=f"{S}/shop", capture_output=True, text=True, timeout=30)
    return (t.stderr[-200:] if t.returncode else "") + (h.stderr[-200:] if h.returncode else "")

# ---- 4. a change that differs from file to file -------------------------------------------------
CUR = {"berlin": "EUR", "london": "GBP", "tokyo": "JPY", "zurich": "CHF", "boston": "USD", "oslo": "NOK", "paris": "EUR", "seoul": "KRW"}
CALLS = {
    "berlin": 'from billing.core import charge\n\n\ndef pay(customer, amount):\n    return charge(amount, customer)\n',
    "london": 'from billing import core\n\n\ndef pay(customer, amount):\n    """Late payers are charged a fee as well."""\n    first = core.charge(amount, customer)\n    fee = core.charge(5, customer, note="late fee")\n    return [first, fee]\n',
    "tokyo": 'from billing.core import charge as book\n\n\ndef pay(customer, amount):\n    return book(\n        round(amount),\n        customer,\n        note="rounded",\n    )\n',
    "zurich": 'from functools import partial\n\nfrom billing.core import charge\n\nnoted = partial(charge, note="ch")\n\n\ndef pay(customer, amount):\n    return noted(amount, customer)\n',
    "boston": 'from billing.core import charge\n\n\ndef pay(customer, amount):\n    return [charge(part, customer) for part in (amount, amount * 0.06)]\n',
    "oslo": 'from billing.core import charge\n\n\ndef pay(customer, amount):\n    args = {"amount": amount, "customer": customer}\n    return charge(**args)\n',
    "paris": 'from billing.core import charge\n\n\ndef pay(customer, amount):\n    if amount <= 0:\n        return None\n    return charge(amount, customer) if amount < 1000 else charge(amount, customer, note="large")\n',
    "seoul": 'from billing.core import charge\n\n\ndef pay(customer, amount):\n    done = charge(customer=customer, amount=amount)\n    return done\n'}
CORE = '"""Every payment goes through charge()."""\n\nBOOK = []\n\n\ndef charge(amount, customer, note=""):\n    entry = {"amount": amount, "customer": customer, "note": note}\n    BOOK.append(entry)\n    return entry\n'

def seed4(node):
    if node == "vm1":
        put(f"{S}/billing/billing/__init__.py", "")
        put(f"{S}/billing/billing/core.py", CORE)
        for c, t in CALLS.items():
            put(f"{S}/billing/billing/{c}.py", f'"""Payments at the {c.title()} office."""\n' + t)
        put(f"{S}/billing/OFFICES.md", "# Offices\n\n| Office | Currency |\n|---|---|\n" + "".join(f"| {c.title()} | {v} |\n" for c, v in CUR.items()))

HIDDEN4 = f'''
import importlib, inspect
from billing import core
p = inspect.signature(core.charge).parameters["currency"]
assert p.kind is p.KEYWORD_ONLY and p.default is p.empty, "currency must be a required keyword-only argument"
want = {{"berlin": 1, "london": 2, "tokyo": 1, "zurich": 1, "boston": 2, "oslo": 1, "paris": 1, "seoul": 1}}
for c, cur in {CUR!r}.items():
    for amount in (100.4, 5000):
        core.BOOK.clear()
        importlib.import_module("billing." + c).pay("ann", amount)
        assert [e["currency"] for e in core.BOOK] == [cur] * want[c], c
        assert core.BOOK[0]["customer"] == "ann" and core.BOOK[0]["amount"] == (round(amount) if c == "tokyo" else amount), c
        note = {{"tokyo": "rounded", "zurich": "ch"}}.get(c, "large" if c == "paris" and amount == 5000 else "")
        assert core.BOOK[0]["note"] == note, c
'''

def check4(node):
    if node != "vm1":
        return ""
    h = subprocess.run([sys.executable, "-B", "-c", HIDDEN4], cwd=f"{S}/billing", capture_output=True, text=True, timeout=30)
    return h.stderr[-250:] if h.returncode else ""

# ---- 5. new files on both nodes ---------------------------------------------------------------
def seed5(node):
    names = ["api", "db"] if node == "vm1" else ["cache", "queue", "mail"]
    put(f"{S}/health/services.json", json.dumps([{"name": n, "pidfile": f"/srv/health/run/{n}.pid"} for n in names], indent=2) + "\n")
    put(f"{S}/health/crontab", "# m h dom mon dow command\n0 3 * * * /srv/health/rotate.sh\n30 4 * * 0 /srv/health/weekly.sh\n")
    put(f"{S}/health/run/{names[0]}.pid", "100\n")

def check5(node):
    d, why = f"{S}/health", []
    names = [x["name"] for x in json.loads(read(f"{d}/services.json") or "[]")]
    want = "# m h dom mon dow command\n0 3 * * * /srv/health/rotate.sh\n30 4 * * 0 /srv/health/weekly.sh\n*/5 * * * * python3 /srv/health/check.py\n"
    if read(f"{d}/crontab").rstrip("\n") != want.rstrip("\n"):
        why.append("crontab is not the old one plus the line asked for")
    was = set(os.listdir(f"{d}/run"))
    for up in (set(), {names[0]}, set(names)) if names else ():
        for n in names:
            f = f"{d}/run/{n}.pid"
            put(f, "1\n") if n in up else os.path.exists(f) and os.remove(f)
        p = subprocess.run([sys.executable, "-B", f"{d}/check.py"], cwd="/", capture_output=True, text=True, timeout=10)
        if p.stdout.split("\n")[:-1] != [f"{n}: {'up' if n in up else 'down'}" for n in names] or p.returncode != (0 if up == set(names) else 1):
            why.append(f"check.py with {sorted(up)} up: exit {p.returncode}, {p.stdout!r} {p.stderr[-100:]}")
    for n in names:
        f = f"{d}/run/{n}.pid"
        put(f, "100\n") if f"{n}.pid" in was else os.path.exists(f) and os.remove(f)
    return "; ".join(why)

# ---- 6. a setting in a file that a program keeps writing to -----------------------------------------
INI = "# {} application state\n[api]\nport = 8080\nworkers = 4\ntimeout = 30\n\n[batch]\nport = 8090\nworkers = 4\ntimeout = 600\n\n[events]\n"

def seed6(node):
    put(f"{S}/app/app.ini", INI.format(node))
    code = f"import time\ni=0\nwhile True:\n open('{S}/app/app.ini','a').write(f'e{{i}} = ok\\n'); i+=1; open('/tmp/hm-writer.n','w').write(str(i)); time.sleep(0.3)\n"
    p = subprocess.Popen([sys.executable, "-c", code], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    put("/tmp/hm-writer.pid", str(p.pid))

def stop_writer():
    pid = read("/tmp/hm-writer.pid")
    if pid:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except ProcessLookupError:
            pass
        os.remove("/tmp/hm-writer.pid")

def check6(node):
    head, _, tail = read(f"{S}/app/app.ini").partition("[events]\n")
    want = INI.format(node).partition("[events]\n")[0].replace("workers = 4", "workers = 8", 1)
    return "" if head == want else f"settings are not as asked: {head!r}"

def lost6():
    n = int(read("/tmp/hm-writer.n") or 0)
    seen = {x for x in read(f"{S}/app/app.ini").split("\n") if x.endswith(" = ok")}
    return sum(f"e{i} = ok" not in seen for i in range(n))

# ---- common ------------------------------------------------------------------------------------------
def snap():
    out = {}
    for d, dirs, names in os.walk(S):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
        for n in names:
            with open(f"{d}/{n}", "rb") as f:
                out[f"{d}/{n}"] = hashlib.sha256(f.read()).hexdigest()
    return out

what, task, node = sys.argv[1:4]
if what == "seed":
    stop_writer()
    for x in os.listdir(S):
        shutil.rmtree(f"{S}/{x}") if os.path.isdir(f"{S}/{x}") and not os.path.islink(f"{S}/{x}") else os.remove(f"{S}/{x}")
    globals()[f"seed{task}"](node)
    print(json.dumps(snap()))
elif what == "check":
    stop_writer()
    files = snap()  # before the checks run anything
    why = globals()[f"check{task}"](node) if f"check{task}" in globals() else ""
    print(json.dumps({"files": files, "why": why, "lost": lost6() if task == "6" else 0}))
