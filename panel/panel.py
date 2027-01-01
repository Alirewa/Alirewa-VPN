#!/usr/bin/env python3
"""Alirewa VPN panel: a small family control panel. Python standard library only.

Listens on 127.0.0.1 behind Caddy, which provides HTTPS. Runs as root because it
writes the service configs and restarts them.
"""
import base64
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit

APP = os.environ.get("ALIREWA_APP", "/opt/alirewa-tunnel")
ETC = os.environ.get("ALIREWA_ETC", "/etc/alirewa-tunnel")
WEB = os.path.dirname(os.path.abspath(__file__))
STATE = ETC + "/panel.json"
CLI = "/usr/local/bin/alirewa-tunnel"
CADDYFILE = "/etc/caddy/Caddyfile"
SOCKS, PANEL, WS, API = 2080, 2095, 2094, 2093  # loopback only
SS_METHOD = "2022-blake3-aes-128-gcm"
WG_NET = "10.66.0."
SNI = {
    "iran": ["www.digikala.com", "www.aparat.com", "www.varzesh3.com", "divar.ir", "snapp.ir"],
    "foreign": ["www.samsung.com", "www.nvidia.com", "www.oracle.com", "www.microsoft.com"],
}
PROTOCOLS = {"reality": (2053, "tcp"), "ws": (2096, "tcp"), "hysteria": (2055, "udp"),
             "wireguard": (51820, "udp"), "shadowsocks": (2054, "tcp+udp")}
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")

lock = threading.RLock()
state = {}
live = {"paths": [], "exit_ip": "", "checked": 0, "cert": None, "linked": None, "remote": {},
        "test": {"at": 0, "running": False, "protocols": [], "sites": []}}
TEST_SITES = [("یوتیوب", "https://www.youtube.com/generate_204"), ("تلگرام", "https://web.telegram.org/"),
              ("اینستاگرام", "https://www.instagram.com/"), ("ایکس", "https://x.com/")]
SYNC_URL = "http://panel.alirewa.internal:2095/sync"  # only resolvable inside the tunnel


class Fail(Exception):
    """A message for the person using the panel."""


def run(cmd, stdin=None, timeout=60):
    p = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, "XRAY_LOCATION_ASSET": APP})
    return p.returncode, p.stdout, p.stderr


# ------------------------------------------------------------------ state

def write_file(path, text, mode=0o600):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def save():
    write_file(STATE, json.dumps(state, ensure_ascii=False, indent=1))


def load():
    with open(STATE, encoding="utf-8") as f:
        state.clear()
        state.update(json.load(f))


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1)
    return {"salt": salt, "hash": h.hex()}


def check_password(pw):
    want = state["password"]
    return hmac.compare_digest(hash_password(pw, want["salt"])["hash"], want["hash"])


def xray_keys(kind):  # kind: x25519 | wg ; returns private, public
    code, out, err = run([APP + "/xray", kind])
    vals = [line.split(":", 1)[1].strip() for line in out.splitlines() if ":" in line]
    if code or len(vals) < 2:
        raise Fail("ساخت کلید انجام نشد.")
    return vals[0], vals[1]


def find_sni():
    """A site this server can reach that speaks TLS 1.3 and HTTP/2."""
    for name in SNI[state["role"]]:
        try:
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.set_alpn_protocols(["h2"])
            with socket.create_connection((name, 443), timeout=5) as raw, \
                    ctx.wrap_socket(raw, server_hostname=name) as s:
                if s.selected_alpn_protocol() == "h2":
                    return name
        except (OSError, ValueError):
            pass
    return ""


def init(role, host, sni=""):
    """First install: create keys, an admin password and the first person."""
    password = secrets.token_urlsafe(9)
    state.clear()
    state.update(role=role, host=host, port=2096, base=secrets.token_urlsafe(9),
                 password=hash_password(password), domain="", sites=[], people=[], testers=[],
                 exit="tunnel" if role == "iran" and tunnel_servers() else "direct")
    rp, rk = xray_keys("x25519")
    wp, wk = xray_keys("wg")
    with open(ETC + "/users-cert.pem", encoding="ascii") as f:
        der = ssl.PEM_cert_to_DER_cert(f.read())
    state["keys"] = {
        "reality_priv": rp, "reality_pub": rk, "sid": secrets.token_hex(8), "sni": sni or find_sni(),
        "wg_priv": wp, "wg_pub": wk, "ss": base64.b64encode(os.urandom(16)).decode(),
        "ws_path": "/" + secrets.token_urlsafe(9), "cert_sha": hashlib.sha256(der).hexdigest()}
    state["protocols"] = {k: True for k in PROTOCOLS}
    if not state["keys"]["sni"]:
        state["protocols"]["reality"] = False
    state["testers"].append({**new_person("tester", 2), "id": "tester-" + role})
    add_person("خودم", apply=False)
    save()
    return password


# ----------------------------------------------------------------- people

def free_wg():
    used = {p["wg_n"] for p in state["people"] + state["testers"]}
    free = next((n for n in range(2, 250) if n not in used), None)
    if free is None:
        raise Fail("ظرفیت پر است.")
    return free


def add_person(name, apply=True):
    name = " ".join(str(name).split())[:40]
    if not name:
        raise Fail("یک نام بنویس.")
    if any(p["name"] == name for p in state["people"]):
        raise Fail("این نام قبلاً هست.")
    free = free_wg()
    state["people"].append(new_person(name, free))
    if apply:
        commit()


