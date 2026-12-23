package main

import (
	"bytes"
	"encoding/binary"
	"runtime"

	"golang.org/x/sys/unix"
)

// filter closes ways out that go through other programs or the kernel's key store, not through files:
//   - sockets other than IP and netlink: a UNIX socket reaches helpers outside (Docker, D-Bus, ssh-agent, tmux).
//     socketpair() still works, so programs can talk to their own children
//   - io_uring, which can open sockets without passing this filter
//   - kernel keyrings, inherited from the node daemon or shared by all processes of an account
func filter() []unix.SockFilter {
	if runtime.GOARCH != "amd64" {
		die("no system call filter for %s", runtime.GOARCH)
	}
	const (
		ld, jeq, jge, ret = unix.BPF_LD | unix.BPF_W | unix.BPF_ABS, unix.BPF_JMP | unix.BPF_JEQ | unix.BPF_K, unix.BPF_JMP | unix.BPF_JGE | unix.BPF_K, unix.BPF_RET | unix.BPF_K
		fail, allow       = 0x00050000, 0x7fff0000
	)
	return []unix.SockFilter{
		{Code: ld, K: 4}, // architecture
		{Code: jeq, K: unix.AUDIT_ARCH_X86_64, Jt: 1},
		{Code: ret, K: fail | uint32(unix.ENOSYS)},
		{Code: ld, K: 0}, // system call
		{Code: jge, K: 0x40000000, Jt: 5}, // x32
		{Code: jeq, K: unix.SYS_IO_URING_SETUP, Jt: 4},
		{Code: jeq, K: unix.SYS_KEYCTL, Jt: 3},
		{Code: jeq, K: unix.SYS_ADD_KEY, Jt: 2},
		{Code: jeq, K: unix.SYS_REQUEST_KEY, Jt: 1},
		{Code: jeq, K: unix.SYS_SOCKET, Jt: 1, Jf: 6},
		{Code: ret, K: fail | uint32(unix.ENOSYS)},
		{Code: ld, K: 16}, // first argument: family
		{Code: jeq, K: unix.AF_INET, Jt: 3},
		{Code: jeq, K: unix.AF_INET6, Jt: 2},
		{Code: jeq, K: unix.AF_NETLINK, Jt: 1},
		{Code: ret, K: fail | uint32(unix.EAFNOSUPPORT)},
		{Code: ret, K: allow},
	}
}

func filterBytes() []byte {
	var b bytes.Buffer
	binary.Write(&b, binary.LittleEndian, filter())
	return b.Bytes()
}
