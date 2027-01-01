<div dir="rtl">

# Alirewa-VPN

تانل چندمسیره بین سرور ایران و سرور خارج. چهار مسیر هم‌زمان روشن‌اند و هر ۱۵ ثانیه سنجیده می‌شوند. اگر یکی بسته شود، اتصال‌های تازه معمولاً در کمتر از ۳۰ ثانیه از مسیر سالم بعدی می‌روند.

| مسیر | پروتکل | پورت پیش‌فرض | چه وقت به کار می‌آید |
| --- | --- | --- | --- |
| `reality` | VLESS + REALITY + Vision | TCP 443 روی خارج | مسیر اصلی، شبیه HTTPS معمولی |
| `xhttp` | VLESS + XHTTP + REALITY | TCP 8443 روی خارج | وقتی اتصال‌های TCP طولانی قطع می‌شوند |
| `hysteria` | Hysteria2 (روی QUIC) | UDP 443 روی خارج | خط پر از افت بسته، وقتی UDP باز است |
| `reverse` | سرور خارج به ایران وصل می‌شود | TCP 2087 روی ایران | وقتی خروج از دیتاسنتر ایران بسته است ولی ورود باز است |

هر چهار مسیر به یک IP خارج می‌رسند. اگر خود آن IP مسدود شود، باید سرور خارج دوم اضافه کنی (پایین‌تر آمده). در قطعی کامل اینترنت بین‌الملل هیچ تانلی کار نمی‌کند.

## پیش‌نیاز

- سرور ایران: اوبونتو ۲۴. ۲ گیگ رم کافی است.
- سرور خارج: اوبونتو ۲۴، یک هسته و ۱ گیگ رم، با IPv4 اختصاصی.
- دسترسی root به هر دو.

## قدم ۱: آزمایش IP سرور خارج

سرور را ساعتی بخر و قبل از هر کاری از **سرور ایران** بزن:

</div>

```bash
timeout 5 bash -c '</dev/tcp/FOREIGN_IP/22' && echo OPEN || echo BLOCKED
```

<div dir="rtl">

اگر `BLOCKED` بود، سرور را پاک کن و یکی دیگر با IP دیگر بساز.

## قدم ۲: سرور خارج

</div>

```bash
curl -fsSL https://raw.githubusercontent.com/Alirewa/Alirewa-VPN/main/install.sh -o install.sh && bash install.sh foreign --iran-ip IRAN_IP
```

<div dir="rtl">

در آخر یک توکن `AT1...` چاپ می‌شود. این توکن مثل رمز است؛ برای کسی نفرست. در فایروال سرور خارج TCP 443، TCP 8443 و UDP 443 را باز کن.

## قدم ۳: سرور ایران

در فایروال ابرآروان، TCP 2087 را فقط برای IP سرور خارج باز کن. بعد:

</div>

```bash
curl -fsSL https://raw.githubusercontent.com/Alirewa/Alirewa-VPN/main/install.sh -o install.sh && bash install.sh iran --token 'AT1...'
```

<div dir="rtl">

**اگر گیت‌هاب از سرور ایران باز نشد**، فایل‌ها را از سرور خارج بردار و بعد نصب کن:

</div>

```bash
scp root@FOREIGN_IP:/opt/alirewa-tunnel/Xray-linux-64.zip root@FOREIGN_IP:/usr/local/bin/alirewa-tunnel /root/
bash /root/alirewa-tunnel iran --token 'AT1...'
```

<div dir="rtl">

حالا روی سرور ایران یک پروکسی SOCKS5 و HTTP در `127.0.0.1:2080` داری که از بیرون سرور دیده نمی‌شود. سایت‌های ایرانی مستقیم می‌روند و بقیه از تانل. خود سرور به‌طور پیش‌فرض از تانل رد نمی‌شود؛ هر برنامه باید این پروکسی را بگیرد:

</div>

```bash
curl -x http://127.0.0.1:2080 https://api.github.com/zen
export https_proxy=http://127.0.0.1:2080 http_proxy=http://127.0.0.1:2080
```

<div dir="rtl">

