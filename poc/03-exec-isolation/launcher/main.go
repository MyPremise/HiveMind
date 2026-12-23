// hm-exec runs one command of a hive so that it reaches only the granted paths.
//
//	hm-exec -mech landlock|bwrap -state DIR -owner USER -grant PATH:BITS ... [-allow-missing a,b] -- command...
//
// It never protects less than asked: if a protection is not available, it exits with 125 and names it,
// unless -allow-missing lists it. It starts as the account the command runs as.
package main

import (
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"os/user"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"syscall"

	"golang.org/x/sys/unix"
)

type grant struct {
	path string
	bits string
	fd   int
}

type grants []grant

func (g *grants) String() string { return "" }
func (g *grants) Set(s string) error {
	i := strings.LastIndex(s, ":")
	if i < 1 || !filepath.IsAbs(s) || strings.Trim(s[i+1:], "rwx") != "" || s[i+1:] == "" {
		return fmt.Errorf("want /path:rwx")
	}
	*g = append(*g, grant{filepath.Clean(s[:i]), s[i+1:], -1})
	return nil
}

func die(f string, a ...any) {
	fmt.Fprintf(os.Stderr, "hm-exec: not run: "+f+"\n", a...)
	os.Exit(125)
}

var (
	mech    = flag.String("mech", "landlock", "")
	state   = flag.String("state", "", "the hive's own home and tmp on this node")
	owner   = flag.String("owner", "", "account whose files are to be protected")
	missing = flag.String("allow-missing", "", "protections that may be missing")
	probe   = flag.Bool("probe", false, "print what is missing and exit")
	stage   = flag.Bool("stage2", false, "")
	gs      grants
)