def new_person(name, wg_n):
    priv, pub = xray_keys("wg")
    h = secrets.token_hex(16)
    return {
        "id": secrets.token_hex(4), "name": name, "token": secrets.token_urlsafe(18),
        "uuid": f"{h[:8]}-{h[8:12]}-4{h[13:16]}-a{h[17:20]}-{h[20:]}",
        "ss": base64.b64encode(os.urandom(16)).decode(),
        "wg_priv": priv, "wg_pub": pub, "wg_n": wg_n, "on": True, "up": 0, "down": 0, "seen": 0}


def everyone():
    """Active people plus the built-in account that the self-test connects with."""
    return [p for p in state["people"] if p["on"]] + state["testers"]


def person(pid):
    for p in state["people"]:
        if p["id"] == pid:
            return p
    raise Fail("این شخص پیدا نشد.")


def enabled(proto):
    if not state["protocols"].get(proto):
        return False
    if proto == "ws":
        return bool(state["domain"])
    if proto == "reality":
        return bool(state["keys"]["sni"])
    return True


def entry():
    """Everything a client needs to know about this server. Public parts only, except the
    Shadowsocks server key, which every Shadowsocks link carries anyway."""
    k = state["keys"]
    return {"host": state["host"], "domain": state["domain"], "port": state["port"], "sni": k["sni"],
            "pbk": k["reality_pub"], "sid": k["sid"], "cert": k["cert_sha"], "ws_path": k["ws_path"],
            "ss": k["ss"], "wg_pub": k["wg_pub"], "on": [x for x in PROTOCOLS if enabled(x)]}


def links(p, e=None, label=""):
    """(protocol, text) pairs. Every text is a link an app can import, or a WireGuard file."""
    e = e or entry()
    host = e["domain"] or e["host"]
    addr = f"[{host}]" if ":" in host else host
    wg_n = e.get("wg_n", {}).get(p["id"], p["wg_n"])
    out = []

    def tag(name):
        return quote(" ".join(x for x in (p["name"], label, name) if x), safe="")
    if "reality" in e["on"]:
        out.append(("reality", f"vless://{p['uuid']}@{addr}:{PROTOCOLS['reality'][0]}?encryption=none"
                    f"&flow=xtls-rprx-vision&type=tcp&security=reality&sni={e['sni']}&fp=chrome"
                    f"&pbk={e['pbk']}&sid={e['sid']}#{tag('Reality')}"))
    if "ws" in e["on"]:
        d = e["domain"]
        out.append(("ws", f"vless://{p['uuid']}@{d}:{e['port']}?encryption=none&type=ws&security=tls"
                    f"&sni={d}&fp=chrome&host={d}&path={quote(e['ws_path'], safe='')}#{tag('WebSocket')}"))
    if "hysteria" in e["on"]:
        out.append(("hysteria", f"hysteria2://{p['uuid']}@{addr}:{PROTOCOLS['hysteria'][0]}/"
                    f"?sni=alirewa.local&insecure=1&pinSHA256={e['cert']}#{tag('Hysteria2')}"))
    if "shadowsocks" in e["on"]:
        user = quote(SS_METHOD, safe="") + ":" + quote(f"{e['ss']}:{p['ss']}", safe="")
        out.append(("shadowsocks", f"ss://{user}@{addr}:{PROTOCOLS['shadowsocks'][0]}#{tag('Shadowsocks')}"))
    if "wireguard" in e["on"]:
        out.append(("wireguard", "\n".join([
            "[Interface]", f"PrivateKey = {p['wg_priv']}", f"Address = {WG_NET}{wg_n}/32",
            "DNS = 1.1.1.1", "MTU = 1280", "", "[Peer]", f"PublicKey = {e['wg_pub']}",
            "AllowedIPs = 0.0.0.0/0, ::/0", f"Endpoint = {addr}:{PROTOCOLS['wireguard'][0]}",
            "PersistentKeepalive = 25", ""])))
    return out


def entries():
    """(key, title, entry): this server first, then every foreign server it is linked to."""
    here = "از ایران" if state["role"] == "iran" else "مستقیم به خارج"
    out = [("here", here, entry())]
    for name, e in state.get("remotes", {}).items():
        out.append((name, "مستقیم به خارج" + ("" if name == "main" else f" ({name})"), e))
    return out


def all_links(p):
    multi = len(entries()) > 1
    short = {"از ایران": "ایران"}
    return [{"from": key, "title": title, "links": links(p, e, short.get(title, "خارج") if multi else "")}
            for key, title, e in entries()]


def link_text(p, where, proto):
    for key, _, e in entries():
        if key == where:
            return dict(links(p, e)).get(proto)
    return None


# ---------------------------------------------------------------- configs

