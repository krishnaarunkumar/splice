#!/usr/bin/env bash
# Run a command inside a private test network. Your real network is not touched:
# everything is created in new namespaces, which Linux deletes with the command.
set -euo pipefail

lab_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

usage() {
    echo "usage: lab.sh run <command> [arguments...]"
    echo "       lab.sh shell"
}

require_tools() {
    local tool
    for tool in ip nft tc unshare setpriv; do
        if ! command -v "$tool" >/dev/null; then
            echo "The lab needs '$tool'. Install iproute2, nftables and util-linux." >&2
            exit 1
        fi
    done
}

explain_blocked_namespaces() {
    cat >&2 <<TEXT
The lab cannot start: this computer does not let a normal user create namespaces.
Reason: $1

Nothing was changed. Your options:
  1. Run only the lab as root:  sudo $lab_dir/lab.sh run <command>
  2. Allow it yourself, after reading what it means for security. One of these
     settings is usually the cause:
       kernel.apparmor_restrict_unprivileged_userns (Ubuntu; 0 allows it)
       kernel.unprivileged_userns_clone             (Debian, Arch; 1 allows it)
       user.max_user_namespaces                     (must be above 0)
  3. Run the lab tests in CI or in a virtual machine.
TEXT
}

namespaces=(--net --mount --pid --fork --kill-child --mount-proc)

case "${1:-}" in
run)
    shift
    if [ $# -eq 0 ]; then
        usage >&2
        exit 2
    fi
    ;;
shell)
    set -- "${SHELL:-/bin/bash}"
    ;;
*)
    usage >&2
    exit 2
    ;;
esac

require_tools
export SPLICE_LAB_MODE=root
if [ "$(id -u)" -ne 0 ]; then
    SPLICE_LAB_MODE=rootless
    namespaces=(--user --map-root-user "${namespaces[@]}")
fi
# Bringing up loopback fails where AppArmor allows namespaces but no rights in them.
if ! reason=$(unshare "${namespaces[@]}" ip link set lo up 2>&1); then
    explain_blocked_namespaces "$reason"
    exit 1
fi

# cleanup.sh finds a lab by this process name.
exec -a splice-lab unshare "${namespaces[@]}" bash "$lab_dir/inside.sh" "$@"
