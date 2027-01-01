#!/usr/bin/env bash
# Alirewa VPN: family VPN with a web panel, and a multi-path tunnel between a
# foreign server and an optional Iran server.
#
#   bash install.sh            asks which server this is and does the rest
#   bash install.sh foreign    first, on the server outside Iran
#   bash install.sh iran       then, on the server in Iran
#   bash install.sh single     one server only, no tunnel
set -euo pipefail

VERSION="0.4.0"
XRAY_VERSION="v26.12.22"
SHA_AMD64="70d9c5eaee8950b117c1a00ee118ae1e65d3bfd4217c7447a4b37b0cb9d7d34e"
SHA_ARM64="8285bb6947cd549abdee391ec022860bdf1230a410b4fc57bd2ecbedbe9c4bd6"
REPO="Alirewa/Alirewa-VPN"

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

say()  { printf '\033[36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[32m OK\033[0m %s\n' "$*"; }
warn() { printf '\033[33m !!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31mERR\033[0m %s\n' "$*" >&2; exit 1; }

need_root() { [[ $EUID -eq 0 ]] || die "Run as root (sudo -i)."; }

usage() {
  cat <<EOF
Alirewa VPN $VERSION

Install:
  install.sh                     asks a few questions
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
  Alirewa use auto|PATH          automatic tunnel path, or pin one (Iran)
  Alirewa add TOKEN | remove NAME    foreign servers (Iran)
  Alirewa token                  token for the Iran server (foreign)
  Alirewa iran-ip IP|none        address of the Iran server (foreign)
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
  say "Installing packages: ${missing[*]}"
  apt-get update -qq || warn "apt update failed, trying anyway"
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" ca-certificates >/dev/null ||
    die "Could not install: ${missing[*]}"
}

# install.sh needs the panel files next to it. When it was started alone, get the whole repo.
need_files() {
  local here tmp
  here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || pwd)"
  [[ ! -f "$here/panel/panel.py" ]] || return 0
  say "Downloading Alirewa VPN"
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
  [[ "$src" -ef "$BIN" ]] || install -m 755 "$src" "$BIN"
  ln -sf "$BIN" /usr/local/bin/alirewa
  rm -f /usr/local/bin/alirewa-tunnel
  src="$(cd "$(dirname "$src")" && pwd)"
  mkdir -p "$APP/panel"
  install -m 644 "$src"/panel/* "$APP/panel/"
  rm -rf "$APP/sites" "$APP/showcase"
  cp -r "$src/showcase" "$APP/showcase"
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
  sed -e 's/^Description=.*/Description=Alirewa VPN connections (Xray)/' -e 's/config\.json/users.json/' "$UNIT" >"$USERS_UNIT"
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
            # The Iran panel reaches this panel through the tunnel, by a name that only exists here.
            {"tag": "panel", "protocol": "freedom", "settings": {"redirect": "127.0.0.1:2095", "firewall": [
                {"action": "allow", "ip": ["127.0.0.1"], "port": "2095"}, {"action": "block"}]}},
            {"tag": "reverse-link", "protocol": "vless",
             "settings": {"address": s["iran_ip"], "port": s["p_reverse"], "id": s["ruuid"],
                          "encryption": "none", "flow": "xtls-rprx-vision",
                          "reverse": {"tag": "reverse"}},
             "streamSettings": reverse_client(s)},
        ],
        "routing": {"domainStrategy": "IPIfNonMatch", "rules": [
            {"domain": ["full:panel.alirewa.internal"], "outboundTag": "panel"},
            {"ip": ["geoip:private"], "outboundTag": "block"},
            {"port": "25", "outboundTag": "block"},
            {"inboundTag": ["reality", "xhttp", "hysteria", "reverse"], "outboundTag": "direct"},
        ]},
    }
    if not s["iran_ip"]:
        cfg["outbounds"].pop()  # no Iran server yet, so nothing to dial
    return cfg

def methods(s):
    return [m for m in METHODS if m != "reverse" or not s.get("no_reverse")]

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
        tags += [f"t-{s['name']}-{m}" for m in methods(s)]
        if s.get("no_reverse"):
            continue
        inb.append({"tag": f"rev-{s['name']}", "port": s["p_reverse"], "protocol": "vless",
                    "settings": {"decryption": "none", "users": [
                        {"id": s["ruuid"], "flow": "xtls-rprx-vision",
                         "reverse": {"tag": f"t-{s['name']}-reverse"}}]},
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
    raw = json.dumps({k: s[k] for k in TOKEN_KEYS}, separators=(",", ":")).encode()
    print("AT1." + base64.urlsafe_b64encode(raw).decode().rstrip("="))

def add(path):
    with open(path) as f:
        t = "".join(f.read().split())
    if not t.startswith("AT1."):
        sys.exit("This is not an Alirewa token.")
    b = t[4:]
    try:
        s = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)))
        s = {k: s[k] for k in TOKEN_KEYS}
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
    print(s["name"], 0 if s.get("no_reverse") else s["p_reverse"], s["ip"])