def users_config():
    k = state["keys"]
    people = everyone()
    sniff = {"enabled": True, "destOverride": ["http", "tls", "quic"]}
    inb = []

    def add(tag, **kw):
        inb.append({"tag": tag, "sniffing": sniff, **kw})
    if people and enabled("reality"):
        add("reality", port=PROTOCOLS["reality"][0], protocol="vless",
            settings={"decryption": "none", "users": [
                {"id": p["uuid"], "email": p["id"], "flow": "xtls-rprx-vision"} for p in people]},
            streamSettings={"network": "raw", "security": "reality", "realitySettings": {
                "target": k["sni"] + ":443", "serverNames": [k["sni"]],
                "privateKey": k["reality_priv"], "shortIds": [k["sid"]]}})
    if people and enabled("ws"):
        add("ws", listen="127.0.0.1", port=WS, protocol="vless",
            settings={"decryption": "none", "users": [
                {"id": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "ws", "wsSettings": {"path": k["ws_path"]}})
    if people and enabled("hysteria"):
        add("hysteria", port=PROTOCOLS["hysteria"][0], protocol="hysteria",
            settings={"version": 2, "users": [{"auth": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "hysteria", "security": "tls", "hysteriaSettings": {"version": 2},
                            "tlsSettings": {"alpn": ["h3"], "certificates": [
                                {"certificateFile": ETC + "/users-cert.pem",
                                 "keyFile": ETC + "/users-key.pem"}]}})
    if people and enabled("shadowsocks"):
        add("shadowsocks", port=PROTOCOLS["shadowsocks"][0], protocol="shadowsocks",
            settings={"network": "tcp,udp", "method": SS_METHOD, "password": k["ss"],
                      "users": [{"password": p["ss"], "email": p["id"]} for p in people]})
    if people and enabled("wireguard"):
        add("wireguard", port=PROTOCOLS["wireguard"][0], protocol="wireguard",
            settings={"secretKey": k["wg_priv"], "mtu": 1280, "peers": [
                {"publicKey": p["wg_pub"], "allowedIPs": [f"{WG_NET}{p['wg_n']}/32"], "email": p["id"]}
                for p in people]})
    if state["role"] == "iran" and state["exit"] == "tunnel":
        # Everything goes to the tunnel, which also decides what stays inside Iran.
        out = {"tag": "out", "protocol": "socks", "settings": {"address": "127.0.0.1", "port": SOCKS}}
    else:
        out = {"tag": "out", "protocol": "freedom"}
    return {
        "log": {"loglevel": "warning", "access": "none"},
        "stats": {}, "api": {"tag": "api", "listen": f"127.0.0.1:{API}", "services": ["StatsService"]},
        "policy": {"levels": {"0": {"handshake": 8, "connIdle": 600,
                                    "statsUserUplink": True, "statsUserDownlink": True}}},
        "inbounds": inb,
        "outbounds": [out, {"tag": "block", "protocol": "freedom", "settings": {
            "firewall": [{"action": "block", "delay": 0, "logLevel": "none"}]}}],
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"ip": ["geoip:private"], "outboundTag": "block"},
            {"domain": ["domain:alirewa.internal"], "outboundTag": "block"},
            {"port": "25", "outboundTag": "block"}]},
    }


def caddy_config():
    port, up = state["port"], f"127.0.0.1:{PANEL}"
    body = ["\t@ws path " + state["keys"]["ws_path"],
            f"\treverse_proxy @ws 127.0.0.1:{WS}", f"\treverse_proxy {up}"]
    host = state["host"]
    addr = f"[{host}]" if ":" in host else host
    out = ["# Written by the Alirewa panel. Manual changes are lost.",
           "{", "\tskip_install_trust", f"\tdefault_sni {host}", "}", "",
           f"https://{addr}:{port} {{", "\ttls internal", *body, "}"]
    acme = ["\ttls {", "\t\tissuer acme {", "\t\t\tdisable_tlsalpn_challenge", "\t\t}", "\t}"]
    if state["domain"]:
        out += ["", f"https://{state['domain']}:{port} {{", *acme, *body, "}"]
    for s in state["sites"]:
        out += ["", f"{s['domain']} {{", "\tencode gzip", f"\treverse_proxy 127.0.0.1:{s['port']}", "}"]
    return "\n".join(out) + "\n"


def apply_users():
    new = ETC + "/users.new.json"
    write_file(new, json.dumps(users_config(), indent=1), 0o640)
    shutil.chown(new, "root", "alirewa-tunnel")
    code, out, err = run([APP + "/xray", "run", "-test", "-c", new])
    if code:
        os.unlink(new)
        sys.stderr.write((out + err)[-1500:] + "\n")
        raise Fail("این تغییر پذیرفته نشد و تنظیم قبلی فعال ماند.")
    os.replace(new, ETC + "/users.json")
    if run(["systemctl", "restart", "alirewa-users"])[0]:
        raise Fail("سرویس اتصال‌ها بالا نیامد.")


def apply_caddy():
    new = CADDYFILE + ".new"
    write_file(new, caddy_config(), 0o644)
    code, out, err = run(["caddy", "validate", "--adapter", "caddyfile", "--config", new])
    if code:
        os.unlink(new)
        sys.stderr.write(err[-1500:] + "\n")
        raise Fail("تنظیم دامنه پذیرفته نشد.")
    os.replace(new, CADDYFILE)
    if run(["systemctl", "reload-or-restart", "caddy"])[0]:
        raise Fail("وب‌سرور بالا نیامد.")


def commit(users=True, caddy=False):
    """Apply the edited state; on failure go back to what is on disk."""
    try:
        if users:
            collect_stats()
            apply_users()
        if caddy:
            apply_caddy()
        save()
    except (Fail, OSError, subprocess.SubprocessError):
        load()
        if caddy:
            try:
                apply_caddy()
            except Fail:
                pass
        raise


# ------------------------------------------------------------- monitoring

def collect_stats():
    """Xray counters are read and reset, then added to the saved totals."""
    with lock:
        code, out, _ = run([APP + "/xray", "api", "statsquery", f"--server=127.0.0.1:{API}",
                            "-pattern", "user>>>", "-reset"], timeout=10)
        if code:
            return
        try:
            stats = json.loads(out or "{}").get("stat") or []
        except ValueError:
            return
        by_id, now, changed = {p["id"]: p for p in state["people"]}, int(time.time()), False
        for s in stats:
            part, val = s.get("name", "").split(">>>"), int(s.get("value") or 0)
            if len(part) != 4 or not val or part[1] not in by_id:
                continue
            p = by_id[part[1]]
            p["up" if part[3] == "uplink" else "down"] += val
            p["seen"] = now
            changed = True
        return changed


def tunnel_servers():
    """Foreign servers known to this Iran server, as saved by the installer."""
    out = []
    try:
        for f in sorted(os.listdir(ETC + "/servers")):
            if f.endswith(".json"):
                with open(f"{ETC}/servers/{f}") as h:
                    out.append(json.load(h))
    except OSError:
        pass
    return out


def tunnel_paths():
    if state["role"] != "iran" or not tunnel_servers():
        return []
    return [line.split() for line in run([CLI, "paths"])[1].splitlines() if line.strip()]


def probe():
    if state["role"] != "iran":
        return linked()
    procs = []
    for tag, port, ip in tunnel_paths():
        procs.append((tag, ip, subprocess.Popen(
            ["curl", "-fsS", "-o", "/dev/null", "-m", "10", "-w", "%{time_total}",
             "-x", f"socks5h://127.0.0.1:{port}", "https://www.gstatic.com/generate_204"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)))
    exit_ip = subprocess.Popen(["curl", "-fsS", "-m", "10", "-x", f"socks5h://127.0.0.1:{SOCKS}",
                                "https://api.ipify.org"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    paths = []
    for tag, ip, p in procs:
        out = p.communicate()[0]
        _, server, method = tag.split("-", 2)
        paths.append({"tag": tag, "server": server, "method": method, "ip": ip,
                      "ms": round(float(out) * 1000) if p.returncode == 0 else None})
    live["paths"], live["exit_ip"] = paths, exit_ip.communicate()[0].strip()[:45]
    live["checked"] = int(time.time())


def linked():
    """Foreign side: which tunnel paths does the Iran server hold open right now?"""
    with open(ETC + "/server.json") as f:
        s = json.load(f)
    if not s.get("iran_ip"):
        live["linked"] = None
        return
    found = set()
    for line in run(["ss", "-Htn", "state", "established", "dst", s["iran_ip"]])[1].splitlines():
        cols = line.split()
        here, there = cols[-2].rsplit(":", 1)[1], cols[-1].rsplit(":", 1)[1]
        for name, port, side in (("reality", s["p_reality"], here), ("xhttp", s["p_xhttp"], here),
                                 ("reverse", s["p_reverse"], there)):
            if side == str(port):
                found.add(name)
    live["linked"], live["checked"] = sorted(found), int(time.time())


def sync():
    """Iran side: give every foreign server the family list, take back its public entry data.
    The request travels inside the tunnel, so nothing is exposed on the internet."""
    if state["role"] != "iran":
        return
    with lock:
        keep = ("id", "name", "token", "uuid", "ss", "wg_priv", "wg_pub", "on")
        people = [{k: p[k] for k in keep} for p in state["people"] + state["testers"]]
    fresh = {}
    for s in tunnel_servers():
        body = json.dumps({"secret": s.get("sync", ""), "people": people})
        for tag, port, _ in tunnel_paths():
            if tag.split("-", 2)[1] != s["name"]:
                continue
            code, out, _ = run(["curl", "-fsS", "-m", "15", "-x", f"socks5h://127.0.0.1:{port}", "-H",
                                "X-Panel: 1", "--data-binary", "@-", SYNC_URL], stdin=body, timeout=20)
            if code == 0:
                fresh[s["name"]] = json.loads(out)
                break
    with lock:
        names = {s["name"] for s in tunnel_servers()}
        old = state.get("remotes", {})
        new = {n: fresh.get(n) or old[n] for n in sorted(names) if n in fresh or n in old}
        if new != old:
            state["remotes"] = new
            save()


def sync_soon():
    def job():
        try:
            sync()
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            sys.stderr.write(f"sync: {e}\n")
    threading.Thread(target=job, daemon=True).start()


def receive_sync(body):
    """Foreign side of sync(). People added here by hand are kept."""
    with open(ETC + "/server.json") as f:
        want = json.load(f).get("sync", "")
    if not want or not hmac.compare_digest(str(body.get("secret", "")), want):
        return None
    fields = {"id": r"[\w-]{4,20}", "name": r".{1,40}", "token": r"[\w-]{20,40}", "uuid": r"[0-9a-f-]{36}",
              "ss": r"[\w+/=]{24}", "wg_priv": r"[\w+/=-]{43,44}", "wg_pub": r"[\w+/=-]{43,44}"}
    sent = []
    for p in body.get("people", [])[:200]:
        if not all(re.fullmatch(rx, str(p.get(k, ""))) for k, rx in fields.items()):
            return None
        sent.append({**{k: p[k] for k in fields}, "on": bool(p.get("on")), "synced": True})
    before = json.dumps([state["people"], state["testers"]])
    for group, match in (("people", False), ("testers", True)):
        old = {p["id"]: p for p in state[group]}
        state[group] = [p for p in state[group] if not p.get("synced")]
        for p in sent:
            if p["id"].startswith("tester") != match:
                continue
            was = old.get(p["id"], {})
            state[group].append({"up": 0, "down": 0, "seen": 0, **was, **p,
                                 "wg_n": was.get("wg_n") or 0})
    for p in state["people"] + state["testers"]:
        p["wg_n"] = p["wg_n"] or free_wg()
    if json.dumps([state["people"], state["testers"]]) != before:
        commit()
    return {**entry(), "wg_n": {p["id"]: p["wg_n"] for p in state["people"] + state["testers"]}}


def client_outbound(proto, p, e, address):
    """The same connection a phone would make, as an Xray outbound."""
    port = PROTOCOLS[proto][0]
    if proto == "reality":
        return {"protocol": "vless", "settings": {"address": address, "port": port, "id": p["uuid"],
                                                  "encryption": "none", "flow": "xtls-rprx-vision"},
                "streamSettings": {"network": "raw", "security": "reality", "realitySettings": {
                    "serverName": e["sni"], "fingerprint": "chrome", "password": e["pbk"],
                    "shortId": e["sid"]}}}
    if proto == "ws":
        return {"protocol": "vless", "settings": {"address": address, "port": e["port"], "id": p["uuid"],
                                                  "encryption": "none"},
                "streamSettings": {"network": "ws", "security": "tls",
                                   "tlsSettings": {"serverName": e["domain"], "fingerprint": "chrome"},
                                   "wsSettings": {"path": e["ws_path"], "host": e["domain"]}}}
    if proto == "hysteria":
        return {"protocol": "hysteria", "settings": {"version": 2, "address": address, "port": port},
                "streamSettings": {"network": "hysteria", "security": "tls",
                                   "hysteriaSettings": {"version": 2, "auth": p["uuid"]},
                                   "tlsSettings": {"serverName": "alirewa.local", "alpn": ["h3"],
                                                   "pinnedPeerCertSha256": e["cert"]}}}
    if proto == "shadowsocks":
        return {"protocol": "shadowsocks", "settings": {"address": address, "port": port,
                                                        "method": SS_METHOD, "password": f"{e['ss']}:{p['ss']}"}}
    wg_n = e.get("wg_n", {}).get(p["id"], p["wg_n"])
    return {"protocol": "wireguard", "settings": {
        "secretKey": p["wg_priv"], "address": [f"{WG_NET}{wg_n}/32"], "mtu": 1280, "noKernelTun": True,
        "peers": [{"publicKey": e["wg_pub"], "endpoint": f"{address}:{port}"}]}}


def fetch_time(url, proxy=None):
    cmd = ["curl", "-sS", "-o", "/dev/null", "-m", "12", "-w", "%{http_code} %{time_total}"]
    return subprocess.Popen(cmd + (["-x", proxy] if proxy else ["--noproxy", "*"]) + [url],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def fetch_result(proc):
    out = proc.communicate()[0].split()
    return round(float(out[1]) * 1000) if proc.returncode == 0 and out[0] != "000" else None


def self_test():
    """Connect with every protocol like a real client and open filtered sites through it.
    One short-lived Xray process. Nothing runs between tests."""
    if live["test"]["running"]:
        return
    live["test"]["running"] = True
    cfg = ETC + "/test.json"
    client = None
    try:
        with lock:
            tester = state["testers"][0]
            items = [(key, title, x, client_outbound(x, tester, e, "127.0.0.1" if key == "here" else e["host"]))
                     for key, title, e in entries() for x in e["on"]]
        base = 2300
        conf = {"log": {"loglevel": "none"}, "inbounds": [], "outbounds": [], "routing": {"rules": []}}
        for i, (*_, out) in enumerate(items):
            conf["inbounds"].append({"tag": f"i{i}", "listen": "127.0.0.1", "port": base + i, "protocol": "socks"})
            conf["outbounds"].append({"tag": f"o{i}", **out})
            conf["routing"]["rules"].append({"inboundTag": [f"i{i}"], "outboundTag": f"o{i}"})
        results = []
        if items:
            write_file(cfg, json.dumps(conf))
            client = subprocess.Popen([APP + "/xray", "run", "-c", cfg], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
            time.sleep(2)
            procs = [fetch_time("https://www.gstatic.com/generate_204", f"socks5h://127.0.0.1:{base + i}")
                     for i in range(len(items))]
            results = [{"from": k, "title": t, "key": x, "ms": fetch_result(p)}
                       for (k, t, x, _), p in zip(items, procs)]
        best = next((i for i, r in enumerate(results) if r["ms"] is not None and r["from"] == "here"), None)
        pairs = [(name, fetch_time(url), fetch_time(url, f"socks5h://127.0.0.1:{base + best}")
                  if best is not None else None) for name, url in TEST_SITES]
        sites = [{"name": n, "direct": fetch_result(a) is not None,
                  "vpn": b is not None and fetch_result(b) is not None} for n, a, b in pairs]
        live["test"].update(at=int(time.time()), protocols=results, sites=sites)
    finally:
        if client:
            client.terminate()
            client.wait()
        if os.path.exists(cfg):
            os.unlink(cfg)
        live["test"]["running"] = False


def check_cert():
    """True when the panel domain already serves a trusted certificate."""
    d = state["domain"]
    if not d:
        live["cert"] = None
        return
    try:
        with socket.create_connection(("127.0.0.1", state["port"]), timeout=5) as raw, \
                ssl.create_default_context().wrap_socket(raw, server_hostname=d):
            live["cert"] = True
    except OSError:
        live["cert"] = False


def monitor():
    n = 0
    while True:
        # every: number of 30-second ticks between runs
        for job, every, first in ((collect_stats, 1, 0), (check_cert, 2, 0), (probe, 2, 0),
                                  (sync, 20, 1), (self_test, 720, 2)):
            if n % every == first:
                try:
                    if job() and job is collect_stats:
                        with lock:
                            save()
                except Exception as e:  # the loop must survive any single failure
                    sys.stderr.write(f"{job.__name__}: {e}\n")
        n += 1
        time.sleep(30)


def machine():
    try:
        with open("/proc/meminfo") as f:
            mem = {a.split(":")[0]: int(a.split()[1]) for a in f if a.split()[1].isdigit()}
        with open("/proc/uptime") as f:
            up = int(float(f.read().split()[0]))
        disk = shutil.disk_usage("/")
        return {"ram": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"])),
                "disk": round(100 * disk.used / disk.total), "uptime": up}
    except (OSError, KeyError, ValueError):
        return {}


def tunnel_mode():
    try:
        with open(ETC + "/mode") as f:
            return f.read().strip() or "auto"
    except OSError:
        return "auto"


def public_url():
    host = state["domain"] if state["domain"] and live["cert"] else state["host"]
    return f"https://{host}:{state['port']}"


def view():
    now, url = int(time.time()), public_url()
    return {
        "role": state["role"], "host": state["host"], "port": state["port"], "domain": state["domain"],
        "cert": live["cert"], "sites": state["sites"], "machine": machine(),
        "tunnel": {"mode": tunnel_mode(), "paths": live["paths"], "exit_ip": live["exit_ip"],
                   "checked": live["checked"], "linked": live["linked"], "exit": state["exit"],
                   "servers": [{"name": s["name"], "ip": s["ip"]} for s in tunnel_servers()]},
        "test": live["test"],
        "protocols": [{"key": k, "on": state["protocols"][k], "ready": enabled(k),
                       "port": p, "net": n} for k, (p, n) in PROTOCOLS.items()],
        "people": [{"id": p["id"], "name": p["name"], "on": p["on"], "up": p["up"], "down": p["down"],
                    "seen": p["seen"], "online": p["seen"] > now - 75, "page": f"{url}/u/{p['token']}",
                    "synced": p.get("synced", False), "groups": [
                        {"from": g["from"], "title": g["title"],
                         "links": [{"key": k, "text": t} for k, t in g["links"]]} for g in all_links(p)]}
                   for p in state["people"]],
    }


# ----------------------------------------------------------------- actions

def clean_domain(value):
    d = str(value).strip().lower().rstrip(".")
    d = re.sub(r"^https?://", "", d).split("/")[0]
    try:
        d = d.encode("idna").decode()
    except UnicodeError:
        raise Fail("این دامنه درست نیست.")
    if not DOMAIN_RE.match(d):
        raise Fail("این دامنه درست نیست. نمونه: vpn.example.com")
    return d


def require_dns(domain):
    try:
        found = {a[4][0] for a in socket.getaddrinfo(domain, 80, type=socket.SOCK_STREAM)}
    except OSError:
        found = set()
    if state["host"] not in found:
        now = "، ".join(sorted(found)) or "هیچ آدرسی"
        raise Fail(f"{domain} الان به {now} وصل است. یک رکورد A با مقدار {state['host']} بساز و "
                   "چند دقیقه بعد دوباره بزن.")


def cli(*args, stdin=None):
    code, out, err = run([CLI, *args], stdin=stdin)
    if code:
        text = re.sub(r"\x1b\[[0-9;]*m", "", err).strip().splitlines()
        raise Fail(text[-1].replace("ERR ", "") if text else "انجام نشد.")
    return out


def act_people_add(b):
    add_person(b.get("name", ""))
    sync_soon()


def act_people_toggle(b):
    p = person(b.get("id"))
    p["on"] = not p["on"]
    commit()
    sync_soon()


def act_people_delete(b):
    state["people"].remove(person(b.get("id")))
    commit()
    sync_soon()


def act_protocol(b):
    key = b.get("key")
    if key not in PROTOCOLS:
        raise Fail("این پروتکل وجود ندارد.")
    on = not state["protocols"][key]
    if on and key == "reality" and not state["keys"]["sni"]:
        state["keys"]["sni"] = find_sni()
        if not state["keys"]["sni"]:
            raise Fail("هیچ سایت مناسبی برای استتار از این سرور باز نشد. بعداً دوباره امتحان کن.")
    state["protocols"][key] = on
    commit()


def act_domain(b):
    if not str(b.get("domain", "")).strip():
        state["domain"] = ""
    else:
        d = clean_domain(b["domain"])
        if any(s["domain"] == d for s in state["sites"]):
            raise Fail("این دامنه برای یک سایت استفاده شده. یک زیردامنهٔ دیگر بده.")
        require_dns(d)
        state["domain"] = d
    live["cert"] = None
    commit(caddy=True)


def act_site_add(b):
    if state["role"] != "iran":
        raise Fail("روی سرور خارج پورت 443 مال تانل است. سایت‌ها را روی سرور ایران بگذار.")
    d = clean_domain(b.get("domain", ""))
    if d == state["domain"] or any(s["domain"] == d for s in state["sites"]):
        raise Fail("این دامنه قبلاً اضافه شده.")
    try:
        port = int(b.get("port"))
    except (TypeError, ValueError):
        port = 0
    if not 1024 <= port <= 65535 or port in (SOCKS, PANEL, WS, API, 2019):
        raise Fail("پورت باید عددی بین 1024 و 65535 باشد. نمونه: 3001")
    require_dns(d)
    state["sites"].append({"domain": d, "port": port})
    commit(users=False, caddy=True)


def act_site_delete(b):
    state["sites"] = [s for s in state["sites"] if s["domain"] != b.get("domain")]
    commit(users=False, caddy=True)


def act_tunnel_use(b):
    cli("use", str(b.get("path", "")))


def act_tunnel_add(b):
    if state["role"] != "iran":
        raise Fail("توکن را باید در پنل سرور ایران وارد کنی.")
    first = not tunnel_servers()
    cli("add", "-", stdin=str(b.get("token", "")))
    if first:
        state["exit"] = "tunnel"
        commit()


def act_tunnel_remove(b):
    cli("remove", str(b.get("name", "")))
    state.get("remotes", {}).pop(b.get("name"), None)
    if not tunnel_servers():
        state["exit"] = "direct"
        live.update(paths=[], exit_ip="")
    commit()


def act_exit(b):
    if state["role"] != "iran" or b.get("exit") not in ("tunnel", "direct"):
        raise Fail("این گزینه اینجا کاربرد ندارد.")
    if b["exit"] == "tunnel" and not tunnel_servers():
        raise Fail("اول در تنظیمات، توکن سرور خارج را اضافه کن.")
    state["exit"] = b["exit"]
    commit()


def act_self_test(b):
    self_test()


def act_tunnel_test(b):
    probe()


def act_iran_ip(b):
    ip = str(b.get("ip", "")).strip()
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise Fail("این IP درست نیست.")
    cli("iran-ip", ip)


def act_password(b):
    if not check_password(str(b.get("old", ""))):
        raise Fail("رمز فعلی درست نیست.")
    new = str(b.get("new", ""))
    if len(new) < 10:
        raise Fail("رمز تازه باید دست‌کم ۱۰ نویسه باشد.")
    state["password"] = hash_password(new)
    save()
    sessions.clear()


ACTIONS = {
    "people/add": act_people_add, "people/toggle": act_people_toggle, "people/delete": act_people_delete,
    "protocol": act_protocol, "domain": act_domain, "sites/add": act_site_add,
    "sites/delete": act_site_delete, "tunnel/use": act_tunnel_use, "tunnel/add": act_tunnel_add,
    "tunnel/test": act_tunnel_test, "tunnel/remove": act_tunnel_remove, "tunnel/exit": act_exit,
    "test": act_self_test, "tunnel/iran-ip": act_iran_ip, "password": act_password,
}
UNLOCKED = {"tunnel/test", "test"}  # slow and read-only, must not hold the lock

# ------------------------------------------------------------------- http

sessions = {}
failures = {}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2"}
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; img-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def qr_svg(text):
    p = subprocess.run(["qrencode", "-t", "SVG", "-m", "2", "-l", "M", "-o", "-"],
                       input=text.encode(), capture_output=True, timeout=10)
    return p.stdout if p.returncode == 0 else b""


NAMES = {"reality": "Reality", "ws": "WebSocket", "hysteria": "Hysteria2",
         "wireguard": "WireGuard", "shadowsocks": "Shadowsocks"}


def person_page(p):
    with open(WEB + "/person.html", encoding="utf-8") as f:
        page = f.read()
    groups = []
    for g in all_links(p):
        rows = []
        for key, text in g["links"]:
            wg, at = key == "wireguard", f"{p['token']}/{g['from']}"
            rows.append(
                f'<li class="config"><div class="config-head"><h4><bdi>{NAMES[key]}</bdi></h4>'
                f'<div class="actions">' +
                (f'<a class="btn" href="{at}/alirewa.conf" download>گرفتن فایل</a>' if wg else
                 f'<button class="btn" type="button" data-copy="{html.escape(text)}">کپی لینک</button>') +
                f'<button class="btn btn--quiet" type="button" data-qr="{at}/{key}.svg" '
                f'aria-expanded="false">کد QR</button></div></div>'
                f'<img class="qr" alt="کد QR برای {NAMES[key]}" hidden></li>')
        groups.append(f'<h3>{html.escape(g["title"])}</h3><ul class="configs">{"".join(rows)}</ul>')
    sub = ""
    if state["domain"] and live["cert"]:
        url = html.escape(f"{public_url()}/u/{p['token']}/sub")
        sub = (f'<p class="note">برنامه‌هایی که اشتراک می‌گیرند همهٔ لینک‌ها را یک‌جا از این آدرس برمی‌دارند.</p>'
               f'<button class="btn" type="button" data-copy="{url}">کپی لینک اشتراک</button>')
    return (page.replace("{{name}}", html.escape(p["name"])).replace("{{configs}}", "".join(groups))
            .replace("{{sub}}", sub))


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "web", ""
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="text/plain", extra=()):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex")
        if not any(k == "Cache-Control" for k, _ in extra):
            self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, data, extra=()):
        self.reply(code, json.dumps(data, ensure_ascii=False), "application/json", extra)

    def client(self):
        return self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or self.client_address[0]

    def session(self):
        m = re.search(r"(?:^|;\s*)s=([\w-]+)", self.headers.get("Cookie", ""))
        sid = m and m.group(1)
        if sid and sessions.get(sid, 0) > time.time():
            return sid
        return None

    def do_GET(self):
        path, base = urlsplit(self.path).path, "/" + state["base"] + "/"
        if path == base[:-1]:
            return self.reply(302, extra=[("Location", base)])
        if path.startswith(base):
            name = path[len(base):] or "index.html"
            if name == "api/state":
                if not self.session():
                    return self.json(401, {"error": "login"})
                with lock:
                    return self.json(200, view())
            if name == "api/token":
                if not self.session():
                    return self.json(401, {"error": "login"})
                if state["role"] != "foreign":
                    return self.json(404, {})
                return self.json(200, {"token": cli("token").strip()})
            m = re.fullmatch(r"api/qr/(\w+)/(\w+)/(\w+)\.svg", name)
            if m and self.session():
                p = next((p for p in state["people"] if p["id"] == m.group(1)), None)
                return self.qr(p, m.group(2), m.group(3))
            if name == "index.html":
                return self.asset(name)
        m = re.fullmatch(r"/assets/([a-z]+\.(?:css|js|woff2))", path)
        if m:
            return self.asset(m.group(1))
        m = re.fullmatch(r"/u/([\w-]{20,40})(/.*)?", path)
        if m:
            return self.family(m.group(1), m.group(2) or "")
        self.reply(404, "404")

    do_HEAD = None

    def asset(self, name):
        if name not in ("index.html", "app.css", "app.js", "person.js", "vazirmatn.woff2"):
            return self.reply(404, "404")
        with open(os.path.join(WEB, name), "rb") as f:
            data = f.read()
        cache = "max-age=31536000, immutable" if name.endswith("woff2") else "no-cache"
        self.reply(200, data, TYPES[os.path.splitext(name)[1]], [("Cache-Control", cache)])

    def qr(self, p, where, key):
        text = p and link_text(p, where, key)
        svg = qr_svg(text) if text else b""
        self.reply(200 if svg else 404, svg, "image/svg+xml")

    def family(self, token, rest):
        p = next((p for p in state["people"] if hmac.compare_digest(p["token"], token)), None)
        if not p or not p["on"]:
            return self.reply(404, "404")
        if rest == "":
            return self.reply(200, person_page(p), "text/html")
        if rest == "/me":  # the page asks: does this device reach us through the VPN?
            own = {state["host"], live["exit_ip"], "127.0.0.1"} - {""}
            own |= {s["ip"] for s in tunnel_servers()}
            return self.json(200, {"vpn": self.client() in own})
        if rest == "/sub":
            body = "\n".join(t for g in all_links(p) for k, t in g["links"] if k != "wireguard")
            return self.reply(200, base64.b64encode(body.encode()),
                              extra=[("Profile-Title", "Alirewa"), ("Profile-Update-Interval", "12")])
        m = re.fullmatch(r"/(\w+)/alirewa\.conf", rest)
        text = m and link_text(p, m.group(1), "wireguard")
        if text:
            return self.reply(200, text, "application/octet-stream",
                              [("Content-Disposition", "attachment; filename=alirewa.conf")])
        m = re.fullmatch(r"/(\w+)/(\w+)\.svg", rest)
        if m:
            return self.qr(p, m.group(1), m.group(2))
        self.reply(404, "404")

    def do_POST(self):
        base = "/" + state["base"] + "/api/"
        path = urlsplit(self.path).path
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if path == "/sync" and state["role"] == "foreign" and not self.headers.get("X-Forwarded-For") \
                and 0 < size < 200000:
            return self.sync(size)
        # The custom header cannot be sent cross-site without a CORS preflight.
        if not path.startswith(base) or not 0 <= size <= 20000 or self.headers.get("X-Panel") != "1":
            self.close_connection = True
            return self.reply(404, "404")
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.json(400, {"error": "درخواست خوانده نشد."})
        name = path[len(base):]
        if name == "login":
            return self.login(body)
        sid = self.session()
        if not sid:
            return self.json(401, {"error": "login"})
        if name == "logout":
            sessions.pop(sid, None)
            return self.json(200, {})
        act = ACTIONS.get(name)
        if not act:
            return self.json(404, {"error": "404"})
        try:
            if name in UNLOCKED:
                act(body)
            else:
                with lock:
                    act(body)
            if name.startswith("tunnel/") and name != "tunnel/test":
                threading.Timer(5, probe).start()
                threading.Timer(8, sync_soon).start()
            with lock:
                return self.json(200, view())
        except Fail as e:
            return self.json(400, {"error": str(e)})
        except (OSError, subprocess.SubprocessError) as e:
            sys.stderr.write(f"{name}: {e}\n")
            return self.json(500, {"error": "سرور این کار را انجام نداد. لاگ: alirewa-tunnel logs"})

    def sync(self, size):
        try:
            with lock:
                data = receive_sync(json.loads(self.rfile.read(size)))
        except (ValueError, TypeError, AttributeError, Fail):
            data = None
        self.json(200 if data else 403, data or {})

    def login(self, body):
        ip, now = self.client(), time.time()
        recent = [t for t in failures.get(ip, []) if t > now - 900]
        if len(recent) >= 6:
            return self.json(429, {"error": "تلاش‌ها زیاد بود. یک ربع دیگر امتحان کن."})
        if not check_password(str(body.get("password", ""))[:200]):
            if len(failures) > 5000:
                failures.clear()
            failures[ip] = recent + [now]
            return self.json(403, {"error": "رمز درست نیست."})
        failures.pop(ip, None)
        for k in [k for k, t in sessions.items() if t < now]:
            del sessions[k]
        sid = secrets.token_urlsafe(32)
        sessions[sid] = now + 30 * 86400
        self.json(200, {}, [("Set-Cookie", f"s={sid}; Path=/{state['base']}/; Max-Age=2592000; "
                             "HttpOnly; Secure; SameSite=Strict")])


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "init":
        print(init(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else ""))
        apply_users()
        apply_caddy()
    elif cmd == "apply":
        load()
        apply_users()
        apply_caddy()
    elif cmd == "url":
        load()
        check_cert()
        print(f"{public_url()}/{state['base']}/")
    elif cmd == "password":
        load()
        new = secrets.token_urlsafe(9)
        state["password"] = hash_password(new)
        save()
        print(new)
    elif cmd == "test":
        load()
        check_cert()
        self_test()
        for t in live["test"]["protocols"]:
            print(f"{t['from']}-{t['key']}", "OK" if t["ms"] is not None else "DOWN", t["ms"] or "")
        for t in live["test"]["sites"]:
            print("site", t["name"], "direct=" + str(t["direct"]), "vpn=" + str(t["vpn"]))
    elif cmd == "serve":
        load()
        threading.Thread(target=monitor, daemon=True).start()
        ThreadingHTTPServer.daemon_threads = True
        ThreadingHTTPServer(("127.0.0.1", PANEL), Handler).serve_forever()


if __name__ == "__main__":
    try:
        main()
    except Fail as e:
        sys.exit(str(e))
