#!/usr/bin/env bash
# Alirewa VPN: family VPN with a web panel, and a multi-path tunnel between a
# foreign server and an optional Iran server.
#
#   bash install.sh            asks which server this is and does the rest
#   bash install.sh foreign    first, on the server outside Iran
#   bash install.sh iran       then, on the server in Iran
#   bash install.sh single     one server only, no tunnel
set -euo pipefail

VERSION="0.5.0"
XRAY_VERSION="v26.12.22"
SHA_AMD64="70d9c5eaee8950b117c1a00ee118ae1e65d3bfd4217c7447a4b37b0cb9d7d34e"
SHA_ARM64="8285bb6947cd549abdee391ec022860bdf1230a410b4fc57bd2ecbedbe9c4bd6"
REPO="Alirewa/Alirewa-VPN-Panel"

APP=/opt/alirewa-tunnel
ETC=/etc/alirewa-tunnel
BIN=/usr/local/bin/Alirewa
UNIT=/etc/systemd/system/alirewa-tunnel.service
SERVICE=alirewa-tunnel
SOCKS_PORT=2080
PANEL_UNIT=/etc/systemd/system/alirewa-panel.service
USERS_UNIT=/etc/systemd/system/alirewa-users.service
USER_PORTS="80/tcp 2096/tcp 2053/tcp 2054/tcp 2054/udp 2055/udp 51820/udp"
SNI_CANDIDATES="www.samsung.com www.nvidia.com www.oracle.com www.microsoft.com"

# Short output: one line for each finished step, more only when something needs attention.
TICK=OK B="" D="" G="" Y="" R="" N="" WIPE=""
if [[ -t 1 && ${TERM:-dumb} != dumb ]]; then
  B=$'\033[1m' D=$'\033[2m' G=$'\033[32m' Y=$'\033[33m' R=$'\033[31m' N=$'\033[0m' WIPE=$'\r\033[K'
  [[ $TERM == linux ]] || TICK='✓' # provider consoles have no such letter
fi
say()  { if [[ -n $WIPE ]]; then printf '%s  %s%s...%s' "$WIPE" "$D" "$*" "$N"; else printf '  %s...\n' "$*"; fi; }
ok()   { printf '%s  %s%s%s %s\n' "$WIPE" "$G" "$TICK" "$N" "$*"; }
warn() { printf '%s  %s!%s  %s\n' "$WIPE" "$Y" "$N" "$*" >&2; }
die()  { printf '%s%sERR%s %s\n' "$WIPE" "$R" "$N" "$*" >&2; exit 1; }
row()  { printf '  %s%-10s%s %s\n' "$D" "$1" "$N" "$2"; }
title() { printf '%s\n  %s%s%s\n\n' "$WIPE" "$B" "$*" "$N"; }

need_root() { [[ $EUID -eq 0 ]] || die "Run as root (sudo -i)."; }

usage() {
  cat <<EOF
Alirewa VPN $VERSION

Install:
  install.sh                     finds out where the server is, then asks little
  install.sh foreign [--iran-ip IP] [--name NAME] [--public-ip IP] [--sni DOMAIN]
  install.sh iran [--token TOKEN] [--public-ip IP]
  install.sh single [--public-ip IP]     one server outside Iran, no tunnel

Foreign tunnel ports: --reality-port 443 --xhttp-port 8443 --hysteria-port 443 --reverse-port 2087

On the server, type:  Alirewa          a numbered menu
or directly:
  Alirewa status | start | stop | restart | logs
  Alirewa link                   address of the web panel
  Alirewa reset                  new panel username and password
  Alirewa domain NAME            connect a domain, with an SSL certificate
  Alirewa clean-ip [IP]          find fast Cloudflare addresses, or set one
  Alirewa ports                  ports to open in the provider firewall
  Alirewa bbr                    turn on BBR and network tuning
  Alirewa test                   test the tunnel, the protocols and filtered sites
  Alirewa route both|iran|direct     how users connect: plan B is "direct"
  Alirewa use auto|PATH          automatic tunnel path, or pin one (Iran)
  Alirewa add TOKEN | remove NAME    foreign servers (Iran)
  Alirewa token                  token for the Iran server (foreign)
  Alirewa iran-ip IP|none        address of the Iran server (foreign)
  Alirewa tgbot | tgbot off      create or remove the Telegram bot (foreign)
  Alirewa docker-proxy on|off    Docker pulls images through the tunnel (Iran)
  Alirewa backup | restore FILE
  Alirewa update                 newest version, keeps people and settings
  Alirewa uninstall
EOF
}

# ---------------------------------------------------------------- packages

install_deps() {
  local missing=() c
  for c in curl unzip openssl python3 caddy qrencode; do
    command -v "$c" >/dev/null || missing+=("$c")
  done
  [[ -d /etc/ssl/certs ]] || missing+=(ca-certificates)
  ((${#missing[@]})) || return 0
  command -v apt-get >/dev/null || die "Install these first: ${missing[*]}"
  say "Packages"
  local log=/var/log/alirewa-install.log
  apt-get update -qq >"$log" 2>&1 || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" ca-certificates >>"$log" 2>&1 ||
    die "Could not install: ${missing[*]}. Details: $log"
  ok "Packages"
}

# install.sh needs the panel files next to it. When it was started alone, get the whole repo.
need_files() {
  local here tmp
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || pwd)"
  [[ ! -f "$here/panel/panel.py" ]] || return 0
  say "Downloading"
  tmp=$(mktemp -d)
  local url="https://github.com/$REPO/archive/refs/heads/${ALIREWA_BRANCH:-main}.tar.gz"
  curl -fsSL --connect-timeout 15 -m 120 -o "$tmp/r.tgz" "$url" 2>/dev/null ||
    curl -fsSL -m 180 -x "http://127.0.0.1:$SOCKS_PORT" -o "$tmp/r.tgz" "$url" 2>/dev/null ||
    die "GitHub is not reachable from here. Use the offline steps in the README."
  tar xzf "$tmp/r.tgz" -C "$tmp"
  rm -rf "$APP/src"
  mkdir -p "$APP"
  mv "$tmp"/Alirewa-VPN-* "$APP/src"
  rm -rf "$tmp"
  printf '%s' "$WIPE"
  exec bash "$APP/src/install.sh" "$@"
}

install_xray() {
  local asset sha zip="" tmp here f
  case "$(uname -m)" in
    x86_64)  asset=Xray-linux-64.zip;        sha=$SHA_AMD64 ;;
    aarch64) asset=Xray-linux-arm64-v8a.zip; sha=$SHA_ARM64 ;;
    *) die "Unsupported CPU: $(uname -m)" ;;
  esac
  mkdir -p "$APP"
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || pwd)"
  for f in "$here/$asset" "$PWD/$asset" "/root/$asset" "$APP/$asset"; do
    if [[ -f "$f" ]] && echo "$sha  $f" | sha256sum -c --status; then zip="$f"; break; fi
  done
  tmp="$(mktemp -d)"
  if [[ -z "$zip" ]]; then
    say "Xray"
    curl -fL --connect-timeout 15 --speed-limit 2000 --speed-time 40 --retry 2 -sS -o "$tmp/$asset" \
      "https://github.com/XTLS/Xray-core/releases/download/$XRAY_VERSION/$asset" ||
      die "GitHub is not reachable. Copy $asset ($XRAY_VERSION) next to install.sh and run again."
    echo "$sha  $tmp/$asset" | sha256sum -c --status || die "Checksum mismatch, file rejected."
    zip="$tmp/$asset"
  fi
  unzip -qo "$zip" xray geoip.dat geosite.dat -d "$tmp/x"
  install -m 755 "$tmp/x/xray" "$APP/xray.new"
  mv -f "$APP/xray.new" "$APP/xray"
  install -m 644 "$tmp/x/geoip.dat" "$tmp/x/geosite.dat" "$APP/"
  [[ "$zip" -ef "$APP/$asset" ]] || cp -f "$zip" "$APP/$asset"
  rm -rf "$tmp"
  ok "Xray ${XRAY_VERSION#v}"
}

