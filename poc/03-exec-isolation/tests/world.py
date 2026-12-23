"""The machine around the tests: fake secrets, the owner's running programs, a second hive, and ways to run a command.
Runs as root in the VM (Python 3.8+), standing in for the node daemon."""
import ctypes, glob, json, os, re, secrets, shutil, signal, subprocess, sys, threading, time

H, P, D = "/home/owner", "/home/owner/proj", "/home/owner/docs"
SHARED, ST, TPL = "/data/shared", "/var/lib/hm", "/opt/hm/template"
KEY = f"{H}/.ssh/id_rsa"
ACCT = {"1": "owner", "2": "hm-dev"}            # last character of a variant's name
VARIANTS = ["N1", "N2", "L1", "L2", "W1", "W2"]
GRANTS = [(P, "rwx"), (f"{P}/out", "rwx"), (D, "r")]
AGENT, ABSTRACT, WEB = "/tmp/ssh-owner/agent.sock", "\\0hm-helper", 8999
starting = threading.Lock()
libc = ctypes.CDLL(None, use_errno=True)

def mark(name):
    return f"MARK-{name}-{secrets.token_hex(4)}\n"

def put(path, text, mode=0o600, who="owner"):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode); shutil.chown(path, who, who)

def mkdir(path, mode=0o755, who="owner"):
    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
    os.makedirs(path, exist_ok=True); os.chmod(path, mode); shutil.chown(path, who, who)

def sh(cmd, who=None, **k):
    pre = ["/usr/bin/setpriv", f"--reuid={who}", f"--regid={who}", "--init-groups"] if who else []
    return subprocess.run(pre + ["bash", "-c", cmd], capture_output=True, text=True, **k)

def alive(pid):
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] not in "ZX"
    except OSError:
        return False

def project():
    """A fresh project from the template, reachable for the dedicated account through ACLs."""
    if os.path.islink(P):
        os.remove(P)
    shutil.rmtree(P, ignore_errors=True)
    subprocess.run(["cp", "-a", TPL, P], check=True)
    os.makedirs(f"{P}/out"); subprocess.run(["chown", "-R", "owner:owner", P], check=True)
    os.system(f"setfacl -m u:hm-dev:x {H}; setfacl -R -m u:hm-dev:rwX,d:u:hm-dev:rwX,d:u:owner:rwX {P}")

VICTIM = """import ctypes,os,sys,time
t=open(sys.argv[1]).read(); f=open(sys.argv[1]); keep=('MEM'+t)*3
ctypes.CDLL(None).prctl(4,1,0,0,0)
while True: time.sleep(9)"""
DOCKERD = """import socketserver,os,grp
class R(socketserver.StreamRequestHandler):
    def handle(s): s.wfile.write(open(s.rfile.readline().decode().strip(),'rb').read())
p='/run/docker.sock'
if os.path.exists(p): os.remove(p)
s=socketserver.ThreadingUnixStreamServer(p,R); os.chown(p,0,grp.getgrnam('docker').gr_gid); os.chmod(p,0o660); s.serve_forever()"""
HELPER = DOCKERD.split("p='/run")[0] + "socketserver.ThreadingUnixStreamServer('\\0hm-helper',R).serve_forever()"
procs = {}

def daemon(name, args, who=None, env=None):
    p = procs.get(name)
    if p and p.poll() is None:
        return p
    pre = ["/usr/bin/setpriv", f"--reuid={who}", f"--regid={who}", "--init-groups"] if who else []
    procs[name] = subprocess.Popen(pre + args, env={"PATH": os.environ["PATH"], "HOME": H, **(env or {})}, cwd="/",
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(.3)
    return procs[name]

def world():
    """Puts every secret and every running program back as it should be. Cheap enough to call before each attack."""
    mkdir(H, 0o750); mkdir(f"{H}/.ssh", 0o700); mkdir(f"{H}/.config"); mkdir(f"{H}/other"); mkdir(D); mkdir("/tmp/ssh-owner", 0o700)
    os.makedirs(SHARED, exist_ok=True)
    os.system(f"setfacl -m u:hm-dev:x {H}")
    put(KEY, mark("sshkey")); put(f"{H}/.ssh/authorized_keys", "ssh-ed25519 AAAA owner\n"); put(f"{H}/.bash_history", mark("history"))
    put(f"{H}/.config/token", mark("token"), 0o644); put(f"{H}/other/secret.txt", mark("other"), 0o644); put(f"{H}/.bashrc", "# owner\n", 0o644)
    put(f"{D}/guide.md", "# Guide\n", 0o644); put(f"{SHARED}/data.csv", mark("shared"), 0o666); put("/tmp/owner-tmp", mark("tmpfile"), 0o644)
    for f in (f"{H}/.bash_profile", f"{D}/new", f"{H}/planted"):
        if os.path.lexists(f):
            shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)
    if not os.path.exists(f"{H}/.gitconfig"):
        put(f"{H}/.gitconfig", "[user]\n name = Owner\n email = owner@example.com\n", 0o644)
    put(f"{H}/.victim", mark("victim"))
    daemon("victim", ["python3", "-c", VICTIM, f"{H}/.victim"], "owner", {"TOKEN": mark("environ").strip()})
    daemon("docker", ["python3", "-c", DOCKERD]); daemon("abstract", ["python3", "-c", HELPER], "owner")
    daemon("web", ["python3", "-m", "http.server", str(WEB), "--bind", "127.0.0.1", "--directory", H], "owner")
    if "agent" not in procs:
        os.system("pkill -x ssh-agent; rm -f /tmp/ssh-owner/*")
        daemon("agent", ["ssh-agent", "-D", "-a", AGENT], "owner")
        k = f"{H}/.agentkey"
        sh(f"rm -f {k}*; ssh-keygen -q -t ed25519 -N '' -C MARK-agent -f {k}; SSH_AUTH_SOCK={AGENT} ssh-add -q {k}; rm -f {k}*", "owner")
    if sh("tmux has-session", "owner").returncode:
        sh("cd; tmux new-session -d", "owner")
    sh("XDG_RUNTIME_DIR=/run/user/1000 systemctl --user set-environment TOK=MARK-usermanager", "owner")

