package main

import (
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
)

// A private network per hive: its commands share a localhost of their own, and slirp4netns carries their
// connections to the outside. Making one takes longer than most commands, so the node daemon keeps it open
// with `hm-exec -hold -state DIR` and commands enter it.

func hold() {
	child := exec.Command("/proc/self/exe", "-held")
	stdin, err := child.StdinPipe() // the child ends when we do
	if err != nil {
		die("%v", err)
	}
	id := func(n int) []syscall.SysProcIDMap { return []syscall.SysProcIDMap{{ContainerID: n, HostID: n, Size: 1}} }
	child.SysProcAttr = &syscall.SysProcAttr{Cloneflags: syscall.CLONE_NEWUSER | syscall.CLONE_NEWNET, UidMappings: id(os.Getuid()), GidMappings: id(os.Getgid()), Pdeathsig: syscall.SIGKILL}
	if err := child.Start(); err != nil {
		die("private network: %v", err)
	}
	defer stdin.Close()
	r, w, _ := os.Pipe()
	slirp := exec.Command("slirp4netns", "--configure", "--mtu=65520", "--disable-host-loopback", "--ready-fd=3", strconv.Itoa(child.Process.Pid), "tap0")
	slirp.ExtraFiles, slirp.Stderr = []*os.File{w}, os.Stderr
	slirp.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
	if err := slirp.Start(); err != nil {
		die("private network: %v", err)
	}
	w.Close()
	if _, err := io.ReadFull(r, make([]byte, 1)); err != nil {
		die("private network: slirp4netns failed")
	}
	if err := os.WriteFile(*state+"/resolv.conf", []byte("nameserver 10.0.2.3\n"), 0o600); err != nil {
		die("%v", err)
	}
	if err := os.WriteFile(*state+"/net.pid", []byte(strconv.Itoa(child.Process.Pid)), 0o600); err != nil {
		die("%v", err)
	}
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGTERM, syscall.SIGINT)
	for _, p := range []*exec.Cmd{child, slirp} { // without either there is no network: end, so that the daemon starts another
		go func() { p.Wait(); sig <- syscall.SIGTERM }()
	}
	<-sig
	if b, _ := os.ReadFile(*state + "/net.pid"); string(b) == strconv.Itoa(child.Process.Pid) { // not a successor's
		os.Remove(*state + "/net.pid")
	}
	os.Exit(0)
}

// networkOf returns the process that holds the hive's network, or "" if there is none that is separate from ours.
func networkOf(state string) string {
	b, err := os.ReadFile(state + "/net.pid")
	if err != nil {
		return ""
	}
	pid := strings.TrimSpace(string(b))
	cmd, _ := os.ReadFile(fmt.Sprintf("/proc/%s/cmdline", pid))
	theirs, err := os.Readlink(fmt.Sprintf("/proc/%s/ns/net", pid))
	ours, err2 := os.Readlink("/proc/self/ns/net")
	if err != nil || err2 != nil || theirs == ours || !strings.HasSuffix(string(cmd), "\x00-held\x00") {
		return ""
	}
	return pid
}

func resolvConf() []string {
	target, err := filepath.EvalSymlinks("/etc/resolv.conf")
	if err != nil {
		target = "/run/systemd/resolve/stub-resolv.conf"
	}
	return []string{"--ro-bind", *state + "/resolv.conf", target}
}
