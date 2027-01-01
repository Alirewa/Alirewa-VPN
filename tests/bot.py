"""The Telegram bot against a stand-in for Telegram: python tests/bot.py"""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
calls = []


class Telegram(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        method = self.path.rsplit("/", 1)[1]
        body = json.loads(raw) if self.headers["Content-Type"] == "application/json" else {"raw": raw}
        calls.append((method, body))
        bad = "000000:" in self.path
        out = json.dumps({"ok": not bad, "description": "Unauthorized", "result": {"username": "alirewa_test_bot"} if method == "getMe" else {"message_id": 7}}).encode()
        self.send_response(401 if bad else 200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


web = ThreadingHTTPServer(("127.0.0.1", 0), Telegram)
threading.Thread(target=web.serve_forever, daemon=True).start()
os.environ["ALIREWA_TG"] = f"http://127.0.0.1:{web.server_port}"
sys.argv[1:] = ["foreign"]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dev_panel  # noqa: E402  a panel with sample users and a linked Iran server
P = dev_panel.P
import bot as B  # noqa: E402
B.P = P.bot = None
B.P, P.bot = P, B
fails = 0


def check(name, good):
    global fails
    print("PASS " if good else "FAIL ", name)
    fails += not good


def refused(f, *a):
    try:
        f(*a)
    except P.Fail:
        return True


B.run = lambda: None  # the loops are tested in e2e.sh
B.load()
TOKEN = "123456:" + "A" * 35
check("a malformed token is refused", refused(B.setup, "nonsense", "4200"))
check("a token that Telegram refuses is refused", refused(B.setup, "000000:" + "A" * 35, "4200"))
check("an admin id is needed", refused(B.setup, TOKEN, "me"))
check("setup", B.setup(TOKEN, "4200, 4300") == "alirewa_test_bot" and B.conf["admins"] == [4200, 4300])
check("the token file is private", os.name == "nt" or os.stat(B.path()).st_mode & 0o777 == 0o600)
check("an empty answer keeps the token", B.setup("", "") and B.conf["token"] == TOKEN)
check("the panel never shows the token", TOKEN not in json.dumps(P.overview()))


def text(who, t):
    calls.clear()
    B.handle({"update_id": 1, "message": {"chat": {"id": who, "type": "private"}, "from": {"id": who}, "text": t}})
    return calls[-1][1] if calls else None


def press(who, data):
    calls.clear()
    B.handle({"update_id": 1, "callback_query": {"id": "1", "data": data, "from": {"id": who}, "message": {"message_id": 7, "text": "x", "chat": {"id": who, "type": "private"}}}})
    return calls[-1][1] if calls else None


def buttons(m):
    return [b.get("callback_data", b.get("url")) for r in m["reply_markup"]["inline_keyboard"] for b in r]


me = P.state["people"][0]
pid, size = me["id"], len(P.state["people"])
me.update(quota=100 * P.GB, up=0, down=P.GB, start=0, other={}, expires=int(time.time()) + 20 * 86400 + 60, wait=0, period=0, on=True)
check("a stranger is asked for the link", "/u/" in text(7, "/start")["text"])
check("a wrong link is refused", "پیدا نشد" in text(7, "https://x.example.com:2096/u/" + "a" * 24 + "/sub")["text"] and not B.conf["chats"]["7"]["links"])
m = text(7, f"https://de.example.com:2096/u/{me['token']}/sub")
check("the link connects the subscription", me["name"] in m["text"] and pid in B.conf["chats"]["7"]["links"])
check("it is remembered", me["name"] in text(7, "hi")["text"])
check("the subscription link is sent", me["token"] in press(7, f"sub|{pid}")["text"])
other = P.state["people"][1]
check("but not the one of somebody else", other["token"] not in str(press(7, f"sub|{other['id']}")))
for data in ("home", "list|0", f"user|{pid}", f"toggle|{pid}", f"yes|delete|{pid}", "to|direct", f"put|gb|1|{pid}", f"configs|{pid}", "say"):
    m = press(7, data)
    if not (m and me["name"] in m["text"] and "list|0" not in buttons(m)):
        check("a user cannot use the admin button " + data, False)
check("users have no admin buttons that work", me["on"] and me["quota"] == 100 * P.GB and len(P.state["people"]) == size and not B.typed)
calls.clear()
B.handle({"update_id": 1, "message": {"chat": {"id": -5, "type": "group"}, "from": {"id": 4200}, "text": "/start"}})
check("groups are ignored", not calls)
check("the language can change", "left of" in press(7, "lang")["text"])

B.warn()
check("no warning while plenty is left", B.outbox.empty())
me["down"] = 85 * P.GB
B.warn(), B.warn()
check("one warning when data runs low", B.outbox.qsize() == 1 and "15 GB" in B.outbox.get()[1])
me["expires"] = int(time.time()) + 2 * 86400
B.warn()
check("a warning before the last day", "ends in" in B.outbox.get()[1])
me["down"] = 101 * P.GB
B.warn()
check("and when it is used up", "used up" in B.outbox.get()[1])
me.update(down=P.GB, expires=int(time.time()) + 30 * 86400)
B.warn()
me["down"] = 85 * P.GB
B.warn()
check("again after a renewal", B.outbox.qsize() == 1 and B.outbox.get())

m = text(4200, "/start")
check("the admin gets the menu", {"list|0", "new", "servers", "protocols", "route", "test", "say"} <= set(buttons(m)))
check("buttons fit the limit of Telegram", all(len(b.encode()) <= 64 for b in buttons(m) if not b.startswith("https")))
for data in ("list|0", f"user|{pid}", "servers", "protocols", "route", "new", "say", f"set|gb|{pid}", f"set|days|{pid}", f"set|devices|{pid}", f"name|{pid}", f"sure|delete|{pid}", "test", f"activity|{pid}"):
    m = press(4200, data)
    if not (m and m["text"] and "⚠️" not in m["text"][:3] and all(len(b.encode()) <= 64 for b in buttons(m) if not b.startswith("https"))):
        check(f"admin screen {data}: {m and m['text'][:80]}", False)
m = press(4200, f"invite|{pid}")
check("the ready message", f"/u/{me['token']}/sub" in m["text"] and me["name"] in m["text"] and "100" in m["text"])
press(4200, "new")
m = text(4200, "Nima")
nima = P.state["people"][-1]
check("the admin adds a user", nima["name"] == "Nima" and "Nima" in m["text"])
press(4200, f"put|gb|30|{nima['id']}")
press(4200, f"put|days|7|{nima['id']}")
was = nima["expires"]
press(4200, f"monthly|{nima['id']}")
press(4200, f"set|devices|{nima['id']}")
text(4200, "۳")
check("limits are set one at a time", (nima["quota"], nima["expires"], nima["devices"], nima["period"]) == (30 * P.GB, was, 3, 30) and was > time.time() + 6 * 86400)
press(4200, f"set|gb|{nima['id']}")
check("a wrong number is explained", "⚠️" in text(4200, "many")["text"] and nima["quota"] == 30 * P.GB)
press(4200, f"name|{nima['id']}")
text(4200, "Nima <b>")
check("rename, and names are escaped", nima["name"] == "Nima <b>" and "&lt;b&gt;" in press(4200, f"user|{nima['id']}")["text"])
press(4200, f"toggle|{nima['id']}")
check("turn off", not nima["on"])
press(4200, f"sure|delete|{nima['id']}")
check("deleting asks first", nima in P.state["people"])
press(4200, f"yes|delete|{nima['id']}")
check("delete", nima not in P.state["people"])
press(4200, "to|direct")
check("plan B", P.state["route"]["mode"] == "direct")
press(4200, "say")
text(4200, "Maintenance <tonight>")
check("an announcement reaches the connected", B.outbox.qsize() == 1 and "&lt;tonight&gt;" in B.outbox.get()[1])
code, data = P.dispatch("bot/set", {"days": "5", "percent": "10"})
check("warnings can be set in the panel", code == 200 and P.view()["bot"]["days"] == 5)
check("bad values are refused", P.dispatch("bot/set", {"days": "-1"})[0] == 400)
B.load()
check("everything survives a restart", pid in B.conf["chats"]["7"]["links"] and B.conf["warn"]["days"] == 5)
press(7, f"unlink|{pid}")
check("disconnect", not B.conf["chats"]["7"]["links"])
B.off()
B.load()
check("remove the bot", B.view() is None)
print("ALL PASSED" if not fails else f"{fails} FAILED")
sys.exit(bool(fails))