install_self() {
  local src="${BASH_SOURCE[0]:-}"
  [[ "$src" -ef "$BIN" ]] || install -m 755 "$src" "$BIN"
  ln -sf "$BIN" /usr/local/bin/alirewa
  rm -f /usr/local/bin/alirewa-tunnel
  src="$(cd "$(dirname "$src")" && pwd)"
  rm -rf "$APP/sites" "$APP/showcase" "$APP/panel"
  cp -r "$src/showcase" "$src/panel" "$APP/"
  chmod -R u=rwX,go=rX "$APP/showcase" "$APP/panel"
  # Everything the Iran server needs when it cannot reach GitHub, in one file.
  tar czf "$APP/bundle.tar.gz" --transform 's,^,alirewa/,' -C "$src" install.sh panel showcase -C "$APP" "$(basename "$APP"/Xray-*.zip)"
}

tune_kernel() {
  modprobe tcp_bbr 2>/dev/null || true
  cat >/etc/sysctl.d/90-alirewa-tunnel.conf <<'EOF'
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.core.rmem_max = 8388608
net.core.wmem_max = 8388608
net.ipv4.tcp_mtu_probing = 1
net.ipv4.tcp_slow_start_after_idle = 0
EOF
  sysctl -q -p /etc/sysctl.d/90-alirewa-tunnel.conf >/dev/null 2>&1 ||
    true
}

install_unit() {
  id alirewa-tunnel >/dev/null 2>&1 ||
    useradd --system --no-create-home --shell /usr/sbin/nologin alirewa-tunnel
  cat >"$UNIT" <<EOF
[Unit]
Description=alirewa-tunnel (Xray)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
User=alirewa-tunnel
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
Environment=XRAY_LOCATION_ASSET=$APP
ExecStart=$APP/xray run -c $ETC/config.json
Restart=always
RestartSec=3
LimitNOFILE=1048576

[Install]
WantedBy=multi-user.target
EOF
  sed -e 's/^Description=.*/Description=Alirewa VPN connections (Xray)/' -e 's/config\.json/users.json/' -e 's/^PrivateTmp=true/&\nRuntimeDirectory=alirewa-users\nRuntimeDirectoryMode=0750/' "$UNIT" >"$USERS_UNIT"
  cat >"$PANEL_UNIT" <<EOF
[Unit]
Description=Alirewa VPN panel
After=network-online.target alirewa-users.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 -I $APP/panel/panel.py serve
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectHome=true
PrivateTmp=true
MemoryMax=250M

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
}

open_port() { # port/proto [source]
  command -v ufw >/dev/null || return 0
  ufw status 2>/dev/null | grep -q '^Status: active' || return 0
  if [[ -n "${2:-}" ]]; then
    ufw allow from "$2" to any port "${1%/*}" proto "${1#*/}" >/dev/null
  else
    ufw allow "$1" >/dev/null
  fi
}

port_busy() { # port tcp|udp ; our own service does not count
  local flag=-ltnp
  [[ $2 == udp ]] && flag=-lunp
  ss -H $flag "sport = :$1" 2>/dev/null | grep -v -e '"xray"' -e '"caddy"' | grep -q .
}

check_web_ports() {
  local p
  for p in 80 2096; do
    ! port_busy $p tcp || die "TCP port $p is used by another program (nginx, apache?). Stop it first."
  done
}

# ------------------------------------------------------------ config builder

# Everything that touches JSON lives here. Secrets go through files, not argv.
py() {
  ETC="$ETC" SOCKS_PORT="$SOCKS_PORT" python3 -I - "$@" <<'PY'
import base64, glob, ipaddress, json, os, socket, sys, uuid
ETC = os.environ["ETC"]
SOCKS = int(os.environ["SOCKS_PORT"])
METHODS = ["reality", "xhttp", "hysteria", "reverse"]

def load(p):
    with open(p) as f:
        return json.load(f)

def save(p, d):
    tmp = p + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, p)

SOCKOPT = {"tcpKeepAliveIdle": 30, "tcpKeepAliveInterval": 15, "tcpUserTimeout": 20000}
LOG = {"loglevel": "warning", "access": "none"}
POLICY = {"levels": {"0": {"handshake": 8, "connIdle": 600}}}

BLOCK = {"tag": "block", "protocol": "freedom",
         "settings": {"firewall": [{"action": "block", "delay": 0, "logLevel": "none"}]}}

def reality_server(t, network="raw"):
    s = {"network": network, "security": "reality", "sockopt": SOCKOPT,
         "realitySettings": {"target": t["sni"] + ":443", "serverNames": [t["sni"]],
                             "privateKey": t["priv"], "shortIds": [t["sid"]]}}
    if network == "xhttp":
        s["xhttpSettings"] = {"path": t["path"]}
    return s

def reality_client(t, network="raw"):
    s = {"network": network, "security": "reality", "sockopt": SOCKOPT,
         "realitySettings": {"serverName": t["sni"], "fingerprint": "chrome",
                             "password": t["pub"], "shortId": t["sid"]}}
    if network == "xhttp":
        s["xhttpSettings"] = {"path": t["path"], "mode": "auto"}
    return s

# The reverse listener runs on the Iran side. REALITY would have to dial its target
# site from there, which fails exactly when outbound is blocked, so this path uses
# TLS with a pinned self-signed certificate instead.
def reverse_server(s):
    return {"network": "raw", "security": "tls", "sockopt": SOCKOPT,
            "tlsSettings": {"minVersion": "1.3", "certificates": [
                {"certificate": s["rcert"].splitlines(), "key": s["rkey"].splitlines()}]}}

def reverse_client(s):
    return {"network": "raw", "security": "tls", "sockopt": SOCKOPT,
            "tlsSettings": {"serverName": s["sni"], "fingerprint": "chrome",
                            "pinnedPeerCertSha256": s["rcertsha"]}}

# The IPv6 twin of the reverse path has an id of its own, made from the first one,
# so each of the two is checked alone and old tokens keep working.
def ruuid6(s):
    return str(uuid.uuid5(uuid.UUID(s["ruuid"]), "v6"))

def reverse_link(s, addr, user, tag):
    return {"tag": tag + "-link", "protocol": "vless",
            "settings": {"address": addr, "port": s["p_reverse"], "id": user,
                         "encryption": "none", "flow": "xtls-rprx-vision", "reverse": {"tag": tag}},
            "streamSettings": reverse_client(s)}

