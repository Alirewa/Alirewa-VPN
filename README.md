<div align="center">

<img src="docs/logo.svg" width="72" alt="">

# AlirewaPanel

**Your own VPN, with a panel that does the server work for you.**

An Xray control panel with a self-healing tunnel between an Iran server and a server abroad.
Works with one server, two servers, or more.

[English](README.md) · [فارسی](README.fa.md)

[![test](https://github.com/Alirewa/Alirewa-VPN/actions/workflows/test.yml/badge.svg)](https://github.com/Alirewa/Alirewa-VPN/actions/workflows/test.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-0e7c7b)](LICENSE)

</div>

<p align="center"><img src="docs/panel.png" alt="AlirewaPanel status page with an Iran server and a server in Germany"></p>

## What is this?

You have a server, and you want your family and a few friends to get online without trouble. Most panels give you an empty list of inbounds and wish you luck. This one comes up ready: five protocols are running, the first user is already there, and the tunnel between your servers picks a working path on its own.

It was built for a small group, where staying connected matters more than having a hundred switches.

## What you get

**For your users**

- One link per user. It opens a simple page with the data and days left, install links and an "Add to app" button.
- A subscription link that shows the remaining data and days right inside the app.
- Direct downloads of v2rayNG, v2rayN, Hiddify and others. The panel reads the newest stable version from each official GitHub page, so links don't go stale.

**For you**

- See who is online now, from which address and on which server.
- A device limit for every user. The default is 2, and a third device is cut off until a place is free.
- Data and day limits, days that start counting at the first connection, and data that renews every 30 days. All of it is set in one small window when you create a user.
- Your own name on every config, from a template like `@Alirewa - {user}`.
- Servers show up with their country and flag, detected from their IP.
- Adding or changing a user disconnects nobody else.
- Persian and English, dark and light, on phone and desktop.

**For the connection**

- Reality, Hysteria2, WireGuard, Shadowsocks and WebSocket, all ready after the install.
- Four tunnel paths. Each one is checked every 15 seconds and a healthy one takes over when one is blocked.
- A real test: the panel opens YouTube, Telegram, Instagram and X through every protocol and shows you what worked.
- If your server's IP gets blocked, WebSocket can go through Cloudflare. The panel finds the fastest Cloudflare address from inside Iran.

**For your domain**

- SSL certificates are issued and renewed automatically.
- A finished web design portfolio for your main domain, made in one click. You can also upload a ZIP, or run a Docker image.

## Which setup fits you?

| You have | What to install | Good for |
| --- | --- | --- |
| One server abroad | `single` | The simplest start, while its IP is reachable |
| One abroad, one in Iran | `foreign`, then `iran` | The most stable setup |
| Several abroad, one in Iran | `foreign` on each, then `iran` | A spare when one IP is blocked |

You can start with one server and turn the tunnel on later from the panel. Your users stay.

## Install

You need Ubuntu 24 and root access. 1 GB of RAM is enough abroad. We recommend 2 GB in Iran.

### Step 1: point your domain

This is optional, but the subscription link needs it. Create one A record for each server:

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
| Every server | 80, 443, 2053, 2054, 2096 | 2054, 2055, 51820 |
| Foreign with a tunnel, also | 8443 | 443 |
| Iran, also | 2087 | |

### Step 3: install the foreign server

Connect with SSH and run these two lines:

```bash
curl -LO https://github.com/Alirewa/Alirewa-VPN/raw/main/install.sh
bash install.sh foreign
```

It asks for the Iran server's IP and for a subdomain for this server. At the end it prints the panel link, your login and a token that starts with `AT1`. **Treat the token like a password.**

Only have this one server? Use `bash install.sh single` instead, and skip the next step.

### Step 4: install the Iran server

```bash
curl -LO https://github.com/Alirewa/Alirewa-VPN/raw/main/install.sh
bash install.sh iran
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
bash alirewa/install.sh iran
```

</details>

### Step 5: connect

1. Open the panel link. The status page should say the tunnel is connected.
2. Go to **Users**. The user `me` is already there.
3. Press **Copy user link** and open it on your phone.
4. Install one of the apps and press **Add to app**.

## Apps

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

## Everyday use

Updates, restarts, domains, websites, backups and logs are all in the panel under **Settings**. You shouldn't need the terminal.

If the panel won't open or you forgot the password, type `Alirewa` on the server for a numbered menu. These work directly too:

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

## Common questions

**My foreign IP is blocked in Iran. What now?**
Put the foreign server's domain behind Cloudflare with the orange cloud on and SSL set to Full, then enter the same domain in **Settings**. In **Protocols**, look for the fastest Cloudflare address. The WebSocket link then goes through Cloudflare.

**How do I add a second foreign server?**
Install it with `foreign` as usual, then paste its token in the **Tunnel** tab.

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
| [`showcase/`](showcase) | The ready-made portfolio site |
| [`examples/`](examples) | Two small Docker websites to start from |
| [`tests/`](tests) | The tests that run on every change |

## Related projects

- **[V2ray-Configs](https://github.com/Alirewa/V2ray-Configs)**: no server of your own? A free subscription link with configs collected every 15 minutes.
- **Dedicated apps** for Windows, Android and Linux are next, in a repo of their own.

## Contributing

Found a bug or missing something? [Open an issue](https://github.com/Alirewa/Alirewa-VPN/issues). Please remove your IPs, domains and tokens first. If the project helps you, a star helps others find it.

## License

[MIT](LICENSE) © 2027 Alirewa

Built on [Xray-core](https://github.com/XTLS/Xray-core) and [Caddy](https://github.com/caddyserver/caddy), with the [Vazirmatn](https://github.com/rastikerdar/vazirmatn) font. Flags come from [circle-flags](https://github.com/HatScripts/circle-flags) (MIT). App names and icons belong to their own projects.