def paths():
    i = 0
    for s in servers():
        for m in methods(s):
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
elif cmd == "iran-ip":
    d = load(ETC + "/server.json")
    d["iran_ip"] = "" if sys.argv[2] == "none" else sys.argv[2]
    save(ETC + "/server.json", d)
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
  systemctl is-active -q $SERVICE || die "Service did not start. See: Alirewa logs"
}

# -------------------------------------------------------------------- panel

panel() { python3 -I "$APP/panel/panel.py" "$@"; }

setup_panel() { # role host sni domain
  local pw="" p
  say "Setting up the web panel"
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
  first_domain "$2" "${4:-}"
  echo
  echo "=================================================================="
  echo "  Panel:     $(panel url)"
  other_panels
  if [[ -n $pw && -z ${token:-} ]]; then
    echo "  Username:  admin"
    echo "  Password:  $pw"
  elif [[ -n $pw ]]; then
    echo "  Login:     same username and password as the foreign panel"
    echo "             (if it does not work after a minute: Alirewa reset)"
  fi
  echo "  Menu:      type  Alirewa"
  echo "=================================================================="
  echo "  The browser warns about the certificate until you connect a domain."
  echo "  Open these in the provider firewall: $USER_PORTS"
  if [[ $1 == iran ]] || is_single; then echo "  and for your websites: 443/tcp"; else echo "  and for the tunnel: 443/tcp 443/udp 8443/tcp"; fi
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
    echo "Already installed: updating, users and settings stay."
    cmd_update
    [[ -z $domain ]] || cmd_domain "$domain"
    return
  fi
  [[ -z $name || $name =~ ^[a-zA-Z0-9]{1,16}$ ]] && [[ $name != iran ]] || die "--name: letters and digits only, not iran"
  [[ -z $sni || $sni =~ ^[a-zA-Z0-9.-]+$ ]] || die "--sni: not a valid domain"
  local p
  for p in "$pr" "$px" "$ph" "$pv"; do valid_port "$p" || die "Bad port: $p"; done
  [[ $pr != "$px" ]] || die "--reality-port and --xhttp-port must differ"
  check_web_ports
  install_deps
  if [[ -z $iran_ip && $single == 0 && -t 0 ]]; then
    read -rp "IP of your Iran server (press Enter if you have none): " iran_ip
  fi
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
  [[ -n $name ]] || name="s$(printf '%s' "$ip" | sha256sum | cut -c1-4)"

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
  ok "Tunnel side is ready."
  setup_panel foreign "$ip" "" "$domain"
  echo
  echo "  NEXT: on the Iran server run the same installer, choose Iran, and paste this token."
  echo "  The token is a secret. Anyone who has it can use your server."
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
  if [[ $port == 0 ]]; then
    ok "Foreign server '$name' ($ip) added."
    return
  fi
  if port_busy "$port" tcp; then
    rm -f "$ETC/servers/$name.json"
    die "TCP port $port is in use here. Reinstall the foreign side with --reverse-port."
  fi
  open_port "$port/tcp" "$ip"
  ok "Foreign server '$name' ($ip) added. Open TCP $port in the provider firewall for $ip."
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
    echo "Already installed: updating, users and settings stay."
    if [[ -n $token ]]; then add_token "$token"; fi
    cmd_update
    [[ -z $token ]] || use_tunnel
    [[ -z $domain ]] || cmd_domain "$domain"
    return
  fi
  if [[ -z $token && -t 0 ]]; then
    read -rp "Token from the foreign server (press Enter if you have none): " token
  fi
  [[ -z $ip ]] || valid_ip "$ip" || die "Not a valid IP: $ip"
  check_web_ports
  install_deps
  install_xray
  install_self
  mkdir -p "$ETC/servers"
  chmod 700 "$ETC/servers"
  install_unit
  [[ -z $token ]] || add_token "$token"
  tune_kernel
  apply_config
  [[ -n $ip ]] || ip=$(py host)
  [[ -n $ip ]] || ip=$(curl -4fsS -m 10 https://api.ipify.org 2>/dev/null || true)
  [[ -n $ip ]] || ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}')
  valid_ip "$ip" || die "Could not find this server's IP. Pass --public-ip"
  if [[ -n $token ]]; then
    say "Waiting for the tunnel"
    sleep 8
    cmd_test || true
  else
    warn "No token: this server works alone. Filtered sites stay closed until you add a foreign server."
  fi
  setup_panel iran "$ip" "$sni" "$domain"
}

