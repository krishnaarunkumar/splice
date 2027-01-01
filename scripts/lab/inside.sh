#!/usr/bin/env bash
# Build the test network and run a command in it. Started by lab.sh, never directly.
#
#   client --- fast ----- router (NAT) ---+
#          --- medium --- router (NAT) ---+--- internet (file server)
#          --- slow ----- router (NAT) ---+
#
# "medium" and "slow" use the same private addresses, like two phones can.
set -euo pipefail

lab_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
python="$lab_dir/../../.venv/bin/python"
state=/run/lab
server_ip=203.0.113.10
names=(fast medium slow)

#           subnet       router's last byte  speed   delay each way  loss
declare -A subnet=([fast]=192.168.1 [medium]=192.168.42 [slow]=192.168.42)
declare -A router=([fast]=1 [medium]=129 [slow]=129)
declare -A speed=([fast]=50mbit [medium]=20mbit [slow]=5mbit)
declare -A delay=([fast]=5ms [medium]=20ms [slow]=60ms)
declare -A loss=([fast]=0% [medium]=0.5% [slow]=2%)
declare -A metric=([fast]=100 [medium]=200 [slow]=300)
declare -A wan=([fast]=10.0.1 [medium]=10.0.2 [slow]=10.0.3)

# Refuse to run outside the private namespace, where "ip" would act on real links.
if [ "$$" -ne 1 ] || [ -n "$(ip -o link show | grep -v ' lo: ' || true)" ]; then
    echo "inside.sh must be started by lab.sh" >&2
    exit 1
fi

in_ns() { ip netns exec "$@"; }

create_router() {
    local name=$1
    ip netns add "router-$name"
    in_ns "router-$name" sysctl -qw net.ipv4.ip_forward=1
    ip -n "router-$name" link set lo up

    ip link add wan netns "router-$name" type veth peer name "to-$name" netns internet
    ip -n "router-$name" addr add "${wan[$name]}.2/30" dev wan
    ip -n "router-$name" link set wan up
    ip -n internet addr add "${wan[$name]}.1/30" dev "to-$name"
    # One packet per segment. Otherwise tc would lose or delay 64 KB at a time.
    ip -n internet link set "to-$name" gso_max_segs 1 up
    ip -n "router-$name" route add default via "${wan[$name]}.1"
    in_ns "router-$name" tc qdisc add dev wan root netem delay "${delay[$name]}"

    in_ns "router-$name" nft add table ip nat
    in_ns "router-$name" nft \
        'add chain ip nat post { type nat hook postrouting priority 100; }'
    in_ns "router-$name" nft add rule ip nat post oifname wan masquerade
}

# Also used by tests, to plug a network in again.
plug() {
    local name=$1
    ip link add lan netns "router-$name" type veth peer name "$name" netns client
    ip -n "router-$name" addr add "${subnet[$name]}.${router[$name]}/24" dev lan
    ip -n "router-$name" link set lan up
    in_ns "router-$name" tc qdisc add dev lan root netem limit 200 \
        delay "${delay[$name]}" loss "${loss[$name]}" rate "${speed[$name]}"
    in_ns client sysctl -qw "net.ipv4.conf.$name.rp_filter=2"
    ip -n client addr add "${subnet[$name]}.10/24" dev "$name"
    ip -n client link set "$name" up
    ip -n client route add default via "${subnet[$name]}.${router[$name]}" \
        dev "$name" metric "${metric[$name]}"
}

unplug() { ip -n client link delete "$1"; }

set_rp_filter() { in_ns client sysctl -qw "net.ipv4.conf.$1.rp_filter=$2"; }

# The network stays connected, but its router drops what the rule matches.
break_router() {
    local name=$1
    shift
    in_ns "router-$name" nft add table ip broken
    in_ns "router-$name" nft \
        'add chain ip broken pre { type filter hook prerouting priority -300; }'
    in_ns "router-$name" nft add rule ip broken pre iifname lan "$@" drop
}

repair_router() { in_ns "router-$1" nft delete table ip broken; }

# The command has no rights to change the network, so it asks through a pipe.
serve_requests() {
    local action name
    while true; do
        read -r action name <"$state/control" || continue
        case "$action" in
        plug) plug "$name" ;;
        unplug) unplug "$name" ;;
        strict) set_rp_filter "$name" 1 ;;
        loose) set_rp_filter "$name" 2 ;;
        cut) break_router "$name" ;;
        mute-dns) break_router "$name" udp dport 53 ;;
        repair) repair_router "$name" ;;
        *) false ;;
        esac && echo ok >"$state/reply" || echo failed >"$state/reply"
    done
}

wait_for() {
    local log=$1 _
    for _ in $(seq 100); do
        if grep -qs '^ready' "$log"; then return; fi
        sleep 0.05
    done
    echo "A lab server did not start:" >&2
    cat "$log" >&2
    exit 1
}

start_servers() {
    in_ns internet "$python" "$lab_dir/file_server.py" \
        --host "$server_ip" --port 80 --directory "$state/files" \
        </dev/null >"$state/http.log" 2>&1 &
    wait_for "$state/http.log"
    local name
    for name in "${names[@]}"; do
        # Listens on every address, because plug replaces the "lan" interface.
        in_ns "router-$name" "$python" "$lab_dir/dns_server.py" \
            --name files.lab.test --address "$server_ip" \
            </dev/null >"$state/dns-$name.log" 2>&1 &
        wait_for "$state/dns-$name.log"
    done
}

# A private /run hides the system's DNS and NetworkManager services from the lab.
mount -t tmpfs -o mode=755 tmpfs /run
mkdir -p "$state/files"
head -c 20971520 /dev/urandom >"$state/files/test.bin"
mkfifo "$state/control" "$state/reply"
chmod 666 "$state/control" "$state/reply"

ip netns add internet
ip netns add client
ip -n internet link set lo up
ip -n internet addr add "$server_ip/32" dev lo
ip -n client link set lo up
in_ns client sysctl -qw net.ipv4.conf.all.rp_filter=0
for name in "${names[@]}"; do
    create_router "$name"
    plug "$name"
done
start_servers
serve_requests </dev/null &

# Drop all rights, to prove that a normal user can bind to an interface.
if [ "$SPLICE_LAB_MODE" = rootless ]; then
    # Rootless: a second user namespace has no rights over this network.
    drop_rights=(unshare --user --map-user=1000 --map-group=1000)
else
    drop_rights=(setpriv --reuid="${SUDO_UID:-65534}" --regid="${SUDO_GID:-65534}"
        --clear-groups --inh-caps=-all --bounding-set=-all)
fi

export SPLICE_LAB=$state
status=0
in_ns client "${drop_rights[@]}" "$@" || status=$?
# This shell is process 1 here, so leaving it ends everything in the lab.
exit "$status"
