"""Panel preview without servers: python tests/dev_panel.py [iran|foreign] (login: admin / preview-only)"""
import base64, copy, json, os, sys, tempfile, time
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ALIREWA_ETC"] = tempfile.mkdtemp()
os.environ["ALIREWA_ACTIVITY"] = os.environ["ALIREWA_ETC"] + "/activity.json"
sys.path.insert(0, root + "/panel")
sys.dont_write_bytecode = True
import panel as P
role = sys.argv[1] if len(sys.argv) > 1 else "iran"  # or "foreign", or "single"
key = lambda: base64.b64encode(os.urandom(32)).decode()
P.xray_keys = lambda kind: (key(), key())
P.apply_users = P.apply_caddy = P.collect_stats = P.probe = P.keep_relays = P.share = lambda: None
P.self_test = P.act_scan = lambda *a: time.sleep(1)
P.run = lambda *a, **k: (0, "sample log line\n" * 5, "")
P.job_state = lambda unit: ""
P.start_job = lambda *a: None
P.version = lambda: "0.5.0"
P.api = lambda *a, stdin=None: None
P.APP = root
P.SITES = P.ETC + "/sites"
P.find_sni = lambda names=(): (names or ["www.digikala.com"])[0]
P.require_dns = lambda d, cdn=None: False
P.cli = lambda *a, stdin=None: "AT1." + "x" * 400
P.foreign_file = lambda: {"name": "main", "single": single}
P.ssl.PEM_cert_to_DER_cert = lambda s: b"x"
open(P.ETC + "/users-cert.pem", "w").close()
servers = [{"name": "main", "ip": "203.0.113.5"}]
load = {"iran": (12, 41, 38), "foreign": (4, 78, 22)}


def build(r, host):
    P.tunnel_servers = lambda: servers if r == "iran" else []
    P.machine = lambda: dict(zip(("cpu", "ram", "disk"), load[r]), rx=2.4e6, tx=3.1e5, ram_total=2.1e9, disk_total=3.2e10, uptime=4e5)
    P.init(r, host)
    P.state["country"] = {"code": "DE", "host": P.state["host"], "at": int(time.time())}
    P.state["keys"]["sni"] = "www.digikala.com" if r == "iran" else "www.samsung.com"
    P.live.update(exit_ip="", paths=[], linked=None, closed=[])
    if r == "iran":
        P.live.update(exit_ip="203.0.113.5", checked=int(time.time()), paths=[
            {"tag": "t-main-" + m, "server": "main", "method": m, "ip": "203.0.113.5", "ms": ms}
            for m, ms in (("reality", 92), ("xhttp", 118), ("hysteria", None), ("reverse", 131))])
    else:
        P.state.update(domain="de.example.com", cdn=True, clean="104.17.3.9")
        P.live.update(linked=["reality", "xhttp"], closed=[2054], cert=True)
    P.live["scan"] = {"at": 1, "ips": [{"ip": "104.17.3.9", "ms": 61}, {"ip": "172.66.1.20", "ms": 74}]} if r == "iran" else {"at": 0, "ips": []}
    P.state["traffic"] = {"last": [0, 0], "days": {time.strftime("%Y-%m-%d", time.gmtime(time.time() - d * 86400)): [int(2.3e10), int(2.4e10)] for d in range(25)}}
    P.live["test"] = {"running": False, "at": int(time.time()) - 600, "sites": [{"key": k, "direct": r != "iran", "vpn": True} for k, _ in P.TEST_SITES],
                      "protocols": [{"from": P.my_id(), "key": x, "ms": None if x == "hysteria" and r == "iran" else 90} for x in P.entry()["on"]] + ([{"from": "main", "key": x, "ms": 210 if x == "shadowsocks" else None} for x in P.PROTOCOLS] if r == "iran" else [])}


