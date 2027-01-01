#!/usr/bin/env bash
# End-to-end test on a disposable Ubuntu 24.04 machine (CI runner). Needs root.
# Builds two systemd machines, "foreign" and "iran", on separate routed links.
# "iran" can only reach "foreign", like a filtered datacenter.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
F=10.9.1.2
I=10.9.2.2
fails=0
PART=${1:-all} # failover | ops | panel | all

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
  debootstrap --variant=minbase --components=main,universe --include=caddy,qrencode,systemd,systemd-sysv,dbus,iproute2,curl,ca-certificates,unzip,openssl,python3,procps,kmod \
    noble /srv/base http://archive.ubuntu.com/ubuntu >/tmp/deb.log 2>&1 || { tail /tmp/deb.log; exit 1; }
  sysctl -qw net.ipv4.ip_forward=1
  iptables -t nat -A POSTROUTING -s 10.9.1.0/24 ! -d 10.9.0.0/16 -j MASQUERADE
  iptables -N CUT; iptables -N LINK
  iptables -I FORWARD -j LINK; iptables -I FORWARD -j CUT
  local i=1 m p
  for m in foreign iran; do
    cp -a /srv/base "/srv/$m"
    if [[ $m == foreign ]]; then cp -a "$REPO" /srv/foreign/root/repo; fi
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
check "foreign install" in_m foreign bash /root/repo/install.sh foreign --iran-ip $I --public-ip $F
check "foreign refuses silent reinstall" not in_m foreign bash /root/repo/install.sh foreign --iran-ip $I --public-ip $F
TOKEN=$(in_m foreign $AT token)
cp "$REPO/install.sh" /srv/iran/root/
check "iran install without files fails cleanly" not in_m iran bash /root/install.sh iran --token "$TOKEN"
tar xzf /srv/foreign/opt/alirewa-tunnel/bundle.tar.gz -C /srv/iran/root
check "iran rejects a broken token" not in_m iran bash /root/alirewa/install.sh iran --token "${TOKEN:0:60}"
check "iran install from the offline bundle" in_m iran bash /root/alirewa/install.sh iran --token "$TOKEN"
grep -q 'Panel: .*https://10.9.2.2:2096/' /tmp/out && echo "PASS  installer prints the panel link" || { echo "FAIL  panel link"; fails=$((fails+1)); }
sleep 15
in_m iran $AT test || true
for m in reality xhttp hysteria reverse; do check "path $m works" path_state $m OK; done
check "auto mode reaches the internet" net
check "HTTP proxy works on the same port" in_m iran curl -fsS -m 8 -x http://127.0.0.1:2080 -o /dev/null https://api.github.com/zen
check "status reports an exit IP" in_m iran $AT status
check "proxy is not exposed" not curl -s -m 3 -x socks5h://$I:2080 https://www.gstatic.com/generate_204
check "private addresses are blocked" not in_m iran curl -fsS -m 5 -x socks5h://127.0.0.1:2080 http://10.9.1.1

if [[ $PART == failover || $PART == all ]]; then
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

