#!/usr/bin/env bash
# alirewa-tunnel: multi-path tunnel between an Iran server and a foreign server.
# One Xray-core process, four independent paths, automatic failover.
#
#   foreign server:  bash install.sh foreign --iran-ip 1.2.3.4
#   iran server:     bash install.sh iran --token 'AT1....'
set -euo pipefail

VERSION="0.1.0"
XRAY_VERSION="v26.12.22"
SHA_AMD64="70d9c5eaee8950b117c1a00ee118ae1e65d3bfd4217c7447a4b37b0cb9d7d34e"
SHA_ARM64="8285bb6947cd549abdee391ec022860bdf1230a410b4fc57bd2ecbedbe9c4bd6"
PANEL_VERSION="v3.13.5"

APP=/opt/alirewa-tunnel
ETC=/etc/alirewa-tunnel
BIN=/usr/local/bin/alirewa-tunnel
UNIT=/etc/systemd/system/alirewa-tunnel.service
SERVICE=alirewa-tunnel
SOCKS_PORT=2080
SNI_CANDIDATES="www.samsung.com www.nvidia.com www.oracle.com www.microsoft.com"

say()  { printf '\033[36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[32m OK\033[0m %s\n' "$*"; }
warn() { printf '\033[33m !!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31mERR\033[0m %s\n' "$*" >&2; exit 1; }

need_root() { [[ $EUID -eq 0 ]] || die "Run as root (sudo -i)."; }

usage() {
  cat <<EOF
alirewa-tunnel $VERSION

Install:
  install.sh foreign --iran-ip IP [--name NAME] [--public-ip IP] [--sni DOMAIN]
  install.sh iran --token TOKEN

Foreign options (ports can be changed if one is blocked or busy):
  --reality-port 443  --xhttp-port 8443  --hysteria-port 443  --reverse-port 2087

Manage:
  alirewa-tunnel status          service state and the live exit IP
  alirewa-tunnel test            test every path separately
  alirewa-tunnel use auto|TAG    automatic failover, or pin one path
  alirewa-tunnel add TOKEN       add another foreign server (Iran side)
  alirewa-tunnel remove NAME     remove a foreign server (Iran side)
  alirewa-tunnel token           print the token again (foreign side)
  alirewa-tunnel docker-proxy on|off   let Docker pull images via the tunnel
  alirewa-tunnel panel           install 3x-ui $PANEL_VERSION (Iran side)
  alirewa-tunnel logs | restart | uninstall

Offline: put Xray-linux-64.zip next to install.sh and it is used instead of GitHub.
EOF
}

# ---------------------------------------------------------------- packages

