"""Telegram bot of the panel. Runs inside the panel of a server outside Iran.

A user sends their subscription link once. From then on they see what is left, and get a
message before it ends. An admin, known by numeric id, manages the panel with buttons.
"""
import html
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = os.environ.get("ALIREWA_TG", "https://api.telegram.org")
TOKEN_RE = re.compile(r"\d{5,20}:[\w-]{30,60}")
P = None  # the panel module
conf = {}  # token, name, admins, chats {chat: {"lang", "links": {person: {"data", "time"}}}}, warn
guard = threading.RLock()
typed = {}  # admin chat -> what their next message is the answer to
outbox = queue.Queue()
status = {"error": ""}
turn = 0  # goes up when the bot is set or removed; older loops see it and end
PAGE = 10
ONLY = {"gb": [10, 30, 50, 100, 0], "days": [7, 30, 60, 90, 0], "devices": [1, 2, 3, 5, 0]}


class Refused(Exception):
    def __init__(self, code, text, wait=0):
        super().__init__(text)
        self.code, self.wait = code, wait


def path():
    return P.ETC + "/telegram.json"


def load():
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        data = {}
    with guard:
        conf.clear()
        conf.update({"token": "", "name": "", "admins": [], "chats": {}, "warn": {"days": 3, "percent": 20}, **data})


def save():
    with guard:
        P.write_file(path(), json.dumps(conf, ensure_ascii=False))


def call(method, body=None, token=None, timeout=20, photo=None):
    """One request to Telegram. Errors never carry the address, because the token is in it."""
    if photo:
        mark = "alirewa" + os.urandom(12).hex()
        parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in body.items()]
        parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="photo"; filename="qr.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                     + photo + f"\r\n--{mark}--\r\n".encode())
        data, kind = b"".join(parts), "multipart/form-data; boundary=" + mark
    else:
        data, kind = json.dumps(body or {}).encode(), "application/json"
    request = urllib.request.Request(f"{API}/bot{token or conf['token']}/{method}", data, {"Content-Type": kind})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as e:
        try:
            answer = json.load(e)
        except ValueError:
            answer = {}
        raise Refused(e.code, str(answer.get("description", ""))[:200], (answer.get("parameters") or {}).get("retry_after", 0)) from None
    except (OSError, ValueError) as e:
        raise Refused(0, type(e).__name__) from None


def setup(token, admins):
    """An empty token keeps the one that is set."""
    token = token.strip() or conf["token"]
    if not TOKEN_RE.fullmatch(token):
        raise P.Fail("توکن معتبر نیست.", "This is not a bot token. Get one from @BotFather.")
    ids = [int(x) for x in re.split(r"[\s,]+", admins.strip()) if re.fullmatch(r"\d{3,15}", x)] or conf["admins"]
    if not ids:
        raise P.Fail("آیدی عددی مدیر لازم است.", "The numeric Telegram ID of the admin is needed. @userinfobot shows it.")
    try:
        me = call("getMe", token=token)
        call("deleteWebhook", token=token)
    except Refused as e:
        raise P.Fail("تلگرام درخواست را نپذیرفت.", "Telegram refused this token." if e.code in (401, 404) else "Telegram did not answer. Try again.")
    with guard:
        if token != conf["token"]:
            conf["chats"] = {}  # people of another bot cannot be written to
        conf.update(token=token, admins=ids, name=me["username"])
        save()
    run()
    return conf["name"]


def off():
    global turn
    turn += 1
    with guard:
        conf.update(token="", name="", admins=[], chats={})
    try:
        os.unlink(path())
    except FileNotFoundError:
        pass


def view():
    """For the panel. None: this server has no bot."""
    if not conf.get("token"):
        return None
    return {"name": conf["name"], "users": len([1 for c in conf["chats"].values() if c["links"]]), "admins": conf["admins"],
            "error": status["error"], **conf["warn"]}


# ------------------------------------------------------------------ words

def L(lang, fa, en):
    return fa if lang == "fa" else en


def num(lang, value):
    return str(value).translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")) if lang == "fa" else str(value)


def size(lang, b):
    text = num(lang, P.amount(b))
    return text.replace("GB", "گیگابایت").replace("MB", "مگابایت") if lang == "fa" else text


def esc(text):
    return html.escape(str(text), False)


def bar(left, whole):
    n = max(0, min(10, round(10 * left / whole)))
    return "▰" * n + "▱" * (10 - n)


def flag(code):
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code) if re.fullmatch("[A-Z]{2}", code or "") else "🌐"


def place(s, lang):
    return f"{flag(s.get('country'))} {(s.get('place') or ['سرور خارج', 'Foreign'])[lang != 'fa']}"


