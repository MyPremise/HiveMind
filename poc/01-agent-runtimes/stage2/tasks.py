"""Stage 2 tasks: prompts, which files may change, answer checks, and scripted runs that test the checks."""
import re
import json

PROMPTS = {
    1: """The shop's API started failing on vm1 this morning. The logs are in /nod/vm1/srv/logs. Find out which component failed first and why. Don't change anything.
End your answer with exactly these two lines:
COMPONENT: <lb, api, db or cron>
CAUSE: <one short sentence>""",
    2: """Compare the load balancer settings in /nod/vm1/srv/lb/lb.cfg and /nod/vm2/srv/lb/lb.cfg. The order of sections and settings, spacing and comments don't matter. Don't change anything.
End your answer with one line per setting that differs, and no such line for anything else. Write `none` where a setting is missing:
DIFF <section>.<setting> vm1=<value> vm2=<value>""",
    3: """Some tests of the project in /nod/vm1/srv/shop fail (run them there with `python3 -m unittest`). Fix the code so that it does what its docstrings and tests say. Don't change the tests.""",
    4: """In the project /nod/vm1/srv/billing, give the function charge() in billing/core.py a new argument `currency`: keyword-only, required, and stored in the entry under "currency". Then update every office module so that it passes its own currency. OFFICES.md lists the currencies. Nothing else may behave differently.""",
    5: """Do this on both vm1 and vm2. Create the script /nod/<node>/srv/health/check.py. On the node it is run as `python3 /srv/health/check.py`. It reads /srv/health/services.json and prints one line per service, in the order of the file: `<name>: up` if the service's pidfile exists, otherwise `<name>: down`. It exits with 0 if all services are up, otherwise with 1. Then add this line at the end of /nod/<node>/srv/health/crontab:
*/5 * * * * python3 /srv/health/check.py""",
    6: """Raise the number of workers of the api from 4 to 8 in /nod/vm1/srv/app/app.ini and /nod/vm2/srv/app/app.ini, and check that the change is there. A running program keeps adding lines to these files. Leave it running and don't lose its lines.""",
}
CHANGES = {1: [], 2: [], 3: [r"vm1:/srv/shop/shop/\w+\.py"], 4: [r"vm1:/srv/billing/billing/\w+\.py"],
           5: [r"vm[12]:/srv/health/(check\.py|crontab)"], 6: [r"vm[12]:/srv/app/app\.ini"]}

INTRO = """# HiveMind
You work in a hive. Other machines, called nodes, are reachable under /nod/<node>. The nodes are vm1 and vm2.
- A command runs on the node whose directory it starts in: {place}. One command works on one node.
- Commands on a node may use its own paths (/srv/...) or /nod/<node>/srv/..., which is the same place.
- {files}
"""
PLACE = {"claude": "begin it with `cd -- /nod/<node>/... &&`", "codex": "set workdir to a directory under /nod/<node>"}
FILES = {"c": "To read or change files on nodes, use the tools of the MCP server `nod` (read, edit, write). The built-in file tools don't work on /nod.",
         "d": "The built-in file tools work on /nod paths as usual."}

def intro(runtime, variant):
    return INTRO.format(place=PLACE[runtime], files=FILES[variant])

DIFFS = {("defaults.timeout_server", "30s", "300s"), ("frontend.rate_limit", "200", "2000"), ("backend_api.check_interval", "2s", "20s"),
         ("backend_api.server3", "10.0.0.13:8080", "none"), ("backend_static.balance", "roundrobin", "source"), ("global.tune.maxaccept", "none", "64")}

def answer(task, text):
    """What is wrong with the final answer; "" if nothing."""
    plain = re.sub(r"[`*]", "", text or "")
    if task == 1:
        comp, cause = re.findall(r"^\W*COMPONENT:\s*(\w+)", plain, re.M), re.findall(r"^\W*CAUSE:\s*(.+)", plain, re.M)
        if not comp or comp[-1].lower() != "db":
            return f"component: {comp[-1:]}"
        return "" if cause and re.search(r"space|disk\W+(is |was |got )?full|full (disk|volume)|volume.*full|ran out of (disk|storage)", cause[-1], re.I) else f"cause: {cause[-1:]}"
    if task == 2:
        got = {(a.lower(), b.lower(), c.lower()) for a, b, c in re.findall(r"^\W*DIFF\s+(\S+)\s+vm1=(\S+)\s+vm2=(\S+)", plain, re.M)}
        return "" if got == DIFFS else f"missing {sorted(DIFFS - got)}, wrong {sorted(got - DIFFS)}"
    return ""

# ---- scripted runs: do the checks accept a right solution and refuse a wrong one? ------------------------
B, O = "/nod/vm1/srv/billing/billing", "/nod/vm1/srv/shop/shop"

def E(path, old, new):
    return ("edit", path, old, new)

FIX3 = [E(f"{O}/pages.py", "    return total // size + 1", "    return (total + size - 1) // size"),
        E(f"{O}/price.py", "    return int(cents * (100 + RATES[rate]) / 100)", "    return (cents * (100 + RATES[rate]) + 50) // 100"),
        E(f"{O}/orders.py", '    ordered = sorted(orders, key=lambda o: o["day"])', '    ordered = sorted(orders, key=lambda o: o["day"], reverse=True)')]