single, role = role == "single", role.replace("single", "foreign")
other = "foreign" if role == "iran" else "iran"
hosts = {"iran": "198.51.100.7", "foreign": "203.0.113.5"}
build(other, hosts[other])
theirs, their_entry, their_id = copy.deepcopy(P.view()), P.entry(), P.my_id()
build(role, hosts[role])
P.state["people"] = []
P.state["domain"], P.live["cert"] = "ir.example.com", True
P.add_person("me", apply=False, quota=30 * P.GB, expires=int(time.time()) + 30 * 86400 - 60)
P.state["people"][0].update(down=int(4.2e9), seen=int(time.time()) - 20)
day = lambda d: int(time.time()) + d * 86400 - 60
P.add_person("سارا", apply=False, quota=50 * P.GB, expires=day(2))
P.state["people"][1].update(down=int(4.66e10), up=int(1.1e9), seen=int(time.time()) - 7200)
P.add_person("Ali", apply=False)
P.state["people"][2]["on"] = False
their_entry["wg_n"] = {p["id"]: p["wg_n"] for p in P.state["people"]}
P.state["remotes"] = {their_id: their_entry}
P.peers[their_id] = {"view": theirs, "at": time.time() + 10 ** 6, "watch": False, "devices": {}}
soon = int(time.time()) + 10 ** 6  # never goes stale in the preview
me, sara = P.state["people"][:2]
P.online.update({me["id"]: {"5.120.33.0/24": [int(time.time()) - 5400, soon, "5.120.33.18"]},
                 sara["id"]: {"2.144.9.0/24": [int(time.time()) - 900, soon, "2.144.9.77"], "37.98.4.0/24": [int(time.time()) - 400, soon, "37.98.4.20"],
                              "91.99.10.0/24": [int(time.time()) - 60, soon, "91.99.10.5"]}})
if single:
    P.state["remotes"] = {}
    P.peers.clear()
P.releases.update({  # a fixed sample, so the preview works offline
    "2dust/v2rayNG": {"tag": "2.3.15", "files": ["v2rayNG_2.3.15_universal.apk"], "at": 0},
    "2dust/v2rayN": {"tag": "7.25.6", "files": ["v2rayN-windows-64.zip", "v2rayN-macos-arm64.dmg", "v2rayN-macos-64.dmg"], "at": 0},
    "hiddify/hiddify-app": {"tag": "v6.4.0", "files": ["Hiddify-Android-universal.apk", "Hiddify-Windows-Setup-x64.exe", "Hiddify-MacOS.dmg"], "at": 0}})
if os.environ.get("ALIREWA_FETCH"):  # real versions from GitHub
    import subprocess
    P.tunnel_servers, keep, P.run = lambda: [], P.tunnel_servers, lambda cmd, **k: (lambda r: (r.returncode, r.stdout, r.stderr))(subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8"))
    P.fetch_apps()
    P.tunnel_servers, P.run = keep, lambda *a, **k: (0, "sample log line\n" * 5, "")
now = int(time.time())
visits = [("www.instagram.com", 212), ("scontent-fra3-1.cdninstagram.com", 340), ("rr3---sn-4g5ednsl.googlevideo.com", 188), ("149.154.167.51", 97), ("www.google.com", 64),
          ("github.com", 41), ("x.com", 22), ("play.googleapis.com", 19), ("a-very-long-name-of-a-content-server.eu-central-1.example-cdn.net", 7), ("example.org", 1)]
P.activity["days"][me["id"]] = {time.strftime("%Y-%m-%d", time.gmtime()): {h: [c, now - i * 400] for i, (h, c) in enumerate(visits)}}
P.activity["last"][me["id"]] = [[now - i * 400, h, 443, "5.120.33.18"] for i, (h, _) in enumerate(visits)]
me["log"] = 1
real_remote, P.remote = P.remote, lambda server, name, body: (200, {"sites": [], "total": 0, "last": []}) if name == "activity" else real_remote(server, name, body)
P.sample.update(cpu=4)
if os.environ.get("ALIREWA_COLD"):  # what the first seconds after a start look like
    P.peers.clear(); P.online.clear()
    P.live.update(checked=0, exit_ip="", paths=[], test={"at": 0, "running": False, "protocols": [], "sites": []})
    P.STARTED += 10 ** 6
P.state["password"] = {**P.hash_password("preview-only"), "user": "admin", "at": 1}
P.state["base"] = "dev"
P.live["dns"] = False
P.state["label"] = {"text": "@Alirewa - {user}", "at": 1}
P.save()
P.qr_svg = lambda t: b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M1 1h3v3H1zM5 1h3v3H5zM1 5h3v3H1z"/></svg>'
if __name__ == "__main__":
    B = P.load_bot()
    B.P = P
    B.load()
    B.conf.update(token="1:x", name="alirewa_sample_bot", admins=[1], chats={"1": {"lang": "fa", "links": {me["id"]: {"data": 0, "time": 0}}}})
    P.peers[their_id]["view"].update(bot=B.view(), trusted=True)
    P.ThreadingHTTPServer(("127.0.0.1", P.PANEL), P.Handler).serve_forever()
