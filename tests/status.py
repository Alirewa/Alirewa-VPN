"""The state at the top of the user page: python tests/status.py"""
import importlib.util
import os
import subprocess
import tempfile
import dev_panel as D
P, me, now = D.P, D.me, lambda client="203.0.113.99", lang="en": D.P.status(D.me, lang, client)


def check(name, ok):
    print("PASS " if ok else "FAIL ", name)
    bad.append(name) if not ok else None


bad, seen = [], dict(P.online[me["id"]])
r = now("5.120.33.18")
check("online although the page was opened around the VPN", r["vpn"] and r["devices"] == "Connected devices: 1 of 2")
check("online from another network too", now()["vpn"])
check("the country behind the tunnel", (r["code"], r["place"], r["via"]) == ("de", "Germany", "Through Iran"))
check("data left", (r["left"], r["of"], r["part"]) == ("26.08 GB", "of 30 GB", 87))
check("Persian digits", now(lang="fa")["left"] == "۲۶٫۰۸ گیگابایت")
P.online[me["id"]] = {}
check("offline without a device", not now()["vpn"] and now()["devices"] == "")
check("through the VPN itself", now("203.0.113.5")["vpn"])
check("an odd address is no error", not now("")["vpn"])
P.online[me["id"]] = {"5.120.33.0/24": [1, 1, "5.120.33.18"]}
check("an old device does not count", not now()["vpn"])
P.online[me["id"]] = seen
me["on"] = False
check("an ended plan is not active", not now()["active"])
me["on"] = True
check("the page has every word filled in", all("{{" not in P.person_page(me, x) for x in ("fa", "en")))

# a reload of the web server that never ends
calls, spec = [], importlib.util.spec_from_file_location("fresh", P.__file__)  # the preview has replaced these functions in P
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)
Q.caddy_config, Q.CADDYFILE = lambda: "", os.path.join(tempfile.mkdtemp(), "Caddyfile")


def stuck(cmd, stdin=None, timeout=60):
    calls.append(cmd[1])
    if cmd[1] == "reload-or-restart":
        raise subprocess.TimeoutExpired(cmd, timeout)
    return 0, "", ""


Q.run = stuck
Q.apply_caddy()
check("a stuck web server is restarted", calls == ["validate", "reload-or-restart", "restart"])

# visitors from abroad on the Iran server
def field(n, data):
    return bytes([n << 3 | 2]) + (bytes([len(data)]) if len(data) < 128 else bytes([len(data) & 127 | 128, len(data) >> 7])) + data


def nets(code, *found):
    return field(1, field(1, code) + b"".join(field(2, field(1, bytes(ip)) + bytes([16, size])) for ip, size in found))


Q.APP = tempfile.mkdtemp()
with open(Q.APP + "/geoip.dat", "wb") as f:
    f.write(nets(b"DE", ([5, 75, 0, 0], 16)) + nets(b"IR", ([5, 120, 0, 0], 16), ([188, 121, 0, 0], 17), ([0x2a] + [1] * 15, 64)))
check("the networks of Iran are read", Q.iran_ranges()[:2] == ["5.120.0.0/16", "188.121.0.0/17"] and len(Q.iran_ranges()) == 3)
check("home and abroad", [Q.abroad(x) for x in ("5.120.255.255", "5.121.0.0", "5.75.1.1", "10.1.2.3", "127.0.0.1", "188.121.125.1", "", "2a01::1")] == [False, True, True, False, False, False, False, True])
policies = Q.for_abroad({"apps": {"http": {"servers": {"a": {"listen": [":2096"], "tls_connection_policies": [{"match": {"sni": ["x.ir"]}}]}, "b": {"listen": [":80"]}}}}})["apps"]["http"]["servers"]
check("HTTP/1.1 only for visitors from abroad", [("remote_ip" in x.get("match", {}), x.get("alpn")) for x in policies["a"]["tls_connection_policies"]] == [(True, None), (True, None), (False, ["http/1.1"]), (False, ["http/1.1"])] and "tls_connection_policies" not in policies["b"])
Q.APP = tempfile.mkdtemp()
Q.iran_nets.clear()
check("without the list nobody is from abroad", not Q.abroad("5.75.1.1"))

e = {**P.entry(), "on": [*P.PROTOCOLS, "from-the-future"]}
new = dict(P.links(me, e, "Germany"))
check("the new ways have links", "obfs=salamander" in new["obfs"] and "type=xhttp" in new["xreality"] and "security=reality" in new["xreality"])
check("a name that every app shows right", P.plain_name("Ava\U0001f90d Germany Shadowsocks") == "Ava-Germany-Shadowsocks" and "%" not in new["shadowsocks"].split("#")[1])
check("the first line is short", P.status_line(me).startswith("\U0001f310 26.08G") and len(P.status_line(me)) < 22)
print("ALL PASSED" if not bad else f"{len(bad)} failed")
raise SystemExit(bool(bad))