# Optional during install: connect the domain and get its certificate right away.
first_domain() { # ip domain
  local d=$2
  if [[ -z $d && -t 0 ]]; then
    echo
    echo "  A domain gives the panel a trusted certificate, and turns on subscription links."
    echo "  Before you type it: its A record must be $1, with the CDN cloud off,"
    echo "  and TCP 80 must be open in the provider firewall."
    d=$(ask "  Domain of this server, like ir.example.com (Enter skips): ")
  fi
  while [[ -n $d ]]; do
    if cmd_domain "$d"; then return 0; fi
    [[ -t 0 ]] || break
    d=$(ask "  Fix the record, then type the domain again (Enter skips): ")
  done
}

# The links of the other servers, known a few seconds after the two panels meet.
other_panels() {
  local _ found
  [[ -n ${token:-} ]] || return 0
  for _ in $(seq 15); do
    found=$(panel urls | grep '^Foreign' || true)
    if [[ -n $found ]]; then echo "  ${found//$'\n'/$'\n'  }"; return 0; fi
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

use_tunnel() { panel_edit act tunnel/exit exit=tunnel && ok "The Iran server now uses the tunnel"; }

cmd_domain() {
  local d=${1:-}
  [[ -n $d ]] || d=$(ask "Domain (example: vpn.example.com): ")
  echo "Its A record must point to this server, directly or through Cloudflare."
  panel_edit act domain "domain=$d" || return 1
  echo "Waiting for the SSL certificate (port 80 must be open)"
  local _
  for _ in $(seq 24); do
    if curl -fsS -o /dev/null -m 5 --resolve "$d:2096:127.0.0.1" "https://$d:2096/assets/app.css" 2>/dev/null; then
      ok "Certificate is active. Panel: $(panel url)"
      return 0
    fi
    sleep 5
  done
  warn "No certificate yet. It keeps trying by itself. See: Alirewa logs"
}

cmd_reset() {
  local u="" p=""
  if [[ -t 0 && $# -eq 0 ]]; then
    u=$(ask "New username (Enter keeps the current one): ")
    p=$(ask "New password, 10 characters or more (Enter makes one): ")
  else u=${1:-}; p=${2:-}; fi
  panel_edit login "$u" "$p" && echo "Panel:     $(panel url)"
}

cmd_ports() {
  echo "Open these for everyone:   $USER_PORTS"
  if is_single; then echo "For websites:              443/tcp"
  elif [[ -f $ETC/server.json ]]; then echo "For the tunnel:            443/tcp 443/udp 8443/tcp"
  else
    echo "For websites:              443/tcp"
    echo "For the tunnel:            2087/tcp"
  fi
  echo "ArvanCloud: panel > Cloud server > Firewall (security group) > add inbound rules."
  echo "Hetzner:    nothing to do unless you created a firewall for this server."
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
      0 | q | "") return ;;
      *) echo "  Type a number from the list." ;;
    esac
  done
}

cmd_menu() {
  local a
  if [[ -f $ETC/panel.json && ! ${BASH_SOURCE[0]} -ef $BIN ]]; then
    echo "Already installed: updating, users and settings stay."
    cmd_update
    return
  fi
  [[ -t 0 ]] || { usage; exit 1; }
  if [[ -f $ETC/panel.json ]]; then manage; return; fi
  echo
  echo "  Alirewa VPN $VERSION"
  echo
  echo "  Which server is this?"
  echo "    1) Foreign server, with an Iran server beside it   (install this one first)"
  echo "    2) Iran server"
  echo "    3) My only server, outside Iran"
  echo
  read -rp "  1, 2 or 3: " a
  case "$a" in
    1) cmd_foreign ;;
    2) cmd_iran ;;
    3) cmd_foreign --single ;;
    *) die "Type 1, 2 or 3." ;;
  esac
}

cmd_update() {
  [[ -f $ETC/panel.json ]] || die "Not installed yet."
  install_xray
  install_self
  install_unit
  apply_config
  panel apply
  systemctl restart alirewa-panel
  ok "Updated to $VERSION. Panel: $(panel url)"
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
  rm -rf "$APP" "$ETC" "$UNIT" "$BIN" /usr/local/bin/alirewa /etc/sysctl.d/90-alirewa-tunnel.conf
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
      py iran-ip "$1"; apply_config ;;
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