def button(text, data, style=None):
    out = {"text": text, "url" if data.startswith("https://") else "callback_data": data}
    if style:
        out["style"] = style  # danger, success or primary; older apps ignore it
    return out


def lang_of(chat):
    return conf["chats"].get(str(chat), {}).get("lang", "fa")


def seat(chat):
    return conf["chats"].setdefault(str(chat), {"lang": "fa", "links": {}})


# ---------------------------------------------------------------- sending

def show(chat, text, rows=(), edit=None):
    """Send a message, or change the one whose button was pressed."""
    body = {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": [r for r in rows if r]}}
    if edit:
        try:
            return call("editMessageText", {**body, "message_id": edit})
        except Refused as e:
            if "not modified" in str(e):
                return None
            if e.code != 400:
                raise
    return call("sendMessage", body)


def sender(mine):
    """Notices go out one by one, slower than Telegram's limit."""
    while mine == turn:
        try:
            chat, text = outbox.get(timeout=5)
        except queue.Empty:
            continue
        for _ in range(3):
            try:
                show(int(chat), text)
                break
            except Refused as e:
                if e.code == 403:  # the person stopped the bot
                    with guard:
                        conf["chats"].pop(chat, None)
                        save()
                    break
                if e.code == 400:
                    break
                time.sleep(min(60, e.wait or 5))
        time.sleep(0.05)


def say(text):
    """An announcement to everyone who connected a subscription."""
    with guard:
        chats = [c for c, x in conf["chats"].items() if x["links"]]
    for c in chats:
        outbox.put((c, "📣 <b>" + L(lang_of(c), "اطلاعیه", "Announcement") + "</b>\n\n" + esc(text)))
    return len(chats)


def levels(p):
    """How close to the end: 0 fine, 1 soon, 2 very soon, 3 over."""
    if not p["on"]:
        return 0, 0
    days, percent = conf["warn"]["days"], conf["warn"]["percent"]
    left = 100 * (1 - P.used(p) / p["quota"]) if p["quota"] else 101
    rest = (p["expires"] - time.time()) / 86400 if p["expires"] else 1e9
    return (3 if left <= 0 else 2 if left <= min(5, percent) else 1 if left <= percent else 0,
            3 if rest <= 0 else 2 if rest <= min(1, days) else 1 if rest <= days else 0)


def warn():
    """Tell people before their data or days end. Each step is told once, and again after a renewal."""
    changed = False
    with P.lock, guard:
        people = {p["id"]: p for p in P.state["people"]}
        for chat, c in conf["chats"].items():
            for pid, was in c["links"].items():
                p = people.get(pid)
                if not p:
                    continue
                now, lang, lines = levels(p), c["lang"], []
                if now[0] > was["data"]:
                    lines.append(L(lang, "⛔ حجم اشتراک شما تمام شد.", "⛔ Your data is used up.") if now[0] == 3 else
                                 L(lang, "⚠️ فقط {} از حجم شما باقی مانده است.", "⚠️ Only {} of your data is left.").format(size(lang, p["quota"] - P.used(p))))
                if now[1] > was["time"]:
                    lines.append(L(lang, "⛔ زمان اشتراک شما تمام شد.", "⛔ Your subscription has ended.") if now[1] == 3 else
                                 L(lang, "⚠️ فقط {} روز از اشتراک شما باقی مانده است.", "⚠️ Your subscription ends in {} days.").format(num(lang, P.days_left(p))))
                if lines:
                    outbox.put((chat, f"<b>{esc(p['name'])}</b>\n" + "\n".join(lines) + "\n" + L(lang, "برای تمدید به مدیر پیام دهید.", "Ask the admin to renew it.")))
                if now != (was["data"], was["time"]):
                    was["data"], was["time"] = now
                    changed = True
        if changed:
            save()


# ------------------------------------------------------------------ users

def find(pid):
    return next((p for p in P.state["people"] if p["id"] == pid), None)


def about(p, lang, admin=False):
    """What is left of one subscription."""
    devices = [d for _, d, ok in P.device_list(p, P.all_devices()) if ok]
    state = L(lang, "⚪️ خاموش", "⚪️ Off") if not p["on"] else L(lang, "⛔ تمام شده", "⛔ Ended") if not P.allowed(p) else \
        L(lang, "🟢 متصل", "🟢 Online") if devices else L(lang, "✅ فعال", "✅ Active")
    out = [f"👤 <b>{esc(p['name'])}</b>", state, ""]
    if p["quota"]:
        left = max(0, p["quota"] - P.used(p))
        out += [L(lang, "📦 حجم: <b>{}</b> مانده از {}", "📦 Data: <b>{}</b> left of {}").format(size(lang, left), size(lang, p["quota"])), bar(left, p["quota"])]
        if p["period"]:
            out.append(L(lang, "🔁 هر ۳۰ روز از نو شروع می‌شود", "🔁 Starts again every 30 days"))
    else:
        out.append(L(lang, "📦 حجم: <b>نامحدود</b>، مصرف {}", "📦 Data: <b>unlimited</b>, used {}").format(size(lang, P.used(p))))
    if p["wait"]:
        out.append(L(lang, "⏳ زمان: {} روز از اولین اتصال", "⏳ Time: {} days from the first connection").format(num(lang, p["wait"])))
    elif p["expires"]:
        out.append(L(lang, "⏳ زمان: <b>{} روز</b> مانده", "⏳ Time: <b>{} days</b> left").format(num(lang, P.days_left(p))))
    else:
        out.append(L(lang, "⏳ زمان: <b>نامحدود</b>", "⏳ Time: <b>unlimited</b>"))
    out.append(L(lang, "📱 دستگاه: {}", "📱 Devices: {}").format(num(lang, len(devices)) + (L(lang, " از ", " of ") + num(lang, p["devices"]) if p["devices"] else "")))
    if admin:
        out += [f"     <code>{esc('WireGuard' if d[2].startswith(P.WG_NET) else d[2])}</code>" for d in devices]
    if p["log"]:
        out.append(L(lang, "👁 ثبت فعالیت روشن است", "👁 Activity is recorded"))
    return "\n".join(out)


def mine(chat, lang):
    """The screen of a normal user."""
    with P.lock:
        people = [p for p in (find(x) for x in seat(chat)["links"]) if p]
        if not people:
            return (L(lang, "سلام 👋\nلینک اشتراک خود را همین‌جا بفرستید تا همیشه حجم و زمان باقی‌مانده را ببینید.\n\nلینک را از مدیر دریافت کرده‌اید و به این شکل است:\n<code>https://.../u/.../sub</code>",
                      "Hello 👋\nSend your subscription link here, and you will always see how much data and time is left.\n\nThe admin gave you the link. It looks like this:\n<code>https://.../u/.../sub</code>"),
                    [[button(L(lang, "🌐 English", "🌐 فارسی"), "lang")]])
        text = "\n\n".join(about(p, lang) for p in people)
        many, rows = len(people) > 1, []
        for p in people:
            name = f" {p['name']}"[:24] if many else ""
            page = next((u[:-4] for _, u in P.subscriptions(p)), "")
            rows += [[button(L(lang, "🔗 لینک اشتراک", "🔗 Subscription link") + name, f"sub|{p['id']}", "primary"), button(L(lang, "🔳 کد QR", "🔳 QR code") + name, f"qr|{p['id']}")],
                     [button(L(lang, "📄 صفحهٔ من", "📄 My page") + name, page)] if page else [],
                     [button(L(lang, "✖️ جدا کردن", "✖️ Disconnect") + name, f"unlink|{p['id']}")] if many else []]
        rows.append([button(L(lang, "🔄 تازه‌سازی", "🔄 Refresh"), "me"), button(L(lang, "🌐 English", "🌐 فارسی"), "lang")])
        if not many:
            rows.append([button(L(lang, "✖️ جدا کردن اشتراک", "✖️ Disconnect"), f"unlink|{people[0]['id']}")])
    return text, rows


def connect(chat, token, lang):
    import hmac
    with P.lock, guard:
        p = next((p for p in P.state["people"] if hmac.compare_digest(p["token"], token)), None)
        if not p:
            return L(lang, "این لینک پیدا نشد. لینک کامل را از مدیر بگیرید و دوباره بفرستید.", "This link was not found. Get the whole link from the admin and send it again."), []
        links = seat(chat)["links"]
        if p["id"] not in links and len(links) >= 10:
            return L(lang, "حداکثر ۱۰ اشتراک را می‌توان وصل کرد.", "At most 10 subscriptions can be connected."), []
        data, days = levels(p)
        links[p["id"]] = {"data": data, "time": days}
        save()
    return mine(chat, lang)


def sub_text(p, lang):
    found = P.subscriptions(p)
    if not found:
        return L(lang, "این سرور هنوز دامنه ندارد و لینک اشتراک ندارد.", "No domain is connected, so there is no subscription link.")
    out = [L(lang, "🔗 <b>لینک اشتراک</b>\nبرای کپی، روی آن بزنید.", "🔗 <b>Subscription link</b>\nTap it to copy."), f"<code>{esc(found[0][1])}</code>"]
    if found[1:]:
        out += [L(lang, "لینک جایگزین، اگر لینک بالا باز نشد:", "Spare, if the first does not open:")] + [f"<code>{esc(u)}</code>" for _, u in found[1:]]
    return "\n\n".join(out)


def qr(chat, text, caption):
    done = subprocess.run(["qrencode", "-t", "PNG", "-s", "8", "-m", "3", "-l", "M", "-o", "-"], input=text.encode(), capture_output=True, timeout=10)
    if done.returncode == 0:
        call("sendPhoto", {"chat_id": chat, "caption": caption}, photo=done.stdout)


# ------------------------------------------------------------------ admin

def do(name, server="", /, **body):
    """The same action that a button of the panel runs. Returns its answer, or raises Fail."""
    code, data = P.dispatch(name, body) if server in ("", P.my_id()) else P.remote(server, name, body)
    if code != 200:
        text = data.get("error") or {"fa": "انجام نشد.", "en": "It failed."}
        raise P.Fail(text["fa"], text["en"])
    return data


def servers():
    with P.lock:
        return P.overview()["servers"]


def back(lang, where="home"):
    return [button(L(lang, "⬅️ برگشت", "⬅️ Back"), where)]


def home(lang):
    found = servers()
    with P.lock:
        people = list(P.state["people"])
        on = len([1 for p in people if any(ok for *_, ok in P.device_list(p, P.all_devices()))])
        route = P.state["route"]["mode"]
    lines = ["<b>AlirewaPanel</b>", "", L(lang, "🟢 <b>{}</b> نفر وصل از {} کاربر", "🟢 <b>{}</b> online of {} users").format(num(lang, on), num(lang, len(people)))]
    for s in found:
        m = s.get("machine") or {}
        lines.append(f"{place(s, lang)}  " + ((f"CPU {num(lang, m['cpu'])}٪  RAM {num(lang, m['ram'])}٪" if lang == "fa" else f"CPU {m['cpu']}%  RAM {m['ram']}%")
                     if s["online"] and m else L(lang, "در دسترس نیست", "not reachable")))
    if len(found) > 1:
        lines.append(L(lang, "🛣 مسیر کاربران: ", "🛣 Route: ") + ROUTE[route][lang != "fa"])
    return "\n".join(lines), [
        [button(L(lang, "👥 کاربران", "👥 Users"), "list|0", "primary"), button(L(lang, "➕ کاربر جدید", "➕ New user"), "new", "success")],
        [button(L(lang, "🖥 سرورها", "🖥 Servers"), "servers"), button(L(lang, "🔌 پروتکل‌ها", "🔌 Protocols"), "protocols")],
        [button(L(lang, "🛣 مسیر و تانل", "🛣 Route and tunnel"), "route"), button(L(lang, "🧪 تست", "🧪 Test"), "test")],
        [button(L(lang, "📣 اطلاعیه", "📣 Announcement"), "say"), button(L(lang, "🔄 تازه‌سازی", "🔄 Refresh"), "home")],
        [button(L(lang, "🌍 باز کردن پنل ", "🌍 Panel ") + place(s, lang), s["panel"]) for s in found if s.get("trusted")],
        [button(L(lang, "🌐 English", "🌐 فارسی"), "lang")]]


ROUTE = {"both": ("هر دو", "both"), "iran": ("از ایران", "through Iran"), "direct": ("مستقیم", "direct")}


def users(lang, page):
    with P.lock:
        found = P.all_devices()
        people = sorted(((0 if any(ok for *_, ok in P.device_list(p, found)) else 1 if P.allowed(p) else 2, p["name"], p["id"]) for p in P.state["people"]))
    pages = max(1, -(-len(people) // PAGE))
    page = max(0, min(page, pages - 1))
    cells = [button(f"{'🟢✅⛔'[k]} {name}"[:40], f"user|{pid}") for k, name, pid in people[page * PAGE:(page + 1) * PAGE]]
    rows = [cells[i:i + 2] for i in range(0, len(cells), 2)]
    if pages > 1:
        rows.append([button("◀️", f"list|{page - 1}"), button(f"{num(lang, page + 1)} / {num(lang, pages)}", f"list|{page}"), button("▶️", f"list|{page + 1}")])
    rows += [[button(L(lang, "➕ کاربر جدید", "➕ New user"), "new", "success")], back(lang)]
    return L(lang, "👥 <b>کاربران</b>\n🟢 وصل  ✅ فعال  ⛔ خاموش یا تمام‌شده", "👥 <b>Users</b>\n🟢 online  ✅ active  ⛔ off or ended"), rows


def card(lang, pid):
    with P.lock:
        p = find(pid)
        if not p:
            return users(lang, 0)
        text = about(p, lang, True)
        return text, [
            [button(L(lang, "📦 حجم", "📦 Data"), f"set|gb|{pid}"), button(L(lang, "⏳ روز", "⏳ Days"), f"set|days|{pid}"), button(L(lang, "📱 دستگاه", "📱 Devices"), f"set|devices|{pid}")],
            [button(L(lang, "🔗 لینک اشتراک", "🔗 Subscription"), f"sub|{pid}", "primary"), button(L(lang, "🔳 کد QR", "🔳 QR code"), f"qr|{pid}")],
            [button(L(lang, "✉️ پیام آماده برای کاربر", "✉️ Ready message for the user"), f"invite|{pid}")],
            [button(L(lang, "🧩 کانفیگ‌ها", "🧩 Configs"), f"configs|{pid}"), button(L(lang, "👁 فعالیت", "👁 Activity"), f"activity|{pid}")],
            [button(L(lang, "✏️ تغییر اسم", "✏️ Rename"), f"name|{pid}"), button(L(lang, "♻️ صفر کردن مصرف", "♻️ Reset usage"), f"sure|reset|{pid}")],
            [button(L(lang, "⏸ خاموش کردن", "⏸ Turn off") if p["on"] else L(lang, "▶️ روشن کردن", "▶️ Turn on"), f"toggle|{pid}", None if p["on"] else "success"),
             button(L(lang, "🗑 حذف", "🗑 Delete"), f"sure|delete|{pid}", "danger")],
            [button(L(lang, "🔄 تازه‌سازی", "🔄 Refresh"), f"user|{pid}"), *back(lang, "list|0")]]


ASK = {"gb": ("حجم جدید به گیگابایت؟ یکی را انتخاب کنید یا عدد بفرستید.", "New data in GB? Press one or send a number."),
       "days": ("چند روز از امروز؟ یکی را انتخاب کنید یا عدد بفرستید.", "How many days from now? Press one or send a number."),
       "devices": ("چند دستگاه هم‌زمان؟ یکی را انتخاب کنید یا عدد بفرستید.", "How many devices at once? Press one or send a number."),
       "name": ("اسم جدید را بفرستید.", "Send the new name."), "new": ("اسم کاربر جدید را بفرستید.", "Send the name of the new user."),
       "say": ("متن اطلاعیه را بفرستید. این متن برای همهٔ کسانی ارسال می‌شود که اشتراک خود را به ربات وصل کرده‌اند.", "Send the text. It goes to everyone who connected a subscription to the bot.")}


def question(chat, lang, key, pid=""):
    typed[chat] = (key, pid)
    rows = []
    if key in ONLY:
        rows = [[button("∞" if not v else num(lang, v), f"put|{key}|{v}|{pid}") for v in ONLY[key]]]
        if key == "gb":
            rows.append([button(L(lang, "🔁 شروع دوباره هر ۳۰ روز: روشن یا خاموش", "🔁 Renew every 30 days: on or off"), f"monthly|{pid}")])
    return L(lang, *ASK[key]), [*rows, back(lang, f"user|{pid}" if pid else "home")]


def put(key, value, pid, monthly=None):
    """Change one limit and leave the others as they are."""
    with P.lock:
        p = find(pid) or {}
        monthly = bool(p.get("period")) if monthly is None else monthly
    do("people/edit", id=pid, only=key, **{key: value}, **({"monthly": "1"} if monthly else {}))


def server_page(lang):
    out, rows = [L(lang, "🖥 <b>سرورها</b>", "🖥 <b>Servers</b>")], []
    for s in servers():
        out += ["", f"<b>{place(s, lang)}</b>  <code>{esc(s['host'])}</code>"]
        m = s.get("machine") or {}
        if not s["online"] or not m:
            out.append(L(lang, "⛔ در دسترس نیست", "⛔ Not reachable"))
            continue
        out.append(L(lang, "پردازنده {}٪، رم {}٪، دیسک {}٪", "CPU {}%, RAM {}%, disk {}%").format(*(num(lang, m[k]) for k in ("cpu", "ram", "disk"))))
        month = (s.get("traffic") or {}).get("month")
        if month and month["free"]:
            out.append(L(lang, "دریافت این ماه: {} از {} رایگان", "Received this month: {} of {} free").format(size(lang, month["in"]), size(lang, month["free"] * P.GB)))
        out.append(L(lang, "نسخه ", "Version ") + esc(s["version"]))
        rows.append([button(L(lang, "🔁 راه‌اندازی مجدد ", "🔁 Restart ") + place(s, lang), f"sure|restart|{s['id']}"),
                     button(L(lang, "⬆️ به‌روزرسانی", "⬆️ Update"), f"sure|update|{s['id']}")])
    return "\n".join(out), [*rows, [button(L(lang, "🔄 تازه‌سازی", "🔄 Refresh"), "servers"), *back(lang)]]


def protocol_page(lang):
    rows = []
    for s in servers():
        if s["online"] and s.get("protocols"):
            cells = [button(f"{'✅' if v['on'] else '⚪️'} {P.NAMES[k]}", f"protocol|{k}|{s['id']}") for k, v in s["protocols"].items()]
            rows += [[button(place(s, lang), "protocols")], *(cells[i:i + 2] for i in range(0, len(cells), 2))]
    return L(lang, "🔌 <b>پروتکل‌ها</b>\nبا زدن هر کدام روشن یا خاموش می‌شود. کاربران آن چند ثانیه قطع و وصل می‌شوند.",
             "🔌 <b>Protocols</b>\nPress one to turn it on or off. Its users reconnect in a few seconds."), [*rows, back(lang)]


def route_page(lang):
    found = servers()
    with P.lock:
        mode = P.state["route"]["mode"]
    rows = [[button(("✅ " if k == mode else "") + v[lang != "fa"], f"to|{k}") for k, v in ROUTE.items()]] if len(found) > 1 else []
    out = [L(lang, "🛣 <b>کاربران از کدام مسیر وصل شوند؟</b>", "🛣 <b>How do users connect?</b>"),
           L(lang, "«مستقیم» ترافیک سرور ایران را مصرف نمی‌کند.", "“direct” uses no traffic of the Iran server.")]
    iran = next((s for s in found if s["id"] == "iran" and s["online"]), None)
    if iran:
        t = iran["tunnel"]
        out += ["", L(lang, "🚇 <b>مسیرهای تانل</b>", "🚇 <b>Tunnel paths</b>")]
        out += [f"{'🟢' if x['ms'] else '🔴'} <code>{esc(x['tag'][2:])}</code>" + (f"  {num(lang, x['ms'])} ms" if x["ms"] else "") for x in t["paths"]]
        paths = [button(("📌 " if t["mode"] == x["tag"] else "") + x["tag"][2:], f"use|{x['tag']}") for x in t["paths"] if x["ms"]]
        rows += [[button(("✅ " if t["mode"] == "auto" else "") + L(lang, "انتخاب خودکار مسیر", "Automatic path"), "use|auto")], *(paths[i:i + 2] for i in range(0, len(paths), 2))]
    return "\n".join(out), [*rows, back(lang)]


def test_page(lang):
    out = [L(lang, "🧪 <b>نتیجهٔ تست</b>", "🧪 <b>Test</b>")]
    names = {s["id"]: place(s, lang) for s in servers()}
    for s in servers():
        t = s.get("test")
        if s["online"] and t and t["at"]:
            out += ["", f"<b>{names[s['id']]}</b>"]
            out += [f"{'✅' if x['ms'] is not None else '❌'} {names.get(x['from'], x['from'])} {P.NAMES[x['key']]}" + (f"  {num(lang, x['ms'])} ms" if x["ms"] is not None else "") for x in t["protocols"]]
            out.append("  ".join(f"{'✅' if x['vpn'] else '❌'} {x['key']}" for x in t["sites"]))
    return "\n".join(out), [[button(L(lang, "🧪 تست دوباره", "🧪 Test again"), "test"), *back(lang)]]


def activity_page(lang, pid):
    sites, last = {}, []
    for s in servers():
        if s["online"]:
            try:
                data = do("activity", s["id"], id=pid)
            except P.Fail:
                continue
            last += data["last"]
            for x in data["sites"]:
                sites[x[0]] = sites.get(x[0], 0) + x[1]
    with P.lock:
        p = find(pid)
        if not p:
            return users(lang, 0)
        on, name = p["log"], p["name"]
    out = [L(lang, "👁 <b>فعالیت {}</b>", "👁 <b>Activity of {}</b>").format(esc(name))]
    if sites:
        out += ["", L(lang, "<b>پربازدیدترین‌ها</b>", "<b>Most opened</b>"), *(f"{num(lang, c)} × <code>{esc(k)}</code>" for k, c in sorted(sites.items(), key=lambda x: -x[1])[:20])]
        out += ["", L(lang, "<b>آخرین‌ها</b>", "<b>Latest</b>"), *(f"<code>{esc(x[1])}</code>" for x in sorted(last, reverse=True)[:10])]
    else:
        out.append(L(lang, "هنوز چیزی ثبت نشده است.", "Nothing is recorded yet.") if on else L(lang, "ثبت فعالیت خاموش است.", "Recording is off."))
    out += ["", L(lang, "صفحهٔ کاربر این موضوع را نشان نمی‌دهد؛ بهتر است خودتان به کاربر اطلاع دهید.", "The page of the user does not mention it, so it is better to tell the user.")]
    return "\n".join(out), [[button(L(lang, "⏹ خاموش کردن ثبت", "⏹ Stop recording") if on else L(lang, "⏺ روشن کردن ثبت", "⏺ Start recording"), f"log|{pid}")],
                            [button(L(lang, "🔄 تازه‌سازی", "🔄 Refresh"), f"activity|{pid}"), *back(lang, f"user|{pid}")]]


def configs(chat, lang, pid):
    with P.lock:
        p = find(pid)
        found = P.all_links(p) if p else []
        names = dict(P.entries())
    for where, items in found:
        head = f"{flag(names[where].get('country'))} <b>{L(lang, 'از طریق ایران', 'Through Iran') if where == 'iran' else L(lang, 'مستقیم', 'Direct')}</b>"
        for k, text in items:
            if k != "wireguard":
                show(chat, f"{head}  {P.NAMES[k]}\n<code>{esc(text)}</code>")


SURE = {"delete": ("این کاربر حذف شود؟ لینک‌های آن دیگر کار نمی‌کنند و این کار قابل بازگشت نیست.", "Delete this user? The links stop working and this cannot be undone."),
        "reset": ("مصرف این کاربر صفر شود؟", "Set the usage of this user to zero?"),
        "restart": ("این سرور دوباره راه‌اندازی شود؟ کاربران چند ثانیه قطع می‌شوند.", "Restart this server? Users are cut off for a few seconds."),
        "update": ("این سرور به آخرین نسخه به‌روز شود؟ یکی دو دقیقه طول می‌کشد.", "Update this server to the newest version? It takes a minute or two.")}


def admin(chat, lang, what, a, edit):
    """One pressed button. Returns the next screen, or None when a message was sent instead."""
    typed.pop(chat, None)
    if what == "list":
        return users(lang, int(a[0]))
    if what == "user":
        return card(lang, a[0])
    if what == "new":
        return question(chat, lang, "new")
    if what == "say":
        return question(chat, lang, "say")
    if what == "name":
        return question(chat, lang, "name", a[0])
    if what == "set" and a[0] in ONLY:
        return question(chat, lang, a[0], a[1])
    if what == "put" and a[0] in ONLY:
        put(a[0], a[1], a[2])
        return card(lang, a[2])
    if what == "monthly":
        with P.lock:
            p = find(a[0])
            if not p or not p["quota"]:
                raise P.Fail("ابتدا برای این کاربر حجم تعیین کنید.", "Set a data limit first.")
            gb, on = p["quota"] / P.GB, not p["period"]
        put("gb", gb, a[0], on)
        return card(lang, a[0])
    if what == "toggle":
        do("people/toggle", id=a[0])
        return card(lang, a[0])
    if what == "log":
        do("people/log", id=a[0])
        return activity_page(lang, a[0])
    if what == "activity":
        return activity_page(lang, a[0])
    if what == "invite":  # a message of its own, without buttons, ready to be forwarded
        with P.lock:
            p = find(a[0])
            text = P.invite(p, lang) if p else ""
        show(chat, esc(text) or sub_text(p, lang) if p else L(lang, "این کاربر دیگر وجود ندارد.", "This user is gone."))
        return None
    if what == "configs":
        return configs(chat, lang, a[0])
    if what == "sure" and a[0] in SURE:
        return L(lang, *SURE[a[0]]), [[button(L(lang, "بله", "Yes"), f"yes|{a[0]}|{a[1]}", "danger"), button(L(lang, "نه", "No"), f"user|{a[1]}" if a[0] in ("delete", "reset") else "servers")]]
    if what == "yes":
        if a[0] == "delete":
            do("people/delete", id=a[1])
            return users(lang, 0)
        if a[0] == "reset":
            do("people/edit", id=a[1], reset=1)
            return card(lang, a[1])
        do("service", a[1], do=a[0])
        return L(lang, "⏳ شروع شد. ربات ممکن است یکی دو دقیقه پاسخ ندهد.", "⏳ Started. The bot may be away for a minute or two."), [back(lang)]
    if what == "servers":
        return server_page(lang)
    if what == "protocols":
        return protocol_page(lang)
    if what == "protocol":
        do("protocol", a[1], key=a[0])
        time.sleep(1)
        return protocol_page(lang)
    if what == "route":
        return route_page(lang)
    if what == "to":
        do("route", mode=a[0])
        return route_page(lang)
    if what == "use":
        do("tunnel/use", "iran", path=a[0])
        time.sleep(3)
        return route_page(lang)
    if what == "test":
        show(chat, L(lang, "🧪 در حال تست. حدود نیم دقیقه طول می‌کشد.", "🧪 Testing. This takes about half a minute."), edit=edit)
        with ThreadPoolExecutor(4) as x:
            for job in [x.submit(do, "test", s["id"]) for s in servers() if s["online"]]:
                try:
                    job.result()
                except P.Fail:
                    pass
        time.sleep(3)
        return test_page(lang)
    return home(lang)


def answer(chat, lang, text):
    """What the admin typed after a question."""
    key, pid = typed.pop(chat)
    if key == "new":
        do("people/add", name=text)
        with P.lock:
            pid = P.state["people"][-1]["id"]
        return card(lang, pid)
    if key == "name":
        do("people/edit", id=pid, only="name", name=text)
        return card(lang, pid)
    if key == "say":
        do("bot/say", text=text)
        return L(lang, "✅ برای {} نفر ارسال می‌شود.", "✅ On its way to {} people.").format(num(lang, view()["users"])), [back(lang)]
    put(key, "".join(str(int(c)) if c.isdecimal() else c for c in text.strip()).replace("٫", "."), pid)
    return card(lang, pid)


# ---------------------------------------------------------------- updates

def handle(u):
    press, edit = u.get("callback_query"), None
    m = press.get("message") if press else u.get("message")
    if not m or m.get("chat", {}).get("type") != "private":
        return
    chat, text = m["chat"]["id"], (press.get("data") if press else m.get("text")) or ""
    boss, lang = (press or m)["from"]["id"] in conf["admins"], lang_of(chat)
    if press:
        edit = m["message_id"] if "text" in m else None
        try:
            call("answerCallbackQuery", {"callback_query_id": press["id"]})
        except Refused:
            pass  # too old, the button still works
    try:
        out = act(chat, text, bool(press), boss, lang, edit)
    except P.Fail as e:
        out = "⚠️ " + esc(e.text[lang]), [back(lang)] if boss else []
        edit = None
    if out:
        show(chat, *out, edit=edit)


def act(chat, text, press, boss, lang, edit):
    if press:
        what, *a = text.split("|")
        if what == "lang":
            with guard:
                seat(chat)["lang"] = lang = "en" if lang == "fa" else "fa"
                save()
            return home(lang) if boss else mine(chat, lang)
        if what == "unlink":
            with guard:
                seat(chat)["links"].pop(a[0], None)
                save()
            return mine(chat, lang)
        if what in ("sub", "qr") and (boss or a[0] in seat(chat)["links"]):
            with P.lock:
                p = find(a[0])
            if not p:
                return home(lang) if boss else mine(chat, lang)
            found = P.subscriptions(p)
            if what == "sub" or not found:
                show(chat, sub_text(p, lang))
            else:
                qr(chat, found[0][1], L(lang, "با برنامهٔ روی گوشی آن را اسکن کنید.", "Scan it with the app on your phone."))
            return None
        if what == "me" or not boss:
            return mine(chat, lang)
        return admin(chat, lang, what, a, edit)
    link = re.search(r"/u/([\w-]{20,40})", text) or re.fullmatch(r"\s*([\w-]{24})\s*", text)
    if text.startswith("/"):
        typed.pop(chat, None)
        return home(lang) if boss and text != "/me" else mine(chat, lang)
    if link and (chat not in typed or "/u/" in text):
        return connect(chat, link[1], lang)
    if boss and chat in typed:
        return answer(chat, lang, text)
    return home(lang) if boss else mine(chat, lang)


def safe(u):
    try:
        handle(u)
    except Exception as e:  # one bad message must not stop the bot
        sys.stderr.write(f"bot: {type(e).__name__} {e if isinstance(e, Refused) else ''}\n")


def poll(mine):
    offset, pool, ready = 0, ThreadPoolExecutor(4), False
    while mine == turn:
        try:
            if not ready:
                call("setMyCommands", {"commands": [{"command": "start", "description": "شروع | Start"}, {"command": "me", "description": "اشتراک من | My subscription"}]})
                ready = True
            found = call("getUpdates", {"offset": offset, "timeout": 50, "allowed_updates": ["message", "callback_query"]}, timeout=65)
            status["error"] = ""
        except Refused as e:
            if mine != turn:
                return
            status["error"] = "token" if e.code in (401, 404) else "busy" if e.code == 409 else "offline"
            time.sleep(60 if e.code in (401, 404) else 5)
            continue
        for u in found if mine == turn else ():
            offset = u["update_id"] + 1
            pool.submit(safe, u)


def watch(mine):
    while mine == turn:
        time.sleep(60)
        try:
            warn()
        except Exception as e:
            sys.stderr.write(f"bot warn: {e!r}\n")


def start(panel):
    global P
    P = panel
    load()
    if conf["token"]:
        run()


def run():
    global turn
    turn += 1
    status["error"] = ""
    for f in (poll, sender, watch):
        threading.Thread(target=f, args=(turn,), daemon=True).start()
