package main

import (
	"flag"
	"os/exec"
	"os"
	"runtime"
	"strings"
	"syscall"
	"unsafe"

	"golang.org/x/sys/unix"
)

// Access rights of include/uapi/linux/landlock.h, and the ABI that introduced them
const (
	fsExecute = 1 << iota
	fsWrite
	fsReadFile
	fsReadDir
	fsRemoveDir
	fsRemoveFile
	fsMakeChar
	fsMakeDir
	fsMakeReg
	fsMakeSock
	fsMakeFifo
	fsMakeBlock
	fsMakeSym
	fsRefer       // 2
	fsTruncate    // 3
	fsIoctlDev    // 5
	fsResolveUnix // 9

	read      = fsReadFile | fsReadDir
	write     = fsWrite | fsRemoveDir | fsRemoveFile | fsMakeDir | fsMakeReg | fsMakeSock | fsMakeFifo | fsMakeSym | fsRefer | fsTruncate
	fileOnly  = fsExecute | fsWrite | fsReadFile | fsTruncate | fsIoctlDev
	scopeBoth = 3 // abstract sockets, signals: 6
)

func landlockABI() int {
	n, _, e := unix.Syscall(unix.SYS_LANDLOCK_CREATE_RULESET, 0, 0, 1)
	if e != 0 {
		return 0
	}
	return int(n)
}

func handled(abi int) uint64 {
	h := uint64(fsRefer - 1)
	for _, x := range []struct {
		abi int
		bit uint64
	}{{2, fsRefer}, {3, fsTruncate}, {5, fsIoctlDev}, {9, fsResolveUnix}} {
		if abi >= x.abi {
			h |= x.bit
		}
	}
	return h
}

// stage2 restricts itself and becomes the command. The parent has checked that nothing required is missing.
func stage2() {
	runtime.LockOSThread() // restrictions belong to a thread, and exec keeps those of the calling one
	abi := landlockABI()
	attr := struct{ fs, net, scoped uint64 }{fs: handled(abi)}
	size := uintptr(8)
	if abi >= 4 {
		size = 16
	}
	if abi >= 6 {
		size, attr.scoped = 24, scopeBoth
	}
	rs, _, e := unix.Syscall(unix.SYS_LANDLOCK_CREATE_RULESET, uintptr(unsafe.Pointer(&attr)), size, 0)
	if e != 0 {
		die("landlock: %v", e)
	}
	unix.CloseOnExec(int(rs))
	add := func(fd int, rights uint64) error {
		var s unix.Stat_t
		if err := unix.Fstat(fd, &s); err != nil {
			return err
		}
		if s.Mode&unix.S_IFMT != unix.S_IFDIR {
			rights &= fileOnly
		}
		var b [12]byte
		*(*uint64)(unsafe.Pointer(&b[0])) = rights & attr.fs
		*(*int32)(unsafe.Pointer(&b[8])) = int32(fd)
		if _, _, e := unix.Syscall6(unix.SYS_LANDLOCK_ADD_RULE, rs, 1, uintptr(unsafe.Pointer(&b[0])), 0, 0, 0); e != 0 {
			return e
		}
		return nil
	}
	system := func(rights uint64, paths ...string) {
		for _, p := range paths {
			fd, err := unix.Open(p, unix.O_PATH|unix.O_CLOEXEC, 0)
			if err == unix.ENOENT {
				continue
			}
			if err == nil {
				err = add(fd, rights)
				unix.Close(fd)
			}
			if err != nil {
				die("landlock %s: %v", p, err)
			}
		}
	}
	system(read|fsExecute, "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/etc", "/opt")
	system(read, "/proc", "/sys/fs/cgroup", "/sys/devices/system/cpu", "/run/systemd/resolve")
	system(fsReadFile|fsWrite|fsIoctlDev|fsTruncate, "/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/tty", "/dev/ptmx")
	system(read|fsWrite|fsIoctlDev, "/dev/pts")
	system(read|write|fsExecute|fsIoctlDev, *state+"/home", *state+"/tmp")
	if dedicated() { // semaphores of Python's multiprocessing; only the account keeps other users' files apart there
		system(read|write, "/dev/shm")
	}
	for i, g := range gs {
		var rights uint64
		if strings.Contains(g.bits, "r") {
			rights |= read
		}
		if strings.Contains(g.bits, "w") {
			rights |= write
		}
		if strings.Contains(g.bits, "x") {
			rights |= fsExecute
		}
		if err := add(3+i, rights); err != nil {
			die("landlock %s: %v", g.path, err)
		}
	}
	if err := unix.Prctl(unix.PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); err != nil {
		die("no_new_privs: %v", err)
	}
	if _, _, e := unix.RawSyscall(unix.SYS_LANDLOCK_RESTRICT_SELF, rs, 0, 0); e != 0 {
		die("landlock: %v", e)
	}
	closeInherited()
	cmd := flag.Args()
	p, err := exec.LookPath(cmd[0])
	if err != nil {
		die("%v", err)
	}
	f := filter()
	prog := unix.SockFprog{Len: uint16(len(f)), Filter: &f[0]}
	if _, _, e := unix.RawSyscall(unix.SYS_PRCTL, unix.PR_SET_SECCOMP, unix.SECCOMP_MODE_FILTER, uintptr(unsafe.Pointer(&prog))); e != 0 {
		die("seccomp: %v", e)
	}
	die("%v", syscall.Exec(p, cmd, os.Environ()))
}
