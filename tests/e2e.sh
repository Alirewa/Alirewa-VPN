#!/usr/bin/env bash
# End-to-end test on a disposable Ubuntu 24.04 machine (CI runner). Needs root.
# Builds two systemd machines, "foreign" and "iran", on separate routed links.
# "iran" can only reach "foreign", like a filtered datacenter.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
F=10.9.1.2
I=10.9.2.2
fails=0
PART=${1:-all} # failover | plan | ops | panel | limits | all

in_m() { # machine cmd...
  local p; p=$(machinectl show "$1" -p Leader --value); shift
  nsenter -t "$p" -a env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root TERM=dumb "$@"
}
check() { # description cmd...
  local d=$1; shift
  if [[ $(type -t "$1") == function ]]; then "$@"; else timeout 300 "$@"; fi >/tmp/out 2>&1 </dev/null && rc=0 || rc=1
  if ((rc == 0)); then echo "PASS  $d"; grep "back after" /tmp/out || true; else echo "FAIL  $d"; sed 's/^/      /' /tmp/out | tail -20; fails=$((fails + 1)); fi
}
not() { ! "$@"; }
AT=Alirewa
net() { in_m iran curl -fsS -m 8 -x socks5h://127.0.0.1:2080 -o /dev/null https://www.gstatic.com/generate_204; }
path_state() { in_m iran $AT test tunnel | grep "t-main-$1 " | grep -q "$2"; }

setup() {
  # apt-get download cache is fast on the runner; one base tree is copied twice
  debootstrap --variant=minbase --components=main,universe --include=caddy,qrencode,systemd,systemd-sysv,dbus,iproute2,curl,ca-certificates,unzip,openssl,python3,procps,kmod \
    noble /srv/base http://archive.ubuntu.com/ubuntu >/tmp/deb.log 2>&1 || { tail /tmp/deb.log; exit 1; }
  sysctl -qw net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1
  ip6tables -P FORWARD ACCEPT
  # the addresses are set by hand below; networkd on either side must not touch them
  mkdir -p /run/systemd/network
  printf '[Match]\nName=ve-*\n[Link]\nUnmanaged=yes\n' >/run/systemd/network/00-test.network
  networkctl reload || true
  ln -sf /dev/null /srv/base/etc/systemd/system/systemd-networkd.service
  ln -sf /dev/null /srv/base/etc/systemd/system/systemd-networkd.socket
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
  linked() { [[ $(in_m iran timeout 2 bash -c "echo >/dev/tcp/$F/9" 2>&1 || true) == *refused* ]]; }
  for _ in $(seq 10); do linked && break; sleep 1; done
  linked || { echo "test network is broken"; ip -br a; in_m iran ip -br a; in_m foreign ip -br a; exit 1; }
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
in_m foreign bash -c '(sleep 12; echo 9) | TERM=xterm timeout 60 script -qec "bash /root/repo/install.sh" /dev/null' >/tmp/asked 2>&1 || true
check "the installer finds out where the server is" grep -q "outside Iran" /tmp/asked
check "it asks for direct or tunnel" grep -q "How will users connect" /tmp/asked
check "foreign install" in_m foreign bash /root/repo/install.sh foreign --name main --iran-ip $I --public-ip $F
TOKEN=$(in_m foreign $AT token)
check "running the installer again only updates" in_m foreign bash /root/repo/install.sh foreign --name main --iran-ip $I --public-ip $F
# the questions, with a real terminal: a main domain is questioned, a wrong record can wait
in_m foreign bash -c '(for a in example.com n no.example.com s; do sleep 4; echo "$a"; done; sleep 2) |
  TERM=xterm timeout 90 script -qec "bash /root/repo/install.sh foreign" /dev/null' >/tmp/asked 2>&1 || true
check "the installer asks for a subdomain" grep -q "example.com is a main domain" /tmp/asked
check "a domain can wait" grep -q "Later: Alirewa domain no.example.com" /tmp/asked
check "the token is shown again" grep -qF "$TOKEN" /tmp/asked
check "the token survives a second install" test "$TOKEN" = "$(in_m foreign $AT token)"
cp "$REPO/install.sh" /srv/iran/root/
check "iran install without files fails cleanly" not in_m iran bash /root/install.sh iran --token "$TOKEN"
tar xzf /srv/foreign/opt/alirewa-tunnel/bundle.tar.gz -C /srv/iran/root
check "iran rejects a broken token" not in_m iran bash /root/alirewa/install.sh iran --token "${TOKEN:0:60}"
check "iran install from the offline bundle" in_m iran bash /root/alirewa/install.sh iran --token "$TOKEN"
grep -q 'Panel  *https://10.9.2.2:2096/' /tmp/out && echo "PASS  installer prints the panel link" || { echo "FAIL  panel link"; fails=$((fails+1)); }
sleep 15
in_m iran $AT test tunnel || true
for m in reality xhttp hysteria reverse; do check "path $m works" path_state $m OK; done
check "auto mode reaches the internet" net
check "HTTP proxy works on the same port" in_m iran curl -fsS -m 8 -x http://127.0.0.1:2080 -o /dev/null https://www.gstatic.com/generate_204
check "status reports an exit IP" in_m iran $AT status
check "proxy is not exposed" not curl -s -m 3 -x socks5h://$I:2080 https://www.gstatic.com/generate_204
check "private addresses are blocked" not in_m iran curl -fsS -m 5 -x socks5h://127.0.0.1:2080 http://10.9.1.1

# a small API client that runs inside a machine
for m in foreign iran; do
cat >/srv/$m/root/api.sh <<'SH'
#!/bin/bash
# api.sh PATH [JSON]  -> prints the JSON answer, fails on HTTP errors
U=$(Alirewa link); J=/root/jar
if [ "$1" = login ]; then set -- login "{\"user\":\"$2\",\"password\":\"$3\"}"; fi
if [ -n "${2:-}" ]; then curl -ksS --fail-with-body -m 120 -b $J -c $J -H 'X-Panel: 1' -d "$2" "${U}api/$1"
else curl -ksS --fail-with-body -m 30 -b $J "${U}api/$1"; fi
SH
chmod +x /srv/$m/root/api.sh
done
api() { local m=$1; shift; in_m "$m" /root/api.sh "$@"; }
jq_() { python3 -c "
import json,sys
d=json.load(sys.stdin)
S={s['id']:s for s in d.get('servers',[])}
names=[p['name'] for p in d.get('people',[])]
sys.exit(0 if ($1) else (print(json.dumps(d)[:900]) or 1))"; }
api_is() { local m=$1 e=$2; api "$m" state | jq_ "$e"; }
soon() { local _; for _ in $(seq 15); do if "$@" >/tmp/soon 2>&1; then return 0; fi; sleep 2; done; cat /tmp/soon; return 1; }
all_ok() { in_m "$1" $AT test >/tmp/check; cat /tmp/check; grep -q OK /tmp/check && ! grep -qE ' (DOWN|FAIL)' /tmp/check; }
slow() { local _; for _ in $(seq 75); do if "$@" >/tmp/soon 2>&1; then return 0; fi; sleep 2; done; cat /tmp/soon; return 1; }
PW=family-pass-1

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
echo "--- IPv4 blocked, IPv6 open"
i=1
for m in foreign iran; do # public looking addresses that exist only between the two machines
  ip -6 addr add "2a0f:ff00:$i::1/64" dev "ve-$m" nodad
  nsenter -t "$(machinectl show $m -p Leader --value)" -n sh -c \
    "ip -6 addr add 2a0f:ff00:$i::2/64 dev host0 nodad; ip -6 route add default via 2a0f:ff00:$i::1"
  i=$((i + 1))
done
check "the token brings the IPv6 address" in_m iran $AT add "$(in_m foreign $AT token)"
check "the foreign server learns the iran IPv6" slow in_m foreign grep -q '"iran_ip6": "2a0f:ff00:2::2"' /etc/alirewa-tunnel/server.json
cut -i ve-iran -o ve-foreign; cut -i ve-foreign -o ve-iran
check "auto moves to IPv6" recovers
check "reality over IPv6" path_state reality6 OK
check "hysteria over IPv6" slow path_state hysteria6 OK
check "reverse over IPv6" slow path_state reverse6 OK
for p in 'tcp --dport 443' 'tcp --dport 8443' 'udp --dport 443'; do ip6tables -I FORWARD -i ve-iran -o ve-foreign -p $p -j DROP; done
sleep 20
check "iran cannot open anything: the reverse path over IPv6 carries on" recovers
check "only reverse over IPv6 is left" bash -c "$(declare -f in_m); in_m iran $AT test tunnel | grep t-main- | grep OK | grep -vc reverse6 | grep -qx 0"
ip6tables -F FORWARD
heal

fi

if [[ $PART == plan || $PART == all ]]; then
echo "--- plan B"
in_m foreign $AT reset boss $PW >/dev/null
api foreign login boss $PW >/dev/null
check "the panels are linked" slow api_is foreign "S['iran']['online'] and names == ['me']"
subscription() { curl -kfsS "https://$F:2096/u/$TOK/sub" | base64 -d | grep -v "127.0.0.1:1"; }
configs() { api foreign state | python3 -c "import json,sys; print([g['links'] for g in json.load(sys.stdin)['people'][0]['groups']])"; }
TOK=$(api foreign state | python3 -c "import json,sys; print(json.load(sys.stdin)['people'][0]['token'])")
BEFORE=$(configs)
subscription >/tmp/sub.both
check "both ways in the subscription" bash -c "grep -q '$I' /tmp/sub.both && grep -q '$F' /tmp/sub.both"
blocked() { in_m iran python3 -c "
import json; c=json.load(open('/etc/alirewa-tunnel/users.json'))
n=[len(i['settings']['users']) for i in c['inbounds'] if i['tag']=='hysteria'][0]
raise SystemExit(0 if n == 1 else 1)"; }
check "switch to direct on the foreign panel" api foreign route '{"mode":"direct"}'
check "the iran server stops carrying users" soon blocked
subscription >/tmp/sub.direct
check "only the direct way in the subscription" bash -c "! grep -q '$I' /tmp/sub.direct && grep -q '$F' /tmp/sub.direct"
check "the links did not change" test "$BEFORE" = "$(configs)"
check "the iran server itself is still tested" in_m iran bash -c "Alirewa test | grep -q 'iran-hysteria OK'"
check "a wrong way is refused" not api foreign route '{"mode":"x"}'
check "switch back in the terminal of iran" in_m iran $AT route iran
check "the other panel follows" slow api_is foreign "d['route'] == 'iran'"
check "the iran server carries users again" not blocked
check "both again" api foreign route '{"mode":"both"}'

echo "--- a server gets a new address"
newip() { # machine old new ; like a provider that replaces the address while the server is off
  local p; p=$(machinectl show "$1" -p Leader --value)
  in_m "$1" systemctl stop alirewa-panel
  nsenter -t "$p" -n sh -c "ip addr del $2/24 dev host0; ip addr add $3/24 dev host0; ip route replace default via ${3%.*}.1"
  in_m "$1" systemctl start alirewa-panel
}
on_iran() { in_m iran grep -q "\"ip\": \"$1\"" /etc/alirewa-tunnel/servers/main.json; }
newip foreign $F 10.9.1.3
check "iran finds the new foreign address" slow on_iran 10.9.1.3
check "the tunnel uses it" slow path_state reality OK
check "the panel answers there" soon curl -kfsS -o /dev/null "https://10.9.1.3:2096/u/$TOK"
check "a new token has it" in_m foreign bash -c 'Alirewa token | cut -c5- | tr "_-" "/+" | base64 -d 2>/dev/null | grep -q 10.9.1.3'
newip iran $I 10.9.2.3
foreign_knows() { in_m foreign grep -q '"iran_ip": "10.9.2.3"' /etc/alirewa-tunnel/server.json; }
check "the foreign server finds the new iran address" slow foreign_knows
check "the reverse path works again" slow path_state reverse OK
check "the internet still works" soon net # the core looks for a living path every 15 seconds
# one at a time: two servers without a domain that move at the same moment cannot find each other
newip foreign 10.9.1.3 $F
check "moving back works too" slow on_iran $F
newip iran 10.9.2.3 $I
check "the tunnel is up after both moves" slow net
# the address is saved, but the panel was stopped before the tunnel got it
in_m iran systemctl stop alirewa-panel
in_m iran bash -c "sed -i 's/\"$F\"/\"10.9.1.99\"/g' /etc/alirewa-tunnel/config.json; touch /etc/alirewa-tunnel/moving-main; systemctl restart alirewa-tunnel"
check "a cut off move leaves the old address" in_m iran grep -q '"10.9.1.99"' /etc/alirewa-tunnel/config.json
in_m iran systemctl start alirewa-panel
moved_on() { in_m iran bash -c '! grep -q 10.9.1.99 /etc/alirewa-tunnel/config.json && [ ! -e /etc/alirewa-tunnel/moving-main ]'; }
check "the panel finishes the move" slow moved_on
check "the internet works after it" soon net
fi

if [[ $PART == panel || $PART == all ]]; then
echo "--- panel"

check "panel needs a login" not api iran state
check "wrong password refused" not api iran login admin nope
check "reset username and password" in_m foreign $AT reset boss $PW
check "old username refused" not api foreign login admin $PW
check "foreign panel login" api foreign login boss $PW
for _ in 1 2 3 4; do sleep 7; api iran login boss $PW >/dev/null 2>&1 && break; done
check "the same login reaches the iran panel" api iran login boss $PW
check "post without the panel header refused" not in_m iran bash -c 'curl -kfsS -b /root/jar -d "{}" "$(Alirewa link)api/people/add"'
check "services run" in_m iran $AT status
check "foreign: every protocol connects" all_ok foreign
for x in reality hysteria obfs xreality shadowsocks wireguard; do check "foreign tested $x" grep -q "main-$x OK" /tmp/check; done
check "the two panels are linked" soon api_is iran "S['main']['online'] and S['iran']['online']"
check "foreign panel shows the iran server live" soon api_is foreign "S['iran']['online'] and S['iran']['tunnel']['exit_ip'] and S['iran']['machine']['ram']"
check "first person came over from the foreign server" api_is iran "names == ['me']"
check "both ways in every list of links" api_is foreign "[g['from'] for g in d['people'][0]['groups']] == ['iran', 'main']"
check "iran: every protocol connects, both ways" all_ok iran
for x in iran-hysteria iran-obfs iran-shadowsocks iran-wireguard main-reality main-xreality main-obfs main-hysteria main-shadowsocks main-wireguard; do check "iran tested $x" grep -q "$x OK" /tmp/check; done
check "filtered site opens only with the vpn" grep -q "direct=False vpn=True" /tmp/check
check "foreign panel sees the tunnel paths" api_is foreign "'reality' in S['main']['tunnel']['linked'] and 'reverse' in S['main']['tunnel']['linked']"

echo "--- one system, two panels"
check "add a person on iran" api iran people/add '{"name":"مامان <b>"}'
check "appears on foreign" soon api_is foreign "'مامان <b>' in names"
check "add a person on foreign" api foreign people/add '{"name":"بابا"}'
check "appears on iran" soon api_is iran "'بابا' in names"
check "duplicate name refused" not api iran people/add '{"name":"بابا"}'
check "foreign panel switches the iran server to direct" api foreign tunnel/exit '{"server":"iran","exit":"direct"}'
check "iran is direct" soon api_is iran "S['iran']['tunnel']['exit'] == 'direct'"
in_m iran $AT test >/tmp/check || true
check "direct mode does not open filtered sites" not grep -q "vpn=True" /tmp/check
check "switch back from the foreign panel" api foreign tunnel/exit '{"server":"iran","exit":"tunnel"}'
check "pin a path from the foreign panel" api foreign tunnel/use '{"server":"iran","path":"t-main-xhttp"}'
check "path is pinned" soon api_is iran "S['iran']['tunnel']['mode'] == 't-main-xhttp'"
check "back to automatic" api iran tunnel/use '{"path":"auto"}'
check "iran panel turns a foreign protocol off" soon api iran protocol '{"server":"main","key":"shadowsocks"}'
check "it is off" soon api_is foreign "not S['main']['protocols']['shadowsocks']['on']"
check "and on again" soon api iran protocol '{"server":"main","key":"shadowsocks"}'
check "test the iran server from the foreign panel" soon api foreign test '{"server":"iran"}'
check "disguise site is checked" not api foreign sni '{"sni":"nothing.invalid"}'
check "disguise site changes" api foreign sni '{"sni":"www.nvidia.com"}'

PAGE=$(api iran state | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['servers'][0]['pages']+[p for p in d['people'] if '<b>' in p['name']][0]['token'])")
check "family page opens and is escaped" bash -c "curl -kfsS '$PAGE' | grep -q 'مامان &lt;b&gt;'"
check "family page in English" bash -c "curl -kfsS '$PAGE?lang=en' | grep -q 'Configs, one by one'"
check "family page: every config can be copied and scanned" bash -c "curl -kfsS '$PAGE' >/tmp/page; for x in 'vless://' 'hysteria2://' 'ss://' '\[Interface\]'; do grep -q \"data-copy=\\\"\$x\" /tmp/page || exit 1; done; grep -q 'data-qr=\"[^\"]*/iran/hysteria.svg' /tmp/page"
check "family page says vpn or not" bash -c "curl -kfsS '$PAGE/me?lang=en' | grep -q '\"vpn\": .*\"left\": .*\"place\": '"
check "QR code" bash -c "curl -kfsS '$PAGE/iran/wireguard.svg' | grep -q '<svg'"
check "wireguard file" bash -c "curl -kfsS '$PAGE/main/alirewa.conf' | grep -q PrivateKey"
check "subscription has every link" bash -c "curl -kfsS '$PAGE/sub' | base64 -d | grep -c : | grep -qE '^[5-9]$'"
check "the app gets everything with one code" python3 - "$(api iran state | python3 -c "import json,sys; print(next(p['license'] for p in json.load(sys.stdin)['people'] if p['token'] in '$PAGE'))")" "$PAGE" <<'PY'
import base64, json, ssl, sys, urllib.request
c = sys.argv[1]
assert c.startswith("AL1."), c
hosts, token = base64.urlsafe_b64decode(c[4:] + "=" * (-len(c[4:]) % 4)).decode().split("/")
assert token in sys.argv[2] and hosts
d = json.load(urllib.request.urlopen(sys.argv[2] + "/app", context=ssl._create_unverified_context(), timeout=10))
assert d["v"] == 1 and d["active"] and d["servers"] and all(x["text"] for s in d["servers"] for x in s["links"]), d
PY
check "subscription says what is left" bash -c "curl -kfsSi '$PAGE/sub' | grep -i 'subscription-userinfo: upload=0; download='"
check "browser sees a page, not the subscription" bash -c "curl -kfsSi -H 'Accept: text/html' '$PAGE/sub' | grep -i '^location: /u/'"
check "clash app accepts its subscription" bash -c "
  curl -fsSL https://github.com/MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-linux-amd64-compatible-v1.19.36.gz | gunzip >/tmp/mihomo && chmod +x /tmp/mihomo
  curl -kfsS -A clash-verge/2 '$PAGE/sub' >/tmp/clash.yaml && grep -q hysteria2 /tmp/clash.yaml && /tmp/mihomo -t -d /tmp -f /tmp/clash.yaml"
check "same page works on the foreign server" curl -kfsS -o /dev/null "${PAGE/$I/$F}"
check "panel link is not reachable from outside" not curl -kfsS -d '{"secret":"x","people":[]}' "https://$F:2096/sync"
ID=$(api iran state | python3 -c "import json,sys; print([p['id'] for p in json.load(sys.stdin)['people'] if '<b>' in p['name']][0])")
check "delete a person on foreign" api foreign people/delete "{\"id\":\"$ID\"}"
check "gone on iran too" soon not curl -kfsS "$PAGE"

fi

if [[ $PART == limits || $PART == all ]]; then
echo "--- volume and days"
if [[ $PART == limits ]]; then
  in_m foreign $AT reset boss $PW >/dev/null
  api foreign login boss $PW >/dev/null
  for _ in $(seq 12); do sleep 3; api iran login boss $PW >/dev/null 2>&1 && break; done
  api foreign people/add '{"name":"بابا"}' >/dev/null
  check "the panels are linked" slow api_is iran "'بابا' in names and S['main']['online']"
fi
BID=$(api iran state | python3 -c "import json,sys; print([p['id'] for p in json.load(sys.stdin)['people'] if p['name']=='بابا'][0])")
cat >/srv/iran/root/client.py <<'PY'
import json, sys
sys.path.insert(0, "/opt/alirewa-tunnel/panel"); sys.dont_write_bytecode = True
import panel as P
P.load()
p = next(x for x in P.state["people"] if x["id"] == sys.argv[1])
json.dump({"inbounds": [{"listen": "127.0.0.1", "port": 2401, "protocol": "socks"}],
           "outbounds": [P.client_outbound("shadowsocks", p, P.entry(), "127.0.0.1")]}, open("/tmp/u.json", "w"))
PY
in_m iran python3 /root/client.py "$BID"
in_m iran systemd-run -q --unit=user /opt/alirewa-tunnel/xray run -c /tmp/u.json
use_it() { in_m iran curl -fsS -m 10 -x socks5h://127.0.0.1:2401 -o /dev/null https://www.gstatic.com/generate_204; }
user_is() { api_is "$1" "[p['active'] for p in d['people'] if p['id'] == '$BID'] == [$2]"; }
patient() { slow "$@" || slow "$@"; } # a silent device gives its place up after about two minutes
check "bad volume refused" not api iran people/edit "{\"id\":\"$BID\",\"gb\":\"x\"}"
check "set 30 GB and 30 days" api iran people/edit "{\"id\":\"$BID\",\"gb\":\"30\",\"days\":\"30\"}"
check "limits reach the other server" soon api_is foreign "[p['quota'] for p in d['people'] if p['id'] == '$BID'] == [30 * 2**30]"
check "user connects" slow use_it
check "set a tiny volume" api foreign people/edit "{\"id\":\"$BID\",\"gb\":\"0.000001\"}"
use_it || true
check "used up: cut off on iran" slow user_is iran False
check "used up: cut off on foreign too" slow user_is foreign False
slow not use_it >/dev/null || true
check "the connection really stops" not use_it
sleep 35 # both panels must know the last bytes, the limit here is only 1 KB; nobody watches, so they talk every 20 s
check "reset the usage" api foreign people/edit "{\"id\":\"$BID\",\"reset\":1}"
check "active again on iran" slow user_is iran True
check "no limit again" api iran people/edit "{\"id\":\"$BID\",\"gb\":\"\",\"days\":\"\"}"
check "user connects again" slow use_it
in_m iran systemctl stop user
users_pid() { in_m iran systemctl show -p MainPID --value alirewa-users; }
P1=$(users_pid)
check "add one more person" api iran people/add '{"name":"live","gb":"5","days":"10","wait":"1","monthly":"1"}'
check "nobody else was disconnected for it" test "$P1" = "$(users_pid)"
check "days wait for the first connection" api_is iran "[(p['wait'], p['expires'], p['monthly']) for p in d['people'] if p['name'] == 'live'] == [(10, 0, True)]"

check "the same name is refused" not api iran people/add '{"name":" LIVE "}'
check "names can be changed" api iran people/edit "{\"id\":\"$BID\",\"name\":\"Baba\"}"
check "a template without the user is refused" not api iran label '{"text":"@Alirewa"}'
check "set the name template" api iran label '{"text":"@Alirewa - {user}","support":"@helper"}'
check "the template reaches the other panel" soon api_is foreign "d['label'] == '@Alirewa - {user}' and d['support'] == '@helper'"
check "configs are named after it" api_is foreign "all('%40Alirewa%20-%20' in l['text'] for p in d['people'] for g in p['groups'] for l in g['links'] if l['key'] == 'reality')"
check "Iran is Iran" api_is foreign "S['iran']['place'] == ['ایران', 'Iran']"
check "the country of the foreign server was found" soon api_is iran "S['main']['place'] and len(S['main']['country']) == 2"
check "its flag is served" in_m iran bash -c 'B=$(Alirewa link | cut -d/ -f1-3); curl -kfsS "$B/assets/flags/de.svg" | grep -q "<svg" && ! curl -kfsS "$B/assets/flags/zz.svg"'
echo "--- devices"
# Three phones with three addresses on this machine. The third one comes in through the other server.
cat >/srv/iran/root/phone.py <<'PY'
import json, sys
sys.path.insert(0, "/opt/alirewa-tunnel/panel"); sys.dont_write_bytecode = True
import panel as P
P.load()
p = next(x for x in P.state["people"] if x["id"] == sys.argv[1])
port, where, source = int(sys.argv[2]), sys.argv[3], sys.argv[4]
e = dict(P.entries())[where]
print(json.dumps({"inbounds": [{"listen": "127.0.0.1", "port": port, "protocol": "socks"}],
                  "outbounds": [{"sendThrough": source, **P.client_outbound(sys.argv[5], p, e, e["host"])}]}))
PY
phone() { # number server protocol
  ip addr add "10.9.1$1.1/32" dev lo 2>/dev/null || true
  in_m iran python3 /root/phone.py "$BID" "241$1" "$2" "10.9.1$1.1" "$3" >"/tmp/phone$1.json"
  /srv/foreign/opt/alirewa-tunnel/xray run -c "/tmp/phone$1.json" >/tmp/phone$1.log 2>&1 &
  echo $! >"/tmp/phone$1.pid"
  (while kill -0 "$(cat "/tmp/phone$1.pid")" 2>/dev/null; do rings "$1" || true; sleep 4; done) >/dev/null 2>&1 &
  # apps keep connections open, so the phones do that too
  (while kill -0 "$(cat "/tmp/phone$1.pid")" 2>/dev/null; do
    sleep 15 | timeout 15 curl -sS -x "socks5h://127.0.0.1:241$1" telnet://www.gstatic.com:80 || true; sleep 1
  done) >/dev/null 2>&1 &
}
rings() { curl -fsS -m 6 -x "socks5h://127.0.0.1:241$1" -o /dev/null https://www.gstatic.com/generate_204; }
seen_as() { api_is "$1" "sorted((x['ip'], x['ok']) for p in d['people'] if p['id'] == '$BID' for x in p['devices']) == $2"; }
phone 1 iran shadowsocks; check "first phone connects" soon rings 1
sleep 3
phone 2 iran hysteria; check "second phone connects" soon rings 2
check "both are listed with their address" soon seen_as iran "[('10.9.11.1', True), ('10.9.12.1', True)]"
check "the foreign panel shows them too" soon seen_as foreign "[('10.9.11.1', True), ('10.9.12.1', True)]"
phone 3 main hysteria
check "third phone is over the limit on both panels" slow seen_as foreign "[('10.9.11.1', True), ('10.9.12.1', True), ('10.9.13.1', False)]"
slow not rings 3 >/dev/null || true
check "third phone is cut off" not rings 3
check "first phone still works" rings 1
check "second phone still works" rings 2
check "allow three devices" api iran people/edit "{\"id\":\"$BID\",\"devices\":\"3\"}"
check "third phone is back" slow rings 3
check "back to two devices" api iran people/edit "{\"id\":\"$BID\",\"devices\":\"2\"}"
slow not rings 3 >/dev/null || true
check "cut off again" not rings 3
kill "$(cat /tmp/phone1.pid)"
check "a place gets free when the first phone leaves" patient rings 3
echo "--- activity"
opened() { api "$1" activity "{\"server\":\"$2\",\"id\":\"$BID\"}" | python3 -c "
import json,sys
d=json.load(sys.stdin); print(d)
sys.exit(0 if any(x[1] == 'www.gstatic.com' and x[3] == '$3' for x in d['last']) and any(x[0] == 'www.gstatic.com' for x in d['sites']) else 1)"; }
check "nothing is recorded by default" in_m iran bash -c 'test ! -s /run/alirewa-users/access.log && test ! -e /var/lib/alirewa-activity.json'
check "record one user" api iran people/log "{\"id\":\"$BID\"}"
check "phones still connect" slow rings 2
check "the iran server lists what was opened" slow opened iran iran 10.9.12.1
check "and the foreign server too, seen from iran" slow opened iran main 10.9.13.1
check "a backup does not carry it" in_m iran bash -c 'curl -kfsS -b /root/jar "$(Alirewa link)api/backup" | tar tz | grep -q panel.json && ! curl -kfsS -b /root/jar "$(Alirewa link)api/backup" | tar tz | grep -q activity'
check "clear it" api iran activity/clear "{\"id\":\"$BID\"}"
check "stop recording" api iran people/log "{\"id\":\"$BID\"}"
check "no log is written any more" in_m iran bash -c 'sleep 8; test ! -s /run/alirewa-users/access.log'
check "phones connect after that" slow rings 2
check "block malware from the iran panel" api iran guard '{"key":"bad"}'
check "the other server does it too" soon api_is foreign "d['guard'] == {'bad': True, 'ads': False}"
check "the lists are in the config of both" bash -c "grep -q 'ext:security.dat:malware' /srv/iran/etc/alirewa-tunnel/users.json"
check "block ads as well" api foreign guard '{"key":"ads"}'
check "iran blocks ads" soon grep -q category-ads-all /srv/iran/etc/alirewa-tunnel/users.json
check "phones still connect" slow rings 2
check "free traffic can be set" api iran free '{"server":"iran","gb":"100"}'
check "traffic of the month" api_is iran "S['iran']['traffic']['month']['free'] == 100 and S['iran']['traffic']['month']['in'] > 0"
echo "--- telegram bot, against a stand-in for Telegram"
cat >/srv/foreign/root/tg.py <<'PY'
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import time
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body, method = self.rfile.read(int(self.headers["Content-Length"])).decode(), self.path.rsplit("/", 1)[1]
        out = {"username": "alirewa_test_bot"} if method == "getMe" else {}
        if method == "getUpdates":
            out = []
            if os.path.exists("/root/tg.in"):
                out = [{"update_id": int(time.time()), "message": {"chat": {"id": 7000, "type": "private"}, "from": {"id": 7000}, "text": open("/root/tg.in").read()}}]
                os.unlink("/root/tg.in")
            else:
                time.sleep(1)
        elif method == "sendMessage":
            open("/root/tg.out", "a").write(body + "\n")
        data = json.dumps({"ok": True, "result": out}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()
PY
in_m foreign bash -c 'mkdir -p /etc/systemd/system/alirewa-panel.service.d; printf "[Service]\nEnvironment=ALIREWA_TG=http://127.0.0.1:8099\n" >/etc/systemd/system/alirewa-panel.service.d/tg.conf; systemctl daemon-reload; systemctl restart alirewa-panel; systemd-run -q --unit=tg python3 /root/tg.py; sleep 1; for _ in $(seq 30); do curl -so /dev/null http://127.0.0.1:2095/ && break; sleep 1; done'
BOT="123456:$(printf 'Ab%.0s' $(seq 18))"
bot_new() { api "$1" bot/create "{\"server\":\"main\",\"token\":\"$2\",\"admins\":\"4200\"}"; }
check "a wrong token is refused" not bot_new iran nonsense
check "create the bot from the iran panel" soon bot_new iran "$BOT"
check "the token stays hidden" bash -c "! grep -q '$BOT' /tmp/out && ! grep -rq '$BOT' /srv/iran/etc/alirewa-tunnel && [ \$(stat -c %a /srv/foreign/etc/alirewa-tunnel/telegram.json) = 600 ]"
check "the iran panel sees the bot" soon api_is iran "S['main']['bot']['name'] == 'alirewa_test_bot'"
printf 'https://example.com/u/%s/sub' "$(api iran state | python3 -c "import json,sys; print(next(p['token'] for p in json.load(sys.stdin)['people'] if p['id'] == '$BID'))")" >/srv/foreign/root/tg.in
check "a user connects with the link" soon api_is iran "S['main']['bot']['users'] == 1"
check "and sees the subscription" soon grep -q '"chat_id": 7000' /srv/foreign/root/tg.out
check "an announcement from the iran panel" api iran bot/say '{"server":"main","text":"Hello from the panel"}'
check "the user gets it" soon grep -q 'Hello from the panel' /srv/foreign/root/tg.out
check "the token is in no log" in_m foreign bash -c "! journalctl --no-pager | grep -q '$BOT'"
check "remove the bot" api iran bot/remove '{"server":"main"}'
check "it is gone" soon api_is iran "not S['main']['bot']"
check "and can be made again without a restart" bot_new iran "$BOT"
check "it is back" soon api_is iran "S['main']['bot']['name'] == 'alirewa_test_bot'"
check "remove it again" api iran bot/remove '{"server":"main"}'
api iran live >/tmp/live || true
check "who is online and the load, in one small answer" python3 -c "import json; d=json.load(open('/tmp/live')); assert len(d['servers']) == 2 and d['people']['$BID']['devices'] and 'cpu' in d['servers'][0]['machine']"
kill "$(cat /tmp/phone2.pid)" "$(cat /tmp/phone3.pid)"

fi

if [[ $PART == panel || $PART == all ]]; then
echo "--- tunnel cut: each panel keeps working alone"
cut -i ve-iran -o ve-foreign; cut -i ve-foreign -o ve-iran
check "iran panel answers during the cut" api iran people/add '{"name":"Sara"}'
check "foreign panel answers during the cut" api foreign people/add '{"name":"Reza"}'
heal
both() { api_is iran "'Sara' in names and 'Reza' in names" && api_is foreign "'Sara' in names and 'Reza' in names"; }
for _ in $(seq 40); do both >/dev/null 2>&1 && break; sleep 2; done
check "lists merged" both

echo "--- sites, domain, command"
check "domain with wrong DNS refused" not api iran domain '{"domain":"debian.org"}'
check "site on a domain is proxied" in_m iran bash -c '
  echo "10.9.2.2 site.test" >>/etc/hosts; mkdir -p /tmp/w; echo hello-site >/tmp/w/index.html
  systemd-run -q --unit=site -p WorkingDirectory=/tmp/w python3 -m http.server 3001 --bind 127.0.0.1; sleep 1
  /root/api.sh sites/add "{\"domain\":\"site.test\",\"port\":3001}" >/dev/null && grep -q "site.test {" /etc/caddy/Caddyfile && curl -sI http://site.test/ | grep -qi "location: https://site.test"'
check "site from a ZIP" in_m iran bash -c '
  echo "10.9.2.2 zip.test" >>/etc/hosts; cd /tmp
  python3 -c "
import zipfile
z = zipfile.ZipFile(\"s.zip\", \"w\"); z.writestr(\"my/index.html\", \"hello-zip\"); z.writestr(\"my/a/b.txt\", \"x\"); z.writestr(\"my/../../evil\", \"x\")"
  up() { curl -ksS --fail-with-body -b /root/jar -H "X-Panel: $1" --data-binary @/tmp/s.zip "$(Alirewa link)api/sites/upload?domain=$2" >/dev/null; }
  ! up 0 zip.test && ! up 1 debian.org && up 1 zip.test && up 1 zip.test || exit 1
  D=/var/lib/alirewa-sites; find $D; test ! -e $D/evil && test ! -e /var/lib/evil && test -f $D/zip.test/a/b.txt &&
  grep -q "root \* $D/zip.test" /etc/caddy/Caddyfile && runuser -u caddy -- cat $D/zip.test/index.html | grep -q hello-zip'
check "showcase site" in_m iran bash -c '
  echo "10.9.2.2 show.test" >>/etc/hosts
  ! /root/api.sh sites/add "{\"kind\":\"showcase\",\"domain\":\"show.test\",\"contact\":\"javascript:1\"}" >/dev/null || exit 1
  /root/api.sh sites/add "{\"kind\":\"showcase\",\"domain\":\"show.test\",\"name\":\"Nama <b>\",\"contact\":\"a@b.ir\"}" >/dev/null || exit 1
  D=/var/lib/alirewa-sites/show.test; grep -q "Nama &lt;b&gt;" $D/index.html && grep -q "mailto:a@b.ir" $D/index.html && ! grep -rq "{{" $D --include=*.html &&
  grep -q "show.test {" /etc/caddy/Caddyfile && runuser -u caddy -- cat $D/vazirmatn.woff2 >/dev/null'
check "app downloads are read from GitHub" in_m iran bash -c 'for _ in $(seq 30); do test -s /etc/alirewa-tunnel/apps.json && break; sleep 2; done
  /root/api.sh state | grep -oE "github.com/2dust/v2rayNG/releases/download/[^\"]+universal.apk"'
check "app icon" in_m iran bash -c 'curl -kfsSI -X GET "$(Alirewa link | cut -d/ -f1-3)/assets/v2rayng.png" | grep -qi image/png'
check "remove a site" in_m iran bash -c '/root/api.sh sites/delete "{\"domain\":\"zip.test\"}" >/dev/null && test ! -e /var/lib/alirewa-sites/zip.test'
check "logs in the panel" bash -c "$(declare -f in_m api); api iran logs | grep -q xray"
check "backup and restore in the panel" in_m iran bash -c 'U=$(Alirewa link); cd /tmp
  curl -kfsS -b /root/jar "${U}api/backup" -o b.tgz && tar tzf b.tgz | grep -q panel.json &&
  curl -ksS --fail-with-body -b /root/jar -H "X-Panel: 1" --data-binary @b.tgz "${U}api/restore" >/dev/null &&
  for _ in $(seq 30); do sleep 1; systemctl is-active -q alirewa-job || break; done; ! systemctl is-failed -q alirewa-job && test ! -e /var/lib/alirewa-restore.tar.gz'
sleep 3; api iran login boss $PW >/dev/null || true
check "restart the iran server from the foreign panel" soon api foreign service '{"server":"iran","do":"restart"}'
sleep 12
check "iran is back after the restart" recovers
api iran login boss $PW >/dev/null || true
# Behind the web server: the domain is set by hand because a real certificate needs a real domain
web_way() { in_m iran bash -c '
  cd /etc/alirewa-tunnel; cp panel.json /root/p.bak; systemctl stop alirewa-panel
  python3 - "$1" "$2" "$3" <<PY
import json, sys
kind, port, more = sys.argv[1:]
d = json.load(open("panel.json")); d["domain"] = "vpn.test"; json.dump(d, open("panel.json", "w"))
json.dump({"inbounds": [{"listen": "127.0.0.1", "port": 2400, "protocol": "socks"}], "outbounds": [{"protocol": "vless",
  "settings": {"address": "127.0.0.1", "port": int(port), "id": d["testers"][0]["uuid"], "encryption": "none"},
  "streamSettings": {"network": kind, kind + "Settings": {"path": d["keys"]["ws_path"] + more, "headers": {"X-Forwarded-For": "10.9.14.1"}}}}]}, open("/tmp/ws.json", "w"))
PY
  python3 -I /opt/alirewa-tunnel/panel/panel.py apply; systemd-run -q --unit=ws /opt/alirewa-tunnel/xray run -c /tmp/ws.json; sleep 3
  curl -fsS -m 10 -x socks5h://127.0.0.1:2400 -o /dev/null https://www.gstatic.com/generate_204 &&
  /opt/alirewa-tunnel/xray api statsonlineiplist --server=127.0.0.1:2093 -all | tee /dev/stderr | grep -q 10.9.14.1; rc=$?
  systemctl stop ws; cp /root/p.bak panel.json; python3 -I /opt/alirewa-tunnel/panel/panel.py apply; systemctl start alirewa-panel; exit $rc' _ "$@"; }
check "websocket connects" web_way ws 2094 ""
check "xhttp connects" web_way xhttp 2092 -x
check "numbered menu opens" bash -c "$(declare -f in_m); printf '1\n0\n' | in_m iran script -qec Alirewa /dev/null >/tmp/menu; cat /tmp/menu; grep -q '6) Update' /tmp/menu && grep -q 'Docker' /tmp/menu && ! grep -qi 'bot\|Cloudflare' /tmp/menu && grep -q 'exit IP' /tmp/menu"
check "backup" in_m iran $AT backup
check "stop" in_m iran $AT stop
check "stopped" not in_m iran systemctl is-active alirewa-panel
check "start" in_m iran $AT start
check "update keeps people" in_m iran bash /root/alirewa/install.sh
sleep 3
check "login again" api iran login boss $PW
check "people are still there" api_is iran "'Sara' in names and 'Reza' in names"
check "restore a backup" in_m iran bash -c 'Alirewa restore /root/alirewa-backup-*.tar.gz'
sleep 2; api iran login boss $PW >/dev/null

echo "--- one server only"
check "remove the foreign server" api iran tunnel/remove '{"name":"main"}'
check "iran keeps working alone" api_is iran "S['iran']['tunnel']['exit'] == 'direct' and list(S) == ['iran']"
check "add it back from the panel" api iran tunnel/add "{\"token\":\"$TOKEN\"}"
check "tunnel is back" recovers
in_m iran systemctl stop alirewa-tunnel alirewa-users alirewa-panel
check "foreign works without iran" all_ok foreign
check "foreign forgets the iran server" api foreign tunnel/forget '{}'
check "only foreign is left" api_is foreign "list(S) == ['main']"
in_m iran systemctl start alirewa-tunnel alirewa-users alirewa-panel
check "iran comes back by itself" soon api_is foreign "S['iran']['online']"
echo "memory (bytes):"; for m in foreign iran; do for u in alirewa-tunnel alirewa-users alirewa-panel caddy; do echo "  $m $u $(in_m $m systemctl show -p MemoryCurrent --value $u)"; done; done
check "no panel crashes" not bash -c "$(declare -f in_m); { in_m iran journalctl -u alirewa-panel --no-pager; in_m foreign journalctl -u alirewa-panel --no-pager; } | grep -A8 -E 'Traceback|Error'"
fi

if [[ $PART == ops || $PART == all ]]; then
echo "--- operations"
check "pin xhttp" in_m iran $AT use t-main-xhttp
check "pinned path works" recovers
check "unknown path is refused" not in_m iran $AT use t-main-nope
check "still works after refused change" recovers
check "back to auto" in_m iran $AT use auto
in_m foreign systemctl kill -s KILL alirewa-tunnel || true # a helper process may be gone already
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
check "second server path works" bash -c "$(declare -f in_m); in_m iran $AT test tunnel | grep 't-backup-reality ' | grep -q OK"
check "remove the second server" in_m iran $AT remove backup
T3=$(python3 - "$TOKEN" <<'PY'
import base64, json, sys
b = sys.argv[1][4:]
d = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
d["name"] = "third"
print("AT1." + base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("="))
PY
)
check "a server with the same reverse port joins with three paths" bash -c "$(declare -f in_m); in_m iran $AT add '$T3' && test \$(in_m iran $AT paths | grep -c t-third-) = 3 && test \$(in_m iran $AT paths | grep -c t-main-) = 4"
check "remove the third server" in_m iran $AT remove third
check "first server still works" recovers
check "100 MB download" in_m iran curl -fsS -m 60 -x socks5h://127.0.0.1:2080 -o /dev/null "http://cachefly.cachefly.net/100mb.test"
check "service memory under 300 MB" bash -c "
  p=\$(nsenter -t \$(machinectl show iran -p Leader --value) -a systemctl show -p MemoryCurrent --value alirewa-tunnel); echo \$p; test \$p -lt 300000000"
in_m iran systemctl show -p MemoryCurrent alirewa-tunnel

[[ -z ${ALIREWA_BRANCH:-} || $ALIREWA_BRANCH == */* ]] ||
  check "update from GitHub" in_m foreign env ALIREWA_BRANCH="$ALIREWA_BRANCH" $AT update
check "works after the update" recovers
check "uninstall iran" in_m iran $AT uninstall --yes
check "nothing left behind" in_m iran sh -c '! ls -d /opt/alirewa-tunnel /etc/alirewa-tunnel 2>/dev/null | grep .'

echo "--- a single server"
check "uninstall foreign" in_m foreign $AT uninstall --yes
check "install as the only server" in_m foreign bash /root/repo/install.sh single --public-ip $F
check "no tunnel is running" not in_m foreign systemctl is-active alirewa-tunnel
check "set a login" in_m foreign $AT reset boss $PW
check "login" api foreign login boss $PW
check "every protocol connects" all_ok foreign
check "the panel knows it is alone" api_is foreign "len(S) == 1 and d['servers'][0]['single'] and names == ['me']"
check "a website on port 443" in_m foreign bash -c 'echo "10.9.1.2 only.test" >>/etc/hosts
  /root/api.sh sites/add "{\"kind\":\"showcase\",\"domain\":\"only.test\"}" >/dev/null && sleep 2 && ss -Hltn "sport = :443" | grep -q .'
check "tunnel refused while the site uses 443" not api foreign tunnel/open '{}'
check "remove the site" api foreign sites/delete '{"domain":"only.test"}'
check "turn the tunnel on later" api foreign tunnel/open '{}'
check "there is a token for an Iran server" bash -c "$(declare -f in_m); in_m foreign $AT token | grep -q ^AT1"
check "update keeps it" in_m foreign bash /root/repo/install.sh
check "me is still there" bash -c "$(declare -f in_m api); api foreign login boss $PW >/dev/null; api foreign state | grep -q '\"me\"'"
check "no panel crashes" not bash -c "$(declare -f in_m); in_m foreign journalctl -u alirewa-panel --no-pager | grep -A8 -E 'Traceback|Error'"
fi

if ((fails)); then
  echo "--- logs"; for m in foreign iran; do in_m $m journalctl -u alirewa-tunnel -u alirewa-users -u alirewa-panel -u caddy -n 40 --no-pager || true; done
  echo "$fails check(s) failed"; exit 1
fi
echo "ALL PASSED"
