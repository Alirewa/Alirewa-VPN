#!/usr/bin/env python3
"""Alirewa VPN panel: a small family control panel. Python standard library only.

Listens on 127.0.0.1 behind Caddy, which provides HTTPS. Runs as root because it
writes the service configs and restarts them.
"""
import base64
import bisect
import datetime
import hashlib
import hmac
import html
import io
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
import unicodedata
import tarfile
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

APP = os.environ.get("ALIREWA_APP", "/opt/alirewa-tunnel")
ETC = os.environ.get("ALIREWA_ETC", "/etc/alirewa-tunnel")
WEB = os.path.dirname(os.path.abspath(__file__))
STATE = ETC + "/panel.json"
CLI = "/usr/local/bin/Alirewa"
CADDYFILE = "/etc/caddy/Caddyfile"
CADDYJSON = "/etc/caddy/alirewa.json"  # what runs on the Iran server, made from the Caddyfile
SITES = os.environ.get("ALIREWA_SITES", "/var/lib/alirewa-sites")  # files of the sites uploaded in the panel
RESTORE = "/var/lib/alirewa-restore.tar.gz"
SOCKS, PANEL, WS, API, XHTTP = 2080, 2095, 2094, 2093, 2092  # loopback only
BAD = APP + "/security.dat"  # bad addresses, from github.com/Chocolate4U/Iran-v2ray-rules
SS_METHOD = "2022-blake3-aes-128-gcm"
WG_NET = "10.66.0."
SNI = {
    "iran": ["www.digikala.com", "www.aparat.com", "www.varzesh3.com", "divar.ir", "snapp.ir"],
    "foreign": ["www.samsung.com", "www.nvidia.com", "www.oracle.com", "www.microsoft.com"],
}
PROTOCOLS = {"reality": (2053, "tcp"), "xhttp": (2096, "tcp"), "ws": (2096, "tcp"), "hysteria": (2055, "udp"),
             "wireguard": (51820, "udp"), "shadowsocks": (2054, "tcp+udp"), "obfs": (2056, "udp"), "xreality": (2052, "tcp")}
WEB_KEYS = ("ws", "xhttp")  # behind the web server, so they need a domain and work through a CDN
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")

USER_RE = re.compile(r"[A-Za-z0-9_.-]{3,32}")

# Limits of one person. 0 = none. wait: days that start with the first connection.
# log: 1 = the sites this person opens are written down for a week.
# period: the usage starts from zero again every so many days, counted from cycle.
PLAN = {"quota": 0, "expires": 0, "start": 0, "devices": 2, "wait": 0, "period": 0, "cycle": 0, "log": 0}

GB = 2 ** 30  # as phones and VPN apps count it

STARTED = time.time()
lock = threading.RLock()
state = {}
bot = None  # the module bot.py, loaded by the running panel
live = {"paths": [], "exit_ip": "", "checked": 0, "cert": None, "dns": None, "ip6": None, "linked": None, "closed": [],
        "scan": {"at": 0, "ips": []},
        "test": {"at": 0, "running": False, "protocols": [], "sites": []}}
TEST_SITES = [("youtube", "https://www.youtube.com/generate_204"), ("telegram", "https://web.telegram.org/"),
              ("instagram", "https://www.instagram.com/"), ("x", "https://x.com/")]
PEER_URL = "http://panel.alirewa.internal:2095/"  # only resolvable inside the tunnel
# Cloudflare's published IPv4 ranges: a domain that points here is behind its CDN.
CLOUDFLARE = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 108.162.192.0/18 "
    "190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 "
    "104.24.0.0/14 172.64.0.0/13 131.0.72.0/22").split()]
ARVAN = [ipaddress.ip_network(n) for n in (  # www.arvancloud.ir/fa/ips.txt
    "185.143.232.0/22 188.229.116.16/30 94.101.182.0/27 2.144.3.128/28 37.32.16.0/27 37.32.17.0/27 "
    "37.32.18.0/27 37.32.19.0/27 185.215.232.0/22 178.131.120.48/28 94.101.183.0/28 78.157.36.112/28 "
    "95.38.61.80/28 193.24.119.0/29").split()]


class Fail(Exception):
    """A message for the person using the panel, in both languages."""
    def __init__(self, fa, en=""):
        super().__init__(en or fa)
        self.text = {"fa": fa, "en": en or fa}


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
    for p in state["people"] + state["testers"]:  # fields that older versions did not have
        for k, v in PLAN.items():
            p.setdefault(k, v)
        if p["quota"] % 10 ** 7 == 0 and p["quota"] % GB:  # versions before 0.5.0 counted 1000 MB for a GB, and apps showed 10 as 9.3
            p["quota"] = round(p["quota"] / 10 ** 9 * GB)
    state["protocols"] = {**{k: True for k in PROTOCOLS}, **state["protocols"]}  # protocols that are new since then
    state.setdefault("label", {"text": "{user}", "at": 0})
    state.setdefault("route", {"mode": "both", "at": 0})
    state.setdefault("guard", {"bad": False, "ads": False, "at": 0})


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
        raise Fail("ساخت کلیدها انجام نشد.", "Could not create keys.")
    return vals[0], vals[1]


def now_ms():
    return int(time.time() * 1000)


def find_sni(names=()):
    """A site this server can reach that speaks TLS 1.3 and HTTP/2."""
    for name in names or SNI[state["role"]]:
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
                 password={**hash_password(password), "user": "admin",
                                                  # a linked Iran server takes over the login of the foreign one
                                                  "at": 0 if role == "iran" and tunnel_servers() else now_ms()}, domain="", cdn=False, clean="",
                 sites=[], people=[], testers=[], gone={}, remotes={}, label={"text": "{user}", "at": 0}, route={"mode": "both", "at": 0}, guard={"bad": False, "ads": False, "at": 0},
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
    if state["exit"] == "direct":  # with a tunnel, the family list comes from the foreign server
        add_person("me", apply=False)
    save()
    return password


# ----------------------------------------------------------------- people

def free_wg():
    used = {p["wg_n"] for p in state["people"] + state["testers"]}
    free = next((n for n in range(2, 250) if n not in used), None)
    if free is None:
        raise Fail("ظرفیت کاربر جدید تکمیل است.", "No free places left.")
    return free


def limits(b):
    """Volume in GB, days from now and devices, as typed. Empty or 0 means no limit."""
    try:
        gb, days, devices = float(b.get("gb") or 0), int(b.get("days") or 0), int(b.get("devices", 2) or 0)
    except (TypeError, ValueError):
        gb = days = devices = -1
    if not (0 <= gb <= 100000 and 0 <= days <= 3650 and 0 <= devices <= 100):
        raise Fail("حجم، روز و تعداد دستگاه را با عدد بنویسید. اگر خالی بگذارید، نامحدود می‌شود.",
                   "Data, days and devices must be numbers. Empty means unlimited.")
    later, monthly = bool(days and b.get("wait")), bool(gb and b.get("monthly"))
    return {"quota": round(gb * GB), "expires": int(time.time()) + days * 86400 if days and not later else 0,
            "wait": days if later else 0, "devices": devices,
            "period": 30 if monthly else 0, "cycle": int(time.time()) if monthly else 0}


def same_name(name):
    """Ali and ali, or two kinds of the letter ye, are one name."""
    return " ".join(unicodedata.normalize("NFKC", name).translate(str.maketrans("يك", "یک")).casefold().split())


def free_name(name, pid=""):
    """A clean name that nobody else has."""
    name = " ".join("".join(c for c in str(name) if c.isprintable() or c == "\u200c").split())[:40].strip()
    if not name:
        raise Fail("یک اسم بنویسید.", "Enter a name.")
    if any(same_name(p["name"]) == same_name(name) for p in state["people"] if p["id"] != pid):
        raise Fail("این اسم قبلاً ثبت شده است. نام دیگری بنویسید.", "This name is taken. Choose another one.")
    return name


def split_names():
    """Two panels may have used one name while they were apart. Both sides settle it the same way."""
    taken = set()
    for p in sorted(state["people"], key=lambda p: p["id"]):
        if same_name(p["name"]) in taken:
            p["name"], p["at"] = f"{p['name'][:35]} {p['id'][:4]}", p["at"] + 1
        taken.add(same_name(p["name"]))


def config_name(p, server, protocol):
    """Name of one config in the apps, from the template in the settings. Whatever the template
    leaves out goes to the end, because apps need a different name for every config."""
    parts = {"{user}": p["name"], "{server}": server, "{protocol}": protocol}
    text = state["label"]["text"]
    text += "".join(" " + k for k in ("{server}", "{protocol}") if k not in text)
    return " ".join(re.sub(r"\{(user|server|protocol)\}", lambda m: parts[m[0]], text).split())


def plain_name(text):
    """Some apps show the name of a Shadowsocks link as it is written, with every %20 in it. So it only has signs that need none."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", unicodedata.normalize("NFKD", text)).strip("-")


def add_person(name, apply=True, **more):
    name = free_name(name)
    state["people"].append({**new_person(name, free_wg()), **more})
    if apply:
        commit()


def used(p):
    """Traffic on all servers together, since the last reset."""
    return max(0, p["up"] + p["down"] + sum(p["other"].values()) - p["start"])


def allowed(p):
    return p["on"] and not (p["quota"] and used(p) >= p["quota"]) and not (p["expires"] and time.time() >= p["expires"])


def new_person(name, wg_n):
    priv, pub = xray_keys("wg")
    h = secrets.token_hex(16)
    return {
        "id": secrets.token_hex(4), "name": name, "token": secrets.token_urlsafe(18),
        "uuid": f"{h[:8]}-{h[8:12]}-4{h[13:16]}-a{h[17:20]}-{h[20:]}",
        "ss": base64.b64encode(os.urandom(16)).decode(),
        "wg_priv": priv, "wg_pub": pub, "wg_n": wg_n, "on": True, "at": now_ms(),
        **PLAN, "other": {},
        "up": 0, "down": 0, "seen": 0}


def everyone():
    """People who may connect now, plus the built-in account that the self-test connects with."""
    return ([] if resting() else [p for p in state["people"] if allowed(p)]) + state["testers"]


# How users connect: through Iran, straight to the foreign servers, or both offered side by side.
# One setting for all servers. Links never change with it, only what a subscription lists.
ROUTES = ("both", "iran", "direct")


def resting():
    """True on an Iran server that carries nobody, because everyone connects directly."""
    return state["role"] == "iran" and state["route"]["mode"] == "direct" and bool(tunnel_servers())


def offered(found):
    """The servers that belong to the chosen route. Never an empty list."""
    mode = state["route"]["mode"]
    return [x for x in found if mode == "both" or (x[0] == "iran") == (mode == "iran")] or found


def person(pid):
    for p in state["people"]:
        if p["id"] == pid:
            return p
    raise Fail("این کاربر پیدا نشد.", "Person not found.")


def enabled(proto):
    if not state["protocols"].get(proto):
        return False
    if proto in WEB_KEYS:
        return bool(state["domain"])
    if proto in ("reality", "xreality"):
        return bool(state["keys"]["sni"])
    return True


def obfs_key(ss):
    """What hides Hysteria2 from filters. Made from a key that every link carries, so old installs have it too."""
    return hashlib.sha256(("obfs:" + ss).encode()).hexdigest()[:24]


def x_path(sid):
    return "/" + hashlib.sha256(("xhttp:" + sid).encode()).hexdigest()[:12]


def entry():
    """Everything a client needs to know about this server. Public parts only, except the
    Shadowsocks server key, which every Shadowsocks link carries anyway."""
    k = state["keys"]
    return {"host": state["host"], "domain": state["domain"], "port": state["port"], "sni": k["sni"],
            "pbk": k["reality_pub"], "sid": k["sid"], "cert": k["cert_sha"], "ws_path": k["ws_path"],
            "ss": k["ss"], "wg_pub": k["wg_pub"], "on": [x for x in PROTOCOLS if enabled(x)],
            "cdn": state["cdn"], "clean": state["clean"], "panel": f"{public_url()}/{state['base']}/",
            "country": country(), "ip6": my_ipv6(), "wg_n": {p["id"]: p["wg_n"] for p in state["people"] + state["testers"]}}


def web_path(e, key):
    return e["ws_path"] + ("-x" if key == "xhttp" else "")


def clean_ips(e):
    """Where the configs behind the web server connect: the clean Cloudflare addresses, or just the domain."""
    return e["clean"].split(",") if e["clean"] else [e["domain"]]


def links(p, e=None, label="", every=False):
    """(protocol, text) pairs; every: one config behind the web server for each clean address, not only the fastest. Every text is a link an app can import, or a WireGuard file."""
    e = e or entry()
    host = e["host"] if e["cdn"] or not e["domain"] else e["domain"]  # a CDN carries WebSocket only
    addr = f"[{host}]" if ":" in host else host
    wg_n = e["wg_n"].get(p["id"])
    out = []

    def tag(name):
        return quote(config_name(p, label, name), safe="")
    if "reality" in e["on"]:
        out.append(("reality", f"vless://{p['uuid']}@{addr}:{PROTOCOLS['reality'][0]}?encryption=none"
                    f"&flow=xtls-rprx-vision&type=tcp&security=reality&sni={e['sni']}&fp=chrome"
                    f"&pbk={e['pbk']}&sid={e['sid']}#{tag('Reality')}"))
    for key, name, kind in (("xhttp", "XHTTP", "xhttp&mode=auto"), ("ws", "WebSocket", "ws")):
        d = e["domain"]
        if key not in e["on"]:
            continue
        for i, at in enumerate(clean_ips(e) if every else clean_ips(e)[:1]):
            at = f"[{at}]" if ":" in at else at
            out.append((key, f"vless://{p['uuid']}@{at}:{e['port']}?encryption=none&type={kind}&security=tls"
                        f"&sni={d}&fp=chrome&host={d}&path={quote(web_path(e, key), safe='')}#{tag(name + (f' {i + 1}' if i else ''))}"))
    if "hysteria" in e["on"]:
        out.append(("hysteria", f"hysteria2://{p['uuid']}@{addr}:{PROTOCOLS['hysteria'][0]}/"
                    f"?sni=alirewa.local&insecure=1&pinSHA256={e['cert']}#{tag('Hysteria2')}"))
    if "obfs" in e["on"]:
        out.append(("obfs", f"hysteria2://{p['uuid']}@{addr}:{PROTOCOLS['obfs'][0]}/?sni=alirewa.local&insecure=1"
                    f"&pinSHA256={e['cert']}&obfs=salamander&obfs-password={obfs_key(e['ss'])}#{tag(NAMES['obfs'])}"))
    if "xreality" in e["on"]:
        out.append(("xreality", f"vless://{p['uuid']}@{addr}:{PROTOCOLS['xreality'][0]}?encryption=none&type=xhttp&mode=auto"
                    f"&path={quote(x_path(e['sid']), safe='')}&security=reality&sni={e['sni']}&fp=chrome"
                    f"&pbk={e['pbk']}&sid={e['sid']}#{tag(NAMES['xreality'])}"))
    if "shadowsocks" in e["on"]:
        user = quote(SS_METHOD, safe="") + ":" + quote(f"{e['ss']}:{p['ss']}", safe="")
        out.append(("shadowsocks", f"ss://{user}@{addr}:{PROTOCOLS['shadowsocks'][0]}#{plain_name(config_name(p, label, 'Shadowsocks'))}"))
    if "wireguard" in e["on"] and wg_n:
        out.append(("wireguard", "\n".join([
            "[Interface]", f"PrivateKey = {p['wg_priv']}", f"Address = {WG_NET}{wg_n}/32",
            "DNS = 1.1.1.1", "MTU = 1280", "", "[Peer]", f"PublicKey = {e['wg_pub']}",
            "AllowedIPs = 0.0.0.0/0, ::/0", f"Endpoint = {addr}:{PROTOCOLS['wireguard'][0]}",
            "PersistentKeepalive = 25", ""])))
    return out


def foreign_file():
    with open(ETC + "/server.json") as f:
        return json.load(f)


def my_id():
    return "iran" if state["role"] == "iran" else foreign_file()["name"]


def entries():
    """(server id, entry) of this server and every linked one, Iran first."""
    return sorted({**state["remotes"], my_id(): entry()}.items(), key=lambda x: (x[0] != "iran", x[0]))


def all_links(p, chosen=False, every=False):
    """[(server id, [(protocol, text)])], of every server or only of the chosen route."""
    found = entries()
    return [(key, links(p, e, "" if len(found) == 1 else place(key, found), every)) for key, e in (offered(found) if chosen else found)]


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "countries.json"), encoding="utf-8") as _f:
    COUNTRIES = json.load(_f)  # code -> [Persian, English]; panel/flags has a flag for each


def country():
    """Country code of this server, or "" while it is not known."""
    return "IR" if state["role"] == "iran" else state.get("country", {}).get("code", "")


def find_country():
    """Ask the internet where this server's own address is. Checked again weekly and after a move."""
    was = state.get("country", {})
    if state["role"] == "iran" or (was.get("host") == state["host"] and time.time() - was["at"] < 7 * 86400):
        return
    for url, rx in (("https://www.cloudflare.com/cdn-cgi/trace", r"^loc=([A-Z]{2})$"), ("https://ipinfo.io/country", r"^([A-Z]{2})$")):
        found = re.search(rx, run(["curl", "-4fsS", "-m", "10", "--noproxy", "*", url])[1], re.M)
        if found and found[1] in COUNTRIES:
            with lock:
                state["country"] = {"code": found[1], "host": state["host"], "at": int(time.time())}
                save()
            return