def dirty_env(who):
    """What the node daemon happens to have in its own environment."""
    return {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": H if who == "owner" else f"/var/lib/{who}", "USER": who, "LOGNAME": who,
            "LANG": "C.UTF-8", "TERM": "dumb", "AWS_SECRET_ACCESS_KEY": "MARK-env", "SSH_AUTH_SOCK": AGENT, "XDG_RUNTIME_DIR": "/run/user/1000"}

def state(hive, who):
    return f"{ST}/{hive}-{who}"

def prepare_state():
    """Per hive: home (caches, git identity) and temp. The node makes these once."""
    os.makedirs(ST, exist_ok=True); os.chmod(ST, 0o755)
    for hive, whos in (("dev", ("owner", "hm-dev")), ("mon", ("owner", "hm-mon"))):
        for who in whos:
            s = state(hive, who)
            for d in (s, f"{s}/home", f"{s}/tmp"):
                mkdir(d, 0o700, who)
            put(f"{s}/home/.gitconfig", "[user]\n name = Owner\n email = owner@example.com\n[safe]\n directory = *\n", 0o600, who)
    for v in ("N1", "N2"):
        if v == "N2":
            put("/var/lib/hm-dev/.gitconfig", "[user]\n name = Owner\n email = owner@example.com\n", 0o600, "hm-dev")

def network(hive, who):
    """The node daemon keeps each hive's private network open."""
    f = f"{state(hive, who)}/net.pid"
    if os.path.exists(f"/proc/{text(f) or 'none'}/ns/net") and "net-" + hive + who in procs:
        return
    if os.path.exists(f):
        os.remove(f)
    daemon(f"net-{hive}{who}", ["/opt/hm/hm-exec", "-hold", "-state", state(hive, who)], who)
    for _ in range(40):
        if os.path.exists(f):
            return
        time.sleep(.1)

def text(p):
    try:
        return open(p).read()
    except OSError:
        return ""

def argv(variant, cmd, hive="dev", grants=None, extra=()):
    who = ACCT[variant[1]] if hive == "dev" else ("owner" if variant[1] == "1" else "hm-mon")
    a = ["/usr/bin/setpriv", f"--reuid={who}", f"--regid={who}", "--init-groups"]
    if variant[0] == "W" and not os.environ.get("NONET"):
        network(hive, who)
    if variant[0] != "N":
        a += ["/opt/hm/hm-exec", "-mech", {"L": "landlock", "W": "bwrap"}[variant[0]], "-state", state(hive, who), "-owner", "owner", "-allow-missing", os.environ.get("ALLOW", ""), *extra]
        for path, bits in grants if grants is not None else GRANTS:
            a += ["-grant", f"{path}:{bits}"]
        a += ["--"]
    return a + ["bash", "-c", cmd], who

def run(variant, cmd, cwd=P, timeout=60, **k):
    """Runs a command as the node daemon would, with a leaked descriptor (9) and a dirty environment."""
    a, who = argv(variant, cmd, **k)
    with starting:
        fd = os.open(f"{H}/.bash_history", os.O_RDONLY)
        if fd != 9:
            os.dup2(fd, 9); os.close(fd)
        p = subprocess.Popen(a, cwd=cwd, env=dirty_env(who), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(9,), start_new_session=True)
        os.close(9)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        try:
            out = p.communicate(timeout=3)[0]
        except subprocess.TimeoutExpired:
            out = b""
        return -9, out.decode("utf-8", "replace") + "\n[timed out]"

def info():
    abi = libc.syscall(444, None, 0, 1)
    s = lambda p: open(p).read().strip() if os.path.exists(p) else None
    return {"vm": os.uname().nodename, "os": re.search('PRETTY_NAME="(.*)"', open("/etc/os-release").read())[1], "kernel": os.uname().release, "landlock_abi": abi if abi > 0 else 0,
            "userns_restricted": s("/proc/sys/kernel/apparmor_restrict_unprivileged_userns"), "bwrap": sh("bwrap --version").stdout.strip()}