## دستورهای روزمره

| دستور | کار |
| --- | --- |
| `alirewa-tunnel status` | وضعیت سرویس و IP خروجی |
| `alirewa-tunnel test` | آزمایش جداگانهٔ هر مسیر |
| `alirewa-tunnel use t-main-xhttp` | قفل‌کردن روی یک مسیر |
| `alirewa-tunnel use auto` | برگشت به حالت خودکار |
| `alirewa-tunnel logs` | لاگ |
| `alirewa-tunnel uninstall` | حذف کامل |

## سرور خارج دوم

روی سرور تازه نام و پورت معکوس دیگری بده، بعد توکنش را به ایران اضافه کن. جابه‌جایی خودکار بین همهٔ مسیرهای هر دو سرور انجام می‌شود.

</div>

```bash
bash install.sh foreign --iran-ip IRAN_IP --name backup --reverse-port 2088   # foreign 2
alirewa-tunnel add 'AT1...'                                                    # iran
```

<div dir="rtl">

## قدم ۴: کاربرها با پنل 3x-ui

روی سرور ایران:

</div>

```bash
alirewa-tunnel panel
```

<div dir="rtl">

نصاب رسمی 3x-ui از داخل تانل اجرا می‌شود. پنل را فقط روی `127.0.0.1` نگه دار و از ویندوز با تونل SSH بازش کن. `PANEL_PORT` و مسیر پنل را نصاب چاپ می‌کند:

</div>

```bash
ssh -L 8000:127.0.0.1:PANEL_PORT root@IRAN_IP
```

<div dir="rtl">

بعد `http://127.0.0.1:8000/PANEL_PATH/` را در مرورگر باز کن و در پنل:

1. در تنظیمات Xray یک Outbound از نوع SOCKS با آدرس `127.0.0.1`، پورت `2080` و برچسب `tunnel` بساز.
2. در Routing قانونی بساز که ترافیک Inbound کاربرها را به `tunnel` بفرستد. بدون این قانون، کاربرها با اینترنت ایران بیرون می‌روند.
3. یک Inbound از نوع VLESS با REALITY بساز. پورت 443 را به سایت‌ها بده و برای این یکی پورت دیگری مثل 2053 بردار، و همان را در فایروال آروان باز کن.
4. برای هر نفر یک Client جدا بساز و لینکش را در v2rayN (ویندوز) یا v2rayNG (اندروید) وارد کن.

## قدم ۵: دو سایت با داکر

دامنه‌ها را با رکورد A به IP سرور ایران وصل کن و TCP 80 و 443 را باز کن. بعد روی سرور ایران:

</div>

```bash
apt update && apt install -y docker.io docker-compose-v2
alirewa-tunnel docker-proxy on
https_proxy=http://127.0.0.1:2080 git clone https://github.com/Alirewa/Alirewa-VPN.git /opt/repo && cp -r /opt/repo/sites /opt/sites
cd /opt/sites && cp .env.example .env && nano .env
docker compose up -d
```

<div dir="rtl">

دو دامنه را در `.env` بنویس و محتوای `site1/` و `site2/` را با سایت خودت عوض کن. هر سایت کانتینر و شبکهٔ جدا دارد و سقف رمش ۱۲۸ مگابایت است. Caddy گواهی HTTPS را خودش می‌گیرد.

## روی سرور چه چیزی عوض می‌شود

سرویس systemd با کاربر بدون دسترسی root، فایل‌ها در `/opt/alirewa-tunnel` و `/etc/alirewa-tunnel`، تنظیم BBR در `/etc/sysctl.d/90-alirewa-tunnel.conf`، و اگر ufw روشن باشد قانون پورت‌ها. نسخهٔ Xray ثابت است و فایلش با SHA-256 بررسی می‌شود.

## اعتبار

هستهٔ تانل [Xray-core](https://github.com/XTLS/Xray-core) (MPL-2.0) و پنل [3x-ui](https://github.com/MHSanaei/3x-ui) (GPL-3.0) است. این ریپو هر دو را فقط دانلود و تنظیم می‌کند.

</div>
