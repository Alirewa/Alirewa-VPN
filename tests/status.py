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
print("ALL PASSED" if not bad else f"{len(bad)} failed")
raise SystemExit(bool(bad))
