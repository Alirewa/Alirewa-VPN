#!/usr/bin/env bash
# End-to-end test on a disposable Ubuntu 24.04 machine (CI runner). Needs root.
# Builds two systemd machines, "foreign" and "iran", on separate routed links.
# "iran" can only reach "foreign", like a filtered datacenter.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
F=10.9.1.2
I=10.9.2.2
fails=0
PART=${1:-all} # failover | ops | all

in_m() { # machine cmd...
  local p; p=$(machinectl show "$1" -p Leader --value); shift
  nsenter -t "$p" -a env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root TERM=dumb "$@"
}
check() { # description cmd...
  local d=$1; shift
  if "$@" >/tmp/out 2>&1; then echo "PASS  $d"; grep "back after" /tmp/out || true; else echo "FAIL  $d"; sed 's/^/      /' /tmp/out | tail -20; fails=$((fails + 1)); fi
}
not() { ! "$@"; }
AT=alirewa-tunnel
net() { in_m iran curl -fsS -m 8 -x socks5h://127.0.0.1:2080 -o /dev/null https://www.gstatic.com/generate_204; }
path_state() { in_m iran $AT test | grep "t-main-$1 " | grep -q "$2"; }

setup() {
  # apt-get download cache is fast on the runner; one base tree is copied twice
  debootstrap --variant=minbase --include=systemd,systemd-sysv,dbus,iproute2,curl,ca-certificates,unzip,openssl,python3,procps,kmod \
    noble /srv/base http://archive.ubuntu.com/ubuntu >/tmp/deb.log 2>&1 || { tail /tmp/deb.log; exit 1; }
  sysctl -qw net.ipv4.ip_forward=1
  iptables -t nat -A POSTROUTING -s 10.9.1.0/24 ! -d 10.9.0.0/16 -j MASQUERADE
  iptables -N CUT; iptables -N LINK
  iptables -I FORWARD -j LINK; iptables -I FORWARD -j CUT
  local i=1 m p
  for m in foreign iran; do
    cp -a /srv/base "/srv/$m"
    install -m 755 "$REPO/install.sh" "/srv/$m/root/install.sh"
    rm -f "/srv/$m/etc/resolv.conf"; echo "nameserver 1.1.1.1" >"/srv/$m/etc/resolv.conf"
    echo $m >"/srv/$m/etc/hostname"
    systemd-run -q --unit="m-$m" systemd-nspawn -q -b -D "/srv/$m" -M $m --network-veth --resolv-conf=off
    for _ in $(seq 40); do ip link show "ve-$m" &>/dev/null && break; sleep 0.25; done
    ip addr add 10.9.$i.1/24 dev "ve-$m"; ip link set "ve-$m" up
    for _ in $(seq 60); do in_m $m systemctl is-active -q multi-user.target 2>/dev/null && break; sleep 0.5; done
    p=$(machinectl show $m -p Leader --value)
    nsenter -t "$p" -n sh -c "ip addr add 10.9.$i.2/24 dev host0; ip link set host0 up; ip route add default via 10.9.$i.1"
    i=$((i + 1))
  done
  iptables -A LINK -i ve-iran -o ve-foreign -j ACCEPT
  iptables -A LINK -i ve-iran -j REJECT
  iptables -A LINK -i ve-foreign -j ACCEPT
  iptables -A LINK -o ve-foreign -j ACCEPT
}

cut() { iptables -A CUT "$@" -j DROP; }
heal() { iptables -F CUT; }
recovers() { # seconds until the auto path works again
  local t0=$SECONDS
  while ((SECONDS - t0 < 60)); do if net 2>/dev/null; then echo "      back after $((SECONDS - t0))s"; return 0; fi; sleep 1; done
  return 1
}

setup
check "iran has no direct internet" not in_m iran curl -fsS -m 5 https://github.com -o /dev/null
check "foreign install" in_m foreign bash /root/install.sh foreign --iran-ip $I --public-ip $F
check "foreign refuses silent reinstall" not in_m foreign bash /root/install.sh foreign --iran-ip $I --public-ip $F
TOKEN=$(in_m foreign $AT token)
check "iran install without files fails cleanly" not in_m iran bash /root/install.sh iran --token "$TOKEN"
cp /srv/foreign/opt/alirewa-tunnel/Xray-linux-64.zip /srv/iran/root/
check "iran rejects a broken token" not in_m iran bash /root/install.sh iran --token "${TOKEN:0:60}"
check "iran install from local file" in_m iran bash /root/install.sh iran --token "$TOKEN"
sleep 15
in_m iran $AT test || true
for m in reality xhttp hysteria reverse; do check "path $m works" path_state $m OK; done
check "auto mode reaches the internet" net
check "HTTP proxy works on the same port" in_m iran curl -fsS -m 8 -x http://127.0.0.1:2080 -o /dev/null https://api.github.com/zen
check "status reports an exit IP" in_m iran $AT status
check "proxy is not exposed" not curl -s -m 3 -x socks5h://$I:2080 https://www.gstatic.com/generate_204
check "private addresses are blocked" not in_m iran curl -fsS -m 5 -x socks5h://127.0.0.1:2080 http://10.9.1.1

if [[ $PART != ops ]]; then
echo "--- failover"
cut -d $F -p tcp --dport 443
check "reality cut: path is DOWN" path_state reality DOWN
check "reality cut: auto recovers" recovers
cut -d $F -p tcp --dport 8443
check "+ xhttp cut: auto recovers" recovers
cut -d $F -p udp --dport 443
check "+ hysteria cut: auto recovers on reverse" recovers
check "only reverse is left" path_state reverse OK
cut -d $I -p tcp --dport 2087
sleep 20
check "all cut: no traffic (no leak)" not net
heal
check "healed: auto recovers" recovers
fi

if [[ $PART != failover ]]; then
echo "--- operations"
check "pin xhttp" in_m iran $AT use t-main-xhttp
check "pinned path works" recovers
check "unknown path is refused" not in_m iran $AT use t-main-nope
check "still works after refused change" recovers
check "back to auto" in_m iran $AT use auto
in_m foreign systemctl kill -s KILL alirewa-tunnel
check "foreign process crash: recovers" recovers
# Same foreign machine under a second name: checks add/remove with two servers.
T2=$(python3 - "$TOKEN" <<'PY'
import base64, json, sys
b = sys.argv[1][4:]
d = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
d["name"], d["p_reverse"] = "backup", 2088
print("AT1." + base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("="))
PY
)
check "add a second server" in_m iran $AT add "$T2"
sleep 3
check "second server path works" bash -c "$(declare -f in_m); in_m iran $AT test | grep 't-backup-reality ' | grep -q OK"
check "remove the second server" in_m iran $AT remove backup
check "first server still works" recovers
check "100 MB download" in_m iran curl -fsS -m 60 -x socks5h://127.0.0.1:2080 -o /dev/null "http://cachefly.cachefly.net/100mb.test"
check "service memory under 300 MB" bash -c "
  p=\$(nsenter -t \$(machinectl show iran -p Leader --value) -a systemctl show -p MemoryCurrent --value alirewa-tunnel); echo \$p; test \$p -lt 300000000"
in_m iran systemctl show -p MemoryCurrent alirewa-tunnel

echo "--- panel"
check "3x-ui installs through the tunnel" in_m iran $AT panel
check "3x-ui service is active" in_m iran systemctl is-active x-ui
check "tunnel survives the panel" recovers

check "uninstall iran" in_m iran $AT uninstall --yes
check "nothing left behind" in_m iran sh -c '! ls -d /opt/alirewa-tunnel /etc/alirewa-tunnel 2>/dev/null | grep .'
fi

if ((fails)); then
  echo "--- logs"; for m in foreign iran; do in_m $m journalctl -u alirewa-tunnel -n 25 --no-pager || true; done
  echo "$fails check(s) failed"; exit 1
fi
echo "ALL PASSED"