if [[ $PART == panel || $PART == all ]]; then
echo "--- panel"
# a small API client that runs inside a machine
for m in foreign iran; do
cat >/srv/$m/root/api.sh <<'SH'
#!/bin/bash
# api.sh PATH [JSON]  -> prints the JSON answer, fails on HTTP errors
U=$(alirewa-tunnel link); J=/root/jar
if [ "$1" = login ]; then P=$2; set -- login "{\"password\":\"$P\"}"; fi
if [ -n "${2:-}" ]; then curl -ksS --fail-with-body -m 120 -b $J -c $J -H 'X-Panel: 1' -d "$2" "${U}api/$1"
else curl -ksS --fail-with-body -m 30 -b $J "${U}api/$1"; fi
SH
chmod +x /srv/$m/root/api.sh
done
api() { local m=$1; shift; in_m "$m" /root/api.sh "$@"; }
jq_() { python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(0 if ($1) else (print(json.dumps(d)[:900]) or 1))"; }
api_is() { local m=$1 p=$2 e=$3; api "$m" "$p" | jq_ "$e"; }
all_ok() { in_m "$1" $AT check | tee /tmp/check; grep -q OK /tmp/check && ! grep -q DOWN /tmp/check; }

check "panel needs a login" not api iran state
check "wrong password refused" not api iran login nope
for m in foreign iran; do P=$(in_m $m $AT password); check "$m panel login" api $m login "$P"; done
check "post without the panel header refused" not in_m iran bash -c 'curl -kfsS -b /root/jar -d "{}" "$(alirewa-tunnel link)api/people/add"'
check "services run" in_m iran $AT status
check "foreign: every protocol connects" all_ok foreign
for x in reality hysteria shadowsocks wireguard; do check "foreign tested $x" grep -q "here-$x OK" /tmp/check; done
for _ in $(seq 20); do api_is iran state "d['people'][0]['groups'][1:]" >/dev/null 2>&1 && break; sleep 3; done
check "family list synced to the foreign server" api_is foreign state "any(p['synced'] for p in d['people'])"
check "iran page has direct links too" api_is iran state "len(d['people'][0]['groups']) == 2"
check "iran: every protocol connects, both ways" all_ok iran
for x in here-hysteria here-shadowsocks here-wireguard main-reality main-hysteria main-shadowsocks main-wireguard; do check "iran tested $x" grep -q "$x OK" /tmp/check; done
cat /tmp/check
check "filtered site opens only with the vpn" grep -q "direct=False vpn=True" /tmp/check
check "foreign panel sees the tunnel" api_is foreign state "d['tunnel']['linked'] and 'reality' in d['tunnel']['linked'] and 'reverse' in d['tunnel']['linked']"
check "add a person" api iran people/add '{"name":"مامان <b>"}'
sleep 6
check "new person reaches the foreign server" api_is foreign state "any('مامان' in p['name'] for p in d['people'])"
check "duplicate name refused" not api iran people/add '{"name":"مامان <b>"}'
PAGE=$(api iran state | python3 -c "import json,sys; print(json.load(sys.stdin)['people'][1]['page'])")
check "family page opens and is escaped" bash -c "curl -kfsS '$PAGE' | grep -q 'مامان &lt;b&gt;'"
check "family page says vpn or not" bash -c "curl -kfsS '$PAGE/me' | grep -q vpn"
check "QR code" bash -c "curl -kfsS '$PAGE/here/wireguard.svg' | grep -q '<svg'"
check "wireguard file" bash -c "curl -kfsS '$PAGE/here/alirewa.conf' | grep -q PrivateKey"
check "same page works on the foreign server" bash -c "curl -kfsS '${PAGE/$I/$F}' >/dev/null"
check "sync is not reachable from outside" not curl -kfsS -H 'X-Panel: 1' -d '{"secret":"x","people":[]}' "https://$F:2096/sync"
ID=$(api iran state | python3 -c "import json,sys; print(json.load(sys.stdin)['people'][1]['id'])")
check "delete a person" api iran people/delete "{\"id\":\"$ID\"}"
check "deleted page is gone" not curl -kfsS "$PAGE"
check "domain with wrong DNS refused" not api iran domain '{"domain":"example.com"}'
check "switch to direct" api iran tunnel/exit '{"exit":"direct"}'
in_m iran $AT check >/tmp/check || true
check "direct mode does not open filtered sites" not grep -q "vpn=True" /tmp/check
check "switch back to tunnel" api iran tunnel/exit '{"exit":"tunnel"}'
check "site on a domain is proxied" in_m iran bash -c '
  echo "10.9.2.2 site.test" >>/etc/hosts; mkdir -p /tmp/w; echo hello-site >/tmp/w/index.html
  (cd /tmp/w; setsid python3 -m http.server 3001 --bind 127.0.0.1 >/dev/null 2>&1 &) ; sleep 1
  /root/api.sh sites/add "{\"domain\":\"site.test\",\"port\":3001}" >/dev/null && grep -q "site.test {" /etc/caddy/Caddyfile && curl -sI http://site.test/ | grep -qi "location: https://site.test"'
# WebSocket path: domain set by hand because a real certificate needs a real domain
check "websocket connects" in_m iran bash -c '
  cd /etc/alirewa-tunnel; cp panel.json /root/p.bak; systemctl stop alirewa-panel
  python3 - <<PY
import json
d = json.load(open("panel.json")); d["domain"] = "vpn.test"; json.dump(d, open("panel.json", "w"))
json.dump({"inbounds": [{"listen": "127.0.0.1", "port": 2400, "protocol": "socks"}], "outbounds": [{"protocol": "vless",
  "settings": {"address": "127.0.0.1", "port": 2094, "id": d["testers"][0]["uuid"], "encryption": "none"},
  "streamSettings": {"network": "ws", "wsSettings": {"path": d["keys"]["ws_path"]}}}]}, open("/tmp/ws.json", "w"))
PY
  python3 -I /opt/alirewa-tunnel/panel/panel.py apply && (setsid /opt/alirewa-tunnel/xray run -c /tmp/ws.json >/tmp/ws.log 2>&1 &); sleep 3
  curl -fsS -m 10 -x socks5h://127.0.0.1:2400 -o /dev/null https://www.gstatic.com/generate_204 || { cat /tmp/ws.log; exit 1; }
  pkill -f ws.json; cp /root/p.bak panel.json; python3 -I /opt/alirewa-tunnel/panel/panel.py apply; systemctl start alirewa-panel'
P=$(in_m iran $AT password); sleep 2; api iran login "$P" >/dev/null
check "remove the foreign server" api iran tunnel/remove '{"name":"main"}'
check "iran keeps working alone" api_is iran state "d['tunnel']['exit'] == 'direct' and not d['tunnel']['servers']"
check "add it back from the panel" api iran tunnel/add "{\"token\":\"$TOKEN\"}"
check "tunnel is back" recovers
in_m iran systemctl stop alirewa-tunnel alirewa-users alirewa-panel
check "foreign works without iran" all_ok foreign
in_m iran systemctl start alirewa-tunnel alirewa-users alirewa-panel; sleep 20
echo "memory (bytes):"; for m in foreign iran; do for u in alirewa-tunnel alirewa-users alirewa-panel caddy; do echo "  $m $u $(in_m $m systemctl show -p MemoryCurrent --value $u)"; done; done
check "update keeps people" bash -c "$(declare -f in_m); in_m iran bash /root/alirewa/install.sh update"
check "logs clean of tracebacks" not bash -c "$(declare -f in_m); in_m iran journalctl -u alirewa-panel --no-pager | grep -A8 Traceback"
fi

if [[ $PART == ops || $PART == all ]]; then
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

check "uninstall iran" in_m iran $AT uninstall --yes
check "nothing left behind" in_m iran sh -c '! ls -d /opt/alirewa-tunnel /etc/alirewa-tunnel 2>/dev/null | grep .'
fi

if ((fails)); then
  echo "--- logs"; for m in foreign iran; do in_m $m journalctl -u alirewa-tunnel -u alirewa-users -u alirewa-panel -u caddy -n 40 --no-pager || true; done
  echo "$fails check(s) failed"; exit 1
fi
echo "ALL PASSED"
