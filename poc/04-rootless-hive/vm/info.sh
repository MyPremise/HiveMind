#!/bin/bash
# In the VM: what the results depend on
. /etc/os-release; echo "os: $PRETTY_NAME, kernel $(uname -r), systemd $(systemctl --version | awk 'NR==1{print $2}')"
echo "podman $(podman --version | awk '{print $3}'), docker $(docker --version | awk '{print $3}'), crun $(crun --version | awk 'NR==1{print $3}'), pasta $(pasta --version 2>/dev/null | head -1 || true)"
for k in kernel.apparmor_restrict_unprivileged_userns kernel.unprivileged_userns_clone kernel.yama.ptrace_scope kernel.dmesg_restrict user.max_user_namespaces; do echo "$k=$(sysctl -n $k 2>/dev/null)"; done
echo "cgroup: $(stat -fc %T /sys/fs/cgroup)"; grep -H . /etc/subuid
for u in owner hm-hive; do i=$(id -u $u); echo "$u: controllers $(cat /sys/fs/cgroup/user.slice/user-$i.slice/user@$i.service/cgroup.controllers); $(ssh $u "podman info --format '{{.Host.OCIRuntime.Name}} {{.Store.GraphDriverName}} {{.Host.CgroupManager}} rootless={{.Host.Security.Rootless}} seccomp={{.Host.Security.SECCOMPEnabled}} apparmor={{.Host.Security.AppArmorEnabled}}'" 2>&1 | tail -1)"; done
