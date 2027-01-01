<div align="center">

<img src="docs/logo.svg" width="72" alt="">

# AlirewaPanel: Xray VPN panel with an Iran tunnel

**Your own VPN, with a panel that does the server work for you.**

A self-hosted Xray (V2Ray) control panel with a self-healing tunnel between an Iran server and a server abroad.
Works with one server, two servers, or more.

[English](README.md) · [فارسی](README.fa.md)

[![test](https://github.com/Alirewa/Alirewa-VPN-Panel/actions/workflows/test.yml/badge.svg)](https://github.com/Alirewa/Alirewa-VPN-Panel/actions/workflows/test.yml)
![stable](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2FAlirewa%2FAlirewa-VPN-Panel%2Fmain%2Finstall.sh&search=VERSION%3D%22(%5B%5Cd.%5D%2B)%22&replace=%241&label=stable&color=0e7c7b)
![Ubuntu 24](https://img.shields.io/badge/Ubuntu-24-0e7c7b)
[![MIT license](https://img.shields.io/badge/license-MIT-0e7c7b)](LICENSE)

[Install](#install) · [Apps](#apps) · [Telegram bot](#telegram-bot) · [Heavy filtering](#when-filtering-gets-heavy) · [Commands](#everyday-use) · [Questions](#common-questions)

</div>

<p align="center"><img src="docs/panel.png" alt="AlirewaPanel status page with an Iran server and a server in Germany"></p>

## What is this?

You have a server, and you want your family and a few friends to get online without trouble. Most panels give you an empty list of inbounds and wish you luck. This one comes up ready: eight protocols are ready, the first user is already there, and the tunnel between your servers picks a working path on its own.

It was built for a small group, where staying connected matters more than having a hundred switches.

```text
phone  →  Iran server  →  tunnel with up to 8 paths  →  server abroad  →  free internet
   └──────────────  or directly, one click away  ──────────────┘
```

<p align="center"><img src="docs/phone.png" width="820" alt="Status, users and the page of one user, on a phone"></p>

## What you get

**For your users**

- One link per user. It opens a simple live page: online or offline, country, ping, data and days left, the subscription link, every config with its own copy button and QR code, and the apps for their device with an Import button.
- **[An app of its own](https://github.com/Alirewa/Alirewa-VPN-Client)** for Android and Windows. One tap on the user page adds every server to it.
- The remaining data and days right inside the VPN app, always on the first line: `🌐 26.1G | 30 days`.
- A spare subscription link on the domain of the foreign server, for when the first one does not open.
- Direct downloads of v2rayNG, v2rayN, Hiddify and others. The panel reads the newest stable version from each official GitHub page, so links don't go stale.

**For you**

- See who is online now, from which address and on which server. That and the load of each server update live, without a refresh.
- A device limit for every user. The default is 2, and a third device is cut off until a place is free.
- Data and day limits, days that start counting at the first connection, and data that renews every 30 days. All of it is set in one small window when you create a user.
- Your own name on every config, from a template like `@Alirewa - {user}`.
- A ready message for every user, in Persian or English: both links, name, data, days and your support contact. Copy it from **Links** and send it.
- A traffic counter for each server, for the last 30 days. For the Iran server it also shows how much of the free monthly traffic is left and warns you before it runs out.
- **[Telegram bot](#telegram-bot)** for your users and for you.
- **Activity log, per user and off by default.** See which sites and addresses a user opens. It is kept for a week on your own servers. The user's page does not show it, so tell your users when you turn it on.
- Servers show up with their country and flag, detected from their IP.
- Adding or changing a user disconnects nobody else.
- English and Persian, dark and light, on phone and desktop.

**For the connection**

- Reality, XHTTP Reality, XHTTP, Hysteria2, Hysteria2 Hidden, WireGuard, Shadowsocks and WebSocket, all ready after the install. XHTTP and WebSocket need a domain.
- **Protection for users:** block malware, phishing, hidden miners and ads for everyone, each with one switch.
- Four tunnel paths, and the same four over IPv6 when both servers have it. Each one is checked every 15 seconds and a healthy one takes over when one is blocked.
- **Switch the route in one click.** Move everyone between the Iran server and a direct connection, with a test result next to each way. User links stay the same.
- **Change a server's IP whenever you need to.** The servers find the new address and reconnect on their own.
- A real test: the panel opens YouTube, Telegram, Instagram and X through every protocol and shows you what worked.
- If your server's IP gets blocked, XHTTP and WebSocket can go through Cloudflare. The panel looks for clean Cloudflare addresses from inside Iran and gives every user a config for each of the best five.

**For your domain**

- SSL certificates are issued and renewed automatically.
- A ready-made website for your main domain, made in one click: a Persian calendar, date converter, numbers in words and text cleaner that really work. You can also upload a ZIP, or run a Docker image.

## Which setup fits you?

| You have | What to install | Good for |
| --- | --- | --- |
| One server abroad | option 1, direct | The simplest start, while its IP is reachable |
| One abroad, one in Iran | option 2 abroad, then the Iran server | The most stable setup |
| Several abroad, one in Iran | option 2 on each, then the Iran server | A spare when one IP is blocked |

You can start with one server and turn the tunnel on later from the panel. Your users stay.

## Install

You need Ubuntu 24 and root access. 1 GB of RAM is enough abroad. We recommend 2 GB in Iran.

The same two lines work on every server. The installer finds out on its own whether the server is in Iran, what its address is and which disguise site works there. You only answer what it can't know.

### Step 1: point your domain

Optional, but worth it. The subscription link needs a domain, and with one you can replace a server's IP later without touching any user link. Create one A record for each server:

| Name | Value |
| --- | --- |
| `ir.example.com` | IP of the Iran server |
| `de.example.com` | IP of the foreign server |

Leave the CDN or proxy **off** for both records. On ArvanCloud that means the cloud icon is grey.

Use subdomains for the panels. Point the main domain to the Iran server if you want a ready-made website on it.

### Step 2: open the ports

Do this in your provider's firewall:

| Server | TCP | UDP |
| --- | --- | --- |
| Every server | 80, 443, 2052, 2053, 2054, 2096 | 2054, 2055, 2056, 51820 |
| Foreign with a tunnel, also | 8443 | 443 |
| Iran, also | 2087 | |

### Step 3: install the foreign server

Always start abroad. Connect with SSH and run these two lines:

```bash
curl -LO https://github.com/Alirewa/Alirewa-VPN-Panel/raw/main/install.sh
bash install.sh
```

It asks two things: whether users connect directly or through a server in Iran too, and the subdomain of this server. Press Enter to skip the domain. If you chose the tunnel, at the end it also prints a token that starts with `AT1`. **Treat the token like a password.**

Chose the direct way? You are done. Skip the next step. You can turn the tunnel on later from the panel.

### Step 4: install the Iran server

```bash
curl -LO https://github.com/Alirewa/Alirewa-VPN-Panel/raw/main/install.sh
bash install.sh
```

Paste the token, enter the subdomain, and the two servers find each other. It can also put a ready-made website on your main domain. The login is the same on both.

<details>
<summary>GitHub doesn't open from the Iran server?</summary>

Take everything from your foreign server instead. Replace `FOREIGN_IP` with its address:

```bash
FROM=root@FOREIGN_IP
DIR=/opt/alirewa-tunnel
scp $FROM:$DIR/bundle.tar.gz .
tar xzf bundle.tar.gz
bash alirewa/install.sh
```

</details>

### Step 5: connect

1. Open the panel link. The status page should say the tunnel is connected.
2. Go to **Users**. The user `me` is already there.
3. Press **Links**, copy the user page and open it on your phone.
4. Install [Alirewa VPN](#apps) and press **Add with one tap**, or install another app and press **Import**.

## Apps

**[Alirewa VPN](https://github.com/Alirewa/Alirewa-VPN-Client/releases/latest)** is the app made for this panel, for Android and Windows. These work too:

| Device | Apps |
| --- | --- |
| Android | [v2rayNG](https://github.com/2dust/v2rayNG/releases/latest), [V2Box](https://play.google.com/store/apps/details?id=dev.hexasoftware.v2box), [Hiddify](https://github.com/hiddify/hiddify-app/releases/latest) |
| iPhone | [V2Box](https://apps.apple.com/app/id6446814690), [Streisand](https://apps.apple.com/app/id6450534064), [Hiddify](https://apps.apple.com/app/id6596777532) |
| Windows | [v2rayN](https://github.com/2dust/v2rayN/releases/latest), [Hiddify](https://github.com/hiddify/hiddify-app/releases/latest), [Clash Verge](https://github.com/clash-verge-rev/clash-verge-rev/releases/latest) |
| macOS | [V2Box](https://apps.apple.com/app/id6446814690), [v2rayN](https://github.com/2dust/v2rayN/releases/latest), [Hiddify](https://github.com/hiddify/hiddify-app/releases/latest) |

There are three ways to connect:

1. **Subscription link.** Adds every server at once and keeps them current. Needs a domain with SSL.
2. **Single link or QR code.** Works without a domain too.
3. **WireGuard file.** For the [official WireGuard app](https://www.wireguard.com/install/).

<p align="center"><img src="docs/users.png" alt="Users page with online devices, data and days left"></p>
<p align="center"><img src="docs/details.png" alt="One user: limits, connected devices and configs for every protocol"></p>

## Telegram bot

In the panel, open **Settings** and find **Telegram bot**. Enter two things:

1. The bot token. [@BotFather](https://t.me/BotFather) gives you one with `/newbot`.
2. Your numeric Telegram ID. [@userinfobot](https://t.me/userinfobot) shows it. Several admins are separated with commas.

| Who | What they can do |
| --- | --- |
| A user | Sends the subscription link once. After that the bot shows data, days and links, and warns before either runs out |
| You | Press `/start` for the admin menu: users and their limits, servers, protocols, the tunnel, tests, activity and announcements |

The same place has the warning limits, announcements to everyone, and a button that removes the bot. Domains, websites, the password and backups stay in the panel only.

Treat the bot token like a password. It is kept on the foreign server and the panel never shows it.

## When filtering gets heavy

What counts is how the two servers reach each other, because users only ever connect to an address inside Iran. The tunnel has four kinds of path, and a broken one is replaced on its own:

| Path | Looks like | Helps when |
| --- | --- | --- |
| Reality, TCP | A normal visit to a well-known website | The everyday choice |
| XHTTP over Reality, TCP | Ordinary web requests | Long connections get cut or slowed |
| Hysteria2, UDP | HTTP/3 | The line loses packets |
| Reverse, TCP | An HTTPS visitor **from abroad to Iran** | The Iran server may not open connections to the outside |

To be ready for bad days:

1. **Turn on IPv6 on both servers.** All four paths get a second copy, and a blocked IPv4 address often still works over IPv6.
2. **Use a domain for both servers**, so you can change an IP without touching user links.
3. **Add a second foreign server** from another provider. It joins as a spare.
4. Leave the tunnel on **Automatic**.

If the country cuts the international internet completely, no tunnel works.

## Everyday use

Updates, restarts, domains, websites, backups and logs are all in the panel under **Settings**. You shouldn't need the terminal.

If the panel won't open or you forgot the password, type `Alirewa` on the server for a short menu. These work directly too:

| Command | What it does |
| --- | --- |
| `Alirewa status` | Shows what is running |
| `Alirewa link` | Prints the panel address |
| `Alirewa reset` | Makes a new username and password |
| `Alirewa test` | Tests the tunnel and every protocol |
| `Alirewa update` | Updates to the newest version |
| `Alirewa backup` | Saves users, keys and settings |
| `Alirewa restore FILE` | Brings a backup back |
| `Alirewa uninstall` | Removes it, after taking a backup |

Updating, or running the installer again, keeps your users and settings.

## Traffic and the direct route

Traffic in Iran is often limited or expensive, so it helps to know who uses it:

| Way | For each GB a user downloads |
| --- | --- |
| Through Iran | The Iran server receives 1 GB from abroad and sends 1 GB to the user |
| Direct | The Iran server is not used. Only the foreign server counts it |

Uploads go the other way round. Check what your provider charges: some count only what the server receives, some count both. The **Status** page shows both numbers for the last 30 days. The tunnel checks use some traffic too, about 10 GB in a month.

To switch, open **Tunnel** and pick a way under **Which way do users connect?**

- **Both** is the default. Apps get both ways.
- **Through Iran** lists only the Iran server.
- **Direct:** the Iran server stops carrying users, so it uses almost no traffic.

No link changes. Apps pick up the new list when they update the subscription. Look at the test result first: direct only helps while the foreign IP is reachable from Iran.

If the Iran server is off completely, its panel and links don't open either. Switch from the foreign panel, and give your users the **spare link**, which is on their page and under **Links**. It is the same subscription on the foreign domain.

## Changing a server's IP

1. Replace the IP in your provider's panel and start the server.
2. In your DNS, put the new IP in the A record of the same subdomain.

That's all. The server notices its new address, and the other one finds it over a path that still works or through the domain. The panel tells you if a domain still points to the old address.

User links are made with the domain, so they stay as they are. Without a domain the links contain the IP and have to be sent again.

## Common questions

**My foreign IP is blocked in Iran. What now?**
The simplest fix is a new IP, see [above](#changing-a-servers-ip). Or put the foreign server's domain behind Cloudflare with the orange cloud on and SSL set to Full, then enter the same domain in **Settings**. In **Protocols**, look for the fastest Cloudflare address. The WebSocket link then goes through Cloudflare.

**How do I add a second foreign server?**
Install it with the tunnel option as usual, then paste its token in the **Tunnel** tab.

**The subscription link gives an error for some people.**
First check the domain from abroad, for example with [dnschecker.org](https://dnschecker.org). Some DNS providers in Iran answer differently outside the country. Then try the spare link: a phone that is abroad may reach the foreign server when it can't reach the Iran one.

**What counts as one device?**
One network address. Two phones on the same Wi-Fi look like one device to the server, so the limit can't tell them apart.

**Should I put a website on my main domain?**
It's a good idea. Go to **Settings**, then **My sites**, and choose **Ready-made**. Everyone gets the same template in one of four colours, so your own website is an even better choice.

**Does it work when the international internet is fully cut?**
No. No tunnel can, because nothing leaves the country. The Iran panel itself stays reachable.

## Good to know

- Several foreign servers can serve one Iran server. Two Iran servers on one foreign server are not supported.
- Tests run from your server. If a mobile operator blocks the way to it, the panel can't see that. Try another protocol on the phone.
- Every change runs on two Ubuntu 24 machines with simulated blocking before it is released. No test can promise how a real network will behave.

## What's in this repo

| Path | Contents |
| --- | --- |
| [`install.sh`](install.sh) | The installer, the tunnel and the `Alirewa` command |
| [`panel/`](panel) | The web panel: Python standard library and plain JavaScript, no build step |
| [`showcase/`](showcase) | The ready-made website |
| [`examples/`](examples) | Two small Docker websites to start from |
| [`tests/`](tests) | The tests that run on every change |

## Related projects

- **[V2ray-Configs](https://github.com/Alirewa/V2ray-Configs)**: no server of your own? A free subscription link with configs collected every 15 minutes.
- **[Alirewa VPN Client](https://github.com/Alirewa/Alirewa-VPN-Client)**: the app for this panel, for Android and Windows. A user opens their page, presses **Add with one tap**, and every server is in the app.

## Contributing

Found a bug or missing something? [Open an issue](https://github.com/Alirewa/Alirewa-VPN-Panel/issues). Please remove your IPs, domains and tokens first. If the project helps you, a star helps others find it.

## Developer

Designed and developed by **[Alirewa](https://github.com/Alirewa)**.

## License

[MIT](LICENSE) © 2027 Alirewa

Built on [Xray-core](https://github.com/XTLS/Xray-core) and [Caddy](https://github.com/caddyserver/caddy), with the [Vazirmatn](https://github.com/rastikerdar/vazirmatn) font. Flags come from [circle-flags](https://github.com/HatScripts/circle-flags) (MIT). App names and icons belong to their own projects.