def foreign(s):
    cfg = {
        "log": LOG, "policy": POLICY,
        "inbounds": [
            {"tag": "reality", "port": s["p_reality"], "protocol": "vless",
             "settings": {"decryption": "none",
                          "users": [{"id": s["uuid"], "flow": "xtls-rprx-vision"}]},
             "streamSettings": reality_server(s)},
            {"tag": "xhttp", "port": s["p_xhttp"], "protocol": "vless",
             "settings": {"decryption": "none", "users": [{"id": s["uuid"]}]},
             "streamSettings": reality_server(s, "xhttp")},
            {"tag": "hysteria", "port": s["p_hysteria"], "protocol": "hysteria",
             "settings": {"version": 2, "users": [{"auth": s["hyauth"]}]},
             "streamSettings": {
                 "network": "hysteria", "security": "tls",
                 "hysteriaSettings": {"version": 2},
                 "tlsSettings": {"alpn": ["h3"], "certificates": [
                     {"certificateFile": ETC + "/cert.pem", "keyFile": ETC + "/key.pem"}]}}},
        ],
        "outbounds": [
            # Xray blocks everything that arrives through a reverse link unless a rule
            # allows it. Public targets are allowed, private ranges stay blocked.
            {"tag": "direct", "protocol": "freedom", "settings": {"firewall": [
                {"action": "block", "ip": ["geoip:private"]}, {"action": "allow"}]}},
            BLOCK,
            # The Iran panel reaches this panel through the tunnel, by a name that only exists here.
            {"tag": "panel", "protocol": "freedom", "settings": {"redirect": "127.0.0.1:2095", "firewall": [
                {"action": "allow", "ip": ["127.0.0.1"], "port": "2095"}, {"action": "block"}]}},
        ],
        "routing": {"domainStrategy": "IPIfNonMatch", "rules": [
            {"domain": ["full:panel.alirewa.internal"], "outboundTag": "panel"},
            {"ip": ["geoip:private"], "outboundTag": "block"},
            {"port": "25", "outboundTag": "block"},
            {"inboundTag": ["reality", "xhttp", "hysteria", "reverse", "reverse6"], "outboundTag": "direct"},
        ]},
    }
    if s["iran_ip"]:
        cfg["outbounds"].append(reverse_link(s, s["iran_ip"], s["ruuid"], "reverse"))
    if s.get("iran_ip6") and ipv6(s["iran_ip6"]):
        cfg["outbounds"].append(reverse_link(s, s["iran_ip6"], ruuid6(s), "reverse6"))
    return cfg