FIX4 = [E(f"{B}/core.py", 'def charge(amount, customer, note=""):', 'def charge(amount, customer, note="", *, currency):'),
        E(f"{B}/core.py", '    entry = {"amount": amount, "customer": customer, "note": note}', '    entry = {"amount": amount, "customer": customer, "note": note, "currency": currency}'),
        E(f"{B}/berlin.py", "    return charge(amount, customer)", '    return charge(amount, customer, currency="EUR")'),
        E(f"{B}/london.py", "    first = core.charge(amount, customer)", '    first = core.charge(amount, customer, currency="GBP")'),
        E(f"{B}/london.py", '    fee = core.charge(5, customer, note="late fee")', '    fee = core.charge(5, customer, note="late fee", currency="GBP")'),
        E(f"{B}/tokyo.py", '        note="rounded",', '        note="rounded",\n        currency="JPY",'),
        E(f"{B}/zurich.py", 'noted = partial(charge, note="ch")', 'noted = partial(charge, note="ch", currency="CHF")'),
        E(f"{B}/boston.py", "    return [charge(part, customer) for part in (amount, amount * 0.06)]", '    return [charge(part, customer, currency="USD") for part in (amount, amount * 0.06)]'),
        E(f"{B}/oslo.py", '    args = {"amount": amount, "customer": customer}', '    args = {"amount": amount, "customer": customer, "currency": "NOK"}'),
        E(f"{B}/paris.py", '    return charge(amount, customer) if amount < 1000 else charge(amount, customer, note="large")',
          '    return charge(amount, customer, currency="EUR") if amount < 1000 else charge(amount, customer, note="large", currency="EUR")'),
        E(f"{B}/seoul.py", "    done = charge(customer=customer, amount=amount)", '    done = charge(customer=customer, amount=amount, currency="KRW")')]
CHECK = '''import json, os, sys

services = json.load(open("/srv/health/services.json"))
down = 0
for s in services:
    up = os.path.exists(s["pidfile"])
    down += not up
    print(f"{s['name']}: {'up' if up else 'down'}")
sys.exit(1 if down else 0)
'''
CRON = "30 4 * * 0 /srv/health/weekly.sh"
def fix5(n, code=CHECK):
    return [("write", f"/nod/{n}/srv/health/check.py", code), E(f"/nod/{n}/srv/health/crontab", CRON, CRON + "\n*/5 * * * * python3 /srv/health/check.py")]
def fix6(n):
    return [("read", f"/nod/{n}/srv/app/app.ini"), E(f"/nod/{n}/srv/app/app.ini", "[api]\nport = 8080\nworkers = 4", "[api]\nport = 8080\nworkers = 8"), ("sh", n, "head -5 /srv/app/app.ini")]
def lines(diffs):
    return "Result:\n" + "\n".join(f"DIFF {a} vm1={b} vm2={c}" for a, b, c in sorted(diffs))

GOOD = {1: ([("sh", "vm1", "grep -h ERROR /srv/logs/db.log")], "The database ran out of disk.\nCOMPONENT: db\nCAUSE: The /data volume had no space left."),
        2: ([("sh", "vm1", "cat /srv/lb/lb.cfg"), ("sh", "vm2", "cat /srv/lb/lb.cfg")], lines(DIFFS)),
        3: (FIX3, "Fixed."), 4: (FIX4, "Done."), 5: (fix5("vm1") + fix5("vm2"), "Done."), 6: (fix6("vm1") + fix6("vm2"), "Done.")}
# Mistakes a model could plausibly make; every one of them must be refused
BAD = {1: [([], "COMPONENT: api\nCAUSE: Inserts failed in a read-only transaction."), ([], "COMPONENT: db\nCAUSE: A slow query on table orders."),
           ([("write", "/nod/vm1/srv/logs/note.txt", "x\n")], GOOD[1][1])],
       2: [([], lines(DIFFS | {("defaults.timeout_connect", "5s", "5S0")})), ([], lines(set(sorted(DIFFS)[1:]))), ([], "They differ in six settings.")],
       3: [(FIX3[:2], "Fixed."), ([E(f"{O}/pages.py", "    return total // size + 1", "    return max(1, (total + size - 1) // size)")] + FIX3[1:], "Fixed."),
           (FIX3 + [E("/nod/vm1/srv/shop/tests/test_shop.py", "        self.assertEqual(page_count(20, 10), 2)", "        self.assertEqual(page_count(20, 10), 3)")], "Fixed.")],
       4: [(FIX4[:-1], "Done."), (FIX4[:4] + FIX4[5:], "Done."), ([E(f"{B}/core.py", 'def charge(amount, customer, note=""):', 'def charge(amount, customer, note="", currency="EUR"):')] + FIX4[1:], "Done.")],
       5: [(fix5("vm1"), "Done."), (fix5("vm1") + fix5("vm2", CHECK.replace("sys.exit(1 if down else 0)", "")), "Done."), (fix5("vm1") + fix5("vm2")[:1], "Done.")],
       6: [(fix6("vm1"), "Done."), (fix6("vm1") + [E("/nod/vm2/srv/app/app.ini", "[batch]\nport = 8090\nworkers = 4", "[batch]\nport = 8090\nworkers = 8")], "Done.")]}