func main() {
	flag.CommandLine.Init("hm-exec", flag.ContinueOnError)
	flag.CommandLine.SetOutput(io.Discard)
	flag.Var(&gs, "grant", "")
	holding := flag.Bool("hold", false, "keep the hive's private network open")
	held := flag.Bool("held", false, "")
	inner := flag.Int("inner", 0, "")
	if err := flag.CommandLine.Parse(os.Args[1:]); err != nil {
		die("%v", err)
	}
	if *held {
		io.Copy(io.Discard, os.Stdin)
		return
	}
	if *inner > 0 {
		startInside(*inner)
	}
	if *holding {
		hold()
	}
	if *stage {
		stage2()
	}
	cmd := flag.Args()
	st, err := os.Stat(*state)
	if err != nil || !st.IsDir() {
		die("no state directory %q", *state)
	}
	have := available()
	var lack []string
	for _, p := range []string{"files", "truncate", "modes", "signals", "helper sockets", "localhost services", "other hives' temp"} {
		if !have[p] {
			lack = append(lack, p)
		}
	}
	if *probe {
		fmt.Println(strings.Join(lack, ","))
		return
	}
	for _, p := range lack {
		if !contains(strings.Split(*missing, ","), p) {
			die("this node can't protect: %s", strings.Join(lack, ", "))
		}
	}
	if len(cmd) == 0 {
		die("no command")
	}
	cwd, err := os.Getwd()
	if err != nil {
		die("working directory: %v", err)
	}
	openGrants()
	if !mayRunIn(cwd) {
		die("%s is not inside a path granted x", cwd)
	}
	os.Exit(run(cmd, cwd))
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

// dedicated: the command's account is not the owner's, so the kernel's ordinary checks protect the owner's files and processes.
func dedicated() bool {
	u, err := user.Lookup(*owner)
	return err == nil && u.Uid != strconv.Itoa(os.Getuid()) && os.Getuid() != 0
}

func available() map[string]bool {
	m := map[string]bool{}
	if *mech == "bwrap" {
		_, err := exec.LookPath("bwrap")
		ok := err == nil // if it can't make its namespaces, it fails by itself, before the command
		if ok && *probe {
			ok = exec.Command("bwrap", "--unshare-user", "--unshare-pid", "--unshare-net", "--ro-bind", "/", "/", "true").Run() == nil
		}
		for _, p := range []string{"files", "truncate", "modes", "signals", "helper sockets", "localhost services", "other hives' temp"} {
			m[p] = ok
		}
		m["localhost services"] = ok && networkOf(*state) != ""
		return m
	}
	abi := landlockABI()
	m["files"] = abi >= 1
	m["truncate"] = abi >= 3
	m["modes"] = abi >= 1 && dedicated()
	m["signals"] = abi >= 6 || abi >= 1 && dedicated()
	m["helper sockets"] = abi >= 1 // by the system call filter; Landlock itself only from ABI 9
	m["other hives' temp"] = abi >= 1
	return m
}

// openGrants pins every granted folder. A link anywhere on the way is refused: an earlier command
// may have replaced a granted folder inside another grant with a link to somewhere else.
func openGrants() {
	for i := range gs {
		fd, err := openNoLinks(gs[i].path)
		if err != nil {
			die("grant %s: %v", gs[i].path, err)
		}
		gs[i].fd = fd
	}
}

func openNoLinks(p string) (int, error) {
	fd, err := unix.Open("/", unix.O_PATH|unix.O_DIRECTORY|unix.O_CLOEXEC, 0)
	if err != nil {
		return -1, err
	}
	for _, c := range strings.Split(strings.Trim(p, "/"), "/") {
		if c == "" {
			continue
		}
		next, err := unix.Openat(fd, c, unix.O_PATH|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
		unix.Close(fd)
		if err != nil {
			return -1, err
		}
		var s unix.Stat_t
		if err := unix.Fstat(next, &s); err != nil {
			return -1, err
		}
		if s.Mode&unix.S_IFMT == unix.S_IFLNK {
			unix.Close(next)
			return -1, fmt.Errorf("%q is a symbolic link", c)
		}
		fd = next
	}
	return fd, nil
}

func mayRunIn(cwd string) bool {
	best := grant{}
	for _, g := range gs {
		if (cwd == g.path || strings.HasPrefix(cwd, g.path+"/")) && len(g.path) >= len(best.path) {
			best = g
		}
	}
	return strings.Contains(best.bits, "x")
}

// environment: an allowlist; everything else the node daemon has stays with it.
func environment() []string {
	home, tmp := *state+"/home", *state+"/tmp"
	if *mech == "bwrap" {
		tmp = "/tmp"
	}
	env := []string{"PATH=/usr/local/bin:/usr/bin:/bin:/usr/local/games:/usr/games", "HOME=" + home, "TMPDIR=" + tmp, "XDG_CACHE_HOME=" + home + "/.cache", "SHELL=/bin/bash"}
	if u, err := user.Current(); err == nil {
		env = append(env, "USER="+u.Username, "LOGNAME="+u.Username)
	}
	for _, e := range os.Environ() {
		k, _, _ := strings.Cut(e, "=")
		if k == "TERM" || k == "LANG" || k == "TZ" || strings.HasPrefix(k, "LC_") {
			env = append(env, e)
		}
	}
	return env
}

func closeInherited() {
	d, err := os.ReadDir("/proc/self/fd")
	if err != nil {
		die("can't list descriptors: %v", err)
	}
	for _, e := range d {
		if n, _ := strconv.Atoi(e.Name()); n > 2 {
			unix.CloseOnExec(n)
		}
	}
}

func run(cmd []string, cwd string) int {
	runtime.LockOSThread() // Pdeathsig follows the thread that starts the child
	closeInherited()
	// Orphans of the command come to us, so that nothing outlives it unseen
	if err := unix.Prctl(unix.PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0); err != nil {
		die("subreaper: %v", err)
	}
	var c *exec.Cmd
	if *mech == "bwrap" {
		c = bwrap(cmd, cwd)
	} else {
		args := []string{"-stage2", "-state", *state, "-owner", *owner}
		for i, g := range gs {
			args = append(args, "-grant", g.path+":"+g.bits)
			_ = i
		}
		c = exec.Command("/proc/self/exe", append(append(args, "--"), cmd...)...)
		for _, g := range gs {
			c.ExtraFiles = append(c.ExtraFiles, os.NewFile(uintptr(g.fd), g.path))
		}
	}
	c.Env, c.Stdin, c.Stdout, c.Stderr = environment(), os.Stdin, os.Stdout, os.Stderr
	c.SysProcAttr = &syscall.SysProcAttr{Setsid: true, Pdeathsig: syscall.SIGKILL}
	sig := make(chan os.Signal, 4)
	signal.Notify(sig, syscall.SIGTERM, syscall.SIGINT, syscall.SIGHUP)
	if err := c.Start(); err != nil {
		die("%v", err)
	}
	go func() {
		for s := range sig {
			syscall.Kill(-c.Process.Pid, s.(syscall.Signal))
		}
	}()
	c.Wait()
	reap()
	ws := c.ProcessState.Sys().(syscall.WaitStatus)
	if ws.Signaled() {
		return 128 + int(ws.Signal())
	}
	return ws.ExitStatus()
}

// reap ends what the command left behind and says so.
func reap() {
	if *mech == "bwrap" {
		// All processes were in one PID namespace: when its first process dies, the kernel ends the others.
		// No waiting: taking the namespaces apart takes 20 ms on Linux 5.4.
		for _, p := range descendants(os.Getpid()) {
			syscall.Kill(p, syscall.SIGKILL)
		}
		return
	}
	names := map[string]bool{}
	for i := 0; i < 200; i++ {
		kids := descendants(os.Getpid())
		if len(kids) == 0 {
			break
		}
		for _, p := range kids {
			if b, err := os.ReadFile(fmt.Sprintf("/proc/%d/comm", p)); err == nil && len(b) > 0 && !zombie(p) {
				names[strings.TrimSpace(string(b))] = true
			}
			syscall.Kill(p, syscall.SIGKILL)
		}
		for {
			if p, err := syscall.Wait4(-1, nil, syscall.WNOHANG, nil); p <= 0 || err != nil {
				break
			}
		}
		unix.Nanosleep(&unix.Timespec{Nsec: 1e6}, nil)
	}
	if len(names) > 0 {
		var l []string
		for n := range names {
			l = append(l, n)
		}
		sort.Strings(l)
		fmt.Fprintf(os.Stderr, "hm-exec: ended with the command: %s\n", strings.Join(l, ", "))
	}
}

func zombie(p int) bool {
	b, _ := os.ReadFile(fmt.Sprintf("/proc/%d/stat", p))
	return strings.Contains(string(b), ") Z ")
}

func descendants(root int) (out []int) {
	kids := map[int][]int{}
	d, _ := os.ReadDir("/proc")
	for _, e := range d {
		p, err := strconv.Atoi(e.Name())
		if err != nil {
			continue
		}
		b, err := os.ReadFile("/proc/" + e.Name() + "/stat")
		if err != nil {
			continue
		}
		f := strings.Fields(string(b[strings.LastIndexByte(string(b), ')')+1:]))
		if pp, _ := strconv.Atoi(f[1]); f[0] != "Z" || pp == root {
			kids[pp] = append(kids[pp], p)
		}
	}
	for q := []int{root}; len(q) > 0; q = q[1:] {
		out = append(out, kids[q[0]]...)
		q = append(q, kids[q[0]]...)
	}
	return
}

func bwrap(cmd []string, cwd string) *exec.Cmd {
	a := []string{"--unshare-user", "--unshare-pid", "--unshare-ipc", "--die-with-parent", "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/run"}
	for _, d := range []string{"/usr", "/etc", "/opt"} {
		a = append(a, "--ro-bind-try", d, d)
	}
	for _, d := range []string{"/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32"} {
		if t, err := os.Readlink(d); err == nil {
			a = append(a, "--symlink", t, d)
		} else {
			a = append(a, "--ro-bind-try", d, d)
		}
	}
	a = append(a, "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve", "--ro-bind-try", "/sys/fs/cgroup", "/sys/fs/cgroup", "--ro-bind-try", "/sys/devices/system/cpu", "/sys/devices/system/cpu",
		"--bind", *state+"/home", *state+"/home", "--bind", *state+"/tmp", "/tmp")
	c := exec.Command("bwrap")
	c.Args = nil
	sorted := append(grants{}, gs...)
	sort.Slice(sorted, func(i, j int) bool { return len(sorted[i].path) < len(sorted[j].path) })
	for i, g := range sorted {
		how := "--ro-bind"
		if strings.Contains(g.bits, "w") {
			how = "--bind"
		}
		a = append(a, how, fmt.Sprintf("/proc/self/fd/%d", 3+i), g.path)
		c.ExtraFiles = append(c.ExtraFiles, os.NewFile(uintptr(g.fd), g.path))
	}
	net := networkOf(*state)
	if net != "" {
		a = append(a, resolvConf()...)
	}
	self, err := os.Executable()
	if err != nil {
		die("%v", err)
	}
	const inside = "/run/hm-exec"
	ours, theirs, err := socketpair()
	if err != nil {
		die("%v", err)
	}
	c.ExtraFiles = append(c.ExtraFiles, theirs)
	ask := 2 + len(c.ExtraFiles)
	go answer(ours, theirs)
	a = append(a, "--ro-bind", self, inside)
	r, w, err := os.Pipe()
	if err != nil {
		die("%v", err)
	}
	w.Write(filterBytes()) // far smaller than a pipe holds
	w.Close()
	c.ExtraFiles = append(c.ExtraFiles, r)
	a = append(a, "--seccomp", strconv.Itoa(2+len(c.ExtraFiles)), "--remount-ro", "/run", "--remount-ro", "/", // else writes outside the grants seem to work and are lost
		"--chdir", cwd, "--", inside, "-inner", strconv.Itoa(ask), "--")
	c.Args = append(append([]string{"bwrap"}, a...), cmd...)
	if net != "" {
		enter, err := exec.LookPath("nsenter")
		if err != nil {
			die("%v", err)
		}
		c.Args = append([]string{"nsenter", "--preserve-credentials", "--user=/proc/" + net + "/ns/user", "--net=/proc/" + net + "/ns/net", "--", c.Path}, c.Args[1:]...)
		c.Path = enter
	}
	return c
}

// If we die while bwrap starts, nothing tells it: entering a user namespace clears the signal the kernel would send,
// and bwrap asks for that signal again only later. So the last step before the command, inside the sandbox, asks
// whether we are still there. From then on bwrap ends together with us.

func socketpair() (*os.File, *os.File, error) {
	p, err := unix.Socketpair(unix.AF_UNIX, unix.SOCK_STREAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return nil, nil, err
	}
	return os.NewFile(uintptr(p[0]), "ours"), os.NewFile(uintptr(p[1]), "theirs"), nil
}

func answer(ours, theirs *os.File) {
	if _, err := io.ReadFull(ours, make([]byte, 1)); err == nil {
		ours.Write([]byte{1})
	}
}

func startInside(fd int) {
	f := os.NewFile(uintptr(fd), "launcher")
	f.Write([]byte{1})
	if _, err := io.ReadFull(f, make([]byte, 1)); err != nil {
		die("the launcher is gone")
	}
	closeInherited()
	p, err := exec.LookPath(flag.Args()[0])
	if err != nil {
		die("%v", err)
	}
	die("%v", syscall.Exec(p, flag.Args(), os.Environ()))
}