def ipv6(to="2606:4700:4700::1111"):
    """The public IPv6 address this machine would use, or nothing. Sends no packet."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as c:
            c.connect((to, 443))
            a = c.getsockname()[0]
        return a if ipaddress.ip_address(a).is_global else ""
    except OSError:
        return ""

# A blocked IPv4 address often still works over IPv6, so the same paths exist a second time
# when both servers have it. "v6" is decided when the config is built.
def methods(s):
    four = [m for m in METHODS if m != "reverse" or not s.get("no_reverse")]
    return four + [m + "6" for m in four if s.get("v6")]

def client_outbounds(s):
    out = family(s, s["ip"])
    if s.get("v6"):
        for o in family(s, s["ip6"]):
            o["tag"] += "6"
            out.append(o)
    return out

def family(s, addr):
    n = s["name"]
    return [
        {"tag": f"t-{n}-reality", "protocol": "vless",
         "settings": {"address": addr, "port": s["p_reality"], "id": s["uuid"],
                      "encryption": "none", "flow": "xtls-rprx-vision-udp443"},
         "streamSettings": reality_client(s)},
        {"tag": f"t-{n}-xhttp", "protocol": "vless",
         "settings": {"address": addr, "port": s["p_xhttp"], "id": s["uuid"], "encryption": "none"},
         "streamSettings": reality_client(s, "xhttp")},
        {"tag": f"t-{n}-hysteria", "protocol": "hysteria",
         "settings": {"version": 2, "address": addr, "port": s["p_hysteria"]},
         "streamSettings": {
             "network": "hysteria", "security": "tls",
             "hysteriaSettings": {"version": 2, "auth": s["hyauth"]},
             "tlsSettings": {"serverName": s["sni"], "alpn": ["h3"],
                             "pinnedPeerCertSha256": s["certsha"]}}},
    ]

def servers():
    return [load(p) for p in sorted(glob.glob(ETC + "/servers/*.json"))]

def iran():
    srv = servers()
    for s in srv:
        six = bool(s.get("ip6") and ipv6(s["ip6"]))
        if six != bool(s.get("v6")):
            s["v6"] = six
            save(f"{ETC}/servers/{s['name']}.json", s)
    try:
        with open(ETC + "/mode") as f:
            mode = f.read().strip() or "auto"
    except FileNotFoundError:
        mode = "auto"
    inb = [{"tag": "socks", "listen": "127.0.0.1", "port": SOCKS, "protocol": "socks",
            "settings": {"udp": True},
            "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "routeOnly": True}}]
    out, rules, tags = [], [], []
    for s in srv:
        out += client_outbounds(s)
        tags += [f"t-{s['name']}-{m}" for m in methods(s)]
        if s.get("no_reverse"):
            continue
        inb.append({"tag": f"rev-{s['name']}", "port": s["p_reverse"], "protocol": "vless",
                    "settings": {"decryption": "none", "users": [
                        {"id": u, "flow": "xtls-rprx-vision", "reverse": {"tag": f"t-{s['name']}-{m}"}}
                        for m, u in (("reverse", s["ruuid"]), ("reverse6", ruuid6(s)))[:2 if s.get("v6") else 1]]},
                    "streamSettings": reverse_server(s)})
    # One loopback port per path, used only by "Alirewa test".
    for i, t in enumerate(tags):
        inb.append({"tag": "probe-" + t, "listen": "127.0.0.1", "port": SOCKS + 101 + i,
                    "protocol": "socks", "settings": {"udp": True}})
        rules.append({"inboundTag": ["probe-" + t], "outboundTag": t})
    rules += [
        {"ip": ["geoip:private"], "outboundTag": "block"},
        {"domain": ["geosite:category-ir", "domain:ir"], "outboundTag": "direct"},
        {"ip": ["geoip:ir"], "outboundTag": "direct"},
    ]
    last = {"inboundTag": ["socks"]}
    if mode == "auto":
        last["balancerTag"] = "auto"
    else:
        if mode not in tags:
            sys.exit(f"Unknown path '{mode}'. Available: {' '.join(tags)}")
        last["outboundTag"] = mode
    rules.append(last)
    return {
        "log": LOG, "policy": POLICY, "inbounds": inb,
        # "block" is first on purpose: if nothing matches, traffic must not leak out directly.
        "outbounds": [BLOCK, {"tag": "direct", "protocol": "freedom"}] + out,
        "routing": {"domainStrategy": "AsIs", "rules": rules, "balancers": [
            {"tag": "auto", "selector": ["t-"], "strategy": {"type": "leastPing"}}]},
        "observatory": {"subjectSelector": ["t-"], "probeInterval": "15s", "enableConcurrency": True,
                        "probeUrl": "https://www.gstatic.com/generate_204"},
    }

def build(path):
    save(path, foreign(load(ETC + "/server.json")) if os.path.exists(ETC + "/server.json") else iran())

TOKEN_KEYS = ["name", "ip", "sni", "uuid", "pub", "sid", "path", "hyauth", "certsha", "ruuid",
              "rcert", "rkey", "p_reality", "p_xhttp", "p_hysteria", "p_reverse", "sync", "iran_ip"]

def token():
    s = load(ETC + "/server.json")
    raw = json.dumps({**{k: s[k] for k in TOKEN_KEYS}, "ip6": ipv6()}, separators=(",", ":")).encode()
    print("AT1." + base64.urlsafe_b64encode(raw).decode().rstrip("="))

def add(path):
    with open(path) as f:
        t = "".join(f.read().split())
    if not t.startswith("AT1."):
        sys.exit("This is not an Alirewa token.")
    b = t[4:]
    try:
        s = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
        s = {**{k: s[k] for k in TOKEN_KEYS}, "ip6": str(s.get("ip6") or "")}
        if s["ip6"]:
            ipaddress.IPv6Address(s["ip6"])
    except Exception:
        sys.exit("The token is incomplete. Copy the whole line again.")
    if not s["name"].isalnum() or not s["name"].isascii():
        sys.exit("Bad server name in token.")
    for o in servers():
        if o["name"] != s["name"] and o["p_reverse"] == s["p_reverse"] and not o.get("no_reverse"):
            s["no_reverse"] = True  # that port belongs to the other server here; three paths are left
        if o["name"] == s["name"] and o["ip"] != s["ip"]:
            sys.exit(f"A server named '{s['name']}' exists ({o['ip']}). "
                     "Use another --name, or remove the old one first.")
    os.makedirs(ETC + "/servers", mode=0o700, exist_ok=True)
    save(f"{ETC}/servers/{s['name']}.json", s)
    print(s["name"], 0 if s.get("no_reverse") else s["p_reverse"], s["ip"], s["ip6"])

def paths():
    i = 0
    for s in servers():
        for m in methods(s):
            print(f"t-{s['name']}-{m}", SOCKS + 101 + i, s["ip6"] if m.endswith("6") else s["ip"])
            i += 1

cmd = sys.argv[1]
if cmd == "build":
    build(sys.argv[2])
elif cmd == "token":
    token()
elif cmd == "add":
    add(sys.argv[2])
elif cmd == "paths":
    paths()
elif cmd == "iran-ip":
    d = load(ETC + "/server.json")
    d["iran_ip"] = "" if sys.argv[2] == "none" else sys.argv[2]
    ip6 = sys.argv[3] if len(sys.argv) > 3 else ""
    d["iran_ip6"] = "" if ip6 in ("", "none") else str(ipaddress.IPv6Address(ip6))
    save(ETC + "/server.json", d)
elif cmd == "own-ip":  # only the token carries it
    d = load(ETC + "/server.json")
    d["ip"] = str(ipaddress.ip_address(sys.argv[2]))
    save(ETC + "/server.json", d)
elif cmd == "server-ip":  # Iran side: a foreign server got a new address
    f = f"{ETC}/servers/{sys.argv[2]}.json"
    d = load(f)
    ip, ip6 = str(ipaddress.ip_address(sys.argv[3])), sys.argv[4] if len(sys.argv) > 4 else ""
    if ip != d["ip"]:
        d["was"] = [x for x in d.get("was", []) + [d["ip"]] if x != ip][-5:]
    d["ip"], d["ip6"] = ip, "" if ip6 in ("", "none") else str(ipaddress.IPv6Address(ip6))
    save(f, d)
    print(0 if d.get("no_reverse") else d["p_reverse"])
elif cmd == "single":
    d = load(ETC + "/server.json")
    d["single"] = sys.argv[2] == "on"
    save(ETC + "/server.json", d)
elif cmd == "host":  # this server's own address, as the foreign side knows it
    print(next((s["iran_ip"] for s in servers() if s["iran_ip"]), ""))
elif cmd == "new-server":
    d = load(sys.argv[2])
    for k in ("rcert", "rkey"):  # paths in, PEM text out
        with open(d[k]) as f:
            d[k] = f.read()
    save(ETC + "/server.json", d)
PY
}

is_single() { grep -q '"single": true' $ETC/server.json 2>/dev/null; }

has_tunnel() { # not on a lone server, and not on an Iran server without a foreign one
  if [[ -f $ETC/server.json ]]; then ! is_single; else [[ -n $(find $ETC/servers -name '*.json' 2>/dev/null) ]]; fi
}

apply_config() { # build, validate, then swap; a bad config never replaces a good one
  local new="$ETC/config.new.json" out
  chown root:alirewa-tunnel "$ETC"
  chmod 750 "$ETC"
  if ! has_tunnel; then
    systemctl disable -q --now $SERVICE 2>/dev/null || true
    return 0
  fi
  py build "$new"
  if ! out=$(XRAY_LOCATION_ASSET=$APP "$APP/xray" run -test -c "$new" 2>&1); then
    rm -f "$new"
    printf '%s\n' "$out" | tail -n 5 >&2
    die "Xray rejected the new config. The previous one is still active."
  fi
  chown root:alirewa-tunnel "$new"
  chmod 640 "$new"
  mv -f "$new" "$ETC/config.json"
  systemctl enable -q $SERVICE
  systemctl restart $SERVICE
  sleep 1
  systemctl is-active -q $SERVICE || die "The tunnel did not start. See: Alirewa logs"
}

# -------------------------------------------------------------------- panel

panel() { python3 -I "$APP/panel/panel.py" "$@"; }

setup_panel() { # role host sni domain
  local pw="" p
  say "Panel"
  if [[ ! -f $ETC/users-cert.pem ]]; then
    self_signed alirewa.local "$ETC/users-key.pem" "$ETC/users-cert.pem" >/dev/null
    chown root:alirewa-tunnel "$ETC/users-key.pem" "$ETC/users-cert.pem"
    chmod 640 "$ETC/users-key.pem" "$ETC/users-cert.pem"
  fi
  if [[ $1 == iran ]]; then # certificates are requested through the tunnel
    mkdir -p /etc/systemd/system/caddy.service.d
    printf '[Service]\nEnvironment=HTTPS_PROXY=http://127.0.0.1:%s\n' $SOCKS_PORT \
      >/etc/systemd/system/caddy.service.d/alirewa.conf
    systemctl daemon-reload
  fi
  if [[ -f /etc/caddy/Caddyfile && ! -f /etc/caddy/Caddyfile.before-alirewa ]]; then
    cp -p /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-alirewa
  fi
  systemctl enable -q caddy alirewa-users alirewa-panel
  if [[ -f $ETC/panel.json ]]; then panel apply; else pw=$(panel init "$1" "$2" "${3:-}"); fi
  systemctl restart caddy alirewa-panel
  for p in $USER_PORTS; do open_port "$p"; done
  ok "Panel"
  finish "$1" "$2" "${4:-}" "$pw"
}

tunnel_ports() { # what this server needs besides USER_PORTS
  if [[ -f $ETC/server.json ]] && ! is_single; then echo "443/tcp 443/udp 8443/tcp"
  elif [[ -d $ETC/servers ]]; then echo "443/tcp 2087/tcp"
  else echo "443/tcp"; fi
}

port_rows() {
  local p tcp="" udp=""
  for p in $(tr ' ' '\n' <<<"$USER_PORTS $(tunnel_ports)" | sort -n); do
    if [[ $p == */tcp ]]; then tcp+="${p%/*} "; else udp+="${p%/*} "; fi
  done
  row "TCP" "$tcp"
  row "UDP" "$udp"
}

# The end of every install: domain, website, then what the person needs to keep.
finish() { # role ip domain password
  local pw=${4:-}
  connect_domain "$3" "$2"
  title "Ready"
  row "Panel" "$(panel url)"
  other_panels
  if [[ -n $pw && -z ${token:-} ]]; then
    row "Username" "admin"
    row "Password" "$pw"
  elif [[ -n $pw ]]; then row "Login" "same as the foreign panel"
  else row "Login" "unchanged. Forgot it? Alirewa reset"; fi
  row "Menu" "Alirewa"
  title "Open these ports in the provider firewall"
  port_rows
  if [[ $1 == foreign ]] && ! is_single; then
    title "Next: the Iran server"
    echo "  Run the same installer there and paste this token. Keep it secret."
    echo
    py token
  fi
  echo
}

# ------------------------------------------------------------------ foreign

self_signed() { # domain key cert ; prints the SHA-256 fingerprint
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
    -keyout "$2" -out "$3" -subj "/CN=$1" -addext "subjectAltName=DNS:$1" 2>/dev/null
  openssl x509 -noout -fingerprint -sha256 -in "$3" | cut -d= -f2 | tr -d ':' | tr 'A-F' 'a-f'
}

valid_ip() { python3 -I -c 'import ipaddress,sys; ipaddress.ip_address(sys.argv[1])' "$1" 2>/dev/null; }

valid_port() { [[ $1 =~ ^[0-9]{1,5}$ ]] && (($1 >= 1 && $1 <= 65535)); }

pick_sni() {
  local d
  for d in $SNI_CANDIDATES; do
    if timeout 8 openssl s_client -connect "$d:443" -servername "$d" -tls1_3 -alpn h2 </dev/null 2>/dev/null |
      grep -q 'ALPN protocol: h2'; then echo "$d"; return; fi
  done
  return 1
}

keypair() { # prints: private public
  "$APP/xray" x25519 | awk -F': *' '/^Private ?[Kk]ey/{a=$2} /^(Public ?[Kk]ey|Password)/{b=$2} END{print a, b}'
}

cmd_foreign() {
  local single=0 domain="" iran_ip="" name="" ip="" sni="" pr=443 px=8443 ph=443 pv=2087 force=0
  while (($#)); do
    case "$1" in
      --force) force=1; shift; continue ;;
      --single) single=1; shift; continue ;;
      --domain|--iran-ip|--name|--public-ip|--sni|--reality-port|--xhttp-port|--hysteria-port|--reverse-port)
        [[ $# -ge 2 ]] || die "$1 needs a value" ;;
      *) die "Unknown option: $1" ;;
    esac
    case "$1" in
      --domain) domain=$2 ;;
      --iran-ip) iran_ip=$2 ;;
      --name) name=$2 ;;
      --public-ip) ip=$2 ;;
      --sni) sni=$2 ;;
      --reality-port) pr=$2 ;;
      --xhttp-port) px=$2 ;;
      --hysteria-port) ph=$2 ;;
      --reverse-port) pv=$2 ;;
    esac
    shift 2
  done
  [[ ! -d $ETC/servers ]] || die "This machine is already set up as the Iran side."
  if [[ -f $ETC/server.json && $force == 0 ]]; then
    [[ -z $iran_ip ]] || valid_ip "$iran_ip" || die "Not a valid IP: $iran_ip"
    title "Alirewa VPN $VERSION: update. Users and settings stay."
    cmd_update
    if [[ -n $iran_ip ]] && ! is_single; then py iran-ip "$iran_ip"; apply_config; fi
    ip=$(panel host)
    [[ -n $domain || $(panel url) != "https://$ip:"* ]] || ask_domain foreign "$ip"
    finish foreign "$ip" "$domain"
    return
  fi
  [[ -z $name || $name =~ ^[a-zA-Z0-9]{1,16}$ ]] && [[ $name != iran ]] || die "--name: letters and digits only, not iran"
  [[ -z $sni || $sni =~ ^[a-zA-Z0-9.-]+$ ]] || die "--sni: not a valid domain"
  local p
  for p in "$pr" "$px" "$ph" "$pv"; do valid_port "$p" || die "Bad port: $p"; done
  [[ $pr != "$px" ]] || die "--reality-port and --xhttp-port must differ"
  if [[ $single == 1 ]]; then title "Alirewa VPN $VERSION: one server"; else title "Alirewa VPN $VERSION: foreign server"; fi
  check_web_ports
  install_deps
  [[ -z $iran_ip ]] || valid_ip "$iran_ip" || die "Not a valid IP: $iran_ip"
  if [[ $single == 0 ]]; then
    for p in "$pr" "$px"; do ! port_busy "$p" tcp || die "TCP port $p is in use. Choose another one."; done
    ! port_busy "$ph" udp || die "UDP port $ph is in use. Choose another one."
  fi
  if [[ -z $ip ]]; then
    ip=$(curl -4fsS -m 10 https://api.ipify.org || curl -4fsS -m 10 https://ifconfig.me || true)
  fi
  valid_ip "$ip" || die "Could not detect the public IP. Pass --public-ip"
  # a name of its own, so several foreign servers can join one Iran server without any options
  if [[ $single == 1 ]]; then ask_domain single "$ip"; else ask_domain foreign "$ip"; fi
  [[ -n $name ]] || name="s$(printf '%s' "$ip" | sha256sum | cut -c1-4)"

  install_xray
  install_self
  say "Tunnel"
  if [[ -z $sni ]]; then
    sni=$(pick_sni) || die "No camouflage domain answered. Pass --sni DOMAIN"
  fi
  mkdir -p "$ETC"
  chmod 750 "$ETC"
  install_unit
  local k1 sha rsha tmp
  k1=$(keypair)
  [[ $k1 == *" "?* ]] || die "Key generation failed"
  tmp=$(mktemp -d)
  sha=$(self_signed "$sni" "$ETC/key.pem" "$ETC/cert.pem")
  rsha=$(self_signed "$sni" "$tmp/rkey" "$tmp/rcert")
  chown root:alirewa-tunnel "$ETC/key.pem" "$ETC/cert.pem"
  chmod 640 "$ETC/key.pem" "$ETC/cert.pem"
  cat >"$tmp/s.json" <<EOF
{"name":"$name","ip":"$ip","iran_ip":"$iran_ip","sni":"$sni",
 "uuid":"$("$APP/xray" uuid)","ruuid":"$("$APP/xray" uuid)",
 "priv":"${k1% *}","pub":"${k1#* }","rcert":"$tmp/rcert","rkey":"$tmp/rkey","rcertsha":"$rsha",
 "sid":"$(openssl rand -hex 8)","path":"/$(openssl rand -hex 6)",
 "sync":"$(openssl rand -hex 24)","hyauth":"$(openssl rand -hex 20)","certsha":"$sha",
 "p_reality":$pr,"p_xhttp":$px,"p_hysteria":$ph,"p_reverse":$pv}
EOF
  py new-server "$tmp/s.json"
  [[ $single == 0 ]] || py single on
  rm -rf "$tmp"
  tune_kernel
  apply_config
  if [[ $single == 1 ]]; then
    open_port 443/tcp
    setup_panel foreign "$ip" "" "$domain"
    return
  fi
  open_port "$pr/tcp"; open_port "$px/tcp"; open_port "$ph/udp"
  ok "Tunnel"
  setup_panel foreign "$ip" "" "$domain"
}

# --------------------------------------------------------------------- iran

add_token() {
  local tmp info name port ip ip6
  tmp=$(mktemp)
  printf '%s' "$1" >"$tmp"
  info=$(py add "$tmp") || { rm -f "$tmp"; exit 1; }
  rm -f "$tmp"
  read -r name port ip ip6 <<<"$info"
  if [[ $port == 0 ]]; then
    ok "Foreign server $ip"
    return
  fi
  if port_busy "$port" tcp; then
    rm -f "$ETC/servers/$name.json"
    die "TCP port $port is in use here. Reinstall the foreign side with --reverse-port."
  fi
  open_port "$port/tcp" "$ip"
  [[ -z $ip6 ]] || open_port "$port/tcp" "$ip6"
  ok "Foreign server $ip"
}

cmd_iran() {
  local domain="" token="" ip="" sni=""
  while (($#)); do
    [[ $# -ge 2 ]] || die "$1 needs a value"
    case "$1" in
      --domain) domain=$2 ;;
      --token) token=$2 ;;
      --public-ip) ip=$2 ;;
      --sni) sni=$2 ;;
      *) die "Unknown option: $1" ;;
    esac
    shift 2
  done
  [[ ! -f $ETC/server.json ]] || die "This machine is already set up as the foreign side."
  if [[ -f $ETC/panel.json ]]; then
    title "Alirewa VPN $VERSION: update. Users and settings stay."
    if [[ -n $token ]]; then add_token "$token"; fi
    cmd_update
    [[ -z $token ]] || use_tunnel
    ip=$(panel host)
    [[ -n $domain || $(panel url) != "https://$ip:"* ]] || ask_domain iran "$ip"
    finish iran "$ip" "$domain"
    return
  fi
  [[ -z $ip ]] || valid_ip "$ip" || die "Not a valid IP: $ip"
  title "Alirewa VPN $VERSION: Iran server"
  check_web_ports
  install_deps
  while [[ -z $token && -t 0 ]]; do
    token=$(ask "  Token from the foreign server (Enter = none): ")
    [[ -n $token ]] || break
    [[ $token == AT1.* ]] || { warn "A token starts with AT1. Copy all of it."; token=""; }
  done
  # the token knows the address of this server, when it was given on the foreign one
  [[ -n $ip ]] || ip=$(token_ip "$token")
  [[ -n $ip ]] || ip=$(curl -4fsS -m 10 https://api.ipify.org 2>/dev/null || true)
  [[ -n $ip ]] || ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}')
  valid_ip "$ip" || die "Could not find this server's IP. Pass --public-ip"
  ask_domain iran "$ip"
  install_xray
  install_self
  mkdir -p "$ETC/servers"
  chmod 700 "$ETC/servers"
  install_unit
  [[ -z $token ]] || add_token "$token"
  tune_kernel
  apply_config
  if [[ -n $token ]]; then
    say "Tunnel"
    sleep 8
    cmd_test quiet || true
  else
    warn "No token, so no tunnel. Filtered sites stay closed."
  fi
  setup_panel iran "$ip" "$sni" "$domain"
}

token_ip() {
  printf '%s' "$1" | python3 -I -c 'import base64, json, sys
t = sys.stdin.read().strip()[4:]
try: print(json.loads(base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))).get("iran_ip") or "")
except ValueError: pass'
}

main_domain() { # de.example.com -> example.com ; x.example.co.uk -> example.co.uk
  grep -oE '[^.]+\.((co|com|net|org|ac|gov)\.[a-z]{2}|[^.]+)$' <<<"$1"
}

# Asked before the install starts. Fills the caller's $domain, and $website for the main domain.
website=""
ask_domain() { # foreign|iran|single ip
  local example a root
  [[ -z $domain && -t 0 ]] || return 0
  case "$1" in foreign) example=de ;; iran) example=ir ;; *) example=panel ;; esac
  title "Domain"
  echo "  Use a subdomain for the panel, like $example.example.com"
  if [[ $1 == foreign ]]; then echo "  Keep the main domain for the website on your Iran server."
  else echo "  The main domain can show a ready-made website."; fi
  echo "  First set its A record to $2, with the CDN cloud off."
  echo
  while true; do
    a=$(ask "  Subdomain (Enter = later): ")
    a=$(tr 'A-Z' 'a-z' <<<"$a" | sed -E 's,^ *(https?://)?,,; s,[/: ].*$,,')
    [[ -n $a ]] || { echo; return 0; }
    [[ $a =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]+$ ]] || { warn "Not a valid domain."; continue; }
    root=$(main_domain "$a")
    [[ $a == "$root" ]] || break
    warn "$a is a main domain. Better: $example.$a"
    [[ $(ask "  Use $a anyway? [y/N] ") != [yY]* ]] || break
  done
  domain=$a
  if [[ $1 != foreign && $a != "$root" ]]; then
    echo
    echo "  Website on $root: set its A record to $2 too."
    [[ $(ask "  Add it? [Y/n] ") == [nN]* ]] || website=$root
  fi
  echo
}

connect_domain() { # domain ip
  [[ -n $1 ]] || return 0
  until cmd_domain "$1" quiet; do
    [[ -t 0 && $(ask "  Enter = try again, s = later: ") != [sS]* ]] ||
      { warn "Later: Alirewa domain $1"; break; }
  done
  [[ -n $website ]] || return 0
  say "Website"
  until try_panel act sites/add kind=showcase "domain=$website"; do
    [[ -t 0 && $(ask "  Enter = try again, s = later: ") != [sS]* ]] ||
      { warn "Later: panel > Settings > My sites"; return 0; }
    say "Website"
  done
  ok "Website https://$website"
}

# The links of the other servers, known a few seconds after the two panels meet.
other_panels() {
  local _ found
  [[ -n ${token:-} ]] || return 0
  for _ in $(seq 15); do
    found=$(panel urls | grep '^Foreign' || true)
    if [[ -n $found ]]; then
      while read -r _ found; do row "Foreign" "$found"; done <<<"$found"
      return 0
    fi
    sleep 2
  done
}

ask() { local a; read -rp "$1" a || exit 0; printf '%s' "$a"; }

# The panel keeps its data in memory, so it is stopped while a command edits the file.
panel_edit() {
  local rc=0
  systemctl stop alirewa-panel
  panel "$@" || rc=$?
  systemctl start alirewa-panel
  return $rc
}

try_panel() { # the same, with the reason of a failure as a warning
  local out
  out=$(panel_edit "$@" 2>&1) || { warn "$out"; return 1; }
}

use_tunnel() { panel_edit act tunnel/exit exit=tunnel && ok "The Iran server now uses the tunnel"; }

cmd_domain() { # domain [quiet]
  local d=${1:-} _
  if [[ -z $d ]]; then
    echo "  Use a subdomain. Its A record must be $(panel host)."
    d=$(ask "  Subdomain: ")
    [[ -n $d ]] || return 0
  fi
  say "Domain"
  try_panel act domain "domain=$d" || return 1
  say "SSL certificate, up to 2 minutes"
  for _ in $(seq 24); do
    if curl -fsS -o /dev/null -m 5 --resolve "$d:2096:127.0.0.1" "https://$d:2096/assets/app.css" 2>/dev/null; then
      ok "Domain and SSL"
      [[ -n ${2:-} ]] || row "Panel" "$(panel url)"
      return 0
    fi
    sleep 5
  done
  warn "$d is connected. SSL is not ready yet, it keeps trying. Port 80 must be open."
}

cmd_reset() {
  local u="" p=""
  if [[ -t 0 && $# -eq 0 ]]; then
    u=$(ask "  New username (Enter = keep): ")
    p=$(ask "  New password, 10+ characters (Enter = make one): ")
  else u=${1:-}; p=${2:-}; fi
  panel_edit login "$u" "$p" && echo "Panel:     $(panel url)"
}

cmd_tgbot() { # off, or nothing ; the token is read without showing it
  local token="" admins="" name
  [[ -f $ETC/server.json ]] || die "Telegram is filtered in Iran. Run this on the foreign server."
  if [[ ${1:-} == off ]]; then
    panel_edit bot off && ok "The bot is removed"
    return
  fi
  name=$(panel bot name)
  title "Telegram bot"
  echo "  1. In Telegram, open @BotFather, send /newbot and copy the token."
  echo "  2. Open @userinfobot to see your own numeric ID. It becomes the admin."
  echo
  [[ -z $name ]] || echo "  Now: @$name. Press Enter to keep a value."
  read -rsp "  Bot token (stays hidden while you paste): " token || true
  echo
  read -rp "  Numeric ID of the admin (several: 111,222): " admins || true
  say "Asking Telegram"
  name=$(printf '%s\n%s\n' "$token" "$admins" | python3 -I -c 'import json,sys; a=sys.stdin.read().split("\n"); print(json.dumps({"token": a[0], "admins": a[1]}))' | panel_edit bot set) \
    || die "The bot was not saved. The reason is above."
  ok "Bot: @$name"
  echo "  Open https://t.me/$name and press Start."
}

cmd_ports() {
  title "Open these ports in the provider firewall"
  port_rows
  echo
  echo "  ArvanCloud: Cloud server > Firewall > inbound rules"
  echo "  Hetzner: only if you made a firewall for this server"
}

cmd_cdn() {
  local a
  echo
  echo "  Cloudflare hides the foreign server behind its own addresses."
  echo "  Use it when the foreign IP is blocked in Iran:"
  echo "    a. Cloudflare > your domain > DNS: A record to the foreign server, proxy on (orange)"
  echo "    b. SSL/TLS mode: Full"
  echo "    c. connect that domain here, on the foreign server"
  echo
  echo "  1) Connect the domain"
  echo "  2) Find fast Cloudflare addresses (run this on the Iran server)"
  echo "  3) Use one address in the links (on the foreign server)"
  echo "  4) ArvanCloud: ports to open in the firewall"
  echo "  5) ArvanCloud: Docker pulls through the tunnel, on"
  echo "  6) ArvanCloud: Docker pulls through the tunnel, off"
  echo "  0) Back"
  a=$(ask "  Number: ")
  case "$a" in
    1) cmd_domain ;;
    2) cmd_clean ;;
    3) cmd_clean "$(ask "Cloudflare IP (Enter removes it): ")" ;;
    4) cmd_ports ;;
    5) cmd_docker_proxy on ;;
    6) cmd_docker_proxy off ;;
  esac
}

cmd_clean() {
  if (($#)); then panel_edit act clean "clean=$1" && ok "Saved. Everyone's page has the new link."
  else
    echo "Trying Cloudflare addresses, about 20 seconds"
    panel scan
  fi
}

cmd_bbr() {
  tune_kernel
  if [[ $(sysctl -n net.ipv4.tcp_congestion_control) == bbr ]]; then ok "BBR is on"
  else warn "This kernel has no BBR"; fi
}

cmd_backup() {
  local f
  f="/root/alirewa-backup-$(date +%Y%m%d-%H%M%S).tar.gz"
  (umask 077; tar czf "$f" -C /etc alirewa-tunnel)
  ok "Backup: $f (contains keys, keep it private)"
}

cmd_restore() {
  [[ -f ${1:-} ]] || die "Use: Alirewa restore FILE"
  tar tzf "$1" | grep -qx 'alirewa-tunnel/panel.json' || die "Not an Alirewa backup."
  ! tar tzf "$1" | grep -qvE '^alirewa-tunnel/' || die "Not an Alirewa backup."
  systemctl stop alirewa-panel
  tar xzf "$1" -C /etc --no-same-owner
  chown root:alirewa-tunnel "$ETC"/users-*.pem "$ETC"/key.pem "$ETC"/cert.pem 2>/dev/null || true
  apply_config
  panel apply
  systemctl restart alirewa-panel
  ok "Restored"
}

cmd_all() { # start | stop | restart
  local units="alirewa-users alirewa-panel"
  if has_tunnel; then units="$SERVICE $units"; fi
  # shellcheck disable=SC2086
  systemctl "$1" $units
  ok "$1: done"
}

cmd_check() { # tunnel, protocols, filtered sites
  local bad=0
  if [[ ${1:-} == tunnel ]]; then cmd_test; return; fi
  if [[ -n $(find $ETC/servers -name '*.json' 2>/dev/null) ]]; then cmd_test || bad=1; fi
  panel test || bad=1
  return $bad
}

manage() {
  local a
  while true; do
    echo
    echo "  Alirewa VPN $VERSION    $(panel url)"
    echo
    echo "   1) Status                     7) Cloudflare and ArvanCloud"
    echo "   2) Start                      8) Turn on BBR"
    echo "   3) Stop                       9) Update (keeps people and settings)"
    echo "   4) Restart                   10) Test tunnel, protocols, filtering"
    echo "   5) Reset username, password  11) Backup"
    echo "   6) Domain and SSL            12) Uninstall"
    echo "  13) Plan B: users through Iran or directly"
    echo "  14) create TGBOT: Telegram bot for users and admin"
    echo "   0) Exit"
    echo
    a=$(ask "  Number: ")
    case "$a" in
      1) (cmd_status) || true ;;
      2) (cmd_all start) || true ;;
      3) (cmd_all stop) || true ;;
      4) (cmd_all restart) || true ;;
      5) (cmd_reset) || true ;;
      6) (cmd_domain) || true ;;
      7) (cmd_cdn) || true ;;
      8) (cmd_bbr) || true ;;
      9) exec "$BIN" update ;;
      10) (cmd_check) || true ;;
      11) (cmd_backup) || true ;;
      12) cmd_uninstall; return ;;
      13) (cmd_route; cmd_route "$(ask "  both, iran or direct (Enter = no change): ")") || true ;;
      14) (cmd_tgbot) || true ;;
      0 | q | "") return ;;
      *) echo "  Type a number from the list." ;;
    esac
  done
}

cmd_menu() {
  local a
  if [[ -f $ETC/panel.json && ! ${BASH_SOURCE[0]} -ef $BIN ]]; then
    if [[ -f $ETC/server.json ]]; then cmd_foreign; else cmd_iran; fi
    return
  fi
  [[ -t 0 ]] || { usage; exit 1; }
  if [[ -f $ETC/panel.json ]]; then manage; return; fi
  title "Alirewa VPN $VERSION"
  case "$(country)" in
    IR) ok "This server is in Iran"; cmd_iran; return ;;
    "")
      a=$(ask "  Is this server in Iran? [y/N]: ")
      [[ ! $a =~ ^[Yy] ]] || { cmd_iran; return; } ;;
    *) ok "This server is outside Iran" ;;
  esac
  echo
  echo "  How will users connect?"
  echo
  echo "  1) Directly to this server"
  echo "  2) Through a server in Iran too (tunnel)"
  echo
  a=$(ask "  Number: ")
  case "$a" in
    1) cmd_foreign --single ;;
    2) cmd_foreign ;;
    *) die "Type 1 or 2." ;;
  esac
}

country() { # two letters, or nothing when no service answers
  local c
  c=$(curl -4fsS -m 6 https://www.cloudflare.com/cdn-cgi/trace 2>/dev/null | sed -n 's/^loc=//p')
  [[ $c =~ ^[A-Z]{2}$ ]] || c=$(curl -4fsS -m 6 https://ipinfo.io/country 2>/dev/null || true)
  [[ ! $c =~ ^[A-Z]{2}$ ]] || echo "$c"
}

cmd_update() {
  [[ -f $ETC/panel.json ]] || die "Not installed yet."
  install_xray
  install_self
  install_unit
  apply_config
  panel apply
  systemctl restart alirewa-panel
  ok "Alirewa VPN $VERSION"
}

iran_only() { [[ -d $ETC/servers ]] || die "This command is for the Iran server."; }

exit_ip() { curl -fsS -m "${2:-10}" -x "socks5h://127.0.0.1:$1" https://api.ipify.org 2>/dev/null; }

cmd_test() {
  iran_only
  local tag port ip t good=0 all=0 dir
  dir=$(mktemp -d)
  while read -r tag port ip; do
    (
      if t=$(curl -fsS -o /dev/null -m 12 -x "socks5h://127.0.0.1:$port" -w '%{time_total}' \
        https://www.gstatic.com/generate_204 2>/dev/null); then
        printf ' \033[32mOK\033[0m   %-26s %ss\n' "$tag" "$t" >"$dir/$port"
      else
        printf ' \033[31mDOWN\033[0m %-26s\n' "$tag" >"$dir/$port"
      fi
    ) &
  done < <(py paths)
  wait
  printf '%s' "$WIPE"
  [[ ${1:-} == quiet ]] || cat "$dir"/*
  good=$(grep -l 'OK' "$dir"/* | wc -l)
  all=$(find "$dir" -type f | wc -l)
  rm -rf "$dir"
  ((good > 0)) || { warn "The tunnel has no working path. Check the ports of both servers."; return 1; }
  ok "Tunnel, $good of $all paths work"
}

cmd_status() {
  local u
  # shellcheck disable=SC2046
  for u in $(! has_tunnel || echo $SERVICE) alirewa-users alirewa-panel caddy; do
    if systemctl is-active -q $u; then ok "$u running"; else warn "$u stopped"; fi
  done
  if [[ -d $ETC/servers && -n $(find $ETC/servers -name '*.json') ]]; then
    echo "mode: $(cat $ETC/mode 2>/dev/null || echo auto)"
    local ip
    if ip=$(exit_ip $SOCKS_PORT); then ok "internet through the tunnel, exit IP $ip"
    else warn "no internet through the tunnel"; return 1; fi
  fi
}

cmd_use() {
  iran_only
  local old
  [[ -n ${1:-} ]] || die "Use: Alirewa use auto | $(py paths | cut -d' ' -f1 | tr '\n' ' ')"
  old=$(cat $ETC/mode 2>/dev/null || echo auto)
  echo "$1" >$ETC/mode
  if ! (apply_config); then echo "$old" >$ETC/mode; exit 1; fi
  ok "mode: $1"
}

cmd_server_ip() { # name ip [ip6] ; the panel calls this when a foreign server moved
  iran_only
  local port
  [[ ${1:-} =~ ^[a-zA-Z0-9]+$ && -f $ETC/servers/$1.json ]] || die "No such server: ${1:-}"
  valid_ip "${2:-}" || die "Use: Alirewa server-ip NAME IP"
  port=$(py server-ip "$@")
  [[ $port == 0 ]] || open_port "$port/tcp" "$2"
  [[ $port == 0 || ${3:-none} == none ]] || open_port "$port/tcp" "$3"
  apply_config
  ok "$1 is now at $2"
}

cmd_route() { # both | iran | direct
  if [[ -n ${1:-} ]]; then panel_edit act route "mode=$1" || exit 1; fi
  case "$(panel route)" in
    iran) ok "Users connect through Iran" ;;
    direct) ok "Users connect directly, Iran rests" ;;
    *) ok "Users have both ways" ;;
  esac
}

cmd_remove() {
  iran_only
  local f="$ETC/servers/${1:-}.json"
  [[ -n ${1:-} && $1 =~ ^[a-zA-Z0-9]+$ && -f $f ]] || die "No such server: ${1:-}"
  [[ $(cat $ETC/mode 2>/dev/null) != t-$1-* ]] || echo auto >$ETC/mode
  rm -f "$f"
  apply_config
  ok "Removed $1"
}

cmd_docker_proxy() {
  iran_only
  local d=/etc/systemd/system/docker.service.d
  case "${1:-}" in
    on)
      mkdir -p $d
      cat >$d/alirewa-tunnel.conf <<EOF
[Service]
Environment="HTTP_PROXY=http://127.0.0.1:$SOCKS_PORT" "HTTPS_PROXY=http://127.0.0.1:$SOCKS_PORT" "NO_PROXY=localhost,127.0.0.1,.ir"
EOF
      ;;
    off) rm -f $d/alirewa-tunnel.conf ;;
    *) die "Use: Alirewa docker-proxy on|off" ;;
  esac
  systemctl daemon-reload
  ! systemctl is-active -q docker || systemctl restart docker
  ok "Docker proxy: $1"
}

# Used by the panel: one site in its own small container, reachable from this server only.
cmd_site_run() { # port image inner-port
  local name="alirewa-site-$1"
  if ! command -v docker >/dev/null; then
    apt-get update -qq || true
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io >/dev/null || die "Could not install Docker"
  fi
  if [[ -n $(find $ETC/servers -name '*.json' 2>/dev/null) && ! -f /etc/systemd/system/docker.service.d/alirewa-tunnel.conf ]]; then
    cmd_docker_proxy on # Docker Hub refuses Iranian addresses
  fi
  docker pull -q "$2" || die "Could not download the image $2"
  cmd_site_stop "$1"
  docker network create "$name" >/dev/null
  docker run -d --name "$name" --network "$name" --restart unless-stopped --memory 256m --cpus 0.5 \
    --security-opt no-new-privileges:true --log-opt max-size=5m --log-opt max-file=2 \
    -p "127.0.0.1:$1:$3" "$2" >/dev/null || die "The container did not start"
  ok "Site is running on port $1"
}

cmd_site_stop() { # port
  command -v docker >/dev/null || return 0
  docker rm -f "alirewa-site-$1" >/dev/null 2>&1 || true
  docker network rm "alirewa-site-$1" >/dev/null 2>&1 || true
}

cmd_uninstall() {
  local a=""
  if [[ ${1:-} != --yes ]]; then
    read -rp "Remove Alirewa VPN, its people and its keys? [y/N] " a
    [[ $a == [yY] ]] || exit 0
  fi
  [[ ! -f $ETC/panel.json ]] || cmd_backup
  systemctl disable -q --now $SERVICE alirewa-users alirewa-panel 2>/dev/null || true
  rm -f "$PANEL_UNIT" "$USERS_UNIT" /etc/systemd/system/caddy.service.d/alirewa.conf
  if [[ -f /etc/caddy/Caddyfile.before-alirewa ]]; then
    mv -f /etc/caddy/Caddyfile.before-alirewa /etc/caddy/Caddyfile
    systemctl daemon-reload
    systemctl restart caddy || true
  fi
  if [[ -f /etc/systemd/system/docker.service.d/alirewa-tunnel.conf ]]; then
    rm -f /etc/systemd/system/docker.service.d/alirewa-tunnel.conf
    warn "Docker proxy removed. Run: systemctl daemon-reload && systemctl restart docker"
  fi
  rm -rf "$APP" "$ETC" "$UNIT" "$BIN" /usr/local/bin/alirewa /etc/sysctl.d/90-alirewa-tunnel.conf /var/lib/alirewa-activity.json
  userdel alirewa-tunnel 2>/dev/null || true
  systemctl daemon-reload
  ok "Removed"
}

main() {
  local c="${1:-menu}"
  (($#)) && shift
  case "$c" in help|-h|--help) usage; return ;; version) echo "$VERSION"; return ;; esac
  need_root
  case "$c" in
    menu)
      if [[ ! ${BASH_SOURCE[0]:-} -ef $BIN ]]; then
        command -v curl >/dev/null || install_deps
        need_files
      fi
      cmd_menu ;;
    foreign) need_files foreign "$@"; cmd_foreign "$@" ;;
    iran) need_files iran "$@"; cmd_iran "$@" ;;
    single)
      if [[ ${1:-} == on || ${1:-} == off ]]; then # used by the panel
        [[ -f $ETC/server.json ]] || die "This command is for the foreign server."
        py single "$1"; apply_config
        [[ $1 == on ]] || { open_port 443/udp; open_port 8443/tcp; }
      else need_files single "$@"; cmd_foreign --single "$@"; fi ;;
    update) need_files update; cmd_update ;;
    link) panel url ;;
    reset | password) cmd_reset "$@" ;;
    domain) cmd_domain "$@" ;;
    clean-ip) cmd_clean "$@" ;;
    ports) cmd_ports ;;
    bbr) cmd_bbr ;;
    backup) cmd_backup ;;
    restore) cmd_restore "$@" ;;
    status) cmd_status ;;
    test) cmd_check "$@" ;;
    paths) iran_only; py paths ;;
    use) cmd_use "$@" ;;
    add)
      iran_only
      [[ -n ${1:-} ]] || die "Use: Alirewa add TOKEN"
      if [[ $1 == - ]]; then add_token "$(cat)"; else add_token "$1"; fi
      apply_config
      [[ $1 == - ]] || use_tunnel ;;
    remove) cmd_remove "$@" ;;
    token) [[ -f $ETC/server.json ]] || die "This command is for the foreign server."; py token ;;
    iran-ip)
      [[ -f $ETC/server.json ]] || die "This command is for the foreign server."
      [[ ${1:-} == none ]] || valid_ip "${1:-}" || die "Use: Alirewa iran-ip IP|none"
      py iran-ip "$1" "${2:-}"; apply_config ;;
    own-ip) [[ -f $ETC/server.json ]] || die "This command is for the foreign server."; py own-ip "$1" ;;
    server-ip) cmd_server_ip "$@" ;;
    route) cmd_route "$@" ;;
    tgbot) cmd_tgbot "$@" ;;
    site-run) cmd_site_run "$@" ;;
    site-stop) cmd_site_stop "$@" ;;
    docker-proxy) cmd_docker_proxy "$@" ;;
    logs) journalctl -u $SERVICE -u alirewa-users -u alirewa-panel -u caddy -n 80 --no-pager ;;
    start | stop | restart) cmd_all "$c" ;;
    uninstall) cmd_uninstall "$@" ;;
    *) usage; exit 1 ;;
  esac
}

main "$@"