install_deps() {
  local missing=() c
  for c in curl unzip openssl python3; do
    command -v "$c" >/dev/null || missing+=("$c")
  done
  [[ -d /etc/ssl/certs ]] || missing+=(ca-certificates)
  ((${#missing[@]})) || return 0
  command -v apt-get >/dev/null || die "Install these first: ${missing[*]}"
  say "Installing packages: ${missing[*]}"
  apt-get update -qq || warn "apt update failed, trying anyway"
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" ca-certificates >/dev/null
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
    say "Downloading Xray $XRAY_VERSION"
    curl -fL --connect-timeout 15 --speed-limit 2000 --speed-time 40 --retry 2 -sS -o "$tmp/$asset" \
      "https://github.com/XTLS/Xray-core/releases/download/$XRAY_VERSION/$asset" ||
      die "GitHub is not reachable. Copy $asset ($XRAY_VERSION) next to install.sh and run again."
    echo "$sha  $tmp/$asset" | sha256sum -c --status || die "Checksum mismatch, file rejected."
    zip="$tmp/$asset"
  else
    say "Using local file $zip"
  fi
  unzip -qo "$zip" xray geoip.dat geosite.dat -d "$tmp/x"
  install -m 755 "$tmp/x/xray" "$APP/xray.new"
  mv -f "$APP/xray.new" "$APP/xray"
  install -m 644 "$tmp/x/geoip.dat" "$tmp/x/geosite.dat" "$APP/"
  [[ "$zip" -ef "$APP/$asset" ]] || cp -f "$zip" "$APP/$asset"
  rm -rf "$tmp"
  ok "Xray $XRAY_VERSION"
}

install_self() {
  local src="${BASH_SOURCE[0]:-}"
  [[ -f "$src" ]] || die "Download install.sh to a file first, then run it."
  [[ "$src" -ef "$BIN" ]] || install -m 755 "$src" "$BIN"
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
    warn "Some kernel settings were not accepted (not critical)."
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
  systemctl daemon-reload
  systemctl enable -q $SERVICE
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
  ss -H $flag "sport = :$1" 2>/dev/null | grep -v '"xray"' | grep -q .
}

# ------------------------------------------------------------ config builder

# Everything that touches JSON lives here. Secrets go through files, not argv.
py() {
  ETC="$ETC" SOCKS_PORT="$SOCKS_PORT" python3 -I - "$@" <<'PY'
import base64, glob, json, os, sys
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
            {"tag": "reverse-link", "protocol": "vless",
             "settings": {"address": s["iran_ip"], "port": s["p_reverse"], "id": s["ruuid"],
                          "encryption": "none", "flow": "xtls-rprx-vision",
                          "reverse": {"tag": "reverse"}},
             "streamSettings": reverse_client(s)},
        ],
        "routing": {"domainStrategy": "IPIfNonMatch", "rules": [
            {"ip": ["geoip:private"], "outboundTag": "block"},
            {"port": "25", "outboundTag": "block"},
            {"inboundTag": ["reality", "xhttp", "hysteria", "reverse"], "outboundTag": "direct"},
        ]},
    }
    return cfg

def client_outbounds(s):
    n, addr = s["name"], s["ip"]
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
        inb.append({"tag": f"rev-{s['name']}", "port": s["p_reverse"], "protocol": "vless",
                    "settings": {"decryption": "none", "users": [
                        {"id": s["ruuid"], "flow": "xtls-rprx-vision",
                         "reverse": {"tag": f"t-{s['name']}-reverse"}}]},
                    "streamSettings": reverse_server(s)})
        tags += [f"t-{s['name']}-{m}" for m in METHODS]
    # One loopback port per path, used only by "alirewa-tunnel test".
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
              "rcert", "rkey", "p_reality", "p_xhttp", "p_hysteria", "p_reverse"]

def token():
    s = load(ETC + "/server.json")
    raw = json.dumps({k: s[k] for k in TOKEN_KEYS}, separators=(",", ":")).encode()
    print("AT1." + base64.urlsafe_b64encode(raw).decode().rstrip("="))

def add(path):
    with open(path) as f:
        t = "".join(f.read().split())
    if not t.startswith("AT1."):
        sys.exit("This is not an alirewa-tunnel token.")
    b = t[4:]
    try:
        s = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
        s = {k: s[k] for k in TOKEN_KEYS}
    except Exception:
        sys.exit("The token is incomplete. Copy the whole line again.")
    if not s["name"].isalnum() or not s["name"].isascii():
        sys.exit("Bad server name in token.")
    for o in servers():
        if o["name"] != s["name"] and o["p_reverse"] == s["p_reverse"]:
            sys.exit(f"Reverse port {s['p_reverse']} is already used by '{o['name']}'. "
                     "Reinstall the new foreign server with another --reverse-port.")
        if o["name"] == s["name"] and o["ip"] != s["ip"]:
            sys.exit(f"A server named '{s['name']}' exists ({o['ip']}). "
                     "Use another --name, or remove the old one first.")
    os.makedirs(ETC + "/servers", mode=0o700, exist_ok=True)
    save(f"{ETC}/servers/{s['name']}.json", s)
    print(s["name"], s["p_reverse"], s["ip"])

def paths():
    i = 0
    for s in servers():
        for m in METHODS:
            print(f"t-{s['name']}-{m}", SOCKS + 101 + i, s["ip"])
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
elif cmd == "new-server":
    d = load(sys.argv[2])
    for k in ("rcert", "rkey"):  # paths in, PEM text out
        with open(d[k]) as f:
            d[k] = f.read()
    save(ETC + "/server.json", d)
PY
}

