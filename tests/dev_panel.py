"""Panel preview without a server: python tests/dev_panel.py [iran|foreign] , password: preview-only"""
import os, sys, tempfile, json, time, base64
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["ALIREWA_ETC"] = tempfile.mkdtemp()
sys.path.insert(0, root + "/panel")
sys.dont_write_bytecode = True
import panel as P
role = sys.argv[1] if len(sys.argv) > 1 else "iran"
key = lambda: base64.b64encode(os.urandom(32)).decode()
P.xray_keys = lambda kind: (key(), key())
P.apply_users = P.apply_caddy = P.collect_stats = P.probe = P.sync = lambda: None
P.self_test = lambda: time.sleep(1)
P.find_sni = lambda: "www.example.com"
P.require_dns = lambda d: None
P.cli = lambda *a, stdin=None: "AT1." + "x" * 400
P.machine = lambda: {"ram": 31, "disk": 22, "uptime": 400000}
server = {"name": "main", "ip": "203.0.113.5"}
P.tunnel_servers = lambda: [server] if role == "iran" else []
P.ssl.PEM_cert_to_DER_cert = lambda s: b"x"
open(P.ETC + "/users-cert.pem", "w").close()
P.init(role, "198.51.100.7")
P.state["password"] = P.hash_password("preview-only")
P.state["base"] = "dev"
for n, up, seen in (("مامان", 4.2e9, 20), ("بابا", 9e8, 7200), ("Sara", 0, 0)):
    P.add_person(n, apply=False)
    P.state["people"][-1].update(down=int(up), seen=int(time.time()) - seen if seen else 0)
P.state["people"][2]["on"] = False
if role == "iran":
    P.state["remotes"] = {"main": {**P.entry(), "host": "203.0.113.5"}}
    P.live.update(exit_ip="203.0.113.5", checked=int(time.time()), paths=[
        {"tag": "t-main-" + m, "server": "main", "method": m, "ip": "203.0.113.5", "ms": ms}
        for m, ms in (("reality", 92), ("xhttp", 118), ("hysteria", None), ("reverse", 131))])
else:
    P.live.update(linked=["reality", "xhttp"])
P.live["test"].update(at=int(time.time()) - 600, sites=[{"name": n, "direct": False, "vpn": True} for n, _ in P.TEST_SITES],
    protocols=[{"from": k, "title": t, "key": x, "ms": None if (k, x) == ("main", "hysteria") else 90}
               for k, t, e in P.entries() for x in e["on"]])
P.save()
P.qr_svg = lambda t: b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><path d="M1 1h3v3H1zM5 1h3v3H5zM1 5h3v3H1z"/></svg>'
print("http://127.0.0.1:2095/dev/  family page: /u/" + P.state["people"][1]["token"], flush=True)
P.ThreadingHTTPServer(("127.0.0.1", P.PANEL), P.Handler).serve_forever()