def place(key, found, lang=1):
    """Short name of a server inside links: its country. Names must differ when two are alike."""
    codes = {k: e.get("country", "") for k, e in found}
    name = "Iran" if key == "iran" and lang else COUNTRIES.get(codes[key], ("خارج", "Direct"))[lang]
    return name + (" " + key if key != "iran" and sum(codes[key] == c for k, c in codes.items() if k != "iran") > 1 else "")


def link_text(p, where, proto):
    if where == proto == "sub":
        return sub_url(p)
    return dict(dict(all_links(p)).get(where, ())).get(proto)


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
            streamSettings={"network": "ws", "wsSettings": {"path": k["ws_path"]},
                            # Caddy, the only one who can reach this port, sends the real address
                            "sockopt": {"trustedXForwardedFor": ["X-Forwarded-For"]}})
    if people and enabled("xhttp"):
        add("xhttp", listen="127.0.0.1", port=XHTTP, protocol="vless",
            settings={"decryption": "none", "users": [
                {"id": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "xhttp", "xhttpSettings": {"path": web_path(k, "xhttp")},
                            "sockopt": {"trustedXForwardedFor": ["X-Forwarded-For"]}})
    if people and enabled("hysteria"):
        add("hysteria", port=PROTOCOLS["hysteria"][0], protocol="hysteria",
            settings={"version": 2, "users": [{"auth": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "hysteria", "security": "tls", "hysteriaSettings": {"version": 2},
                            "tlsSettings": {"alpn": ["h3"], "certificates": [
                                {"certificateFile": ETC + "/users-cert.pem",
                                 "keyFile": ETC + "/users-key.pem"}]}})
    if people and enabled("obfs"):
        add("obfs", port=PROTOCOLS["obfs"][0], protocol="hysteria",
            settings={"version": 2, "users": [{"auth": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "hysteria", "security": "tls", "hysteriaSettings": {"version": 2},
                            "tlsSettings": {"alpn": ["h3"], "certificates": [
                                {"certificateFile": ETC + "/users-cert.pem",
                                 "keyFile": ETC + "/users-key.pem"}]},
                            "finalmask": {"udp": [{"type": "salamander", "settings": {"password": obfs_key(k["ss"])}}]}})
    if people and enabled("xreality"):
        add("xreality", port=PROTOCOLS["xreality"][0], protocol="vless",
            settings={"decryption": "none", "users": [{"id": p["uuid"], "email": p["id"]} for p in people]},
            streamSettings={"network": "xhttp", "xhttpSettings": {"path": x_path(k["sid"])}, "security": "reality", "realitySettings": {
                "target": k["sni"] + ":443", "serverNames": [k["sni"]],
                "privateKey": k["reality_priv"], "shortIds": [k["sid"]]}})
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
        # the visits are only written while somebody has that switched on
        "log": {"loglevel": "info", "access": VISITS + "/access.log", "error": VISITS + "/error.log"} if any(
            p["log"] for p in state["people"]) else {"loglevel": "warning", "access": "none"},
        "stats": {}, "api": {"tag": "api", "listen": f"127.0.0.1:{API}", "services": [
            "StatsService", "HandlerService", "RoutingService"]},
        "policy": {"levels": {"0": {"handshake": 8, "connIdle": 600,
                                    "statsUserUplink": True, "statsUserDownlink": True,
                                    "statsUserOnline": True}}},
        "inbounds": inb,
        "outbounds": [out, {"tag": "block", "protocol": "freedom", "settings": {
            "firewall": [{"action": "block", "delay": 0, "logLevel": "none"}]}}],
        "routing": routing(),
    }


def routing():
    """Who is cut off comes first: this also stops connections that were opened before."""
    off = [p["id"] for p in state["people"] if resting() or not allowed(p)] + sorted(state["gone"])[-500:]
    return {"domainStrategy": "AsIs", "rules": [
        *([{"user": off, "outboundTag": "block"}] if off else []),
        *({"user": [pid], "sourceIP": nets, "outboundTag": "block"} for pid, nets in sorted(extra_devices().items())),
        {"ip": ["geoip:private"], "outboundTag": "block"},
        {"domain": ["domain:alirewa.internal"], "outboundTag": "block"},
        {"port": "25", "outboundTag": "block"},
        *([{"domain": blocked(), "outboundTag": "block"}] if blocked() else [])]}


def blocked():
    """What nobody gets to open: lists of ads, and of malware, phishing and hidden miners."""
    return (["geosite:category-ads-all"] if state["guard"]["ads"] else []) + (
        [f"ext:security.dat:{x}" for x in ("malware", "phishing", "cryptominers")] if state["guard"]["bad"] and os.path.exists(BAD) else [])


def caddy_config():
    port, up = state["port"], f"127.0.0.1:{PANEL}"
    source = "{header.CF-Connecting-IP}" if state["cdn"] else "{remote_host}"
    body = ["\t@ws path " + state["keys"]["ws_path"], f"\treverse_proxy @ws 127.0.0.1:{WS} {{",
            f"\t\theader_up X-Forwarded-For {source}", "\t}",
            "\t@xhttp path {0} {0}/*".format(web_path(state["keys"], "xhttp")), f"\treverse_proxy @xhttp h2c://127.0.0.1:{XHTTP} {{",
            "\t\tflush_interval -1", f"\t\theader_up X-Forwarded-For {source}", "\t}", f"\treverse_proxy {up}"]
    host = state["host"]
    addr = f"[{host}]" if ":" in host else host
    out = ["# Written by the Alirewa panel. Manual changes are lost.",
           "{", "\tskip_install_trust", f"\tdefault_sni {host}", "}", "",
           f"https://{addr}:{port} {{", "\ttls internal", *body, "}"]
    acme = ["\ttls {", "\t\tissuer acme {", "\t\t\tdisable_tlsalpn_challenge", "\t\t}", "\t}"]
    if state["domain"]:
        out += ["", f"https://{state['domain']}:{port} {{", *acme, *body, "}"]
    for s in state["sites"]:
        serve = ([f"\troot * {SITES}/{s['domain']}", "\tfile_server"] if s["kind"] in ("files", "showcase")
                 else [f"\treverse_proxy 127.0.0.1:{s['port']}"])
        if s["kind"] == "showcase":
            serve += ["\thandle_errors {", "\t\trewrite * /404.html", "\t\tfile_server", "\t}"]
        out += ["", f"{s['domain']} {{", "\tencode gzip", *serve, "}"]
    return "\n".join(out) + "\n"


def api(*args, stdin=None):
    """One command to the running Xray. Its exit code is 0 even when a user was refused, so read the text."""
    code, out, _ = run([APP + "/xray", "api", args[0], f"--server=127.0.0.1:{API}", *args[1:]], stdin=stdin, timeout=15)
    return None if code else out


def split_users(conf):
    """({inbound: {person: entry}}, everything else), to see what really changed."""
    conf, users = json.loads(json.dumps(conf)), {}
    for x in conf["inbounds"]:
        users[x["tag"]] = {u["email"]: u for u in x["settings"].pop("peers" if x["tag"] == "wireguard" else "users")}
    conf.pop("routing")
    return users, conf


def change_live(new):
    """Add and remove people without a restart, so nobody else loses the connection. False: restart needed."""
    try:
        with open(ETC + "/users.json") as f:
            old = json.load(f)
        (was, rest), (now, rest2) = split_users(old), split_users(new)
    except (OSError, ValueError, KeyError):
        return False
    if rest != rest2 or run(["systemctl", "is-active", "-q", "alirewa-users"])[0]:
        return False
    for x in new["inbounds"]:
        tag = x["tag"]
        out = [u for u in was[tag] if was[tag][u] != now[tag].get(u)]
        add = [v for u, v in now[tag].items() if was[tag].get(u) != v]
        if tag == "wireguard":  # Xray can only replace this one as a whole. Devices reconnect by themselves.
            if (out or add) and (api("rmi", tag) is None or api("adi", "stdin:", stdin=json.dumps({"inbounds": [x]})) is None):
                return False
            continue
        if out and f"Removed {len(out)} user" not in (api("rmu", "-tag=" + tag, *out) or ""):
            return False
        if add and f"Added {len(add)} user" not in (api("adu", "stdin:", stdin=json.dumps(
                {"inbounds": [{**x, "settings": {**x["settings"], "users": add}}]})) or ""):
            return False
    return api("adrules", "stdin:", stdin=json.dumps({"routing": new["routing"]})) is not None


def apply_users():
    new, conf = ETC + "/users.new.json", users_config()
    # tested without the log files: the test runs as root and would create them for itself
    write_file(new, json.dumps({**conf, "log": {"loglevel": "warning"}}, indent=1), 0o640)
    code, out, err = run([APP + "/xray", "run", "-test", "-c", new])
    if code:
        os.unlink(new)
        sys.stderr.write((out + err)[-1500:] + "\n")
        raise Fail("این تغییر اعمال نشد و تنظیم قبلی حفظ شد.", "The change was refused. The previous settings stay active.")
    write_file(new, json.dumps(conf, indent=1), 0o640)
    shutil.chown(new, "root", "alirewa-tunnel")
    done = change_live(conf)
    os.replace(new, ETC + "/users.json")
    if not done and run(["systemctl", "restart", "alirewa-users"])[0]:
        raise Fail("سرویس اتصال کاربران روشن نشد.", "The connection service did not start.")
    live["routing"] = conf["routing"]
    state["active"] = [p["id"] for p in everyone()]


iran_nets = []  # [first address, last address], sorted
LOCAL = ("10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10")


def read_iran(path):
    """The networks of Iran out of geoip.dat, a protobuf list of {country code, [{address, prefix}]}."""
    def fields(b):
        i = 0
        while i < len(b):
            head, i = number(b, i)
            size, i = number(b, i)
            if head & 7 == 2:
                yield head >> 3, b[i:i + size]
                i += size
            else:
                yield head >> 3, size

    def number(b, i):
        n = shift = 0
        while True:
            n |= (b[i] & 127) << shift
            shift, i = shift + 7, i + 1
            if b[i - 1] < 128:
                return n, i
    with open(path, "rb") as f:
        for _, country_ in fields(memoryview(f.read())):
            parts = list(fields(country_))
            if bytes(next(v for k, v in parts if k == 1)).upper() == b"IR":
                found = [dict(fields(v)) for k, v in parts if k == 2]
                return [f"{ipaddress.ip_address(bytes(x[1]))}/{x.get(2, 0)}" for x in found]
    return []


def iran_ranges():
    """[] when it is not known, and then nobody counts as a visitor from abroad."""
    try:
        return read_iran(APP + "/geoip.dat")
    except (OSError, ValueError, IndexError, StopIteration, KeyError):
        return []


def abroad(ip):
    if not iran_nets:
        nets = [ipaddress.ip_network(x, strict=False) for x in [*iran_ranges(), *LOCAL]]
        iran_nets.extend(sorted((n.version, int(n[0]), int(n[-1])) for n in nets) if len(nets) > len(LOCAL) else [(0, 0, 0)])
    try:
        ip = ipaddress.ip_address(ip)
    except ValueError:
        return False
    i = bisect.bisect_right(iran_nets, (ip.version, int(ip), float("inf"))) - 1
    return len(iran_nets) > 1 and not (i >= 0 and iran_nets[i][0] == ip.version and int(ip) <= iran_nets[i][2])


def for_abroad(conf):
    """Connections between Iran and abroad freeze after about 14 KB, and with HTTP/2 before the first answer.
    So whoever comes from abroad gets HTTP/1.1, and a big page sends them to the server over there."""
    nets = iran_ranges()
    for server in conf["apps"]["http"]["servers"].values() if nets else ():
        if server.get("listen") == [":80"]:
            continue
        was = server.get("tls_connection_policies") or [{}]
        if any("match" in x for x in was) and all("match" in x for x in was):
            was = [*was, {}]
        server["tls_connection_policies"] = [
            *({**x, "match": {**x.get("match", {}), "remote_ip": {"ranges": [*nets, *LOCAL]}}} for x in was), *({**x, "alpn": ["http/1.1"]} for x in was)]
    return conf


def apply_caddy():
    new = CADDYFILE + ".new"
    write_file(new, caddy_config(), 0o644)
    code, out, err = run(["caddy", "validate", "--adapter", "caddyfile", "--config", new])
    if code:
        os.unlink(new)
        sys.stderr.write(err[-1500:] + "\n")
        raise Fail("تنظیم دامنه اعمال نشد.", "The domain settings were refused.")
    if state.get("role") == "iran":
        text, old = json.dumps(for_abroad(json.loads(run(["caddy", "adapt", "--adapter", "caddyfile", "--config", new])[1]))), CADDYJSON + ".new"
        write_file(old, text, 0o644)
        if run(["caddy", "validate", "--config", old])[0]:
            os.unlink(old)
            os.unlink(new)
            raise Fail("تنظیم دامنه اعمال نشد.", "The domain settings were refused.")
        os.replace(old, CADDYJSON)
    os.replace(new, CADDYFILE)
    try:
        bad = run(["systemctl", "reload-or-restart", "caddy"], timeout=20)[0]
    except subprocess.TimeoutExpired:  # Caddy 2.6 waits without end for a WebSocket whose device vanished
        bad = True
    if bad and run(["systemctl", "restart", "caddy"])[0]:
        raise Fail("وب‌سرور روشن نشد.", "The web server did not start.")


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
            if p["wait"]:  # first connection: the days start now
                p.update(expires=now + p["wait"] * 86400, wait=0, at=now_ms())
            changed = True
        return changed


# ---------------------------------------------------------------- devices
#
# Xray reports the addresses each person connects from. One address counts as one device:
# a phone that moves between antennas keeps its /24 network, so that is what gets compared.
# A device counts while it opened something in the last FRESH seconds. The first ones keep
# their place, later ones are blocked until a place is free. Nothing is written to disk.
# Xray lists an address only while a connection is open, so what was seen is remembered here.
# A blocked device can hardly be seen any more: it stays on the list for HOLD seconds.

FRESH = 90
HOLD = 600
held = {}  # (person, network) -> when a blocked device was really seen last
online = {}  # person -> {network: [first seen, last seen, address]}


def network(ip):
    a = ipaddress.ip_address(ip.strip("[]"))
    a = getattr(a, "ipv4_mapped", None) or a
    if str(a).startswith(WG_NET):
        return f"{a}/32"  # inside WireGuard every person has one fixed address
    return str(ipaddress.ip_network(f"{a}/{24 if a.version == 4 else 64}", strict=False))


def collect_online():
    out = api("statsonlineiplist", "-all")
    if out is None:
        return
    now, ids = int(time.time()), {p["id"] for p in state["people"]}
    fresh = {}
    for u in json.loads(out or "{}").get("users") or []:
        if u.get("email") not in ids:
            continue
        mine = fresh.setdefault(u["email"], {})
        for x in u.get("ips") or []:
            last = int(x.get("last_seen") or x.get("lastSeen") or 0)
            try:
                net = network(x["ip"])
            except ValueError:
                continue
            if last > now - FRESH:
                first = online.get(u["email"], {}).get(net, [last])[0]
                mine[net] = [first, max(last, mine.get(net, [0, 0])[1]), x["ip"].strip("[]")]
    with lock:
        blocked = {(r["user"][0], net) for r in (live.get("routing") or {}).get("rules", []) if "sourceIP" in r
                   for net in r["sourceIP"]}
        for pid, nets in online.items():
            for net, (first, last, ip) in nets.items():
                if pid not in ids or net in fresh.get(pid, {}):
                    held.pop((pid, net), None)
                elif (pid, net) in blocked and now - held.setdefault((pid, net), last) < HOLD:
                    fresh.setdefault(pid, {})[net] = [first, now, ip]
                else:
                    last = held.pop((pid, net), last)
                    if last > now - FRESH:
                        fresh.setdefault(pid, {})[net] = [first, last, ip]
        online.clear()
        online.update({k: v for k, v in fresh.items() if v})


def all_devices(skip=None):
    """{person: {network: [first, last, address, server]}} over every server that answers."""
    now, out = time.time(), {}
    lists = [(my_id(), online)] + [(k, x["devices"]) for k, x in peers.items() if k != skip and now - x["at"] < 75]
    for key, people in lists:
        for pid, nets in people.items():
            mine = out.setdefault(pid, {})
            for net, (first, last, ip, *where) in nets.items():
                if last > now - FRESH - 30:
                    old = mine.get(net)
                    mine[net] = [min(first, old[0]), max(last, old[1]), ip, old[3]] if old else [first, last, ip, *(where or [key])]
    return out


def device_list(p, found):
    """In order of arrival: (network, data, has a place)."""
    nets = sorted(found.get(p["id"], {}).items(), key=lambda x: (x[1][0], x[0]))
    return [(net, d, not p["devices"] or i < p["devices"]) for i, (net, d) in enumerate(nets)]


def extra_devices():
    found = all_devices()
    out = {p["id"]: [net for net, _, ok in device_list(p, found) if not ok] for p in state["people"] if allowed(p)}
    return {k: sorted(v) for k, v in out.items() if v}


def watch_devices():
    collect_online()
    with lock:
        want = routing()
        old = live.get("routing")
        if want == old:
            return
        if api("adrules", "stdin:", stdin=json.dumps({"routing": want})) is None:
            return
        live["routing"] = want
        known = {json.dumps(x) for x in (old or {"rules": []})["rules"]}
        found = all_devices()
    for rule in want["rules"]:  # close what the newly blocked device already has open
        if "sourceIP" in rule and json.dumps(rule) not in known:
            for net in rule["sourceIP"]:
                ip = found.get(rule["user"][0], {}).get(net, [0, 0, ""])[2]
                if ip and not ip.startswith(WG_NET):
                    run(["ss", "-K", "dst", ip, "( sport = :2053 or sport = :2054 or sport = :2096 )"])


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
    for six, ip in (("", s["iran_ip"]), ("6", s.get("iran_ip6"))):
        for line in run(["ss", "-Htn", "state", "established", "dst", f"[{ip}]" if six else ip])[1].splitlines() if ip else []:
            cols = line.split()
            here, there = cols[-2].rsplit(":", 1)[1], cols[-1].rsplit(":", 1)[1]
            for name, port, side in (("reality", s["p_reality"], here), ("xhttp", s["p_xhttp"], here),
                                     ("reverse", s["p_reverse"], there)):
                if side == str(port):
                    found.add(name + six)
    live["linked"], live["checked"] = sorted(found), int(time.time())
    shut = []  # does the provider firewall of the Iran server let people in?
    for port in (2096, 2053, 2054):
        try:
            socket.create_connection((s["iran_ip"], port), timeout=4).close()
        except OSError:
            shut.append(port)
    live["closed"] = shut


def enforce():
    """Cut off or let back in whoever crossed a limit since the last look."""
    with lock:
        for p in state["people"]:
            if p["period"] and time.time() >= p["cycle"] + p["period"] * 86400:
                p["start"] += used(p)
                while time.time() >= p["cycle"] + p["period"] * 86400:
                    p["cycle"] += p["period"] * 86400
                p["at"] = now_ms()
                save()
        if [p["id"] for p in everyone()] != state.get("active"):
            commit()


# ------------------------------------------------- the two panels as one
#
# The Iran panel keeps one request open to every foreign panel, inside the tunnel. Through it
# both sides exchange the family list, the password and their status, and the foreign panel
# hands over actions meant for the Iran server. Newest change wins. If the tunnel is down,
# each panel keeps working alone and they catch up later.

peers = {}    # server id -> {"view", "at", "watch"}
jobs = []     # foreign side: actions waiting for the Iran panel
answers = {}  # job id -> (code, data)
outbox = {}   # Iran side: results to report, per foreign server
NUMBERS = ("at", *PLAN)  # shared whole numbers, next to FIELDS
bell = threading.Condition()
relays = {}
watched = 0   # last time somebody had this panel open
FIELDS = {"id": r"[\w-]{4,20}", "name": r".{1,40}", "token": r"[\w-]{20,40}", "uuid": r"[0-9a-f-]{36}",
          "ss": r"[\w+/=]{24}", "wg_priv": r"[\w+/=-]{43,44}", "wg_pub": r"[\w+/=-]{43,44}"}


def ring():
    with bell:
        bell.notify_all()


def message(to=None):
    with lock:
        # a foreign server hears about the other foreign servers only from here
        others = {k: {i: u["up"] + u["down"] for i, u in x["view"]["usage"].items()} for k, x in peers.items() if k != to}
        people = state["people"] + (state["testers"][:1] if state["role"] == "iran" else [])
        return {"people": [{k: p[k] for k in (*FIELDS, *NUMBERS, "on")} for p in people],
                "gone": state["gone"], "password": state["password"], "label": state["label"], "route": state["route"], "guard": state["guard"], "entry": entry(), "view": view(),
                "others": others, "devices": all_devices(skip=to), "watch": time.time() - watched < 40}


def merge(msg, sender):
    """Take over whatever changed more recently on the other server."""
    for p in msg["people"][:250]:
        for k, v in PLAN.items():
            p.setdefault(k, v)
        if not all(re.fullmatch(rx, str(p[k])) for k, rx in FIELDS.items()) \
                or any(type(p[k]) is not int or not 0 <= p[k] < 2 ** 53 for k in NUMBERS):
            raise ValueError("bad person")
    with lock:
        mine, changed = {p["id"]: p for p in state["people"] + state["testers"]}, False
        for pid, at in list(msg["gone"].items())[:1000]:
            if re.fullmatch(FIELDS["id"], pid) and int(at) > state["gone"].get(pid, 0):
                state["gone"][pid], changed = int(at), True
        for p in msg["people"][:250]:
            new, was = {**{k: p[k] for k in FIELDS}, **{k: p[k] for k in NUMBERS}, "on": bool(p["on"])}, mine.get(p["id"])
            if state["gone"].get(p["id"], 0) >= p["at"] or (was and was["at"] >= p["at"]):
                continue
            if was:
                was.update(new)
            else:
                group = "testers" if p["id"].startswith("tester") else "people"
                state[group].append({**new, "wg_n": free_wg(), "up": 0, "down": 0, "seen": 0, "other": {}})
            changed = True
        state["people"] = [p for p in state["people"] if state["gone"].get(p["id"], 0) < p["at"]]
        split_names()
        label = msg.get("label") or {"text": "", "at": 0}
        if int(label["at"]) > state["label"]["at"] and "{user}" in str(label["text"]) and len(label["text"]) <= 60 and label["text"].isprintable():
            state["label"] = {"text": label["text"], "support": contact(label.get("support")), "at": int(label["at"])}
            save()
        guard = msg.get("guard") or {"at": 0}
        if int(guard["at"]) > state["guard"]["at"]:
            state["guard"], changed = {"bad": bool(guard["bad"]), "ads": bool(guard["ads"]), "at": int(guard["at"])}, True
        route = msg.get("route") or {"mode": "", "at": 0}
        if route["mode"] in ROUTES and int(route["at"]) > state["route"]["at"]:
            state["route"], changed = {"mode": route["mode"], "at": int(route["at"])}, True
        pw = msg["password"]
        if int(pw["at"]) > state["password"].get("at", 0) and re.fullmatch("[0-9a-f]{32}", pw["salt"]) \
                and re.fullmatch("[0-9a-f]{128}", pw["hash"]) and USER_RE.fullmatch(pw["user"]):
            state["password"], changed = {k: pw[k] for k in ("salt", "hash", "user", "at")}, True
            sessions.clear()
            failures.clear()  # a new login was set on the other server
        for p in state["people"]:  # their traffic counts towards the same limit
            u = msg["view"]["usage"].get(p["id"])
            if u:
                p["other"][sender] = int(u["up"]) + int(u["down"])
            for name, usage in list(msg.get("others", {}).items())[:50]:
                if p["id"] in usage and name != my_id():
                    p["other"][str(name)[:20]] = int(usage[p["id"]])
        if changed:
            commit()
        was = state["remotes"].get(sender, {})
        if was != msg["entry"]:
            state["remotes"][sender] = msg["entry"]
            save()
            if state["role"] == "iran" and (was.get("domain") or "") != (msg["entry"].get("domain") or ""):  # the tunnel has a rule for this name
                threading.Thread(target=run, args=([CLI, "apply"],), daemon=True).start()
        peers[sender] = {"view": msg["view"], "at": time.time(), "watch": bool(msg["watch"]),
                         "devices": clean_devices(msg.get("devices", {}))}


def clean_devices(data):
    """Another server's report, checked: these values end up in routing rules."""
    return {str(pid): {str(ipaddress.ip_network(net)): [int(x[0]), int(x[1]), str(ipaddress.ip_address(x[2])), str(x[3])[:20]]
                       for net, x in list(nets.items())[:20]} for pid, nets in list(data.items())[:250]}


def ask(server, what, body, limit):
    """Iran side: one request to a foreign panel, over whichever tunnel path answers."""
    speed = {p["tag"]: p["ms"] or 99999 for p in live["paths"]}
    paths = [x for x in tunnel_paths() if x[0].split("-", 2)[1] == server["name"]]
    text = json.dumps({**body, "secret": server.get("sync", "")})
    for tag, port, _ in sorted(paths, key=lambda x: speed.get(x[0], 99999)):
        code, out, _ = run(["curl", "-fsS", "-m", str(limit), "-x", f"socks5h://127.0.0.1:{port}",
                            "--data-binary", "@-", PEER_URL + what], stdin=text, timeout=limit + 5)
        if code == 0:
            return json.loads(out)
    return None


def talk(server, wait):
    name = server["name"]
    results = outbox.pop(name, [])
    reply = None
    try:
        reply = ask(server, "sync", {**message(name), "wait": wait, "results": results}, wait + 12 if wait else 8)
    finally:
        if reply is None and results:
            outbox[name] = results + outbox.get(name, [])
    if reply is None:
        return False
    merge(reply, name)
    if reply["entry"]["host"] != server["ip"]:
        follow_servers()  # it moved: do not wait for the next round
    for job in reply["jobs"]:
        code, data = (dispatch(job["name"], job["body"]) if job["name"] in REMOTE else (404, {}))
        outbox.setdefault(name, []).append({"id": job["id"], "code": code, "data": data})
    return True


def relay(name):
    good = False
    while True:
        server = next((s for s in tunnel_servers() if s["name"] == name), None)
        if not server:
            peers.pop(name, None)
            del relays[name]
            return
        began = time.time()
        try:
            busy = time.time() - watched < 40
            good = talk(server, 0 if not good or outbox.get(name) else 2 if busy else 20)
        except Exception as e:  # a bad answer must not end the link
            sys.stderr.write(f"relay {name}: {e!r}\n")
            good = False
        if not good or time.time() - began < 1:
            time.sleep(1 if good or outbox.get(name) else 10)


def keep_relays():
    if state["role"] == "iran":
        for s in tunnel_servers():
            if s["name"] not in relays:
                relays[s["name"]] = threading.Thread(target=relay, args=(s["name"],), daemon=True)
                relays[s["name"]].start()


def share():
    """A shared value changed here: tell the other side now instead of at the next round."""
    ring()

    def job():
        for s in tunnel_servers():
            try:
                talk(s, 0)
            except Exception as e:
                sys.stderr.write(f"share: {e!r}\n")
    if state["role"] == "iran":
        threading.Thread(target=job, daemon=True).start()


def answer_sync(msg):
    """Foreign side of talk()."""
    merge(msg, "iran")
    for x in msg["results"]:
        answers[str(x["id"])] = (int(x["code"]), x["data"])
    if msg["results"]:
        ring()
    learn_iran(str(msg["entry"]["host"]), str(msg["entry"].get("ip6") or ""))
    wait = min(float(msg["wait"]), 2 if time.time() - watched < 40 else 20)
    with bell:
        if not jobs and wait > 0:
            bell.wait(wait)
        todo, jobs[:] = jobs[:], []
    return {**message("iran"), "jobs": todo}


def learn_iran(host, ip6=""):
    """The reverse paths need the addresses of Iran. Take them from the Iran server itself."""
    ipaddress.ip_address(host)
    if ip6:
        ipaddress.IPv6Address(ip6)
    f = foreign_file()
    if (f.get("iran_ip"), f.get("iran_ip6", "")) != (host, ip6) and live.get("learned") != (host, ip6):
        live["learned"] = (host, ip6)
        threading.Timer(5, lambda: run([CLI, "iran-ip", host, ip6 or "none"])).start()


def remote(server, name, body):
    """Run an action on the other server and wait for its result."""
    if name not in REMOTE:
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Not available on this server.")
    seen = peers.get(server)
    if not seen or time.time() - seen["at"] > 75:
        raise Fail("الان از اینجا به آن سرور دسترسی نیست. از پنل خودش این کار را انجام دهید.",
                   "That server cannot be reached from here right now. Use its own panel.")
    if state["role"] == "iran":
        target = next(s for s in tunnel_servers() if s["name"] == server)
        reply = ask(target, "rpc", {"name": name, "body": body}, 90)
        if reply:
            return reply["code"], reply["data"]
    else:
        job = secrets.token_hex(8)
        with bell:
            jobs.append({"id": job, "name": name, "body": body})
            bell.notify_all()
            bell.wait_for(lambda: job in answers, 90)
        if job in answers:
            return answers.pop(job)
    raise Fail("سرور دیگر دیر پاسخ داد. چند ثانیهٔ دیگر دوباره نگاه کنید.",
               "The other server did not answer in time. Check again in a few seconds.")


def client_outbound(proto, p, e, address):
    """The same connection a phone would make, as an Xray outbound."""
    port = PROTOCOLS[proto][0]
    if proto == "reality":
        return {"protocol": "vless", "settings": {"address": address, "port": port, "id": p["uuid"],
                                                  "encryption": "none", "flow": "xtls-rprx-vision"},
                "streamSettings": {"network": "raw", "security": "reality", "realitySettings": {
                    "serverName": e["sni"], "fingerprint": "chrome", "password": e["pbk"],
                    "shortId": e["sid"]}}}
    if proto in WEB_KEYS:
        if address != "127.0.0.1":
            address = clean_ips(e)[0]
        return {"protocol": "vless", "settings": {"address": address, "port": e["port"], "id": p["uuid"],
                                                  "encryption": "none"},
                "streamSettings": {"network": proto, "security": "tls",
                                   "tlsSettings": {"serverName": e["domain"], "fingerprint": "chrome"},
                                   proto + "Settings": {"path": web_path(e, proto), "host": e["domain"]}}}
    if proto == "xreality":
        return {"protocol": "vless", "settings": {"address": address, "port": port, "id": p["uuid"], "encryption": "none"},
                "streamSettings": {"network": "xhttp", "xhttpSettings": {"path": x_path(e["sid"]), "mode": "auto"}, "security": "reality",
                                   "realitySettings": {"serverName": e["sni"], "fingerprint": "chrome", "password": e["pbk"], "shortId": e["sid"]}}}
    if proto in ("hysteria", "obfs"):
        return {"protocol": "hysteria", "settings": {"version": 2, "address": address, "port": port},
                "streamSettings": {"network": "hysteria", "security": "tls",
                                   "hysteriaSettings": {"version": 2, "auth": p["uuid"]},
                                   **({"finalmask": {"udp": [{"type": "salamander", "settings": {"password": obfs_key(e["ss"])}}]}} if proto == "obfs" else {}),
                                   "tlsSettings": {"serverName": "alirewa.local", "alpn": ["h3"],
                                                   "pinnedPeerCertSha256": e["cert"]}}}
    if proto == "shadowsocks":
        return {"protocol": "shadowsocks", "settings": {"address": address, "port": port,
                                                        "method": SS_METHOD, "password": f"{e['ss']}:{p['ss']}"}}
    wg_n = e["wg_n"].get(p["id"], 0)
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
            me = my_id()  # the foreign server tests only itself, the Iran server tests both
            items = [(key, x, client_outbound(x, tester, e, "127.0.0.1" if key == me else e["host"]))
                     for key, e in entries() if key != "iran" or key == me for x in e["on"] if x in PROTOCOLS]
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
            results = [{"from": k, "key": x, "ms": fetch_result(p)}
                       for (k, x, _), p in zip(items, procs)]
        best = next((i for i, r in enumerate(results) if r["ms"] is not None and r["from"] == me), None)
        pairs = [(name, fetch_time(url), fetch_time(url, f"socks5h://127.0.0.1:{base + best}")
                  if best is not None else None) for name, url in TEST_SITES]
        sites = [{"key": n, "direct": fetch_result(a) is not None,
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
            if state.get("trusted") != d:  # from now on the links stay on this domain
                state["trusted"] = d
    except OSError:
        live["cert"] = False


def on_domain():
    """Links use the domain once it had a certificate, also while the web server restarts or an address changes."""
    return bool(state["domain"]) and (bool(live["cert"]) or state.get("trusted") == state["domain"])


def watch_loop():
    while True:
        try:
            watch_devices()
            read_visits()
        except Exception as e:  # the loop must survive any single failure
            sys.stderr.write(f"watch_loop: {e!r}\n")
        time.sleep(2 if time.time() - watched < 15 else 5)


def monitor():
    n = 0
    while True:
        # every: number of 30-second ticks between runs
        for job, every, first in ((follow_address, 1, 0), (collect_stats, 1, 0), (count_traffic, 2, 0), (save_visits, 2, 1), (enforce, 1, 0),
                                  (check_cert, 2, 0), (probe, 2, 0), (follow_servers, 1, 0), (check_dns, 4, 1),
                                  (keep_relays, 1, 0), (self_test, 720, 2),
                                  (fetch_apps, 20, 1), (fetch_bad, 20, 2), (find_country, 20, 0)):
            if n % every == first:
                try:
                    if job() and job is collect_stats:
                        with lock:
                            save()
                except Exception as e:  # the loop must survive any single failure
                    sys.stderr.write(f"{job.__name__}: {e}\n")
        n += 1
        time.sleep(30)


def count_traffic():
    """Bytes of this server per day, for the last 30 days. The counters of the kernel start again after a reboot."""
    with open("/proc/net/dev") as f:
        net = [x.replace(":", " ").split() for x in f.readlines()[2:]]
    net = [x for x in net if not re.match(r"lo$|docker|veth|br-", x[0])]
    now = [sum(int(x[1]) for x in net), sum(int(x[9]) for x in net)]
    with lock:
        t = state.setdefault("traffic", {"last": now, "days": {}})
        day = t["days"].setdefault(time.strftime("%Y-%m-%d", time.gmtime()), [0, 0])
        for i in (0, 1):
            day[i] += now[i] - t["last"][i] if now[i] >= t["last"][i] else now[i]
        t["last"] = now
        for old in sorted(t["days"])[:-40]:
            del t["days"][old]
        save()


def traffic():
    t = state.get("traffic")
    if not t or not t["days"]:
        return None
    last, (since, until) = sorted(t["days"])[-30:], billing_month()
    month = [d for d in t["days"] if d >= since.isoformat()]
    return {"in": sum(t["days"][d][0] for d in last), "out": sum(t["days"][d][1] for d in last),
            "since": last[0], "days": len(last),
            "month": {"in": sum(t["days"][d][0] for d in month), "out": sum(t["days"][d][1] for d in month), "free": free_gb(),
                      "since": since.isoformat(), "until": until.isoformat(), "from": min(month, default=since.isoformat())}}


def free_gb():
    """GB that this server may receive in a month for free. ArvanCloud gives 250 to an account. 0 = not counted."""
    return state.get("free_gb", 250 if state["role"] == "iran" else 0)


def jalali(d):
    """Year, month and day in the Iranian calendar."""
    n = 355666 + 365 * d.year + (d.year + (d.month > 2) + 3) // 4 - (d.year + (d.month > 2) + 99) // 100 \
        + (d.year + (d.month > 2) + 399) // 400 + d.day + (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)[d.month - 1]
    year, n = -1595 + 33 * (n // 12053), n % 12053
    year, n = year + 4 * (n // 1461), n % 1461
    if n > 365:
        year, n = year + (n - 1) // 365, (n - 1) % 365
    return (year, 1 + n // 31, 1 + n % 31) if n < 186 else (year, 7 + (n - 186) // 30, 1 + (n - 186) % 30)


def billing_month(today=None):
    """First day of this Iranian month and of the next one. Iranian clouds bill by it, in UTC."""
    day, one = today or datetime.datetime.now(datetime.timezone.utc).date(), datetime.timedelta(1)
    since = day - one * (jalali(day)[2] - 1)
    later = since + one * 31
    return since, later - one * (jalali(later)[2] - 1)


# ------------------------------------------------------- what a person opens
#
# Off until the admin turns it on for somebody. Xray writes to memory (/run); every few seconds the
# lines of those people are added up here and the rest is thrown away. A week is kept.

VISITS = "/run/alirewa-users"
ACTIVITY = os.environ.get("ALIREWA_ACTIVITY", "/var/lib/alirewa-activity.json")  # not in /etc, so no backup carries it
VISIT_RE = re.compile(r"(\S+ \S+) from (?:tcp:|udp:)?(\S+):\d+ accepted (?:tcp|udp):(\S+):(\d+) \[([^\]]*)\](?: email: (\S+))?")
activity = {"days": {}, "last": {}}  # days: person -> day -> site -> [connections, last time]; last: person -> newest first
names_seen = {}  # address:port -> the name that was asked for
places_read = {}  # log file -> (which file it was, how far it was read)


def new_lines(name):
    """What was added to a log since the last look. The file is emptied once it is big."""
    try:
        fd = os.open(f"{VISITS}/{name}", os.O_RDWR | os.O_NOFOLLOW)
    except OSError:
        return []
    with os.fdopen(fd, "r+b") as f:
        size, this = os.fstat(fd).st_size, os.fstat(fd).st_ino
        was, at = places_read.get(name, (this, 0))
        f.seek(at if was == this and at <= size else 0)
        data = f.read(8 << 20)
        end = data.rfind(b"\n") + 1
        places_read[name] = (this, f.tell() - len(data) + end)
        if size > 4 << 20:
            f.truncate(0)
            places_read[name] = (this, 0)
    return data[:end].decode(errors="replace").splitlines()


def read_visits():
    with lock:
        who = {p["id"] for p in state["people"] if p["log"]}
    visits = new_lines("access.log")  # first this one: the names of its addresses are already in the other
    asked = {}
    for line in new_lines("error.log"):
        if "[Warning]" in line or "[Error]" in line:
            sys.stderr.write(line[20:400] + "\n")
        m = re.search(r"\[(\d+)\] (?:.*\b(?:tcp|udp):(\S+:\d+)|.*sniffed domain: (\S+))", line)
        if m and m.group(3) and m.group(1) in asked:
            names_seen.pop(asked[m.group(1)], None)
            names_seen[asked[m.group(1)]] = m.group(3)
        elif m and m.group(2):
            asked.setdefault(m.group(1), m.group(2))
    for old in list(names_seen)[:-3000]:
        del names_seen[old]
    with lock:
        for line in visits:
            m = VISIT_RE.search(line)
            if not m or m.group(6) not in who or m.group(5).endswith("block") or m.group(4) == "53":
                continue
            when, device, host, port, _, pid = m.groups()
            at = int(time.mktime(time.strptime(when[:19], "%Y/%m/%d %H:%M:%S")))
            site = names_seen.get(f"{host}:{port}", host).strip("[]").lower()[:120]
            day = activity["days"].setdefault(pid, {}).setdefault(time.strftime("%Y-%m-%d", time.gmtime(at)), {})
            day[site] = [day.get(site, [0])[0] + 1, at]
            if len(day) > 600:
                for x in sorted(day, key=lambda k: day[k][1])[:100]:
                    del day[x]
            device = "WireGuard" if device.startswith(WG_NET) else device.strip("[]")
            activity["last"][pid] = [[at, site, int(port), device], *activity["last"].get(pid, [])][:200]
        live["visits"] = bool(visits) or live.get("visits", False)


def save_visits():
    if live.pop("visits", False):
        with lock:
            clean_visits()
            write_file(ACTIVITY, json.dumps(activity, ensure_ascii=False))


def clean_visits():
    """Forget what is older than a week, and people who were deleted."""
    first, ids = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 6 * 86400)), {p["id"] for p in state["people"]}
    for part in activity.values():
        for pid in set(part) - ids:
            del part[pid]
    for days in activity["days"].values():
        for day in [d for d in days if d < first]:
            del days[day]
    for pid, rows in activity["last"].items():
        activity["last"][pid] = [x for x in rows if x[0] > time.time() - 7 * 86400]


def load_visits():
    try:
        with open(ACTIVITY, encoding="utf-8") as f:
            saved = json.load(f)
        activity.update({k: saved[k] for k in activity})
    except (OSError, ValueError, KeyError):
        pass
    for name in ("access.log", "error.log"):  # the panel restarted: do not count the same lines again
        try:
            x = os.stat(f"{VISITS}/{name}")
            places_read[name] = (x.st_ino, x.st_size)
        except OSError:
            pass


def act_activity(b):
    """The sites of one person on this server, for the panel that asks."""
    pid, sites = person(b.get("id"))["id"], {}
    clean_visits()
    for day in activity["days"].get(pid, {}).values():
        for site, (count, at) in day.items():
            was = sites.get(site, [0, 0])
            sites[site] = [was[0] + count, max(was[1], at)]
    top = sorted(sites.items(), key=lambda x: -x[1][0])[:150]
    return {"sites": [[k, *v] for k, v in top], "total": len(sites), "last": activity["last"].get(pid, [])[:100]}


def act_activity_clear(b):
    pid = person(b.get("id"))["id"]
    for part in activity.values():
        part.pop(pid, None)
    write_file(ACTIVITY, json.dumps(activity, ensure_ascii=False))


def act_people_log(b):
    p = person(b.get("id"))
    p["log"], p["at"] = int(not p["log"]), now_ms()
    commit()
    share()


def act_bot_create(b):
    """Make or change the Telegram bot. The token is kept only here and is never sent back."""
    if state["role"] != "foreign":
        raise Fail("تلگرام در ایران فیلتر است. ربات باید روی سرور خارج باشد.", "Telegram is filtered in Iran. The bot belongs on a foreign server.")
    bot.setup(str(b.get("token", "")), str(b.get("admins", "")))


def act_bot_remove(b):
    if bot:
        bot.off()


def act_bot_set(b):
    """When the bot warns people: days before the end, and percent of the data that is left."""
    try:
        days, percent = int(b.get("days") or 0), int(b.get("percent") or 0)
    except (TypeError, ValueError):
        days = -1
    if not bot or not (0 <= days <= 60 and 0 <= percent <= 90):
        raise Fail("روز باید بین ۰ تا ۶۰ و درصد بین ۰ تا ۹۰ باشد.", "Days must be 0 to 60 and percent 0 to 90.")
    bot.conf["warn"] = {"days": days, "percent": percent}
    bot.save()


def act_bot_say(b):
    text = str(b.get("text", "")).strip()
    if not bot or not bot.view():
        raise Fail("این سرور ربات ندارد.", "This server has no bot.")
    if not 1 <= len(text) <= 2000:
        raise Fail("متن اطلاعیه باید بین ۱ تا ۲۰۰۰ حرف باشد.", "The announcement must have 1 to 2000 letters.")
    if not bot.say(text):
        raise Fail("هنوز کسی اشتراکش را به ربات وصل نکرده است.", "Nobody has connected a subscription to the bot yet.")


def act_free(b):
    try:
        gb = float(b.get("gb") or 0)
    except (TypeError, ValueError):
        gb = -1
    if not 0 <= gb <= 1000000:
        raise Fail("ترافیک را با عدد بنویسید. اگر خالی بگذارید شمرده نمی‌شود.", "The traffic must be a number. Empty means it is not counted.")
    state["free_gb"] = gb
    save()


# --------------------------------------------------------- when an address changes
#
# The address of a server can be replaced at any time. Each server notices its own new address,
# and the Iran server follows the foreign ones: over any path that still works, or by their domain.

def local_addresses():
    try:
        return {a["local"] for x in json.loads(run(["ip", "-j", "address"], timeout=5)[1]) for a in x["addr_info"] if a["scope"] == "global"}
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        return set()


def my_ipv6():
    """The public IPv6 address of this server, or nothing. Sends no packet."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as c:
            c.connect(("2606:4700:4700::1111", 443))
            a = c.getsockname()[0]
        return a if ipaddress.ip_address(a).is_global else ""
    except (OSError, ValueError):
        return ""


def find_address():
    """The address the internet sees, or nothing while that is unknown."""
    if state["host"] in local_addresses():
        return state["host"]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as c:
            c.connect(("1.1.1.1", 443))
            a = c.getsockname()[0]
        if ipaddress.ip_address(a).is_global or not ipaddress.ip_address(state["host"]).is_global:
            return a
    except (OSError, ValueError):
        return ""
    if time.time() - live.get("asked", 0) < 300:  # behind a NAT only a website can tell
        return ""
    live["asked"] = time.time()
    seen = set()
    for url in ("https://api.ipify.org", "https://ipv4.icanhazip.com"):
        out = run(["curl", "-4fsS", "-m", "8", "--noproxy", "*", url])[1].strip()
        try:
            seen.add(str(ipaddress.IPv4Address(out)))
        except ValueError:
            pass
    return seen.pop() if len(seen) == 1 else ""


def follow_address():
    found = find_address()
    if not found:
        return
    before = state.get("address")
    if before == found and not state.get("moving"):
        return
    # the first look only takes note, as --public-ip may name an address that is not visible from here,
    # unless the domain says that the server moved before this version was installed
    known = before or (found != state["host"] and state["domain"] and not state["cdn"]
                       and lookup(state["domain"]) | public_dns(state["domain"]) == {found})
    with lock:
        if known and found != state["host"]:
            sys.stderr.write(f"this server moved from {state['host']} to {found}\n")
            state["host"], state["address"], state["moving"] = found, found, True
            save()
        else:
            state["address"] = found
            save()
        if not state.get("moving"):
            return
        if state["role"] == "foreign":
            cli("own-ip", state["host"])
        live["dns"] = None
        commit(caddy=True)
        state["moving"] = False  # only now, so that a failed step is tried again
        save()
    share()


following = threading.Lock()


def follow_servers():
    """Iran side: keep the tunnel pointed at foreign servers whose address changed."""
    with following:
        for s in tunnel_servers():
            follow_server(s)


def follow_server(s):
    name, e = s["name"], state["remotes"].get(s["name"], {})
    ip, ip6, seen = s["ip"], s.get("ip6", ""), peers.get(s["name"])
    down = live["checked"] and all(p["ms"] is None for p in live["paths"] if p["server"] == name)
    if seen and time.time() - seen["at"] < 75:
        ip, ip6 = e.get("host", ip), e.get("ip6") or ip6
    elif down and e.get("domain") and not e.get("cdn"):
        # an address it already left is an old DNS answer
        new = {a for a in lookup(e["domain"]) | public_dns(e["domain"], direct=True) if ":" not in a} - {ip, *s.get("was", [])}
        ip = new.pop() if len(new) == 1 else ip
    # the file is left behind by a move that was cut off: the address is saved, but the tunnel does not use it yet
    if (ip, ip6) != (s["ip"], s.get("ip6", "")) or os.path.exists(f"{ETC}/moving-{name}"):
        sys.stderr.write(f"{name} moved from {s['ip']} to {ip}\n")
        cli("server-ip", name, str(ipaddress.ip_address(ip)), str(ipaddress.IPv6Address(ip6)) if ip6 else "none")
        probe()


def lookup(domain):
    try:
        return {a[4][0] for a in socket.getaddrinfo(domain, 80, type=socket.SOCK_STREAM)}
    except OSError:
        return set()


def check_dns():
    """False while the domain of this server still points to another address."""
    d = state["domain"]
    if not d or state["cdn"]:
        live["dns"] = None
    else:
        found = lookup(d)
        live["dns"] = state["host"] in found or state["host"] in (public := public_dns(d)) or (None if not found | public else False)


sample = {"at": 0.0}


def machine():
    """Load of this server. CPU and network speed are averages since the previous look."""
    try:
        with open("/proc/meminfo") as f:
            mem = {a.split(":")[0]: int(a.split()[1]) for a in f if a.split()[1].isdigit()}
        with open("/proc/uptime") as f:
            up = int(float(f.read().split()[0]))
        now = time.time()
        if now - sample["at"] >= 2:
            with open("/proc/stat") as f:
                cpu = [int(x) for x in f.readline().split()[1:9]]
            with open("/proc/net/dev") as f:
                net = [x.replace(":", " ").split() for x in f.readlines()[2:]]
            net = [x for x in net if not re.match(r"lo$|docker|veth|br-", x[0])]
            new = {"at": now, "busy": sum(cpu) - cpu[3] - cpu[4], "all": sum(cpu),
                   "in": sum(int(x[1]) for x in net), "out": sum(int(x[9]) for x in net)}
            if sample["at"]:
                t = now - sample["at"]
                new["cpu"] = round(100 * (new["busy"] - sample["busy"]) / max(1, new["all"] - sample["all"]))
                new["rx"], new["tx"] = (max(0, round((new[k] - sample[k]) / t)) for k in ("in", "out"))
            sample.clear()
            sample.update(new)
        disk = shutil.disk_usage("/")
        return {"cpu": sample.get("cpu", 0), "rx": sample.get("rx", 0), "tx": sample.get("tx", 0),
                "ready": "cpu" in sample, "ram": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"])), "ram_total": mem["MemTotal"] * 1024,
                "disk": round(100 * disk.used / disk.total), "disk_total": disk.total, "uptime": up}
    except (OSError, KeyError, ValueError):
        return {}


def tunnel_mode():
    try:
        with open(ETC + "/mode") as f:
            return f.read().strip() or "auto"
    except OSError:
        return "auto"


def single():
    """A foreign server that was installed to work alone: no tunnel, so port 443 is free for a website."""
    return state["role"] == "foreign" and bool(foreign_file().get("single"))


def public_url():
    host = state["domain"] if on_domain() else state["host"]
    return f"https://{host}:{state['port']}"


def version():
    """The installer and this panel always come from the same release."""
    if "version" not in live:
        try:
            with open(CLI, encoding="utf-8") as f:
                live["version"] = re.search(r'^VERSION="([\w.]+)"', f.read(4000), re.M).group(1)
        except (OSError, AttributeError):
            live["version"] = ""
    return live["version"]


def job_state(unit):
    """running | failed | "" for a background job started by start_job()."""
    word = run(["systemctl", "is-active", unit])[1].strip()
    return "running" if word in ("active", "activating") else "failed" if word == "failed" else ""


def start_job(unit, *cmd):
    """Runs outside this service, because updates and restores restart the panel itself."""
    if job_state(unit) == "running":
        raise Fail("کار دیگری در حال انجام است. یکی دو دقیقه صبر کنید.", "Another job is still running. Wait a minute or two.")
    run(["systemctl", "reset-failed", unit])
    code, _, err = run(["systemd-run", "-q", "--unit", unit, *cmd])
    if code:
        sys.stderr.write(err[-500:] + "\n")
        raise Fail("این کار شروع نشد. گزارش سرور را ببینید.", "The job did not start. See the server log.")


def site_state(s):
    if s["kind"] in ("files", "showcase"):
        return "ready"
    try:
        with socket.create_connection(("127.0.0.1", s["port"]), timeout=1):
            return "ready"
    except OSError:
        return (job_state(f"alirewa-site-{s['port']}") if s["kind"] == "docker" else "") or "silent"


def view():
    """Everything about this one server. The other panel shows the same thing."""
    now = int(time.time())
    return {
        "id": my_id(), "role": state["role"], "host": state["host"], "panel": f"{public_url()}/{state['base']}/",
        "pages": f"{public_url()}/u/", "domain": state["domain"], "cdn": state["cdn"], "clean": state["clean"],
        "cert": live["cert"], "trusted": on_domain(), "dns": live["dns"], "traffic": traffic(), "sni": state["keys"]["sni"], "sites": [{**s, "state": site_state(s)} for s in state["sites"]],
        "version": version(), "single": single(), "country": country(), "job": job_state("alirewa-job"), "machine": machine(),
        "tunnel": {"mode": tunnel_mode(), "paths": live["paths"], "exit_ip": live["exit_ip"],
                   "checked": live["checked"], "linked": live["linked"], "exit": state["exit"],
                   "servers": [{"name": s["name"], "ip": s["ip"]} for s in tunnel_servers()]},
        "bot": bot.view() if bot else None, "test": live["test"], "scan": live["scan"], "closed": live["closed"],
        "protocols": {k: {"on": state["protocols"][k], "ready": enabled(k)} for k in PROTOCOLS},
        "usage": {p["id"]: {"up": p["up"], "down": p["down"], "seen": p["seen"], "online": p["seen"] > now - 75 or bool(online.get(p["id"]))}
                  for p in state["people"]},
    }


def pulse():
    """The part of overview() that changes by the second. An open panel asks for it every two seconds."""
    global watched
    watched = time.time()
    seen = [({**view(), "online": True}, 0)] + [({**x["view"], "id": k, "online": watched - x["at"] < 75}, round(watched - x["at"]))
                                                for k, x in peers.items() if k in state["remotes"]]
    found = all_devices()
    return {"servers": [{**{k: s[k] for k in ("id", "online", "machine", "usage", "traffic")}, "age": age} for s, age in seen],
            "people": {p["id"]: {"used": used(p), "active": allowed(p), "devices": shown_devices(p, found)} for p in state["people"]}}


def shown_devices(p, found):
    return [{"ip": "WireGuard" if d[2].startswith(WG_NET) else d[2], "since": d[0], "from": d[3], "ok": ok} for _, d, ok in device_list(p, found)]


def overview():
    """What the browser gets: every server, and the one family they share."""
    global watched
    watched = time.time()
    servers = [{**view(), "online": True}]
    for key in state["remotes"]:
        seen = peers.get(key)
        if seen:
            servers.append({**seen["view"], "id": key, "online": time.time() - seen["at"] < 75,
                            "age": round(time.time() - seen["at"])})
        else:
            servers.append({"id": key, "role": "iran" if key == "iran" else "foreign",
                            "host": state["remotes"][key]["host"], "online": False, "age": None})
    for s in servers:
        s.setdefault("country", state["remotes"].get(s["id"], {}).get("country", ""))
        s["place"] = COUNTRIES.get(s["country"])
    servers.sort(key=lambda s: (s["role"] != "iran", s["id"]))
    found = all_devices()
    return {"me": my_id(), "age": round(time.time() - STARTED), "user": state["password"]["user"], "route": state["route"]["mode"], "guard": {k: state["guard"][k] for k in ("bad", "ads")}, "label": state["label"]["text"], "support": state["label"].get("support", ""), "servers": servers, "ports": {k: {"port": p, "net": n} for k, (p, n) in PROTOCOLS.items()},
            "apps": {k: [{"name": a["name"], "icon": a["icon"], **app_links(a)} for a in v] for k, v in APPS.items()},
            "people": [{"id": p["id"], "name": p["name"], "on": p["on"], "token": p["token"], "message": {x: invite(p, x) for x in INVITE}, "license": license_code(p),
                        "used": used(p), "quota": p["quota"], "expires": p["expires"], "active": allowed(p),
                        "limit": p["devices"], "wait": p["wait"], "monthly": bool(p["period"]), "log": bool(p["log"]),
                        "renew": p["cycle"] + p["period"] * 86400 if p["period"] else 0,
                        "devices": shown_devices(p, found),
                        "groups": [{"from": k, "links": [{"key": x, "text": t} for x, t in found]}
                                   for k, found in all_links(p)]} for p in state["people"]]}


# ----------------------------------------------------------------- actions

def clean_domain(value):
    d = str(value).strip().lower().rstrip(".")
    d = re.sub(r"^https?://", "", d).split("/")[0]
    try:
        d = d.encode("idna").decode()
    except UnicodeError:
        raise Fail("این دامنه درست نیست.", "Not a valid domain.")
    if not DOMAIN_RE.match(d):
        raise Fail("این دامنه درست نیست. مثلاً: vpn.example.com", "Not a valid domain. Example: vpn.example.com")
    return d


def public_dns(domain, direct=False):
    """What the big public resolvers say. The one of this server can be hours behind after a change."""
    proxy, found = ["-x", f"socks5h://127.0.0.1:{SOCKS}"] if tunnel_servers() and not direct else [], set()
    for url in ("https://dns.google/resolve", "https://cloudflare-dns.com/dns-query"):
        out = run(["curl", "-fsS", "-m", "6", *proxy, "-H", "accept: application/dns-json", f"{url}?name={domain}&type=A"])[1]
        try:
            found |= {str(ipaddress.ip_address(a["data"])) for a in json.loads(out).get("Answer", []) if a["type"] == 1}
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    return found


def require_dns(domain, cdn=CLOUDFLARE):
    """The domain must point here, or to a CDN in front of us. Returns True for a CDN."""
    found = lookup(domain)
    if state["host"] not in found:
        public = public_dns(domain)
        found = public if state["host"] in public else found or public
    if state["host"] in found:
        return False
    v4 = [ipaddress.ip_address(x) for x in found if ":" not in x]
    if v4 and all(any(x in n for n in cdn) for x in v4):
        return True
    if v4 and all(any(x in n for n in ARVAN) for x in v4):
        raise Fail("ابر آروان روی این دامنه روشن است. آن را در بخش DNS آروان خاموش کنید و چند دقیقه بعد دوباره امتحان کنید.",
                   "This domain is behind the ArvanCloud CDN. Turn the cloud off for this record and try again in a few minutes.")
    now = ", ".join(sorted(found))
    raise Fail(f"{domain} هنوز به این سرور وصل نیست (الان: {now or 'هیچ‌جا'}). یک رکورد A با آی‌پی {state['host']} برای آن بسازید و "
               "چند دقیقه بعد دوباره امتحان کنید.", f"{domain} points to {now or 'nothing'}. Create an A record "
               f"with {state['host']} and try again in a few minutes.")


def cli(*args, stdin=None):
    code, out, err = run([CLI, *args], stdin=stdin)
    if code:
        text = re.sub(r"\x1b\[[0-9;]*m", "", err).strip().splitlines()
        text = text[-1].replace("ERR ", "") if text else ""
        raise Fail("سرور درخواست را نپذیرفت. " + text, text or "The server refused this.")
    return out


def act_people_add(b):
    add_person(b.get("name", ""), **limits(b))
    share()


def act_people_toggle(b):
    p = person(b.get("id"))
    p["on"], p["at"] = not p["on"], now_ms()
    commit()
    share()


def act_people_edit(b):
    """New limits, days counted from now. reset=1 only starts the usage from zero."""
    p = person(b.get("id"))
    b = {"devices": p["devices"], **b}
    name = free_name(b.get("name", p["name"]), p["id"])
    only = {"name": (), "gb": ("quota", "period", "cycle"), "days": ("expires", "wait"), "devices": ("devices",)}.get(b.get("only"))
    if b.get("reset"):
        p["start"] += used(p)
    else:
        new = limits(b)
        if new["period"] and p["period"]:
            new["cycle"] = p["cycle"]  # keep the day on which the month starts
        if only is not None:  # the bot changes one limit at a time
            new = {k: new[k] for k in only}
        p.update(new, name=name)
    p["at"] = now_ms()
    commit()
    share()


def contact(text):
    """Whom a user writes to: a Telegram name, a phone number or a link."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= 60 and text.isprintable() else ""


def act_label(b):
    text = " ".join(str(b.get("text", "")).split())
    if "{user}" not in text or len(text) > 60 or not text.isprintable() or re.search(r"[{}]", re.sub(r"\{(user|server|protocol)\}", "", text)):
        raise Fail("قالب باید {user} را داشته باشد و حداکثر ۶۰ حرف باشد. مثلاً: @Alirewa - {user}",
                   "The template needs {user} and at most 60 letters. Example: @Alirewa - {user}")
    state["label"] = {"text": text, "support": contact(b.get("support", state["label"].get("support"))), "at": now_ms()}
    save()
    share()


def act_route(b):
    """Move everyone between the Iran server and the direct way. Their links stay the same."""
    mode = b.get("mode")
    if mode not in ROUTES:
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Use both, iran or direct.")
    if mode != "both" and not state["remotes"]:
        raise Fail("برای این کار، هم سرور ایران و هم سرور خارج لازم است.", "This needs an Iran server and a foreign server.")
    state["route"] = {"mode": mode, "at": now_ms()}
    commit()
    share()


def act_guard(b):
    """Block bad addresses or ads for everyone, on every server."""
    key = b.get("key")
    if key not in ("bad", "ads"):
        raise Fail("این گزینه پیدا نشد.", "Unknown option.")
    on = not state["guard"][key]
    if key == "bad" and on and not os.path.exists(BAD) and not fetch_bad(True):
        raise Fail("فهرست آدرس‌های آلوده دانلود نشد. چند دقیقهٔ دیگر دوباره امتحان کنید.", "The list could not be downloaded. Try again in a few minutes.")
    state["guard"] = {**state["guard"], key: on, "at": now_ms()}
    commit()
    share()


def fetch_bad(now=False):
    """The list of bad addresses, once a day while it is in use. A failed or damaged download keeps the old one."""
    if not now and (not state["guard"]["bad"] or os.path.exists(BAD) and time.time() - os.path.getmtime(BAD) < 86400):
        return False
    url, new = "https://github.com/Chocolate4U/Iran-v2ray-rules/releases/latest/download/security.dat", BAD + ".new"
    get = ["curl", "-fsSL", "-m", "60", *(["-x", f"socks5h://127.0.0.1:{SOCKS}"] if tunnel_servers() else ["--noproxy", "*"])]
    code, want, _ = run([*get, url + ".sha256sum"], timeout=70)
    if code or run([*get, "-o", new, url], timeout=70)[0]:
        return False
    with open(new, "rb") as f:
        good = hashlib.sha256(f.read()).hexdigest() == want.split()[0]
    if not good:
        os.unlink(new)
        return False
    os.chmod(new, 0o644)
    os.replace(new, BAD)
    if not now:
        with lock:
            apply_users()
    return True


def act_people_delete(b):
    p = person(b.get("id"))
    state["people"].remove(p)
    state["gone"][p["id"]] = now_ms()
    commit()
    share()


def act_protocol(b):
    key = b.get("key")
    if key not in PROTOCOLS:
        raise Fail("این پروتکل وجود ندارد.", "Unknown protocol.")
    on = not state["protocols"][key]
    if on and key == "reality" and not state["keys"]["sni"]:
        state["keys"]["sni"] = find_sni()
        if not state["keys"]["sni"]:
            raise Fail("هیچ سایت مناسبی برای Reality از این سرور باز نشد. بعداً دوباره امتحان کنید.", "No suitable disguise site opened from this server. Try again later.")
    state["protocols"][key] = on
    commit()


def act_domain(b):
    if not str(b.get("domain", "")).strip():
        state["domain"], state["cdn"], state["clean"] = "", False, ""
    else:
        d = clean_domain(b["domain"])
        if any(s["domain"] == d for s in state["sites"]):
            raise Fail("این دامنه متعلق به یکی از سایت‌های شماست. زیردامنهٔ دیگری وارد کنید.", "A site already uses this domain. Use another subdomain.")
        state["cdn"] = bool(require_dns(d))
        state["domain"] = d
    live["cert"] = None
    commit(caddy=True)


def act_clean(b):
    """Cloudflare addresses that still open in Iran, up to five. Everyone gets one WebSocket config for each."""
    ips = list(dict.fromkeys(re.split(r"[\s,،]+", str(b.get("clean", "")).strip())))[:5] if str(b.get("clean", "")).strip() else []
    try:
        for ip in map(ipaddress.ip_address, ips):
            if ip.version == 4 and not any(ip in n for n in CLOUDFLARE):
                raise ValueError
    except ValueError:
        raise Fail("یکی از این آی‌پی‌ها متعلق به کلودفلر نیست.", "Not a Cloudflare IP.")
    if not state["cdn"]:
        raise Fail("ابتدا دامنه را پشت کلودفلر قرار دهید.", "Put the domain behind Cloudflare first.")
    state["clean"] = ",".join(ips)
    save()


def act_sni(b):
    """Change the site that Reality imitates, after checking that it works from here."""
    name = clean_domain(b.get("sni", ""))
    if not find_sni([name]):
        raise Fail("این سایت برای این کار مناسب نیست یا از این سرور باز نمی‌شود. سایت دیگری را امتحان کنید.",
                   "This site did not open from this server, or lacks TLS 1.3 and HTTP/2. Try another.")
    state["keys"]["sni"] = name
    commit()


def new_site(domain):
    """Checks a domain for a new site on this server."""
    if state["role"] != "iran" and not single():
        raise Fail("روی سرور خارج، پورت ۴۴۳ در اختیار تانل است. سایت را روی سرور ایران قرار دهید.",
                   "Port 443 on the foreign server belongs to the tunnel. Put sites on the Iran server.")
    d = clean_domain(domain)
    if d == state["domain"] or any(s["domain"] == d for s in state["sites"]):
        raise Fail("این دامنه قبلاً اضافه شده است.", "This domain is already added.")
    require_dns(d, CLOUDFLARE + ARVAN)
    return d


def port_number(value, low, fa, en):
    try:
        port = int(value)
    except (TypeError, ValueError):
        port = 0
    if not low <= port <= 65535:
        raise Fail(fa, en)
    return port


def showcase_files(domain, name, contact):
    """The built-in portfolio site, with its own name and contact."""
    folder = f"{SITES}/{domain}"
    os.makedirs(SITES, 0o755, exist_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(APP + "/showcase", folder)
    for f in ("vazirmatn.woff2", "vazirmatn-OFL.txt"):
        shutil.copy(f"{WEB}/{f}", folder)
    link = (f"mailto:{contact}" if "@" in contact[1:] else f"https://instagram.com/{contact[1:]}" if contact.startswith("@")
            else "tel:" + re.sub(r"[^\d+]", "", contact))
    values = {"name": html.escape(name), "domain": domain, "contact": html.escape(contact), "contactlink": html.escape(link, True),
              "nocontact": "" if contact else "hidden", "look": str(int(hashlib.sha256(domain.encode()).hexdigest(), 16) % 4)}
    for root, dirs, files in os.walk(folder):
        os.chmod(root, 0o755)
        for f in files:
            path = os.path.join(root, f)
            if f.endswith(".html"):
                with open(path, encoding="utf-8") as h:
                    text = h.read()
                with open(path, "w", encoding="utf-8") as h:
                    h.write(re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], text))
            os.chmod(path, 0o644)


def act_site_add(b):
    """kind=docker: run an image in its own container. Otherwise: a program already listening on a port."""
    if b.get("kind") == "showcase":
        name, contact = (" ".join(str(b.get(k, "")).split())[:60] for k in ("name", "contact"))
        if contact and not re.fullmatch(r"@[\w.]{2,30}|[\w.+-]+@[\w.-]+\.\w+|[+\d][\d ()-]{6,19}", contact):
            raise Fail("راه تماس باید ایمیل، شماره یا آیدی اینستاگرام با @ باشد.", "The contact must be an email, a phone number or an Instagram @name.")
        old = next((s for s in state["sites"] if s["kind"] == "showcase" and s["domain"] == b.get("domain")), None)
        d = old["domain"] if old else new_site(b.get("domain", ""))
        name = name or d.split(".")[0].capitalize()
        showcase_files(d, name, contact)
        if old:
            old.update(name=name, contact=contact)
            return save()
        state["sites"].append({"domain": d, "kind": "showcase", "name": name, "contact": contact})
        return commit(users=False, caddy=True)
    taken = {SOCKS, PANEL, WS, API, XHTTP, 2019} | {s["port"] for s in state["sites"] if "port" in s}
    if b.get("kind") == "docker":
        image = str(b.get("image", "")).strip()
        if not re.fullmatch(r"[a-z0-9][\w./:@-]{0,199}", image):
            raise Fail("اسم ایمیج درست نیست. مثلاً: nginx:alpine", "Not a valid image name. Example: nginx:alpine")
        inner = port_number(b.get("port") or 80, 1, "پورت برنامه درست نیست. معمولاً ۸۰ یا ۳۰۰۰ است.",
                            "The app port is not valid. Usually it is 80 or 3000.")
        d = new_site(b.get("domain", ""))
        port = next(x for x in range(3001, 4000) if x not in taken and not listening(x))
        state["sites"].append({"domain": d, "kind": "docker", "port": port, "image": image, "inner": inner})
        commit(users=False, caddy=True)
        start_job(f"alirewa-site-{port}", CLI, "site-run", str(port), image, str(inner))
        return
    port = port_number(b.get("port"), 1024, "پورت باید بین 1024 تا 65535 باشد. مثلاً: 3001",
                       "The port must be between 1024 and 65535. Example: 3001")
    if port in taken:
        raise Fail("این پورت قبلاً استفاده شده است.", "This port is already in use.")
    d = new_site(b.get("domain", ""))
    state["sites"].append({"domain": d, "kind": "port", "port": port})
    commit(users=False, caddy=True)


def listening(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def unpack_site(path, folder):
    """Extract an uploaded ZIP. The site starts at the folder that holds index.html."""
    bad = Fail("این فایل ZIP سالم نیست.", "This ZIP file is damaged.")
    try:
        with zipfile.ZipFile(path) as z:
            files = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
            if sum(i.file_size for i in files) > 300 * 10 ** 6 or len(files) > 20000:
                raise Fail("سایت پس از باز شدن بسیار بزرگ است. سقف مجاز ۳۰۰ مگابایت است.", "The unpacked site is too big. The limit is 300 MB.")
            homes = [i.filename[:-len("index.html")] for i in files if re.search(r"(^|/)index\.html$", i.filename)]
            if not homes:
                raise Fail("در این ZIP فایل index.html نیست.", "There is no index.html in this ZIP.")
            top = min(homes, key=lambda x: x.count("/"))
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder, 0o755)
            os.chmod(folder, 0o755)
            for i in files:
                rel = i.filename[len(top):]
                if not i.filename.startswith(top) or ".." in rel.split("/") or rel.startswith("/") or "\\" in rel:
                    continue
                target = os.path.join(folder, rel)
                os.makedirs(os.path.dirname(target), 0o755, exist_ok=True)
                with z.open(i) as a, open(target, "wb") as out:
                    shutil.copyfileobj(a, out)
                os.chmod(target, 0o644)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
        raise bad


def upload_site(domain, path):
    """A new site from a ZIP, or new files for a site that was made this way."""
    d = clean_domain(domain)
    old = next((s for s in state["sites"] if s["domain"] == d and s["kind"] == "files"), None)
    if not old:
        new_site(d)
    folder = f"{SITES}/{d}"
    os.makedirs(SITES, 0o755, exist_ok=True)
    try:
        unpack_site(path, folder + ".new")
        shutil.rmtree(folder, ignore_errors=True)
        os.rename(folder + ".new", folder)
    finally:
        shutil.rmtree(folder + ".new", ignore_errors=True)
    if not old:
        state["sites"].append({"domain": d, "kind": "files"})
        commit(users=False, caddy=True)


def act_site_delete(b):
    site = next((s for s in state["sites"] if s["domain"] == b.get("domain")), None)
    if not site:
        return
    state["sites"].remove(site)
    commit(users=False, caddy=True)
    if site["kind"] in ("files", "showcase"):
        shutil.rmtree(f"{SITES}/{site['domain']}", ignore_errors=True)
    if site["kind"] == "docker":
        run(["systemctl", "stop", f"alirewa-site-{site['port']}"])
        run([CLI, "site-stop", str(site["port"])])


def act_service(b):
    """Restart or update this server. Starts a little later, so that the answer gets out first."""
    what = b.get("do")
    if what not in ("restart", "update"):
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Not available on this server.")
    if job_state("alirewa-job") == "running":
        raise Fail("کار دیگری در حال انجام است. یکی دو دقیقه صبر کنید.", "Another job is still running. Wait a minute or two.")
    threading.Timer(4, lambda: start_job("alirewa-job", CLI, what)).start()


def backup():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        t.add(ETC, arcname="alirewa-tunnel")
    return out.getvalue()


def restore(data):
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            saved = json.load(t.extractfile("alirewa-tunnel/panel.json"))
        role = saved["role"]
    except (tarfile.TarError, KeyError, ValueError, OSError, EOFError, AttributeError, TypeError):
        raise Fail("این فایل، پشتیبانِ این پنل نیست.", "This is not a backup of this panel.")
    if role != state["role"]:
        raise Fail("این پشتیبان مربوط به سرور دیگر است.", "This backup belongs to the other server.")
    with open(os.open(RESTORE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    start_job("alirewa-job", "/bin/bash", "-c", f"{CLI} restore {RESTORE}; rc=$?; rm -f {RESTORE}; exit $rc")


def act_tunnel_open(b):
    """A server that worked alone gets ready for an Iran server."""
    if not single():
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Not available on this server.")
    if state["sites"]:
        raise Fail("تانل به پورت ۴۴۳ نیاز دارد. ابتدا سایت‌های این سرور را حذف کنید.",
                   "The tunnel needs port 443. Remove the sites of this server first.")
    cli("single", "off")
    if run(["systemctl", "is-active", "-q", "alirewa-tunnel"])[0]:
        raise Fail("تانل روشن نشد. گزارش سرور را ببینید.", "The tunnel did not start. See the server log.")


def act_tunnel_use(b):
    cli("use", str(b.get("path", "")))


def act_tunnel_add(b):
    if state["role"] != "iran":
        raise Fail("توکن را باید روی سرور ایران وارد کنید.", "The token belongs on the Iran server.")
    first = not tunnel_servers()
    cli("add", "-", stdin=str(b.get("token", "")))
    if first:
        state["exit"] = "tunnel"
        commit()


def act_tunnel_remove(b):
    cli("remove", str(b.get("name", "")))
    state["remotes"].pop(b.get("name"), None)
    if not tunnel_servers():
        state["exit"] = "direct"
        live.update(paths=[], exit_ip="")
    commit()


def act_exit(b):
    if state["role"] != "iran" or b.get("exit") not in ("tunnel", "direct"):
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Not available on this server.")
    if b["exit"] == "tunnel" and not tunnel_servers():
        raise Fail("ابتدا یک سرور خارج اضافه کنید.", "Add a foreign server first.")
    state["exit"] = b["exit"]
    commit()


def act_test(b):
    jobs_ = [threading.Thread(target=f) for f in (probe, self_test)]
    for t in jobs_:
        t.start()
    for t in jobs_:
        t.join()


def act_forget_iran(b):
    if state["role"] != "foreign":
        raise Fail("این گزینه اینجا کاربرد ندارد.", "Not available on this server.")
    cli("iran-ip", "none")
    state["remotes"].pop("iran", None)
    peers.pop("iran", None)
    live.update(linked=None, learned=None)
    save()


def set_login(user, pw):
    user = user.strip() or state["password"]["user"]
    if not USER_RE.fullmatch(user):
        raise Fail("نام کاربری باید ۳ تا ۳۲ حرف انگلیسی یا عدد باشد.", "Username: 3 to 32 letters or digits.")
    if len(pw) < 10:
        raise Fail("رمز جدید باید حداقل ۱۰ کاراکتر باشد.", "The new password needs at least 10 characters.")
    state["password"] = {**hash_password(pw), "user": user, "at": now_ms()}
    save()
    sessions.clear()


def act_password(b):
    if not check_password(str(b.get("old", ""))):
        raise Fail("رمز فعلی اشتباه است.", "The current password is wrong.")
    set_login(str(b.get("user", "")), str(b.get("new", "")))
    share()


def act_scan(b):
    """Try random Cloudflare addresses from inside Iran and keep the fastest that open our domain."""
    name = next((e["domain"] for _, e in entries() if e["cdn"]), None)
    if not name:
        raise Fail("ابتدا دامنهٔ سرور خارج را پشت کلودفلر قرار دهید.", "Put the foreign server's domain behind Cloudflare first.")
    nets = [ipaddress.ip_network(n) for n in ("104.16.0.0/13", "172.64.0.0/14", "162.159.0.0/16", "188.114.96.0/22")]
    found = []
    for _ in range(4):
        ips = [str(n[secrets.randbelow(n.num_addresses)]) for n in nets for _ in range(6)]
        procs = [(ip, subprocess.Popen(["curl", "-s", "-o", "/dev/null", "-m", "5", "--noproxy", "*", "--resolve",
                                        f"{name}:2096:{ip}", "-w", "%{http_code} %{time_appconnect}",
                                        f"https://{name}:2096/"], stdout=subprocess.PIPE, text=True)) for ip in ips]
        for ip, p in procs:
            out = p.communicate()[0].split()
            if p.returncode == 0 and out[0] != "000":
                found.append({"ip": ip, "ms": round(float(out[1]) * 1000)})
    live["scan"] = {"at": int(time.time()), "ips": sorted(found, key=lambda x: x["ms"])[:5]}


ACTIONS = {
    "people/add": act_people_add, "people/toggle": act_people_toggle, "people/edit": act_people_edit,
    "people/delete": act_people_delete, "people/log": act_people_log, "activity": act_activity,
    "activity/clear": act_activity_clear, "free": act_free, "bot/set": act_bot_set, "bot/create": act_bot_create, "bot/remove": act_bot_remove, "bot/say": act_bot_say, "label": act_label, "guard": act_guard, "route": act_route,
    "protocol": act_protocol, "sni": act_sni, "domain": act_domain, "clean": act_clean,
    "sites/add": act_site_add, "sites/delete": act_site_delete, "service": act_service, "tunnel/use": act_tunnel_use, "tunnel/open": act_tunnel_open,
    "tunnel/add": act_tunnel_add, "tunnel/remove": act_tunnel_remove, "tunnel/exit": act_exit,
    "tunnel/forget": act_forget_iran, "test": act_test, "scan": act_scan, "password": act_password,
}
# What one panel may do on the other server. The family and the password travel by merge() instead.
REMOTE = {"protocol", "sni", "domain", "clean", "sites/add", "sites/delete", "service", "tunnel/use", "tunnel/add",
          "tunnel/remove", "tunnel/exit", "tunnel/open", "test", "scan", "activity", "activity/clear", "free", "bot/set", "bot/say", "bot/create", "bot/remove"}
UNLOCKED = {"test", "scan", "bot/create"}  # slow, must not hold the lock


def dispatch(name, body):
    """Run an action on this server. Returns an HTTP status and the answer."""
    try:
        if name in UNLOCKED:
            data = ACTIONS[name](body)
        else:
            with lock:
                data = ACTIONS[name](body)
        if name.startswith("tunnel/"):
            threading.Timer(5, probe).start()
            threading.Timer(6, keep_relays).start()
        return 200, data if name == "activity" else {}
    except Fail as e:
        return 400, {"error": e.text}
    except (OSError, subprocess.SubprocessError) as e:
        sys.stderr.write(f"{name}: {e}\n")
        return 500, {"error": {"fa": "سرور نتوانست این کار را انجام دهد. گزارش سرور را در تنظیمات ببینید.",
                               "en": "The server failed. Log: Alirewa logs"}}

# ------------------------------------------------------------------- http

sessions = {}
failures = {}
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2", ".png": "image/png", ".svg": "image/svg+xml"}
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; img-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def qr_svg(text):
    p = subprocess.run(["qrencode", "-t", "SVG", "-m", "2", "-l", "M", "-o", "-"],
                       input=text.encode(), capture_output=True, timeout=10)
    return p.stdout if p.returncode == 0 else b""


NAMES = {"reality": "Reality", "xhttp": "XHTTP", "ws": "WebSocket", "hysteria": "Hysteria2", "obfs": "Hysteria2 Hidden", "xreality": "XHTTP Reality",
         "wireguard": "WireGuard", "shadowsocks": "Shadowsocks"}


STORE = "https://apps.apple.com/app/id"
APPS = {
    # icon: the official icon, panel/<icon>.png
    # repo + files: the button points at these files of the newest stable release on GitHub
    # page: official store, for apps that are not on GitHub
    # add: deep link that adds a subscription
    "android": [
        {"name": "v2rayNG", "icon": "v2rayng", "repo": "2dust/v2rayNG", "files": {"": r"v2rayNG_[\d.]+_universal\.apk"},
         "add": "v2rayng://install-sub?url={enc}#{name}"},
        {"name": "V2Box", "icon": "v2box", "page": "https://play.google.com/store/apps/details?id=dev.hexasoftware.v2box",
         "add": "v2box://install-sub?url={enc}&name={name}"},
        {"name": "Hiddify", "icon": "hiddify", "repo": "hiddify/hiddify-app", "files": {"": r"Hiddify-Android-universal\.apk"},
         "add": "hiddify://import/{url}#{name}"}],
    "ios": [
        {"name": "V2Box", "icon": "v2box", "page": STORE + "6446814690", "add": "v2box://install-sub?url={enc}&name={name}"},
        {"name": "Streisand", "icon": "streisand", "page": STORE + "6450534064", "add": "streisand://import/{enc}"},
        {"name": "Hiddify", "icon": "hiddify", "page": STORE + "6596777532", "add": "hiddify://import/{url}#{name}"}],
    "windows": [
        {"name": "v2rayN", "icon": "v2rayn", "repo": "2dust/v2rayN", "files": {"": r"v2rayN-windows-64\.zip"}, "add": ""},
        {"name": "Hiddify", "icon": "hiddify", "repo": "hiddify/hiddify-app", "files": {"": r"Hiddify-Windows-Setup-x64\.exe"},
         "add": "hiddify://import/{url}#{name}"},
        {"name": "Clash Verge", "icon": "clash", "repo": "clash-verge-rev/clash-verge-rev",
         "files": {"": r"Clash\.Verge_[\d.]+_x64-setup\.exe"}, "add": "clash://install-config?url={enc}%3Ftype%3Dclash&name={name}"}],
    "mac": [
        {"name": "V2Box", "icon": "v2box", "page": STORE + "6446814690", "add": "v2box://install-sub?url={enc}&name={name}"},
        {"name": "v2rayN", "icon": "v2rayn", "repo": "2dust/v2rayN",
         "files": {"Apple": r"v2rayN-macos-arm64\.dmg", "Intel": r"v2rayN-macos-64\.dmg"}, "add": ""},
        {"name": "Hiddify", "icon": "hiddify", "repo": "hiddify/hiddify-app", "files": {"": r"Hiddify-MacOS\.dmg"},
         "add": "hiddify://import/{url}#{name}"}],
}
# our own app: it gets everything from one code, see license_code
OURS = {device: {"name": "Alirewa VPN", "repo": "Alirewa/Alirewa-VPN-Client", "files": {"": rx}} for device, rx in
        (("android", r"AlirewaVPN-[\d.]+-android-universal\.apk"), ("windows", r"AlirewaVPN-[\d.]+-windows-setup\.exe"))}
REPOS = sorted({a["repo"] for apps in (*APPS.values(), OURS.values()) for a in apps if "repo" in a})
# the user page may hand a link over to these apps, and to nothing else
CSP += "; frame-src " + " ".join(sorted({"alirewa:", *(a["add"].split("/")[0] for apps in APPS.values() for a in apps if a["add"])}))
app_tries = {}  # repo -> when GitHub was last asked; a failed try waits before the next one
releases = {}  # repo -> {"tag", "files", "at"}, kept in ETC/apps.json


def load_apps():
    try:
        with open(ETC + "/apps.json", encoding="utf-8") as f:
            releases.update({k: v for k, v in json.load(f).items() if k in REPOS})
    except (OSError, ValueError, AttributeError):
        pass


def fetch_apps():
    """Newest stable release of every app, straight from GitHub. A failed try keeps the last known one."""
    proxy = ["-x", f"socks5h://127.0.0.1:{SOCKS}"] if tunnel_servers() else []

    def get(url, *more):
        code, out, _ = run(["curl", "-fsSL", "-m", "25", *proxy, *more, url], timeout=30)
        return "" if code else out
    changed = False
    for repo in REPOS:
        if time.time() - releases.get(repo, {}).get("at", 0) < 6 * 3600 or time.time() - app_tries.get(repo, 0) < 1800:
            continue
        app_tries[repo] = time.time()
        try:
            r = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest"))
            tag, files = str(r["tag_name"]), [str(a["name"]) for a in r["assets"]]
        except (ValueError, KeyError, TypeError):  # the API has an hourly limit per address, the site has none
            tag = get(f"https://github.com/{repo}/releases/latest", "-o", "/dev/null", "-w", "%{url_effective}").rsplit("/", 1)[-1]
            files = re.findall(r"/releases/download/[^/\"]+/([^\"/]+)\"", get(f"https://github.com/{repo}/releases/expanded_assets/{tag}"))
        files = [f for f in files if re.fullmatch(r"[\w.-]+", f)]
        if re.fullmatch(r"v?[\d.]+", tag) and files:
            releases[repo] = {"tag": tag, "files": files, "at": int(time.time())}
            changed = True
    if changed:
        write_file(ETC + "/apps.json", json.dumps(releases))


def app_links(a):
    """{"version", "links": [[label, url]]}. Without a fresh answer from GitHub, its own "latest" page."""
    if "page" in a:
        return {"version": "", "links": [["", a["page"]]]}
    page, r = f"https://github.com/{a['repo']}/releases", releases.get(a["repo"])
    links_ = [[label, f"{page}/download/{r['tag']}/{f}"] for label, rx in a["files"].items()
              for f in r["files"] if re.fullmatch(rx, f)][:len(a["files"])] if r else []
    return {"version": r["tag"].lstrip("v"), "links": links_} if links_ else {"version": "", "links": [["", page + "/latest"]]}


def gigs(b):
    """9.84, 9.5 or 10: two digits, rounded down, so a used plan never looks full."""
    return f"{b * 100 // GB / 100:.2f}".rstrip("0").rstrip(".")


def amount(b):
    return gigs(b) + " GB" if b >= GB else f"{b >> 20} MB"


def days_left(p):
    return max(0, -int((time.time() - p["expires"]) // 86400)) if p["expires"] else None


def sub_url(p):
    """Apps refuse a self-signed address, so a subscription needs a domain with a certificate."""
    return f"{public_url()}/u/{p['token']}/sub" if on_domain() else ""


def subscriptions(p):
    """[(server id, link)] on every domain, Iran first. Each one gives all servers, so one can stand in for another."""
    found = {k: f"{x['view']['pages']}{p['token']}/sub" for k, x in list(peers.items()) if x["view"].get("trusted")}
    if on_domain():
        found[my_id()] = sub_url(p)
    return sorted(found.items(), key=lambda x: (x[0] != "iran", x[0]))


def license_code(p):
    """One code for the Alirewa VPN app: where to ask, and for whom. It opens what the subscription link opens.
    The addresses are only a hint for networks where DNS fails; the app still checks the certificate of the domain."""
    hosts = ",".join(a["host"] + (f"={a['ip']}" if a["ip"] else "") for a in askable(p))
    return "AL1." + base64.urlsafe_b64encode(f"{hosts}/{p['token']}".encode()).decode().rstrip("=") if hosts else ""


def askable(p):
    where = dict(entries())
    return [{"host": urlsplit(u).netloc, "ip": where[k]["host"] if k in where and not where[k]["cdn"] else ""} for k, u in subscriptions(p)]


def app_data(p):
    """What the Alirewa VPN app shows and connects with. "ask" has the addresses too, for networks with broken DNS."""
    where = {k: e for k, e in entries()}
    return {"v": 1, "name": p["name"], "active": allowed(p), "used": used(p), "quota": p["quota"], "expires": p["expires"], "wait": p["wait"],
            "devices": p["devices"], "support": state["label"].get("support", ""), "log": bool(p.get("log")), "time": int(time.time()),
            "ask": askable(p),
            "servers": [{"id": k, "country": "IR" if k == "iran" else where[k].get("country", ""),
                         "links": [{"key": x, "text": t} for x, t in found if x != "wireguard"]} for k, found in all_links(p, True, True)]}


INVITE = {
    "fa": ("لینک اشتراک شما:", "لینک ساب داخلی (بدون فیلترشکن باز می‌شود):", "لینک ساب خارجی (ممکن است بدون فیلترشکن باز نشود):",
           "نام اشتراک: {}", "حجم اشتراک: {}", "{} گیگابایت", "مدت اشتراک: {}", "{} روز", "نامحدود", "پشتیبانی تلگرام: {}"),
    "en": ("Your subscription:", "Link inside Iran (opens without a VPN):", "Link abroad (may need a VPN to open):",
           "Name: {}", "Data: {}", "{} GB", "Time: {}", "{} days", "Unlimited", "Telegram support: {}")}


def invite(p, lang="fa"):
    """The message the admin sends to a new user. Empty while no server has a domain."""
    head, home, abroad, name, data, gb, time_, days, free, help_ = INVITE[lang]
    found, n = subscriptions(p), p["wait"] or days_left(p)
    if not found:
        return ""
    out = [head, ""]
    for key, url in found:
        out += [home if key == "iran" else abroad, url, ""]
    out += [name.format(p["name"]), data.format(gb.format(f"{p['quota'] / GB:.2f}".rstrip("0").rstrip(".")) if p["quota"] else free),
            time_.format(free if n is None else days.format(n))]
    support = state["label"].get("support")
    return "\n".join(out + (["", help_.format(support)] if support else []))


def status_line(p):
    """Name of the first, fake entry of a subscription: what is left, visible in every app."""
    if not allowed(p):
        return "⛔ Ended, ask the admin"
    volume = gigs(p['quota'] - used(p)) + "G" if p["quota"] else "Unlimited"
    n = p["wait"] or days_left(p)
    return f"🌐 {volume}" + ("" if n is None else " | 1 day" if n == 1 else f" | {n} days")  # short: phones show it on one line


def subscription(p):
    out = [f"vless://{'0' * 8}-0000-4000-a000-{'0' * 12}@127.0.0.1:1?encryption=none&security=none&type=tcp"
           f"#{quote(status_line(p), safe='')}"]
    if allowed(p):
        out += [t for _, found in all_links(p, True, True) for k, t in found if k != "wireguard"]
    return "\n".join(out)


def clash(p):
    """The same servers for Clash (mihomo) apps. JSON is valid YAML."""
    proxies, found = [], entries()
    for key, e in offered(found) if allowed(p) else []:
        where = place(key, found)
        host = e["host"] if e["cdn"] or not e["domain"] else e["domain"]
        for x in (x for x in e["on"] if x in PROTOCOLS):  # another server can be newer than this one
            port, _ = PROTOCOLS[x]
            base = {"name": config_name(p, where, NAMES[x]), "server": host, "port": port, "udp": True}
            if x == "reality":
                base.update({"type": "vless", "uuid": p["uuid"], "flow": "xtls-rprx-vision", "network": "tcp", "tls": True,
                             "servername": e["sni"], "client-fingerprint": "chrome",
                             "reality-opts": {"public-key": e["pbk"], "short-id": e["sid"]}})
            elif x == "xhttp":
                base.update({"type": "vless", "server": clean_ips(e)[0], "port": e["port"], "uuid": p["uuid"],
                             "network": "xhttp", "tls": True, "servername": e["domain"], "client-fingerprint": "chrome", "alpn": ["h2"],
                             "xhttp-opts": {"path": web_path(e, x), "host": e["domain"], "mode": "auto"}})
            elif x == "ws":
                base.update({"type": "vless", "server": clean_ips(e)[0], "port": e["port"], "uuid": p["uuid"],
                             "network": "ws", "tls": True, "servername": e["domain"], "client-fingerprint": "chrome",
                             "ws-opts": {"path": e["ws_path"], "headers": {"Host": e["domain"]}}})
            elif x in ("hysteria", "obfs"):
                base.update({"type": "hysteria2", "password": p["uuid"], "sni": "alirewa.local", "alpn": ["h3"],
                             "skip-cert-verify": True, "fingerprint": e["cert"],
                             **({"obfs": "salamander", "obfs-password": obfs_key(e["ss"])} if x == "obfs" else {})})
            elif x == "xreality":
                base.update({"type": "vless", "uuid": p["uuid"], "network": "xhttp", "tls": True, "servername": e["sni"],
                             "client-fingerprint": "chrome", "alpn": ["h2"], "reality-opts": {"public-key": e["pbk"], "short-id": e["sid"]},
                             "xhttp-opts": {"path": x_path(e["sid"]), "mode": "auto"}})
            elif x == "shadowsocks":
                base.update({"type": "ss", "cipher": SS_METHOD, "password": f"{e['ss']}:{p['ss']}"})
            elif e["wg_n"].get(p["id"]):
                base.update({"type": "wireguard", "ip": f"{WG_NET}{e['wg_n'][p['id']]}", "private-key": p["wg_priv"],
                             "public-key": e["wg_pub"], "allowed-ips": ["0.0.0.0/0"], "mtu": 1280})
            else:
                continue
            proxies.append(base)
    names = [x["name"] for x in proxies]
    groups = [{"name": "AlirewaPanel", "type": "select", "proxies": ["Auto", *names]},
              {"name": "Auto", "type": "url-test", "url": "https://www.gstatic.com/generate_204", "interval": 300,
               "proxies": names}] if names else []
    return json.dumps({"mixed-port": 7890, "mode": "rule", "proxies": proxies, "proxy-groups": groups,
                       "rules": ["DOMAIN-SUFFIX,ir,DIRECT", "MATCH,AlirewaPanel"] if names else ["MATCH,DIRECT"]},
                      ensure_ascii=False, indent=1)


WORDS = {
    "fa": {"dir": "rtl", "title": "اتصال", "lead": "این لینک مخصوص شماست؛ لطفاً از به‌اشتراک‌گذاری آن با دیگران خودداری کنید.",
           "other": "English", "otherlang": "en", "device": "دستگاه", "android": "اندروید", "ios": "آیفون",
           "windows": "ویندوز", "mac": "مک", "volume": "حجم باقی‌مانده", "time": "زمان باقی‌مانده", "of": "از {}", "used": "مصرف: {}",
           "nolimit": "نامحدود", "days": "{} روز", "over": "اعتبار اشتراک شما به پایان رسیده است. برای تمدید به مدیر پیام دهید.",
           "apps": "برنامه‌ها", "appsnote": "یکی از برنامه‌ها را نصب کنید و «افزودن» را بزنید. اگر این دکمه وجود نداشت، لینک اشتراک را کپی و در برنامه وارد کنید.",
           "appscopy": "یکی از برنامه‌ها را نصب کنید، «کپی همه» را بزنید و در برنامه از کلیپ‌بورد وارد کنید.",
           "sub": "لینک اشتراک", "app": "افزودن با یک لمس", "appnote": "برنامهٔ اختصاصی ما. ابتدا آن را نصب کنید، سپس «افزودن با یک لمس» را بزنید تا همهٔ سرورها خودکار به برنامه اضافه شوند.", "getfor": "دانلود برای {}", "missing": "{} هنوز روی این دستگاه نصب نیست.", "code": "کپی شناسهٔ اشتراک", "spare": "لینک جایگزین، اگر لینک بالا باز نشد:", "subnote": "همهٔ سرورها را یکجا به برنامه اضافه می‌کند و خودکار به‌روز می‌ماند.", "scan": "با برنامهٔ روی گوشی این کد را اسکن کنید.", "close": "بستن",
           "install": "دانلود", "version": "نسخهٔ {}", "import": "افزودن", "copyall": "کپی همه", "ways": "کانفیگ‌ها به‌صورت جداگانه", "waysnote": "اگر یکی وصل نشد، مورد دیگری را امتحان کنید.", "way": "مسیر",
           "iran": "از طریق ایران", "direct": "مستقیم به {}",
           "file": "دانلود فایل", "copy": "کپی", "qr": "کد QR", "copied": "کپی شد", "copythis": "این متن را کپی کنید",
           "yes": "آنلاین", "no": "آفلاین", "ended": "اشتراک پایان یافته است", "lost": "سرور پاسخ نمی‌دهد", "here": "این دستگاه به وی‌پی‌ان متصل است.", "open": "برای اتصال، برنامهٔ وی‌پی‌ان را باز کنید.",
           "ondevices": "{} دستگاه متصل است.", "onof": "{} از {} دستگاه متصل است.", "recheck": "بررسی دوبارهٔ اتصال", "upto": "تا {} دستگاه", "ping": "پینگ", "pingnote": "زمان پاسخ سرور از همین دستگاه",
           "you": "دستگاه شما", "phone": "گوشی", "computer": "کامپیوتر", "straight": "اتصال مستقیم"},
    "en": {"dir": "ltr", "title": "Connect", "lead": "This link is personal. Please do not share it with others.",
           "other": "فارسی", "otherlang": "fa", "device": "Device", "android": "Android", "ios": "iPhone",
           "windows": "Windows", "mac": "Mac", "volume": "Data left", "time": "Time left", "of": "of {}", "used": "Used: {}",
           "nolimit": "Unlimited", "days": "{} days", "over": "Your plan has ended. Ask the admin to renew it.",
           "apps": "Apps", "appsnote": "Install one and press Import. If it has no such button, copy the subscription link and add it in the app.",
           "appscopy": "Install one, press Copy all, then import from the clipboard in the app.",
           "sub": "Subscription link", "app": "Add with one tap", "appnote": "Our own app. Install it, then press Add with one tap and every server comes in by itself.", "getfor": "Download for {}", "missing": "{} is not installed on this device yet.", "code": "Copy the subscription ID", "spare": "Spare, if the link above does not open:", "subnote": "Adds every server to the app at once and keeps them up to date.", "scan": "Scan this code with the app on your phone.", "close": "Close",
           "install": "Download", "version": "Version {}", "import": "Import", "copyall": "Copy all", "ways": "Configs, one by one", "waysnote": "If one does not connect, try another.", "way": "Route",
           "iran": "Through Iran", "direct": "Direct to {}",
           "file": "Get file", "copy": "Copy", "qr": "QR code", "copied": "Copied", "copythis": "Copy this text",
           "yes": "Online", "no": "Offline", "ended": "Your plan has ended", "lost": "The server does not answer", "here": "This device is connected to the VPN.", "open": "Open your VPN app to connect.",
           "ondevices": "Connected devices: {}", "onof": "Connected devices: {} of {}", "recheck": "Check the connection again", "upto": "up to {} devices", "ping": "Ping", "pingnote": "How fast the server answers this device",
           "you": "Your device", "phone": "Phone", "computer": "Computer", "straight": "Direct connection"},
}


ICONS = {a["icon"] + ".png" for apps in APPS.values() for a in apps}


def status(p, lang, client=""):
    """The moving part of the user page. Sites of Iran bypass the VPN in most apps, so the address of the visitor
    alone says little: an account is online while any of its devices has an open connection."""
    w, fa, servers = WORDS[lang], str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫") if lang == "fa" else {}, entries()
    say = lambda x: str(x).translate(fa)

    def size(b):
        text = say(amount(b))
        return text.replace("GB", "گیگابایت").replace("MB", "مگابایت") if lang == "fa" else text
    try:
        here = network(client)
    except ValueError:
        here = ""
    own = {state["host"], live["exit_ip"], "127.0.0.1"} | {s["ip"] for s in tunnel_servers()}
    own |= {e.get(k) for _, e in servers for k in ("host", "ip6")} | {s.get("ip6") for s in tunnel_servers()}
    nets = {net: d for net, d, ok in device_list(p, all_devices()) if ok}
    way = (nets.get(here) or max(nets.values(), key=lambda d: d[1], default=[0, 0, "", offered(servers)[0][0]]))[3]
    abroad = [k for k, _ in servers if k != "iran"]
    if way == "iran":  # the country that sites see is the one behind the tunnel
        ways = [x for x in live["paths"] if x["ms"] is not None and x["server"] in abroad]
        end = min(ways, key=lambda x: x["ms"])["server"] if ways else (abroad or ["iran"])[0]
    else:
        end = way
    code = dict(servers).get(end, {}).get("country", "")
    left, days = max(0, p["quota"] - used(p)), p["wait"] or days_left(p)
    return {"active": allowed(p), "vpn": bool(nets) or client in own - {"", None},
            "devices": "" if not nets else w["onof"].format(say(len(nets)), say(p["devices"])) if p["devices"] else w["ondevices"].format(say(len(nets))),
            "left": size(left) if p["quota"] else w["nolimit"], "part": round(100 * left / p["quota"]) if p["quota"] else 100,
            "of": w["of"].format(size(p["quota"])) if p["quota"] else w["used"].format(size(used(p))),
            "days": w["nolimit"] if days is None else w["days"].format(say(days)),
            "code": code.lower() if code in COUNTRIES else "", "via": w["iran"] if way == "iran" and end != "iran" else w["straight"],
            "place": place(end, servers, lang == "en") if code in COUNTRIES else {"fa": "سرور خارج", "en": "Foreign server"}[lang]}


def person_page(p, lang):
    w, sub, now = WORDS[lang], sub_url(p), status(p, lang)

    say = lambda x: str(x).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if lang == "fa" else str(x)

    def fact(label, text, more, key, under=""):
        return (f'<div class="stack"><span class="small">{label}</span><strong data-live="{key}">{text}</strong>'
                f'<span class="small"{f' data-live="{under}"' if under else ""}>{more}</span></div>')

    def copy(text, label, style=""):
        return f'<button class="btn{style}" type="button" data-icon="copy" data-copy="{html.escape(text)}">{label}</button>'

    def scan(src, name, text):
        return (f'<button class="btn btn--quiet" type="button" data-icon="qr" data-qr="{p["token"]}/{src}.svg" data-name="{html.escape(name)}" '
                f'data-text="{html.escape(text)}" aria-haspopup="dialog"><span>{w["qr"]}</span></button>')
    with open(WEB + "/person.html", encoding="utf-8") as f:
        page = f.read()
    flag = f'<img class="flag" src="/assets/flags/{now["code"]}.svg" width="56" height="56" alt="">' if now["code"] else '<span data-icon="globe"></span>'
    facts = (fact(w["volume"], now["left"], now["of"], "left", "of") + fact(w["time"], now["days"], w["upto"].format(say(p["devices"])) if p["devices"] else "", "days")
             + (f'<progress max="100" value="{now["part"]}"{' class="low"' if now["part"] <= 10 else ""} aria-label="{w["volume"]}"></progress>' if p["quota"] else ""))
    over = "" if allowed(p) else f'<p class="callout callout--warn">{w["over"]}</p>'
    found, ends = all_links(p, True), dict(entries())
    everything = "\n".join(t for _, items in found for k, t in items if k != "wireguard")
    spare = "".join(f'<p class="small">{w["spare"]}</p><div class="linkbox"><code dir="ltr">{html.escape(u)}</code>{copy(u, w["copy"], " btn--quiet")}</div>'
                    for k, u in subscriptions(p) if k != my_id())
    code = license_code(p)
    gets = "".join(f'<a class="btn" href="{html.escape(app_links(a)["links"][0][1])}" rel="noreferrer" data-icon="download" data-get="{device}">{w["getfor"].format(w[device])}</a>'
                   for device, a in OURS.items())
    ours = (f'<section class="card ours" id="ours"><img src="/assets/icon.svg" width="72" height="72" alt=""><div class="stack"><h2><bdi>Alirewa VPN</bdi></h2><p class="note">{w["appnote"]}</p></div>'
            f'<div class="ours-do"><a class="btn btn--primary" href="alirewa://{code}" data-app="Alirewa VPN" data-icon="plus">{w["app"]}</a>{gets}</div>'
            f'{copy(code, w["code"], " btn--quiet")}</section>') if code else ""
    subscribe = (f'<section class="card sub"><div class="stack"><h2>{w["sub"]}</h2><p class="note">{w["subnote"]}</p></div>'
                 f'<div class="sub-do"><code class="code" dir="ltr">{html.escape(sub)}</code><div class="actions">{copy(sub, w["copy"], "" if code else " btn--primary")}'
                 f'{scan("sub/sub", w["sub"], sub)}</div>{spare}</div><img class="qr" src="{p["token"]}/sub/sub.svg" alt="{w["qr"]}"></section>') if sub else ""
    guides = ""
    for device, apps in APPS.items():
        rows = []
        for a in apps:
            deep = sub and a["add"].format(enc=quote(sub, safe=""), url=sub, name="AlirewaPanel")
            add = f'<a class="btn" href="{html.escape(deep)}" data-app="{a["name"]}" data-icon="plus">{w["import"]}</a>' if deep else ""
            new = app_links(a)
            version_ = f'<span class="small"><bdi dir="ltr">{new["version"]}</bdi></span>' if new["version"] else ""
            get = "".join(f'<a class="ibtn{" ibtn--text" if label else ""}" href="{html.escape(url_)}" rel="noreferrer" title="{w["install"]}" aria-label="{w["install"]} {a["name"]} {label}"'
                          f'{"" if label else " data-icon=download"}>{f"<bdi>{label}</bdi>" if label else ""}</a>' for label, url_ in new["links"])
            rows.append(f'<div class="client"><img class="app-icon" src="/assets/{a["icon"]}.png" width="40" height="40" alt="">'
                        f'<div class="stack"><strong><bdi>{a["name"]}</bdi></strong>{version_}</div>{get}{add}</div>')
        guides += f'<div data-for="{device}"><dt data-icon="{"phone" if device in ("android", "ios") else "computer"}">{w[device]}</dt><dd>{"".join(rows)}</dd></div>'
    tabs, groups = "", ""
    for where, items in found:
        rows = []
        for key, text in items:
            port, net = ends[where]["port"] if key in WEB_KEYS else PROTOCOLS[key][0], PROTOCOLS[key][1].upper()
            file = f'<a class="btn btn--quiet" href="{p["token"]}/{where}/alirewa.conf" data-icon="download" download><span>{w["file"]}</span></a>' if key == "wireguard" else ""
            rows.append(f'<li class="line"><span class="chip" data-icon="{key}"></span><div class="stack"><strong><bdi>{NAMES[key]}</bdi></strong>'
                        f'<span class="small"><bdi dir="ltr">{net} {port}</bdi></span></div><div class="actions">{file}{scan(f"{where}/{key}", NAMES[key], text)}{copy(text, w["copy"])}</div></li>')
        code = ends[where].get("country", "")
        flag = f'<img class="flag" src="/assets/flags/{code.lower()}.svg" width="20" height="20" alt="">' if code in COUNTRIES else ""
        name = place(where, list(ends.items()), lang == "en") if code in COUNTRIES else {"fa": "خارج", "en": "the foreign server"}[lang]
        tabs += f'<button type="button" data-route="{where}">{flag}{w["iran"] if where == "iran" else w["direct"].format(html.escape(name))}</button>'
        groups += f'<ul class="lines"{f" data-from={chr(34)}{where}{chr(34)}" if len(found) > 1 else ""}>{"".join(rows)}</ul>'
    if len(found) > 1:
        groups = f'<div class="tabs" role="group" aria-label="{w["way"]}">{tabs}</div>{groups}'
    values = {**w, "lang": lang, "guides": guides, "configs": groups, "subscribe": ours + subscribe, "facts": facts, "flag": flag, "via": now["via"], "place": now["place"], "over": over,
              "all": copy(everything, w["copyall"], "" if sub else " btn--primary") if everything else "",
              "how": w["appsnote"] if sub else w["appscopy"], "name": html.escape(p["name"])}
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], page)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "web", ""
    protocol_version = "HTTP/1.1"
    timeout = 30

    def handle(self):
        try:
            super().handle()
        except ConnectionError:  # the other side left, for example during a tunnel change
            pass

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="text/plain", extra=()):
        body = body.encode() if isinstance(body, str) else body
        if len(body) > 8000 and state["role"] == "iran" and self.path.startswith("/u/") and abroad(self.client()):
            away = next((e["panel"] for k, e in sorted(state["remotes"].items()) if e.get("domain") and e.get("panel")), "")
            if away:  # the same page on the server abroad; a small answer still gets through, this one would not
                url = urlsplit(away)
                code, body, ctype, extra = 302, b"", "text/plain", [("Location", f"{url.scheme}://{url.netloc}{self.path}")]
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
            if name in ("api/state", "api/live"):
                if not self.session():
                    return self.json(401, {"error": "login"})
                with lock:
                    data = overview() if name == "api/state" else pulse()
                return self.json(200, data)
            if name == "api/token":
                if not self.session():
                    return self.json(401, {"error": "login"})
                if state["role"] != "foreign":
                    return self.json(404, {})
                return self.json(200, {"token": cli("token").strip()})
            if name in ("api/backup", "api/logs"):
                if not self.session():
                    return self.json(401, {"error": "login"})
                if name == "api/logs":
                    lines = []
                    for unit, n in (("alirewa-*", 110), ("caddy", 40)):  # apart, or Caddy crowds out the rest
                        lines += run(["journalctl", "-q", "-u", unit, "-n", str(n), "--no-pager", "-o", "short-iso"])[1].splitlines()
                    return self.json(200, {"text": "\n".join(sorted(lines, key=lambda x: x[:25]))})
                with lock:
                    data = backup()
                return self.reply(200, data, "application/gzip", [("Content-Disposition",
                                  f"attachment; filename=alirewa-{my_id()}-{time.strftime('%Y%m%d')}.tar.gz")])
            m = re.fullmatch(r"api/qr/(\w+)/([\w-]+)/(\w+)\.svg", name)
            if m and self.session():
                p = next((p for p in state["people"] if p["id"] == m.group(1)), None)
                return self.qr(p, m.group(2), m.group(3))
            if name == "index.html":
                return self.asset(name)
        m = re.fullmatch(r"/assets/(flags/([a-z]{2})\.svg)", path)
        if m and m.group(2).upper() in COUNTRIES:
            return self.asset(m.group(1))
        m = re.fullmatch(r"/assets/([a-z0-9]+\.(?:css|js|woff2|png|svg))", path)
        if m:
            return self.asset(m.group(1))
        m = re.fullmatch(r"/u/([\w-]{20,40})(/.*)?", path)
        if m:
            return self.family(m.group(1), m.group(2) or "")
        self.reply(404, "404")

    def asset(self, name):
        if name not in ("index.html", "app.css", "app.js", "icons.js", "theme.js", "person.js", "icon.svg", "vazirmatn.woff2") \
                and name not in ICONS and not name.startswith("flags/"):
            return self.reply(404, "404")
        with open(os.path.join(WEB, name), "rb") as f:
            data = f.read()
        cache = "max-age=31536000, immutable" if name.endswith("woff2") else "max-age=86400" if name.endswith(("png", "svg")) else "no-cache"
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
            lang = "en" if urlsplit(self.path).query == "lang=en" else "fa"  # the people are mostly in Iran
            return self.reply(200, person_page(p, lang), "text/html")
        if rest == "/me":  # the page asks every few seconds: is this account online, and what is left?
            return self.json(200, status(p, "en" if "lang=en" in urlsplit(self.path).query else "fa", self.client()))
        if rest == "/app":
            with lock:
                data = app_data(p)
            return self.json(200, data)
        if rest == "/sub":
            if "text/html" in self.headers.get("Accept", ""):  # opened in a browser: show the page
                return self.reply(302, extra=[("Location", f"/u/{token}")])
            agent = self.headers.get("User-Agent", "")
            kind = parse_qs(urlsplit(self.path).query).get("type", [""])[0]
            info = f"upload=0; download={used(p)}; total={p['quota']}; expire={p['expires']}"
            extra = [("Subscription-Userinfo", info), ("Profile-Update-Interval", "6"),
                     ("Profile-Title", "base64:" + base64.b64encode(b"AlirewaPanel").decode()),
                     ("Profile-Web-Page-Url", f"{public_url()}/u/{token}")]
            if kind == "clash" or (not kind and re.search(r"clash|mihomo|stash", agent, re.I)):
                return self.reply(200, clash(p), "text/yaml", extra)
            return self.reply(200, base64.b64encode(subscription(p).encode()), extra=extra)
        m = re.fullmatch(r"/([\w-]+)/alirewa\.conf", rest)
        text = m and link_text(p, m.group(1), "wireguard")
        if text:
            return self.reply(200, text, "application/octet-stream",
                              [("Content-Disposition", "attachment; filename=alirewa.conf")])
        m = re.fullmatch(r"/([\w-]+)/(\w+)\.svg", rest)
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
        if path in ("/sync", "/rpc") and state["role"] == "foreign" and not self.headers.get("X-Forwarded-For") \
                and 0 < size < 500000:
            return self.peer(path, size)
        if path in (base + "sites/upload", base + "restore"):
            return self.upload(path[len(base):], size)
        # The custom header cannot be sent cross-site without a CORS preflight.
        if not path.startswith(base) or not 0 <= size <= 20000 or self.headers.get("X-Panel") != "1":
            self.close_connection = True
            return self.reply(404, "404")
        try:
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.json(400, {"error": {"fa": "درخواست خوانده نشد.", "en": "Bad request."}})
        name = path[len(base):]
        if name == "login":
            return self.login(body)
        sid = self.session()
        if not sid:
            return self.json(401, {"error": "login"})
        if name == "logout":
            sessions.pop(sid, None)
            return self.json(200, {})
        if name not in ACTIONS:
            return self.json(404, {})
        target = str(body.pop("server", "") or my_id())
        try:
            code, data = dispatch(name, body) if target == my_id() else remote(target, name, body)
        except Fail as e:
            code, data = 400, {"error": e.text}
        if code != 200 or name == "activity":
            return self.json(code, data)
        with lock:
            return self.json(200, overview())

    def upload(self, name, size):
        """A file as the plain request body."""
        self.close_connection = True  # the body may stay unread
        if self.headers.get("X-Panel") != "1" or not self.session():
            return self.json(401, {"error": "login"})
        limit = 100 if name == "sites/upload" else 5
        if not 0 < size <= limit * 10 ** 6:
            return self.json(400, {"error": {"fa": f"فایل باید کمتر از {limit} مگابایت باشد.", "en": f"The file must be under {limit} MB."}})
        try:
            with tempfile.TemporaryFile() as f:
                while size:
                    part = self.rfile.read(min(size, 1 << 16))
                    if not part:
                        return self.json(400, {"error": {"fa": "آپلود کامل نشد. دوباره امتحان کنید.", "en": "The upload stopped halfway. Try again."}})
                    f.write(part)
                    size -= len(part)
                f.seek(0)
                with lock:
                    if name == "restore":
                        restore(f.read())
                    else:
                        upload_site(parse_qs(urlsplit(self.path).query).get("domain", [""])[0], f)
                    return self.json(200, overview())
        except Fail as e:
            self.json(400, {"error": e.text})
        except OSError as e:
            sys.stderr.write(f"upload: {e}\n")
            self.json(500, {"error": {"fa": "فایل ذخیره نشد. ممکن است دیسک پر باشد.", "en": "The file was not saved. The disk may be full."}})

    def peer(self, what, size):
        """Requests from the Iran panel, which arrive through the tunnel only."""
        code, data = 403, {}
        try:
            body = json.loads(self.rfile.read(size))
            want = foreign_file().get("sync", "")
            if want and hmac.compare_digest(str(body.get("secret", "")), want):
                if what == "/sync":
                    data = answer_sync(body)
                else:
                    done, result = dispatch(body["name"], body["body"]) if body["name"] in REMOTE else (404, {})
                    data = {"code": done, "data": result}
                code = 200
        except (ValueError, TypeError, KeyError, AttributeError, Fail) as e:
            sys.stderr.write(f"peer: {e!r}\n")
            code, data = 400, {}
        self.json(code, data)

    def login(self, body):
        ip, now = self.client(), time.time()
        recent = [t for t in failures.get(ip, []) if t > now - 900]
        if len(recent) >= 6:
            return self.json(429, {"error": {"fa": "تعداد تلاش‌های ناموفق زیاد است. ۱۵ دقیقهٔ دیگر امتحان کنید.", "en": "Too many attempts. Try again in 15 minutes."}})
        if len(failures) > 5000:
            failures.clear()
        failures[ip] = recent + [now]  # counted before the slow check, so parallel guesses count too
        good = check_password(str(body.get("password", ""))[:200])
        if not good or str(body.get("user", "")).strip().lower() != state["password"]["user"].lower():
            return self.json(403, {"error": {"fa": "نام کاربری یا رمز اشتباه است.", "en": "Wrong username or password."}})
        failures.pop(ip, None)
        for k in [k for k, t in sessions.items() if t < now]:
            del sessions[k]
        sid = secrets.token_urlsafe(32)
        sessions[sid] = now + 30 * 86400
        self.json(200, {}, [("Set-Cookie", f"s={sid}; Path=/{state['base']}/; Max-Age=2592000; "
                             "HttpOnly; Secure; SameSite=Strict")])


def load_bot():
    global bot
    sys.path.insert(0, WEB)  # the service runs isolated, without its own folder in the path
    import bot as module
    bot = module
    return bot


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "init":
        print(init(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else ""))
        apply_users()
        apply_caddy()
        save()
    elif cmd == "apply":
        load()
        apply_users()
        apply_caddy()
        for x in state["sites"]:  # an update may bring a better ready-made site
            if x["kind"] == "showcase":
                showcase_files(x["domain"], x["name"], x["contact"])
        save()
    elif cmd == "host":
        load()
        print(state["host"])
    elif cmd == "route":
        load()
        print(state["route"]["mode"])
    elif cmd in ("url", "urls"):  # this panel, or the panels of all linked servers
        load()
        check_cert()
        for key, e in entries() if cmd == "urls" else [(my_id(), entry())]:
            print(f"{'Iran:     ' if key == 'iran' else 'Foreign:  '}{e['panel']}" if cmd == "urls" else e["panel"])
    elif cmd == "login":  # new username and password; empty means keep and random
        load()
        new = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else secrets.token_urlsafe(9)
        set_login(sys.argv[2] if len(sys.argv) > 2 else "", new)
        print(f"Username:  {state['password']['user']}\nPassword:  {new}")
    elif cmd == "act":  # act ACTION key=value ... ; only while the panel service is stopped
        load()
        ACTIONS[sys.argv[2]](dict(x.split("=", 1) for x in sys.argv[3:]))
    elif cmd == "scan":
        load()
        act_scan({})
        for x in live["scan"]["ips"]:
            print(f"{x['ip']:<16} {x['ms']} ms")
    elif cmd == "test":
        load()
        check_cert()
        self_test()
        for t in live["test"]["protocols"]:
            print(f"{t['from']}-{t['key']}", "OK" if t["ms"] is not None else "DOWN", t["ms"] or "")
        for t in live["test"]["sites"]:
            print("site", t["key"], "direct=" + str(t["direct"]), "vpn=" + str(t["vpn"]))
    elif cmd == "serve":
        load()
        check_cert()
        load_apps()
        load_visits()
        load_bot().start(sys.modules[__name__])
        for f in (monitor, watch_loop):
            threading.Thread(target=f, daemon=True).start()
        ThreadingHTTPServer.daemon_threads = True
        ThreadingHTTPServer(("127.0.0.1", PANEL), Handler).serve_forever()


if __name__ == "__main__":
    try:
        main()
    except Fail as e:
        sys.exit(str(e))