apply_config() { # build, validate, then swap; a bad config never replaces a good one
  local new="$ETC/config.new.json" out
  py build "$new"
  if ! out=$(XRAY_LOCATION_ASSET=$APP "$APP/xray" run -test -c "$new" 2>&1); then
    rm -f "$new"
    printf '%s\n' "$out" | tail -n 5 >&2
    die "Xray rejected the new config. The previous one is still active."
  fi
  chown root:alirewa-tunnel "$ETC" "$new"
  chmod 750 "$ETC"
  chmod 640 "$new"
  mv -f "$new" "$ETC/config.json"
  systemctl restart $SERVICE
  sleep 1
  systemctl is-active -q $SERVICE || die "Service did not start. See: alirewa-tunnel logs"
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
  local iran_ip="" name="main" ip="" sni="" pr=443 px=8443 ph=443 pv=2087 force=0
  while (($#)); do
    case "$1" in
      --force) force=1; shift; continue ;;
      --iran-ip|--name|--public-ip|--sni|--reality-port|--xhttp-port|--hysteria-port|--reverse-port)
        [[ $# -ge 2 ]] || die "$1 needs a value" ;;
      *) die "Unknown option: $1" ;;
    esac
    case "$1" in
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
    die "Already installed. 'alirewa-tunnel token' shows the token. Use --force to create new keys (the old token stops working)."
  fi
  [[ $name =~ ^[a-zA-Z0-9]{1,16}$ ]] || die "--name: letters and digits only"
  [[ -z $sni || $sni =~ ^[a-zA-Z0-9.-]+$ ]] || die "--sni: not a valid domain"
  local p
  for p in "$pr" "$px" "$ph" "$pv"; do valid_port "$p" || die "Bad port: $p"; done
  [[ $pr != "$px" ]] || die "--reality-port and --xhttp-port must differ"
  install_deps
  if [[ -z $iran_ip && -t 0 ]]; then read -rp "Public IP of the Iran server: " iran_ip; fi
  valid_ip "$iran_ip" || die "--iran-ip is required (public IP of the Iran server)"
  for p in "$pr" "$px"; do ! port_busy "$p" tcp || die "TCP port $p is in use. Choose another one."; done
  ! port_busy "$ph" udp || die "UDP port $ph is in use. Choose another one."
  if [[ -z $ip ]]; then
    ip=$(curl -4fsS -m 10 https://api.ipify.org || curl -4fsS -m 10 https://ifconfig.me || true)
  fi
  valid_ip "$ip" || die "Could not detect the public IP. Pass --public-ip"

  install_xray
  install_self
  if [[ -z $sni ]]; then
    sni=$(pick_sni) || die "No camouflage domain answered. Pass --sni DOMAIN"
  fi
  ok "Camouflage domain: $sni"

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
 "hyauth":"$(openssl rand -hex 20)","certsha":"$sha",
 "p_reality":$pr,"p_xhttp":$px,"p_hysteria":$ph,"p_reverse":$pv}
EOF
  py new-server "$tmp/s.json"
  rm -rf "$tmp"
  tune_kernel
  apply_config
  open_port "$pr/tcp"; open_port "$px/tcp"; open_port "$ph/udp"
  ok "Foreign side is running."
  echo
  echo "Open in the provider firewall: TCP $pr, TCP $px, UDP $ph"
  echo "Token for the Iran server (secret, like a password):"
  echo
  py token
  echo
}

# --------------------------------------------------------------------- iran

add_token() {
  local tmp info name port ip
  tmp=$(mktemp)
  printf '%s' "$1" >"$tmp"
  info=$(py add "$tmp") || { rm -f "$tmp"; exit 1; }
  rm -f "$tmp"
  read -r name port ip <<<"$info"
  if port_busy "$port" tcp; then
    rm -f "$ETC/servers/$name.json"
    die "TCP port $port is in use here. Reinstall the foreign side with --reverse-port."
  fi
  open_port "$port/tcp" "$ip"
  ok "Foreign server '$name' ($ip) added. Open TCP $port in the Arvan firewall, source $ip only."
}

cmd_iran() {
  local token=""
  while (($#)); do
    case "$1" in
      --token) [[ $# -ge 2 ]] || die "--token needs a value"; token=$2; shift 2 ;;
      *) die "Unknown option: $1" ;;
    esac
  done
  [[ ! -f $ETC/server.json ]] || die "This machine is already set up as the foreign side."
  if [[ -z $token && -t 0 ]]; then read -rp "Token from the foreign server: " token; fi
  [[ -n $token ]] || die "--token is required"
  install_deps
  install_xray
  install_self
  mkdir -p "$ETC"
  chmod 750 "$ETC"
  install_unit
  add_token "$token"
  tune_kernel
  apply_config
  say "Waiting for the paths to come up"
  sleep 8
  cmd_test || true
  echo
  echo "Proxy on this server (SOCKS5 and HTTP): 127.0.0.1:$SOCKS_PORT"
}

iran_only() { [[ -d $ETC/servers ]] || die "This command is for the Iran server."; }

exit_ip() { curl -fsS -m "${2:-10}" -x "socks5h://127.0.0.1:$1" https://api.ipify.org 2>/dev/null; }

cmd_test() {
  iran_only
  local tag port ip t good=0 dir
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
  cat "$dir"/*
  good=$(grep -l 'OK' "$dir"/* | wc -l)
  rm -rf "$dir"
  ((good > 0)) || { warn "No path works. Check firewalls and the foreign server."; return 1; }
  ok "$good path(s) working"
}

cmd_status() {
  systemctl is-active -q $SERVICE && ok "service running" || warn "service stopped"
  if [[ -d $ETC/servers ]]; then
    echo "mode: $(cat $ETC/mode 2>/dev/null || echo auto)"
    local ip
    if ip=$(exit_ip $SOCKS_PORT); then ok "internet through the tunnel, exit IP $ip"
    else warn "no internet through the tunnel"; return 1; fi
  fi
}

cmd_use() {
  iran_only
  local old
  [[ -n ${1:-} ]] || die "Use: alirewa-tunnel use auto | $(py paths | cut -d' ' -f1 | tr '\n' ' ')"
  old=$(cat $ETC/mode 2>/dev/null || echo auto)
  echo "$1" >$ETC/mode
  if ! (apply_config); then echo "$old" >$ETC/mode; exit 1; fi
  ok "mode: $1"
}

cmd_remove() {
  iran_only
  local f="$ETC/servers/${1:-}.json"
  [[ -n ${1:-} && $1 =~ ^[a-zA-Z0-9]+$ && -f $f ]] || die "No such server: ${1:-}"
  (($(find $ETC/servers -name '*.json' | wc -l) > 1)) || die "This is the only server. Use uninstall instead."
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
    *) die "Use: alirewa-tunnel docker-proxy on|off" ;;
  esac
  systemctl daemon-reload
  ! systemctl is-active -q docker || systemctl restart docker
  ok "Docker proxy: $1"
}

cmd_panel() {
  iran_only
  exit_ip $SOCKS_PORT >/dev/null || die "The tunnel is down. Fix it before installing the panel."
  local tmp
  tmp=$(mktemp)
  export https_proxy=http://127.0.0.1:$SOCKS_PORT http_proxy=http://127.0.0.1:$SOCKS_PORT no_proxy=localhost,127.0.0.1
  curl -fsSL -o "$tmp" "https://raw.githubusercontent.com/MHSanaei/3x-ui/$PANEL_VERSION/install.sh" ||
    die "Could not download the 3x-ui installer."
  bash "$tmp" "$PANEL_VERSION"
  rm -f "$tmp"
}

cmd_uninstall() {
  local a=""
  if [[ ${1:-} != --yes ]]; then
    read -rp "Remove alirewa-tunnel and its keys? [y/N] " a
    [[ $a == [yY] ]] || exit 0
  fi
  systemctl disable -q --now $SERVICE 2>/dev/null || true
  if [[ -f /etc/systemd/system/docker.service.d/alirewa-tunnel.conf ]]; then
    rm -f /etc/systemd/system/docker.service.d/alirewa-tunnel.conf
    warn "Docker proxy removed. Run: systemctl daemon-reload && systemctl restart docker"
  fi
  rm -rf "$APP" "$ETC" "$UNIT" "$BIN" /etc/sysctl.d/90-alirewa-tunnel.conf
  userdel alirewa-tunnel 2>/dev/null || true
  systemctl daemon-reload
  ok "Removed"
}

main() {
  local c="${1:-help}"
  (($#)) && shift
  case "$c" in help|-h|--help) usage; return ;; version) echo "$VERSION"; return ;; esac
  need_root
  case "$c" in
    foreign) cmd_foreign "$@" ;;
    iran) cmd_iran "$@" ;;
    status) cmd_status ;;
    test) cmd_test ;;
    use) cmd_use "$@" ;;
    add) iran_only; [[ -n ${1:-} ]] || die "Use: alirewa-tunnel add TOKEN"; add_token "$1"; apply_config ;;
    remove) cmd_remove "$@" ;;
    token) [[ -f $ETC/server.json ]] || die "This command is for the foreign server."; py token ;;
    docker-proxy) cmd_docker_proxy "$@" ;;
    panel) cmd_panel ;;
    logs) journalctl -u $SERVICE -n 80 --no-pager ;;
    restart) systemctl restart $SERVICE; ok "restarted" ;;
    uninstall) cmd_uninstall "$@" ;;
    *) usage; exit 1 ;;
  esac
}

main "$@"
